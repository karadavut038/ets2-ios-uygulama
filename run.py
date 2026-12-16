"""PDF Küçültücü başlatıcı (PyInstaller giriş noktası)."""
import sys

from pdfkucult.__main__ import main

if __name__ == "__main__":
    sys.exit(main())
