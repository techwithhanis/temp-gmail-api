"""TechWithHanish — Gmail Alias & IMAP Inbox API."""

from __future__ import annotations

import os
import time
from datetime import datetime, timezone
from functools import wraps
from typing import Any, Callable, Optional

from dotenv import load_dotenv
from flask import Flask, jsonify, render_template, request, send_from_directory
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address

from services.alias_generator import (
    AliasValidationError,
    generate_dot_aliases,
    generate_plus_alias,
)
from services import otp, public_inbox, seo, verify
from services.imap_client import GmailImapService, ImapConfigError, ImapSettings
from services.registry import AliasRegistry
from services.webhooks import InboxWatcher, WebhookStore


def _is_after(raw_date: Optional[str], cutoff: datetime) -> bool:
    """True when a serialized message date is at or after `cutoff`."""
    if not raw_date:
        return False
    try:
        parsed = datetime.fromisoformat(str(raw_date).replace("Z", "+00:00"))
    except ValueError:
        return False
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    if cutoff.tzinfo is None:
        cutoff = cutoff.replace(tzinfo=timezone.utc)
    return parsed >= cutoff


_IMAP_HOSTS = {
    "gmail.com": "imap.gmail.com",
    "googlemail.com": "imap.gmail.com",
    "outlook.com": "outlook.office365.com",
    "hotmail.com": "outlook.office365.com",
    "live.com": "outlook.office365.com",
    "yahoo.com": "imap.mail.yahoo.com",
    "icloud.com": "imap.mail.me.com",
    "zoho.com": "imap.zoho.com",
}


def _default_imap_host(email: str) -> str:
    """The IMAP server for a well-known provider, so only the address is needed."""
    domain = (email or "").strip().lower().rsplit("@", 1)[-1]
    return _IMAP_HOSTS.get(domain, "")


