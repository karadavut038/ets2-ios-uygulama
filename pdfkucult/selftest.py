"""Kurulumsuz kendi kendini sınama: sentetik bir sevk kağıdı fotoğrafı üretip tüm akışı çalıştırır.
Derlenmiş exe'nin tüm parçaları (OpenCV, PyMuPDF, Pillow, yazı tipleri) doğru paketlendi mi diye bakar."""
from __future__ import annotations

import os
import time
import traceback

import cv2
import numpy as np
import pymupdf
from PIL import Image, ImageDraw, ImageFont


def _font(size, bold=False):
    here = os.path.dirname(os.path.abspath(__file__))
    f = os.path.join(here, "assets", "DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf")
    return ImageFont.truetype(f, size)


def make_form(seed=0) -> np.ndarray:
    rng = np.random.default_rng(seed)
    W, H = 1480, 1050
    im = Image.new("RGB", (W, H), (250, 250, 247))
    d = ImageDraw.Draw(im)
    L, T, R = 90, 300, W - 90
    d.rectangle([L, T - 140, R, T], outline=(0, 0, 0), width=3)
    d.text((L + 15, T - 115), "BAKIR BETON", font=_font(34, True), fill=(10, 10, 10))
    d.text((L + 330, T - 120), "ARAÇ SEVK\nKAĞIDI", font=_font(28, True), fill=(10, 10, 10))
    for i, t in enumerate(["ARAÇ PLAKASI", "MAZOT LİTRESİ", "MAZOT ALIŞ KM", "TARİH"]):
        x0 = L + 560 + i * 180
        d.line([x0, T - 140, x0, T], fill=(0, 0, 0), width=2)
        d.text((x0 + 8, T - 130), t, font=_font(18), fill=(0, 0, 0))
    d.text((L + 600, T - 70), "38 ABC 123", font=_font(30), fill=(20, 30, 120))
    d.text((L + 800, T - 220), "Ahmet Yılmaz", font=_font(40), fill=(20, 30, 120))
    cols = [L, L + 70, L + 330, L + 760, L + 950, L + 1130, R]
    rows = 16
    rh = (H - 80 - T) / rows
    for r in range(rows + 1):
        d.line([L, T + r * rh, R, T + r * rh], fill=(0, 0, 0), width=2 if r else 3)
    for c in cols:
        d.line([c, T, c, T + rows * rh], fill=(0, 0, 0), width=2)
    for r in range(1, 4):
        d.text((cols[0] + 15, T + r * rh + 8), str(r), font=_font(30), fill=(20, 30, 120))
        d.text((cols[1] + 15, T + r * rh + 8), "Şantiye " + "ABC"[r - 1], font=_font(28), fill=(20, 30, 120))
    return np.array(im)[:, :, ::-1].copy()


