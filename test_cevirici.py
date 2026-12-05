# -*- coding: utf-8 -*-
"""Windows sunucusunda otomatik test: Türkçe karakterli, tablolu bir PDF üretir,
iki modda da çevirir ve sonucun düzenlenebilir metin olduğunu doğrular."""
import sys, threading
from pathlib import Path
import fitz, docx
sys.path.insert(0, str(Path(__file__).parent))
import PDF_Word_Cevirici as C

out_dir = Path("test_cikti"); out_dir.mkdir(exist_ok=True)
pdf = out_dir / "ornek.pdf"

doc = fitz.open()
page = doc.new_page()
font = "C:/Windows/Fonts/arial.ttf"
page.insert_font(fontname="ar", fontfile=font)
page.insert_text((72, 80), "SEVK İRSALİYESİ - Şirket Ğüşiöç", fontname="ar", fontsize=18)
page.insert_text((72, 120), "Bu belge İstanbul ve Kayseri arasındaki sevkiyatı gösterir.", fontname="ar", fontsize=11)
# basit tablo
x0, y0, w, h = 72, 160, 150, 24
rows = [["Plaka", "Şoför", "Miktar"], ["38 ABC 123", "Ömer Çelik", "25 ton"], ["38 XYZ 456", "Işıl Güneş", "18 ton"]]
for i, r in enumerate(rows):
    for j, val in enumerate(r):
        rect = fitz.Rect(x0 + j * w, y0 + i * h, x0 + (j + 1) * w, y0 + (i + 1) * h)
        page.draw_rect(rect, color=(0, 0, 0), width=0.8)
        page.insert_text((rect.x0 + 5, rect.y0 + 16), val, fontname="ar", fontsize=10)
doc.save(str(pdf)); doc.close()

# Taranmış sayfa simülasyonu: sayfayı resme çevirip resimli PDF yap
scan = out_dir / "taranmis.pdf"
src = fitz.open(str(pdf)); pix = src[0].get_pixmap(dpi=300)
s = fitz.open(); p = s.new_page(width=src[0].rect.width, height=src[0].rect.height)
p.insert_image(p.rect, pixmap=pix); s.save(str(scan)); s.close(); src.close()

ev = threading.Event()
cb = lambda f, m: print(f"  {int(f*100):3d}%  {m}")
need = ["SEVK İRSALİYESİ -", "İstanbul", "Kayseri", "Ömer Çelik", "Işıl Güneş"]
fail = False

def check(path, label, needed, want_table):
    global fail
    d = docx.Document(str(path))
    text = "\n".join(p.text for p in d.paragraphs).replace("\xa0", " ")
    for t in d.tables:
        for row in t.rows:
            text += "\n" + " | ".join(c.text for c in row.cells)
    inline_imgs = len(d.inline_shapes)
    missing = [n for n in needed if n not in text]
    if "\u00ad" in text:
        missing.append("yumusak-tire-kaldi")
    print(f"[{label}] tablo={len(d.tables)} resim={inline_imgs} eksik={missing}")
    print(text[:600])
    if missing or (want_table and len(d.tables) == 0):
        fail = True

print("== Düzeni koru modu ==")
C.convert_layout(pdf, out_dir / "duzen.docx", None, None, cb, ev)
C.fix_docx(out_dir / "duzen.docx")
check(out_dir / "duzen.docx", "duzen", need, True)
_d = docx.Document(str(out_dir / "duzen.docx"))
for _p in _d.paragraphs[:4]:
    print("PARA", repr(_p.text))
    print(_p._p.xml[:1800])

print("== Tam düzenlenebilir modu ==")
C.convert_editable(pdf, out_dir / "editable.docx", None, None, cb, ev)
check(out_dir / "editable.docx", "editable", need, True)

print("== Taranmış PDF (OCR) ==")
print("Tesseract:", C.TESSERACT_PATH, "dil:", C.ocr_languages() if C.TESSERACT_PATH else "-")
info = C.analyze_pdf(scan)
print("taranmış sayfalar:", info["scanned_pages"])
if not C.TESSERACT_PATH:
    print("HATA: Tesseract bulunamadı"); fail = True
else:
    C.convert_editable(scan, out_dir / "ocr.docx", None, None, cb, ev)
    check(out_dir / "ocr.docx", "ocr", ["SEVK", "Kayseri", "Plaka", "38 ABC 123", "Ömer Çelik", "Işıl Güneş", "18 ton"], True)

print("SONUÇ:", "BAŞARISIZ" if fail else "BAŞARILI")
sys.exit(1 if fail else 0)
