# Copyright 2025 Softwell S.r.l.
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     https://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Contract: in the multi-account mode each member acts only on their own session."""

import json
from unittest.mock import patch

import httpx
import pytest
from cryptography.fernet import Fernet, InvalidToken
from kajenn import AsgiServer, AuthApplicationBase
from kajenn.exceptions import HTTPException, HTTPForbidden, HTTPUnauthorized

from kajenn_bot_application import TelegramAccountApplication
from kajenn_bot_application.account_store import _AccountStore, _member_store
from examples.telegram_account_multi.config import TelegramMembersConfiguration
from tests.account.support import CHAT, OTHER, FakeTelegram
from tests.lifecycle_support import announce_ready, start_application
from tests.storage_support import site_mounts

TAGS = {
    "alice": ["SOFTWELL_MEMBER"],
    "bob": ["SOFTWELL_MEMBER"],
    "carol": ["SOFTWELL_MEMBER"],
    "root": ["admin"],
    "stranger": ["reader"],
}
CEILING = {"operations": ["send_text", "get_chats", "get_audit_log"],
           "chats": {"*": ["read", "write"], str(OTHER): ["read"]}}


class MemberIdentity(AuthApplicationBase):
    def verify_credential(self, credential: str) -> dict:
        name = credential.removeprefix("Bearer ")
        if name not in TAGS:
            raise HTTPUnauthorized("invalid credential")
        return {"identity": name, "group": None, "tags": TAGS[name], "data": {}, "valid_until": None}


def build_server(tmp_path, key, **settings):
    options = {
        "code": "telegram",
        "api_id": 123,
        "api_hash": "private-api-hash",
        "encryption_key": key,
        "mode": "multi",
        "sessions_path": str(tmp_path / "sessions"),
        "member_tag": "SOFTWELL_MEMBER",
        "max_accounts": 2,
        "policy": CEILING,
        "client_factory": FakeTelegram,
    }
    options.update(settings)
    return AsgiServer(
        applications=[MemberIdentity, (TelegramAccountApplication, options)],
        storage=site_mounts(tmp_path),
        plugins={"openapi": True},
    )


class Member:
    def __init__(self, http, name):
        self.http = http
        self.name = name

    async def rest(self, path, **body):
        return await self.http.post(f"/telegram/{path}", json=body,
                                    headers={"Authorization": f"Bearer {self.name}"})

    async def mcp(self, method, params=None):
        response = await self.http.post(
            "/telegram/_meta/mcp",
            headers={"Authorization": f"Bearer {self.name}"},
            json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}},
        )
        return response.json()

    async def tool(self, name, **arguments):
        tool = f"_account.{name}"
        return await self.mcp("tools/call", {"name": tool, "arguments": arguments})

    async def login(self):
        assert (await self.rest("_self/start_login", phone="+39123456789")).json() == {
            "state": "code_required"}
        response = await self.rest("_self/complete_login", code="12345")
        assert response.json()["state"] == "authorized"


@pytest.fixture
async def site(tmp_path):
    key = Fernet.generate_key().decode()
    server = build_server(tmp_path, key)
    app = server.applications["telegram"]
    await announce_ready(server)
    await start_application(app)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=server), base_url="https://test"
    ) as http:
        yield app, http, key
    await app.on_shutdown()


