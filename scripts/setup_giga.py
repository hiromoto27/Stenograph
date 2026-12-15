"""One-time preparation. Activate only after a successful local inference."""
import urllib.request  # noqa: F401
from stenograph.downloads import prepare
from stenograph.config import Settings, data_root, enforce_offline
from stenograph.giga import MODEL, GigaSpeech
from stenograph.runtime_guard import RuntimeGuard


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
