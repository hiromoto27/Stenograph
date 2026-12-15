"""One-time preparation. Activate only after a successful local inference."""
import hashlib
from pathlib import Path
import tempfile
import urllib.request

from stenograph.config import Settings, data_root, enforce_offline
from stenograph.giga import FILES, MODEL, REVISION, GigaSpeech
from stenograph.runtime_guard import RuntimeGuard


def checksum(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def prepare(folder):
    folder.mkdir(parents=True, exist_ok=True)
    for name, digest in FILES.items():
        dest = folder/name
        if dest.is_file() and checksum(dest) == digest:
            continue
        print('Загрузка:', name, flush=True)
        url = f'https://huggingface.co/istupakov/gigaam-v3-onnx/resolve/{REVISION}/{name}'
        with tempfile.TemporaryDirectory(dir=folder) as temp:
            path = Path(temp)/name
            with urllib.request.urlopen(url, timeout=120) as response, path.open('wb') as out:
                while data := response.read(1024**2):
                    out.write(data)
                    if out.tell() > 250_000_000:
                        raise ValueError('Превышен размер файла ' + name)
            if checksum(path) != digest:
                raise ValueError('Повреждён файл ' + name + '. Повторите подготовку.')
            path.replace(dest)


def main():
    import numpy as np
    root = data_root()
    guard = RuntimeGuard(root)
    if not guard.acquire():
        raise RuntimeError('Закройте СтеноГраф через меню трея и повторите подготовку.')
    try:
        folder = root/'models'/MODEL
        print('GigaAM v3 · русский язык · CPU. Первая загрузка около 225 МБ.', flush=True)
        prepare(folder)
        enforce_offline()
        settings = Settings.load(root)
        model = GigaSpeech(folder, settings.cpu_threads)
        model.model.recognize(np.zeros(16000, dtype=np.float32), sample_rate=16000)
        settings.giga_path = str(folder.resolve())
        settings.speech_backend = 'gigaam'
        settings.save(root)
        print('ГОТОВО. GigaAM проверена и выбрана. Откройте Запустить.cmd.')
    finally:
        guard.release()


if __name__ == '__main__':
    try:
        main()
    except Exception as exc:
        print('Подготовка GigaAM не завершена:', exc)
        raise SystemExit(1)
