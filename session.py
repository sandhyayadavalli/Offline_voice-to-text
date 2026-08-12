"""Live transcription session: records continuously, cuts the stream into chunks,
transcribes each one, and reports lines back through a callback.

Chunking modes:
  adaptive - wait for a pause in the audio before cutting, so words are not sliced
             in half at a boundary. Falls back to a hard cut at max_chunk_seconds.
  fixed    - cut every fixed_chunk_seconds regardless of what is being said.
"""

import threading
import time
from datetime import datetime
from pathlib import Path

import numpy as np

from audio_capture import DualRecorder, rms, save_wav, trim_silence
from config import SAMPLE_RATE, TRANSCRIPT_DIR

WINDOW = int(0.1 * SAMPLE_RATE)  # silence is measured over 100 ms windows

NOTE_MARK = ">>"  # marks a typed line, so speech and typing stay distinguishable


def _stamp(elapsed):
    if elapsed is None:
        return ""
    return f"[{int(elapsed // 60):02d}:{int(elapsed % 60):02d}] "


class TranscriptWriter:
    """Appends each line to a timestamped file, flushing so a crash loses nothing.

    Typed notes arrive on the GUI thread while transcribed speech arrives on the
    session thread, so every write goes through a lock.
    """

    def __init__(self, directory=TRANSCRIPT_DIR, stamp=None):
        directory = Path(directory)
        directory.mkdir(parents=True, exist_ok=True)
        stamp = stamp or datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
        # The stamp only resolves to the second, and the file is opened for
        # append — without this, two sessions started in the same second would
        # silently end up sharing one transcript.
        path = directory / f"transcript_{stamp}.txt"
        n = 2
        while path.exists():
            path = directory / f"transcript_{stamp}_{n}.txt"
            n += 1
        self.path = path
        self.stamp = stamp
        self._lock = threading.Lock()
        self._fh = self.path.open("a", encoding="utf-8")
        self._fh.write(f"# session started {datetime.now():%Y-%m-%d %H:%M:%S}\n\n")
        self._fh.flush()

    def _emit(self, line):
        with self._lock:
            if self._fh.closed:
                return False
            self._fh.write(line + "\n")
            self._fh.flush()
            return True

    def write(self, text, elapsed=None):
        return self._emit(_stamp(elapsed) + text)

    def write_note(self, text, elapsed=None):
        """Record a line the user typed rather than spoke."""
        return self._emit(f"{_stamp(elapsed)}{NOTE_MARK} {text}")

    def close(self):
        with self._lock:
            if not self._fh.closed:
                self._fh.write(f"\n# session ended {datetime.now():%Y-%m-%d %H:%M:%S}\n")
                self._fh.close()


