"""PDF Küçültücü – Türkçe masaüstü arayüzü (Tkinter)."""
from __future__ import annotations

import json
import logging
import os
import queue
import sys
import threading
import time
import traceback
import tkinter as tk
from tkinter import ttk, filedialog, messagebox

import numpy as np
from PIL import Image, ImageTk

from . import __version__
from . import imaging as I
from .pipeline import Session, default_name, compress_files, KINDS
from .sources import SUPPORTED

try:
    from tkinterdnd2 import TkinterDnD, DND_FILES  # sürükle-bırak
    DND_OK = True
except Exception:  # pragma: no cover
    DND_OK = False

APP_NAME = "PDF Küçültücü"
ACC = "#c8371e"
INK = "#1d1b19"
BG = "#efece7"
CARD = "#ffffff"
MUT = "#6b655e"
WARN = "#f2c94c"

log = logging.getLogger("pdfk")


# ------------------------------------------------------------------ yardımcılar

def app_dir(kind: str) -> str:
    if sys.platform.startswith("win"):
        base = os.environ.get("LOCALAPPDATA" if kind == "log" else "APPDATA") or os.path.expanduser("~")
    else:
        base = os.path.join(os.path.expanduser("~"), ".config")
    d = os.path.join(base, "PDFKucultucu")
    os.makedirs(d, exist_ok=True)
    return d


def setup_logging() -> str:
    from logging.handlers import RotatingFileHandler
    path = os.path.join(app_dir("log"), "kayit.log")
    h = RotatingFileHandler(path, maxBytes=1_000_000, backupCount=2, encoding="utf-8")
    h.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    root.addHandler(h)
    return path


SETTINGS_DEFAULT = dict(mode="sefer", per_page=4, quality=75, gray=True, labels=True,
                        out_dir="", level="orta")


def load_settings() -> dict:
    s = dict(SETTINGS_DEFAULT)
    try:
        with open(os.path.join(app_dir("cfg"), "ayarlar.json"), encoding="utf-8") as f:
            s.update({k: v for k, v in json.load(f).items() if k in SETTINGS_DEFAULT})
    except Exception:
        pass
    return s


def save_settings(s: dict):
    try:
        with open(os.path.join(app_dir("cfg"), "ayarlar.json"), "w", encoding="utf-8") as f:
            json.dump(s, f, ensure_ascii=False, indent=1)
    except Exception:
        log.exception("ayarlar kaydedilemedi")


def human(n: int) -> str:
    if n >= 1024 * 1024:
        return f"{n / 1048576:.1f} MB".replace(".", ",")
    return f"{max(1, n // 1024)} KB"


def open_path(p: str):
    try:
        if sys.platform.startswith("win"):
            os.startfile(p)  # type: ignore[attr-defined]
        elif sys.platform == "darwin":
            import subprocess
            subprocess.Popen(["open", p])
        else:
            import subprocess
            subprocess.Popen(["xdg-open", p])
    except Exception as e:
        messagebox.showerror(APP_NAME, f"Açılamadı:\n{p}\n\n{e}")


# ------------------------------------------------------------------ köşe düzenleyici

