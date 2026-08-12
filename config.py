"""Settings that persist between runs, stored in settings.json next to this file."""

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SETTINGS_FILE = ROOT / "settings.json"
TRANSCRIPT_DIR = ROOT / "transcripts"

SAMPLE_RATE = 16000

DEFAULTS = {
    "model_size": "base",
    "compute_type": "int8",
    "language": "en",          # None = autodetect
    "capture_mic": True,
    "capture_system": True,
    "mic_gain": 1.0,
    "system_gain": 1.0,
    "mic_name": None,          # None = system default device
    "system_name": None,
    "chunk_mode": "adaptive",  # "adaptive" (cut on silence) or "fixed"
    "fixed_chunk_seconds": 4.0,
    "min_chunk_seconds": 3.0,
    "max_chunk_seconds": 15.0,
    "silence_rms": 0.006,
    "silence_hold_seconds": 0.7,
    "save_audio": False,
}


def load():
    cfg = dict(DEFAULTS)
    if SETTINGS_FILE.exists():
        try:
            cfg.update(json.loads(SETTINGS_FILE.read_text(encoding="utf-8")))
        except (json.JSONDecodeError, OSError):
            pass
    return cfg


def save(cfg):
    SETTINGS_FILE.write_text(json.dumps(cfg, indent=2), encoding="utf-8")
