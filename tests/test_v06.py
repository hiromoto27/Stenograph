from datetime import date
import pytest

from stenograph.agreements import deadline, enrich, compare
from stenograph.db import Database, fingerprint
from stenograph.exports import report_html
from stenograph.intelligence import merge_reports, validate_evidence

DAY = date(2026, 12, 16)


def analyze(db, title, quote, owner="Анна"):
    mid = db.new_meeting(title)
    db.add_text(mid, quote)
    rows = db.segments(mid)
    task = dict(title="Проверить связь", owner=owner, context="Тест", deadline_text="",
                source_id=rows[0]["id"], quote=quote)
    body = merge_reports([dict(tasks=[task])])
    enrich(body, rows, DAY)
    compare(db, mid, body)
    db.save_report(mid, body, fingerprint(rows))
    return mid, body


def test_changed_agreement_and_source_links(tmp_path):
    db = Database(tmp_path/"db")
    old, _ = analyze(db, "План <А>", "ООО «Маяк», объект 2326: Анна проверит связь завтра в 12:00.")
    cur, body = analyze(db, "План Б", "ТТ 2326: срочно проверить связь до пятницы в 14:00, Илья.", "Илья")
    assert len(body["changes"]) == 1
    assert "исполнитель" in body["changes"][0]["text"] and "дата" in body["changes"][0]["text"]
    assert db.latest_report(old)["body"]["organizations"][0]["text"] == "ООО «Маяк»"
    html = report_html("Б", body, cur)
    assert "План &lt;А&gt;" in html and f"source:{old}/" in html and f"source:{cur}/" in html
    assert "source:" not in report_html("Б", body)
    t = db.rows("SELECT * FROM tasks WHERE meeting_id=?", (cur,))[0]
    assert t["priority"] == 2 and t["due"].startswith("2026-12-18T14:00")
    assert not t["reminder"] and t["state"] == "draft"
    assert not analyze(db, "Прочее", "ТТ 7925: Анна проверит связь сегодня.")[1]["changes"]


def test_stale_history_and_unquoted_owner(tmp_path):
    db = Database(tmp_path/"db")
    old, _ = analyze(db, "Вчера", "Объект 2326: Анна проверит связь завтра.")
    db.correct_segment(db.segments(old)[0]["id"], "Не подтверждено")
    mid, body = analyze(db, "Сегодня", "Объект 2326: проверить связь сегодня, не срочно.")
    assert not body["changes"] and not body["tasks"][0]["owner"]
    assert not body["tasks"][0]["priority"]
    db.add_text(mid, "Новая реплика")
    with pytest.raises(ValueError):
        db.save_report(mid, body, "stale")


def test_repeated_drafts_preserve_edits(tmp_path):
    db = Database(tmp_path/"db")
    mid, body = analyze(db, "Монтаж", "ТТ 2326: Анна проверит связь завтра.")
    task = db.rows("SELECT * FROM tasks")[0]
    db.save_task(task["id"], mid, "Моя правка", "", "Анна", None, None, "open", 2)
    db.add_text(mid, "Объект 2326: Анна проверит связь завтра!")
    rows = db.segments(mid)
    body["tasks"].append(dict(body["tasks"][0], quote=rows[1]["text"], source_id=rows[1]["id"]))
    enrich(body, rows, DAY)
    assert len(body["tasks"]) == 1
    db.save_report(mid, body, fingerprint(rows))
    assert db.rows("SELECT title,priority FROM tasks") == [{"title":"Моя правка", "priority":2}]


def test_uncertain_deadlines_and_false_risk():
    assert deadline("сегодня", DAY) == ("2026-12-16", "")
    assert deadline("послезавтра", DAY) == ("2026-12-18", "")
    assert deadline("31.02.2027", DAY) == ("", "")
    assert deadline("сегодня или завтра", DAY) == ("", "")
    body = merge_reports([dict(risks=[dict(text="Риск", quote="Нет связи", source_id=1)])])
    with pytest.raises(ValueError):
        validate_evidence(body, [dict(id=1, text="Есть связь")])
