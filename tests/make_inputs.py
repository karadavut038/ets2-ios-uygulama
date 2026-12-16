"""CI için sentetik girdi dosyaları üretir (gerçek müşteri belgesi kullanılmaz)."""
import io
import os
import sys

import numpy as np
import pymupdf
from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pdfkucult.selftest import make_photo  # noqa: E402

out = sys.argv[1]
os.makedirs(out, exist_ok=True)
doc = pymupdf.open()
for i in range(6):
    ph = make_photo(i, [0, 90, 180, 270][i % 4])
    buf = io.BytesIO()
    Image.fromarray(np.ascontiguousarray(ph[:, :, ::-1])).save(buf, "JPEG", quality=85)
    pg = doc.new_page(width=ph.shape[1], height=ph.shape[0])
    pg.insert_image(pg.rect, stream=buf.getvalue())
doc.save(os.path.join(out, "ham sefer kağıtları.pdf"))
doc.close()
Image.fromarray(np.ascontiguousarray(make_photo(9, 90)[:, :, ::-1])).save(os.path.join(out, "tek fotoğraf ğüş.jpg"), quality=88)
print("girdiler hazır:", os.listdir(out))