async def test_login_is_rest_only_and_limited_to_members(site):
    app, http, key = site
    alice, stranger = Member(http, "alice"), Member(http, "stranger")
    names = {tool["name"].removeprefix("_account.") for tool in (await alice.mcp("tools/list"))["result"]["tools"]}
    assert "send_text" in names
    assert not {"start_login", "complete_login", "set_policy", "revoke_session"} & names
    assert (await stranger.mcp("tools/list"))["result"]["tools"] == []
    assert (await stranger.rest("_self/start_login", phone="+39123456789")).status_code == 403
    assert (await stranger.rest("_account/get_status")).status_code == 403
    status = await alice.rest("_account/get_status")
    assert status.json()["authorized"] is False
    assert (await alice.rest("_self/start_login", phone="not-a-phone")).status_code == 400
    assert not (app.sessions_path / "index.enc").exists()
    assert (await alice.rest("_account/get_status")).json()["authorized"] is False
    await alice.login()
    assert (await alice.rest("_account/get_status")).json()["account"]["id"] == 7
    assert (await http.get("/telegram/_self/get_policy",
                           headers={"Authorization": "Bearer alice"})).status_code == 405
    schema = (await alice.rest("_meta/api/schema_json")).json()
    assert "/_self/start_login" in json.dumps(schema)
    assert key not in json.dumps(schema) and "private-api-hash" not in json.dumps(schema)


async def test_each_member_uses_only_their_own_session(site):
    app, http, _ = site
    alice, bob = Member(http, "alice"), Member(http, "bob")
    await alice.login()
    result = await alice.tool("send_text", chat_id=CHAT, text="from alice")
    assert result["result"].get("isError") is not True
    with app.member("alice"):
        alice_client = app.client
        assert any(call[0] == "send" and call[2] == "from alice" for call in alice_client.calls)
    assert (await bob.rest("_account/send_text", chat_id=CHAT, text="no")).status_code == 409
    assert (await bob.rest("_account/get_status")).json()["authorized"] is False
    await bob.login()
    assert (await bob.rest("_account/send_text", chat_id=CHAT, text="from bob")).status_code == 200
    with app.member("bob"):
        assert app.client is not alice_client
        assert not any(call[0] == "send" and call[2] == "from alice" for call in app.client.calls)
    assert [call[2] for call in alice_client.calls if call[0] == "send"] == ["from alice"]


async def test_administrator_cannot_operate_or_log_in_for_a_member(site):
    app, http, _ = site
    root = Member(http, "root")
    await Member(http, "alice").login()
    assert (await root.rest("_account/send_text", chat_id=CHAT, text="x")).status_code == 403
    assert (await root.rest("_account/get_messages", chat_id=CHAT)).status_code == 403
    assert (await root.rest("_self/start_login", phone="+39123456789")).status_code == 403
    assert (await root.mcp("tools/list"))["result"]["tools"] == []
    sessions = (await root.rest("_admin/get_sessions")).json()["items"]
    assert [(item["identity"], item["authorized"]) for item in sessions] == [("alice", True)]
    assert (await Member(http, "alice").rest("_admin/get_sessions")).status_code == 403


async def test_member_policy_stays_under_the_ceiling(site):
    app, http, _ = site
    alice, root = Member(http, "alice"), Member(http, "root")
    await alice.login()
    policy = (await alice.rest("_self/get_policy")).json()
    assert policy == {"policy": CEILING, "ceiling": CEILING}
    reduced = {"operations": ["get_chats"], "chats": {str(CHAT): ["read"]}}
    assert (await alice.rest("_self/set_policy", policy=reduced)).json() == reduced
    assert (await alice.rest("_account/send_text", chat_id=CHAT, text="x")).status_code == 403
    for wider in (
        {"operations": ["*"], "chats": {}},
        {"operations": ["create_group"], "chats": {}},
        {"operations": [], "chats": {str(CHAT): ["admin"]}},
        {"operations": [], "chats": {"*": ["write"]}},
        {"operations": [], "chats": {str(OTHER): ["write"]}},
    ):
        assert (await alice.rest("_self/set_policy", policy=wider)).status_code == 403
    assert (await alice.rest("_self/set_policy", policy=CEILING)).status_code == 200
    granted = {"operations": ["*"], "chats": {"*": ["read", "write", "admin"]}}
    response = await root.rest("_admin/set_policy", identity="alice", policy=granted)
    assert response.json() == {"policy": granted, "ceiling": granted}
    assert (await alice.rest("_account/create_group", title="Team")).status_code == 200
    assert (await root.rest("_admin/get_policy", identity="nobody")).status_code == 404
    assert (await alice.rest("_admin/set_policy", identity="alice",
                             policy=granted)).status_code == 403


