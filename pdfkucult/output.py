"""İşlenmiş kağıtları sayfalara dizip küçük PDF yazma; genel PDF küçültme.

Yazma her zaman önce geçici dosyaya yapılır, sonra açılıp doğrulanır,
en son asıl ada taşınır. Böylece yarım/bozuk dosya asla bırakılmaz.
"""
from __future__ import annotations

import io
import math
import os
import shutil
import tempfile
from dataclasses import dataclass, field

import numpy as np
import pymupdf
from PIL import Image, ImageDraw, ImageFont

from .imaging import ensure_bgr

PAGE_LONG_PX = 1568       # Claude'un görüntü sınırı: daha büyüğü zaten küçültülür
PAGE_LONG_PT = 842        # A4 uzun kenarı (pt)
MAX_FILE_BYTES = 28 * 1024 * 1024   # Claude yükleme sınırı 30 MB, pay bırak
MAX_PAGES_PER_FILE = 100            # Claude PDF'lerde ~100 sayfayı görsel olarak okur

GRIDS = {1: (1, 1), 2: (1, 2), 4: (2, 2), 6: (2, 3), 8: (2, 4)}


class OutputError(Exception):
    pass


def _font(size: int) -> ImageFont.ImageFont:
    here = os.path.dirname(os.path.abspath(__file__))
    for f in (os.path.join(here, "assets", "DejaVuSans-Bold.ttf"),
              r"C:\Windows\Fonts\segoeuib.ttf", r"C:\Windows\Fonts\arialbd.ttf",
              "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"):
        try:
            if os.path.exists(f):
                return ImageFont.truetype(f, size)
        except Exception:
            pass
    return ImageFont.load_default()


def _to_pil(img: np.ndarray, gray: bool) -> Image.Image:
    if img.ndim == 2:
        im = Image.fromarray(img, "L")
        return im if gray else im.convert("RGB")
    rgb = np.ascontiguousarray(ensure_bgr(img)[:, :, ::-1])
    im = Image.fromarray(rgb, "RGB")
    return im.convert("L") if gray else im


@dataclass
class PageImage:
    jpeg: bytes
    width: int
    height: int


def compose_pages(sheets: list[np.ndarray], labels: list[str], per_page: int = 4,
                  gray: bool = True, quality: int = 75, show_labels: bool = True,
                  page_long_px: int = PAGE_LONG_PX, progress=None) -> list[PageImage]:
    """Kağıtları sayfa başına per_page olacak şekilde dizip her sayfayı JPEG'e çevir."""
    if per_page not in GRIDS:
        raise OutputError(f"Geçersiz sayfa başına kağıt: {per_page}")
    cols, rows = GRIDS[per_page]
    pages = []
    total = math.ceil(len(sheets) / per_page)
    for p in range(total):
        grp = list(range(p * per_page, min(len(sheets), (p + 1) * per_page)))
        ims = [sheets[i] for i in grp]
        # hücre en-boyu: bu sayfadaki kağıtların en "uzun" olanına göre
        asp = max(im.shape[0] / im.shape[1] for im in ims)
        used_rows = math.ceil(len(ims) / cols)
        # önce taslak boyutta (1000 px hücre genişliği) kur, sonra ölçekle
        cw = 1000
        gap = 18
        lab_h = 34 if show_labels else 0
        ch = int(cw * asp)
        W = cols * cw + (cols + 1) * gap
        H = used_rows * (ch + lab_h) + (used_rows + 1) * gap
        s = min(1.0, page_long_px / max(W, H))
        W2, H2 = max(1, round(W * s)), max(1, round(H * s))
        canvas = Image.new("L" if gray else "RGB", (W2, H2), 255 if gray else (255, 255, 255))
        draw = ImageDraw.Draw(canvas)
        font = _font(max(11, round(22 * s)))
        for k, i in enumerate(grp):
            r, c = divmod(k, cols)
            x = round((gap + c * (cw + gap)) * s)
            y = round((gap + r * (ch + lab_h + gap)) * s)
            if show_labels:
                draw.text((x, y), f"{i + 1}. {labels[i]}"[:80], fill=0 if gray else (190, 40, 20), font=font)
            im = _to_pil(sheets[i], gray)
            bw, bh = round(cw * s), round(ch * s)
            fit = min(bw / im.width, bh / im.height)
            tw, th = max(1, round(im.width * fit)), max(1, round(im.height * fit))
            im = im.resize((tw, th), Image.LANCZOS)
            yy = y + round(lab_h * s)
            canvas.paste(im, (x, yy))
            draw.rectangle([x - 1, yy - 1, x + tw, yy + th], outline=150 if gray else (150, 150, 150))
        buf = io.BytesIO()
        canvas.save(buf, "JPEG", quality=int(quality), optimize=True)
        pages.append(PageImage(buf.getvalue(), W2, H2))
        if progress:
            progress(p + 1, total)
    return pages


