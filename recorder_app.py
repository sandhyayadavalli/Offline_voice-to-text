r"""Voice-to-text recorder — command line interface.

Run:  venv\Scripts\python recorder_app.py
"""

import time
from datetime import datetime

import config
from audio_capture import DualRecorder, list_devices, save_wav, rms, trim_silence
from session import LiveSession, TranscriptWriter
from transcriber import Transcriber, MODEL_SIZES, cached_models, download_model
from config import TRANSCRIPT_DIR

_model_cache = {}


def get_transcriber(cfg):
    key = (cfg["model_size"], cfg["compute_type"], cfg["language"])
    if key not in _model_cache:
        print(f"loading whisper '{cfg['model_size']}' ...", end=" ", flush=True)
        t0 = time.time()
        _model_cache.clear()
        _model_cache[key] = Transcriber(cfg["model_size"], cfg["compute_type"], cfg["language"])
        print(f"ready ({time.time() - t0:.1f}s)")
    return _model_cache[key]


def sources_label(cfg):
    parts = []
    if cfg["capture_mic"]:
        parts.append("mic")
    if cfg["capture_system"]:
        parts.append("system")
    return "+".join(parts) if parts else "none"


def ask_closing_notes():
    """Last chance to type things the transcription missed. Blank line ends it."""
    print("\nadd anything you didn't get down? (blank line to finish)")
    notes = []
    while True:
        try:
            line = input("  >> ").strip()
        except (EOFError, KeyboardInterrupt):
            break
        if not line:
            break
        notes.append(line)
    return notes


# --- menu actions ---------------------------------------------------------

def record_and_transcribe(cfg):
    try:
        seconds = float(input("seconds to record [10]: ").strip() or 10)
    except ValueError:
        print("not a number")
        return

    transcriber = get_transcriber(cfg)
    print(f"recording {seconds:g}s from {sources_label(cfg)} ...")
    with DualRecorder(cfg) as recorder:
        for name in recorder.device_names():
            print("  " + name)
        audio = recorder.read(seconds)

    print(f"level: {rms(audio):.4f} — transcribing ...")
    text = transcriber.transcribe(trim_silence(audio, cfg["silence_rms"]))

    writer = TranscriptWriter()
    if text:
        writer.write(text)
        print("\n" + text + "\n")
    else:
        print("\n(nothing recognised — check levels or raise the gain)\n")
    for note in ask_closing_notes():
        writer.write_note(note)
    writer.close()
    print(f"saved to {writer.path}")

    if cfg["save_audio"]:
        path = save_wav(writer.path.with_suffix(".wav"), audio)
        print(f"audio saved to {path}")


def live_mode(cfg):
    transcriber = get_transcriber(cfg)
    mode = cfg["chunk_mode"]
    detail = (f"cuts on a {cfg['silence_hold_seconds']}s pause, "
              f"{cfg['min_chunk_seconds']}-{cfg['max_chunk_seconds']}s chunks"
              if mode == "adaptive" else f"{cfg['fixed_chunk_seconds']}s chunks")
    print(f"live mode ({mode}: {detail})")
    print("type a line + Enter to file it into the transcript; "
          "blank Enter to stop\n")

    def on_text(text, elapsed):
        print(f"[{int(elapsed // 60):02d}:{int(elapsed % 60):02d}] {text}")

    def on_status(msg):
        print(f"  ({msg})")

    session = LiveSession(cfg, transcriber, on_text, on_status, defer_finalize=True)
    session.start()
    while True:
        try:
            line = input()
        except (KeyboardInterrupt, EOFError):
            break
        if not line.strip():
            break
        if session.add_note(line) is None:
            print("  (not saved — session already closed)")

    print("  (stopping, finishing last chunk ...)")
    session.stop()
    session.join(timeout=120)
    session.finalize([] if session.error else ask_closing_notes())


def test_devices(cfg):
    mics, loops = list_devices()
    print("\nmicrophones:")
    for m in mics:
        print(f"  {m.name}")
    print("loopback (system audio):")
    for m in loops:
        print(f"  {m.name}")

    if input("\nrecord a 5s test WAV from each? [y/N]: ").strip().lower() != "y":
        return

    TRANSCRIPT_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%H-%M-%S")
    for label, only_mic, only_sys in (("mic", True, False), ("system", False, True)):
        probe = dict(cfg, capture_mic=only_mic, capture_system=only_sys)
        print(f"\nrecording 5s of {label} audio ... (play something for the system test)")
        try:
            with DualRecorder(probe) as recorder:
                audio = recorder.read(5)
        except Exception as exc:
            print(f"  failed: {exc}")
            continue
        path = save_wav(TRANSCRIPT_DIR / f"test_{label}_{stamp}.wav", audio)
        level = rms(audio)
        verdict = "sounds like real audio" if level > 0.005 else "SILENT — check the device"
        print(f"  {path.name}  level={level:.4f}  ({verdict})")


def toggle(cfg, key, label):
    cfg[key] = not cfg[key]
    print(f"{label}: {'on' if cfg[key] else 'off'}")


