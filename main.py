"""TechWithHanish — Gmail Alias & IMAP Inbox API."""

from __future__ import annotations

import os
from functools import wraps
from typing import Any, Callable

from dotenv import load_dotenv
from flask import Flask, jsonify, render_template, request
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address

from services.alias_generator import (
    AliasValidationError,
    generate_dot_aliases,
    generate_plus_alias,
)
from services.imap_client import GmailImapService, ImapConfigError, ImapSettings


def create_app(imap_service: GmailImapService | None = None) -> Flask:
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
