"""Whisper model loading and transcription.

The model is downloaded to the Hugging Face cache the first time a given size is
used; every run after that is fully offline.
"""

import os
import sys

# huggingface_hub reads this once, at import time, so it has to be set before any
# hub module is imported — hence before the faster_whisper imports further down.
os.environ.setdefault("HF_HUB_OFFLINE", "1")
os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")

from pathlib import Path

import numpy as np

from config import SAMPLE_RATE

MODEL_SIZES = ["tiny", "base", "small", "medium", "large-v3"]

# Whisper transcribing near-silence tends to emit these instead of nothing.
HALLUCINATION_BLOCKLIST = {
    "thank you.", "thanks for watching!", "thank you for watching!",
    "you", "bye.", "okay.", ".", "so", "thanks.",
}

# Per-segment confidence gates. Whisper will confidently invent a sentence out of
# room tone, but it marks those segments with a high no-speech probability and a
# poor average log-probability, so both are worth checking.
NO_SPEECH_MAX = 0.6
AVG_LOGPROB_MIN = -1.0


class Transcriber:
    def __init__(self, model_size="base", compute_type="int8", language="en",
                 offline=True):
        # Checked up front rather than left to the loader: an env-var offline flag
        # is easy to get wrong, and getting it wrong means a silent multi-GB download.
        if offline and not is_cached(model_size):
            raise RuntimeError(
                f"the '{model_size}' model has not been downloaded yet — "
                f"connect to the internet once and run:  "
                f"python -c \"import transcriber; transcriber.download_model('{model_size}')\""
            )
        from faster_whisper import WhisperModel
        self.model_size = model_size
        self.language = language
        self.model = WhisperModel(model_size, device="cpu", compute_type=compute_type)

    def transcribe(self, audio, initial_prompt=None, vad=True):
        """audio: mono float32 at 16 kHz. Returns cleaned-up text (possibly empty)."""
        if len(audio) < SAMPLE_RATE // 4:
            return ""
        audio = np.asarray(audio, dtype=np.float32)

        segments, _info = self.model.transcribe(
            audio,
            language=self.language,
            beam_size=5,
            vad_filter=vad,
            vad_parameters={"min_silence_duration_ms": 500},
            condition_on_previous_text=False,
            initial_prompt=initial_prompt,
        )
        kept = [s.text.strip() for s in segments
                if s.no_speech_prob <= NO_SPEECH_MAX and s.avg_logprob >= AVG_LOGPROB_MIN]
        text = " ".join(t for t in kept if t).strip()

        if text.lower() in HALLUCINATION_BLOCKLIST:
            return ""
        return text


def cache_dir():
    from huggingface_hub.constants import HF_HUB_CACHE
    return Path(HF_HUB_CACHE)


def is_cached(model_size):
    """True if this model size has already been downloaded at least once."""
    repo = cache_dir() / f"models--Systran--faster-whisper-{model_size}"
    return any(repo.glob("snapshots/*/model.bin")) if repo.exists() else False


def cached_models():
    return [m for m in MODEL_SIZES if is_cached(m)]


def download_model(model_size="base", compute_type="int8"):
    """Fetch a model into the local cache. Needs internet; only required once.

    Runs in a subprocess because HF_HUB_OFFLINE is fixed once huggingface_hub is
    imported, and this process has it pinned on.
    """
    import subprocess
    env = dict(os.environ, HF_HUB_OFFLINE="0")
    code = (f"from faster_whisper import WhisperModel; "
            f"WhisperModel('{model_size}', device='cpu', compute_type='{compute_type}')")
    subprocess.run([sys.executable, "-c", code], env=env, check=True)
