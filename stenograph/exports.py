from __future__ import annotations

import base64
import html
from pathlib import Path

from .db import fingerprint
from .history import History


def reference(sid, mid):
    text = f"Реплика #{int(sid)}"
    return f'<a style="color:#889bff" href="source:{int(mid)}/{int(sid)}">{text}</a>' if mid else text


def evidence_html(items, mid=None):
    return "<ul>" + "".join(
        f'<li>{html.escape(x["text"])} · {reference(x["source_id"], mid)}'
        f'<blockquote>{html.escape(x["quote"])}</blockquote></li>' for x in items) + "</ul>"


def report_html(title, report, mid=None):
    from .agreements import PRIORITIES
    esc = html.escape
    out = f"<h1>{esc(title)}</h1><p>Черновик протокола · проверьте выводы по цитатам</p>"
    if report.get("analysis_version"):
        out += "<p>Сроки рассчитаны от даты создания встречи. Для импортированных записей проверьте дату.</p>"
    if report.get("changes"):
        out += "<h2>Возможные расхождения · проверьте обе версии</h2>"
        for change in report["changes"]:
            old = reference(change["previous_source"], change["previous_id"] if mid else None)
            current = reference(change["source_id"], mid)
            out += (f'<p><b>{esc(change["text"])}</b></p><p>Ранее: {esc(change["previous"])} · {old}</p>'
                    f'<blockquote>{esc(change["previous_quote"])}</blockquote>'
                    f'<p>Сейчас · {current}</p><blockquote>{esc(change["quote"])}</blockquote>')
    for key, label in [("summary", "Суть встречи"), ("decisions", "Решения"), ("promises", "Обещания"),
                       ("risks", "Риски"), ("questions", "Открытые вопросы"), ("objects", "Объекты"),
                       ("organizations", "Организации")]:
        if key in report:
            out += f"<h2>{label}</h2>" + (evidence_html(report[key], mid) if report[key] else "<p>Не выделены.</p>")
    out += "<h2>Задачи</h2><ul>"
    for task in report["tasks"]:
        level = PRIORITIES[task.get("priority", 0)]
        out += f'<li><b>{esc(task["title"])}</b> · {level}<p>{esc(task["context"])}</p>'
        out += f'<p>Исполнитель: {esc(task["owner"] or "не указан")} · Срок в диалоге: {esc(task["deadline_text"] or "не указан")}</p>'
        if task.get("due_day"):
            out += f'<p>Предлагаемая дата: {esc(task["due_day"])}</p>'
        out += f'<blockquote>{reference(task["source_id"], mid)} · {esc(task["quote"])}</blockquote></li>'
    out += "</ul>"
    for topic in report.get("topics", []):
        out += f'<h3>{esc(topic["group"])} / {esc(topic["name"])}</h3>' + evidence_html(topic["facts"], mid)
    return out


def standalone(body, title):
    return f'''<!doctype html><html lang="ru"><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>{html.escape(title)}</title><style>
body{{font-family:Segoe UI,Arial,sans-serif;max-width:980px;margin:48px auto;padding:0 28px;line-height:1.6;color:#20293d}}
h1{{font-size:34px}}h2{{margin-top:32px;color:#5450bf}}blockquote{{border-left:3px solid #b7b4f0;padding-left:16px;color:#61708b}}
img{{max-width:100%;border:1px solid #ddd;border-radius:10px}}small{{color:#69758d}}li{{margin-bottom:16px}}
@media print{{body{{margin:0}}img{{max-height:70vh}}}}
</style><body>{body}</body></html>'''


def guide_html(title, steps, shots):
    out = f"<h1>{html.escape(title)} — инструкция</h1><p>Черновик по диалогу. Скриншоты с подписями добавлены пользователем.</p>"
    if steps:
        out += "<h2>Порядок действий</h2>" + evidence_html(steps)
    else:
        out += "<p>В диалоге не выделена последовательность действий. Ниже — сохранённые шаги со скриншотами.</p>"
    for i, shot in enumerate(shots, 1):
        path = Path(shot["path"])
        out += f'<h2>Скриншот {i} · {html.escape(shot["caption"])}</h2>'
        if path.is_file():
            data = base64.b64encode(path.read_bytes()).decode("ascii")
            out += f'<img alt="{html.escape(shot["caption"], quote=True)}" src="data:image/png;base64,{data}">'
        else:
            out += "<p>Файл скриншота отсутствует.</p>"
    return standalone(out, title)


def mindmap_data(db, mid=None, mode=0):
    history = History()
    meetings = [m for m in db.meetings() if mid is None or m["id"] == mid]
    groups = {}
    for meeting in meetings:
        report = db.latest_report(meeting["id"])
        if not report:
            continue
        stale = report["fingerprint"] != fingerprint(db.segments(meeting["id"]))
        if not stale:
            history.add(meeting, report["body"])
        if mode:
            continue
        for topic in report["body"]["topics"]:
            group = groups.setdefault(topic["group"].casefold(), {"name": topic["group"], "topics": {}})
            node = group["topics"].setdefault(topic["name"].casefold(), {"name": topic["name"], "facts": []})
            for fact in topic["facts"]:
                node["facts"].append({**fact, "meeting_id": meeting["id"], "meeting_title": meeting["title"], "stale": stale})
    branches = history.branches(conflicts_only=mode == 2)
    if mode:
        return branches
    notes = db.rows("SELECT * FROM map_notes ORDER BY id") if mid is None else db.rows(
        "SELECT * FROM map_notes WHERE meeting_id=? ORDER BY id", (mid,))
    visible = {note['id'] for note in notes}
    links = db.rows("SELECT * FROM map_links ORDER BY id")
    for note in notes:
        group = groups.setdefault(note["group_name"].casefold(), {"name": note["group_name"], "topics": {}})
        node = group["topics"].setdefault(note["topic_name"].casefold(), {"name": note["topic_name"], "facts": []})
        node["facts"].append({"text": note["body"], "note_id": note["id"], "meeting_id": note["meeting_id"],
                              "source_id": None, "manual": True, "stale": False,
                              "links": [link for link in links if link['source_id'] == note['id'] and link['target_id'] in visible]})
    for key, branch in branches.items():
        while key in groups:
            key = "@" + key
        groups[key] = branch
    return groups