def settings_menu(cfg):
    while True:
        print(f"""
--- settings ---
 1. model size ............ {cfg['model_size']}
 2. language .............. {cfg['language'] or 'auto-detect'}
 3. capture mic ........... {'on' if cfg['capture_mic'] else 'off'}
 4. capture system audio .. {'on' if cfg['capture_system'] else 'off'}
 5. mic gain .............. {cfg['mic_gain']}
 6. system gain ........... {cfg['system_gain']}
 7. chunk mode ............ {cfg['chunk_mode']}
 8. chunk timings ......... min {cfg['min_chunk_seconds']}s / max {cfg['max_chunk_seconds']}s / fixed {cfg['fixed_chunk_seconds']}s
 9. save raw audio ........ {'on' if cfg['save_audio'] else 'off'}
10. pick devices
 0. back""")
        choice = input("> ").strip()
        try:
            if choice == "1":
                have = cached_models()
                for m in MODEL_SIZES:
                    print(f"  {m:10s} {'downloaded' if m in have else '(needs a one-time download)'}")
                v = input("model: ").strip()
                if v not in MODEL_SIZES:
                    print("unknown size")
                elif v in have or input(f"'{v}' is not downloaded. Download now? [y/N]: ").strip().lower() == "y":
                    if v not in have:
                        print("downloading (needs internet, one time) ...", end=" ", flush=True)
                        download_model(v, cfg["compute_type"])
                        print("done")
                    cfg["model_size"] = v
                    _model_cache.clear()
            elif choice == "2":
                v = input("language code (en, hi, es ... or blank for auto): ").strip()
                cfg["language"] = v or None
                _model_cache.clear()
            elif choice == "3":
                toggle(cfg, "capture_mic", "mic")
            elif choice == "4":
                toggle(cfg, "capture_system", "system audio")
            elif choice == "5":
                cfg["mic_gain"] = float(input("mic gain [1.0]: ").strip() or 1.0)
            elif choice == "6":
                cfg["system_gain"] = float(input("system gain [1.0]: ").strip() or 1.0)
            elif choice == "7":
                cfg["chunk_mode"] = "fixed" if cfg["chunk_mode"] == "adaptive" else "adaptive"
                print("chunk mode:", cfg["chunk_mode"])
            elif choice == "8":
                cfg["min_chunk_seconds"] = float(input(f"min seconds [{cfg['min_chunk_seconds']}]: ").strip() or cfg["min_chunk_seconds"])
                cfg["max_chunk_seconds"] = float(input(f"max seconds [{cfg['max_chunk_seconds']}]: ").strip() or cfg["max_chunk_seconds"])
                cfg["fixed_chunk_seconds"] = float(input(f"fixed seconds [{cfg['fixed_chunk_seconds']}]: ").strip() or cfg["fixed_chunk_seconds"])
            elif choice == "9":
                toggle(cfg, "save_audio", "save raw audio")
            elif choice == "10":
                device_menu(cfg)
            elif choice == "0":
                config.save(cfg)
                return
            else:
                print("?")
        except ValueError:
            print("not a number")
        config.save(cfg)


def device_menu(cfg):
    mics, loops = list_devices()
    print("\nmicrophones (0 = system default):")
    print("  0. <default>")
    for i, m in enumerate(mics, 1):
        print(f"  {i}. {m.name}")
    v = input("mic choice: ").strip()
    if v.isdigit():
        i = int(v)
        cfg["mic_name"] = None if i == 0 else str(mics[i - 1].name) if i <= len(mics) else cfg["mic_name"]

    print("\nsystem audio / loopback (0 = default speaker):")
    print("  0. <default>")
    for i, m in enumerate(loops, 1):
        print(f"  {i}. {m.name}")
    v = input("system choice: ").strip()
    if v.isdigit():
        i = int(v)
        cfg["system_name"] = None if i == 0 else str(loops[i - 1].name) if i <= len(loops) else cfg["system_name"]


def open_transcripts():
    TRANSCRIPT_DIR.mkdir(parents=True, exist_ok=True)
    files = sorted(TRANSCRIPT_DIR.glob("transcript_*.txt"), reverse=True)
    if not files:
        print("no transcripts yet")
        return
    print(f"\n{len(files)} transcript(s) in {TRANSCRIPT_DIR}:")
    for f in files[:15]:
        print(f"  {f.name}  ({f.stat().st_size} bytes)")


def main():
    cfg = config.load()
    print("=" * 56)
    print(" voice-to-text  —  offline, local, mic + system audio")
    print("=" * 56)

    while True:
        print(f"""
sources: {sources_label(cfg)}   model: {cfg['model_size']}   lang: {cfg['language'] or 'auto'}

 1. record for N seconds, then transcribe
 2. live mode (continuous)
 3. test audio devices
 4. settings
 5. list transcripts
 0. quit""")
        try:
            choice = input("> ").strip()
        except (EOFError, KeyboardInterrupt):
            break

        try:
            if choice == "1":
                record_and_transcribe(cfg)
            elif choice == "2":
                live_mode(cfg)
            elif choice == "3":
                test_devices(cfg)
            elif choice == "4":
                settings_menu(cfg)
            elif choice == "5":
                open_transcripts()
            elif choice in ("0", "q"):
                break
            else:
                print("?")
        except KeyboardInterrupt:
            print("\ncancelled")
        except Exception as exc:
            print(f"error: {exc}")

    config.save(cfg)
    print("bye")


if __name__ == "__main__":
    main()
