# -*- mode: python ; coding: utf-8 -*-
# PDF Küçültücü – PyInstaller yapılandırması (tek dosya, pencereli)
from PyInstaller.utils.hooks import collect_all

datas = [("pdfkucult/assets", "pdfkucult/assets")]
binaries = []
hiddenimports = ["pymupdf", "cv2"]
for mod in ("tkinterdnd2", "pillow_heif"):
    d, b, h = collect_all(mod)
    datas += d
    binaries += b
    hiddenimports += h

a = Analysis(
    ["run.py"],
    pathex=[],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    excludes=["matplotlib", "scipy", "pandas", "IPython", "pytest", "tests"],
    noarchive=False,
)

# Kullanılmayan büyük parçalar: OpenCV video kodeği, PyMuPDF sayfa düzeni yapay zeka modelleri
DROP = ("opencv_videoio_ffmpeg", "\\layout\\resources\\onnx")


def keep(entry):
    dest = str(entry[0]).replace("/", "\\").lower()
    src = str(entry[1] or "").replace("/", "\\").lower()
    return not any(k in dest or k in src for k in DROP)


a.binaries = [e for e in a.binaries if keep(e)]
a.datas = [e for e in a.datas if keep(e)]

pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="PDF_Kucultucu",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    icon="icon.ico",
    version="version_info.txt",
)
