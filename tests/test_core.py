"""Çekirdek işlevlerin otomatik testleri (Linux ve Windows'ta çalışır)."""
import io
import os
import sys

import numpy as np
import pymupdf
import pytest
from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pdfkucult import imaging as I  # noqa: E402
from pdfkucult.output import compose_pages, write_image_pdf, compress_pdf, OutputError  # noqa: E402
from pdfkucult.pipeline import Session, default_name  # noqa: E402
from pdfkucult.selftest import make_photo, make_form  # noqa: E402
from pdfkucult.sources import expand_paths, list_pages, load_page, InputError  # noqa: E402

TR = "Sefer Kağıtları ğüşıöç İ"   # Türkçe karakterli klasör adı


@pytest.fixture()
def tdir(tmp_path):
    d = tmp_path / TR
    d.mkdir()
    return d


def save_jpg(path, bgr, exif_orientation=None):
    im = Image.fromarray(np.ascontiguousarray(bgr[:, :, ::-1]))
    kw = {}
    if exif_orientation:
        ex = Image.Exif()
        ex[0x0112] = exif_orientation
        kw["exif"] = ex.tobytes()
    im.save(path, "JPEG", quality=88, **kw)


def photo_pdf(path, n=3):
    doc = pymupdf.open()
    for i in range(n):
        ph = make_photo(i, [0, 90, 180, 270][i % 4])
        buf = io.BytesIO()
        Image.fromarray(np.ascontiguousarray(ph[:, :, ::-1])).save(buf, "JPEG", quality=85)
        w, h = ph.shape[1], ph.shape[0]
        pg = doc.new_page(width=w, height=h)
        pg.insert_image(pg.rect, stream=buf.getvalue())
    doc.save(str(path))
    doc.close()


# ------------------------------------------------------------------ görüntü

@pytest.mark.parametrize("rot", [0, 90, 180, 270])
def test_photo_any_rotation_is_found_and_landscape(rot):
    r = I.process_sheet(make_photo(1, rot), "sefer")
    h, w = r.image.shape[:2]
    assert r.found and w > h
    assert r.image.dtype == np.uint8 and r.image.ndim == 2


@pytest.mark.parametrize("shape", [(10, 10, 3), (1, 500, 3), (3000, 20, 3), (800, 600, 3)])
@pytest.mark.parametrize("fill", ["white", "black", "noise"])
def test_degenerate_images_never_crash(shape, fill):
    if fill == "white":
        im = np.full(shape, 255, np.uint8)
    elif fill == "black":
        im = np.zeros(shape, np.uint8)
    else:
        im = np.random.default_rng(0).integers(0, 255, shape, dtype=np.uint8)
    for kind in ("sefer", "belge"):
        r = I.process_sheet(im, kind)
        assert r.image.size > 0
        assert r.quad is not None and r.quad.shape == (4, 2)


def test_gray_and_color_outputs():
    ph = make_photo(2)
    assert I.process_sheet(ph, "sefer", gray=True).image.ndim == 2
    assert I.process_sheet(ph, "sefer", gray=False).image.ndim == 3


def test_manual_quad_and_rotate_quad_roundtrip():
    ph = make_photo(3)
    q = I.full_quad(ph, 0)
    for k in range(4):
        q2 = I.rotate_quad(q, 90 * k)
        r = I.process_sheet(ph, "sefer", quad=q2)
        h, w = r.image.shape[:2]
        ph_portrait = ph.shape[0] > ph.shape[1]
        assert (h > w) == (ph_portrait if k % 2 == 0 else not ph_portrait)


def test_whiten_removes_shadow():
    g = np.full((600, 800), 230, np.uint8)
    g[:, :400] = 120  # gölge
    g[300:305, 100:700] = 20  # çizgi
    out = I.whiten(g)
    assert out[100, 200] > 240 and out[100, 600] > 240  # iki taraf da beyaz
    assert out[302, 200] < 80 and out[302, 600] < 80     # çizgi korunur


# ------------------------------------------------------------------ girdiler

def test_expand_paths_natural_order_and_skip(tdir):
    for n in ["s10.jpg", "s2.jpg", "s1.jpg", "not.txt"]:
        p = tdir / n
        if n.endswith(".jpg"):
            save_jpg(str(p), np.full((50, 50, 3), 200, np.uint8))
        else:
            p.write_text("x")
    files, skipped = expand_paths([str(tdir)])
    assert [os.path.basename(f) for f in files] == ["s1.jpg", "s2.jpg", "s10.jpg"]
    assert any(s.endswith("not.txt") for s in skipped)


def test_turkish_path_image_with_exif_rotation(tdir):
    ph = make_photo(0)
    # EXIF 6 = 90° saat yönünde göster: dosyadaki piksel saat yönünün tersine döndürülmüş
    stored = np.ascontiguousarray(np.rot90(ph, 1))
    p = str(tdir / "fotoğraf şöför.jpg")
    save_jpg(p, stored, exif_orientation=6)
    ref = list_pages(p)[0]
    img = load_page(ref)
    assert img.shape[0] == ph.shape[0] and img.shape[1] == ph.shape[1]