async def test_revocation_by_member_and_by_administrator(site):
    app, http, _ = site
    alice, bob, root = Member(http, "alice"), Member(http, "bob"), Member(http, "root")
    await alice.login()
    await bob.login()
    assert (await alice.rest("_self/revoke_session")).json() == {"authorized": False}
    assert (await alice.rest("_account/get_status")).json()["authorized"] is False
    assert (await bob.rest("_account/get_status")).json()["authorized"] is True
    assert (await root.rest("_admin/revoke_session", identity="bob")).json() == {
        "authorized": False}
    assert (await bob.rest("_account/send_text", chat_id=CHAT, text="x")).status_code == 409
    await alice.login()
    assert (await alice.rest("_account/get_status")).json()["authorized"] is True


async def test_audit_is_separate_for_each_member(site):
    app, http, _ = site
    alice, bob, root = Member(http, "alice"), Member(http, "bob"), Member(http, "root")
    await alice.login()
    await bob.login()
    await alice.rest("_account/send_text", chat_id=CHAT, text="a")
    await bob.rest("_account/get_chats")
    alice_log = (await alice.rest("_account/get_audit_log")).json()["items"]
    assert {item["actor"] for item in alice_log} == {"alice"}
    assert {item["operation"] for item in alice_log} == {"send_text"}
    bob_log = (await bob.rest("_account/get_audit_log")).json()["items"]
    assert {item["operation"] for item in bob_log} == {"get_chats"}
    admin_log = (await root.rest("_admin/get_audit_log", identity="alice")).json()["items"]
    assert [item["outcome"] for item in admin_log] == ["started", "returned"]
    assert (await bob.rest("_admin/get_audit_log", identity="alice")).status_code == 403


async def test_login_requests_are_limited_and_codes_expire(site):
    app, http, _ = site
    alice = Member(http, "alice")
    for _ in range(5):
        response = await alice.rest("_self/start_login", phone="+39123456789")
        assert response.status_code == 200
    response = await alice.rest("_self/start_login", phone="+39123456789")
    assert response.status_code == 429
    assert int(response.headers["retry-after"]) > 0
    clock = 1000.0
    with patch("kajenn_bot_application.telegram_account.time.monotonic", lambda: clock):
        with app.member("bob"):
            await app.start_login("+39123456789")
        clock += 601
        with app.member("bob"):
            with pytest.raises(HTTPException) as failure:
                await app.complete_login(code="12345")
            assert failure.value.status == 400
            assert (await app.get_status())["authorized"] is False


async def test_sessions_survive_restart_with_separate_keys(site, tmp_path):
    app, http, key = site
    alice, bob = Member(http, "alice"), Member(http, "bob")
    await alice.login()
    await bob.login()
    with app.member("alice"):
        alice_path = app.session.path
    with app.member("bob"):
        bob_path = app.session.path
    assert alice_path != bob_path
    assert "alice" not in alice_path.name and "bob" not in bob_path.name
    assert b"alice" not in alice_path.read_bytes()
    await app.on_shutdown()
    _, bob_key = _member_store(app.sessions_path, key, "bob")
    with pytest.raises(InvalidToken):
        _AccountStore(alice_path, bob_key).open()
    await start_application(app)
    assert (await alice.rest("_account/get_status")).json()["authorized"] is True
    assert (await bob.rest("_account/send_text", chat_id=CHAT, text="x")).status_code == 200
    assert (await Member(http, "carol").rest(
        "_self/start_login", phone="+39123456789")).status_code == 409


