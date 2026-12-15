import numpy as np

from stenograph.db import Database
from stenograph.semantic import similar
from stenograph.voices import turns, quiet_cut


def test_pauses_preserve_all_samples():
    samples = np.ones(64000, dtype=np.float32)
    samples[24000:32000] = samples[56000:59200] = 0
    assert 56000 < quiet_cut(samples, 16000) <= 59200
    assert list(turns(samples)) == [(0, 28000), (28000, 64000)]


def test_vector_search_refreshes_only_changed_rows(tmp_path, monkeypatch):
    db = Database(tmp_path / "db")
    mid = db.new_meeting("Договор")
    db.add_text(mid, "Оплатить счёт")
    calls = []

    def request(self, path, body=None, timeout=None):
        if path == "/api/tags":
            return {"models": [{"name": "bge-m3:latest", "digest": "a"}]}
        calls.extend(body["input"])
        return {"embeddings": [[1, 0] if "счёт" in x or "платёж" in x else [0, 1] for x in body["input"]]}

    monkeypatch.setattr("stenograph.semantic.LocalLLM.request", request)
    assert similar(db, "платёж")[0]["kind"] == "segment"
    calls.clear()
    db.correct_segment(db.segments(mid)[0]["id"], "Оплатить новый счёт")
    assert "новый" in similar(db, "платёж")[0]["body"]
    assert len(calls) == 2


def test_deadline_in_context_never_enables_reminders(tmp_path):
    db = Database(tmp_path / "db")
    mid = db.new_meeting("План")
    db.add_text(mid, "Сдать отчёт завтра")
    task = dict(title="Сдать отчёт", owner="", context="", quote="Сдать отчёт завтра",
                deadline_text="завтра", source_id=db.segments(mid)[0]["id"])
    db.save_report(mid, dict(tasks=[task], topics=[]), "test")
    row = db.rows("SELECT * FROM tasks")[0]
    assert "завтра" in row["context"] and not row["reminder"] and not row["due"]
