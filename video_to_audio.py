"""Husnexa Clip Voice - video to audio, clean voice and transcripts  (ffmpeg + tkinter, optional AI add-ons)

Everything is optional - each feature has its own checkbox:
  [x] Audio file (MP3 / WAV / M4A / FLAC / OGG / OPUS)
  [ ] Remove music, keep voice only   (AI: Demucs)
  [ ] Remove noise                     (ffmpeg)
  [ ] Normalize volume                 (ffmpeg)
  [ ] Transcript TXT                   (AI: Whisper)
  [ ] SRT subtitle                     (AI: Whisper)
Whole video or only a selected part (start + end/duration).
AI feature packages are installed into a separate folder (venv); the system Python is not touched.
"""
import glob
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

APP_ID = "Husnexa.ClipVoice"
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def marker(which):
    """File written only when an AI install finished OK (a half-finished install must not look ready)."""
    base = os.environ.get("LOCALAPPDATA", os.path.expanduser("~"))
    return os.path.join(base, "VideoToAudio", f"ready_{which}.ok")


BELOW_NORMAL = getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0x00004000)
FROZEN = getattr(sys, "frozen", False)  # running as the packaged .exe
HERE = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(os.environ.get("LOCALAPPDATA", os.path.expanduser("~")), "VideoToAudio")
VENV_DIR = os.path.join(DATA_DIR, "venv")
VENV_PY = os.path.join(VENV_DIR, "Scripts", "python.exe")
SEP_SCRIPT = os.path.join(HERE, "separate_voice.py")
TRANS_SCRIPT = os.path.join(HERE, "transcribe.py")

# ---- themes: switchable inside the app, the choice is remembered
SETTINGS_FILE = os.path.join(DATA_DIR, "settings.json")
THEMES = {
    "Graphite": dict(BG="#1e1f22", FIELD="#16171a", BORDER="#3a3d42", BORDER_DIM="#2c2e32", FG="#e8e8ea",
                     MUTED="#9a9da5", DIS="#5f636b", BTN="#2b2d31", BTN_ACTIVE="#383b41",
                     DISFIELD="#151618", DIS_SEL="#3a3d42", DARK=True),
    "Midnight": dict(BG="#0f1729", FIELD="#0a1020", BORDER="#26324f", BORDER_DIM="#1c2641", FG="#e6ecf7",
                     MUTED="#8b9bb8", DIS="#566480", BTN="#1a2542", BTN_ACTIVE="#243357",
                     DISFIELD="#0c1220", DIS_SEL="#2a3654", DARK=True),
    "Light": dict(BG="#f3f4f6", FIELD="#ffffff", BORDER="#cfd4dc", BORDER_DIM="#e1e4ea", FG="#1f2933",
                  MUTED="#5f6b7a", DIS="#a0a8b4", BTN="#e6e9ee", BTN_ACTIVE="#d9dde4",
                  DISFIELD="#eceef2", DIS_SEL="#c4cad4", DARK=False),
}
ACCENTS = {  # accent, hover, pressed, soft (used for section headings on dark themes)
    "Blue": ("#3b82f6", "#5b9bff", "#2c68cc", "#7db4ff"),
    "Emerald": ("#10b981", "#34d399", "#0d9468", "#6ee7b7"),
    "Teal": ("#14b8a6", "#2dd4bf", "#0e9488", "#5eead4"),
    "Violet": ("#8b5cf6", "#a78bfa", "#6d3fe0", "#c4b5fd"),
    "Orange": ("#f97316", "#fb923c", "#d9600c", "#fdba74"),
    "Rose": ("#f43f5e", "#fb7185", "#d0243f", "#fda4af"),
}


def load_settings():
    try:
        with open(SETTINGS_FILE, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def save_settings(d):
    try:
        os.makedirs(DATA_DIR, exist_ok=True)
        with open(SETTINGS_FILE, "w", encoding="utf-8") as f:
            json.dump(d, f)
    except OSError:
        pass


def _lum(c):
    c = c.lstrip("#")
    r, g, b = (int(c[i:i + 2], 16) / 255 for i in (0, 2, 4))
    f = lambda v: v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4
    return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b)


