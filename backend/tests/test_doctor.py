"""``GET /doctor``：检查项都能跑完（数据库、迁移、完整性是协程，不能漏 await）。"""


def test_doctor_runs_all_checks(client):
    r = client.get("/api/v1/doctor")
    assert r.status_code == 200, r.text
    checks = {c["name"]: c for c in r.json()["checks"]}
    assert checks["db_writable"]["ok"] is True
    assert checks["migrations"]["ok"] is True
    assert checks["db_integrity"]["ok"] is True


def test_doctor_checks_only_agent_loops_in_use(client, monkeypatch):
    """全局引擎与角色模板单独指定的引擎各查一次；没在用的不查（不因没登录 Claude 让 doctor 失败）。"""
    import fireside_agents.loops as loops_mod
    import fireside_server.routers.agents as agents_router
    from fireside_agents import LoopStatus

    async def fake_probe(name, gateway):
        if name == "pydantic_ai":
            return await real_probe(name, gateway)  # test 模式强制模型 → 就绪
        return LoopStatus(installed=True, ready=False, detail=f"{name} 尚未登录")

    real_probe = loops_mod.probe_loop
    monkeypatch.setattr(loops_mod, "probe_loop", fake_probe)
    monkeypatch.setattr(agents_router, "probe_loop", fake_probe)

    checks = {c["name"]: c for c in client.get("/api/v1/doctor").json()["checks"]}
    loops = {name: c for name, c in checks.items() if name.startswith("agent_loop")}
    assert list(loops) == ["agent_loop:pydantic_ai"] and loops["agent_loop:pydantic_ai"]["ok"] is True

    assert client.put("/api/v1/agent-templates/director", json={"loop": "codex"}).status_code == 200
    try:
        checks = {c["name"]: c for c in client.get("/api/v1/doctor").json()["checks"]}
        codex = checks["agent_loop:codex"]
        assert codex["ok"] is False and "director" in codex["detail"] and "codex login" in codex["fix_hint"]
        assert "agent_loop:claude_sdk" not in checks

        assert client.put("/api/v1/settings/agent-loop", json={"loop": "claude_sdk"}).status_code == 200
        checks = {c["name"]: c for c in client.get("/api/v1/doctor").json()["checks"]}
        assert "global" in checks["agent_loop:claude_sdk"]["detail"] and "agent_loop:pydantic_ai" not in checks
    finally:
        client.put("/api/v1/agent-templates/director", json={"loop": ""})
        client.put("/api/v1/settings/agent-loop", json={"loop": "pydantic_ai"})
