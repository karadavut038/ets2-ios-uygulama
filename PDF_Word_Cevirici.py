# -*- coding: utf-8 -*-
"""
PDF → Word Çevirici  (v1.0)
---------------------------
Türkçe arayüzlü, toplu PDF'den Word'e (.docx) çeviri programı.

Özellikler
  • Tek dosya, çok dosya ya da bütün bir klasörü çevirir
  • Düzeni korur: paragraf, yazı tipi, renk, tablo, resim, sütunlar (pdf2docx)
  • Taranmış (resim) PDF'leri otomatik algılar ve OCR ile Türkçe metne çevirir
  • Şifreli PDF desteği (şifre sorar)
  • Sayfa aralığı seçimi (ör. 1-5, 8, 10-12)
  • Var olan dosyanın üstüne yazmaz: "dosya (1).docx" şeklinde yeni ad verir
  • İlerleme çubuğu, ayrıntılı kayıt penceresi ve hata günlüğü (log)
  • Sürükle-bırak (tkinterdnd2 kuruluysa)

Gerekenler:  pip install pdf2docx pymupdf python-docx
OCR için:    pip install pytesseract pillow  +  Tesseract-OCR (Türkçe dil paketiyle)
"""

import os
import re
import sys
import time
import queue
import shutil
import logging
import threading
import traceback
import subprocess
from pathlib import Path

import tkinter as tk
from tkinter import ttk, filedialog, messagebox, simpledialog

APP_NAME = "PDF → Word Çevirici"
APP_VERSION = "1.0"

# --------------------------------------------------------------------------
#  Kütüphane kontrolleri (eksik olan özellik kapanır, program çökmez)
# --------------------------------------------------------------------------
try:
    import fitz  # PyMuPDF
    HAS_FITZ = True
except Exception:
    HAS_FITZ = False

try:
    from pdf2docx import Converter
    HAS_PDF2DOCX = True
except Exception:
    HAS_PDF2DOCX = False

try:
    import docx
    from docx.shared import Pt
    HAS_DOCX = True
except Exception:
    HAS_DOCX = False

try:
    import pytesseract
    from PIL import Image
    HAS_TESS_PY = True
except Exception:
    HAS_TESS_PY = False

try:
    from tkinterdnd2 import TkinterDnD, DND_FILES
    HAS_DND = True
except Exception:
    HAS_DND = False


def find_tesseract():
    """Tesseract programını bulur; bulamazsa None döner."""
    if not HAS_TESS_PY:
        return None
    # Programla birlikte gelen Tesseract (exe'nin yanındaki Tesseract-OCR klasörü)
    if getattr(sys, "frozen", False):
        base = Path(sys.executable).parent
    else:
        base = Path(__file__).resolve().parent
    bundled = base / "Tesseract-OCR" / "tesseract.exe"
    if bundled.is_file():
        pytesseract.pytesseract.tesseract_cmd = str(bundled)
        os.environ["TESSDATA_PREFIX"] = str(bundled.parent / "tessdata")
        return str(bundled)
    candidates = [
        shutil.which("tesseract"),
        r"C:\Program Files\Tesseract-OCR\tesseract.exe",
        r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe",
        os.path.expandvars(r"%LOCALAPPDATA%\Programs\Tesseract-OCR\tesseract.exe"),
        os.path.expandvars(r"%LOCALAPPDATA%\Tesseract-OCR\tesseract.exe"),
    ]
    for c in candidates:
        if c and os.path.isfile(c):
            pytesseract.pytesseract.tesseract_cmd = c
            return c
    return None


TESSERACT_PATH = find_tesseract()


def ocr_languages():
    """Kurulu OCR dillerinden uygun olanı seçer (Türkçe öncelikli)."""
    try:
        langs = set(pytesseract.get_languages(config=""))
    except Exception:
        return "eng"
    if "tur" in langs and "eng" in langs:
        return "tur+eng"
    if "tur" in langs:
        return "tur"
    return "eng"


# --------------------------------------------------------------------------
#  Günlük (log) dosyası
# --------------------------------------------------------------------------
def app_dir():
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parent


LOG_PATH = app_dir() / "cevirici_hatalar.log"
try:
    logging.basicConfig(
        filename=str(LOG_PATH), level=logging.INFO, encoding="utf-8",
        format="%(asctime)s  %(levelname)s  %(message)s",
    )
except Exception:  # klasöre yazılamıyorsa (ör. Program Files) sessizce geç
    logging.basicConfig(level=logging.INFO)
log = logging.getLogger("cevirici")


# --------------------------------------------------------------------------
#  Yardımcılar
# --------------------------------------------------------------------------
class CancelledError(Exception):
    pass