def test_png_alpha_gray_and_tiff_frames(tdir):
    a = np.zeros((200, 300, 4), np.uint8)
    a[..., 3] = 0
    Image.fromarray(a, "RGBA").save(tdir / "saydam.png")
    Image.fromarray(np.full((120, 90), 128, np.uint8), "L").save(tdir / "gri.png")
    frames = [Image.fromarray(np.full((100, 100), v, np.uint8)) for v in (0, 128, 255)]
    frames[0].save(tdir / "cok.tif", save_all=True, append_images=frames[1:])
    files, _ = expand_paths([str(tdir)])
    refs = [r for f in files for r in list_pages(f)]
    assert len(refs) == 5
    for r in refs:
        im = load_page(r)
        assert im.ndim == 3 and im.shape[2] == 3


def test_encrypted_and_corrupt_pdf(tdir):
    enc = str(tdir / "şifreli.pdf")
    d = pymupdf.open()
    d.new_page()
    d.save(enc, encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw="1234", owner_pw="1234")
    d.close()
    with pytest.raises(InputError):
        list_pages(enc)
    bad = tdir / "bozuk.pdf"
    bad.write_bytes(b"%PDF-1.4 bu bir pdf degil")
    with pytest.raises(InputError):
        list_pages(str(bad))
    empty = tdir / "bos.pdf"
    empty.write_bytes(b"")
    with pytest.raises(InputError):
        list_pages(str(empty))


def test_session_scan_reports_problems_without_crashing(tdir):
    (tdir / "bozuk.pdf").write_bytes(b"xxx")
    (tdir / "metin.txt").write_text("x")
    s = Session()
    try:
        refs, warns = s.scan([str(tdir), str(tdir / "olmayan.pdf")])
        assert refs == [] and len(warns) >= 2
    finally:
        s.close()


# ------------------------------------------------------------------ çıktı

def test_session_full_flow_and_edits(tdir):
    src = tdir / "ham çekim.pdf"
    photo_pdf(src, 5)
    s = Session("sefer", True)
    try:
        refs, warns = s.scan([str(src)])
        assert len(refs) == 5 and not warns
        s.add_pages(refs, workers=2)
        assert [x.ref.index for x in s.sheets] == [0, 1, 2, 3, 4]   # sıra korunur
        assert all(x.found for x in s.sheets)
        a = s.sheets[0]
        h0, w0 = s.load_processed(a).shape
        s.rotate(a, 90)
        assert s.load_processed(a).shape == (w0, h0)
        s.no_crop(a)
        s.set_quad(a, None)          # otomatiğe dön
        assert a.found
        s.move(a, 2)
        assert s.sheets[2].uid == a.uid
        s.remove(s.sheets[-1])
        assert len(s.sheets) == 4
        for per in (1, 2, 4, 6):
            out = s.export(str(tdir / f"çıktı_{per}.pdf"), per_page=per, quality=70)
            d = pymupdf.open(out[0])
            assert d.page_count == -(-4 // per)
            d.close()
        # aynı ada ikinci kez: üzerine yazmaz, (2) ekler
        out2 = s.export(str(tdir / "çıktı_4.pdf"), per_page=4)
        assert out2[0].endswith("çıktı_4 (2).pdf")
    finally:
        s.close()
    assert not os.path.exists(s.tmp)


def test_split_into_multiple_files(tdir):
    sheets = [I.whiten(I.to_gray(make_photo(i))) for i in range(5)]
    pages = compose_pages(sheets, [f"k{i}" for i in range(5)], per_page=1)
    paths = write_image_pdf(pages, str(tdir / "bölünmüş.pdf"), max_pages=2)
    assert [os.path.basename(p) for p in paths] == ["bölünmüş_1.pdf", "bölünmüş_2.pdf", "bölünmüş_3.pdf"]
    paths = write_image_pdf(pages, str(tdir / "boyut.pdf"), max_bytes=1)
    assert len(paths) == 5


def test_empty_output_rejected(tdir):
    with pytest.raises(OutputError):
        write_image_pdf([], str(tdir / "x.pdf"))


def test_general_compress_keeps_text_and_small_files(tdir):
    small = str(tdir / "küçük.pdf")
    d = pymupdf.open()
    d.new_page().insert_text((72, 72), "merhaba")
    d.save(small)
    d.close()
    r = compress_pdf(small, str(tdir / "küçük_kucuk.pdf"))
    assert r.after <= r.before
    big = str(tdir / "büyük.pdf")
    photo_pdf(big, 2)
    r = compress_pdf(big, str(tdir / "büyük_kucuk.pdf"), level="guclu", gray=True)
    assert r.after < r.before * 0.6 and r.pages == 2 and not r.kept_original


def test_default_name():
    assert default_name("sefer").startswith("sefer_kucuk_") and default_name("belge").startswith("irsaliye_kucuk_")


def test_form_generator_sane():
    f = make_form(0)
    assert f.shape == (1050, 1480, 3)