def make_photo(seed=0, rot=0) -> np.ndarray:
    rng = np.random.default_rng(seed)
    form = make_form(seed)
    fh, fw = form.shape[:2]
    sw, sh = 1512, 2016
    bg = np.full((sh, sw, 3), (150, 140, 125), np.uint8)
    cv2.rectangle(bg, (0, 60), (sw, 360), (35, 35, 35), -1)  # klavye
    for r in range(4):
        for c in range(16):
            x0 = c * 95 + (r % 2) * 30
            cv2.rectangle(bg, (x0 + 10, 70 + r * 72), (x0 + 85, 70 + r * 72 + 60), (232, 232, 230), -1)
    tw = sw * 0.86
    th = tw * fh / fw
    cx, cy = sw / 2, sh * 0.6
    a = np.deg2rad(4)
    pts = np.float32([[-tw / 2, -th / 2], [tw / 2, -th / 2], [tw / 2, th / 2], [-tw / 2, th / 2]])
    pts = pts @ np.array([[np.cos(a), -np.sin(a)], [np.sin(a), np.cos(a)]]).T + [cx, cy]
    pts[0, 0] += 40
    pts[1, 0] -= 40
    M = cv2.getPerspectiveTransform(np.float32([[0, 0], [fw, 0], [fw, fh], [0, fh]]), pts.astype(np.float32))
    warped = cv2.warpPerspective(form, M, (sw, sh))
    mask = cv2.warpPerspective(np.full((fh, fw), 255, np.uint8), M, (sw, sh))
    out = np.where(mask[..., None] > 127, warped, bg)
    yy, xx = np.mgrid[0:sh, 0:sw].astype(np.float32)
    out = np.clip(out * (0.8 + 0.25 * xx / sw)[..., None], 0, 255).astype(np.uint8)
    out = cv2.GaussianBlur(out, (0, 0), 1.0)
    k = (rot // 90) % 4
    if k:
        out = np.ascontiguousarray(np.rot90(out, -k))
    return out


def run(outdir: str) -> tuple[bool, str]:
    """Tüm akışı sına. (başarılı mı, rapor metni)"""
    from . import __version__
    from .imaging import process_sheet
    from .pipeline import Session, compress_files
    lines = [f"PDF Küçültücü {__version__} – kendi kendini sınama", ""]
    ok = True
    os.makedirs(outdir, exist_ok=True)

    def check(name, cond, extra=""):
        nonlocal ok
        ok &= bool(cond)
        lines.append(f"[{'TAMAM' if cond else 'HATA '}] {name} {extra}")

    try:
        t = time.time()
        # 1) dört yönde çekilmiş fotoğraf -> kağıt bulunmalı ve dik çıkmalı (yatay)
        paths = []
        for i, rot in enumerate((0, 90, 180, 270)):
            ph = make_photo(i, rot)
            p = os.path.join(outdir, f"test_foto_{rot}.jpg")
            Image.fromarray(ph[:, :, ::-1]).save(p, quality=90)
            paths.append(p)
            r = process_sheet(ph, "sefer")
            h, w = r.image.shape[:2]
            # dik mi: çıktıdaki tablo bölgesini beklenen formla ve 180° çevrilmişiyle karşılaştır
            from .imaging import MARGINS
            m = MARGINS["sefer"]
            g = r.image
            x0 = int(w * m["left"] / (1 + m["left"] + m["right"]))
            x1 = int(w * (1 + m["left"]) / (1 + m["left"] + m["right"]))
            y0 = int(h * m["top"] / (1 + m["top"] + m["bottom"]))
            y1 = int(h * (1 + m["top"]) / (1 + m["top"] + m["bottom"]))
            tab = cv2.resize(g[y0:y1, x0:x1], (260, 180), interpolation=cv2.INTER_AREA).astype(np.float32)
            form = cv2.cvtColor(make_form(i), cv2.COLOR_BGR2GRAY)[300 - 140:300 + 670, 90:1480 - 90]
            ref = cv2.resize(form, (260, 180), interpolation=cv2.INTER_AREA).astype(np.float32)
            def ncc(a_, b_):
                a_ = a_ - a_.mean(); b_ = b_ - b_.mean()
                return float((a_ * b_).sum() / (np.sqrt((a_ ** 2).sum() * (b_ ** 2).sum()) + 1e-6))
            up, dn = ncc(tab, ref), ncc(tab, ref[::-1, ::-1])
            check(f"Fotoğraf {rot}°: kağıt bulundu, yatay ve dik", r.found and w > h and up > dn + 0.1,
                  f"(found={r.found} {w}x{h} benzerlik {up:.2f} / ters {dn:.2f})")
        # 2) çok sayfalı ham PDF -> oturum -> küçük PDF
        src_pdf = os.path.join(outdir, "test_ham.pdf")
        doc = pymupdf.open()
        for p in paths:
            img = pymupdf.open(p)
            rect = img[0].rect
            pdfbytes = img.convert_to_pdf()
            img.close()
            imgpdf = pymupdf.open("pdf", pdfbytes)
            doc.insert_pdf(imgpdf)
            imgpdf.close()
        doc.save(src_pdf)
        doc.close()
        s = Session("sefer", True)
        try:
            refs, warns = s.scan([src_pdf, outdir + os.sep + "olmayan_dosya.xyz"])
            check("Ham PDF okundu", len(refs) == 4, f"({len(refs)} sayfa)")
            s.add_pages(refs)
            check("Tüm sayfalar işlendi", len(s.sheets) == 4 and all(x.found for x in s.sheets))
            s.rotate(s.sheets[0], 90)
            s.rotate(s.sheets[0], 270)
            out = s.export(os.path.join(outdir, "test_sefer_kucuk.pdf"), per_page=4, quality=75)
            d2 = pymupdf.open(out[0])
            check("Küçük PDF yazıldı (4 kağıt -> 1 sayfa)", d2.page_count == 1,
                  f"({os.path.getsize(src_pdf) // 1024} KB -> {os.path.getsize(out[0]) // 1024} KB)")
            d2.close()
        finally:
            s.close()
        # 2b) iPhone HEIC fotoğrafı okunabiliyor mu (pillow-heif doğru paketlendi mi)
        from .sources import HEIC_OK, list_pages, load_page
        if HEIC_OK:
            try:
                import pillow_heif
                hp = os.path.join(outdir, "test_iphone.heic")
                ph = make_photo(5)
                pillow_heif.from_pillow(Image.fromarray(np.ascontiguousarray(ph[:, :, ::-1]))).save(hp, quality=80)
                himg = load_page(list_pages(hp)[0])
                check("iPhone HEIC fotoğrafı okundu", himg.shape[:2] == ph.shape[:2])
            except Exception as e:
                check("iPhone HEIC fotoğrafı okundu", False, f"({e})")
        else:
            check("iPhone HEIC desteği yüklü", False)
        # 3) genel küçültme: yazılı + resimli PDF, yazı korunmalı
        gen = os.path.join(outdir, "test_genel.pdf")
        doc = pymupdf.open()
        pg = doc.new_page()
        here = os.path.dirname(os.path.abspath(__file__))
        pg.insert_text((72, 72), "Deneme metni: İĞÜŞÖÇ ığüşöç", fontsize=14, fontname="dejavu",
                       fontfile=os.path.join(here, "assets", "DejaVuSans.ttf"))
        big = np.ascontiguousarray(make_photo(7)[:, :, ::-1])
        bio = Image.fromarray(big)
        import io
        buf = io.BytesIO()
        bio.save(buf, "PNG")
        pg.insert_image(pymupdf.Rect(72, 100, 520, 700), stream=buf.getvalue())
        doc.save(gen)
        doc.close()
        res, _ = compress_files([gen], outdir, "orta", False)
        r0, err = res[0]
        check("Genel küçültme çalıştı", r0 is not None and r0.after < r0.before,
              f"({r0.before // 1024} KB -> {r0.after // 1024} KB)" if r0 else err)
        if r0:
            d3 = pymupdf.open(r0.out)
            txt = d3[0].get_text()
            d3.close()
            check("Genel küçültmede yazı korundu", "İĞÜŞÖÇ" in txt)
        lines.append("")
        lines.append(f"Süre: {time.time() - t:.1f} sn")
    except Exception:
        ok = False
        lines.append("BEKLENMEYEN HATA:\n" + traceback.format_exc())
    lines.append("SONUÇ: " + ("BAŞARILI" if ok else "BAŞARISIZ"))
    return ok, "\n".join(lines)