class LiveSession(threading.Thread):
    """Runs the record/chunk/transcribe loop until stop() is called.

    on_text(text, elapsed_seconds) is called for each transcribed line.
    on_status(message) is called for lifecycle messages.
    """

    def __init__(self, cfg, transcriber, on_text, on_status=None, defer_finalize=False):
        super().__init__(daemon=True)
        self.cfg = cfg
        self.transcriber = transcriber
        self.on_text = on_text
        self.on_status = on_status or (lambda m: None)
        # not `_stop`: that name is taken by threading.Thread's own internals
        self._stop_evt = threading.Event()
        self.writer = None
        self.error = None
        self._all_audio = []
        # When set, run() leaves the transcript open on exit so the caller can
        # still append to it (the GUI asks for closing notes after Stop). The
        # caller then owns finalize(); on an error run() closes it regardless.
        self.defer_finalize = defer_finalize
        self._started_at = None
        self._final_lock = threading.Lock()
        self._finalized = False
        # Opening the audio devices takes a moment, so a note can be typed before
        # the transcript file exists. Hold those until run() has one.
        self._note_lock = threading.Lock()
        self._pending_notes = []

    def stop(self):
        self._stop_evt.set()

    def elapsed(self):
        return time.time() - self._started_at if self._started_at else 0.0

    def add_note(self, text):
        """Append a typed line to the transcript. Safe from any thread.

        Returns the offset it was filed under, or None if it could not be kept.
        """
        text = text.strip()
        if not text:
            return None
        at = self.elapsed()
        with self._note_lock:
            if self.writer is None:
                self._pending_notes.append((text, at))
                return at
            writer = self.writer
        return at if writer.write_note(text, at) else None

    def _open_transcript(self):
        """Create the transcript and drain anything typed while it didn't exist."""
        writer = TranscriptWriter()
        with self._note_lock:
            self.writer = writer
            pending, self._pending_notes = self._pending_notes, []
            # Written under the lock so a concurrent add_note cannot overtake them.
            for text, at in pending:
                writer.write_note(text, at)

    def finalize(self, notes=()):
        """Write any closing notes, save the audio, close the file. Runs once."""
        with self._final_lock:
            if self._finalized:
                return
            self._finalized = True

        if self.writer:
            for note in notes:
                if note.strip():
                    self.writer.write_note(note.strip(), self.elapsed())
        if self.cfg["save_audio"] and self._all_audio and self.writer:
            path = self.writer.path.with_suffix(".wav")
            save_wav(path, np.concatenate(self._all_audio))
            self.on_status(f"audio saved to {path.name}")
        if self.writer:
            self.writer.close()
            self.on_status(f"transcript saved to {self.writer.path}")

    def run(self):
        cfg = self.cfg
        adaptive = cfg["chunk_mode"] == "adaptive"
        min_len = int(cfg["min_chunk_seconds"] * SAMPLE_RATE)
        max_len = int(cfg["max_chunk_seconds"] * SAMPLE_RATE)
        fixed_len = int(cfg["fixed_chunk_seconds"] * SAMPLE_RATE)
        hold_windows = max(1, int(cfg["silence_hold_seconds"] / 0.1))
        threshold = cfg["silence_rms"]

        buffer = np.zeros(0, dtype=np.float32)
        silent_windows = 0
        scanned = 0          # how much of `buffer` has been checked for silence
        last_text = None
        start = time.time()

        self._started_at = start

        try:
            self._open_transcript()
            with DualRecorder(cfg) as recorder:
                self.on_status("listening — " + " | ".join(recorder.device_names()))
                while not self._stop_evt.is_set():
                    block = recorder.read_available()
                    if len(block) == 0:
                        time.sleep(0.05)
                        continue

                    buffer = np.concatenate([buffer, block])
                    if cfg["save_audio"]:
                        self._all_audio.append(block)

                    while scanned + WINDOW <= len(buffer):
                        window = buffer[scanned:scanned + WINDOW]
                        silent_windows = silent_windows + 1 if rms(window) < threshold else 0
                        scanned += WINDOW

                    if adaptive:
                        cut = (len(buffer) >= min_len and silent_windows >= hold_windows) \
                              or len(buffer) >= max_len
                    else:
                        cut = len(buffer) >= fixed_len

                    if not cut:
                        continue

                    chunk, buffer = buffer, np.zeros(0, dtype=np.float32)
                    silent_windows = 0
                    scanned = 0

                    chunk = trim_silence(chunk, threshold)
                    if len(chunk) < SAMPLE_RATE // 2:
                        continue  # nothing but silence, don't bother the model

                    text = self.transcriber.transcribe(chunk, initial_prompt=last_text)
                    if text and text != last_text:
                        elapsed = time.time() - start
                        self.writer.write(text, elapsed)
                        self.on_text(text, elapsed)
                        last_text = text

                # flush whatever is left in the buffer on stop
                tail = trim_silence(buffer, threshold)
                if len(tail) > SAMPLE_RATE // 2:
                    text = self.transcriber.transcribe(tail, initial_prompt=last_text)
                    if text and text != last_text:
                        elapsed = time.time() - start
                        self.writer.write(text, elapsed)
                        self.on_text(text, elapsed)

        except Exception as exc:
            self.error = exc
            self.on_status(f"error: {exc}")
        finally:
            # On error there is nothing to prompt for, so close up even when the
            # caller asked to defer.
            if self.error is not None or not self.defer_finalize:
                self.finalize()
