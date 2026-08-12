"""Dark theme for the Tkinter GUI.

Windows' native ttk themes ("vista"/"xpnative") draw widgets through the OS and
silently ignore background colours, so dark mode has to build on "clam", which is
drawn by Tk itself and is fully styleable.
"""

import tkinter as tk
from tkinter import ttk

# --- palette --------------------------------------------------------------

BG = "#24272c"        # window + control bars
FIELD = "#1b1e22"     # interior of comboboxes
TEXT_BG = "#16181b"   # transcript area, darker so it reads as the content well
BTN = "#31353c"
BTN_HOVER = "#3c424a"
BTN_DOWN = "#2a2e34"
FG = "#e6e8eb"
MUTED = "#8b929c"     # field captions, timestamps
DISABLED = "#565c65"
BORDER = "#3a3f47"
ACCENT = "#4da3ff"    # focus, checkmarks, dropdown selection
OK = "#3ddc97"        # status messages
NOTE = "#f0b849"      # lines the user typed rather than spoke
SEL_BG = "#2f4a6d"    # text selection


def apply(root):
    """Switch the whole app to the dark palette. Safe to call once at startup."""
    style = ttk.Style()
    try:
        style.theme_use("clam")
    except tk.TclError:
        return  # no clam: leave the default theme rather than half-styling it

    root.configure(background=BG)

    style.configure(
        ".",
        background=BG, foreground=FG, fieldbackground=FIELD,
        bordercolor=BORDER, lightcolor=BG, darkcolor=BG,
        troughcolor=FIELD, focuscolor=ACCENT, insertcolor=FG,
    )
    style.configure("TFrame", background=BG)
    style.configure("TLabel", background=BG, foreground=MUTED)

    style.configure("TButton", background=BTN, foreground=FG, bordercolor=BORDER,
                    relief="flat", padding=(10, 5), focusthickness=0)
    style.map(
        "TButton",
        background=[("disabled", BG), ("pressed", BTN_DOWN), ("active", BTN_HOVER)],
        foreground=[("disabled", DISABLED)],
        bordercolor=[("disabled", BORDER), ("active", ACCENT)],
    )

    style.configure("TCheckbutton", background=BG, foreground=FG, focuscolor=BG,
                    indicatorbackground=FIELD, indicatorforeground=ACCENT,
                    bordercolor=BORDER, padding=(2, 2))
    style.map(
        "TCheckbutton",
        background=[("active", BG)],
        foreground=[("disabled", DISABLED)],
        indicatorbackground=[("active", BTN), ("selected", FIELD)],
        bordercolor=[("active", ACCENT)],
    )
    _checkmark_indicator(style)

    style.configure("TCombobox", foreground=FG, background=BTN, arrowcolor=MUTED,
                    fieldbackground=FIELD, bordercolor=BORDER, padding=(6, 4))
    style.map(
        "TCombobox",
        fieldbackground=[("readonly", FIELD), ("disabled", BG)],
        foreground=[("disabled", DISABLED)],
        arrowcolor=[("active", ACCENT)],
        bordercolor=[("focus", ACCENT), ("active", ACCENT)],
        # A readonly combobox renders its value as "selected" text; without this
        # it shows up as a bright OS-blue block.
        selectbackground=[("readonly", FIELD)],
        selectforeground=[("readonly", FG)],
    )

    style.configure("TEntry", foreground=FG, fieldbackground=FIELD, insertcolor=FG,
                    bordercolor=BORDER, lightcolor=BORDER, darkcolor=BORDER,
                    padding=(6, 5))
    style.map(
        "TEntry",
        bordercolor=[("focus", ACCENT)],
        lightcolor=[("focus", ACCENT)], darkcolor=[("focus", ACCENT)],
        fieldbackground=[("disabled", BG)],
        foreground=[("disabled", DISABLED)],
    )

    style.configure("Vertical.TScrollbar", background=BTN, troughcolor=TEXT_BG,
                    bordercolor=TEXT_BG, arrowcolor=MUTED, relief="flat")
    style.map("Vertical.TScrollbar",
              background=[("pressed", ACCENT), ("active", BTN_HOVER)],
              arrowcolor=[("active", FG)])

    # The combobox dropdown is a classic Tk listbox, reachable only via the
    # option database.
    root.option_add("*TCombobox*Listbox.background", FIELD)
    root.option_add("*TCombobox*Listbox.foreground", FG)
    root.option_add("*TCombobox*Listbox.selectBackground", ACCENT)
    root.option_add("*TCombobox*Listbox.selectForeground", BG)
    root.option_add("*TCombobox*Listbox.borderWidth", 0)

    dark_titlebar(root)


# Tk drops PhotoImages that nothing references, taking the indicator with them.
_IMAGES = []

_BOX = 16
_PAD = 5  # blank columns after the box, standing in for indicator margin


def _indicator_image(fill, border, tick):
    """16x16 checkbox, optionally with a checkmark, plus right-hand padding."""
    px = [[fill] * _BOX for _ in range(_BOX)]
    for i in range(_BOX):
        px[0][i] = px[_BOX - 1][i] = border
        px[i][0] = px[i][_BOX - 1] = border

    if tick:
        stroke = [(4, 8), (5, 9), (6, 10), (7, 11),
                  (8, 10), (9, 9), (10, 8), (11, 7), (12, 6)]
        for x, y in stroke:
            px[y][x] = tick
            px[y - 1][x] = tick  # 2px thick so it reads at 100% scaling

    for row in px:
        row.extend([BG] * _PAD)
    return " ".join("{" + " ".join(row) + "}" for row in px)


def _checkmark_indicator(style):
    """Swap clam's ✗ indicator for a real checkmark.

    Overrides the default TCheckbutton layout, so existing widgets need no
    changes. The padding columns are BG-coloured rather than transparent, which
    is fine because every checkbutton here sits on the window background.
    """
    try:
        off = tk.PhotoImage(width=_BOX + _PAD, height=_BOX)
        off.put(_indicator_image(FIELD, BORDER, None))
        on = tk.PhotoImage(width=_BOX + _PAD, height=_BOX)
        on.put(_indicator_image(ACCENT, ACCENT, "#ffffff"))
        _IMAGES.extend([off, on])

        style.element_create("dark.Checkbutton.indicator", "image", off,
                             ("selected", on), sticky="")
        style.layout("TCheckbutton", [
            ("Checkbutton.padding", {"sticky": "nswe", "children": [
                ("dark.Checkbutton.indicator", {"side": "left", "sticky": ""}),
                ("Checkbutton.focus", {"side": "left", "sticky": "w", "children": [
                    ("Checkbutton.label", {"sticky": "nswe"}),
                ]}),
            ]}),
        ])
    except tk.TclError:
        pass  # element already exists (apply called twice) — keep clam's default


def dark_titlebar(window):
    """Ask Windows for a dark title bar (Win10 1809+). No-op elsewhere."""
    try:
        import ctypes

        window.update_idletasks()
        hwnd = ctypes.windll.user32.GetParent(window.winfo_id())
        flag = ctypes.c_int(1)
        # 20 is DWMWA_USE_IMMERSIVE_DARK_MODE; early Win10 builds used 19.
        for attr in (20, 19):
            ok = ctypes.windll.dwmapi.DwmSetWindowAttribute(
                hwnd, attr, ctypes.byref(flag), ctypes.sizeof(flag)
            )
            if ok == 0:
                break
        # The title bar only repaints on a visibility change.
        window.withdraw()
        window.deiconify()
    except Exception:
        pass
