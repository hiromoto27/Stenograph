"""Streaming local import: commit the whole queue only after successful decoding."""
import shutil
import uuid
import wave
from pathlib import Path

import av
import numpy as np

from .voices import quiet_cut


def pcm_chunks(path, seconds):
    formats = {".wav": "wav", ".mp3": "mp3", ".ogg": "ogg", ".opus": "ogg", ".m4a": "mov"}
    size = 32000 * min(20, max(3, seconds))
    buf = bytearray()
    resampler = av.AudioResampler(format="s16", layout="mono", rate=16000)
    with path.open("rb") as src, av.open(src, format=formats[path.suffix.lower()],
                                       options={"protocol_whitelist": "file"}) as container:
        if not container.streams.audio:
            raise ValueError("Нет звуковой дорожки.")
        import itertools
        for frame in itertools.chain(container.decode(audio=0), [None]):
            if frame is not None:
                frame.pts = None
            for converted in resampler.resample(frame):
                buf.extend(converted.to_ndarray().tobytes())
                while len(buf) >= size:
                    data = np.frombuffer(buf, dtype="<i2", count=size//2).astype(np.float32)/32768
                    cut = 2*quiet_cut(data, 16000)
                    yield bytes(buf[:cut])
                    del buf[:cut]
    if buf:
        yield bytes(buf)


def import_audio(db, root, mid, name, seconds):
    path = Path(name)
    folder = Path(root)/"audio"/str(mid)
    folder.mkdir(parents=True, exist_ok=True)
    rows = []
    total = 0
    try:
        for raw in pcm_chunks(path, seconds):
            if shutil.disk_usage(folder).free < 250*1024**2:
                raise RuntimeError("Недостаточно места для импорта.")
            dst = folder/(uuid.uuid4().hex+".wav")
            rows.append((mid, "Импорт "+path.suffix[1:].upper(), str(dst), total/32000, len(raw)/32000))
            with wave.open(str(dst), "wb") as out:
                out.setparams((1, 2, 16000, 0, "NONE", "NONE"))
                out.writeframes(raw)
            total += len(raw)
        if not rows:
            raise ValueError("Аудиофайл пуст.")
        with db.connect() as conn:
            base = conn.execute("SELECT MAX(offset+duration) FROM chunks WHERE meeting_id=?", (mid,)).fetchone()[0] or 0
            conn.executemany("INSERT INTO chunks(meeting_id,source,path,offset,duration) VALUES(?,?,?,?,?)",
                             [(m, s, p, base+t, d) for m, s, p, t, d in rows])
    except Exception:
        for row in rows:
            Path(row[2]).unlink(missing_ok=True)
        raise
    return mid

