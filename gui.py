"""Voice-to-text recorder — Tkinter GUI.

Run:  venv\\Scripts\\pythonw gui.py    (pythonw hides the console window)
"""

import queue
import threading
import tkinter as tk
from tkinter import ttk, messagebox

import config
import theme
from audio_capture import list_devices
from session import LiveSession
from transcriber import Transcriber, MODEL_SIZES

DEFAULT_ITEM = "<default>"


class App:
    def __init__(self, root):
        self.root = root
        self.cfg = config.load()
        self.transcriber = None
        self.session = None
        self.events = queue.Queue()
        self._last_good_model = self.cfg["model_size"]

        root.title("Voice to Text — offline")
        root.geometry("760x560")
        root.minsize(560, 400)

        self._build_controls()
        self._build_output()

        root.protocol("WM_DELETE_WINDOW", self.on_close)
        root.after(80, self._pump)
        self._load_model_async()

    # --- layout -----------------------------------------------------------

    def _build_controls(self):
        bar = ttk.Frame(self.root, padding=8)
        bar.pack(fill="x")

        self.start_btn = ttk.Button(bar, text="Start", width=10, command=self.start)
        self.start_btn.pack(side="left")
        self.stop_btn = ttk.Button(bar, text="Stop", width=10, command=self.stop, state="disabled")
        self.stop_btn.pack(side="left", padx=(6, 14))

        self.mic_var = tk.BooleanVar(value=self.cfg["capture_mic"])
        self.sys_var = tk.BooleanVar(value=self.cfg["capture_system"])
        ttk.Checkbutton(bar, text="Microphone", variable=self.mic_var).pack(side="left")
        ttk.Checkbutton(bar, text="System audio", variable=self.sys_var).pack(side="left", padx=(8, 14))

        ttk.Label(bar, text="Model").pack(side="left")
        self.model_var = tk.StringVar(value=self.cfg["model_size"])
        model_box = ttk.Combobox(bar, textvariable=self.model_var, values=MODEL_SIZES,
                                 width=9, state="readonly")
        model_box.pack(side="left", padx=(4, 12))
        model_box.bind("<<ComboboxSelected>>", lambda e: self._load_model_async())

        ttk.Label(bar, text="Language").pack(side="left")
        self.lang_var = tk.StringVar(value=self.cfg["language"] or "auto")
        lang_box = ttk.Combobox(bar, textvariable=self.lang_var,
                                values=["auto", "en", "hi", "te", "es", "fr", "de", "ja", "zh"],
                                width=6, state="readonly")
        lang_box.pack(side="left", padx=4)
        lang_box.bind("<<ComboboxSelected>>", lambda e: self._load_model_async())

        row2 = ttk.Frame(self.root, padding=(8, 0, 8, 8))
        row2.pack(fill="x")

        mics, loops = list_devices()
        self.mic_names = [DEFAULT_ITEM] + [str(m.name) for m in mics]
        self.sys_names = [DEFAULT_ITEM] + [str(m.name) for m in loops]

        ttk.Label(row2, text="Mic device").pack(side="left")
        self.mic_dev = tk.StringVar(value=self.cfg["mic_name"] or DEFAULT_ITEM)
        ttk.Combobox(row2, textvariable=self.mic_dev, values=self.mic_names,
                     width=28, state="readonly").pack(side="left", padx=(4, 12))

        ttk.Label(row2, text="System device").pack(side="left")
        self.sys_dev = tk.StringVar(value=self.cfg["system_name"] or DEFAULT_ITEM)
        ttk.Combobox(row2, textvariable=self.sys_dev, values=self.sys_names,
                     width=28, state="readonly").pack(side="left", padx=4)

        self.save_audio_var = tk.BooleanVar(value=self.cfg["save_audio"])
        ttk.Checkbutton(row2, text="Save WAV", variable=self.save_audio_var).pack(side="left", padx=8)

    def _build_output(self):
        # Hand-rolled instead of scrolledtext.ScrolledText: that one bundles a
        # classic Tk scrollbar, which stays light grey under the dark palette.
        wrap = ttk.Frame(self.root)
        wrap.pack(fill="both", expand=True, padx=8)

        self.text = tk.Text(
            # height is deliberately small: Text asks for 24 lines by default,
            # which overflows the window and pushes the rows below it off-screen.
            # expand=True gives it the real estate back.
            wrap, wrap="word", font=("Segoe UI", 11), padx=10, pady=8, height=8,
            background=theme.TEXT_BG, foreground=theme.FG,
            insertbackground=theme.FG,
            selectbackground=theme.SEL_BG, selectforeground=theme.FG,
            relief="flat", borderwidth=0,
            highlightthickness=1, highlightbackground=theme.BORDER,
            highlightcolor=theme.BORDER,
        )
        bar = ttk.Scrollbar(wrap, orient="vertical", command=self.text.yview)
        self.text.configure(yscrollcommand=bar.set)
        bar.pack(side="right", fill="y")
        self.text.pack(side="left", fill="both", expand=True)

        self.text.tag_config("time", foreground=theme.MUTED)
        self.text.tag_config("status", foreground=theme.OK,
                             font=("Segoe UI", 9, "italic"))
        self.text.tag_config("note", foreground=theme.NOTE,
                             font=("Consolas", 10))
        self.text.configure(state="disabled")

        self._build_typing_row()

        foot = ttk.Frame(self.root, padding=8)
        foot.pack(fill="x")
        self.status = ttk.Label(foot, text="loading model ...")
        self.status.pack(side="left")
        ttk.Button(foot, text="Clear", command=self.clear).pack(side="right")
        ttk.Button(foot, text="Copy all", command=self.copy_all).pack(side="right", padx=6)

    def _build_typing_row(self):
        row = ttk.Frame(self.root, padding=(8, 8, 8, 0))
        row.pack(fill="x")

        ttk.Label(row, text="Type").pack(side="left")
        self.note_var = tk.StringVar()
        self.note_entry = ttk.Entry(row, textvariable=self.note_var,
                                    font=("Consolas", 10))
        self.note_entry.pack(side="left", fill="x", expand=True, padx=(8, 8))
        self.note_entry.bind("<Return>", lambda e: self.add_note())
        self.note_btn = ttk.Button(row, text="Add", width=8, command=self.add_note)
        self.note_btn.pack(side="left")
        self._set_typing_enabled(False)

    def _set_typing_enabled(self, on):
        state = "normal" if on else "disabled"
        self.note_entry.configure(state=state)
        self.note_btn.configure(state=state)

    def add_note(self):
        """File whatever is in the type box into the running transcript."""
        text = self.note_var.get().strip()
        if not text or not self.session:
            return
        at = self.session.add_note(text)
        if at is None:
            return
        self.note_var.set("")
        self._append(f"[{int(at // 60):02d}:{int(at % 60):02d}] ", "time")
        self._append(f">> {text}\n\n", "note")

    def _ask_closing_notes(self):
        """Modal prompt after Stop. Returns the lines the user added."""
        dlg = tk.Toplevel(self.root)
        dlg.title("Anything else?")
        dlg.configure(background=theme.BG)
        dlg.transient(self.root)
        dlg.resizable(False, False)

        ttk.Label(dlg, text="Add anything you didn't get down during the session.\n"
                            "One per line — these are saved with the transcript.",
                  padding=(14, 14, 14, 8), justify="left").pack(anchor="w")

        box = tk.Text(dlg, width=62, height=7, wrap="word", font=("Consolas", 10),
                      background=theme.TEXT_BG, foreground=theme.FG,
                      insertbackground=theme.FG, selectbackground=theme.SEL_BG,
                      selectforeground=theme.FG, relief="flat", borderwidth=0,
                      padx=8, pady=6, highlightthickness=1,
                      highlightbackground=theme.BORDER, highlightcolor=theme.ACCENT)
        box.pack(padx=14)

        added = []

        def save():
            added.extend(box.get("1.0", "end").splitlines())
            dlg.destroy()

        btns = ttk.Frame(dlg, padding=14)
        btns.pack(fill="x")
        ttk.Button(btns, text="Save", command=save).pack(side="right")
        ttk.Button(btns, text="Nothing more", command=dlg.destroy).pack(side="right", padx=8)

        # Ctrl+Enter saves; plain Enter is a newline because this box is multi-line.
        dlg.bind("<Control-Return>", lambda e: save())
        dlg.bind("<Escape>", lambda e: dlg.destroy())

        theme.dark_titlebar(dlg)
        dlg.update_idletasks()
        x = self.root.winfo_rootx() + (self.root.winfo_width() - dlg.winfo_width()) // 2
        y = self.root.winfo_rooty() + 90
        dlg.geometry(f"+{max(x, 0)}+{max(y, 0)}")

        box.focus_set()
        dlg.grab_set()
        self.root.wait_window(dlg)
        return added

    # --- model ------------------------------------------------------------

    def _load_model_async(self):
        self.transcriber = None
        self.start_btn.configure(state="disabled")
        size = self.model_var.get()
        lang = None if self.lang_var.get() == "auto" else self.lang_var.get()
        self.status.configure(text=f"loading '{size}' ...")

        def work():
            try:
                t = Transcriber(size, self.cfg["compute_type"], lang)
                self.events.put(("model", t))
            except Exception as exc:
                self.events.put(("model_failed", str(exc)))

        threading.Thread(target=work, daemon=True).start()

    # --- session ----------------------------------------------------------

    def _current_cfg(self):
        cfg = dict(self.cfg)
        cfg["capture_mic"] = self.mic_var.get()
        cfg["capture_system"] = self.sys_var.get()
        cfg["model_size"] = self.model_var.get()
        cfg["language"] = None if self.lang_var.get() == "auto" else self.lang_var.get()
        cfg["mic_name"] = None if self.mic_dev.get() == DEFAULT_ITEM else self.mic_dev.get()
        cfg["system_name"] = None if self.sys_dev.get() == DEFAULT_ITEM else self.sys_dev.get()
        cfg["save_audio"] = self.save_audio_var.get()
        return cfg

    def start(self):
        if not self.transcriber:
            return
        cfg = self._current_cfg()
        if not (cfg["capture_mic"] or cfg["capture_system"]):
            messagebox.showwarning("No source", "Enable the microphone, system audio, or both.")
            return

        self.cfg = cfg
        config.save(cfg)

        self.session = LiveSession(
            cfg, self.transcriber,
            on_text=lambda t, e: self.events.put(("text", (t, e))),
            on_status=lambda m: self.events.put(("status", m)),
            # keep the transcript open so the Stop prompt can still append to it
            defer_finalize=True,
        )
        self.session.start()
        self.start_btn.configure(state="disabled")
        self.stop_btn.configure(state="normal")
        self._set_typing_enabled(True)
        self.status.configure(text="recording ...")

    def stop(self):
        if not self.session:
            return
        self.stop_btn.configure(state="disabled")
        self.status.configure(text="finishing last chunk ...")
        session = self.session
        session.stop()

        def wait():
            session.join(timeout=120)
            self.events.put(("stopped", None))

        threading.Thread(target=wait, daemon=True).start()

    # --- event pump -------------------------------------------------------

    def _pump(self):
        try:
            while True:
                kind, payload = self.events.get_nowait()
                if kind == "text":
                    text, elapsed = payload
                    self._append(f"[{int(elapsed // 60):02d}:{int(elapsed % 60):02d}] ", "time")
                    self._append(text + "\n\n")
                elif kind == "status":
                    self._append(f"{payload}\n", "status")
                    self.status.configure(text=str(payload)[:90])
                elif kind == "model":
                    self.transcriber = payload
                    self._last_good_model = self.model_var.get()
                    self.start_btn.configure(state="normal")
                    self.status.configure(text=f"ready — model '{self.model_var.get()}'")
                elif kind == "model_failed":
                    # Fall back to the last model that loaded so the app stays usable.
                    self.status.configure(text="model failed to load")
                    messagebox.showerror("Model", str(payload))
                    if self.model_var.get() != self._last_good_model:
                        self.model_var.set(self._last_good_model)
                        self._load_model_async()
                elif kind == "stopped":
                    self._finish_session()
                elif kind == "error":
                    self.status.configure(text=str(payload))
                    messagebox.showerror("Error", str(payload))
        except queue.Empty:
            pass
        self.root.after(80, self._pump)

    def _finish_session(self):
        """Recording has stopped: offer a last chance to type, then close the file."""
        session, self.session = self.session, None
        self._set_typing_enabled(False)
        self.stop_btn.configure(state="disabled")
        if not session:
            return

        notes = [] if session.error else self._ask_closing_notes()
        for note in notes:
            if note.strip():
                at = session.elapsed()
                self._append(f"[{int(at // 60):02d}:{int(at % 60):02d}] ", "time")
                self._append(f">> {note.strip()}\n\n", "note")
        session.finalize(notes)

        self.start_btn.configure(state="normal")
        self.status.configure(text="stopped")

    def _append(self, text, tag=None):
        self.text.configure(state="normal")
        self.text.insert("end", text, tag or ())
        self.text.see("end")
        self.text.configure(state="disabled")

    def clear(self):
        self.text.configure(state="normal")
        self.text.delete("1.0", "end")
        self.text.configure(state="disabled")

    def copy_all(self):
        self.root.clipboard_clear()
        self.root.clipboard_append(self.text.get("1.0", "end").strip())
        self.status.configure(text="copied to clipboard")

    def on_close(self):
        if self.session:
            # Closing the window means "done" — save what's there, don't prompt.
            self.session.stop()
            self.session.join(timeout=10)
            self.session.finalize()
        config.save(self._current_cfg())
        self.root.destroy()


def main():
    root = tk.Tk()
    theme.apply(root)
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()
