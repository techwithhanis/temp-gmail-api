#!/usr/bin/env python3
"""tgmail — command line client for the Temp-Gmail Alias & Inbox API.

Examples:
    python cli.py alias netflix                 # make + register an alias for netflix
    python cli.py otp netflix --wait 60         # wait for the signup code
    python cli.py inbox --unread
    python cli.py leaks
    python cli.py stats
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Dict, Optional

DEFAULT_BASE = os.getenv("TGMAIL_URL", "http://127.0.0.1:5000")


def call(
    path: str,
    base: str,
    api_key: str = "",
    method: str = "GET",
    params: Optional[Dict[str, Any]] = None,
    body: Optional[Dict[str, Any]] = None,
) -> Any:
    """Make one API request and return the decoded JSON."""
    url = base.rstrip("/") + path
    if params:
        clean = {k: v for k, v in params.items() if v not in (None, "", False)}
        if clean:
            url += "?" + urllib.parse.urlencode(clean)

    data = json.dumps(body).encode() if body is not None else None
    headers = {"Accept": "application/json"}
    if data:
        headers["Content-Type"] = "application/json"
    if api_key:
        headers["X-API-Key"] = api_key

    request = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=180) as response:
            return json.loads(response.read().decode() or "{}")
    except urllib.error.HTTPError as exc:
        try:
            return json.loads(exc.read().decode())
        except Exception:
            return {"error": f"HTTP {exc.code}"}
    except urllib.error.URLError as exc:
        return {"error": f"Cannot reach {base} ({exc.reason}). Is the server running?"}


def _print(payload: Any, raw: bool) -> int:
    if raw or not isinstance(payload, dict):
        print(json.dumps(payload, indent=2))
    return 1 if isinstance(payload, dict) and payload.get("error") else 0


def cmd_alias(args: argparse.Namespace) -> int:
    result = call(
        "/api/aliases",
        args.base,
        args.key,
        params={"email": args.email, "mode": args.mode, "count": 1, "tag": args.service,
                "random": "true"},
    )
    if result.get("error"):
        return _print(result, True)

    alias = (result.get("aliases") or [None])[0]
    if not alias:
        return _print({"error": "No alias generated"}, True)

    if not args.no_register:
        call(
            "/api/aliases/register",
            args.base,
            args.key,
            method="POST",
            body={"alias": alias, "service": args.service, "note": args.note or ""},
        )

    if args.raw:
        return _print({"alias": alias, "service": args.service}, True)
    print(alias)
    return 0


def cmd_otp(args: argparse.Namespace) -> int:
    result = call(
        "/api/otp",
        args.base,
        args.key,
        params={"to": args.alias, "wait": args.wait, "since": args.since, "from": args.sender},
    )
    if args.raw or result.get("error"):
        return _print(result, True)
    if result.get("code"):
        print(result["code"])
    elif result.get("magic_link"):
        print(result["magic_link"])
    return 0


def cmd_inbox(args: argparse.Namespace) -> int:
    result = call(
        "/api/messages",
        args.base,
        args.key,
        params={"to": args.to, "from": args.sender, "unread": args.unread, "limit": args.limit},
    )
    if args.raw or result.get("error"):
        return _print(result, True)
    for message in result.get("messages", []):
        flag = " " if message.get("seen") else "*"
        print(f"{flag} {message.get('uid'):>6}  {message.get('from','')[:32]:32}  "
              f"{(message.get('subject') or '')[:60]}")
    return 0


def cmd_leaks(args: argparse.Namespace) -> int:
    result = call("/api/leaks", args.base, args.key, params={"limit": args.limit})
    if args.raw or result.get("error"):
        return _print(result, True)
    leaks = result.get("leaks", [])
    if not leaks:
        print(f"No leaks found in {result.get('scanned', 0)} messages.")
        return 0
    for leak in leaks:
        print(f"! {leak['alias']} (given to {leak['registered_to']}) "
              f"got mail from {leak['sender_domain']} — {leak.get('subject','')[:50]}")
    return 0


def cmd_stats(args: argparse.Namespace) -> int:
    result = call("/api/aliases/stats", args.base, args.key, params={"limit": args.limit})
    if args.raw or result.get("error"):
        return _print(result, True)
    print(f"{'ALIAS':40} {'SERVICE':16} {'MAIL':>5} {'LEAKS':>6}  VERDICT")
    for row in result.get("aliases", []):
        print(f"{row['alias'][:40]:40} {str(row['service'])[:16]:16} "
              f"{row['messages']:>5} {row['leaks']:>6}  {row['verdict']}")
    return 0


def cmd_watch(args: argparse.Namespace) -> int:
    if args.url:
        created = call(
            "/api/webhooks",
            args.base,
            args.key,
            method="POST",
            body={"url": args.url, "alias": args.alias or ""},
        )
        if created.get("error"):
            return _print(created, True)
        print(f"Webhook {created['id']} -> {created['url']}")
        print(f"Signing secret: {created['secret']}")
    result = call(f"/api/watcher/{'stop' if args.stop else 'start'}", args.base, args.key,
                  method="POST")
    return _print(result, True)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="tgmail", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--base", default=DEFAULT_BASE, help="API base URL")
    parser.add_argument("--key", default=os.getenv("API_SECRET_KEY", ""), help="X-API-Key")
    parser.add_argument("--raw", action="store_true", help="print raw JSON")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("alias", help="generate and register an alias for a service")
    p.add_argument("service", help="service name or domain, e.g. netflix.com")
    p.add_argument("--email", default="", help="base Gmail address (defaults to server config)")
    p.add_argument("--mode", default="plus", choices=["plus", "dot"])
    p.add_argument("--note", default="")
    p.add_argument("--no-register", action="store_true")
    p.set_defaults(func=cmd_alias)

    p = sub.add_parser("otp", help="wait for and print the newest OTP code")
    p.add_argument("alias", help="alias address to watch")
    p.add_argument("--wait", type=int, default=60)
    p.add_argument("--since", default="")
    p.add_argument("--sender", default="")
    p.set_defaults(func=cmd_otp)

    p = sub.add_parser("inbox", help="list recent messages")
    p.add_argument("--to", default="")
    p.add_argument("--sender", default="")
    p.add_argument("--unread", action="store_true")
    p.add_argument("--limit", type=int, default=20)
    p.set_defaults(func=cmd_inbox)

    p = sub.add_parser("leaks", help="show which services leaked your address")
    p.add_argument("--limit", type=int, default=100)
    p.set_defaults(func=cmd_leaks)

    p = sub.add_parser("stats", help="per-alias health report")
    p.add_argument("--limit", type=int, default=100)
    p.set_defaults(func=cmd_stats)

    p = sub.add_parser("watch", help="start/stop the watcher and manage webhooks")
    p.add_argument("--url", default="", help="webhook URL to subscribe")
    p.add_argument("--alias", default="", help="only notify for this alias")
    p.add_argument("--stop", action="store_true")
    p.set_defaults(func=cmd_watch)

    return parser


def main(argv: Optional[list] = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
