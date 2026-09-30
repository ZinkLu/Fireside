"""可读层渲染（§7.4.6）：可交换层 JSON → Markdown / 打印版 HTML。确定性模板，不走 LLM。

PDF 走浏览器打印打印版 HTML——不引入排版依赖，官方发行版保持轻。
术语包装（P6）：渲染出来的文字给人读，不出现 fact / event / channel 等词。
"""

from html import escape

from fireside_channel import MessageKind
from fireside_world import Fact

from fireside_export.export import ModuleExport, ScriptExport, ScriptLine


def _line_md(line: ScriptLine) -> str:
    match line.kind:
        case MessageKind.NARRATION:
            return f"> {line.content}"
        case MessageKind.DOWNGRADED_SUMMARY:
            return f"*（{line.content}）*"
        case MessageKind.ADJUDICATION:
            return f"**〔判定〕** {line.content}"
        case MessageKind.DIRECTION:
            return f"- **给{line.speaker or '？'}**：{line.content}"
        case _:
            return f"**{line.speaker or '？'}**　{line.content}"


def _facts_md(facts: list[Fact]) -> list[str]:
    return [f"- {f.statement}" for f in facts] or ["（无）"]


def module_markdown(module: ModuleExport) -> str:
    public = [f for f in module.facts if not f.secret]
    secret = [f for f in module.facts if f.secret]
    out = [f"# {module.world_name}", ""]
    if module.description:
        out += [module.description, ""]
    out += ["## 人物", ""]
    for card in module.characters:
        out += [f"### {card.name}", "", card.persona, ""]
    out += ["## 设定", "", *_facts_md(public), ""]
    if secret:
        out += ["## GM notes（仅主持人可见）", "", *_facts_md(secret), ""]
    return "\n".join(out).rstrip() + "\n"


def script_markdown(script: ScriptExport) -> str:
    out = [f"# {script.channel_name}", "", f"{script.world_name} · {script.branch_name}", ""]
    out += ["## 人物", ""]
    out += [f"- **{c.name}**：{c.persona}" for c in script.characters] or ["（无）"]
    out.append("")
    for act in script.acts:
        out += [f"## 第 {act.no} 幕", "", f"*{'障碍' if script.trpg else '方向'}：{act.direction}*", ""]
        for scene in act.scenes:
            if scene.kind != "public" or len(act.scenes) > 1:
                out += [f"### {scene.title}", ""]
            for line in scene.lines:
                out += [_line_md(line), ""]
    out += ["## 设定", "", *_facts_md(script.facts), ""]
    if script.designer_notes:
        out += ["## 设计者备注（桌外）", ""]
        out += [f"- 第 {n.act_no} 幕 · {n.speaker}：{n.content}" for n in script.designer_notes]
        out.append("")
    return "\n".join(out).rstrip() + "\n"


_PRINT_CSS = """
body { font-family: "Songti SC", "SimSun", serif; max-width: 42em; margin: 3em auto; padding: 0 1.5em;
       color: #2b2620; line-height: 1.8; }
h1 { font-size: 1.8em; margin-bottom: 0.2em; }
h2 { border-bottom: 1px solid #e5dcc9; padding-bottom: 0.2em; margin-top: 2em; }
h3 { font-size: 1em; color: #7c4a12; margin-top: 1.4em; }
.sub { color: #8a7d68; }
.narration { border-left: 3px solid #d8c49b; padding-left: 0.8em; color: #5a4327; }
.summary, .direction { color: #8a7d68; font-style: italic; }
.speaker { font-weight: bold; margin-right: 0.6em; }
.adjudication { font-family: system-ui, sans-serif; font-size: 0.9em; }
.gm { background: #fbf8f1; border: 1px dashed #d8c49b; padding: 0.6em 1em; }
@media print { body { margin: 0 auto; } h2 { break-after: avoid; } }
"""


def _page(title: str, body: list[str]) -> str:
    return (
        f'<!doctype html><html lang="zh"><head><meta charset="utf-8"><title>{escape(title)}</title>'
        f"<style>{_PRINT_CSS}</style></head><body>{''.join(body)}</body></html>"
    )


def _facts_html(facts: list[Fact]) -> str:
    if not facts:
        return "<p class='sub'>（无）</p>"
    return "<ul>" + "".join(f"<li>{escape(f.statement)}</li>" for f in facts) + "</ul>"


def _line_html(line: ScriptLine) -> str:
    content = escape(line.content)
    match line.kind:
        case MessageKind.NARRATION:
            return f"<p class='narration'>{content}</p>"
        case MessageKind.DOWNGRADED_SUMMARY:
            return f"<p class='summary'>（{content}）</p>"
        case MessageKind.ADJUDICATION:
            return f"<p class='adjudication'>〔判定〕{content}</p>"
        case MessageKind.DIRECTION:
            return f"<p><span class='speaker'>给{escape(line.speaker or '？')}</span>{content}</p>"
        case _:
            return f"<p><span class='speaker'>{escape(line.speaker or '？')}</span>{content}</p>"


def module_html(module: ModuleExport) -> str:
    public = [f for f in module.facts if not f.secret]
    secret = [f for f in module.facts if f.secret]
    body = [f"<h1>{escape(module.world_name)}</h1>"]
    if module.description:
        body.append(f"<p>{escape(module.description)}</p>")
    body.append("<h2>人物</h2>")
    for card in module.characters:
        body.append(f"<h3>{escape(card.name)}</h3><p>{escape(card.persona)}</p>")
    body.append("<h2>设定</h2>" + _facts_html(public))
    if secret:
        body.append("<h2>GM notes（仅主持人可见）</h2><div class='gm'>" + _facts_html(secret) + "</div>")
    return _page(module.world_name, body)


def script_html(script: ScriptExport) -> str:
    body = [
        f"<h1>{escape(script.channel_name)}</h1>",
        f"<p class='sub'>{escape(script.world_name)} · {escape(script.branch_name)}</p>",
        "<h2>人物</h2><ul>"
        + "".join(f"<li><b>{escape(c.name)}</b>：{escape(c.persona)}</li>" for c in script.characters)
        + "</ul>",
    ]
    for act in script.acts:
        label = "障碍" if script.trpg else "方向"
        body.append(f"<h2>第 {act.no} 幕</h2><p class='direction'>{label}：{escape(act.direction)}</p>")
        for scene in act.scenes:
            if scene.kind != "public" or len(act.scenes) > 1:
                body.append(f"<h3>{escape(scene.title)}</h3>")
            wrap = scene.kind in ("director", "adjudication")
            body.append(("<div class='gm'>" if wrap else "") + "".join(_line_html(line) for line in scene.lines))
            if wrap:
                body.append("</div>")
    body.append("<h2>设定</h2>" + _facts_html(script.facts))
    if script.designer_notes:
        body.append(
            "<h2>设计者备注（桌外）</h2><ul>"
            + "".join(
                f"<li>第 {n.act_no} 幕 · {escape(n.speaker)}：{escape(n.content)}</li>" for n in script.designer_notes
            )
            + "</ul>"
        )
    return _page(script.channel_name, body)
