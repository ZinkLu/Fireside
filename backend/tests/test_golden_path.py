"""金路径：安装示例 → 开跑（离线模型）→ 总结 → 定稿 → 平行线 → 对照 → 导出模组 → 重新加载为新世界。"""


def test_golden_path(client, run_waiter):
    api = "/api/v1"
    assert client.get(f"{api}/health").json()["status"] == "ok"
    samples = client.get(f"{api}/samples").json()
    assert any(sample["name"] == "gray-harbor" for sample in samples)
    r = client.post(f"{api}/samples/gray-harbor/install")
    assert r.status_code == 201, r.text
    ids = r.json()
    again = client.post(f"{api}/samples/gray-harbor/install")
    assert again.status_code == 200 and again.json() == ids

    act_id, channel_id, branch_id, world_id = ids["act_id"], ids["channel_id"], ids["branch_id"], ids["world_id"]
    detail = client.get(f"{api}/acts/{act_id}").json()
    assert detail["capabilities"]["can_run"] is True
    assert any(rm["kind"] == "co_presence_relation" for rm in detail["reminders"])

    q = client.post(f"{api}/acts/{act_id}/quote")
    assert q.status_code == 200 and q.headers["X-LLM-Calls"] == "0", q.text
    assert any(line["purpose"] == "inner_monologue" for line in q.json()["calls"])  # 独白是单独的调用

    run = client.post(f"{api}/acts/{act_id}/runs").json()
    done = run_waiter(run["id"])
    assert done["status"] == "succeeded", done
    detail = client.get(f"{api}/acts/{act_id}").json()
    assert detail["record"]["summary"] is not None
    screen = client.get(f"{api}/channels/{channel_id}/screen", params={"branch": branch_id}).json()
    events = screen["acts"][-1]["events"]
    assert any(e["kind"] == "direction_note" for e in events)
    assert any(e["kind"] in ("speech", "action") for e in events)

    # 角色视图：看不到别人的幕前指令，ActDetail 被裁剪
    seats = client.get(f"{api}/channels/{channel_id}/seats").json()
    zhang = next(s for s in seats if s["role"] == "character")
    mine = client.get(
        f"{api}/channels/{channel_id}/screen", params={"branch": branch_id, "as_seat": zhang["id"]}
    ).json()
    for e in mine["acts"][-1]["events"]:
        assert zhang["id"] in e["audience_seat_ids"]
    restricted = client.get(f"{api}/acts/{act_id}", params={"as_seat": zhang["id"]}).json()
    assert "candidates" not in restricted and "record" in restricted and "direction" not in restricted["record"]
    assert client.get(f"{api}/channels/{channel_id}/timeline", params={"as_seat": zhang["id"]}).status_code == 403

    # 定稿
    c = client.post(f"{api}/acts/{act_id}/commit")
    assert c.status_code == 200, c.text
    assert c.json()["act"]["status"] == "committed"

    # 第二幕 → 定稿；从第一幕开平行线并推一幕
    present = [s["id"] for s in seats if s["role"] == "character"][:3]
    a2 = client.post(
        f"{api}/branches/{branch_id}/acts",
        json={"direction": {"text": "李四把话题引向码头"}, "present_seat_ids": present},
    ).json()
    run2 = client.post(f"{api}/acts/{a2['act']['id']}/runs").json()
    assert run_waiter(run2["id"])["status"] == "succeeded"
    assert client.post(f"{api}/acts/{a2['act']['id']}/commit").status_code == 200

    rd = client.post(f"{api}/acts/{a2['act']['id']}/redraft", json={"name": "隐忍"})
    assert rd.status_code == 201, rd.text
    alt_branch = rd.json()["branch"]["id"]
    alt_act = rd.json()["draft_act"]["id"]
    run3 = client.post(f"{api}/acts/{alt_act}/runs").json()
    assert run_waiter(run3["id"])["status"] == "succeeded"
    assert client.post(f"{api}/acts/{alt_act}/commit").status_code == 200

    tlv = client.get(f"{api}/channels/{channel_id}/timeline").json()
    assert len(tlv["branches"]) == 2 and len(tlv["acts"]) == 3
    cmp = client.get(f"{api}/channels/{channel_id}/compare", params={"a": branch_id, "b": alt_branch})
    assert cmp.status_code == 200, cmp.text
    assert cmp.headers["X-LLM-Calls"] == "0"
    assert cmp.json()["fork_act_id"] == act_id

    diag = client.get(f"{api}/channels/{channel_id}/diagnostics", params={"branch": branch_id})
    assert diag.status_code == 200, diag.text

    # 导出模组 → 加载为新世界
    ex = client.post(f"{api}/exports", json={"kind": "module", "world_id": world_id, "format": "json"})
    assert ex.status_code == 201, ex.text
    data = client.get(f"{api}/exports/{ex.json()['id']}/download").content
    sc = client.post(f"{api}/exports", json={"kind": "script", "branch_id": branch_id, "format": "markdown"})
    assert sc.status_code == 201, sc.text
    assert client.get(f"{api}/exports/{sc.json()['id']}/preview").status_code == 200
    im = client.post(f"{api}/imports/module", files={"file": ("m.json", data, "application/json")})
    assert im.status_code == 201, im.text
    new_world = im.json()["world_id"]
    assert new_world != world_id
    facts = client.get(f"{api}/worlds/{new_world}/facts").json()
    assert len(facts) == len(client.get(f"{api}/worlds/{world_id}/facts", params={"layer": "world"}).json())

    usage = client.get(f"{api}/usage").json()
    assert usage["calls"] > 0
    assert client.get(f"{api}/me").json()["view"] == "author"
    assert client.get(f"{api}/nope").status_code == 404