async def test_a_failed_member_session_does_not_stop_other_members(site):
    app, http, key = site
    alice, bob, root = Member(http, "alice"), Member(http, "bob"), Member(http, "root")
    await alice.login()
    await bob.login()
    with app.member("alice"):
        alice_path = app.session.path
    await app.on_shutdown()
    alice_path.write_bytes(b"not a Fernet token")
    await start_application(app)
    assert (await bob.rest("_account/send_text", chat_id=CHAT, text="x")).status_code == 200
    assert (await alice.rest("_account/send_text", chat_id=CHAT, text="x")).status_code == 503
    sessions = (await root.rest("_admin/get_sessions")).json()["items"]
    assert [(item["identity"], item["authorized"], item["failed"]) for item in sessions] == [
        ("alice", False, "InvalidToken"), ("bob", True, None)]
    # A new login retries the session; the corrupt state fails again.
    response = await alice.rest("_self/start_login", phone="+39123456789")
    assert response.status_code == 503
    # The failed member still holds a slot until an administrator deletes the session.
    assert (await Member(http, "carol").rest(
        "_self/start_login", phone="+39123456789")).status_code == 409
    assert (await root.rest("_admin/delete_session", identity="alice")).json() == {
        "identity": "alice", "deleted": True}
    assert not alice_path.exists()
    await alice.login()
    assert (await alice.rest("_account/send_text", chat_id=CHAT, text="y")).status_code == 200


async def test_administrator_deletes_a_member_session_and_frees_its_slot(site):
    app, http, key = site
    alice, bob, root = Member(http, "alice"), Member(http, "bob"), Member(http, "root")
    carol = Member(http, "carol")
    await alice.login()
    await bob.login()
    with app.member("alice"):
        alice_client = app.client
        alice_path = app.session.path
        journal_path = app.session.journal_path
    assert (await carol.rest("_self/start_login", phone="+39123456789")).status_code == 409
    assert (await alice.rest("_admin/delete_session", identity="bob")).status_code == 403
    assert (await root.rest("_admin/delete_session", identity="nobody")).status_code == 404
    response = await root.rest("_admin/delete_session", identity="alice")
    assert response.json() == {"identity": "alice", "deleted": True}
    assert ("logout",) in alice_client.calls
    assert not alice_path.exists() and not journal_path.exists()
    assert not alice_path.with_name(alice_path.name + ".lock").exists()
    sessions = (await root.rest("_admin/get_sessions")).json()["items"]
    assert [item["identity"] for item in sessions] == ["bob"]
    await carol.login()
    await app.on_shutdown()
    await start_application(app)
    sessions = (await root.rest("_admin/get_sessions")).json()["items"]
    assert [item["identity"] for item in sessions] == ["bob", "carol"]


async def test_failed_logout_stops_the_deletion(site):
    app, http, _ = site
    alice, root = Member(http, "alice"), Member(http, "root")
    await alice.login()
    with app.member("alice"):
        client = app.client
        path = app.session.path

    async def refused_logout():
        return False

    client.log_out = refused_logout
    assert (await root.rest("_admin/delete_session", identity="alice")).status_code == 503
    assert path.exists()
    assert (await alice.rest("_account/get_status")).json()["authorized"] is True


async def test_lower_site_ceiling_clears_member_grants(tmp_path):
    key = Fernet.generate_key().decode()
    server = build_server(tmp_path, key)
    app = server.applications["telegram"]
    await start_application(app)
    with app.member("alice"):
        await app.start_login("+39123456789")
        await app.complete_login(code="12345")
        assert app.policy == CEILING
    await app.on_shutdown()
    lower = {"operations": ["get_chats"], "chats": {"*": ["read"]}}
    server = build_server(tmp_path, key, policy=lower)
    app = server.applications["telegram"]
    await start_application(app)
    try:
        with app.member("alice"):
            assert app.policy == {"operations": [], "chats": {}}
            assert (await app.get_status())["authorized"] is True
            with pytest.raises(HTTPForbidden):
                await app.get_chats()
            assert await app.set_policy(lower) == lower
            assert (await app.get_chats())["items"]
    finally:
        await app.on_shutdown()


