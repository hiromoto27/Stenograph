import multiprocessing
import os

import numpy as np
import pytest

from stenograph.giga import GigaSpeech
from stenograph.wasapi import Stream


def test_old_queue_and_short_tail_keep_source_times():
    class Model:
        def recognize(self, data, sample_rate):
            assert sample_rate == 16000
            assert 8000 <= len(data) <= 320000
            return " текст "

    speech = GigaSpeech.__new__(GigaSpeech)
    speech.model = Model()
    segments = list(speech.segments(np.ones(30*16000, dtype=np.float32)))
    assert [(s.start, s.end, s.text) for s in segments] == [(0, 15, 'текст'), (15, 30, 'текст')]
    assert next(speech.segments(np.ones(1600, dtype=np.float32))).end == .1
    assert not list(speech.segments(np.zeros(16000, dtype=np.float32)))


def test_missing_model_never_triggers_download(tmp_path):
    with pytest.raises(RuntimeError, match='Подготовить-GigaAM'):
        GigaSpeech(tmp_path, 2)


def test_audio_driver_crash_does_not_kill_parent():
    ctx = multiprocessing.get_context('spawn')
    receiver, sender = ctx.Pipe(False)
    process = ctx.Process(target=os._exit, args=(3,))
    process.start()
    sender.close()
    process.join(10)
    assert process.exitcode == 3
    with receiver, pytest.raises(RuntimeError, match='аудиодрайвера'):
        Stream(receiver).receive(1)
    process.close()


def test_setup_rejects_bad_download_before_changing_settings(tmp_path, monkeypatch):
    import io
    from scripts import setup_giga
    from stenograph.config import Settings
    monkeypatch.setenv('STENOGRAPH_DATA_DIR', str(tmp_path))
    Settings(model_path='old').save(tmp_path)
    monkeypatch.setattr(setup_giga.urllib.request, 'urlopen', lambda *a, **k: io.BytesIO(b'broken'))
    with pytest.raises(ValueError, match='Повреждён'):
        setup_giga.main()
    assert Settings.load(tmp_path).speech_path == 'old'
