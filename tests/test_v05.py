from contextlib import nullcontext
import threading
import wave

import numpy as np
import pytest

from stenograph.audio import Capture, MicCheck, suppress_noise
from stenograph.db import Database
from stenograph.dispatcher import SpeechIdle
from stenograph.media import import_audio


@pytest.mark.parametrize("resume", [True, False])
def test_pause_excludes_audio_and_time(tmp_path, monkeypatch, resume):
    db = Database(tmp_path/"db")
    mid = db.new_meeting("Пауза")
    pause = threading.Event()
    capture = Capture(db, tmp_path, mid, "Тест", "device", 10, 0, pause)

    class Stream:
        n = 0

        def read(self, frames):
            self.n += 1
            if self.n == 2:
                pause.set()
            if self.n == 4:
                if resume:
                    pause.clear()
                else:
                    capture.stop()
            if self.n == 5:
                capture.stop()
            return bytes([self.n])*frames*4

    monkeypatch.setattr("stenograph.audio.audio_process", lambda _: nullcontext(Stream()))
    capture.run()
    chunks = db.rows("SELECT * FROM chunks ORDER BY id")
    assert len(chunks) == 1+int(resume)
    for row, value in zip(chunks, [1, 5]):
        with wave.open(row["path"]) as f:
            assert f.readframes(5000) == bytes([value])*4800*4
    if resume:
        assert chunks[1]["offset"] == pytest.approx(chunks[0]["offset"]+.1, abs=1e-5)


def test_import_and_rollback(tmp_path, monkeypatch):
    db = Database(tmp_path/"db")
    mid = db.new_meeting("Импорт")
    name = tmp_path/"разговор.wav"
    with wave.open(str(name), "wb") as w:
        w.setparams((2, 2, 48000, 0, "NONE", "NONE"))
        w.writeframes(bytes(48000*4*7))
    import_audio(db, tmp_path, mid, name, 3)
    assert [r["duration"] for r in db.rows("SELECT duration FROM chunks ORDER BY id")] == [3, 3, 1]

    def damaged(*args):
        yield bytes(32000)
        raise ValueError("Повреждение")

    monkeypatch.setattr("stenograph.media.pcm_chunks", damaged)
    with pytest.raises(ValueError):
        import_audio(db, tmp_path, mid, name, 3)
    assert len(list((tmp_path/"audio").rglob("*.wav"))) == 3
    assert len(db.rows("SELECT id FROM chunks")) == 3
    assert name.is_file()


def test_mic_check_silence(monkeypatch):
    class Stream:
        def read(self, frames):
            return bytes(frames*4)
    monkeypatch.setattr("stenograph.audio.audio_process", lambda _: nullcontext(Stream()))
    check = MicCheck("mic")
    results = []
    check.result.connect(results.append)
    check.run()
    assert "слабый" in results[0]


def test_filter_keeps_timing_and_reduces_stationary_noise():
    x = np.random.default_rng(42).normal(0, .03, 32000).astype(np.float32)
    x[8000:16000] += .35*np.sin(np.arange(8000)*.15)
    y = suppress_noise(x)
    assert y.shape == x.shape and np.isfinite(y).all()
    assert y[:7000].std() < x[:7000].std()
    assert y[9000:15000].std() > .2


def test_idle_timer_resets_when_recording(monkeypatch):
    clock = [0]
    monkeypatch.setattr("stenograph.dispatcher.monotonic", lambda: clock[0])
    idle = SpeechIdle()
    assert not idle.expired(False)
    clock[0] = 100
    assert not idle.expired(True)
    assert not idle.expired(False)
    clock[0] += 2
    assert idle.expired(False)
