"""Speech detection for deciding what audio is worth sending to the API.

The plain level gate (RMS) sends anything loud - background music, applause, noise - and the model
then "translates" it or bills for it. SpeechGate uses the Silero VAD model (models/silero_vad.onnx,
MIT licence, run with onnxruntime on the CPU, ~0.1 ms per 32 ms frame) to tell speech from music
and noise. When onnxruntime or the model file is missing it falls back to the level gate.

Input everywhere: 16 kHz mono int16 PCM bytes, in chunks of any size.
"""
import os
import sys

import numpy as np

SR = 16000
FRAME = 512    # Silero v5+ at 16 kHz: 512 new samples per call...
CONTEXT = 64   # ...plus the last 64 samples of the previous frame


def model_path():
    here = os.path.dirname(os.path.abspath(__file__))
    bases = [here]
    if getattr(sys, "frozen", False):
        bases = [getattr(sys, "_MEIPASS", here), os.path.dirname(sys.executable)]
    for b in bases:
        p = os.path.join(b, "models", "silero_vad.onnx")
        if os.path.isfile(p):
            return p
    return None


_AVAILABLE = None


def available():
    """True when Silero VAD can run (onnxruntime importable and the model file present)."""
    global _AVAILABLE
    if _AVAILABLE is None:
        try:
            import onnxruntime  # noqa: F401

            _AVAILABLE = model_path() is not None
        except Exception:
            _AVAILABLE = False
    return _AVAILABLE


class Silero:
    def __init__(self, path=None):
        import onnxruntime as ort

        opts = ort.SessionOptions()
        opts.inter_op_num_threads = 1
        opts.intra_op_num_threads = 1
        opts.log_severity_level = 3
        self.sess = ort.InferenceSession(path or model_path(), sess_options=opts,
                                         providers=["CPUExecutionProvider"])
        self.sr = np.array(SR, dtype=np.int64)
        self.reset()

    def reset(self):
        self.state = np.zeros((2, 1, 128), np.float32)
        self.ctx = np.zeros((1, CONTEXT), np.float32)
        self.buf = np.zeros(0, np.float32)

    def probs(self, pcm):
        """Feed PCM; returns the speech probability of every 32 ms frame completed by it."""
        x = np.frombuffer(pcm, np.int16).astype(np.float32) / 32768.0
        self.buf = np.concatenate([self.buf, x]) if self.buf.size else x
        out = []
        while self.buf.size >= FRAME:
            frame, self.buf = self.buf[:FRAME], self.buf[FRAME:]
            inp = np.concatenate([self.ctx, frame[None, :]], axis=1)
            p, self.state = self.sess.run(None, {"input": inp, "state": self.state, "sr": self.sr})
            self.ctx = inp[:, -CONTEXT:]
            out.append(float(np.asarray(p).reshape(-1)[0]))
        return out


class SpeechGate:
    """is_speech(pcm) -> bool for each incoming chunk.

    mode "vad": Silero with hysteresis (start at `on`, keep going down to `off`), plus a minimum
    level so digital near-silence never counts. mode "rms": the old level gate (`gate` RMS).
    """

    def __init__(self, use_vad=True, gate=100.0, on=0.5, off=0.35, min_rms=25.0):
        self.gate, self.on, self.off, self.min_rms = gate, on, off, min_rms
        self.model = None
        if use_vad and available():
            try:
                self.model = Silero()
            except Exception:
                self.model = None
        self.mode = "vad" if self.model else "rms"
        self.speaking = False
        self.prob = 0.0

    def is_speech(self, pcm, rms=None):
        if rms is None:
            a = np.frombuffer(pcm, np.int16).astype(np.float32)
            rms = float(np.sqrt(np.mean(a * a))) if a.size else 0.0
        if self.model is None:
            return rms >= self.gate
        ps = self.model.probs(pcm)
        if ps:
            self.prob = max(ps)
        if rms < self.min_rms:
            self.speaking = False
            return False
        self.speaking = self.prob >= (self.off if self.speaking else self.on)
        return self.speaking
