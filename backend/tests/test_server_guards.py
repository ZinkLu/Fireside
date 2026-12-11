"""Host and origin validation, owner credentials and authentication limits."""

import pytest
from fastapi.testclient import TestClient
from fireside_cli.main import _mask_secrets
from fireside_server.app import create_app
from fireside_bootstrap.config import load_settings

API = "/api/v1"
_TEST_SETTINGS = {"model": "test", "server": {"realtime": {"heartbeat_s": 0.2}}}


def make_client(tmp_path, overrides=None):
    cfg = load_settings([], home=tmp_path, overrides={**_TEST_SETTINGS, **(overrides or {})})
    app = create_app(cfg)
    return TestClient(app, base_url="http://localhost")


def test_cross_site_write_is_refused(client):
    headers = {"Origin": "https://evil.example"}
    assert client.post(f"{API}/play/samples/spring-pavilion", headers=headers).status_code == 403
    assert client.post(f"{API}/play/samples/spring-pavilion", headers={"Origin": "null"}).status_code == 403
    assert client.post(f"{API}/play/samples/spring-pavilion", headers={"Origin": "http://localhost"}).status_code == 201
    assert client.get(f"{API}/games", headers={"Origin": "https://evil.example"}).status_code == 200


def test_rebound_host_is_refused(client):
    assert client.get(f"{API}/games", headers={"Host": "evil.example"}).status_code == 403
    assert client.get(f"{API}/games", headers={"Host": "127.0.0.1:8000"}).status_code == 200


def test_allowed_origins_and_hosts_extend_the_gate(tmp_path):
    overrides = {
        "server": {
            "realtime": {"allowed_origins": ["https://friend.example"]},
            "allowed_hosts": ["fireside.example"],
        }
    }
    with make_client(tmp_path, overrides) as c:
        assert (
            c.post(f"{API}/play/samples/spring-pavilion", headers={"Origin": "https://friend.example"}).status_code
            == 201
        )
        assert c.get(f"{API}/games", headers={"Host": "fireside.example"}).status_code == 200
        assert c.get(f"{API}/games", headers={"Host": "other.example"}).status_code == 403


def test_websocket_refuses_rebound_host(client):
    with client.websocket_connect(
        "/api/v1/ws", headers={"host": "evil.example", "origin": "http://evil.example"}
    ) as ws:
        message = ws.receive()
        assert message["type"] == "websocket.close"
        assert message["code"] == 4403


def test_chunked_body_over_limit_is_refused(tmp_path):
    with make_client(tmp_path, {"server": {"max_upload_mb": 1}}) as c:

        def chunks():
            for _ in range(64):
                yield b"x" * 65536

        response = c.post(
            f"{API}/invites/whatever/claim",
            content=chunks(),
            headers={"Content-Type": "application/json"},
        )
        assert response.status_code == 413
        assert response.json()["code"] == "E_PAYLOAD_TOO_LARGE"


def test_fireside_token_env_is_honored(tmp_path, monkeypatch):
    monkeypatch.setenv("FIRESIDE_TOKEN", "123456")
    cfg = load_settings([], home=tmp_path, overrides=_TEST_SETTINGS)
    assert cfg.access.token == "123456" and cfg.server.token == "123456"
    with TestClient(create_app(cfg), base_url="http://localhost") as c:
        assert c.get(f"{API}/games").status_code == 401, "Owner access requires the configured token"
        assert c.get(f"{API}/games", headers={"Authorization": "Bearer 123456"}).status_code == 200
        assert c.get(f"{API}/games", headers={"Authorization": "Bearer wrong"}).status_code == 401


def test_numeric_token_in_yaml_is_text(tmp_path):
    cfg = load_settings([], home=tmp_path, overrides={**_TEST_SETTINGS, "access": {"token": 123456}})
    assert cfg.access.token == "123456"


def test_public_base_url_follows_bind_and_port(tmp_path):
    cfg = load_settings([], home=tmp_path, overrides={**_TEST_SETTINGS, "server": {"port": 9123}})
    assert cfg.access.public_base_url == "http://127.0.0.1:9123"
    cfg = load_settings(
        [], home=tmp_path, overrides={**_TEST_SETTINGS, "access": {"public_base_url": "https://fireside.example"}}
    )
    assert cfg.access.public_base_url == "https://fireside.example"


