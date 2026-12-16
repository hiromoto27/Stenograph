from __future__ import annotations

import json
import math
import platform
import shutil
import threading
import time
import uuid
import wave
from pathlib import Path

import numpy as np
from PySide6.QtCore import QThread, Signal
from scipy.signal import resample_poly

from .dispatcher import SpeechIdle
from .wasapi import audio_process
from .config import enforce_offline
from .intelligence import apply_terms


def devices():
    if platform.system() != "Windows":
        return []
    with audio_process() as stream:
        return stream.receive(20)


def pcm_to_float(data: bytes, channels: int, rate: int):
    samples = np.frombuffer(data, dtype="<i2").astype(np.float32).reshape(-1, channels).mean(axis=1) / 32768
    if rate != 16000:
        divisor = math.gcd(rate, 16000)
        samples = resample_poly(samples, 16000 // divisor, rate // divisor)
    return np.asarray(samples, dtype=np.float32)


class MicCheck(QThread):
    level = Signal(str, int)
    result = Signal(str)

    def __init__(self, device):
        super().__init__()
        self.device = device

    def run(self):
        try:
            peak = rms = 0
            with audio_process(self.device) as stream:
                for _ in range(50):
                    if self.isInterruptionRequested():
                        return
                    data = np.frombuffer(stream.read(4800), dtype="<i2").astype(np.float32)/32768
                    power = float(np.sqrt(np.mean(data**2)))
                    rms = max(rms, power)
                    peak = max(peak, float(np.max(np.abs(data))))
                    self.level.emit("Микрофон", round(np.clip(100+33.33*math.log10(max(power, 1e-6)), 0, 100)))
            self.result.emit("Сигнал слишком громкий. Уменьшите усиление." if peak >= .99 else
                             "Сигнал слабый. Проверьте микрофон и громкость." if rms < .005 else
                             "Микрофон работает. Уровень сигнала достаточный.")
        except Exception as exc:
            self.result.emit(f"Не удалось проверить микрофон: {exc}")
        finally:
            self.level.emit("Микрофон", 0)


def suppress_noise(samples):
    if len(samples) < 1600:
        return samples
    from scipy.signal import stft, istft
    _, _, z = stft(samples, 16000, nperseg=512, noverlap=384)
    power = np.abs(z)**2
    floor = np.percentile(power, 15, axis=1, keepdims=True)
    gain = np.clip(1-2*floor/(power+1e-12), .25, 1)
    _, cleaned = istft(z*gain, 16000, nperseg=512, noverlap=384)
    return np.clip(cleaned[:len(samples)], -1, 1).astype(np.float32)


class Capture(QThread):
    level = Signal(str, int)
    error = Signal(str)
    ready = Signal(str)

    def __init__(self, db, root, mid, source, index, seconds, epoch, pause=None):
        super().__init__()
        self.db, self.root, self.mid, self.source = db, Path(root), mid, source
        self.index, self.seconds, self.epoch = index, seconds, epoch
        self.pause = pause or threading.Event()
        self.stop_event = threading.Event()

    def run(self):
        try:
            folder = self.root / "audio" / str(self.mid)
            folder.mkdir(parents=True, exist_ok=True)
            with audio_process(self.index) as stream:
                channels, rate, frames = 2, 48000, 4800
                offset = time.monotonic() - self.epoch
                self.ready.emit(self.source)
                while not self.stop_event.is_set():
                    if shutil.disk_usage(folder).free < 250 * 1024**2:
                        raise RuntimeError("На диске осталось меньше 250 МБ. Запись остановлена.")
                    path = folder / f"{uuid.uuid4().hex}.wav"
                    if self.pause.is_set():
                        self.level.emit(self.source, 0)
                        while self.pause.is_set() and not self.stop_event.is_set():
                            stream.read(frames)
                        continue
                    count = 0
                    # Sidecar lets a completed/partial wave be recovered after an unexpected exit.
                    meta = {"meeting_id": self.mid, "source": self.source, "offset": offset, "path": str(path)}
                    path.with_suffix(".json").write_text(json.dumps(meta), encoding="utf-8")
                    try:
                        with wave.open(str(path), "wb") as out:
                            out.setnchannels(channels)
                            out.setsampwidth(2)
                            out.setframerate(rate)
                            while count < rate * min(self.seconds, 20) and not self.stop_event.is_set():
                                # Overflow raises an explicit error instead of silently omitting audio.
                                raw = stream.read(frames)
                                if self.pause.is_set():
                                    break
                                out.writeframes(raw)
                                count += len(raw) // (channels * 2)
                                sample = np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768
                                rms = float(np.sqrt(np.mean(sample * sample))) if len(sample) else 0
                                dbfs = 20 * math.log10(max(rms, 1e-6))
                                self.level.emit(self.source, int(max(0, min(100, (dbfs + 60) / 60 * 100))))
                                # End on a quiet 100 ms frame near the limit.
                                if count >= rate * (min(self.seconds, 20) - 1) and dbfs < -40:
                                    break
                    finally:
                        if count:
                            self.db.add_chunk(self.mid, self.source, path, offset, count / rate)
                            offset += count / rate
                            path.with_suffix(".json").unlink(missing_ok=True)
                        else:
                            path.unlink(missing_ok=True)
                            path.with_suffix(".json").unlink(missing_ok=True)
        except Exception as exc:
            self.error.emit(f"{self.source}: {exc}")
        finally:
            self.level.emit(self.source, 0)

    def stop(self):
        self.stop_event.set()


def recover_audio(db, root):
    recovered = 0
    errors = []
    for meta_path in (Path(root) / "audio").glob("*/*.json"):
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
            path = meta_path.with_suffix(".wav")
            with wave.open(str(path)) as audio:
                duration = audio.getnframes() / audio.getframerate()
            if duration:
                db.add_chunk(meta["meeting_id"], meta["source"], path, meta["offset"], duration)
                recovered += 1
            meta_path.unlink()
        except Exception as exc:
            errors.append(f"{meta_path.name}: {exc}")
    return recovered, errors


class Transcriber(QThread):
    changed = Signal(int)
    status = Signal(str)
    error = Signal(str)

    def __init__(self, db, settings, recording=None):
        super().__init__()
        self.db, self.settings = db, settings
        self.recording = recording or threading.Event()
        self.stop_event = threading.Event()

    def run(self):
        model = None
        try:
            enforce_offline()
            giga = self.settings.speech_backend == "gigaam"
            if giga:
                from .giga import GigaSpeech
                self.status.emit("Загрузка GigaAM v3 · CPU…")
                model = GigaSpeech(self.settings.giga_path, self.settings.cpu_threads)
            else:
                path = Path(self.settings.model_path)
                if not self.settings.model_path or not (path / "model.bin").is_file() or not (path / "tokenizer.json").is_file():
                    raise RuntimeError("Укажите папку полной модели faster-whisper: нужны model.bin и tokenizer.json.")
                from faster_whisper import WhisperModel
                self.status.emit("Загрузка локальной модели…")
                model = WhisperModel(str(path.resolve()), device=self.settings.device,
                                     compute_type=self.settings.compute_type, cpu_threads=self.settings.cpu_threads,
                                     local_files_only=True, num_workers=1)
            voices = None
            if self.settings.voices:
                from .voices import Voices, MODEL
                try:
                    voices = Voices(self.db.path.parent / "models" / MODEL)
                except Exception as exc:
                    self.error.emit(f"Разделение голосов недоступно: {exc}. Продолжаю без меток.")
            self.status.emit("Распознавание готово")
            idle = SpeechIdle()
            while not self.stop_event.is_set():
                pending = self.db.rows("SELECT * FROM chunks WHERE state='pending' ORDER BY id LIMIT 1")
                if not pending:
                    if idle.expired(self.recording.is_set()):
                        break
                    self.stop_event.wait(0.3)
                    continue
                idle.expired(True)
                chunk = pending[0]
                started = time.monotonic()
                try:
                    with wave.open(chunk["path"]) as audio:
                        samples = pcm_to_float(audio.readframes(audio.getnframes()), audio.getnchannels(), audio.getframerate())
                    terms = self.db.rows("SELECT * FROM terms ORDER BY uses DESC,wrong LIMIT 100")
                    segments = []
                    if self.settings.denoise:
                        samples = suppress_noise(samples)
                    from .voices import speech_turns
                    ranges = speech_turns(samples) if voices else [(0, len(samples))]
                    for begin, end in ranges:
                        block = samples[begin:end]
                        if giga:
                            result = model.segments(block)
                        else:
                            prompt = ", ".join(t["correct"] for t in terms)[:1000]
                            result, _ = model.transcribe(block, language=self.settings.language or None,
                                                         beam_size=1, vad_filter=not voices, condition_on_previous_text=False,
                                                         initial_prompt=prompt or None)
                        source = chunk["source"]
                        offset = chunk["offset"] + begin/16000
                        for segment in result:
                            text = segment.text.strip()
                            if text:
                                if voices:
                                    clip = block[int(segment.start*16000):int(segment.end*16000)]
                                    source = voices.label(chunk["meeting_id"], chunk["source"], clip)
                                segments.append((offset + segment.start, offset + segment.end,
                                                 text, apply_terms(text, terms), source))
                    self.db.complete_chunk(chunk, segments)
                    ratio = (time.monotonic() - started) / max(chunk["duration"], 0.01)
                    queued = self.db.rows("SELECT COUNT(*) AS n FROM chunks WHERE state='pending'")[0]["n"]
                    self.status.emit(f"Распознавание: {ratio:.2f}× длительности звука • в очереди {queued}")
                    self.changed.emit(chunk["meeting_id"])
                except Exception as exc:
                    self.db.execute("UPDATE chunks SET state='error',error=? WHERE id=?", (str(exc), chunk["id"]))
                    self.error.emit(f"Фрагмент {chunk['id']}: {exc}. Аудио сохранено, доступен повтор.")
        except Exception as exc:
            self.error.emit(str(exc))
        finally:
            del model
            self.status.emit("Распознавание остановлено · модели речи выгружены")

    def stop(self):
        self.stop_event.set()