def _unique(path: str) -> str:
    if not os.path.exists(path):
        return path
    base, ext = os.path.splitext(path)
    n = 2
    while os.path.exists(f"{base} ({n}){ext}"):
        n += 1
    return f"{base} ({n}){ext}"


def _verify_pdf(path: str, expect_pages: int) -> None:
    doc = pymupdf.open(path)
    try:
        if doc.page_count != expect_pages:
            raise OutputError(f"Doğrulama hatası: {doc.page_count} sayfa var, {expect_pages} bekleniyordu")
        for i in {0, doc.page_count - 1}:
            doc[i].get_pixmap(matrix=pymupdf.Matrix(0.1, 0.1))
    finally:
        doc.close()


def _atomic_save(doc: pymupdf.Document, final_path: str, expect_pages: int, **save_kw) -> None:
    folder = os.path.dirname(os.path.abspath(final_path)) or "."
    try:
        os.makedirs(folder, exist_ok=True)
    except OSError as e:
        raise OutputError(f"Kayıt klasörü oluşturulamadı: {folder}") from e
    fd, tmp = tempfile.mkstemp(suffix=".pdf", prefix=".pdfk_", dir=folder)
    os.close(fd)
    try:
        doc.save(tmp, **save_kw)
        _verify_pdf(tmp, expect_pages)
        try:
            os.replace(tmp, final_path)
        except PermissionError as e:
            raise OutputError(f"Dosya başka bir programda açık olabilir, kaydedilemedi: {os.path.basename(final_path)}") from e
    finally:
        if os.path.exists(tmp):
            try:
                os.remove(tmp)
            except OSError:
                pass


def write_image_pdf(pages: list[PageImage], out_path: str, title: str = "",
                    max_bytes: int = MAX_FILE_BYTES, max_pages: int = MAX_PAGES_PER_FILE,
                    overwrite: bool = False) -> list[str]:
    """Sayfa JPEG'lerini PDF'e yaz. Gerekirse birden çok dosyaya böler. Yazılan yolları döner."""
    if not pages:
        raise OutputError("Yazılacak sayfa yok")
    # dosyalara böl
    chunks, cur, cur_bytes = [], [], 0
    for pg in pages:
        sz = len(pg.jpeg) + 400
        if cur and (len(cur) >= max_pages or cur_bytes + sz > max_bytes):
            chunks.append(cur)
            cur, cur_bytes = [], 0
        cur.append(pg)
        cur_bytes += sz
    chunks.append(cur)
    base, ext = os.path.splitext(out_path)
    ext = ext or ".pdf"
    written = []
    for ci, chunk in enumerate(chunks):
        path = f"{base}{ext}" if len(chunks) == 1 else f"{base}_{ci + 1}{ext}"
        if not overwrite:
            path = _unique(path)
        doc = pymupdf.open()
        try:
            for pg in chunk:
                if pg.width >= pg.height:
                    pw, ph = PAGE_LONG_PT, PAGE_LONG_PT * pg.height / pg.width
                else:
                    pw, ph = PAGE_LONG_PT * pg.width / pg.height, PAGE_LONG_PT
                page = doc.new_page(width=pw, height=ph)
                page.insert_image(page.rect, stream=pg.jpeg)
            doc.set_metadata({"title": title or os.path.basename(path), "creator": "PDF Küçültücü",
                              "producer": "PDF Küçültücü"})
            _atomic_save(doc, path, len(chunk), garbage=3, deflate=True)
        finally:
            doc.close()
        written.append(path)
    return written


