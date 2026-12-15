"""Keep native audio drivers outside the GUI. Only plain IDs and PCM cross the pipe."""
from contextlib import contextmanager
import multiprocessing as mp

import numpy as np


def _worker(conn, device):
    try:
        import soundcard
        devices = soundcard.all_microphones(include_loopback=True)
        if device is None:
            conn.send([dict(index=str(d.id), name=d.name, api='WASAPI', loopback=bool(d.isloopback))
                       for d in devices])
            return
        mic = next((d for d in devices if str(d.id) == device), None)
        if mic is None:
            raise RuntimeError('Устройство отключено. Нажмите «Обновить устройства».')
        with mic.recorder(samplerate=48000, channels=2) as stream:
            conn.send('ready')
            while True:
                data = stream.record(numframes=4800)
                if data.shape != (4800, 2):
                    raise RuntimeError('Неполный блок аудио.')
                conn.send((np.clip(data, -1, 1)*32767).astype('<i2').tobytes())
    except (BrokenPipeError, EOFError):
        pass
    except Exception as exc:
        conn.send({'error': str(exc)})
    finally:
        conn.close()


class Stream:
    def __init__(self, conn):
        self.conn = conn

    def receive(self, timeout=10):
        try:
            if not self.conn.poll(timeout):
                raise RuntimeError('Устройство не отвечает. Проверьте параметры звука Windows.')
            result = self.conn.recv()
        except (EOFError, OSError) as exc:
            raise RuntimeError('Сбой аудиодрайвера. Проверьте устройства Windows.') from exc
        if isinstance(result, dict):
            raise RuntimeError(result['error'])
        return result

    def read(self, frames):
        data = self.receive(4)
        if not isinstance(data, bytes) or len(data) != frames*4:
            raise RuntimeError('Ошибка передачи звука.')
        return data


@contextmanager
def audio_process(device=None):
    ctx = mp.get_context('spawn')
    receiver, sender = ctx.Pipe(duplex=False)
    process = ctx.Process(target=_worker, args=(sender, device), daemon=True)
    process.start()
    sender.close()
    try:
        stream = Stream(receiver)
        if device is not None and stream.receive(20) != 'ready':
            raise RuntimeError('Устройство не готово.')
        yield stream
    finally:
        receiver.close()
        process.join(0.5)
        if process.is_alive():
            process.terminate()
            process.join(2)
        if not process.is_alive():
            process.close()
