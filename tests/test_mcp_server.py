"""Tests for the MCP stdio server."""

from __future__ import annotations

import json

import mcp_server


def _request(method: str, params=None, msg_id=1):
    message = {"jsonrpc": "2.0", "id": msg_id, "method": method}
    if params is not None:
        message["params"] = params
    return mcp_server.handle(message)


def test_initialize_returns_protocol_and_server_info():
    response = _request("initialize")
    assert response["result"]["protocolVersion"]
    assert response["result"]["serverInfo"]["name"] == "temp-gmail-api"


def test_tools_list_exposes_expected_tools():
    names = {tool["name"] for tool in _request("tools/list")["result"]["tools"]}
    assert {"create_alias", "wait_for_otp", "list_messages", "check_leaks"} <= names


def test_every_tool_declares_a_schema():
    for tool in mcp_server.TOOLS:
        assert tool["description"]
        assert tool["inputSchema"]["type"] == "object"


def test_notifications_get_no_response():
    assert mcp_server.handle({"jsonrpc": "2.0", "method": "notifications/initialized"}) is None


def test_unknown_method_returns_error():
    response = _request("does/not/exist")
    assert response["error"]["code"] == -32601


def test_tools_call_routes_to_api(monkeypatch):
    monkeypatch.setattr(
        mcp_server, "call", lambda *a, **k: {"code": "123456", "magic_link": None}
    )
    response = _request("tools/call", {"name": "wait_for_otp", "arguments": {"alias": "a@b.com"}})
    payload = json.loads(response["result"]["content"][0]["text"])
    assert payload["code"] == "123456"
    assert response["result"]["isError"] is False


def test_tools_call_marks_errors(monkeypatch):
    monkeypatch.setattr(mcp_server, "call", lambda *a, **k: {"error": "boom"})
    response = _request("tools/call", {"name": "check_leaks", "arguments": {}})
    assert response["result"]["isError"] is True


def test_unknown_tool_is_reported():
    response = _request("tools/call", {"name": "nope", "arguments": {}})
    assert response["result"]["isError"] is True