def test_config_show_masks_secrets():
    masked = _mask_secrets({"access": {"token": "abc"}, "server": {"token": "abc"}, "llm": {"providers": []}})
    assert masked["access"]["token"] == "***" and masked["server"]["token"] == "***"
    assert _mask_secrets({"access": {"token": None}})["access"]["token"] is None


def test_kicking_a_guest_revokes_the_session(client):
    version = client.post(f"{API}/play/samples/spring-pavilion").json()["module_version_id"]
    lobby = client.get(f"{API}/module-versions/{version}/lobby").json()
    seats = [
        {"entity_id": s["entity_id"], "occupant": "me" if i == 0 else "open" if i == 1 else "ai"}
        for i, s in enumerate(lobby["seats"])
    ]
    detail = client.post(f"{API}/module-versions/{version}/games", json={"seats": seats}).json()
    gid = detail["id"]
    seat = next(s for s in detail["seats"] if s["waiting_for_player"])
    url = client.post(f"{API}/games/{gid}/seats/{seat['id']}/invites", json={}).json()["url"]
    token = url.rsplit("/", 1)[-1]
    guest = client.post(f"{API}/invites/{token}/claim", json={"display_name": "Friend"}).json()["token"]
    headers = {"Authorization": f"Bearer {guest}"}
    assert client.get(f"{API}/me", headers=headers).status_code == 200
    kicked = client.put(f"{API}/games/{gid}/seats/{seat['id']}/occupant", json={"occupant": "ai"})
    assert kicked.status_code == 200, kicked.text
    assert client.get(f"{API}/me", headers=headers).status_code == 401, (
        "Removing the guest immediately revokes the session"
    )


def test_health_stays_open(client):
    assert client.get(f"{API}/health").status_code == 200


def test_authed_read_does_not_take_write_lock(client):
    import sqlite3

    assert client.get(f"{API}/me").status_code == 200
    holder = sqlite3.connect(client.container.db_path, timeout=0.2)
    try:
        holder.execute("BEGIN IMMEDIATE")
        holder.execute("CREATE TABLE IF NOT EXISTS _lock_probe (x INTEGER)")
        resp = client.get(f"{API}/me")
        assert resp.status_code == 200, resp.text
    finally:
        holder.rollback()
        holder.close()


def test_lan_bind_allows_ip_hosts_and_websocket(tmp_path):
    cfg = load_settings(
        [],
        home=tmp_path,
        overrides={**_TEST_SETTINGS, "server": {"bind": "0.0.0.0"}, "access": {"token": "lan-token"}},  # noqa: S104
    )
    with TestClient(create_app(cfg), base_url="http://192.168.1.5:8000") as c:
        headers = {"Authorization": "Bearer lan-token"}
        assert c.get(f"{API}/health").status_code == 200
        assert c.get(f"{API}/games", headers=headers).status_code == 200
        assert c.get(f"{API}/games", headers={**headers, "Host": "evil.example"}).status_code == 403
        ws_headers = {"host": "192.168.1.5:8000", "origin": "http://192.168.1.5:8000"}
        with c.websocket_connect("/api/v1/ws", headers=ws_headers) as ws:
            ws.send_json({"type": "auth", "token": "lan-token"})
            assert ws.receive_json()["type"] == "ready"


