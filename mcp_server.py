#!/usr/bin/env python3
"""MCP server — lets an AI agent create aliases and read its own verification codes.

Speaks the Model Context Protocol over stdio with no extra dependencies, so any
MCP client (Claude Desktop, Claude Code, Cursor, custom agents) can sign up to a
service and complete email verification on its own.

Register it in your MCP client config:

    {
      "mcpServers": {
        "temp-gmail": {
          "command": "python",
          "args": ["/path/to/temp-gmail-api/mcp_server.py"],
          "env": { "TGMAIL_URL": "http://127.0.0.1:5000", "API_SECRET_KEY": "" }
        }
      }
    }
"""

from __future__ import annotations

import json
import os
import sys
from typing import Any, Dict

from cli import call

BASE = os.getenv("TGMAIL_URL", "http://127.0.0.1:5000")
API_KEY = os.getenv("API_SECRET_KEY", "")
PROTOCOL_VERSION = "2024-11-05"

TOOLS = [
    {
        "name": "create_alias",
        "description": (
            "Create a disposable email alias for a service and remember the mapping. "
            "Use this before signing a user up to a site."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "service": {"type": "string", "description": "Service name or domain"},
                "email": {"type": "string", "description": "Base Gmail address (optional)"},
                "mode": {"type": "string", "enum": ["plus", "dot"], "default": "plus"},
            },
            "required": ["service"],
        },
    },
    {
        "name": "wait_for_otp",
        "description": (
            "Wait for a verification email sent to an alias and return the OTP code "
            "or magic link. Call right after submitting a signup or login form."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "alias": {"type": "string"},
                "wait": {"type": "integer", "default": 60, "maximum": 120},
                "since": {"type": "string", "description": "ISO timestamp cutoff"},
            },
            "required": ["alias"],
        },
    },
    {
        "name": "list_messages",
        "description": "List recent inbox messages, optionally filtered by alias or sender.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "to": {"type": "string"},
                "from": {"type": "string"},
                "unread": {"type": "boolean", "default": False},
                "limit": {"type": "integer", "default": 10},
            },
        },
    },
    {
        "name": "check_leaks",
        "description": "Report aliases that received mail from a sender unrelated to the "
                       "service they were created for (i.e. the service leaked the address).",
        "inputSchema": {
            "type": "object",
            "properties": {"limit": {"type": "integer", "default": 100}},
        },
    },
    {
        "name": "alias_stats",
        "description": "Per-alias health report with a healthy/watch/retire verdict.",
        "inputSchema": {
            "type": "object",
            "properties": {"limit": {"type": "integer", "default": 100}},
        },
    },
]


def _run_tool(name: str, args: Dict[str, Any]) -> Any:
    if name == "create_alias":
        service = args.get("service", "")
        result = call(
            "/api/aliases", BASE, API_KEY,
            params={"email": args.get("email", ""), "mode": args.get("mode", "plus"),
                    "count": 1, "tag": service, "random": "true"},
        )
        alias = (result.get("aliases") or [None])[0]
        if not alias:
            return result
        call("/api/aliases/register", BASE, API_KEY, method="POST",
             body={"alias": alias, "service": service})
        return {"alias": alias, "service": service, "registered": True}

    if name == "wait_for_otp":
        return call("/api/otp", BASE, API_KEY, params={
            "to": args.get("alias", ""),
            "wait": min(int(args.get("wait", 60)), 120),
            "since": args.get("since", ""),
        })

    if name == "list_messages":
        return call("/api/messages", BASE, API_KEY, params={
            "to": args.get("to", ""), "from": args.get("from", ""),
            "unread": args.get("unread", False), "limit": args.get("limit", 10),
        })

    if name == "check_leaks":
        return call("/api/leaks", BASE, API_KEY, params={"limit": args.get("limit", 100)})

    if name == "alias_stats":
        return call("/api/aliases/stats", BASE, API_KEY, params={"limit": args.get("limit", 100)})

    return {"error": f"Unknown tool '{name}'"}


def handle(message: Dict[str, Any]) -> Dict[str, Any] | None:
    """Handle one JSON-RPC message; return a response, or None for notifications."""
    method = message.get("method")
    msg_id = message.get("id")

    if method == "initialize":
        result: Any = {
            "protocolVersion": PROTOCOL_VERSION,
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "temp-gmail-api", "version": "1.2.0"},
        }
    elif method == "tools/list":
        result = {"tools": TOOLS}
    elif method == "tools/call":
        params = message.get("params") or {}
        payload = _run_tool(params.get("name", ""), params.get("arguments") or {})
        result = {
            "content": [{"type": "text", "text": json.dumps(payload, indent=2, default=str)}],
            "isError": bool(isinstance(payload, dict) and payload.get("error")),
        }
    elif method == "ping":
        result = {}
    elif msg_id is None:
        return None  # notification, nothing to answer
    else:
        return {"jsonrpc": "2.0", "id": msg_id,
                "error": {"code": -32601, "message": f"Method not found: {method}"}}

    if msg_id is None:
        return None
    return {"jsonrpc": "2.0", "id": msg_id, "result": result}


def main() -> int:
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            message = json.loads(line)
        except json.JSONDecodeError:
            continue
        try:
            response = handle(message)
        except Exception as exc:  # never kill the server on one bad call
            response = {"jsonrpc": "2.0", "id": message.get("id"),
                        "error": {"code": -32603, "message": str(exc)}}
        if response is not None:
            sys.stdout.write(json.dumps(response) + "\n")
            sys.stdout.flush()
    return 0


if __name__ == "__main__":
    sys.exit(main())