def create_app(
    imap_service: GmailImapService | None = None,
    alias_registry: AliasRegistry | None = None,
) -> Flask:
    """Application factory for the TechWithHanish Temp-Gmail API."""
    load_dotenv()

    app = Flask(__name__)
    app.config["JSON_SORT_KEYS"] = False

    rate_limit = os.getenv("API_RATE_LIMIT", "60 per minute")
    limiter = Limiter(
        key_func=get_remote_address,
        app=app,
        default_limits=[rate_limit],
        storage_uri="memory://",
    )

    api_secret = os.getenv("API_SECRET_KEY", "").strip()

    if imap_service is None:
        settings = ImapSettings(
            host=os.getenv("GMAIL_IMAP_HOST", "imap.gmail.com"),
            email=os.getenv("GMAIL_EMAIL", "").strip(),
            app_password=os.getenv("GMAIL_APP_PASSWORD", "").strip(),
            folder=os.getenv("GMAIL_FOLDER", "INBOX").strip() or "INBOX",
        )
        service = GmailImapService(settings)
    else:
        service = imap_service

    registry = alias_registry or AliasRegistry(os.getenv("REGISTRY_DB", "aliases.db"))
    webhook_store = WebhookStore(registry.db_path)
    # Optional pool: GMAIL_ACCOUNTS="a@gmail.com:app-password,b@gmail.com:app-password"
    pool: dict[str, GmailImapService] = {}
    if service.settings.email:
        pool[service.settings.email.lower()] = service
    for entry in os.getenv("GMAIL_ACCOUNTS", "").split(","):
        entry = entry.strip()
        if not entry or ":" not in entry:
            continue
        # email:password or email:password:imap-host (Outlook, Yahoo, custom IMAP)
        parts = entry.split(":")
        pool_email = parts[0].strip().lower()
        pool_password = parts[1].strip() if len(parts) > 1 else ""
        pool_host = parts[2].strip() if len(parts) > 2 else _default_imap_host(pool_email)
        if not pool_email or pool_email in pool:
            continue
        pool[pool_email] = GmailImapService(
            ImapSettings(
                host=pool_host or service.settings.host,
                email=pool_email,
                app_password=pool_password,
                folder=service.settings.folder,
            )
        )

    guests = public_inbox.PublicInboxStore(
        registry.db_path,
        base_email=service.settings.email,
        ttl_minutes=int(os.getenv("PUBLIC_TTL_MINUTES", "60")),
        accounts=list(pool.keys()),
    )

    def _service_for(account: str) -> GmailImapService:
        """The IMAP connection that owns a guest alias."""
        return pool.get((account or "").lower(), service)
    watcher = InboxWatcher(
        service,
        webhook_store,
        enrich=lambda message: {"otp": otp.extract(message)},
        poll_seconds=int(os.getenv("WATCHER_POLL_SECONDS", "30")),
    )
    app.extensions["watcher"] = watcher
    app.extensions["webhooks"] = webhook_store

    if os.getenv("WATCHER_AUTOSTART", "false").lower() in {"1", "true", "yes"}:
        watcher.start()

    def require_api_key(fn: Callable[..., Any]) -> Callable[..., Any]:
        @wraps(fn)
        def wrapper(*args: Any, **kwargs: Any) -> Any:
            if api_secret:
                provided = request.headers.get("X-API-Key", "")
                if provided != api_secret:
                    return jsonify({"error": "Unauthorized: invalid or missing X-API-Key"}), 401
            return fn(*args, **kwargs)

        return wrapper

    @app.get("/")
    @limiter.exempt
    def dashboard() -> str:
        """Render the TechWithHanish web dashboard."""
        return render_template(
            "index.html",
            brand="TechWithHanish",
            default_email=service.settings.email,
        )

    @app.get("/api/health")
    def health() -> Any:
        """Return API status and IMAP configuration readiness."""
        configured = bool(service.settings.email and service.settings.app_password)
        return jsonify(
            {
                "service": "TechWithHanish Temp-Gmail Alias & Inbox API",
                "author": "techwithhanish",
                "status": "ok",
                "imap_configured": configured,
                "rate_limit": rate_limit,
            }
        )

    @app.get("/api/aliases")
    @require_api_key
    def get_aliases() -> Any:
        """Generate dot-trick and optional +tag aliases for a Gmail address."""
        email = (request.args.get("email") or service.settings.email or "").strip()
        mode = (request.args.get("mode") or "dot").strip().lower()
        randomize = request.args.get("random", "false").lower() in {"1", "true", "yes"}
        tag = request.args.get("tag")

        try:
            count = int(request.args.get("count", 10))
        except ValueError:
            return jsonify({"error": "count must be an integer"}), 400

        try:
            if mode == "plus":
                alias = generate_plus_alias(email, tag=tag)
                return jsonify({"base_email": email, "mode": "plus", "aliases": [alias]})

            aliases = generate_dot_aliases(email, count=count, randomize=randomize)
            return jsonify(
                {
                    "base_email": email,
                    "mode": "dot",
                    "count": len(aliases),
                    "aliases": aliases,
                }
            )
        except AliasValidationError as exc:
            return jsonify({"error": str(exc)}), 400

    @app.get("/api/messages")
    @require_api_key
    def list_messages() -> Any:
        """List recent emails from the configured Gmail inbox."""
        to_filter = request.args.get("to")
        from_filter = request.args.get("from")
        unread_only = request.args.get("unread", "false").lower() in {"1", "true", "yes"}
        include_html = request.args.get("html", "false").lower() in {"1", "true", "yes"}

        try:
            limit = int(request.args.get("limit", 20))
        except ValueError:
            return jsonify({"error": "limit must be an integer"}), 400

        try:
            items = service.list_messages(
                limit=limit,
                to_filter=to_filter,
                from_filter=from_filter,
                unread_only=unread_only,
                include_html=include_html,
            )
            return jsonify({"count": len(items), "messages": items})
        except ImapConfigError as exc:
            return jsonify({"error": str(exc)}), 503
        except Exception as exc:
            return jsonify({"error": f"IMAP fetch failed: {exc}"}), 502

    @app.get("/api/messages/<uid>")
    @require_api_key
    def get_message(uid: str) -> Any:
        """Fetch a single email message by IMAP UID."""
        include_html = request.args.get("html", "true").lower() in {"1", "true", "yes"}
        try:
            message = service.get_message(uid, include_html=include_html)
        except ImapConfigError as exc:
            return jsonify({"error": str(exc)}), 503
        except Exception as exc:
            return jsonify({"error": f"IMAP read failed: {exc}"}), 502

        if not message:
            return jsonify({"error": f"Message UID '{uid}' not found"}), 404
        return jsonify(message)

    @app.delete("/api/messages/<uid>")
    @require_api_key
    def delete_message(uid: str) -> Any:
        """Delete a single email message by IMAP UID."""
        try:
            deleted = service.delete_message(uid)
        except ImapConfigError as exc:
            return jsonify({"error": str(exc)}), 503
        except Exception as exc:
            return jsonify({"error": f"IMAP delete failed: {exc}"}), 502

        if not deleted:
            return jsonify({"error": f"Message UID '{uid}' not found"}), 404
        return jsonify({"status": "deleted", "uid": uid})

    @app.get("/api/otp")
    @require_api_key
    def get_otp() -> Any:
        """Wait for and extract the newest OTP code or magic link for an alias.

        Query params: to (alias), from, wait (seconds, 0-120), interval (seconds),
        since (ISO timestamp — ignore mail older than this), limit.
        """
        to_filter = request.args.get("to")
        from_filter = request.args.get("from")

        try:
            wait_seconds = max(0, min(int(request.args.get("wait", 0)), 120))
            interval = max(1, min(int(request.args.get("interval", 3)), 30))
            limit = max(1, min(int(request.args.get("limit", 5)), 25))
        except ValueError:
            return jsonify({"error": "wait, interval and limit must be integers"}), 400

        since_raw = (request.args.get("since") or "").strip()
        since_dt = None
        if since_raw:
            try:
                since_dt = datetime.fromisoformat(since_raw.replace("Z", "+00:00"))
            except ValueError:
                return jsonify({"error": "since must be an ISO-8601 timestamp"}), 400

        deadline = time.monotonic() + wait_seconds
        attempts = 0

        while True:
            attempts += 1
            try:
                items = service.list_messages(
                    limit=limit,
                    to_filter=to_filter,
                    from_filter=from_filter,
                    unread_only=False,
                    include_html=True,
                )
            except ImapConfigError as exc:
                return jsonify({"error": str(exc)}), 503
            except Exception as exc:
                return jsonify({"error": f"IMAP fetch failed: {exc}"}), 502

            if since_dt is not None:
                items = [m for m in items if _is_after(m.get("date"), since_dt)]

            found = otp.first_with_code(items)
            if found:
                found["attempts"] = attempts
                return jsonify(found)

            if time.monotonic() >= deadline:
                break
            time.sleep(min(interval, max(0, deadline - time.monotonic())))

        return (
            jsonify(
                {
                    "error": "No OTP code or magic link found",
                    "to": to_filter,
                    "waited_seconds": wait_seconds,
                    "attempts": attempts,
                }
            ),
            404,
        )

    @app.post("/api/aliases/register")
    @require_api_key
    def register_alias() -> Any:
        """Remember that an alias was given to a particular service."""
        payload = request.get_json(silent=True) or {}
        try:
            row = registry.register(
                alias=payload.get("alias", ""),
                service=payload.get("service", ""),
                note=payload.get("note", "") or "",
            )
        except ValueError as exc:
            return jsonify({"error": str(exc)}), 400
        return jsonify(row), 201

    @app.get("/api/aliases/registered")
    @require_api_key
    def list_registered() -> Any:
        """List every alias recorded in the registry."""
        rows = registry.list_all()
        return jsonify({"count": len(rows), "aliases": rows})

    @app.delete("/api/aliases/registered/<path:alias>")
    @require_api_key
    def delete_registered(alias: str) -> Any:
        """Forget a registered alias."""
        if not registry.delete(alias):
            return jsonify({"error": f"Alias '{alias}' is not registered"}), 404
        return jsonify({"status": "deleted", "alias": alias})

    @app.get("/api/leaks")
    @require_api_key
    def detect_leaks() -> Any:
        """Flag mail that reached a registered alias from an unrelated sender."""
        try:
            limit = max(1, min(int(request.args.get("limit", 100)), 100))
        except ValueError:
            return jsonify({"error": "limit must be an integer"}), 400

        try:
            items = service.list_messages(limit=limit, include_html=False)
        except ImapConfigError as exc:
            return jsonify({"error": str(exc)}), 503
        except Exception as exc:
            return jsonify({"error": f"IMAP fetch failed: {exc}"}), 502

        leaks = registry.find_leaks(items)
        return jsonify({"scanned": len(items), "count": len(leaks), "leaks": leaks})

    def _public_enabled() -> bool:
        return os.getenv("PUBLIC_MODE", "false").lower() in {"1", "true", "yes"}

    def _guest_messages(alias: str, limit: int = 25, account: str = "") -> list:
        """Messages addressed to one guest alias only."""
        mailbox = _service_for(account)
        items = mailbox.list_messages(limit=limit, to_filter=alias, include_html=True)
        if not items:
            # Gmail search can miss dot variations: fall back to a local match.
            items = [
                m
                for m in mailbox.list_messages(limit=limit, include_html=True)
                if public_inbox.matches_alias(m, alias)
            ]
        return items

    @app.post("/api/public/inbox")
    @limiter.limit(os.getenv("PUBLIC_RATE_LIMIT", "10 per minute"))
    def create_public_inbox() -> Any:
        """Hand a visitor a fresh throwaway gmail.com address. No auth needed."""
        if not _public_enabled():
            return jsonify({"error": "Public mode is disabled on this server."}), 403

        payload = request.get_json(silent=True) or {}
        style = (payload.get("style") or request.args.get("style") or "plus").lower()
        try:
            ttl = int(payload.get("ttl_minutes") or request.args.get("ttl", 0)) or None
        except ValueError:
            return jsonify({"error": "ttl_minutes must be an integer"}), 400

        try:
            inbox = guests.create(style=style, ttl_minutes=ttl)
        except public_inbox.PublicInboxError as exc:
            return jsonify({"error": str(exc)}), 503
        return jsonify(inbox), 201

    @app.get("/api/public/inbox/<token>")
    @limiter.limit(os.getenv("PUBLIC_RATE_LIMIT", "10 per minute"))
    def read_public_inbox(token: str) -> Any:
        """Read a guest inbox: its mail, with any OTP code already extracted."""
        if not _public_enabled():
            return jsonify({"error": "Public mode is disabled on this server."}), 403
        try:
            entry = guests.resolve(token)
        except public_inbox.PublicInboxError as exc:
            return jsonify({"error": str(exc)}), 404

        try:
            items = _guest_messages(entry["alias"], account=entry.get("account", ""))
        except ImapConfigError as exc:
            return jsonify({"error": str(exc)}), 503
        except Exception as exc:
            return jsonify({"error": f"IMAP fetch failed: {exc}"}), 502

        messages = []
        for message in items:
            extracted = otp.extract(message)
            messages.append(
                {
                    "uid": message.get("uid"),
                    "from": message.get("from"),
                    "subject": message.get("subject"),
                    "date": message.get("date"),
                    "text": message.get("text"),
                    "code": extracted["code"],
                    "magic_link": extracted["magic_link"],
                }
            )

        newest_code = next((m["code"] for m in messages if m["code"]), None)
        newest_link = next((m["magic_link"] for m in messages if m["magic_link"]), None)
        return jsonify(
            {
                "alias": entry["alias"],
                "expires_at": entry["expires_at"],
                "count": len(messages),
                "code": newest_code,
                "magic_link": newest_link,
                "messages": messages,
            }
        )

    @app.get("/api/public/otp/<token>")
    @limiter.limit(os.getenv("PUBLIC_RATE_LIMIT", "10 per minute"))
    def public_otp(token: str) -> Any:
        """Wait for and return just the OTP code for a guest inbox."""
        if not _public_enabled():
            return jsonify({"error": "Public mode is disabled on this server."}), 403
        try:
            entry = guests.resolve(token)
        except public_inbox.PublicInboxError as exc:
            return jsonify({"error": str(exc)}), 404

        try:
            wait_seconds = max(0, min(int(request.args.get("wait", 0)), 120))
            interval = max(1, min(int(request.args.get("interval", 3)), 30))
        except ValueError:
            return jsonify({"error": "wait and interval must be integers"}), 400

        deadline = time.monotonic() + wait_seconds
        while True:
            try:
                items = _guest_messages(entry["alias"], limit=10, account=entry.get("account", ""))
            except ImapConfigError as exc:
                return jsonify({"error": str(exc)}), 503
            except Exception as exc:
                return jsonify({"error": f"IMAP fetch failed: {exc}"}), 502

            found = otp.first_with_code(items)
            if found:
                found["alias"] = entry["alias"]
                return jsonify(found)
            if time.monotonic() >= deadline:
                break
            time.sleep(min(interval, max(0, deadline - time.monotonic())))

        return jsonify({"error": "No code yet", "alias": entry["alias"]}), 404

    @app.post("/api/public/inbox/<token>/extend")
    @limiter.limit(os.getenv("PUBLIC_RATE_LIMIT", "10 per minute"))
    def extend_public_inbox(token: str) -> Any:
        """Keep a guest inbox alive for longer."""
        if not _public_enabled():
            return jsonify({"error": "Public mode is disabled on this server."}), 403
        try:
            minutes = int(request.args.get("minutes", 60))
        except ValueError:
            return jsonify({"error": "minutes must be an integer"}), 400
        try:
            return jsonify(guests.extend(token, minutes))
        except public_inbox.PublicInboxError as exc:
            return jsonify({"error": str(exc)}), 404

    @app.delete("/api/public/inbox/<token>")
    @limiter.limit(os.getenv("PUBLIC_RATE_LIMIT", "10 per minute"))
    def release_public_inbox(token: str) -> Any:
        """Give up a guest inbox early."""
        if not _public_enabled():
            return jsonify({"error": "Public mode is disabled on this server."}), 403
        if not guests.release(token):
            return jsonify({"error": "Unknown inbox token"}), 404
        return jsonify({"status": "released"})

    @app.get("/temp")
    @limiter.exempt
    def temp_mail_page() -> Any:
        """Temp-mail style page: one click for an address, OTP shown inline."""
        if not _public_enabled():
            return render_template("disabled.html"), 403
        return render_template("temp.html")

    @app.get("/api/aliases/stats")
    @require_api_key
    def alias_stats() -> Any:
        """Per-alias health report: volume, senders, leaks and a retire/watch verdict."""
        try:
            limit = max(1, min(int(request.args.get("limit", 100)), 100))
        except ValueError:
            return jsonify({"error": "limit must be an integer"}), 400

        try:
            items = service.list_messages(limit=limit, include_html=False)
        except ImapConfigError as exc:
            return jsonify({"error": str(exc)}), 503
        except Exception as exc:
            return jsonify({"error": f"IMAP fetch failed: {exc}"}), 502

        report = registry.stats(items)
        return jsonify({"scanned": len(items), "count": len(report), "aliases": report})

    @app.post("/api/webhooks")
    @require_api_key
    def add_webhook() -> Any:
        """Subscribe a URL to receive new mail for an alias (or for everything)."""
        payload = request.get_json(silent=True) or {}
        try:
            hook = webhook_store.add(
                url=payload.get("url", ""),
                alias=payload.get("alias", "") or "",
                secret=payload.get("secret", "") or "",
            )
        except ValueError as exc:
            return jsonify({"error": str(exc)}), 400
        return jsonify(hook), 201

    @app.get("/api/webhooks")
    @require_api_key
    def list_webhooks() -> Any:
        """List webhook subscriptions."""
        hooks = webhook_store.list_all()
        return jsonify({"count": len(hooks), "webhooks": hooks})

    @app.delete("/api/webhooks/<hook_id>")
    @require_api_key
    def delete_webhook(hook_id: str) -> Any:
        """Remove a webhook subscription."""
        if not webhook_store.delete(hook_id):
            return jsonify({"error": f"Webhook '{hook_id}' not found"}), 404
        return jsonify({"status": "deleted", "id": hook_id})

    @app.get("/api/watcher")
    @require_api_key
    def watcher_status() -> Any:
        """Report whether the background inbox watcher is running."""
        return jsonify(watcher.status())

    @app.post("/api/watcher/<action>")
    @require_api_key
    def watcher_control(action: str) -> Any:
        """Start or stop the background inbox watcher."""
        action = action.lower()
        if action == "start":
            changed = watcher.start()
        elif action == "stop":
            changed = watcher.stop()
        else:
            return jsonify({"error": "action must be 'start' or 'stop'"}), 400
        return jsonify({"action": action, "changed": changed, **watcher.status()})

    @app.get("/api/verify/email")
    @require_api_key
    def verify_email_endpoint() -> Any:
        """Validate an email address: syntax, MX, disposable, role account."""
        email = (request.args.get("email") or "").strip()
        if not email:
            return jsonify({"error": "email is required"}), 400
        check_dns = request.args.get("dns", "true").lower() in {"1", "true", "yes"}
        return jsonify(verify.verify_email(email, check_dns=check_dns))

    @app.get("/api/verify/disposable")
    @require_api_key
    def verify_disposable_endpoint() -> Any:
        """Score a domain on how disposable it looks (0-100)."""
        domain = (request.args.get("domain") or request.args.get("email") or "").strip()
        if "@" in domain:
            domain = domain.rsplit("@", 1)[1]
        if not domain:
            return jsonify({"error": "domain is required"}), 400
        return jsonify(verify.is_disposable(domain))

    @app.get("/api/verify/phone")
    @require_api_key
    def verify_phone_endpoint() -> Any:
        """Validate and format a phone number."""
        number = (request.args.get("number") or request.args.get("phone") or "").strip()
        if not number:
            return jsonify({"error": "number is required"}), 400
        return jsonify(verify.verify_phone(number, region=request.args.get("country", "")))

    @app.get("/api/verify/bin")
    @require_api_key
    def verify_bin_endpoint() -> Any:
        """Identify a card network from its BIN, and Luhn-check a full number."""
        value = (request.args.get("bin") or request.args.get("card") or "").strip()
        if not value:
            return jsonify({"error": "bin is required"}), 400
        return jsonify(verify.lookup_bin(value))

    @app.get("/api/seo/audit")
    @require_api_key
    def seo_audit_endpoint() -> Any:
        """On-page SEO report for a URL: title, meta, headings, links, score."""
        url = (request.args.get("url") or "").strip()
        if not url:
            return jsonify({"error": "url is required"}), 400
        report = seo.audit(url)
        return (jsonify(report), 502) if report.get("error") else jsonify(report)

    @app.get("/api/seo/robots")
    @require_api_key
    def seo_robots_endpoint() -> Any:
        """Read a site's robots.txt and list its sitemaps."""
        url = (request.args.get("url") or "").strip()
        if not url:
            return jsonify({"error": "url is required"}), 400
        return jsonify(seo.robots_and_sitemap(url))

    @app.get("/api/docs")
    @limiter.exempt
    def api_docs() -> str:
        """Interactive Swagger UI for the API."""
        return render_template("docs.html")

    @app.get("/openapi.yaml")
    @limiter.exempt
    def openapi_spec() -> Any:
        """Serve the OpenAPI specification."""
        return send_from_directory(app.root_path, "openapi.yaml", mimetype="application/yaml")

    @app.errorhandler(429)
    def handle_rate_limit(_exc: Any) -> Any:
        return jsonify({"error": "Rate limit exceeded. Please try again shortly."}), 429

    return app


app = create_app()

if __name__ == "__main__":
    host = os.getenv("APP_HOST", "127.0.0.1")
    port = int(os.getenv("APP_PORT", "5000"))
    debug = os.getenv("APP_DEBUG", "false").lower() == "true"
    app.run(host=host, port=port, debug=debug)