def test_invite_url_follows_request_host(tmp_path, monkeypatch):
    monkeypatch.setattr("fireside_bootstrap.config.lan_address", lambda: "10.0.0.7")
    overrides = {**_TEST_SETTINGS, "server": {"bind": "0.0.0.0"}, "access": {"token": "t"}}  # noqa: S104
    cfg = load_settings([], home=tmp_path, overrides=overrides)
    assert cfg.access.public_base_url == "http://10.0.0.7:8000"

    def invite_url(base_url, config):
        with TestClient(create_app(config), base_url=base_url) as c:
            headers = {"Authorization": "Bearer t"}
            version = c.post(f"{API}/play/samples/spring-pavilion", headers=headers).json()["module_version_id"]
            lobby = c.get(f"{API}/module-versions/{version}/lobby", headers=headers).json()
            seats = [
                {"entity_id": s["entity_id"], "occupant": "me" if i == 0 else "open" if i == 1 else "ai"}
                for i, s in enumerate(lobby["seats"])
            ]
            gid = c.post(f"{API}/module-versions/{version}/games", json={"seats": seats}, headers=headers).json()["id"]
            seat = next(
                s for s in c.get(f"{API}/games/{gid}", headers=headers).json()["seats"] if s["waiting_for_player"]
            )
            return c.post(f"{API}/games/{gid}/seats/{seat['id']}/invites", json={}, headers=headers).json()["url"]

    assert invite_url("http://192.168.1.5:8000", cfg).startswith("http://192.168.1.5:8000/join/")
    assert invite_url("http://localhost", cfg).startswith("http://10.0.0.7:8000/join/")
    explicit = load_settings(
        [],
        home=tmp_path,
        overrides={**overrides, "access": {"token": "t", "public_base_url": "https://fs.example"}},
    )
    assert invite_url("http://192.168.1.5:8000", explicit).startswith("https://fs.example/join/")


def test_reverse_proxy_origin_allowed_via_allowed_hosts(tmp_path):
    overrides = {**_TEST_SETTINGS, "server": {"allowed_hosts": ["fireside.example"]}}
    with make_client(tmp_path, overrides) as c:
        headers = {"Host": "fireside.example", "Origin": "https://fireside.example"}
        assert c.post(f"{API}/play/samples/spring-pavilion", headers=headers).status_code == 201
        headers = {"Host": "127.0.0.1:8000", "Origin": "https://fireside.example"}
        assert c.post(f"{API}/play/samples/spring-pavilion", headers=headers).status_code == 201
        assert (
            c.post(f"{API}/play/samples/spring-pavilion", headers={"Origin": "https://evil.example"}).status_code == 403
        )


def test_proxied_loopback_is_not_owner(client):
    assert client.get(f"{API}/me").status_code == 200
    assert client.get(f"{API}/me", headers={"X-Forwarded-For": "203.0.113.9"}).status_code == 401


def test_auth_failures_are_rate_limited(tmp_path):
    overrides = {**_TEST_SETTINGS, "access": {"token": "t"}, "server": {"auth_rate_per_minute": 3}}
    with make_client(tmp_path, overrides) as c:
        for i in range(3):
            assert c.get(f"{API}/games", headers={"Authorization": f"Bearer wrong-{i}"}).status_code == 401
        blocked = c.get(f"{API}/games", headers={"Authorization": "Bearer wrong-3"})
        assert blocked.status_code == 429 and blocked.json()["details"]["reason"] == "rate_limited"
        assert 1 <= int(blocked.headers["Retry-After"]) <= 60
        assert blocked.json()["details"]["reason"] == "rate_limited"
        assert c.get(f"{API}/games", headers={"Authorization": "Bearer t"}).status_code == 429


def test_stale_token_does_not_lock_anyone_out(tmp_path):
    overrides = {**_TEST_SETTINGS, "server": {"auth_rate_per_minute": 3}}
    with make_client(tmp_path, overrides) as c:
        stale = {"Authorization": "Bearer revoked-guest"}
        assert {c.get(f"{API}/games", headers=stale).status_code for _ in range(40)} == {401}
        assert c.get(f"{API}/games").status_code == 200
    overrides = {**_TEST_SETTINGS, "access": {"token": "t"}, "server": {"auth_rate_per_minute": 3}}
    with make_client(tmp_path, overrides) as c:
        for _ in range(40):
            c.get(f"{API}/games", headers={"Authorization": "Bearer revoked-guest"})
        assert c.get(f"{API}/games", headers={"Authorization": "Bearer t"}).status_code == 200


