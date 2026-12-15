"""Optional local speaker labels. No voice profiles are written to disk."""
import numpy as np

MODEL = '3dspeaker_speech_campplus_sv_en_voxceleb_16k.onnx'
URL = 'https://github.com/k2-fsa/sherpa-onnx/releases/download/speaker-recongition-models/' + MODEL
DIGEST = '98daf9bcf1c8abf3db374fec4c27a5eda7c58705bb3f180d057b085a72a88bb5'


def quiet_cut(samples, rate):
    """Choose a low energy boundary within the last second without dropping samples."""
    size = max(1, rate // 10)
    if len(samples) < 2 * rate:
        return len(samples)
    tail = samples[-10*size:].reshape(10, -1)
    power = (tail ** 2).mean(axis=1)
    quiet = np.flatnonzero(power < 1e-4)
    return len(samples) - (9-int(quiet[-1]))*size if quiet.size else len(samples)


def turns(samples):
    # Split on sustained pauses; retain uninterrupted speech as one turn.
    frames = samples[:len(samples)//320*320].reshape(-1, 320)
    quiet = (frames**2).mean(axis=1) < 1e-4
    edges = np.flatnonzero(np.diff(np.r_[False, quiet, False])).reshape(-1, 2)
    start = 0
    for a, b in edges:
        if b-a >= 15 and a*320-start >= 16000 and len(samples)-b*320 >= 16000:
            end = int((a+b)*160)
            yield start, end
            start = end
    yield start, len(samples)


def features(samples):
    frames = np.lib.stride_tricks.sliding_window_view(samples, 400)[::160].copy()
    frames -= frames.mean(axis=1, keepdims=True)
    frames[:, 1:] -= .97 * frames[:, :-1].copy()
    frames[:, 0] *= .03
    spec = np.abs(np.fft.rfft(frames * np.hanning(400)**.85, 512))**2
    mel = np.log1p(np.fft.rfftfreq(512, 1/16000)/700)
    points = np.linspace(np.log1p(20/700), mel[-1], 82)
    filters = np.maximum(0, 1 - abs(mel[:, None]-points[1:-1])/(points[1]-points[0]))
    x = np.log(np.maximum(spec @ filters, 1e-7))
    return (x - x.mean(axis=0)).astype(np.float32)[None]


class Voices:
    def __init__(self, path):
        import onnxruntime as ort
        options = ort.SessionOptions()
        options.intra_op_num_threads = 2
        self.model = ort.InferenceSession(str(path), options, providers=['CPUExecutionProvider'])
        self.centers = {}

    def label(self, mid, source, samples):
        if len(samples) < 16000 or np.max(np.abs(samples)) < .01:
            return source
        vector = self.model.run(None, {'x': features(samples)})[0][0]
        vector /= max(np.linalg.norm(vector), 1e-8)
        centers = self.centers.setdefault((mid, source), [])
        scores = [float(v @ vector) for v in centers]
        if not np.isfinite(vector).all() or np.linalg.norm(vector) < .9:
            return source
        if scores and max(scores) < .42 and (len(samples) < 24000 or max(scores) >= .32):
            return source
        if not scores or max(scores) < .42:
            centers.append(vector)
            index = len(centers)-1
        else:
            index = int(np.argmax(scores))
            if len(scores) > 1 and max(scores)-sorted(scores)[-2] < .05:
                return source
            if max(scores) < .55:
                return f'{source} · Голос {index+1}'
            v = centers[index] + vector
            centers[index] = v / np.linalg.norm(v)
        return f'{source} · Голос {index+1}'


def speech_turns(samples):
    """Split at Silero pauses while preserving even quiet and very short utterances."""
    if len(samples) < 16000:
        return [(0, len(samples))]
    from faster_whisper.vad import get_speech_timestamps, VadOptions
    spans = get_speech_timestamps(samples, VadOptions(
        min_speech_duration_ms=180, min_silence_duration_ms=450, speech_pad_ms=65))
    if len(spans) < 2:
        return list(turns(samples))
    cuts = [0]
    for left, right in zip(spans, spans[1:]):
        cut = int((left["end"] + right["start"])//2)
        if cut-cuts[-1] >= 8000 and len(samples)-cut >= 8000:
            cuts.append(cut)
    return list(zip(cuts, cuts[1:] + [len(samples)]))
