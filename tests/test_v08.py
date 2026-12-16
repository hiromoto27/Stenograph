from datetime import date

from stenograph.agreements import enrich
from stenograph.db import Database, fingerprint
from stenograph.exports import mindmap_data
from stenograph.intelligence import merge_reports


def report(db, name, quote, owner=None, day=16):
    mid = db.new_meeting(name)
    db.execute("UPDATE meetings SET created=? WHERE id=?", (f"2026-12-{day}T12:00:00+00:00", mid))
    db.add_text(mid, quote)
    rows = db.segments(mid)
    item = dict(source_id=rows[0]["id"], quote=quote)
    data = (dict(tasks=[dict(item, title="Проверить связь", owner=owner, context="", deadline_text="")])
            if owner else dict(decisions=[dict(item, text=quote)]))
    body = enrich(merge_reports([data]), rows, date(2026, 12, day))
    db.save_report(mid, body, fingerprint(rows))
    return mid


def test_history_order_sources_and_edits(tmp_path):
    db = Database(tmp_path/"db")
    new = report(db, "Замена", "ТТ 2326: Илья проверит связь завтра в 14:00.", "Илья")
    old = report(db, "План", "Объект 2326: Анна проверит связь завтра в 12:00.", "Анна", 14)
    before = db.rows("SELECT * FROM tasks")
    db.save_note(None, None, "Объект 2326", "Контакт", "Моя заметка")
    groups = mindmap_data(db, mode=2)
    facts = groups["@object:2326"]["topics"]["task:проверить связь"]["facts"]
    assert [f["meeting_id"] for f in facts] == [old, new]
    assert facts[1]["changes"] == ["Исполнитель: Анна → Илья", "Дата: 15.12.2026 → 17.12.2026",
                                    "Время: 12:00 → 14:00"]
    assert not mindmap_data(db, new, 2)
    assert len(mindmap_data(db)) == 2
    db.correct_segment(facts[0]["source_id"], "Срок не назначен.")
    assert not mindmap_data(db, mode=2)
    assert db.rows("SELECT * FROM tasks") == before
    assert db.rows("SELECT body FROM map_notes")[0]["body"] == "Моя заметка"


def test_negation_and_unrelated_quotes(tmp_path):
    db = Database(tmp_path/"db")
    report(db, "План", "Объект 2326: монтаж согласован.")
    report(db, "План", "ТТ 7925: монтаж не согласован.")
    report(db, "План", "ТТ 2326 и ТТ 7925: монтаж не согласован.")
    report(db, "План", "ТТ 2326: монтаж не согласован?")
    assert not mindmap_data(db, mode=2)
    report(db, "Отмена", "ТТ 2326: монтаж не согласован.")
    assert list(mindmap_data(db, mode=2)) == ["@object:2326"]
    assert len(mindmap_data(db, mode=1)) == 2