def test_owner_without_credentials_is_never_rate_limited(tmp_path):
    overrides = {**_TEST_SETTINGS, "server": {"auth_rate_per_minute": 2}}
    with make_client(tmp_path, overrides) as c:
        for i in range(5):
            c.get(f"{API}/games", headers={"Authorization": f"Bearer guess-{i}"})
        assert c.get(f"{API}/games", headers={"Authorization": "Bearer guess-9"}).status_code == 429
        assert c.get(f"{API}/games").status_code == 200


def test_proxied_clients_are_limited_separately(tmp_path):
    overrides = {**_TEST_SETTINGS, "access": {"token": "t"}, "server": {"auth_rate_per_minute": 2}}
    with make_client(tmp_path, overrides) as c:
        guesser = {"X-Forwarded-For": "198.51.100.1, 203.0.113.9"}
        for i in range(2):
            assert c.get(f"{API}/games", headers={**guesser, "Authorization": f"Bearer guess-{i}"}).status_code == 401
        assert c.get(f"{API}/games", headers={**guesser, "Authorization": "Bearer guess-2"}).status_code == 429
        spoofed = {"X-Forwarded-For": "192.0.2.77, 203.0.113.9", "Authorization": "Bearer guess-3"}
        assert c.get(f"{API}/games", headers=spoofed).status_code == 429
        friend = {"X-Forwarded-For": "203.0.113.10", "Authorization": "Bearer t"}
        assert c.get(f"{API}/games", headers=friend).status_code == 200


def test_no_migrate_refuses_unmigrated_db(tmp_path, monkeypatch):
    from fireside_kernel.errors import ValidationError

    monkeypatch.delenv("FIRESIDE_CONFIG", raising=False)
    cfg = load_settings([], home=tmp_path, overrides={**_TEST_SETTINGS, "storage": {"auto_migrate": False}})
    with pytest.raises(ValidationError, match="fireside db migrate"):
        with TestClient(create_app(cfg), base_url="http://localhost"):
            pass
    with TestClient(
        create_app(load_settings([], home=tmp_path, overrides=_TEST_SETTINGS)), base_url="http://localhost"
    ):
        pass
    with TestClient(create_app(cfg), base_url="http://localhost"):
        pass


@pytest.mark.parametrize("route,limit_mib", [("modules/import", 64), ("rules/import", 32), ("media", 50)])
def test_upload_routes_honor_their_payload_limits(client, route, limit_mib):
    path = f"{API}/{route}"
    within_limit = client.post(path, headers={"Content-Length": str(limit_mib * 1024**2)})
    assert within_limit.status_code == 400
    assert within_limit.json()["code"] == "E_VALIDATION"
    oversized = client.post(path, headers={"Content-Length": str(limit_mib * 1024**2 + 65 * 1024)})
    assert oversized.status_code == 413


def test_readonly_cli_commands_work_while_the_server_holds_the_writer_lock(client, tmp_path, monkeypatch):
    import json
    import os
    import subprocess
    import sys
    from pathlib import Path

    version = client.post(f"{API}/play/samples/sunken-belfry").json()["module_version_id"]
    game = client.post(f"{API}/module-versions/{version}/games", json={"seats": []}).json()["id"]
    probe = tmp_path / "blobs/tmp/in-progress"
    probe.write_text("unfinished upload")
    static_dir = tmp_path / "web"
    static_dir.mkdir()
    (static_dir / "index.html").write_text("<html></html>")
    monkeypatch.setenv("FIRESIDE_SERVER__STATIC_DIR", str(static_dir))
    monkeypatch.setenv("FIRESIDE_MODEL", "test")
    exe = Path(sys.executable).parent / "fireside"
    for args in (
        ["doctor"],
        ["media", "check"],
        ["module", "export", version, "--out", str(tmp_path / "module.zip")],
        ["game", "export", game, "--view", "public", "--out", str(tmp_path / "replay.json")],
    ):
        result = subprocess.run(
            [exe, "--home", tmp_path, "--json", *args], capture_output=True, text=True, env=os.environ, timeout=45
        )
        assert result.returncode == 0, (args, result.stdout, result.stderr)
    assert json.loads((tmp_path / "replay.json").read_text())["view"]["kind"] == "public"
    assert probe.read_text() == "unfinished upload"
