"""导演收令者历史不能被渲染为本幕经过或作者总结。"""

from dataclasses import replace

from fireside_agents.contracts import StateDigest


def test_visible_history_is_a_separate_source_section():
    digest = StateDigest(
        current_act_events=["本幕事件"],
        visible_history_events=("第四幕 #13：周衡：「那行落款是我的笔。」",),
        visible_history_omitted_events=7,
    )
    text = digest.as_text()
    current, history = text.split("\n\n")
    assert current == "本幕到目前为止：\n本幕事件"
    assert history == digest.history_text()
    assert "原始事件" in history and "第四幕" in history
    assert "已省略较早的7条" in history and "未展示不代表不知道" in history
    assert "前几幕：" not in text
    # 元信息仍可检查，耗尽预算时不能用提示本身增加模型请求。
    suppressed = replace(digest, visible_history_events=(), visible_history_suppressed=True)
    assert suppressed.visible_history_omitted_events == 7
    assert suppressed.history_text() == ""
    assert suppressed.as_text() == current


def test_execution_context_is_only_rendered_for_director_input():
    old = StateDigest(scene="酒楼", current_act_events=["张三已经亮出信封。"])
    assert old.director_text() == old.as_text()
    scoped = replace(old, director_execution_context="主场可行动席位：张三。没有自动NPC回应回合。")
    assert scoped.as_text() == old.as_text()
    assert scoped.director_text() == old.as_text() + "\n\n" + scoped.director_execution_context