def parse_page_range(text, page_count):
    """'1-3, 5, 8-10' → [0,1,2,4,7,8,9] (0 tabanlı). Boşsa None (tüm sayfalar)."""
    text = (text or "").strip()
    if not text:
        return None
    pages = set()
    for part in re.split(r"[,;\s]+", text):
        if not part:
            continue
        m = re.fullmatch(r"(\d+)\s*-\s*(\d*)", part)
        if m:
            a = int(m.group(1))
            b = int(m.group(2)) if m.group(2) else page_count
            if a > b:
                a, b = b, a
            pages.update(range(a, b + 1))
        elif part.isdigit():
            pages.add(int(part))
        else:
            raise ValueError(f"Geçersiz sayfa ifadesi: '{part}'")
    valid = sorted(p - 1 for p in pages if 1 <= p <= page_count)
    if not valid:
        raise ValueError(f"Belirtilen sayfalar belgede yok (belge {page_count} sayfa).")
    return valid


def unique_path(path: Path) -> Path:
    """Dosya varsa 'ad (1).docx', 'ad (2).docx' ... döndürür."""
    if not path.exists():
        return path
    i = 1
    while True:
        p = path.with_name(f"{path.stem} ({i}){path.suffix}")
        if not p.exists():
            return p
        i += 1


def is_file_locked(path: Path) -> bool:
    """Word'de açık olan dosyaya yazılamaz; bunu önceden yakala."""
    if not path.exists():
        return False
    try:
        with open(path, "a+b"):
            return False
    except OSError:
        return True


def analyze_pdf(path, password=None):
    """Sayfa sayısı, şifre durumu ve metinsiz (taranmış) sayfaları döndürür."""
    info = {"pages": 0, "encrypted": False, "needs_pass": False, "scanned_pages": []}
    doc = fitz.open(str(path))
    try:
        info["encrypted"] = doc.is_encrypted
        if doc.needs_pass:
            if not password or not doc.authenticate(password):
                info["needs_pass"] = True
                return info
        info["pages"] = doc.page_count
        for i, page in enumerate(doc):
            txt = page.get_text("text").strip()
            if len(txt) < 15 and (page.get_images(full=False) or page.get_drawings()):
                info["scanned_pages"].append(i)
    finally:
        doc.close()
    return info


def open_folder(path):
    try:
        if sys.platform.startswith("win"):
            os.startfile(str(path))
        elif sys.platform == "darwin":
            subprocess.Popen(["open", str(path)])
        else:
            subprocess.Popen(["xdg-open", str(path)])
    except Exception as e:
        messagebox.showerror(APP_NAME, f"Klasör açılamadı:\n{e}")


# --------------------------------------------------------------------------
#  Çeviri motorları
# --------------------------------------------------------------------------
def convert_layout(pdf, out, pages, password, progress_cb, cancel_ev):
    """pdf2docx ile düzeni koruyarak çevirir."""
    kwargs = {}
    if password:
        kwargs["password"] = password
    try:
        cv = Converter(str(pdf), **kwargs)
    except TypeError:  # eski pdf2docx sürümü şifre parametresini bilmez
        cv = Converter(str(pdf))
    try:
        if cancel_ev.is_set():
            raise CancelledError()
        progress_cb(0.05, "Sayfa düzeni çözümleniyor…")
        settings = dict(
            multi_processing=False,
            connected_border_tolerance=0.5,
            min_section_height=20.0,
            line_overlap_threshold=0.9,
            float_image_ignorable_gap=5.0,
            delete_end_line_hyphen=False,
        )
        if pages is None:
            cv.convert(str(out), **settings)
        else:
            cv.convert(str(out), pages=pages, **settings)
        progress_cb(1.0, "Tamamlandı")
    finally:
        cv.close()


def _hex_color(c):
    """PyMuPDF renk tamsayısı → RGBColor (siyah ise None)."""
    from docx.shared import RGBColor
    if not c:
        return None
    return RGBColor((c >> 16) & 255, (c >> 8) & 255, c & 255)


def _write_text_page(d, page):
    """Metin içeren sayfayı DÜZENLENEBİLİR olarak yazar:
    tablolar gerçek Word tablosu, metin satırları yazı tipi/boyut/kalın/italik/renk ile."""
    # 1) Tabloları bul (PyMuPDF 1.23+)
    tables, table_rects = [], []
    try:
        for t in page.find_tables().tables:
            data = t.extract()
            if data and len(data) >= 1 and max(len(r) for r in data) >= 2:
                tables.append((t.bbox[1], t.bbox, data))
                table_rects.append(fitz.Rect(t.bbox))
    except Exception:
        pass

    # 2) Metin bloklarını topla (tablo içindekiler hariç)
    items = []
    for b in page.get_text("dict", flags=fitz.TEXT_PRESERVE_WHITESPACE)["blocks"]:
        if b.get("type") != 0:
            continue
        r = fitz.Rect(b["bbox"])
        if any(r.intersects(tr) and (r & tr).get_area() > 0.5 * r.get_area() for tr in table_rects):
            continue
        items.append((b["bbox"][1], "text", b))
    for y, bbox, data in tables:
        items.append((y, "table", data))
    items.sort(key=lambda x: x[0])

    for _, kind, obj in items:
        if kind == "table":
            ncol = max(len(r) for r in obj)
            tbl = d.add_table(rows=len(obj), cols=ncol)
            tbl.style = "Table Grid"
            for i, row in enumerate(obj):
                for j in range(ncol):
                    val = row[j] if j < len(row) else ""
                    tbl.cell(i, j).text = (val or "").replace("\n", " ").strip()
            d.add_paragraph()
            continue
        # Metin bloğu → paragraf; satırlar birleştirilir, biçim span bazında korunur
        p = d.add_paragraph()
        p.paragraph_format.space_after = Pt(4)
        lines = obj["lines"]
        for li, line in enumerate(lines):
            spans = [s for s in line["spans"] if s["text"]]
            for s in spans:
                txt = s["text"].replace("\u00ad", "-").replace("\xa0", " ")
                run = p.add_run(txt)
                f = run.font
                f.size = Pt(max(6, round(s["size"] * 2) / 2))
                fname = s.get("font", "")
                base = fname.split("+")[-1].split("-")[0].split(",")[0]
                if base:
                    f.name = base
                flags = s.get("flags", 0)
                low = fname.lower()
                f.bold = bool(flags & 16) or "bold" in low or "black" in low
                f.italic = bool(flags & 2) or "italic" in low or "oblique" in low
                col = _hex_color(s.get("color", 0))
                if col is not None:
                    f.color.rgb = col
            if li < len(lines) - 1:
                last = p.runs[-1].text if p.runs else ""
                if last.endswith("-"):
                    p.runs[-1].text = last[:-1]      # satır sonu tiresi
                elif not last.endswith(" "):
                    p.add_run(" ")


