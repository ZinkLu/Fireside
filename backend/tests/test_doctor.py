"""Run health checks against the database and configured dependencies."""


def test_doctor_runs_all_checks(client):
    r = client.get("/api/v1/doctor")
    assert r.status_code == 200, r.text
    checks = {c["name"]: c for c in r.json()["checks"]}
    assert checks["db_writable"]["ok"] is True
    assert checks["migrations"]["ok"] is True
    assert checks["db_integrity"]["ok"] is True


def test_doctor_checks_only_agent_loops_in_use(client, monkeypatch):
    import fireside.agents.loops as loops_mod
    import fireside.server.routers.agents as agents_router
    from fireside.models.agents import LoopStatus

    async def fake_probe(name, gateway):
        if name == "pydantic_ai":
            return await real_probe(name, gateway)
        return LoopStatus(installed=True, ready=False, detail=f"{name} is not signed in")

    real_probe = loops_mod.probe_loop
    monkeypatch.setattr(loops_mod, "probe_loop", fake_probe)
    monkeypatch.setattr(agents_router, "probe_loop", fake_probe)

    checks = {c["name"]: c for c in client.get("/api/v1/doctor").json()["checks"]}
    loops = {name: c for name, c in checks.items() if name.startswith("agent_loop")}
    assert list(loops) == ["agent_loop:pydantic_ai"] and loops["agent_loop:pydantic_ai"]["ok"] is True

    assert client.put("/api/v1/agent-templates/gm", json={"loop": "kimi_code"}).status_code in (400, 422)
