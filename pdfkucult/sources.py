"""Girdi dosyalarını (PDF, fotoğraf, klasör) okuyup sayfa/kağıt görüntülerine çevirir.

Windows'ta Türkçe karakterli yollarla sorun çıkmaması için OpenCV'nin dosya
fonksiyonları KULLANILMAZ; okuma PyMuPDF ve Pillow ile yapılır.
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass

import numpy as np
import pymupdf
from PIL import Image, ImageOps

try:  # iPhone HEIC fotoğrafları
    import pillow_heif  # type: ignore
    pillow_heif.register_heif_opener()
    HEIC_OK = True
except Exception:  # pragma: no cover
    HEIC_OK = False

Image.MAX_IMAGE_PIXELS = 400_000_000  # çok büyük taramalar için (bomba korumasını tamamen kapatmadan)

PDF_EXT = {".pdf"}
IMG_EXT = {".jpg", ".jpeg", ".png", ".bmp", ".tif", ".tiff", ".webp", ".heic", ".heif", ".jfif", ".gif"}
SUPPORTED = PDF_EXT | IMG_EXT
MAX_SRC_LONG = 3000  # işlenecek kaynak görüntünün en uzun kenarı (piksel)


class InputError(Exception):
    """Kullanıcıya gösterilecek, anlaşılır hata."""


@dataclass
class PageRef:
    path: str
    index: int          # PDF sayfa no (0'dan) ya da çok sayfalı TIFF karesi
    label: str          # önizlemede görünen kısa ad
    is_pdf: bool


def natural_key(s: str):
    return [int(t) if t.isdigit() else t.casefold() for t in re.split(r"(\d+)", s)]


def expand_paths(paths: list[str]) -> tuple[list[str], list[str]]:
    """Klasörleri açar, desteklenen dosyaları doğal sırayla döner. (dosyalar, atlananlar)"""
    files, skipped = [], []
    for p in paths:
        p = os.path.abspath(p)
        if os.path.isdir(p):
            inner = []
            for root, _dirs, fs in os.walk(p):
                for f in fs:
                    inner.append(os.path.join(root, f))
            inner.sort(key=lambda x: natural_key(os.path.relpath(x, p)))
            for f in inner:
                (files if os.path.splitext(f)[1].lower() in SUPPORTED else skipped).append(f)
        elif os.path.isfile(p):
            (files if os.path.splitext(p)[1].lower() in SUPPORTED else skipped).append(p)
        else:
            skipped.append(p)
    # aynı dosya iki kez eklenmesin
    seen, out = set(), []
    for f in files:
        k = os.path.normcase(f)
        if k not in seen:
            seen.add(k)
            out.append(f)
    return out, skipped


def open_pdf(path: str) -> pymupdf.Document:
    try:
        doc = pymupdf.open(path)
    except Exception as e:
        raise InputError(f"PDF açılamadı (bozuk olabilir): {os.path.basename(path)}") from e
    if doc.needs_pass:
        doc.close()
        raise InputError(f"PDF şifreli, önce şifresini kaldırın: {os.path.basename(path)}")
    if doc.page_count == 0:
        doc.close()
        raise InputError(f"PDF'te hiç sayfa yok: {os.path.basename(path)}")
    return doc


def list_pages(path: str) -> list[PageRef]:
    """Bir dosyadaki tüm sayfaları/kareleri listele."""
    base = os.path.splitext(os.path.basename(path))[0]
    ext = os.path.splitext(path)[1].lower()
    if ext in PDF_EXT:
        doc = open_pdf(path)
        try:
            n = doc.page_count
        finally:
            doc.close()
        return [PageRef(path, i, f"{base} s.{i + 1}" if n > 1 else base, True) for i in range(n)]
    try:
        with Image.open(path) as im:
            n = getattr(im, "n_frames", 1) or 1
    except Exception as e:
        if ext in (".heic", ".heif") and not HEIC_OK:
            raise InputError(f"HEIC fotoğrafı okunamadı: {os.path.basename(path)}") from e
        raise InputError(f"Fotoğraf açılamadı: {os.path.basename(path)}") from e
    if ext == ".gif":
        n = 1
    return [PageRef(path, i, f"{base} s.{i + 1}" if n > 1 else base, False) for i in range(n)]


def _pil_to_bgr(im: Image.Image) -> np.ndarray:
    if im.mode in ("RGBA", "LA", "P"):
        im = im.convert("RGBA")
        bg = Image.new("RGB", im.size, (255, 255, 255))
        bg.paste(im, mask=im.split()[-1])
        im = bg
    elif im.mode != "RGB":
        im = im.convert("RGB")
    a = np.asarray(im)
    return np.ascontiguousarray(a[:, :, ::-1])


def load_page(ref: PageRef, doc_cache: dict | None = None, max_long: int = MAX_SRC_LONG) -> np.ndarray:
    """Sayfayı BGR görüntü olarak yükle (uzun kenar en fazla max_long)."""
    if ref.is_pdf:
        doc = None
        if doc_cache is not None:
            doc = doc_cache.get(ref.path)
        if doc is None:
            doc = open_pdf(ref.path)
            if doc_cache is not None:
                doc_cache[ref.path] = doc
        page = doc[ref.index]
        r = page.rect
        long_pt = max(r.width, r.height)
        # sayfadaki en büyük resmin gerçek çözünürlüğü kadar (gereksiz büyütme yok)
        native = 0
        try:
            for info in page.get_image_info():
                native = max(native, info.get("width", 0), info.get("height", 0))
        except Exception:
            native = 0
        target = min(max_long, native) if native >= 600 else min(max_long, 2200)
        zoom = max(0.2, target / max(long_pt, 1))
        pix = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), colorspace=pymupdf.csRGB, alpha=False)
        a = np.frombuffer(pix.samples, np.uint8).reshape(pix.height, pix.width, pix.n)
        return np.ascontiguousarray(a[:, :, 2::-1])
    with Image.open(ref.path) as im:
        if ref.index:
            im.seek(ref.index)
            frame = im.copy()
        else:
            try:
                im.draft("RGB", (max_long, max_long))  # büyük JPEG'leri hızlı küçült
            except Exception:
                pass
            frame = ImageOps.exif_transpose(im) or im.copy()
        frame.thumbnail((max_long, max_long), Image.LANCZOS)
        return _pil_to_bgr(frame)