class CornerEditor(tk.Toplevel):
    """Kağıdın 4 köşesini sürükleyerek elle ayarlama penceresi."""

    def __init__(self, master, src: np.ndarray, quad: np.ndarray | None, title: str, on_apply):
        super().__init__(master)
        self.title(f"Köşeleri düzelt – {title}")
        self.configure(bg=BG)
        self.transient(master)
        self.on_apply = on_apply
        self.src = src
        h, w = src.shape[:2]
        sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
        self.scale = min((sw - 160) / w, (sh - 260) / h, 1.0)
        self.dw, self.dh = int(w * self.scale), int(h * self.scale)
        rgb = src[:, :, ::-1] if src.ndim == 3 else src
        im = Image.fromarray(np.ascontiguousarray(rgb)).resize((self.dw, self.dh), Image.LANCZOS)
        self.photo = ImageTk.PhotoImage(im)
        if quad is None:
            quad = I.full_quad(src, 0)
        self.q = np.asarray(quad, np.float32).reshape(4, 2).copy()
        # kenarların ekranda tutulabilmesi için dörtgeni görüntü sınırına kırp
        self.q[:, 0] = np.clip(self.q[:, 0], 0, w - 1)
        self.q[:, 1] = np.clip(self.q[:, 1], 0, h - 1)

        tk.Label(self, text="Kırmızı noktaları sürükleyerek kesilecek alanı ayarla. "
                            "Kalın kenar kağıdın ÜST kenarıdır (ok yönü yukarıyı gösterir).",
                 bg=BG, fg=INK, font=("Segoe UI", 10)).pack(padx=10, pady=(10, 4), anchor="w")
        self.cv = tk.Canvas(self, width=self.dw, height=self.dh, highlightthickness=0, bg="#333")
        self.cv.pack(padx=10)
        self.cv.create_image(0, 0, image=self.photo, anchor="nw")
        bar = tk.Frame(self, bg=BG)
        bar.pack(fill="x", padx=10, pady=10)
        ttk.Button(bar, text="↻ Üst kenarı döndür", command=self.rot).pack(side="left")
        ttk.Button(bar, text="Tüm fotoğraf", command=self.whole).pack(side="left", padx=6)
        ttk.Button(bar, text="Otomatik bul", command=self.auto).pack(side="left")
        ttk.Button(bar, text="İptal", command=self.destroy).pack(side="right")
        ttk.Button(bar, text="Uygula", style="Acc.TButton", command=self.apply).pack(side="right", padx=6)
        self.drag = None
        self.cv.bind("<ButtonPress-1>", self.press)
        self.cv.bind("<B1-Motion>", self.motion)
        self.cv.bind("<ButtonRelease-1>", lambda e: setattr(self, "drag", None))
        self.bind("<Escape>", lambda e: self.destroy())
        self.bind("<Return>", lambda e: self.apply())
        self.redraw()
        self.grab_set()
        self.focus_set()

    def disp(self):
        return self.q * self.scale

    def redraw(self):
        self.cv.delete("ov")
        d = self.disp()
        pts = [tuple(p) for p in d]
        self.cv.create_polygon(*sum(pts, ()), outline="#ff3b30", fill="", width=2, tags="ov")
        self.cv.create_line(*pts[0], *pts[1], fill="#ffd60a", width=5, tags="ov")
        mid = (d[0] + d[1]) / 2
        cen = d.mean(axis=0)
        v = mid - cen
        v = v / max(np.linalg.norm(v), 1e-6) * 40
        self.cv.create_line(*(mid - v), *(mid + v * 0.2), arrow="last", fill="#ffd60a", width=4, tags="ov")
        for i, (x, y) in enumerate(pts):
            self.cv.create_oval(x - 9, y - 9, x + 9, y + 9, fill="#ff3b30", outline="white", width=2, tags="ov")

    def press(self, e):
        d = self.disp()
        dist = np.hypot(d[:, 0] - e.x, d[:, 1] - e.y)
        i = int(np.argmin(dist))
        self.drag = i if dist[i] < 30 else None

    def motion(self, e):
        if self.drag is None:
            return
        x = min(max(e.x, 0), self.dw - 1) / self.scale
        y = min(max(e.y, 0), self.dh - 1) / self.scale
        self.q[self.drag] = (x, y)
        self.redraw()

    def rot(self):
        self.q = I.rotate_quad(self.q, 90)
        self.redraw()

    def whole(self):
        self.q = I.full_quad(self.src, 0)
        self.redraw()

    def auto(self):
        q, _k, _m = I.detect_crop(self.src, "sefer")
        if q is None:
            messagebox.showinfo(APP_NAME, "Kağıt otomatik bulunamadı. Köşeleri elle ayarlayabilirsin.", parent=self)
            return
        h, w = self.src.shape[:2]
        q[:, 0] = np.clip(q[:, 0], 0, w - 1)
        q[:, 1] = np.clip(q[:, 1], 0, h - 1)
        self.q = q
        self.redraw()

    def apply(self):
        if not I.quad_angles_ok(I.order_quad(self.q), 20, 160):
            messagebox.showwarning(APP_NAME, "Köşeler düzgün bir dörtgen oluşturmuyor.", parent=self)
            return
        q = self.q.copy()
        self.destroy()
        self.on_apply(q)


# ------------------------------------------------------------------ ana pencere

