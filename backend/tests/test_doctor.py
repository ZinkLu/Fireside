"""``GET /doctor``：检查项都能跑完（数据库、迁移、完整性是协程，不能漏 await）。"""


def test_doctor_runs_all_checks(client):
    r = client.get("/api/v1/doctor")
    assert r.status_code == 200, r.text
    checks = {c["name"]: c for c in r.json()["checks"]}
    assert checks["db_writable"]["ok"] is True
    assert checks["migrations"]["ok"] is True
    assert checks["db_integrity"]["ok"] is True
