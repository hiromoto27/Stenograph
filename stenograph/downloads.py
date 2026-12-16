import hashlib
import sys
from pathlib import Path
import tempfile
import urllib.request


def checksum(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def download(folder, files, base):
    folder.mkdir(parents=True, exist_ok=True)
    for name, digest in files.items():
        dest = folder/name
        if dest.is_file() and checksum(dest) == digest:
            continue
        if sys.stdout:
            print('Загрузка:', name, flush=True)
        url = base + name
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



def prepare(folder):
    from .giga import FILES, REVISION
    download(folder, FILES, f'https://huggingface.co/istupakov/gigaam-v3-onnx/resolve/{REVISION}/')


def setup(root, voice, threads):
    import numpy as np
    if voice:
        from .voices import MODEL, DIGEST, URL, Voices
        download(root/'models', {MODEL: DIGEST}, URL.removesuffix(MODEL))
        Voices(root/'models'/MODEL)
        return 'voices'
    from .giga import MODEL, GigaSpeech
    folder = root/'models'/MODEL
    prepare(folder)
    engine = GigaSpeech(folder, threads)
    engine.model.recognize(np.zeros(16000, dtype=np.float32), sample_rate=16000)
    return str(folder.resolve())