def _cluster(vals, tol):
    """Yakın koordinatları tek çizgide birleştirir."""
    out = []
    for v in sorted(vals):
        if out and v - out[-1][-1] <= tol:
            out[-1].append(v)
        else:
            out.append([v])
    return [int(sum(g) / len(g)) for g in out]


def _find_scan_tables(gray):
    """Taranmış görüntüde çerçeveli tabloları bulur.
    Dönüş: (çizgisiz_görüntü, [(x0,y0,x1,y1, satır_y_listesi, sütun_x_listesi), ...])"""
    try:
        import cv2
        import numpy as np
    except Exception:
        return gray, []
    arr = np.array(gray)
    bw = cv2.adaptiveThreshold(255 - arr, 255, cv2.ADAPTIVE_THRESH_MEAN_C,
                               cv2.THRESH_BINARY, 15, -2)
    h, w = bw.shape
    hk = cv2.getStructuringElement(cv2.MORPH_RECT, (max(20, w // 35), 1))
    vk = cv2.getStructuringElement(cv2.MORPH_RECT, (1, max(20, h // 50)))
    hor = cv2.dilate(cv2.erode(bw, hk), hk)
    ver = cv2.dilate(cv2.erode(bw, vk), vk)
    grid = cv2.add(hor, ver)
    # Çizgileri sil → OCR daha temiz okur
    clean = arr.copy()
    clean[cv2.dilate(grid, np.ones((3, 3), np.uint8)) > 0] = 255

    tables = []
    contours, _ = cv2.findContours(grid, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    for c in contours:
        x, y, cw, ch = cv2.boundingRect(c)
        if cw < w * 0.15 or ch < h * 0.02:
            continue
        sub_h = hor[y:y + ch, x:x + cw]
        sub_v = ver[y:y + ch, x:x + cw]
        rows = _cluster([i for i in range(ch) if sub_h[i].sum() > 0.5 * cw * 255], 6)
        cols = _cluster([j for j in range(cw) if sub_v[:, j].sum() > 0.5 * ch * 255], 6)
        if len(rows) >= 2 and len(cols) >= 2 and (len(rows) - 1) * (len(cols) - 1) >= 2:
            tables.append((x, y, x + cw, y + ch, [y + r for r in rows], [x + k for k in cols]))
    return Image.fromarray(clean), tables


def _ocr_paragraphs(img, lang):
    """Görüntüden paragrafları (metin, ortalama yükseklik, üst y) olarak çıkarır."""
    data = pytesseract.image_to_data(img, lang=lang, config="--psm 3",
                                     output_type=pytesseract.Output.DICT)
    paras, order = {}, []
    for i, word in enumerate(data["text"]):
        if not word or not word.strip() or float(data["conf"][i]) < 0:
            continue
        key = (data["block_num"][i], data["par_num"][i])
        if key not in paras:
            paras[key] = {"lines": {}, "h": [], "y": data["top"][i]}
            order.append(key)
        paras[key]["lines"].setdefault(data["line_num"][i], []).append(word)
        paras[key]["h"].append(data["height"][i])
        paras[key]["y"] = min(paras[key]["y"], data["top"][i])
    result = []
    for key in order:
        par = paras[key]
        text = ""
        for ln in sorted(par["lines"]):
            line = " ".join(par["lines"][ln])
            if text.endswith("-"):
                text = text[:-1] + line
            else:
                text = (text + " " + line).strip()
        if text:
            result.append((text, sum(par["h"]) / len(par["h"]), par["y"]))
    return result


def _write_ocr_page(d, page, lang, dpi):
    """Taranmış sayfayı OCR ile DÜZENLENEBİLİR metne çevirir (resim eklenmez).
    Çerçeveli tablolar algılanır ve gerçek Word tablosuna dönüştürülür."""
    zoom = dpi / 72.0
    pix = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom), alpha=False)
    img = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
    gray = img.convert("L")
    clean, tables = _find_scan_tables(gray)

    # Tablo dışındaki metin: tablo bölgelerini beyazla, sonra OCR
    text_img = clean.copy()
    if tables:
        from PIL import ImageDraw
        dr = ImageDraw.Draw(text_img)
        for (x0, y0, x1, y1, _, _) in tables:
            dr.rectangle([x0 - 4, y0 - 4, x1 + 4, y1 + 4], fill=255)
    paras = _ocr_paragraphs(text_img, lang)

    items = [(y, "p", (t, hh)) for (t, hh, y) in paras]
    for tb in tables:
        items.append((tb[1], "t", tb))
    items.sort(key=lambda x: x[0])

    heights = [hh for (_, hh, _) in paras] or [1]
    body_h = sorted(heights)[len(heights) // 2]
    for _, kind, obj in items:
        if kind == "p":
            text, hh = obj
            p = d.add_paragraph()
            run = p.add_run(text)
            size = 11 * hh / body_h if body_h else 11
            run.font.size = Pt(min(28, max(8, round(size))))
            if size >= 14:
                run.font.bold = True       # büyük yazılar = başlık
            continue
        x0, y0, x1, y1, rows, cols = obj
        tbl = d.add_table(rows=len(rows) - 1, cols=len(cols) - 1)
        tbl.style = "Table Grid"
        for i in range(len(rows) - 1):
            for j in range(len(cols) - 1):
                box = (cols[j] + 3, rows[i] + 3, cols[j + 1] - 3, rows[i + 1] - 3)
                if box[2] - box[0] < 8 or box[3] - box[1] < 8:
                    continue
                cell = clean.crop(box)
                # Kenar boşluğu ekle: Tesseract kenara yapışık yazıyı kötü okur
                pad = Image.new("L", (cell.width + 40, cell.height + 40), 255)
                pad.paste(cell, (20, 20))
                txt = pytesseract.image_to_string(pad, lang=lang, config="--psm 6").strip()
                tbl.cell(i, j).text = " ".join(txt.split())
        d.add_paragraph()


def convert_editable(pdf, out, pages, password, progress_cb, cancel_ev, dpi=300):
    """TAM DÜZENLENEBİLİR mod: metin sayfaları doğrudan metin+tablo olarak,
    taranmış sayfalar OCR ile yazıya çevrilir. Çıktıda resim olarak metin kalmaz."""
    src = fitz.open(str(pdf))
    try:
        if src.needs_pass and not src.authenticate(password or ""):
            raise RuntimeError("PDF şifresi yanlış.")
        page_list = pages if pages is not None else list(range(src.page_count))
        lang = ocr_languages() if TESSERACT_PATH else None
        d = docx.Document()
        st = d.styles["Normal"]
        st.font.name = "Calibri"
        st.font.size = Pt(11)
        # Sayfa boyutunu PDF'e eşitle
        first = src[page_list[0]].rect
        from docx.shared import Emu
        sec = d.sections[0]
        sec.page_width = Emu(int(first.width * 12700))
        sec.page_height = Emu(int(first.height * 12700))
        total = len(page_list)
        no_ocr_pages = []
        for n, pno in enumerate(page_list):
            if cancel_ev.is_set():
                raise CancelledError()
            page = src[pno]
            has_text = len(page.get_text("text").strip()) >= 15
            if has_text:
                progress_cb(n / total, f"Sayfa {pno + 1} ({n + 1}/{total}) metin çıkarılıyor")
                _write_text_page(d, page)
            elif lang:
                progress_cb(n / total, f"OCR: sayfa {pno + 1} ({n + 1}/{total}) – dil: {lang}")
                _write_ocr_page(d, page, lang, dpi)
            else:
                no_ocr_pages.append(pno + 1)
                d.add_paragraph(f"[Sayfa {pno + 1}: taranmış sayfa – OCR kurulu olmadığı için "
                                "metin çıkarılamadı]")
            if n < total - 1:
                d.add_page_break()
        d.save(str(out))
        progress_cb(1.0, "Tamamlandı")
        return no_ocr_pages
    finally:
        src.close()


def fix_docx(path):
    """pdf2docx çıktısındaki görünmez 'yumuşak tire' (U+00AD) karakterlerini normal
    tireye çevirir; aksi halde PDF'te görünen tireler Word'de kaybolur."""
    if not HAS_DOCX:
        return
    d = docx.Document(str(path))
    changed = False

    def walk(paragraphs):
        nonlocal changed
        for par in paragraphs:
            for r in par.runs:
                if "\u00ad" in r.text:
                    r.text = r.text.replace("\u00ad", "-")
                    changed = True

    walk(d.paragraphs)
    for t in d.tables:
        for row in t.rows:
            for c in row.cells:
                walk(c.paragraphs)
    if changed:
        d.save(str(path))


def verify_docx(path):
    """Çıktının gerçekten açılabilir bir Word dosyası olduğunu doğrular."""
    if not path.exists() or path.stat().st_size == 0:
        raise RuntimeError("Çıktı dosyası oluşmadı veya boş.")
    if HAS_DOCX:
        d = docx.Document(str(path))
        n_par = sum(1 for p in d.paragraphs if p.text.strip())
        n_tab = len(d.tables)
        return n_par, n_tab
    return None, None


# --------------------------------------------------------------------------
#  Arayüz
# --------------------------------------------------------------------------
BaseTk = TkinterDnD.Tk if HAS_DND else tk.Tk


class App(BaseTk):
    def __init__(self):
        super().__init__()
        self.title(f"{APP_NAME}  v{APP_VERSION}")
        self.geometry("900x640")
        self.minsize(760, 520)

        self.files = []           # Path listesi
        self.passwords = {}       # Path -> şifre
        self.msgq = queue.Queue()
        self.cancel_ev = threading.Event()
        self.worker = None

        self.out_mode = tk.StringVar(value="same")      # same | custom
        self.out_dir = tk.StringVar(value="")
        self.engine = tk.StringVar(value="auto")        # auto | layout | ocr
        self.page_range = tk.StringVar(value="")
        self.overwrite = tk.BooleanVar(value=False)
        self.open_after = tk.BooleanVar(value=True)

        self._build_ui()
        self._check_deps()
        self.after(100, self._poll_queue)
        self.protocol("WM_DELETE_WINDOW", self._on_close)

    # ---------- arayüz kurulumu ----------
    def _build_ui(self):
        style = ttk.Style(self)
        try:
            style.theme_use("vista" if sys.platform.startswith("win") else "clam")
        except tk.TclError:
            pass
        style.configure("Big.TButton", font=("Segoe UI", 11, "bold"), padding=8)
        style.configure("Title.TLabel", font=("Segoe UI", 15, "bold"))

        top = ttk.Frame(self, padding=(12, 10))
        top.pack(fill="x")
        ttk.Label(top, text="PDF → Word Çevirici", style="Title.TLabel").pack(side="left")
        ttk.Label(top, text="  PDF dosyalarını düzenlenebilir Word (.docx) belgesine çevirir",
                  foreground="#666").pack(side="left")

        # Dosya listesi
        lf = ttk.LabelFrame(self, text=" Çevrilecek PDF dosyaları ", padding=8)
        lf.pack(fill="both", expand=True, padx=12)

        btns = ttk.Frame(lf)
        btns.pack(fill="x", pady=(0, 6))
        ttk.Button(btns, text="➕ PDF Ekle", command=self.add_files).pack(side="left")
        ttk.Button(btns, text="📁 Klasör Ekle", command=self.add_folder).pack(side="left", padx=6)
        ttk.Button(btns, text="✖ Seçileni Kaldır", command=self.remove_selected).pack(side="left")
        ttk.Button(btns, text="🗑 Listeyi Temizle", command=self.clear_list).pack(side="left", padx=6)
        hint = "Dosyaları buraya sürükleyip bırakabilirsiniz" if HAS_DND else ""
        ttk.Label(btns, text=hint, foreground="#888").pack(side="right")

        cols = ("ad", "sayfa", "tur", "durum")
        self.tree = ttk.Treeview(lf, columns=cols, show="headings", height=9, selectmode="extended")
        for c, t, w, a in [("ad", "Dosya", 380, "w"), ("sayfa", "Sayfa", 60, "center"),
                           ("tur", "Tür", 140, "center"), ("durum", "Durum", 220, "w")]:
            self.tree.heading(c, text=t)
            self.tree.column(c, width=w, anchor=a)
        sb = ttk.Scrollbar(lf, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=sb.set)
        self.tree.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        self.tree.tag_configure("ok", foreground="#1a7f37")
        self.tree.tag_configure("err", foreground="#c62828")
        self.tree.tag_configure("run", foreground="#1565c0")

        if HAS_DND:
            self.tree.drop_target_register(DND_FILES)
            self.tree.dnd_bind("<<Drop>>", self._on_drop)

        # Ayarlar
        opt = ttk.LabelFrame(self, text=" Ayarlar ", padding=8)
        opt.pack(fill="x", padx=12, pady=8)

        r1 = ttk.Frame(opt); r1.pack(fill="x")
        ttk.Label(r1, text="Kayıt yeri:", width=13).pack(side="left")
        ttk.Radiobutton(r1, text="PDF ile aynı klasör", variable=self.out_mode,
                        value="same", command=self._toggle_out).pack(side="left")
        ttk.Radiobutton(r1, text="Şu klasör:", variable=self.out_mode,
                        value="custom", command=self._toggle_out).pack(side="left", padx=(10, 2))
        self.out_entry = ttk.Entry(r1, textvariable=self.out_dir, width=40, state="disabled")
        self.out_entry.pack(side="left", fill="x", expand=True)
        self.out_btn = ttk.Button(r1, text="Seç…", command=self.pick_out, state="disabled")
        self.out_btn.pack(side="left", padx=4)

        r2 = ttk.Frame(opt); r2.pack(fill="x", pady=(6, 0))
        ttk.Label(r2, text="Çeviri modu:", width=13).pack(side="left")
        ttk.Radiobutton(r2, text="Otomatik (önerilen)", variable=self.engine, value="auto").pack(side="left")
        ttk.Radiobutton(r2, text="Düzeni koru", variable=self.engine, value="layout").pack(side="left", padx=10)
        self.ocr_rb = ttk.Radiobutton(r2, text="Tam düzenlenebilir (metin + OCR)",
                                      variable=self.engine, value="ocr")
        self.ocr_rb.pack(side="left")

        r3 = ttk.Frame(opt); r3.pack(fill="x", pady=(6, 0))
        ttk.Label(r3, text="Sayfalar:", width=13).pack(side="left")
        ttk.Entry(r3, textvariable=self.page_range, width=22).pack(side="left")
        ttk.Label(r3, text="boş = tümü   örn: 1-5, 8, 10-12", foreground="#888").pack(side="left", padx=6)
        ttk.Checkbutton(r3, text="Aynı adlı dosyanın üzerine yaz", variable=self.overwrite).pack(side="right")
        ttk.Checkbutton(r3, text="Bitince klasörü aç", variable=self.open_after).pack(side="right", padx=10)

        # Başlat + ilerleme
        run = ttk.Frame(self, padding=(12, 0))
        run.pack(fill="x")
        self.start_btn = ttk.Button(run, text="▶  WORD'E ÇEVİR", style="Big.TButton", command=self.start)
        self.start_btn.pack(side="left")
        self.cancel_btn = ttk.Button(run, text="Durdur", command=self.cancel, state="disabled")
        self.cancel_btn.pack(side="left", padx=8)
        pf = ttk.Frame(run); pf.pack(side="left", fill="x", expand=True, padx=(8, 0))
        self.status = ttk.Label(pf, text="Hazır.")
        self.status.pack(anchor="w")
        self.pbar_file = ttk.Progressbar(pf, maximum=100)
        self.pbar_file.pack(fill="x")
        self.pbar_all = ttk.Progressbar(pf, maximum=100)
        self.pbar_all.pack(fill="x", pady=(3, 0))

        # Kayıt
        lg = ttk.LabelFrame(self, text=" İşlem kaydı ", padding=4)
        lg.pack(fill="both", padx=12, pady=8)
        self.logbox = tk.Text(lg, height=7, wrap="word", font=("Consolas", 9),
                              state="disabled", bg="#fafafa")
        self.logbox.pack(fill="both", expand=True)
        self.logbox.tag_configure("err", foreground="#c62828")
        self.logbox.tag_configure("ok", foreground="#1a7f37")
        self.logbox.tag_configure("warn", foreground="#b26a00")

    def _check_deps(self):
        missing = []
        if not HAS_PDF2DOCX:
            missing.append("pdf2docx")
        if not HAS_FITZ:
            missing.append("pymupdf")
        if not HAS_DOCX:
            missing.append("python-docx")
        if missing:
            self.start_btn.config(state="disabled")
            msg = ("Gerekli kütüphaneler eksik: " + ", ".join(missing) +
                   "\n\nKURULUM.bat dosyasını çalıştırın veya komut satırına yazın:\n"
                   "pip install pdf2docx pymupdf python-docx")
            self.write_log(msg, "err")
            self.after(300, lambda: messagebox.showerror(APP_NAME, msg))
            return
        self.write_log(f"{APP_NAME} v{APP_VERSION} hazır.", "ok")
        if TESSERACT_PATH:
            self.write_log(f"OCR etkin (Tesseract: {TESSERACT_PATH}, dil: {ocr_languages()}).", "ok")
        else:
            self.write_log("OCR kapalı: Tesseract-OCR bulunamadı. Taranmış (resim) PDF'lerde "
                           "metin çıkmaz; OCR için KURULUM.bat'taki adımı izleyin.", "warn")

    # ---------- dosya işlemleri ----------
    def _add_paths(self, paths):
        added = 0
        for p in paths:
            p = Path(p)
            if p.is_dir():
                self._add_paths(sorted(p.rglob("*.pdf")) + sorted(p.rglob("*.PDF")))
                continue
            if p.suffix.lower() != ".pdf" or not p.is_file():
                continue
            p = p.resolve()
            if p in self.files:
                continue
            self.files.append(p)
            pages, kind = "?", "PDF"
            try:
                info = analyze_pdf(p)
                if info["needs_pass"]:
                    kind = "🔒 Şifreli"
                else:
                    pages = info["pages"]
                    sc = len(info["scanned_pages"])
                    if sc == 0:
                        kind = "Metin PDF"
                    elif sc >= pages:
                        kind = "Taranmış (OCR)"
                    else:
                        kind = f"Karışık ({sc} resim sayfa)"
            except Exception as e:
                kind = "⚠ Okunamadı"
                self.write_log(f"{p.name}: dosya incelenemedi ({e})", "warn")
            self.tree.insert("", "end", iid=str(p), values=(p.name, pages, kind, "Bekliyor"))
            added += 1
        return added

    def add_files(self):
        paths = filedialog.askopenfilenames(title="PDF seç", filetypes=[("PDF dosyaları", "*.pdf")])
        if paths:
            n = self._add_paths(paths)
            self.write_log(f"{n} dosya eklendi.")

    def add_folder(self):
        d = filedialog.askdirectory(title="PDF klasörü seç")
        if d:
            n = self._add_paths([d])
            self.write_log(f"Klasörden {n} PDF eklendi.")

    def _on_drop(self, event):
        paths = self.tk.splitlist(event.data)
        n = self._add_paths(paths)
        self.write_log(f"Sürükle-bırak: {n} PDF eklendi.")

    def remove_selected(self):
        for iid in self.tree.selection():
            self.tree.delete(iid)
            self.files = [f for f in self.files if str(f) != iid]

    def clear_list(self):
        if self.worker and self.worker.is_alive():
            return
        self.tree.delete(*self.tree.get_children())
        self.files.clear()
        self.passwords.clear()

    def _toggle_out(self):
        st = "normal" if self.out_mode.get() == "custom" else "disabled"
        self.out_entry.config(state=st)
        self.out_btn.config(state=st)

    def pick_out(self):
        d = filedialog.askdirectory(title="Word dosyalarının kaydedileceği klasör")
        if d:
            self.out_dir.set(d)

    # ---------- kayıt ----------
    def write_log(self, text, tag=None):
        self.logbox.config(state="normal")
        self.logbox.insert("end", time.strftime("[%H:%M:%S] ") + text + "\n", tag)
        self.logbox.see("end")
        self.logbox.config(state="disabled")
        (log.error if tag == "err" else log.info)(text)

    # ---------- çeviri ----------
    def start(self):
        if not self.files:
            messagebox.showinfo(APP_NAME, "Önce en az bir PDF ekleyin.")
            return
        if self.out_mode.get() == "custom":
            od = self.out_dir.get().strip()
            if not od:
                messagebox.showwarning(APP_NAME, "Kayıt klasörünü seçin.")
                return
            try:
                Path(od).mkdir(parents=True, exist_ok=True)
            except Exception as e:
                messagebox.showerror(APP_NAME, f"Klasör oluşturulamadı:\n{e}")
                return
        # Sayfa aralığı söz dizimini önceden kontrol et
        try:
            parse_page_range(self.page_range.get(), 10 ** 6)
        except ValueError as e:
            messagebox.showerror(APP_NAME, str(e))
            return

        # Şifreli dosyalar için şifreleri en başta sor
        for f in self.files:
            try:
                info = analyze_pdf(f, self.passwords.get(f))
            except Exception:
                continue
            while info["needs_pass"]:
                pw = simpledialog.askstring(APP_NAME, f"'{f.name}' şifreli.\nŞifreyi girin "
                                            "(atlamak için İptal):", show="•", parent=self)
                if pw is None:
                    break
                info = analyze_pdf(f, pw)
                if info["needs_pass"]:
                    messagebox.showerror(APP_NAME, "Şifre yanlış, tekrar deneyin.")
                else:
                    self.passwords[f] = pw

        self.cancel_ev.clear()
        self.start_btn.config(state="disabled")
        self.cancel_btn.config(state="normal")
        jobs = list(self.files)
        opts = dict(engine=self.engine.get(), pages=self.page_range.get(),
                    out_mode=self.out_mode.get(), out_dir=self.out_dir.get().strip(),
                    overwrite=self.overwrite.get())
        self.worker = threading.Thread(target=self._run, args=(jobs, opts), daemon=True)
        self.worker.start()

    def cancel(self):
        self.cancel_ev.set()
        self.cancel_btn.config(state="disabled")
        self.write_log("Durduruluyor… (mevcut sayfa bitince duracak)", "warn")

    def _run(self, jobs, opts):
        q = self.msgq
        ok = fail = skipped = 0
        last_dir = None
        t0 = time.time()
        for idx, pdf in enumerate(jobs):
            if self.cancel_ev.is_set():
                q.put(("row", str(pdf), "Atlandı (durduruldu)", "err"))
                skipped += 1
                continue
            iid = str(pdf)
            q.put(("row", iid, "Çevriliyor…", "run"))
            q.put(("all", idx / len(jobs) * 100))

            def prog(frac, msg, _i=idx, _p=pdf):
                q.put(("file", frac * 100, f"[{_i + 1}/{len(jobs)}] {_p.name}: {msg}"))

            tmp_out = None
            try:
                if not pdf.exists():
                    raise FileNotFoundError("Dosya bulunamadı (taşınmış veya silinmiş olabilir).")
                password = self.passwords.get(pdf)
                info = analyze_pdf(pdf, password)
                if info["needs_pass"]:
                    raise RuntimeError("Şifreli PDF – şifre girilmediği için atlandı.")
                pages = parse_page_range(opts["pages"], info["pages"])

                out_dir = pdf.parent if opts["out_mode"] == "same" else Path(opts["out_dir"])
                target = out_dir / (pdf.stem + ".docx")
                if target.exists() and opts["overwrite"]:
                    if is_file_locked(target):
                        raise RuntimeError(f"'{target.name}' Word'de açık. Kapatıp tekrar deneyin.")
                elif target.exists():
                    target = unique_path(target)

                # Önce geçici dosyaya yaz, başarılıysa yerine taşı (yarım dosya kalmaz)
                tmp_out = target.with_name(f"~cevir_{os.getpid()}_{target.name}")

                sel = set(pages) if pages is not None else set(range(info["pages"]))
                scanned_sel = [p for p in info["scanned_pages"] if p in sel]
                engine = opts["engine"]
                if engine == "auto":
                    # Taranmış sayfa varsa resim olarak aktarma; düzenlenebilir metne çevir
                    engine = "ocr" if scanned_sel else "layout"
                if engine == "ocr" and scanned_sel and not TESSERACT_PATH:
                    q.put(("log", f"{pdf.name}: {len(scanned_sel)} taranmış sayfa var ama OCR "
                                  "kurulu değil; bu sayfalarda metin çıkmaz.", "warn"))
                names = {"ocr": "tam düzenlenebilir (metin + OCR)", "layout": "düzen korumalı"}
                q.put(("log", f"{pdf.name}: {names[engine]} çeviri başladı ({len(sel)} sayfa).", None))

                if engine == "ocr":
                    miss = convert_editable(pdf, tmp_out, pages, password, prog, self.cancel_ev)
                    if miss:
                        q.put(("log", f"{pdf.name}: OCR yapılamayan sayfalar: {miss}", "warn"))
                else:
                    convert_layout(pdf, tmp_out, pages, password, prog, self.cancel_ev)
                    fix_docx(tmp_out)

                n_par, n_tab = verify_docx(tmp_out)
                if target.exists():
                    target.unlink()
                tmp_out.replace(target)
                tmp_out = None
                extra = f" – {n_par} paragraf, {n_tab} tablo" if n_par is not None else ""
                q.put(("row", iid, f"✔ {target.name}", "ok"))
                q.put(("log", f"✔ {pdf.name} → {target}{extra}", "ok"))
                ok += 1
                last_dir = target.parent
            except CancelledError:
                q.put(("row", iid, "Durduruldu", "err"))
                skipped += 1
            except Exception as e:
                fail += 1
                msg = str(e) or e.__class__.__name__
                q.put(("row", iid, f"✖ Hata: {msg[:60]}", "err"))
                q.put(("log", f"✖ {pdf.name}: {msg}", "err"))
                log.error("%s\n%s", pdf, traceback.format_exc())
            finally:
                if tmp_out is not None and tmp_out.exists():
                    try:
                        tmp_out.unlink()
                    except Exception:
                        pass
                q.put(("file", 0, ""))
        q.put(("all", 100))
        q.put(("done", ok, fail, skipped, time.time() - t0, last_dir))

    def _poll_queue(self):
        try:
            while True:
                m = self.msgq.get_nowait()
                kind = m[0]
                if kind == "row":
                    _, iid, text, tag = m
                    if self.tree.exists(iid):
                        vals = list(self.tree.item(iid, "values"))
                        vals[3] = text
                        self.tree.item(iid, values=vals, tags=(tag,))
                        self.tree.see(iid)
                elif kind == "file":
                    self.pbar_file["value"] = m[1]
                    if m[2]:
                        self.status.config(text=m[2])
                elif kind == "all":
                    self.pbar_all["value"] = m[1]
                elif kind == "log":
                    self.write_log(m[1], m[2])
                elif kind == "done":
                    _, ok, fail, skipped, secs, last_dir = m
                    self.start_btn.config(state="normal")
                    self.cancel_btn.config(state="disabled")
                    summary = (f"Bitti: {ok} başarılı, {fail} hatalı"
                               + (f", {skipped} atlandı" if skipped else "")
                               + f"  ({secs:.1f} sn)")
                    self.status.config(text=summary)
                    self.write_log(summary, "ok" if fail == 0 else "warn")
                    if fail:
                        messagebox.showwarning(APP_NAME, summary +
                                               f"\n\nAyrıntılar kayıt penceresinde ve:\n{LOG_PATH}")
                    elif ok:
                        if self.open_after.get() and last_dir:
                            open_folder(last_dir)
        except queue.Empty:
            pass
        self.after(100, self._poll_queue)

    def _on_close(self):
        if self.worker and self.worker.is_alive():
            if not messagebox.askyesno(APP_NAME, "Çeviri sürüyor. Yine de çıkılsın mı?"):
                return
            self.cancel_ev.set()
        self.destroy()


def main():
    # Windows'ta yüksek çözünürlüklü ekranlarda bulanık görünmeyi engelle
    if sys.platform.startswith("win"):
        try:
            import ctypes
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            pass
    # Komut satırından da kullanılabilir:  python PDF_Word_Cevirici.py dosya.pdf ...
    app = App()
    if len(sys.argv) > 1:
        app._add_paths(sys.argv[1:])
    app.mainloop()


if __name__ == "__main__":
    main()
