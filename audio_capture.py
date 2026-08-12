"""Capture microphone and/or system (speaker loopback) audio and mix them to mono.

Both streams are recorded on their own thread because soundcard's record() blocks.
The mixer drains whatever each thread has produced, trims to the shorter of the two,
and leaves the remainder buffered so the streams stay aligned even if one device
delivers frames slightly faster than the other.
"""

import threading
import numpy as np
import soundcard as sc

from config import SAMPLE_RATE

BLOCKSIZE = 1024


def list_devices():
    """Return (microphones, loopbacks) as lists of soundcard device objects."""
    mics, loops = [], []
    for m in sc.all_microphones(include_loopback=True):
        (loops if m.isloopback else mics).append(m)
    return mics, loops


def find_mic(name=None):
    if name:
        return sc.get_microphone(name, include_loopback=False)
    return sc.default_microphone()


def find_loopback(name=None):
    """Loopback device for a speaker. Defaults to the current default speaker."""
    target = name or str(sc.default_speaker().name)
    return sc.get_microphone(target, include_loopback=True)


class StreamCapture(threading.Thread):
    """Records one device into an internal buffer of mono float32 samples."""

    def __init__(self, device, samplerate=SAMPLE_RATE, blocksize=BLOCKSIZE):
        super().__init__(daemon=True)
        self.device = device
        self.samplerate = samplerate
        self.blocksize = blocksize
        self._buf = []
        self._lock = threading.Lock()
        # not `_stop`: that name is taken by threading.Thread's own internals
        self._stop_evt = threading.Event()
        self._ready = threading.Event()
        self.error = None

    def run(self):
        try:
            with self.device.recorder(samplerate=self.samplerate,
                                      blocksize=self.blocksize) as rec:
                self._ready.set()
                while not self._stop_evt.is_set():
                    data = rec.record(numframes=self.blocksize)
                    mono = data.mean(axis=1) if data.ndim > 1 else data
                    with self._lock:
                        self._buf.append(mono.astype(np.float32))
        except Exception as exc:  # device busy, unplugged, unsupported rate
            self.error = exc
        finally:
            self._ready.set()

    def wait_ready(self, timeout=5.0):
        self._ready.wait(timeout)
        if self.error:
            raise RuntimeError(f"could not open {self.device.name}: {self.error}")

    def drain(self):
        """Take everything buffered so far and return it as one array."""
        with self._lock:
            chunks, self._buf = self._buf, []
        return np.concatenate(chunks) if chunks else np.zeros(0, dtype=np.float32)

    def stop(self):
        self._stop_evt.set()


class DualRecorder:
    """Runs the mic and loopback captures together and hands back mixed mono audio.

    Use as a context manager:
        with DualRecorder(cfg) as rec:
            audio = rec.read(seconds=5)
    """

    def __init__(self, cfg):
        self.cfg = cfg
        self.streams = []
        self.gains = []
        self._leftover = []
        self.labels = []

    def __enter__(self):
        if self.cfg["capture_mic"]:
            self._add(find_mic(self.cfg["mic_name"]), self.cfg["mic_gain"], "mic")
        if self.cfg["capture_system"]:
            self._add(find_loopback(self.cfg["system_name"]), self.cfg["system_gain"], "system")
        if not self.streams:
            raise RuntimeError("no audio sources enabled — turn on mic and/or system audio")
        for s in self.streams:
            s.start()
        for s in self.streams:
            s.wait_ready()
        return self

    def _add(self, device, gain, label):
        self.streams.append(StreamCapture(device))
        self.gains.append(float(gain))
        self.labels.append(label)
        self._leftover.append(np.zeros(0, dtype=np.float32))

    def __exit__(self, *exc):
        for s in self.streams:
            s.stop()
        for s in self.streams:
            s.join(timeout=2.0)
        return False

    def device_names(self):
        return [f"{lbl}: {s.device.name}" for lbl, s in zip(self.labels, self.streams)]

    def read_available(self):
        """Mix and return every sample both streams have produced. May be empty."""
        pending = []
        for i, s in enumerate(self.streams):
            pending.append(np.concatenate([self._leftover[i], s.drain()]))

        n = min(len(p) for p in pending)
        if n == 0:
            self._leftover = pending
            return np.zeros(0, dtype=np.float32)

        mixed = np.zeros(n, dtype=np.float32)
        for i, p in enumerate(pending):
            mixed += p[:n] * self.gains[i]
            self._leftover[i] = p[n:]

        return np.clip(mixed, -1.0, 1.0)

    def read(self, seconds):
        """Block until `seconds` of mixed audio is available, then return it."""
        want = int(seconds * SAMPLE_RATE)
        out = np.zeros(0, dtype=np.float32)
        while len(out) < want:
            block = self.read_available()
            if len(block):
                out = np.concatenate([out, block])
            else:
                threading.Event().wait(0.02)
        return out[:want]


def save_wav(path, audio, samplerate=SAMPLE_RATE):
    """Write a float32 [-1, 1] mono array to a 16-bit WAV."""
    from scipy.io import wavfile
    pcm = np.clip(audio, -1.0, 1.0)
    wavfile.write(str(path), samplerate, (pcm * 32767).astype(np.int16))
    return path


def rms(audio):
    if len(audio) == 0:
        return 0.0
    return float(np.sqrt(np.mean(np.square(audio, dtype=np.float64))))


def trim_silence(audio, threshold, pad_seconds=0.2, window=int(0.05 * SAMPLE_RATE)):
    """Drop the quiet run-in and run-out of a chunk, keeping a short pad either side.

    Whisper invents text when handed a long lead-in of near-silence, so the chunk it
    sees should start close to where the sound actually starts.
    """
    if len(audio) < window * 2:
        return audio

    n = len(audio) // window
    levels = np.sqrt(np.mean(
        np.square(audio[:n * window].reshape(n, window), dtype=np.float64), axis=1))
    loud = np.flatnonzero(levels >= threshold)
    if len(loud) == 0:
        return np.zeros(0, dtype=np.float32)

    pad = int(pad_seconds * SAMPLE_RATE)
    start = max(0, loud[0] * window - pad)
    end = min(len(audio), (loud[-1] + 1) * window + pad)
    return audio[start:end]