# ------------------------------------------------------------------ genel küçültme

LEVELS = {
    "hafif": dict(dpi=150, quality=80, max_px=2600),
    "orta": dict(dpi=110, quality=70, max_px=2000),
    "guclu": dict(dpi=80, quality=55, max_px=1500),
}


def _cap_image_pixels(doc: pymupdf.Document, max_px: int, quality: int, gray: bool) -> int:
    """Telefon fotoğrafı gibi çok büyük resimleri piksel olarak küçült (sayfa ölçüsü ne olursa olsun).
    Şeffaflık maskeli resimlere dokunulmaz. Değiştirilen resim sayısını döner."""
    done, changed = set(), 0
    for page in doc:
        for info in page.get_images(full=True):
            xref, smask, w, h = info[0], info[1], info[2], info[3]
            if xref in done or smask or max(w, h) <= max_px:
                continue
            done.add(xref)
            try:
                pix = pymupdf.Pixmap(doc, xref)
                if pix.alpha:
                    continue
                if pix.n not in (1, 3) or (pix.colorspace and pix.colorspace.n not in (1, 3)):
                    pix = pymupdf.Pixmap(pymupdf.csRGB, pix)
                mode = "L" if pix.n == 1 else "RGB"
                im = Image.frombytes(mode, (pix.width, pix.height), pix.samples)
                if gray and mode == "RGB":
                    im = im.convert("L")
                sc = max_px / max(im.width, im.height)
                im = im.resize((max(1, round(im.width * sc)), max(1, round(im.height * sc))), Image.LANCZOS)
                buf = io.BytesIO()
                im.save(buf, "JPEG", quality=int(quality), optimize=True)
                page.replace_image(xref, stream=buf.getvalue())
                changed += 1
            except Exception:
                continue
    return changed


@dataclass
class CompressResult:
    src: str
    out: str
    before: int
    after: int
    pages: int
    kept_original: bool = False
    notes: list = field(default_factory=list)


def compress_pdf(src: str, out_path: str, level: str = "orta", gray: bool = False,
                 overwrite: bool = False) -> CompressResult:
    """Herhangi bir PDF'i yapısını bozmadan küçült (yazılar yazı olarak kalır)."""
    from .sources import open_pdf
    lv = LEVELS.get(level, LEVELS["orta"])
    before = os.path.getsize(src)
    doc = open_pdf(src)
    notes = []
    try:
        n = doc.page_count
        try:
            _cap_image_pixels(doc, lv["max_px"], lv["quality"], gray)
        except Exception as e:
            notes.append(f"Büyük resimler küçültülemedi: {e}")
        try:
            doc.rewrite_images(dpi_threshold=lv["dpi"] + 15, dpi_target=lv["dpi"], quality=lv["quality"],
                               lossy=True, lossless=True, bitonal=False, color=True, gray=True,
                               set_to_gray=gray)
        except Exception as e:
            notes.append(f"Resimler yeniden sıkıştırılamadı: {e}")
        try:
            doc.subset_fonts()
        except Exception:
            pass
        if not overwrite:
            out_path = _unique(out_path)
        _atomic_save(doc, out_path, n, garbage=4, deflate=True, deflate_images=True,
                     deflate_fonts=True, clean=True, use_objstms=1)
    finally:
        doc.close()
    after = os.path.getsize(out_path)
    kept = False
    if after >= before * 0.97:
        # küçülmediyse orijinali aynen kopyala (daha kötü sonuç verme)
        shutil.copyfile(src, out_path)
        after = before
        kept = True
        notes.append("Bu PDF zaten küçük; orijinali aynen kopyalandı")
    return CompressResult(src, out_path, before, after, n, kept, notes)
