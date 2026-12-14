"""Run health checks against the database and configured dependencies."""


def test_doctor_runs_all_checks(client):
    r = client.get("/api/v1/doctor")
    assert r.status_code == 200, r.text
    checks = {c["name"]: c for c in r.json()["checks"]}
    assert checks["db_writable"]["ok"] is True
    assert checks["migrations"]["ok"] is True
    assert checks["db_integrity"]["ok"] is True


def test_doctor_checks_only_agent_loops_in_use(client, monkeypatch):
    import fireside_agents.loops as loops_mod
    from fireside_models.agents import LoopStatus

    async def fake_probe(name, gateway):
        if name == "pydantic_ai":
            return await real_probe(name, gateway)
        return LoopStatus(installed=True, ready=False, detail=f"{name} is not signed in")

    real_probe = loops_mod.probe_loop
    monkeypatch.setattr(loops_mod, "probe_loop", fake_probe)

    checks = {c["name"]: c for c in client.get("/api/v1/doctor").json()["checks"]}
    loops = {name: c for name, c in checks.items() if name.startswith("agent_loop")}
    assert list(loops) == ["agent_loop:pydantic_ai"] and loops["agent_loop:pydantic_ai"]["ok"] is True

    assert client.put("/api/v1/agent-templates/gm", json={"loop": "kimi_code"}).status_code == 404


def test_codex_only_uses_the_cli_login_and_exposes_the_selected_authoring_loop(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from fireside_agents.loops import codex
    from fireside_bootstrap.config import load_settings
    from fireside_models.agents import LoopStatus
    from fireside_server.app import create_app

    for key in ("OPENAI_API_KEY", "FIRESIDE_PROVIDER_OPENAI_KEY", "FIRESIDE_MODEL"):
        monkeypatch.delenv(key, raising=False)

    async def signed_in():
        return LoopStatus(installed=True, ready=True, auth="login")

    monkeypatch.setattr(codex, "probe_auth", signed_in)
    config = load_settings(
        [],
        home=tmp_path,
        overrides={
            "agents": {"loop": "codex"},
            "llm": {
                "providers": {"openai": {"kind": "openai"}},
                "models": {"openai:gpt-6.1-sol": {"provider": "openai", "model": "gpt-6.1-sol", "tools": True}},
                "slots": {"default": "openai:gpt-6.1-sol"},
            },
        },
    )
    with TestClient(create_app(config), base_url="http://localhost") as client:
        assert client.get("/api/v1/runtime/policy").json()["authoring_loop"] == "codex"
        checks = {check["name"]: check for check in client.get("/api/v1/doctor").json()["checks"]}
        assert checks["agent_loop:codex"]["ok"]
        assert checks["provider:openai"]["ok"] and "No HTTP API key" in checks["provider:openai"]["detail"]