class App:
    THUMB_W = 230

    def __init__(self, root: tk.Tk, logpath: str):
        self.root = root
        self.logpath = logpath
        self.cfg = load_settings()
        self.session = Session(self.cfg["mode"] if self.cfg["mode"] in KINDS else "sefer", bool(self.cfg["gray"]))
        self.events: queue.Queue = queue.Queue()
        self.busy = False
        self.stop_flag = False
        self.cards: dict[int, dict] = {}
        self.general_files: list[str] = []
        self.last_outputs: list[str] = []
        self.warnings: list[str] = []
        self.auto_dir = ""
        self._build()
        self.root.after(60, self._poll)
        self.root.protocol("WM_DELETE_WINDOW", self.on_close)

    # -------------------------------------------------------------- arayüz kurulumu
    def _build(self):
        r = self.root
        r.title(f"{APP_NAME} {__version__}")
        r.configure(bg=BG)
        sw, sh = r.winfo_screenwidth(), r.winfo_screenheight()
        W, H = min(1240, sw - 60), min(820, sh - 90)
        r.geometry(f"{W}x{H}+{max(0, (sw - W) // 2)}+{max(0, (sh - H) // 2 - 20)}")
        r.minsize(min(900, sw - 60), min(560, sh - 90))
        if sw <= 1400 or sh <= 800:
            try:
                r.state("zoomed")  # küçük ekranlarda tam ekran aç
            except tk.TclError:
                pass
        st = ttk.Style(r)
        try:
            st.theme_use("clam")
        except tk.TclError:
            pass
        base_font = ("Segoe UI", 10)
        st.configure(".", font=base_font, background=BG)
        st.configure("TFrame", background=BG)
        st.configure("Card.TFrame", background=CARD)
        st.configure("TLabel", background=BG, foreground=INK)
        st.configure("Side.TLabel", background=CARD)
        st.configure("Mut.TLabel", background=CARD, foreground=MUT, font=("Segoe UI", 9))
        st.configure("H.TLabel", background=CARD, font=("Segoe UI", 10, "bold"))
        st.configure("TRadiobutton", background=CARD)
        st.configure("TCheckbutton", background=CARD)
        st.configure("Acc.TButton", font=("Segoe UI", 11, "bold"), foreground="white", background=ACC, padding=(14, 10))
        st.map("Acc.TButton", background=[("disabled", "#d9a79e"), ("active", "#a92c16")])
        st.configure("TButton", padding=(10, 6))
        st.configure("Small.TButton", padding=(4, 1), font=("Segoe UI", 10))
        st.configure("green.Horizontal.TProgressbar", background=ACC)

        header = tk.Frame(r, bg=INK)
        header.pack(fill="x")
        tk.Label(header, text=APP_NAME, bg=INK, fg="white", font=("Segoe UI", 18, "bold")).pack(side="left", padx=16, pady=10)
        tk.Label(header, text="Sefer kağıdı ve irsaliye fotoğraflarını kesip düzeltir, PDF'i küçültür",
                 bg=INK, fg="#cfc8bf", font=("Segoe UI", 10)).pack(side="left", pady=(14, 8))
        ttk.Button(header, text="Yardım", command=self.help).pack(side="right", padx=12)

        body = ttk.Frame(r)
        body.pack(fill="both", expand=True, padx=12, pady=12)
        side = ttk.Frame(body, style="Card.TFrame", padding=14)
        side.pack(side="left", fill="y")
        main = ttk.Frame(body)
        main.pack(side="left", fill="both", expand=True, padx=(12, 0))

        # ---- ayarlar
        ttk.Label(side, text="Ne yapılsın?", style="H.TLabel").pack(anchor="w")
        self.v_mode = tk.StringVar(value=self.cfg["mode"] if self.cfg["mode"] in ("sefer", "belge", "genel") else "sefer")
        for val, txt in (("sefer", "Sefer kağıdı  (kes, düzelt, sayfaya diz)"),
                         ("belge", "İrsaliye / belge  (kes, düzelt)"),
                         ("genel", "Genel PDF küçültme  (yazılar korunur)")):
            ttk.Radiobutton(side, text=txt, value=val, variable=self.v_mode, command=self.mode_changed).pack(anchor="w", pady=1)

        self.opt_sheet = ttk.Frame(side, style="Card.TFrame")
        self.opt_sheet.pack(fill="x", pady=(12, 0))
        row = ttk.Frame(self.opt_sheet, style="Card.TFrame")
        row.pack(fill="x")
        ttk.Label(row, text="Sayfa başına kağıt:", style="Side.TLabel").pack(side="left")
        self.v_per = tk.StringVar(value=str(self.cfg["per_page"]))
        cb = ttk.Combobox(row, textvariable=self.v_per, values=["1", "2", "4", "6"], width=4, state="readonly")
        cb.pack(side="left", padx=6)
        cb.bind("<<ComboboxSelected>>", lambda e: self.update_stat())
        ttk.Label(self.opt_sheet, text="4 = en az sayfa (önerilen), 1 = en net", style="Mut.TLabel").pack(anchor="w")
        self.v_labels = tk.BooleanVar(value=bool(self.cfg["labels"]))
        ttk.Checkbutton(self.opt_sheet, text="Kağıtların üstüne sıra no + dosya adı yaz", variable=self.v_labels).pack(anchor="w", pady=(6, 0))

        self.opt_general = ttk.Frame(side, style="Card.TFrame")
        ttk.Label(self.opt_general, text="Küçültme düzeyi:", style="Side.TLabel").pack(anchor="w")
        self.v_level = tk.StringVar(value=self.cfg["level"])
        for val, txt in (("hafif", "Hafif  (en iyi görüntü)"), ("orta", "Orta  (önerilen)"), ("guclu", "Güçlü  (en küçük dosya)")):
            ttk.Radiobutton(self.opt_general, text=txt, value=val, variable=self.v_level).pack(anchor="w")

        self.opt_common = ttk.Frame(side, style="Card.TFrame")
        self.opt_common.pack(fill="x", pady=(10, 0))
        qrow = ttk.Frame(self.opt_common, style="Card.TFrame")
        self.qrow = qrow
        qrow.pack(fill="x")
        ttk.Label(qrow, text="Kalite:", style="Side.TLabel").pack(side="left")
        self.v_q = tk.IntVar(value=int(self.cfg["quality"]))
        self.lbl_q = ttk.Label(qrow, text=str(self.v_q.get()), style="Side.TLabel", width=3)
        ttk.Scale(qrow, from_=50, to=90, variable=self.v_q, command=lambda v: self.lbl_q.config(text=str(int(float(v)))),
                  length=150).pack(side="left", padx=6)
        self.lbl_q.pack(side="left")
        self.v_gray = tk.BooleanVar(value=bool(self.cfg["gray"]))
        ttk.Checkbutton(self.opt_common, text="Gri ton (en küçük dosya)", variable=self.v_gray,
                        command=self.gray_changed).pack(anchor="w", pady=(6, 0))

        ttk.Separator(side).pack(fill="x", pady=12)
        ttk.Label(side, text="Kayıt yeri", style="H.TLabel").pack(anchor="w")
        drow = ttk.Frame(side, style="Card.TFrame")
        drow.pack(fill="x", pady=(2, 0))
        self.v_dir = tk.StringVar(value=self.cfg["out_dir"])
        ttk.Entry(drow, textvariable=self.v_dir, width=26).pack(side="left", fill="x", expand=True)
        ttk.Button(drow, text="…", width=3, command=self.choose_dir).pack(side="left", padx=(4, 0))
        ttk.Label(side, text="Boş bırakılırsa ilk dosyanın klasörüne kaydedilir", style="Mut.TLabel").pack(anchor="w")
        self.name_row = ttk.Frame(side, style="Card.TFrame")
        self.name_row.pack(fill="x", pady=(8, 0))
        ttk.Label(self.name_row, text="Dosya adı", style="Side.TLabel").pack(anchor="w")
        self.v_name = tk.StringVar(value=default_name(self.session.kind))
        ttk.Entry(self.name_row, textvariable=self.v_name, width=30).pack(fill="x")

        self.btn_go = ttk.Button(side, text="Küçült ve Kaydet", style="Acc.TButton", command=self.go)
        self.btn_go.pack(fill="x", pady=(16, 6))
        self.prog = ttk.Progressbar(side, mode="determinate", style="green.Horizontal.TProgressbar")
        self.prog.pack(fill="x")
        self.lbl_status = ttk.Label(side, text="Hazır", style="Mut.TLabel", wraplength=280, justify="left")
        self.lbl_status.pack(anchor="w", pady=(4, 0))
        self.btn_stop = ttk.Button(side, text="Durdur", command=self.stop)
        self.res_frame = ttk.Frame(side, style="Card.TFrame")
        self.lbl_res = tk.Label(self.res_frame, text="", bg="#eaf6ea", fg="#1d5e20", font=("Segoe UI", 10),
                                justify="left", wraplength=280, anchor="w", padx=8, pady=6)
        self.lbl_res.pack(fill="x")
        rb = ttk.Frame(self.res_frame, style="Card.TFrame")
        rb.pack(fill="x", pady=(4, 0))
        ttk.Button(rb, text="Klasörü aç", command=self.open_folder).pack(side="left")
        ttk.Button(rb, text="PDF'i aç", command=self.open_pdf).pack(side="left", padx=6)

        # ---- sağ taraf: araç çubuğu + önizleme
        tb = ttk.Frame(main)
        tb.pack(fill="x")
        ttk.Button(tb, text="+ Dosya ekle", command=self.add_files_dialog).pack(side="left")
        ttk.Button(tb, text="+ Klasör ekle", command=self.add_folder_dialog).pack(side="left", padx=6)
        self.btn_clear = ttk.Button(tb, text="Temizle", command=self.clear)
        self.btn_clear.pack(side="left")
        self.lbl_stat = ttk.Label(tb, text="", foreground=MUT)
        self.lbl_stat.pack(side="right")

        wrap = tk.Frame(main, bg="#d9d4cc", bd=0)
        wrap.pack(fill="both", expand=True, pady=(8, 0))
        self.canvas = tk.Canvas(wrap, bg="#f7f5f2", highlightthickness=0)
        vs = ttk.Scrollbar(wrap, orient="vertical", command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=vs.set)
        vs.pack(side="right", fill="y")
        self.canvas.pack(side="left", fill="both", expand=True)
        self.grid_frame = tk.Frame(self.canvas, bg="#f7f5f2")
        self.grid_win = self.canvas.create_window(0, 0, window=self.grid_frame, anchor="nw")
        self.canvas.bind("<Configure>", lambda e: self.reflow())
        self.grid_frame.bind("<Configure>", lambda e: self.canvas.configure(scrollregion=self.canvas.bbox("all")))
        for w in (self.canvas, self.grid_frame):
            w.bind("<MouseWheel>", self._wheel)
            w.bind("<Button-4>", lambda e: self.canvas.yview_scroll(-2, "units"))
            w.bind("<Button-5>", lambda e: self.canvas.yview_scroll(2, "units"))
        self.empty = tk.Label(self.canvas, text="PDF veya fotoğrafları buraya sürükleyip bırak\n\nya da “+ Dosya ekle” ile seç",
                              bg="#f7f5f2", fg=MUT, font=("Segoe UI", 15), justify="left")
        self.empty_id = self.canvas.create_window(20, 20, window=self.empty, anchor="nw")
        self.empty.bind("<Button-1>", lambda e: self.add_files_dialog())
        self.gen_list = None

        if DND_OK:
            for w in (self.canvas, self.empty, self.grid_frame):
                try:
                    w.drop_target_register(DND_FILES)
                    w.dnd_bind("<<Drop>>", self.on_drop)
                except Exception:
                    log.exception("sürükle-bırak kaydı")
        self.mode_changed(initial=True)
        self.update_stat()

    # -------------------------------------------------------------- olaylar
    def _wheel(self, e):
        self.canvas.yview_scroll(int(-e.delta / 120) * 2, "units")

    def on_drop(self, e):
        try:
            paths = list(self.root.tk.splitlist(e.data))
        except Exception:
            paths = [e.data]
        self.add_paths(paths)

    def add_files_dialog(self):
        if self.busy:
            return
        exts = " ".join(f"*{x}" for x in sorted(SUPPORTED))
        fs = filedialog.askopenfilenames(parent=self.root, title="PDF veya fotoğraf seç",
                                         filetypes=[("PDF ve fotoğraflar", exts), ("Tüm dosyalar", "*.*")])
        if fs:
            self.add_paths(list(fs))

    def add_folder_dialog(self):
        if self.busy:
            return
        d = filedialog.askdirectory(parent=self.root, title="Klasör seç")
        if d:
            self.add_paths([d])

    def choose_dir(self):
        d = filedialog.askdirectory(parent=self.root, title="Kayıt klasörü seç", initialdir=self.v_dir.get() or None)
        if d:
            self.v_dir.set(d)

    def mode_changed(self, initial=False):
        m = self.v_mode.get()
        self.opt_sheet.pack_forget()
        self.opt_general.pack_forget()
        if m == "genel":
            self.opt_general.pack(fill="x", pady=(12, 0), before=self.opt_common)
            self.name_row.pack_forget()
            self.qrow.pack_forget()
        else:
            self.opt_sheet.pack(fill="x", pady=(12, 0), before=self.opt_common)
            if not self.qrow.winfo_ismapped():
                self.qrow.pack(fill="x", before=self.opt_common.winfo_children()[-1])
            if not self.name_row.winfo_ismapped():
                self.name_row.pack(fill="x", pady=(8, 0), before=self.btn_go)
        if initial:
            self.show_general(m == "genel")
            return
        if m == "genel":
            self.show_general(True)
        else:
            self.show_general(False)
            if self.session.kind != m:
                self.session.kind = m
                self.v_per.set("4" if m == "sefer" else "1")
                cur = self.v_name.get()
                if cur.startswith(("sefer_kucuk", "irsaliye_kucuk")) or not cur.strip():
                    self.v_name.set(default_name(m))
                if self.session.sheets:
                    self.reprocess("Kağıt türü değişti, yeniden işleniyor")
        self.update_stat()

    def gray_changed(self):
        g = bool(self.v_gray.get())
        if self.session.gray != g:
            self.session.gray = g
            if self.session.sheets and self.v_mode.get() != "genel":
                self.reprocess("Renk ayarı değişti, yeniden işleniyor")

    # -------------------------------------------------------------- dosya ekleme
    def add_paths(self, paths):
        if self.busy:
            messagebox.showinfo(APP_NAME, "Önceki işlem bitmeden yeni dosya eklenemez.")
            return
        paths = [p for p in paths if p]
        if not paths:
            return
        if not self.v_dir.get().strip():
            first = paths[0]
            self.auto_dir = first if os.path.isdir(first) else os.path.dirname(first)
        self.res_frame.pack_forget()
        if self.v_mode.get() == "genel":
            from .sources import expand_paths
            files, skipped = expand_paths(paths)
            pdfs = [f for f in files if f.lower().endswith(".pdf")]
            for f in pdfs:
                if f not in self.general_files:
                    self.general_files.append(f)
            self.refresh_general()
            if len(pdfs) < len(files) + len(skipped):
                self.status("Genel modda sadece PDF dosyaları küçültülür; diğerleri atlandı.")
            self.update_stat()
            return
        self.run_bg(self._bg_add, paths)

    def _bg_add(self, paths):
        self.emit("status", "Dosyalar okunuyor…")
        refs, warns = self.session.scan(paths)
        for w in warns:
            self.emit("warn", w)
        total = len(refs)
        done = [0]

        def on_sheet(sh):
            done[0] += 1
            self.emit("sheet", sh)
            self.emit("progress", (done[0], total, f"İşleniyor: {done[0]}/{total}  –  {sh.ref.label}"))
        t = time.time()
        self.session.add_pages(refs, on_sheet=on_sheet, should_stop=lambda: self.stop_flag)
        log.info("eklendi %d sayfa, %.1f sn", done[0], time.time() - t)
        msg = f"{done[0]} kağıt hazır."
        nf = sum(1 for s in self.session.sheets if not s.found)
        if nf:
            msg += f"  {nf} tanesinde kağıt otomatik bulunamadı (sarı işaretli) – ✎ ile düzeltebilirsin."
        self.emit("done", msg)

    def reprocess(self, why):
        def job():
            self.emit("status", why)
            self.emit("rebuild", None)
            self.session.reprocess_all(on_progress=lambda a, b: self.emit("progress", (a, b, f"{why}: {a}/{b}")),
                                       should_stop=lambda: self.stop_flag)
            self.emit("rebuild", None)
            self.emit("done", "Hazır.")
        self.run_bg(job)

    # -------------------------------------------------------------- arka plan işleri
    def run_bg(self, fn, *args):
        self.busy = True
        self.stop_flag = False
        self.set_busy(True)

        def wrapper():
            try:
                fn(*args)
            except Exception as e:
                log.exception("arka plan hatası")
                self.emit("error", str(e) or e.__class__.__name__)
        threading.Thread(target=wrapper, daemon=True).start()

    def emit(self, kind, data=None):
        self.events.put((kind, data))

    def _poll(self):
        try:
            n = 0
            while n < 40:
                kind, data = self.events.get_nowait()
                n += 1
                if kind == "sheet":
                    self.add_card(data)
                elif kind == "progress":
                    a, b, txt = data
                    self.prog.configure(maximum=max(1, b), value=a)
                    self.status(txt)
                elif kind == "status":
                    self.status(data)
                elif kind == "warn":
                    self.status(data)
                    self.warnings.append(data)
                elif kind == "rebuild":
                    self.rebuild_cards()
                elif kind == "done":
                    self.finish(data)
                elif kind == "saved":
                    self.saved(data)
                elif kind == "error":
                    self.finish("")
                    messagebox.showerror(APP_NAME, f"Bir hata oluştu:\n\n{data}\n\nAyrıntılar kayıt dosyasında:\n{self.logpath}")
        except queue.Empty:
            pass
        except Exception:
            log.exception("arayüz güncelleme hatası")
        self.root.after(60, self._poll)

    def set_busy(self, b):
        state = "disabled" if b else "normal"
        self.btn_go.configure(state=state)
        self.btn_clear.configure(state=state)
        if b:
            self.btn_stop.pack(fill="x", pady=(6, 0), after=self.lbl_status)
        else:
            self.btn_stop.pack_forget()

    def finish(self, msg):
        self.busy = False
        self.set_busy(False)
        self.prog.configure(value=0)
        if self.warnings:
            w = "\n".join(dict.fromkeys(self.warnings))
            self.warnings = []
            messagebox.showwarning(APP_NAME, w)
        if msg:
            self.status(msg)
        self.update_stat()

    def stop(self):
        self.stop_flag = True
        self.status("Durduruluyor…")

    def status(self, t):
        self.lbl_status.configure(text=t)

    # -------------------------------------------------------------- kartlar
    def add_card(self, sh):
        self.canvas.itemconfigure(self.empty_id, state="hidden")
        f = tk.Frame(self.grid_frame, bg=CARD, highlightthickness=3,
                     highlightbackground=WARN if (not sh.found or sh.error) else CARD)
        ph = ImageTk.PhotoImage(self._thumb(sh))
        img = tk.Label(f, image=ph, bg=CARD, cursor="hand2")
        img.pack(padx=6, pady=(6, 2))
        img.bind("<Double-Button-1>", lambda e, s=sh: self.edit(s))
        img.bind("<Button-1>", lambda e, s=sh: self.preview(s))
        top = tk.Frame(f, bg=CARD)
        top.pack(fill="x", padx=6)
        lbl = tk.Label(top, text="", bg=CARD, fg=INK, font=("Segoe UI", 9), anchor="w")
        lbl.pack(side="left", fill="x", expand=True)
        note = tk.Label(f, text="", bg=CARD, fg="#8a5a00", font=("Segoe UI", 8), anchor="w", wraplength=self.THUMB_W)
        note.pack(fill="x", padx=6)
        bar = tk.Frame(f, bg=CARD)
        bar.pack(fill="x", padx=6, pady=(2, 6))
        for txt, tip, cmd in (("↻", "90° döndür", lambda s=sh: self.rotate(s)),
                              ("✎", "Köşeleri elle düzelt", lambda s=sh: self.edit(s)),
                              ("◀", "Öne al", lambda s=sh: self.move(s, -1)),
                              ("▶", "Arkaya al", lambda s=sh: self.move(s, 1)),
                              ("✕", "Çıkar", lambda s=sh: self.remove(s))):
            b = ttk.Button(bar, text=txt, width=3, style="Small.TButton", command=cmd)
            b.pack(side="left", padx=(0, 3))
            Tooltip(b, tip)
        for w in (f, img, top, lbl, note, bar):
            w.bind("<MouseWheel>", self._wheel)
            w.bind("<Button-4>", lambda e: self.canvas.yview_scroll(-2, "units"))
            w.bind("<Button-5>", lambda e: self.canvas.yview_scroll(2, "units"))
            if DND_OK:
                try:
                    w.drop_target_register(DND_FILES)
                    w.dnd_bind("<<Drop>>", self.on_drop)
                except Exception:
                    pass
        self.cards[sh.uid] = dict(frame=f, img=img, photo=ph, lbl=lbl, note=note)
        self.refresh_card(sh)
        self.reflow()

    def _thumb(self, sh):
        t = sh.thumb.copy()
        s = self.THUMB_W / t.width
        t = t.resize((self.THUMB_W, max(1, int(t.height * s))), Image.LANCZOS)
        if t.height > 260:
            t = t.crop((0, 0, t.width, 260))
        return t

    def refresh_card(self, sh):
        c = self.cards.get(sh.uid)
        if not c:
            return
        idx = next((i for i, s in enumerate(self.session.sheets) if s.uid == sh.uid), 0)
        c["lbl"].configure(text=f"{idx + 1}. {sh.ref.label}")
        c["note"].configure(text="; ".join(sh.notes))
        c["frame"].configure(highlightbackground=WARN if (not sh.found or sh.error) else CARD)

    def update_card_image(self, sh):
        c = self.cards.get(sh.uid)
        if not c:
            return
        c["photo"] = ImageTk.PhotoImage(self._thumb(sh))
        c["img"].configure(image=c["photo"])
        self.refresh_card(sh)

    def rebuild_cards(self):
        for c in self.cards.values():
            c["frame"].destroy()
        self.cards.clear()
        for sh in list(self.session.sheets):
            self.add_card(sh)
        if not self.session.sheets:
            self.canvas.itemconfigure(self.empty_id, state="normal")
        self.reflow()

    def reflow(self):
        if self.v_mode.get() == "genel":
            return
        w = max(1, self.canvas.winfo_width())
        cw = self.THUMB_W + 22
        cols = max(1, w // cw)
        for i, sh in enumerate(self.session.sheets):
            c = self.cards.get(sh.uid)
            if c:
                c["frame"].grid(row=i // cols, column=i % cols, padx=5, pady=5, sticky="n")
                self.refresh_card(sh)
        self.canvas.itemconfigure(self.grid_win, width=w)
        self.update_stat()

    def update_stat(self):
        if self.v_mode.get() == "genel":
            n = len(self.general_files)
            tot = sum(os.path.getsize(f) for f in self.general_files if os.path.exists(f))
            self.lbl_stat.configure(text=f"{n} PDF  ({human(tot)})" if n else "")
            return
        n = len(self.session.sheets)
        try:
            per = int(self.v_per.get())
        except ValueError:
            per = 4
        pages = -(-n // per) if n else 0
        self.lbl_stat.configure(text=f"{n} kağıt → {pages} sayfa   (giriş {human(self.session.in_bytes)})" if n else "")

    # -------------------------------------------------------------- kart işlemleri
    def _guard(self):
        if self.busy:
            messagebox.showinfo(APP_NAME, "Lütfen mevcut işlemin bitmesini bekle.")
            return False
        return True

    def rotate(self, sh):
        if not self._guard():
            return
        try:
            self.session.rotate(sh, 90)
            self.update_card_image(sh)
        except Exception as e:
            log.exception("döndürme")
            messagebox.showerror(APP_NAME, f"Döndürülemedi: {e}")

    def remove(self, sh):
        if not self._guard():
            return
        self.session.remove(sh)
        c = self.cards.pop(sh.uid, None)
        if c:
            c["frame"].destroy()
        if not self.session.sheets:
            self.canvas.itemconfigure(self.empty_id, state="normal")
        self.reflow()

    def move(self, sh, d):
        if not self._guard():
            return
        self.session.move(sh, d)
        self.reflow()

    def edit(self, sh):
        if not self._guard():
            return
        try:
            src = self.session.load_source(sh)
        except Exception as e:
            messagebox.showerror(APP_NAME, f"Kaynak açılamadı: {e}")
            return

        def apply(q):
            try:
                self.root.config(cursor="watch")
                self.root.update_idletasks()
                self.session.set_quad(sh, q, src)
                self.update_card_image(sh)
            except Exception as e:
                log.exception("köşe uygulama")
                messagebox.showerror(APP_NAME, f"Uygulanamadı: {e}")
            finally:
                self.root.config(cursor="")
        CornerEditor(self.root, src, sh.quad, sh.ref.label, apply)

    def preview(self, sh):
        """Tek tıkla büyük önizleme."""
        try:
            with Image.open(sh.out_path) as f:
                im = f.copy()
        except Exception:
            return
        top = tk.Toplevel(self.root)
        top.title(sh.ref.label)
        top.configure(bg="#222")
        sw, shh = top.winfo_screenwidth() - 120, top.winfo_screenheight() - 160
        s = min(sw / im.width, shh / im.height, 1.0)
        im = im.resize((max(1, int(im.width * s)), max(1, int(im.height * s))), Image.LANCZOS)
        ph = ImageTk.PhotoImage(im)
        l = tk.Label(top, image=ph, bg="#222")
        l.image = ph
        l.pack(padx=8, pady=8)
        tk.Label(top, text="Kapatmak için tıkla ya da Esc. Köşeleri düzeltmek için küçük resme çift tıkla.",
                 bg="#222", fg="#bbb").pack(pady=(0, 8))
        l.bind("<Button-1>", lambda e: top.destroy())
        top.bind("<Escape>", lambda e: top.destroy())
        top.transient(self.root)
        top.focus_set()

    def clear(self):
        if not self._guard():
            return
        if self.v_mode.get() == "genel":
            self.general_files.clear()
            self.refresh_general()
        else:
            self.session.clear()
            self.rebuild_cards()
        self.res_frame.pack_forget()
        self.status("Temizlendi")
        self.update_stat()

    # -------------------------------------------------------------- genel mod listesi
    def show_general(self, on):
        if on:
            self.canvas.itemconfigure(self.grid_win, state="hidden")
            if self.gen_list is None:
                cols = ("ad", "boyut", "sonuc")
                self.gen_list = ttk.Treeview(self.canvas, columns=cols, show="headings")
                for c, t, w in (("ad", "Dosya", 520), ("boyut", "Boyut", 110), ("sonuc", "Sonuç", 220)):
                    self.gen_list.heading(c, text=t)
                    self.gen_list.column(c, width=w, anchor="w")
                if DND_OK:
                    try:
                        self.gen_list.drop_target_register(DND_FILES)
                        self.gen_list.dnd_bind("<<Drop>>", self.on_drop)
                    except Exception:
                        pass
                self.gen_id = self.canvas.create_window(0, 0, window=self.gen_list, anchor="nw")
                self.canvas.bind("<Configure>", lambda e: self._size_general(), add="+")
            self.canvas.itemconfigure(self.gen_id, state="normal")
            self._size_general()
            self.refresh_general()
        else:
            if self.gen_list is not None:
                self.canvas.itemconfigure(self.gen_id, state="hidden")
            self.canvas.itemconfigure(self.grid_win, state="normal")
            self.canvas.itemconfigure(self.empty_id, state="hidden" if self.session.sheets else "normal")
            self.reflow()

    def _size_general(self):
        if self.gen_list is not None and self.v_mode.get() == "genel":
            self.canvas.itemconfigure(self.gen_id, width=self.canvas.winfo_width(), height=self.canvas.winfo_height())

    def refresh_general(self, results=None):
        if self.gen_list is None:
            return
        self.gen_list.delete(*self.gen_list.get_children())
        res = {}
        for r, err in (results or []):
            if r:
                res[r.src] = (f"{human(r.before)} → {human(r.after)}" + ("  (zaten küçük)" if r.kept_original else ""))
        for f in self.general_files:
            sz = human(os.path.getsize(f)) if os.path.exists(f) else "?"
            self.gen_list.insert("", "end", values=(f, sz, res.get(f, "")))
        empty = not self.general_files
        self.canvas.itemconfigure(self.empty_id, state="normal" if empty else "hidden")
        if not empty:
            self.canvas.tag_raise(self.gen_id)

    # -------------------------------------------------------------- kaydetme
    def out_dir(self) -> str:
        typed = self.v_dir.get().strip()
        if typed:
            try:
                os.makedirs(typed, exist_ok=True)
                return typed
            except OSError:
                messagebox.showwarning(APP_NAME, f"Kayıt klasörü oluşturulamadı:\n{typed}\n\nİlk dosyanın klasörüne kaydedilecek.")
        d = self.auto_dir or os.path.join(os.path.expanduser("~"), "Desktop")
        if not os.path.isdir(d):
            d = os.path.expanduser("~")
        return d

    def go(self):
        if self.busy:
            return
        self.save_cfg()
        mode = self.v_mode.get()
        if mode == "genel":
            if not self.general_files:
                messagebox.showinfo(APP_NAME, "Önce küçültülecek PDF dosyalarını ekle.")
                return
            files = list(self.general_files)
            outd = self.out_dir() if self.v_dir.get().strip() else None
            level, gray = self.v_level.get(), bool(self.v_gray.get())

            def job():
                res, skipped = compress_files(files, outd, level, gray,
                                              progress=lambda name, a, b: self.emit("progress", (a, b, f"Küçültülüyor: {name}")))
                self.emit("saved", ("genel", res))
            self.run_bg(job)
            return
        if not self.session.sheets:
            messagebox.showinfo(APP_NAME, "Önce PDF veya fotoğraf ekle.")
            return
        name = self.v_name.get().strip() or default_name(self.session.kind)
        bad = set('<>:"/\\|?*')
        name = "".join("_" if ch in bad else ch for ch in name)
        if not name.lower().endswith(".pdf"):
            name += ".pdf"
        out = os.path.join(self.out_dir(), name)
        per, q, labels = int(self.v_per.get()), int(self.v_q.get()), bool(self.v_labels.get())

        def job():
            paths = self.session.export(out, per_page=per, quality=q, labels=labels,
                                        progress=lambda t, a, b: self.emit("progress", (a, b, f"{t}… {a}/{b}" if b > 1 else f"{t}…")))
            self.emit("saved", ("sayfa", paths))
        self.run_bg(job)

    def saved(self, data):
        kind, payload = data
        self.finish("Kaydedildi.")
        if kind == "genel":
            self.refresh_general(payload)
            ok = [r for r, e in payload if r]
            errs = [e for r, e in payload if not r]
            self.last_outputs = [r.out for r in ok]
            b = sum(r.before for r in ok)
            a = sum(r.after for r in ok)
            txt = f"{len(ok)} PDF küçültüldü: {human(b)} → {human(a)}" if ok else "Hiçbir PDF küçültülemedi."
            if errs:
                txt += "\n\nSorunlu dosyalar:\n" + "\n".join(errs)
        else:
            self.last_outputs = payload
            sizes = [os.path.getsize(p) for p in payload]
            per = int(self.v_per.get())
            n = len(self.session.sheets)
            txt = (f"{n} kağıt, {-(-n // per)} sayfa\n{human(self.session.in_bytes)} → {human(sum(sizes))}\n"
                   + "\n".join(os.path.basename(p) for p in payload))
            if len(payload) > 1:
                txt += "\n(Claude'a sığması için birden çok dosyaya bölündü)"
        self.lbl_res.configure(text=txt)
        self.res_frame.pack(fill="x", pady=(10, 0), after=self.lbl_status)
        log.info("kaydedildi: %s", txt.replace("\n", " | "))

    def open_folder(self):
        if self.last_outputs:
            open_path(os.path.dirname(self.last_outputs[0]))

    def open_pdf(self):
        if self.last_outputs:
            open_path(self.last_outputs[0])

    # -------------------------------------------------------------- diğer
    def help(self):
        messagebox.showinfo(APP_NAME, (
            "1) Sol üstten ne yapılacağını seç: Sefer kağıdı, İrsaliye ya da Genel PDF küçültme.\n\n"
            "2) PDF'leri veya fotoğrafları sağdaki alana sürükle (klasör de olur).\n\n"
            "3) Önizlemeyi kontrol et:\n"
            "   ↻  kağıdı 90° döndürür\n"
            "   ✎  köşeleri elle düzeltir (küçük resme çift tıklamak da olur)\n"
            "   ◀ ▶  sırasını değiştirir,  ✕  çıkarır\n"
            "   Sarı çerçeve: kağıt otomatik bulunamadı, kontrol et.\n\n"
            "4) “Küçült ve Kaydet”e bas. Çıkan PDF Claude'a gönderilmeye hazırdır;\n"
            "   30 MB / 100 sayfayı aşarsa otomatik olarak parçalara bölünür.\n\n"
            "Genel PDF küçültme modu yazılı PDF'lerdeki yazıları bozmaz, sadece resimleri küçültür.\n\n"
            f"Sürüm {__version__}\nKayıt dosyası: {self.logpath}"))

    def save_cfg(self):
        self.cfg.update(mode=self.v_mode.get(), per_page=int(self.v_per.get() or 4), quality=int(self.v_q.get()),
                        gray=bool(self.v_gray.get()), labels=bool(self.v_labels.get()),
                        out_dir=self.v_dir.get().strip(), level=self.v_level.get())
        save_settings(self.cfg)

    def on_close(self):
        if self.busy and not messagebox.askyesno(APP_NAME, "İşlem sürüyor. Yine de kapatılsın mı?"):
            return
        self.stop_flag = True
        try:
            self.save_cfg()
            self.session.close()
        finally:
            self.root.destroy()


class Tooltip:
    def __init__(self, w, text):
        self.w, self.text, self.tip = w, text, None
        w.bind("<Enter>", self.show, add="+")
        w.bind("<Leave>", self.hide, add="+")

    def show(self, _e=None):
        if self.tip:
            return
        x = self.w.winfo_rootx() + 10
        y = self.w.winfo_rooty() + self.w.winfo_height() + 4
        self.tip = tk.Toplevel(self.w)
        self.tip.wm_overrideredirect(True)
        self.tip.wm_geometry(f"+{x}+{y}")
        tk.Label(self.tip, text=self.text, bg="#ffffe0", fg="#000", relief="solid", bd=1,
                 font=("Segoe UI", 9), padx=4).pack()

    def hide(self, _e=None):
        if self.tip:
            self.tip.destroy()
            self.tip = None


def main():
    logpath = setup_logging()
    log.info("başlatıldı, sürüm %s", __version__)
    if sys.platform.startswith("win"):
        try:  # yüksek DPI ekranlarda bulanık görünmesin
            import ctypes
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            pass
    root = TkinterDnD.Tk() if DND_OK else tk.Tk()
    try:
        here = os.path.dirname(os.path.abspath(__file__))
        ico = os.path.join(here, "assets", "icon.ico")
        if sys.platform.startswith("win") and os.path.exists(ico):
            root.iconbitmap(ico)
        png = os.path.join(here, "assets", "icon.png")
        if os.path.exists(png):
            root.iconphoto(True, tk.PhotoImage(file=png))
    except Exception:
        pass

    def report(exc, val, tb):
        log.error("arayüz hatası:\n%s", "".join(traceback.format_exception(exc, val, tb)))
        messagebox.showerror(APP_NAME, f"Beklenmeyen bir hata oluştu:\n{val}\n\nAyrıntılar: {logpath}")
    root.report_callback_exception = report
    app = App(root, logpath)
    # komut satırından dosya verilmişse (exe'nin üstüne sürükleme) hemen ekle
    files = [a for a in sys.argv[1:] if not a.startswith("--") and os.path.exists(a)]
    if files:
        root.after(300, lambda: app.add_paths(files))
    root.mainloop()
