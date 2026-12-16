"""Russian speech recognition from a verified local ONNX export."""
from pathlib import Path
from types import SimpleNamespace

import numpy as np

MODEL = 'gigaam-v3-e2e-ctc'
REVISION = '43e39974f390df55532fc2a82ff597fc96137c0a'
FILES = {
    'config.json': 'a1f7fafb2f1c5ebc540390e9236370bbb2cdf38eb3b680c6981f10fd35bd2899',
    'v3_e2e_ctc_vocab.txt': '142de7570b3de5b3035ce111a89c228e80e6085273731d944093ddf24fa539cd',
    'v3_e2e_ctc.int8.onnx': '2e3fcb7a7b66030336fd10c2fcfb033bd1dc7e1bf238fe5cfd83b1d0cfc9d28e',
}


class GigaSpeech:
    def __init__(self, path, threads):
        if not path or not all((Path(path)/name).is_file() for name in FILES):
            raise RuntimeError('Не найдена модель. Закройте приложение и запустите Подготовить-GigaAM.cmd.')
        import onnx_asr
        import onnxruntime
        options = onnxruntime.SessionOptions()
        options.intra_op_num_threads = threads
        self.model = onnx_asr.load_model(MODEL, Path(path).resolve(), quantization='int8',
                                        providers=['CPUExecutionProvider'], sess_options=options)

    def segments(self, samples):
        # Split old 30-second queue entries evenly; do not lose the short final block.
        for start, end in windows(len(samples)):
            block = samples[start:end]
            if not np.any(block):
                continue
            if len(block) < 8000:
                block = np.pad(block, (0, 8000-len(block)))
            text = self.model.recognize(block, sample_rate=16000).strip()
            if text:
                yield SimpleNamespace(start=start/16000, end=end/16000, text=text)


def windows(length):
    limit = 20 * 16000
    count = (length + limit - 1) // limit
    for i in range(count):
        yield length*i//count, length*(i+1)//count
