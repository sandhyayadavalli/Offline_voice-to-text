# Voice to Text

Offline transcription of your microphone and your computer's own audio at the same
time, on this machine only. Nothing is sent anywhere. The only step that ever needs
internet is downloading a Whisper model the first time you select it.

Windows only — it uses WASAPI loopback to capture system audio.

## Setup

Needs Python 3.9 or newer. Double-click **`setup.bat`** once; it creates the
virtual environment and installs the packages.

Or by hand:

```bash
python -m venv venv
venv\Scripts\python -m pip install -r requirements.txt
```

The first launch downloads a Whisper model (~141 MB for `base`) and needs internet
that one time. After that it runs fully offline.

## Running it

Double-click `run_gui.bat` for the window with Start/Stop buttons, or `run_cli.bat`
for the menu in a terminal.

From a shell:

```bash
venv/Scripts/python recorder_app.py
```

## What each file does

| File | Role |
| --- | --- |
| `audio_capture.py` | Opens the mic and speaker-loopback devices, mixes them to 16 kHz mono |
| `transcriber.py` | Loads Whisper and turns audio into text |
| `session.py` | The live loop: chunk the stream, transcribe, append to the transcript file |
| `recorder_app.py` | Terminal menu |
| `gui.py` | Tkinter window |
| `config.py` | Settings, saved to `settings.json` |
| `transcripts/` | Output, one timestamped `.txt` per session |

## The two capture sources

**Microphone** is your voice. **System audio** is everything your speakers are
playing, captured through a WASAPI loopback device — so a video call, a video, or
a meeting gets transcribed without a physical cable. Either can be turned off; with
both on they are mixed into a single track, so the transcript reads as one
conversation rather than two labelled speakers.

Use "test audio devices" in the CLI menu to see which devices your machine offers,
then pick them under settings if the defaults are not the right ones.

## Live mode chunking

Whisper needs a few seconds of audio at a time, so the stream has to be cut into
pieces. Cutting on a fixed timer slices words in half at the boundary.

The default `adaptive` mode instead waits for a pause: once at least
`min_chunk_seconds` has been recorded, it cuts at the first stretch of quiet
lasting `silence_hold_seconds`. If someone talks without pausing, it force-cuts at
`max_chunk_seconds`. Switch to `fixed` in settings if you would rather have
predictable timing.

## Model sizes

Each model downloads once, then works offline forever. `base` is the default.

Measured on one laptop's CPU with a 9-second clip, where the correct text was
"The quick brown fox jumps over the lazy dog near the river bank":

| Size | Disk | Speed | Result on that clip |
| --- | --- | --- | --- |
| `base` | 141 MB | 6.6x realtime | "I guess a quick brown **box** ... river bank **or logs or any data**" |
| `medium` | 1.4 GB | 0.9x realtime | exactly right |

The speed column is what matters for live mode. `base` transcribed six seconds of
audio per second there, so it kept up comfortably. `medium` was slower than
realtime, which means during a long session it falls further and further behind —
use it for the record-then-transcribe mode, not live mode. Your numbers will differ
with your CPU.

`small` is the untested middle ground and is probably the best all-round choice;
it needs a one-time download of roughly 500 MB. The CLI settings menu offers to
fetch it for you.

Changing the model in either interface reloads it automatically. Picking one that
has not been downloaded fails immediately with a message saying so, rather than
quietly pulling a gigabyte over your connection.

## If the transcript is empty

Use "test audio devices" in the CLI menu. It records five seconds from each source
and reports a level; anything reading `SILENT` means that device is not the one
carrying the sound. Pick a different device under settings, or raise `mic_gain` /
`system_gain` if the level is real but very low.

System audio reads as silent when nothing is playing — that is correct, not a fault.

## Notes on accuracy

Silence is filtered two ways: chunks below `silence_rms` never reach the model, and
segments Whisper itself flags as probably-not-speech are dropped. Without that
second filter, Whisper invents plausible sentences out of room tone.

`language` is set to `en`. Setting it to auto-detect costs a little speed and can
guess wrong on short chunks, so leave it pinned if you always speak one language.
