"""Giriş noktası. Argümansız: arayüz. --selftest / --cli: komut satırı."""
from __future__ import annotations

import argparse
import os
import sys


def _safe_streams():
    # PyInstaller pencereli exe'de stdout/stderr None olur; print çökmesin
    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w", encoding="utf-8")
    if sys.stderr is None:
        sys.stderr = open(os.devnull, "w", encoding="utf-8")


def cli(argv: list[str]) -> int:
    from .pipeline import Session, compress_files, default_name
    ap = argparse.ArgumentParser(prog="PDF_Kucultucu", description="PDF Küçültücü komut satırı")
    ap.add_argument("--cli", action="store_true")
    ap.add_argument("--mod", choices=["sefer", "belge", "genel"], default="sefer")
    ap.add_argument("--sayfa", type=int, default=4, choices=[1, 2, 4, 6])
    ap.add_argument("--kalite", type=int, default=75)
    ap.add_argument("--renkli", action="store_true")
    ap.add_argument("--duzey", choices=["hafif", "orta", "guclu"], default="orta")
    ap.add_argument("--cikti", default="")
    ap.add_argument("--rapor", default="")
    ap.add_argument("girdiler", nargs="+")
    a = ap.parse_args(argv)
    lines = []
    if a.mod == "genel":
        res, skipped = compress_files(a.girdiler, a.cikti or None, a.duzey, not a.renkli)
        for r, e in res:
            lines.append(f"{r.src} -> {r.out}: {r.before} -> {r.after}" if r else f"HATA {e}")
        code = 0 if res and all(r for r, _ in res) else 1
    else:
        s = Session(a.mod, not a.renkli)
        try:
            refs, warns = s.scan(a.girdiler)
            lines += warns
            s.add_pages(refs)
            out = a.cikti or os.path.join(os.path.dirname(os.path.abspath(a.girdiler[0])), default_name(a.mod))
            paths = s.export(out, per_page=a.sayfa, quality=a.kalite)
            for sh in s.sheets:
                lines.append(f"{sh.ref.label}: {'bulundu' if sh.found else 'BULUNAMADI'} {'; '.join(sh.notes)}")
            lines.append("ÇIKTI: " + ", ".join(paths))
            code = 0
        finally:
            s.close()
    text = "\n".join(lines)
    print(text)
    if a.rapor:
        with open(a.rapor, "w", encoding="utf-8") as f:
            f.write(text)
    return code


def main() -> int:
    _safe_streams()
    argv = sys.argv[1:]
    if "--selftest" in argv:
        from .selftest import run
        i = argv.index("--selftest")
        outdir = argv[i + 1] if len(argv) > i + 1 and not argv[i + 1].startswith("--") else os.path.join(
            os.environ.get("TEMP", "/tmp"), "pdfk_selftest")
        ok, rep = run(outdir)
        print(rep)
        with open(os.path.join(outdir, "rapor.txt"), "w", encoding="utf-8") as f:
            f.write(rep)
        return 0 if ok else 1
    if "--cli" in argv:
        return cli(argv)
    from .app import main as gui
    gui()
    return 0


if __name__ == "__main__":
    sys.exit(main())