async def test_multi_mode_requires_a_member_and_its_settings(tmp_path):
    key = Fernet.generate_key().decode()
    app = build_server(tmp_path, key).applications["telegram"]
    await start_application(app)
    try:
        with pytest.raises(HTTPForbidden):
            await app.get_status()
        with pytest.raises(HTTPException) as failure:
            with app.member("alice"):
                await app.send_text(CHAT, "x")
        assert failure.value.status == 409
    finally:
        await app.on_shutdown()
    for settings in ({"sessions_path": None}, {"member_tag": "a|b"}, {"max_accounts": 0},
                     {"mode": "other"}):
        app = build_server(tmp_path, key, **settings).applications["telegram"]
        with pytest.raises(ValueError):
            await start_application(app)


async def test_example_grammar_configures_the_multi_account_mode(tmp_path, monkeypatch):
    for name, value in {
        "KAJENN_TELEGRAM_API_ID": "123",
        "KAJENN_TELEGRAM_API_HASH": "private-api-hash",
        "KAJENN_TELEGRAM_ACCOUNT_KEY": Fernet.generate_key().decode(),
        "KAJENN_TELEGRAM_SESSIONS": str(tmp_path / "sessions"),
        "KAJENN_TELEGRAM_ADMIN_TOKEN": "admin-token",
        "KAJENN_TELEGRAM_MEMBER_TOKENS": "alice:alice-token,bob:bob-token",
    }.items():
        monkeypatch.setenv(name, value)
    server = AsgiServer(config=TelegramMembersConfiguration, storage=site_mounts(tmp_path))
    await announce_ready(server)
    app = server.applications["telegram"]
    with patch.object(app, "_factory", FakeTelegram):
        await start_application(app)
        try:
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=server), base_url="https://test"
            ) as http:
                for token in ("alice-token", "bob-token"):
                    headers = {"Authorization": f"Bearer {token}"}
                    response = await http.post("/telegram/_self/start_login",
                                               json={"phone": "+39123456789"}, headers=headers)
                    assert response.json() == {"state": "code_required"}
                    response = await http.post("/telegram/_self/complete_login",
                                               json={"code": "12345"}, headers=headers)
                    assert response.json()["state"] == "authorized"
                response = await http.post("/telegram/_admin/get_sessions", json={},
                                           headers={"Authorization": "Bearer admin-token"})
                assert [item["identity"] for item in response.json()["items"]] == ["alice", "bob"]
                response = await http.post("/telegram/_self/get_policy", json={},
                                           headers={"Authorization": "Bearer alice-token"})
                assert response.json()["ceiling"]["operations"] == [
                    "get_contacts", "request_message"]
        finally:
            await app.on_shutdown()


async def test_live_isolation(site):
    import asyncio
    from telethon import events, types

    app, http, _ = site
    queues = {}
    subscriptions = {}
    for name in ("alice", "bob"):
        await Member(http, name).login()
        await app.set_member_policy(name, {"operations": ["get_events"], "chats": {"*": ["read"]}})
        with app.member(name):
            queues[name] = asyncio.Queue()
            subscriptions[name] = await app.subscribe_events(queues[name].put)
    with app.member("alice"):
        await app.unsubscribe_events(subscriptions["bob"]["id"])
        event = events.MessageDeleted.Event([1], peer=types.PeerChannel(100))
        event._client = app.client
    with app.member("bob"):
        await app._record_event(event)
        assert not (await app.get_events())["items"]
        assert subscriptions["bob"]["id"] in app.session.listeners
    assert (await asyncio.wait_for(queues["alice"].get(), 2))["message_id"] == 1
    assert queues["bob"].empty()
    for name in queues:
        with app.member(name):
            await app.unsubscribe_events(subscriptions[name]["id"])