def _contrast(a, b):
    hi, lo = sorted((_lum(a), _lum(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


def _mix(a, b, t):
    a, b = a.lstrip("#"), b.lstrip("#")
    return "#" + "".join(f"{round(int(a[i:i + 2], 16) * (1 - t) + int(b[i:i + 2], 16) * t):02x}" for i in (0, 2, 4))


def _readable(color, bg, toward, ratio=4.5):
    """Nudge `color` toward `toward` until it reaches `ratio`:1 against `bg`."""
    for _ in range(30):
        if _contrast(color, bg) >= ratio:
            break
        color = _mix(color, toward, 0.07)
    return color


def set_palette(theme, accent):
    th = THEMES.get(theme, THEMES["Graphite"])
    a, hover, pressed, soft = ACCENTS.get(accent, ACCENTS["Blue"])
    dark_label, light_label = "#0b1220", "#ffffff"
    # label colour that reads best on the accent (used for the tick/dot inside checkboxes too)
    label = light_label if _contrast(light_label, a) >= _contrast(dark_label, a) else dark_label
    away = "#000000" if label == light_label else "#ffffff"       # direction that raises the contrast
    fill = _readable(a, label, away)                               # Convert button fill: label >= 4.5:1
    # accent-coloured text / focus ring that stays readable on this theme's background
    text = _readable(soft if th["DARK"] else pressed, th["BG"], "#ffffff" if th["DARK"] else "#000000")
    globals().update(th)
    globals().update(ACCENT=a, ACCENT_HOVER=hover, ACCENT_DARK=pressed, ACCENT_TEXT=text, ACCENT_SOFT=text,
                     IND_FG=label, BTN_TEXT=label, BTN_ACC=fill,
                     BTN_ACC_HOVER=_mix(fill, away, 0.10), BTN_ACC_PRESSED=_mix(fill, away, 0.22))


_saved = load_settings()
CURRENT = dict(theme=_saved.get("theme", "Graphite"), accent=_saved.get("accent", "Blue"))
set_palette(CURRENT["theme"], CURRENT["accent"])

FORMATS = {
    "MP3": {"ext": "mp3", "args": lambda q: ["-c:a", "libmp3lame", "-b:a", q], "lossy": True},
    "WAV": {"ext": "wav", "args": lambda q: ["-c:a", "pcm_s16le"], "lossy": False},
    "M4A (AAC)": {"ext": "m4a", "args": lambda q: ["-c:a", "aac", "-b:a", q], "lossy": True},
    "FLAC": {"ext": "flac", "args": lambda q: ["-c:a", "flac"], "lossy": False},
    "OGG": {"ext": "ogg", "args": lambda q: ["-c:a", "libvorbis", "-b:a", q], "lossy": True},
    "OPUS": {"ext": "opus", "args": lambda q: ["-c:a", "libopus", "-b:a", q], "lossy": True},
}
BITRATES = ["320k", "256k", "192k", "128k", "96k", "64k"]
NOISE_LEVELS = {  # afftdn: nr = reduction in dB, nf = noise floor in dB
    "Light": (10, -35),
    "Medium": (18, -30),
    "Strong": (28, -25),
}
LANGS = {
    "Auto-detect": "", "Urdu": "ur", "Hindi": "hi", "English": "en", "Spanish": "es",
    "Arabic": "ar", "Punjabi": "pa", "French": "fr", "Portuguese": "pt", "Russian": "ru",
    "German": "de", "Turkish": "tr", "Persian": "fa", "Pashto": "ps", "Sindhi": "sd", "Bengali": "bn",
    "Italian": "it", "Dutch": "nl", "Indonesian": "id", "Chinese": "zh", "Japanese": "ja", "Korean": "ko",
}
WHISPER_MODELS = ["small", "medium", "large-v3"]

# Pip steps for the optional AI features (installed into VENV_DIR only).
WHISPER_STEPS = [["install", "faster-whisper"]]


def music_steps(has_nvidia):
    torch_step = ["install", "torch", "torchaudio"]
    if has_nvidia:
        torch_step += ["--index-url", "https://download.pytorch.org/whl/cu128"]
    return [torch_step,
            ["install", "demucs", "--no-deps"],
            ["install", "numpy"],
            # --no-deps so pip does not swap our GPU torch for a CPU build from PyPI
            ["install", "--no-deps", "julius", "einops", "pyyaml", "tqdm", "openunmix", "lameenc"]]


def find_tool(name):
    path = shutil.which(name)
    if path:
        return path
    local = os.environ.get("LOCALAPPDATA", "")
    pattern = os.path.join(local, "Microsoft", "WinGet", "Packages", "*FFmpeg*", "**", "bin", name + ".exe")
    hits = glob.glob(pattern, recursive=True)
    return hits[0] if hits else None


def base_python():
    """A real Python to build the AI venv with. The packaged .exe has none inside, so use the installed one."""
    if FROZEN:
        for cmd in (["py", "-3"], ["python"]):
            try:
                out = subprocess.run(cmd + ["-c", "import sys; print(sys.executable)"], capture_output=True,
                                     text=True, creationflags=NO_WINDOW, timeout=20)
                if out.returncode == 0 and out.stdout.strip():
                    return out.stdout.strip()
            except (OSError, subprocess.SubprocessError):
                pass
        return None
    exe = sys.executable
    if exe.lower().endswith("pythonw.exe"):
        cand = exe[:-len("pythonw.exe")] + "python.exe"
        if os.path.exists(cand):
            return cand
    return exe


def parse_time(text):
    """'90' / '1:30' / '01:02:03.5' -> seconds (float). Raises ValueError."""
    text = text.strip()
    if not text:
        raise ValueError("empty")
    parts = text.split(":")
    if len(parts) > 3:
        raise ValueError(text)
    total = 0.0
    for p in parts:
        val = float(p)
        if val < 0:
            raise ValueError(text)
        total = total * 60 + val
    return total


def fmt_time(sec):
    sec = max(0.0, sec)
    h = int(sec // 3600)
    m = int((sec % 3600) // 60)
    s = sec - h * 3600 - m * 60
    return f"{h:02d}:{m:02d}:{s:05.2f}" if s % 1 else f"{h:02d}:{m:02d}:{int(s):02d}"


def pick_stem(outdir, base, suffixes):
    n = 0
    while True:
        stem = base if n == 0 else f"{base}_{n}"
        if not any(os.path.exists(os.path.join(outdir, stem + s)) for s in suffixes):
            return stem
        n += 1


class Cancelled(Exception):
    pass


class ScrollFrame(ttk.Frame):
    def __init__(self, parent):
        super().__init__(parent)
        self.canvas = tk.Canvas(self, highlightthickness=0, bg=BG)
        sb = ttk.Scrollbar(self, orient="vertical", command=self.canvas.yview)
        self.inner = ttk.Frame(self.canvas)
        self.inner.bind("<Configure>", lambda e: self.canvas.configure(scrollregion=self.canvas.bbox("all")))
        self.win = self.canvas.create_window((0, 0), window=self.inner, anchor="nw")
        self.canvas.bind("<Configure>", lambda e: self.canvas.itemconfigure(self.win, width=e.width))
        self.canvas.configure(yscrollcommand=sb.set)
        self.canvas.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        self.canvas.bind_all("<MouseWheel>", self._wheel)

    def _wheel(self, e):
        if isinstance(e.widget, ttk.Combobox):
            return
        self.canvas.yview_scroll(int(-e.delta / 120), "units")


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("Husnexa Clip Voice")
        self.geometry(f"720x{min(860, self.winfo_screenheight() - 90)}")
        self.minsize(620, 560)
        self.configure(bg=BG)
        self._style()

        self.ffmpeg = find_tool("ffmpeg")
        self.ffprobe = find_tool("ffprobe")
        self.duration = None
        self.proc = None
        self.cancelled = False
        self.has_music_ai = False
        self.has_whisper = False
        self.audio_codec, self.audio_kbps = None, 0
        self._stage_base = 0.0
        self._stage_span = 100.0
        self._tail = []

        v = tk.StringVar
        b = tk.BooleanVar
        self.var_file, self.var_outdir = v(), v()
        self.var_fmt, self.var_q = v(value="MP3"), v(value="192k")
        self.var_mode = v(value="full")
        self.var_end_kind = v(value="end")
        self.var_start, self.var_end = v(value="0:00"), v()
        self.var_want_audio = b(value=True)
        self.var_music = b(value=False)
        self.var_music_file = b(value=False)
        self.var_noise = b(value=False)
        self.var_noise_level = v(value="Medium")
        self.var_norm = b(value=False)
        self.var_txt = b(value=False)
        self.var_srt = b(value=False)
        self.var_lang = v(value="Auto-detect")
        self.var_wmodel = v(value="medium")
        self.var_offset = b(value=False)
        self.var_gentle = b(value=True)
        self.var_theme, self.var_accent = v(value=CURRENT["theme"]), v(value=CURRENT["accent"])
        self._logos = None
        self._gentle = True
        self.var_status = v(value="Choose a video file first.")
        self.var_info = v()
        self._auto_outdir = ""
        self.var_music_state = v(value="checking...")
        self.var_whisper_state = v(value="checking...")

        self._build()
        self._refresh()
        threading.Thread(target=self._check_ai, daemon=True).start()
        if not self.ffmpeg:
            messagebox.showwarning("ffmpeg not found", "ffmpeg was not found. Use 'Set ffmpeg...' to point to ffmpeg.exe.")

    # ------------------------------------------------------------------ UI
    def apply_theme(self, *_):
        set_palette(self.var_theme.get(), self.var_accent.get())
        save_settings({"theme": self.var_theme.get(), "accent": self.var_accent.get()})
        self.configure(bg=BG)
        self._style()
        self._canvas.configure(bg=BG)
        if self._logos:
            self._logo_lbl.configure(image=self._logos[DARK])
        self._recolor_dropdowns(self)
        self.focus_set()

    def _recolor_dropdowns(self, widget):
        for child in widget.winfo_children():
            if isinstance(child, ttk.Combobox):
                try:
                    pop = self.tk.call("ttk::combobox::PopdownWindow", str(child))
                    self.tk.call(f"{pop}.f.l", "configure", "-background", FIELD, "-foreground", FG,
                                 "-selectbackground", ACCENT, "-selectforeground", IND_FG)
                except tk.TclError:
                    pass
            self._recolor_dropdowns(child)

    def _style(self):
        s = ttk.Style(self)
        s.theme_use("clam")
        s.configure(".", background=BG, foreground=FG, fieldbackground=FIELD, bordercolor=BORDER,
                    lightcolor=BORDER, darkcolor=BORDER, troughcolor=FIELD, focuscolor=ACCENT_TEXT, font=("Segoe UI", 9))
        s.configure("TFrame", background=BG)
        s.configure("TLabel", background=BG, foreground=FG)
        s.configure("Muted.TLabel", background=BG, foreground=MUTED)
        s.configure("TLabelframe", background=BG, bordercolor=BORDER, lightcolor=BORDER, darkcolor=BORDER,
                    borderwidth=1, relief="solid")
        s.configure("TLabelframe.Label", background=BG, foreground=ACCENT_SOFT, font=("Segoe UI", 9, "bold"))
        s.configure("TButton", background=BTN, foreground=FG, bordercolor=BORDER, lightcolor=BTN, darkcolor=BTN,
                    focusthickness=2, focuscolor=ACCENT_TEXT, padding=(12, 5))
        s.map("TButton",
              background=[("disabled", BG), ("pressed", BTN_ACTIVE), ("active", BTN_ACTIVE)],
              lightcolor=[("disabled", BG), ("pressed", BTN_ACTIVE), ("active", BTN_ACTIVE)],
              darkcolor=[("disabled", BG), ("pressed", BTN_ACTIVE), ("active", BTN_ACTIVE)],
              foreground=[("disabled", DIS)],
              bordercolor=[("disabled", BORDER_DIM), ("active", ACCENT)])
        s.configure("Accent.TButton", background=BTN_ACC, foreground=BTN_TEXT, bordercolor=BTN_ACC,
                    lightcolor=BTN_ACC, darkcolor=BTN_ACC, font=("Segoe UI", 10, "bold"), padding=(20, 7),
                    focusthickness=2, focuscolor=BTN_TEXT)
        s.map("Accent.TButton",
              background=[("disabled", BTN), ("pressed", BTN_ACC_PRESSED), ("active", BTN_ACC_HOVER)],
              lightcolor=[("disabled", BTN), ("pressed", BTN_ACC_PRESSED), ("active", BTN_ACC_HOVER)],
              darkcolor=[("disabled", BTN), ("pressed", BTN_ACC_PRESSED), ("active", BTN_ACC_HOVER)],
              bordercolor=[("disabled", BORDER)], foreground=[("disabled", DIS)])
        for w in ("TCheckbutton", "TRadiobutton"):
            s.configure(w, background=BG, foreground=FG, indicatorbackground=FIELD, indicatorforeground=IND_FG,
                        upperbordercolor=BORDER, lowerbordercolor=BORDER, focuscolor=ACCENT_TEXT)
            s.map(w, background=[("active", BG)], foreground=[("disabled", DIS)],
                  indicatorbackground=[("disabled", "selected", DIS_SEL), ("disabled", DISFIELD),
                                       ("selected", ACCENT), ("pressed", BTN_ACTIVE)],
                  indicatorforeground=[("disabled", DIS)])
        s.configure("TEntry", fieldbackground=FIELD, foreground=FG, insertcolor=FG, bordercolor=BORDER,
                    lightcolor=BORDER, darkcolor=BORDER, padding=5)
        s.map("TEntry", fieldbackground=[("disabled", DISFIELD)], foreground=[("disabled", DIS)],
              bordercolor=[("focus", ACCENT_TEXT)], lightcolor=[("focus", ACCENT_TEXT)], darkcolor=[("focus", ACCENT_TEXT)])
        s.configure("TCombobox", fieldbackground=FIELD, background=BTN, foreground=FG, arrowcolor=FG,
                    bordercolor=BORDER, lightcolor=BORDER, darkcolor=BORDER, padding=4,
                    selectbackground=FIELD, selectforeground=FG)
        s.map("TCombobox", fieldbackground=[("disabled", DISFIELD), ("readonly", FIELD)],
              foreground=[("disabled", DIS)], background=[("disabled", BG), ("active", BTN_ACTIVE)],
              arrowcolor=[("disabled", DIS)], bordercolor=[("focus", ACCENT_TEXT)],
              selectbackground=[("readonly", FIELD)], selectforeground=[("readonly", FG)])
        s.configure("Horizontal.TProgressbar", troughcolor=FIELD, background=ACCENT, bordercolor=BORDER,
                    lightcolor=ACCENT, darkcolor=ACCENT, thickness=8)
        s.configure("TScrollbar", background=BTN, troughcolor=BG, bordercolor=BG, arrowcolor=FG,
                    lightcolor=BTN, darkcolor=BTN, gripcount=0)
        s.map("TScrollbar", background=[("active", BTN_ACTIVE)])
        s.configure("TSeparator", background=BORDER)
        self.option_add("*TCombobox*Listbox.background", FIELD)
        self.option_add("*TCombobox*Listbox.foreground", FG)
        self.option_add("*TCombobox*Listbox.selectBackground", ACCENT)
        self.option_add("*TCombobox*Listbox.selectForeground", IND_FG)

    def _build(self):
        try:  # window + taskbar icon (multi-size .ico so Windows picks a sharp size everywhere)
            self.iconbitmap(default=os.path.join(HERE, "icon.ico"))
        except tk.TclError:
            try:
                self._icon = tk.PhotoImage(file=os.path.join(HERE, "app_icon.png"))
                self.iconphoto(True, self._icon)
            except tk.TclError:
                pass

        bottom = ttk.Frame(self, padding=(10, 4))
        bottom.pack(side="bottom", fill="x")
        row = ttk.Frame(bottom)
        row.pack(fill="x")
        self.btn_go = ttk.Button(row, text="Convert", command=self.start, style="Accent.TButton")
        self.btn_go.pack(side="left", ipadx=14, ipady=4)
        self.btn_cancel = ttk.Button(row, text="Cancel", command=self.cancel, state="disabled")
        self.btn_cancel.pack(side="left", padx=8)
        ttk.Button(row, text="Set ffmpeg...", command=self.pick_ffmpeg).pack(side="right")
        self.bar = ttk.Progressbar(bottom, maximum=100)
        self.bar.pack(fill="x", pady=(8, 2))
        status = ttk.Label(bottom, textvariable=self.var_status, wraplength=650)
        status.pack(fill="x")
        self._autowrap(status)

        # bottom row: theme + accent on the left, [logo] Crafted by M. Husnan on the right
        credit = ttk.Frame(bottom)
        credit.pack(fill="x", pady=(2, 0))
        ttk.Label(credit, text="Theme", style="Muted.TLabel").pack(side="left")
        cb_t = ttk.Combobox(credit, textvariable=self.var_theme, values=list(THEMES), state="readonly", width=9)
        cb_t.pack(side="left", padx=(4, 12))
        ttk.Label(credit, text="Accent", style="Muted.TLabel").pack(side="left")
        cb_a = ttk.Combobox(credit, textvariable=self.var_accent, values=list(ACCENTS), state="readonly", width=8)
        cb_a.pack(side="left", padx=4)
        for c in (cb_t, cb_a):
            c.bind("<<ComboboxSelected>>", self.apply_theme)
        ttk.Label(credit, text="Crafted by M. Husnan", style="Muted.TLabel", font=("Segoe UI", 8)).pack(side="right")
        try:
            self._logos = {True: tk.PhotoImage(file=os.path.join(HERE, "logo_small.png")),
                           False: tk.PhotoImage(file=os.path.join(HERE, "logo_small_dark.png"))}
            self._logo_lbl = ttk.Label(credit, image=self._logos[DARK])
            self._logo_lbl.pack(side="right", padx=(0, 5))
        except tk.TclError:
            self._logos = None  # logo files missing: text only

        sf = ScrollFrame(self)
        sf.pack(side="top", fill="both", expand=True)
        self._canvas = sf.canvas
        root = sf.inner
        pad = {"padx": 10, "pady": 5}

        # 1. file
        f1 = ttk.LabelFrame(root, text="1. File and save location")
        f1.pack(fill="x", **pad)
        f1.columnconfigure(1, weight=1)
        ttk.Label(f1, text="Video").grid(row=0, column=0, sticky="w", padx=(8, 4), pady=(8, 3))
        ttk.Entry(f1, textvariable=self.var_file).grid(row=0, column=1, sticky="ew", padx=4, pady=(8, 3))
        ttk.Button(f1, text="Browse...", command=self.pick_file).grid(row=0, column=2, padx=6, pady=(8, 3))
        ttk.Label(f1, text="Save to").grid(row=1, column=0, sticky="w", padx=(8, 4), pady=(3, 8))
        ttk.Entry(f1, textvariable=self.var_outdir).grid(row=1, column=1, sticky="ew", padx=4, pady=(3, 8))
        ttk.Button(f1, text="Folder...", command=self.pick_outdir).grid(row=1, column=2, padx=6, pady=(3, 8))
        ttk.Label(root, textvariable=self.var_info, style="Muted.TLabel").pack(anchor="w", padx=14)

        # 2. range
        f2 = ttk.LabelFrame(root, text="2. How much to convert")
        f2.pack(fill="x", **pad)
        ttk.Radiobutton(f2, text="Whole video", variable=self.var_mode, value="full",
                        command=self._refresh).grid(row=0, column=0, sticky="w", padx=8, pady=4, columnspan=3)
        ttk.Radiobutton(f2, text="Selected part only", variable=self.var_mode, value="part",
                        command=self._refresh).grid(row=1, column=0, sticky="w", padx=8, pady=4, columnspan=3)
        ttk.Label(f2, text="Start:").grid(row=2, column=0, sticky="e", padx=(28, 4), pady=3)
        self.e_start = ttk.Entry(f2, textvariable=self.var_start, width=14)
        self.e_start.grid(row=2, column=1, sticky="w", pady=3)
        ttk.Label(f2, text="(e.g. 90, 1:30, 0:01:30)").grid(row=2, column=2, sticky="w", padx=8)
        self.r_end = ttk.Radiobutton(f2, text="End time:", variable=self.var_end_kind, value="end")
        self.r_end.grid(row=3, column=0, sticky="e", padx=(28, 4), pady=3)
        self.r_dur = ttk.Radiobutton(f2, text="Duration:", variable=self.var_end_kind, value="dur")
        self.r_dur.grid(row=4, column=0, sticky="e", padx=(28, 4), pady=3)
        self.e_end = ttk.Entry(f2, textvariable=self.var_end, width=14)
        self.e_end.grid(row=3, column=1, rowspan=2, sticky="w", pady=3)
        ttk.Label(f2, text="Empty = until the end").grid(row=3, column=2, rowspan=2, sticky="w", padx=8)
        ttk.Button(f2, text="Full range", command=self.reset_range).grid(row=5, column=1, sticky="w", pady=(2, 8))

        def to_part(event=None):
            """Touching a time field (or its radio) means: convert only a part."""
            nav = {"Tab", "ISO_Left_Tab", "Shift_L", "Shift_R", "Control_L", "Control_R", "Alt_L", "Alt_R",
                   "Left", "Right", "Up", "Down", "Home", "End", "Escape", "Return", "Caps_Lock"}
            typed = event is not None and event.type == tk.EventType.KeyPress and event.keysym not in nav
            clicked = event is None or event.type == tk.EventType.ButtonPress
            if (typed or clicked) and self.var_mode.get() != "part":
                self.var_mode.set("part")
                self._refresh()
        for w in (self.e_start, self.e_end):
            w.bind("<Button-1>", to_part, add="+")
            w.bind("<Key>", to_part, add="+")
        for w in (self.r_end, self.r_dur):
            w.configure(command=to_part)

        # quick presets
        fp = ttk.Frame(root)
        fp.pack(fill="x", padx=10, pady=(6, 0))
        ttk.Label(fp, text="Quick presets:").pack(side="left")
        ttk.Button(fp, text="Audio only", command=lambda: self.preset("audio")).pack(side="left", padx=4)
        ttk.Button(fp, text="Transcript + SRT only", command=lambda: self.preset("text")).pack(side="left", padx=4)
        ttk.Button(fp, text="Clean voice (no music/noise)", command=lambda: self.preset("voice")).pack(side="left",
                                                                                                      padx=4)

        # 3. what to produce
        f3 = ttk.LabelFrame(root, text="3. What do you want? (tick any)")
        f3.pack(fill="x", **pad)
        f3.columnconfigure(1, weight=1)

        ttk.Checkbutton(f3, text="Create audio file", variable=self.var_want_audio,
                        command=self._refresh).grid(row=0, column=0, sticky="w", padx=8, pady=4)
        fr = ttk.Frame(f3)
        fr.grid(row=0, column=1, sticky="w")
        cb = ttk.Combobox(fr, textvariable=self.var_fmt, values=list(FORMATS), state="readonly", width=11)
        cb.pack(side="left")
        cb.bind("<<ComboboxSelected>>", lambda e: self._refresh())
        ttk.Label(fr, text="  Quality:").pack(side="left")
        self.cb_q = ttk.Combobox(fr, textvariable=self.var_q, values=BITRATES, state="readonly", width=7)
        self.cb_q.pack(side="left")

        ttk.Checkbutton(f3, text="Remove music, keep voice only", variable=self.var_music,
                        command=self._refresh).grid(row=1, column=0, sticky="w", padx=8, pady=4)
        ttk.Label(f3, textvariable=self.var_music_state, style="Muted.TLabel").grid(row=1, column=1, sticky="w")
        self.btn_inst_music = ttk.Button(f3, text="Install", width=8, command=lambda: self.install("music"))
        self.btn_inst_music.grid(row=1, column=2, padx=8)
        self.c_music_file = ttk.Checkbutton(f3, text="Also save the music-only track",
                                            variable=self.var_music_file)
        self.c_music_file.grid(row=2, column=0, columnspan=2, sticky="w", padx=(30, 8))

        ttk.Checkbutton(f3, text="Remove noise", variable=self.var_noise,
                        command=self._refresh).grid(row=3, column=0, sticky="w", padx=8, pady=4)
        fr = ttk.Frame(f3)
        fr.grid(row=3, column=1, sticky="w")
        ttk.Label(fr, text="Strength:").pack(side="left")
        self.cb_noise = ttk.Combobox(fr, textvariable=self.var_noise_level, values=list(NOISE_LEVELS),
                                     state="readonly", width=9)
        self.cb_noise.pack(side="left", padx=4)

        ttk.Checkbutton(f3, text="Normalize volume", variable=self.var_norm
                        ).grid(row=4, column=0, columnspan=2, sticky="w", padx=8, pady=4)

        ttk.Separator(f3).grid(row=5, column=0, columnspan=3, sticky="ew", pady=6, padx=8)
        ttk.Checkbutton(f3, text="Create transcript (TXT)", variable=self.var_txt,
                        command=self._refresh).grid(row=6, column=0, sticky="w", padx=8, pady=3)
        ttk.Label(f3, textvariable=self.var_whisper_state, style="Muted.TLabel").grid(row=6, column=1, sticky="w")
        self.btn_inst_whisper = ttk.Button(f3, text="Install", width=8, command=lambda: self.install("whisper"))
        self.btn_inst_whisper.grid(row=6, column=2, padx=8)
        ttk.Checkbutton(f3, text="Create SRT subtitles", variable=self.var_srt,
                        command=self._refresh).grid(row=7, column=0, sticky="w", padx=8, pady=3)
        fr = ttk.Frame(f3)
        fr.grid(row=8, column=0, columnspan=3, sticky="w", padx=(30, 8), pady=2)
        ttk.Label(fr, text="Language:").pack(side="left")
        self.cb_lang = ttk.Combobox(fr, textvariable=self.var_lang, values=list(LANGS), state="readonly", width=19)
        self.cb_lang.pack(side="left", padx=(4, 12))
        ttk.Label(fr, text="Model:").pack(side="left")
        self.cb_wmodel = ttk.Combobox(fr, textvariable=self.var_wmodel, values=WHISPER_MODELS,
                                      state="readonly", width=9)
        self.cb_wmodel.pack(side="left", padx=4)
        self.c_offset = ttk.Checkbutton(f3, text="Use original video time in SRT (for selected part)",
                                        variable=self.var_offset)
        self.c_offset.grid(row=9, column=0, columnspan=3, sticky="w", padx=(30, 8), pady=(0, 6))
        tip = ttk.Label(f3, wraplength=620, style="Muted.TLabel",
                        text="Transcript only? Untick 'Create audio file' (works for audio files too). Auto-detect handles ~99 languages. "
                       "Tip: a bigger model is more accurate (use large-v3 for Urdu, Punjabi, Arabic) but needs a bigger download and more time. "
                       "For videos with music, tick 'Remove music' too - the transcript gets better."
                        )
        tip.grid(row=10, column=0, columnspan=3, sticky="ew", padx=8, pady=(0, 6))
        self._autowrap(tip, 16)

        ttk.Checkbutton(f3, text="Gentle mode: keep CPU/GPU load low (a bit slower, PC stays smooth)",
                        variable=self.var_gentle).grid(row=11, column=0, columnspan=3, sticky="w", padx=8, pady=(0, 6))


    @staticmethod
    def _autowrap(label, margin=6):
        """Re-wrap a label to its current width so text never clips or leaves gaps when the window is resized."""
        label.bind("<Configure>", lambda e: label.configure(wraplength=max(120, e.width - margin)))

    def preset(self, kind):
        if kind == "audio":
            vals = dict(want_audio=True, music=False, noise=False, norm=False, txt=False, srt=False)
        elif kind == "text":  # works for audio files too - no audio output is created
            vals = dict(want_audio=False, music=False, txt=True, srt=True)
        else:
            vals = dict(want_audio=True, music=self.has_music_ai, noise=True, norm=True, txt=False, srt=False)
        for k, v in vals.items():
            getattr(self, "var_" + k).set(v)
        self._refresh()
        if kind == "voice" and not self.has_music_ai:
            self.var_status.set("Music removal needs its AI package first.")
            self.install("music")

    def _refresh(self):
        audio = self.var_want_audio.get()
        lossy = FORMATS[self.var_fmt.get()]["lossy"]
        self.cb_q.configure(state="readonly" if (audio and lossy) else "disabled")
        self.c_music_file.configure(state="normal" if (audio and self.var_music.get()) else "disabled")
        self.cb_noise.configure(state="readonly" if self.var_noise.get() else "disabled")
        want_text = self.var_txt.get() or self.var_srt.get()
        self.cb_lang.configure(state="readonly" if want_text else "disabled")
        self.cb_wmodel.configure(state="readonly" if want_text else "disabled")
        self.c_offset.configure(state="normal" if (self.var_srt.get() and self.var_mode.get() == "part")
                                else "disabled")

    # ------------------------------------------------------------ AI status
    def _check_ai(self):
        self.has_music_ai = os.path.exists(marker("music"))
        self.has_whisper = os.path.exists(marker("whisper"))
        self.after(0, self._show_ai_state)

    def _show_ai_state(self):
        self.var_music_state.set("ready" if self.has_music_ai else "not installed (~2-3 GB, one time)")
        self.var_whisper_state.set("ready" if self.has_whisper else "not installed (~300 MB + model)")
        self.btn_inst_music.configure(state="disabled" if self.has_music_ai else "normal")
        self.btn_inst_whisper.configure(state="disabled" if self.has_whisper else "normal")

    def install(self, which):
        if which == "music":
            has_nv = shutil.which("nvidia-smi") is not None
            steps = music_steps(has_nv)
            msg = ("This will install the music-removal AI (Demucs + PyTorch).\n\n"
                   f"Download size: about 2-3 GB ({'NVIDIA GPU version' if has_nv else 'CPU version'}).\n"
                   "The AI model (~80 MB) is also downloaded on first use.\n\nInstall now?")
        else:
            steps = WHISPER_STEPS
            msg = ("This will install the transcription AI (faster-whisper): about 300 MB.\n"
                   "The model is downloaded on first use "
                   "(small ~0.5 GB, medium ~1.5 GB, large-v3 ~3 GB).\n\nInstall now?")
        if not messagebox.askyesno("Install", msg):
            return
        InstallWindow(self, which, steps, self._check_ai)

    # --------------------------------------------------------------- pickers
    def pick_file(self):
        path = filedialog.askopenfilename(
            title="Choose video",
            filetypes=[("Video/Audio", "*.mp4 *.mkv *.avi *.mov *.webm *.flv *.wmv *.m4v *.ts *.3gp *.mp3 *.m4a *.wav"),
                       ("All files", "*.*")])
        if path:
            path = os.path.normpath(path)
            self.var_file.set(path)
            cur = self.var_outdir.get().strip()
            if not cur or cur == self._auto_outdir:  # follow the video's folder until the user picks their own
                self._auto_outdir = os.path.dirname(path)
                self.var_outdir.set(self._auto_outdir)
            self.probe(path)

    def pick_outdir(self):
        d = filedialog.askdirectory(title="Output folder")
        if d:
            self.var_outdir.set(d)

    def pick_ffmpeg(self):
        p = filedialog.askopenfilename(title="Choose ffmpeg.exe", filetypes=[("ffmpeg", "ffmpeg.exe")])
        if p:
            self.ffmpeg = p
            probe = os.path.join(os.path.dirname(p), "ffprobe.exe")
            self.ffprobe = probe if os.path.exists(probe) else self.ffprobe
            self.var_status.set("ffmpeg path set.")

    def reset_range(self):
        self.var_start.set("0:00")
        self.var_end.set("")
        self.var_end_kind.set("end")
        self.var_mode.set("full")
        self._refresh()

    def probe(self, path):
        self.duration = None
        self.audio_codec, self.audio_kbps = None, 0
        self.var_info.set("")
        if not self.ffprobe:
            self.var_status.set("ffprobe not found, duration is not shown (conversion still works).")
            return
        try:
            out = subprocess.run(
                [self.ffprobe, "-v", "error", "-print_format", "json", "-show_format", "-show_streams", path],
                capture_output=True, text=True, creationflags=NO_WINDOW, timeout=30)
            data = json.loads(out.stdout or "{}")
            audio = [s for s in data.get("streams", []) if s.get("codec_type") == "audio"]
            if not audio:
                self.var_status.set("No audio track found in this file!")
                return
            self.audio_codec = audio[0].get("codec_name")
            self.audio_kbps = int(audio[0].get("bit_rate") or 0) // 1000
            self.duration = float(data["format"]["duration"])
            self.var_info.set(f"Duration: {fmt_time(self.duration)}  ({self.duration:.1f} sec)")
            self.var_status.set("Ready. Pick your options and press Convert.")
        except Exception as e:  # noqa: BLE001
            self.var_status.set(f"Could not read the file: {e}")

    # ------------------------------------------------------------ validation
    def _range(self):
        """Returns (start, length_or_None). Raises ValueError with a user message."""
        if self.var_mode.get() == "full":
            return 0.0, self.duration
        try:
            start = parse_time(self.var_start.get())
        except ValueError:
            raise ValueError("Invalid start time. Use e.g. 90, 1:30 or 0:01:30")
        end_txt = self.var_end.get().strip()
        length = None
        if end_txt:
            try:
                v = parse_time(end_txt)
            except ValueError:
                raise ValueError("Invalid end/duration. Use e.g. 90, 1:30 or 0:01:30")
            length = v - start if self.var_end_kind.get() == "end" else v
            if length <= 0:
                raise ValueError("End time must be greater than the start time.")
        if self.duration is not None:
            if start >= self.duration:
                raise ValueError(f"Start time is beyond the end of the video ({fmt_time(self.duration)}).")
            max_len = self.duration - start
            length = max_len if length is None else min(length, max_len)
        return start, length

    def _can_copy(self, fmt):
        """True when the source audio already is the wanted codec at <= the wanted bitrate:
        stream copy is instant and loses no quality."""
        same = {"mp3": "mp3", "m4a": "aac", "ogg": "vorbis", "opus": "opus", "flac": "flac"}
        if self.var_music.get() or self.audio_filters() or same.get(fmt["ext"]) != self.audio_codec:
            return False
        if fmt["lossy"]:
            return 0 < self.audio_kbps <= int(self.var_q.get().rstrip("k")) + 8
        return True

    def audio_filters(self):
        f = []
        if self.var_noise.get():
            nr, nf = NOISE_LEVELS[self.var_noise_level.get()]
            f += ["highpass=f=80", f"afftdn=nr={nr}:nf={nf}:tn=1"]
        if self.var_norm.get():
            f += ["loudnorm=I=-16:TP=-1.5:LRA=11", "aresample=44100"]
        return ["-af", ",".join(f)] if f else []

    # ------------------------------------------------------------ run control
    def start(self):
        src = self.var_file.get().strip()
        if not src or not os.path.isfile(src):
            messagebox.showerror("Error", "Please choose a valid video file first.")
            return
        if not self.ffmpeg:
            messagebox.showerror("Error", "ffmpeg was not found. Use 'Set ffmpeg...' to set its path.")
            return
        want_audio = self.var_want_audio.get()
        want_txt, want_srt = self.var_txt.get(), self.var_srt.get()
        want_music = self.var_music.get()
        if not (want_audio or want_txt or want_srt):
            messagebox.showerror("Nothing selected", "Tick at least one output (Audio / Transcript / SRT).")
            return
        if want_music and not self.has_music_ai:
            messagebox.showinfo("Install needed", "'Remove music' needs its AI package. "
                                                   "Press the Install button next to that option.")
            return
        if (want_txt or want_srt) and not self.has_whisper:
            messagebox.showinfo("Install needed", "Transcript/SRT needs its AI package. "
                                                   "Press the Install button next to that option.")
            return
        try:
            start, length = self._range()
        except ValueError as e:
            messagebox.showerror("Invalid time", str(e))
            return

        fmt = FORMATS[self.var_fmt.get()]
        outdir = self.var_outdir.get().strip() or os.path.dirname(src)
        os.makedirs(outdir, exist_ok=True)
        base = os.path.splitext(os.path.basename(src))[0]
        part = self.var_mode.get() == "part"
        if part:
            base += f"_{fmt_time(start).replace(':', '-')}"
            if length is not None:
                base += f"_to_{fmt_time(start + length).replace(':', '-')}"
        voice_sfx = "_voice" if want_music else ""
        sfx = []
        if want_audio:
            sfx.append(voice_sfx + "." + fmt["ext"])
            if want_music and self.var_music_file.get():
                sfx.append("_music." + fmt["ext"])
        if want_txt:
            sfx.append(".txt")
        if want_srt:
            sfx.append(".srt")
        stem = pick_stem(outdir, base, sfx)

        opts = dict(
            src=src, start=start, length=length if part else None, total=length, part=part,
            fmt=fmt, quality=self.var_q.get(), outdir=outdir, stem=stem, voice_sfx=voice_sfx,
            audio=want_audio, music=want_music, music_file=want_audio and want_music and self.var_music_file.get(),
            txt=want_txt, srt=want_srt, lang=LANGS[self.var_lang.get()], wmodel=self.var_wmodel.get(),
            offset=start if (want_srt and part and self.var_offset.get()) else 0.0,
            filters=self.audio_filters(), gentle=self.var_gentle.get(), copy=self._can_copy(fmt),
        )
        self.cancelled = False
        self.btn_go.configure(state="disabled")
        self.btn_cancel.configure(state="normal")
        self.bar["value"] = 0
        self.var_status.set("Starting...")
        threading.Thread(target=self._work, args=(opts,), daemon=True).start()

    def cancel(self):
        self.cancelled = True
        if self.proc:
            try:
                self.proc.kill()
            except OSError:
                pass

    # ------------------------------------------------------------ pipeline
    def _ui(self, fn, *args):
        self.after(0, fn, *args)

    def _set_stage(self, text, base, span):
        self._stage_base, self._stage_span = base, span
        self._ui(self.var_status.set, text)
        self._ui(self._set_bar, base)

    def _busy(self, on):
        """Indeterminate bar while the length of the work is unknown (model load / first-run download)."""
        mode = str(self.bar.cget("mode"))
        if on and mode != "indeterminate":
            self.bar.configure(mode="indeterminate")
            self.bar.start(12)
        elif not on and mode == "indeterminate":
            self.bar.stop()
            self.bar.configure(mode="determinate")

    def _set_bar(self, pct):
        self._busy(False)
        self.bar["value"] = min(100.0, pct)

    def _frac(self, frac):
        self._ui(self._set_bar, self._stage_base + self._stage_span * max(0.0, min(1.0, frac)))

    def _run(self, cmd, on_line=None):
        """Run a command, stream merged stdout/stderr line by line (splits on \\r too). Returns exit code."""
        if self.cancelled:
            raise Cancelled()
        env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUNBUFFERED="1")
        self._tail = []
        flags = NO_WINDOW | (BELOW_NORMAL if self._gentle else 0)  # low priority = PC stays responsive
        self.proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                     creationflags=flags, env=env)
        buf = ""
        fd = self.proc.stdout.fileno()
        while True:
            chunk = os.read(fd, 4096)
            if not chunk:
                break
            buf += chunk.decode("utf-8", "replace")
            parts = re.split(r"[\r\n]", buf)
            buf = parts.pop()
            for line in parts:
                line = line.strip()
                if not line:
                    continue
                self._tail = (self._tail + [line])[-25:]
                if on_line:
                    on_line(line)
        code = self.proc.wait()
        self.proc = None
        if self.cancelled:
            raise Cancelled()
        return code

    def _fail(self, what):
        useful = [l for l in self._tail if not l.startswith(("out_time", "bitrate", "total_size", "speed",
                                                             "progress", "frame", "fps", "stream_", "dup_",
                                                             "drop_"))]
        raise RuntimeError(what + "\n\n" + "\n".join(useful[-8:]))

    def _ffmpeg_progress(self, total):
        def handler(line):
            m = re.match(r"out_time_(?:us|ms)=(\d+)", line)
            if m and total:
                self._frac(int(m.group(1)) / 1_000_000 / total)
        return handler

    def _work(self, o):
        tmp = tempfile.mkdtemp(prefix="v2a_")
        made = []
        self._gentle = o["gentle"]
        gentle_args = ["--gentle"] if o["gentle"] else []
        try:
            stages = []
            if o["music"]:
                stages.append(("music", 60))
            if o["audio"] or o["txt"] or o["srt"]:
                stages.append(("encode", 8))
            if o["txt"] or o["srt"]:
                stages.append(("text", 40))
            tot_w = sum(w for _, w in stages)
            pos, plan = 0.0, {}
            for name, w in stages:
                plan[name] = (pos, 100.0 * w / tot_w)
                pos += 100.0 * w / tot_w

            # ---- music removal
            if o["music"]:
                vocals = os.path.join(tmp, "vocals.wav")
                music_w = os.path.join(tmp, "music.wav") if o["music_file"] else None
                cmd = [VENV_PY, "-u", SEP_SCRIPT, "--ffmpeg", self.ffmpeg, "--src", o["src"],
                       "--out-vocals", vocals] + gentle_args
                if o["start"] > 0:
                    cmd += ["--ss", f"{o['start']:.3f}"]
                if o["length"]:
                    cmd += ["--t", f"{o['length']:.3f}"]
                if music_w:
                    cmd += ["--out-music", music_w]
                self._set_stage("Removing music with AI...", *plan["music"])

                loading = {"on": False}

                def on_sep(line):
                    if line.startswith("STATUS:"):
                        text = line[7:].strip()
                        loading["on"] = text.startswith("Loading")
                        self._ui(self.var_status.set, text)
                        self._ui(self._busy, loading["on"])
                        return
                    m = re.search(r"(\d{1,3})%\|", line)
                    if m and loading["on"]:
                        self._ui(self.var_status.set, f"Downloading the AI model (one time)... {m.group(1)}%")
                    elif m:
                        self._frac(int(m.group(1)) / 100)
                if self._run(cmd, on_sep) != 0 or not os.path.exists(vocals):
                    self._fail("Music removal failed.")
                in_args = ["-i", vocals]
                enc_total = o["length"] if o["length"] else None
            else:
                music_w = None
                in_args = (["-ss", f"{o['start']:.3f}"] if o["start"] > 0 else []) + ["-i", o["src"]]
                if o["length"]:
                    in_args += ["-t", f"{o['length']:.3f}"]
                enc_total = o["total"]

            # ---- encode (+ a 16k mono wav for transcription)
            wav16 = None
            if "encode" in plan:
                fast = o["audio"] and o["copy"]
                self._set_stage("Copying the audio track (no re-encode)..." if fast else "Creating audio...",
                                *plan["encode"])
                cmd = [self.ffmpeg, "-hide_banner", "-loglevel", "error", "-y"] + in_args
                if o["audio"]:
                    final = os.path.join(o["outdir"], f"{o['stem']}{o['voice_sfx']}.{o['fmt']['ext']}")
                    codec = ["-c:a", "copy"] if o["copy"] else o["fmt"]["args"](o["quality"])
                    cmd += ["-map", "0:a:0"] + o["filters"] + codec + [final]
                    made.append(final)
                if o["txt"] or o["srt"]:
                    wav16 = os.path.join(tmp, "speech16k.wav")
                    cmd += ["-map", "0:a:0"] + o["filters"] + ["-ar", "16000", "-ac", "1", "-c:a", "pcm_s16le", wav16]
                cmd += ["-progress", "pipe:1", "-nostats"]
                if self._run(cmd, self._ffmpeg_progress(enc_total)) != 0:
                    self._fail("Creating the audio failed.")
                if music_w and o["audio"]:
                    mfinal = os.path.join(o["outdir"], f"{o['stem']}_music.{o['fmt']['ext']}")
                    c2 = [self.ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-i", music_w, "-map", "0:a:0"] \
                        + o["fmt"]["args"](o["quality"]) + [mfinal]
                    if self._run(c2) != 0:
                        self._fail("Creating the music file failed.")
                    made.append(mfinal)

            # ---- transcription
            if o["txt"] or o["srt"]:
                self._set_stage("Starting transcription...", *plan["text"])
                base = os.path.join(o["outdir"], o["stem"])
                cmd = [VENV_PY, "-u", TRANS_SCRIPT, "--audio", wav16, "--model", o["wmodel"],
                       "--language", o["lang"], "--out-base", base, "--offset", str(o["offset"])] + gentle_args
                if o["txt"]:
                    cmd.append("--txt")
                    made.append(base + ".txt")
                if o["srt"]:
                    cmd.append("--srt")
                    made.append(base + ".srt")

                loading = {"on": False}

                def on_tr(line):
                    if line.startswith("STATUS:"):
                        text = line[7:].strip()
                        loading["on"] = text.startswith("Loading")
                        self._ui(self.var_status.set, text)
                        self._ui(self._busy, loading["on"])
                        return
                    if loading["on"]:
                        d = re.search(r"(\d{1,3})%\|", line)  # first-run model download (tqdm)
                        if d:
                            self._ui(self.var_status.set, f"Downloading the model (one time)... {d.group(1)}%")
                        return
                    m = re.match(r"PCT:\s*(\d+)", line)
                    if m:
                        self._frac(int(m.group(1)) / 100)
                if self._run(cmd, on_tr) != 0:
                    self._fail("Transcription failed.")

            made = [p for p in made if os.path.exists(p)]
            self._ui(self._finish_ok, made)
        except Cancelled:
            for p in made:
                try:
                    os.remove(p)
                except OSError:
                    pass
            self._ui(self._finish_err, None)
        except Exception as e:  # noqa: BLE001
            for p in made:
                try:
                    if os.path.getsize(p) == 0:
                        os.remove(p)
                except OSError:
                    pass
            self._ui(self._finish_err, str(e))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def _finish_ok(self, files):
        self.proc = None
        self._busy(False)
        self.btn_go.configure(state="normal")
        self.btn_cancel.configure(state="disabled")
        self.bar["value"] = 100
        names = "\n".join("  " + os.path.basename(f) for f in files)
        self.var_status.set("Done! " + ", ".join(os.path.basename(f) for f in files))
        if files and messagebox.askyesno("Done", f"Files created:\n{names}\n\nOpen the folder?"):
            subprocess.Popen(["explorer", "/select,", os.path.normpath(files[0])])

    def _finish_err(self, err):
        self.proc = None
        self._busy(False)
        self.btn_go.configure(state="normal")
        self.btn_cancel.configure(state="disabled")
        self.bar["value"] = 0
        if err is None:
            self.var_status.set("Cancelled.")
        else:
            self.var_status.set("Failed.")
            messagebox.showerror("Failed", err[-1200:])


class InstallWindow(tk.Toplevel):
    """Runs the pip steps for an optional AI feature and shows the log."""

    def __init__(self, app, which, steps, on_done):
        super().__init__(app)
        self.title("Installing...")
        self.geometry("640x380")
        self.configure(bg=BG)
        self.on_done = on_done
        self.which = which
        self.steps = steps
        self.proc = None
        self.closed = False
        self.text = tk.Text(self, wrap="word", height=16, font=("Consolas", 9), bg=FIELD, fg=FG,
                            insertbackground=FG, relief="flat", highlightthickness=1,
                            highlightbackground=BORDER)
        self.text.pack(fill="both", expand=True, padx=8, pady=8)
        self.bar = ttk.Progressbar(self, mode="indeterminate")
        self.bar.pack(fill="x", padx=8)
        self.bar.start(12)
        self.btn = ttk.Button(self, text="Stop", command=self.stop)
        self.btn.pack(pady=8)
        self.protocol("WM_DELETE_WINDOW", self.stop)
        threading.Thread(target=self.run, daemon=True).start()

    def log(self, s):
        if not self.closed:
            self.after(0, self._log, s)

    def _log(self, s):
        self.text.insert("end", s + "\n")
        self.text.see("end")

    def stop(self):
        self.closed = True
        if self.proc:
            try:
                self.proc.kill()
            except OSError:
                pass
        self.destroy()
        self.on_done()

    def _exec(self, cmd):
        self.log("> " + " ".join(cmd[2:] if len(cmd) > 2 else cmd))
        self.proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                     creationflags=NO_WINDOW)
        buf = ""
        fd = self.proc.stdout.fileno()
        while True:
            chunk = os.read(fd, 4096)
            if not chunk:
                break
            buf += chunk.decode("utf-8", "replace")
            parts = re.split(r"[\r\n]", buf)
            buf = parts.pop()
            for line in parts:
                if line.strip():
                    self.log(line.strip())
        return self.proc.wait()

    def run(self):
        ok = True
        if not os.path.exists(VENV_PY):
            os.makedirs(DATA_DIR, exist_ok=True)
            py = base_python()
            if not py:
                self.log("Python 3.11 or newer is needed for the AI features. "
                         "Install it from python.org (tick 'Add to PATH'), then press Install again.")
                ok = False
            else:
                ok = self._exec([py, "-m", "venv", VENV_DIR]) == 0
        for step in self.steps if ok else []:
            if self.closed:
                return
            if self._exec([VENV_PY, "-m", "pip"] + step + ["--disable-pip-version-check"]) != 0:
                ok = False
                break
        if self.closed:
            return
        if ok:
            try:
                with open(marker(self.which), "w") as f:
                    f.write("ok")
            except OSError:
                pass
        self.log("\nDone! You can close this window." if ok else "\nInstall failed. See the log above.")
        self.after(0, self.bar.stop)
        self.after(0, lambda: self.btn.configure(text="Close"))
        self.proc = None
        self.on_done()


if __name__ == "__main__":
    try:
        import ctypes
        # own taskbar identity: not grouped under "Python", shows our icon
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID)
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:  # noqa: BLE001
        pass
    App().mainloop()
