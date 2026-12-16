"""Arayüz ve komut satırının ortak kullandığı iş akışı.

Oturum (Session), eklenen her kağıdı geçici klasörde saklar; böylece yüzlerce
sayfalık işlerde bellek şişmez. Her kağıt için kırpma dörtgeni tutulur; kullanıcı
döndürdüğünde ya da köşeleri elle düzelttiğinde kağıt yeniden üretilir.
"""
from __future__ import annotations

import os
import shutil
import tempfile
import threading
from dataclasses import dataclass, field
from datetime import date

import cv2
import numpy as np
from PIL import Image

from . import imaging as I
from .output import compose_pages, write_image_pdf, compress_pdf
from .sources import PageRef, expand_paths, list_pages, load_page, InputError

KINDS = {"sefer": "Sefer kağıdı", "belge": "İrsaliye / belge"}


@dataclass
class Sheet:
    uid: int
    ref: PageRef
    quad: np.ndarray | None = None    # sıralı kırpma dörtgeni (kaynak ölçeğinde)
    src_shape: tuple = (0, 0)
    found: bool = False
    notes: list = field(default_factory=list)
    out_path: str = ""                # işlenmiş kağıt (PNG, geçici klasörde)
    thumb: Image.Image | None = None  # önizleme küçük resmi
    error: str = ""


class Session:
    def __init__(self, kind: str = "sefer", gray: bool = True):
        self.kind = kind
        self.gray = gray
        self.sheets: list[Sheet] = []
        self.tmp = tempfile.mkdtemp(prefix="pdfkucultucu_")
        self._uid = 0
        self._lock = threading.Lock()
        self._doc_cache: dict = {}
        self.in_bytes = 0

    # ------------------------------------------------------------ yaşam döngüsü
    def close(self):
        for d in self._doc_cache.values():
            try:
                d.close()
            except Exception:
                pass
        self._doc_cache.clear()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def clear(self):
        with self._lock:
            self.sheets.clear()
            self.in_bytes = 0
        for d in self._doc_cache.values():
            try:
                d.close()
            except Exception:
                pass
        self._doc_cache.clear()
        for f in os.listdir(self.tmp):
            try:
                os.remove(os.path.join(self.tmp, f))
            except OSError:
                pass

    # ------------------------------------------------------------ ekleme
    def scan(self, paths: list[str]) -> tuple[list[PageRef], list[str]]:
        """Eklenecek sayfaları listele (işlemeden). (sayfalar, uyarılar)"""
        files, skipped = expand_paths(paths)
        refs, warns = [], []
        for s in skipped:
            warns.append(f"Desteklenmeyen dosya atlandı: {os.path.basename(s)}")
        for f in files:
            try:
                refs.extend(list_pages(f))
                self.in_bytes += os.path.getsize(f)
            except InputError as e:
                warns.append(str(e))
            except Exception as e:
                warns.append(f"Okunamadı: {os.path.basename(f)} ({e})")
        return refs, warns

    def _next_uid(self) -> int:
        with self._lock:
            self._uid += 1
            return self._uid

    def add_page(self, ref: PageRef) -> Sheet:
        """Bir sayfayı yükle, işle ve oturuma ekle (tek iş parçacıklı yol)."""
        sh = self._process(ref, None)
        with self._lock:
            self.sheets.append(sh)
        return sh

    def _process(self, ref: PageRef, img: np.ndarray | None, kind: str | None = None) -> Sheet:
        sh = Sheet(self._next_uid(), ref)
        try:
            if img is None:
                img = load_page(ref, self._doc_cache)
            sh.src_shape = img.shape[:2]
            res = I.process_sheet(img, kind or self.kind, gray=self.gray)
            sh.quad, sh.found, sh.notes = res.quad, res.found, res.notes
            self._store(sh, res.image)
        except Exception as e:
            sh.error = f"İşlenemedi: {e}"
            sh.notes = [sh.error]
            blank = np.full((300, 420), 255, np.uint8)
            cv2.putText(blank, "HATA", (140, 170), cv2.FONT_HERSHEY_SIMPLEX, 1.6, 0, 3)
            self._store(sh, blank)
        return sh

    def add_pages(self, refs: list[PageRef], on_sheet=None, should_stop=None, workers: int | None = None):
        """Sayfaları sırayı koruyarak paralel işle. PDF okuma tek iş parçacığında (PyMuPDF
        iş parçacığı güvenli değildir), görüntü işleme havuzda yapılır."""
        from concurrent.futures import ThreadPoolExecutor
        from collections import deque
        if workers is None:
            workers = max(1, min(4, (os.cpu_count() or 2) - 1))
        kind = self.kind
        pending = deque()
        with ThreadPoolExecutor(max_workers=workers) as ex:
            def drain(limit):
                while len(pending) > limit:
                    sh = pending.popleft().result()
                    with self._lock:
                        self.sheets.append(sh)
                    if on_sheet:
                        on_sheet(sh)
            for ref in refs:
                if should_stop and should_stop():
                    break
                try:
                    img = load_page(ref, self._doc_cache)
                except Exception as e:
                    sh = Sheet(self._next_uid(), ref, error=f"Okunamadı: {e}", notes=[f"Okunamadı: {e}"])
                    blank = np.full((300, 420), 255, np.uint8)
                    cv2.putText(blank, "OKUNAMADI", (40, 170), cv2.FONT_HERSHEY_SIMPLEX, 1.4, 0, 3)
                    self._store(sh, blank)
                    fut = ex.submit(lambda s=sh: s)
                else:
                    fut = ex.submit(self._process, ref, img, kind)
                pending.append(fut)
                drain(workers + 1)
            drain(0)

    def reprocess_all(self, on_progress=None, should_stop=None):
        """Tür/renk ayarı değişince hepsini yeniden üret (sıra korunur, elle ayarlar sıfırlanır)."""
        old = list(self.sheets)
        with self._lock:
            self.sheets = []
        for k, sh in enumerate(old):
            if should_stop and should_stop():
                with self._lock:
                    self.sheets.extend(old[k:])
                break
            new = self._process(sh.ref, None)
            try:
                os.remove(sh.out_path)
            except OSError:
                pass
            with self._lock:
                self.sheets.append(new)
            if on_progress:
                on_progress(k + 1, len(old))

    def _store(self, sh: Sheet, img: np.ndarray):
        path = os.path.join(self.tmp, f"k{sh.uid}.png")
        im = Image.fromarray(img if img.ndim == 2 else np.ascontiguousarray(img[:, :, ::-1]))
        im.save(path, compress_level=1)
        sh.out_path = path
        t = im.copy()
        t.thumbnail((360, 360))
        sh.thumb = t

    def load_processed(self, sh: Sheet) -> np.ndarray:
        with Image.open(sh.out_path) as im:  # Windows'ta dosya kilitli kalmasın
            a = np.asarray(im.convert("L") if self.gray else im.convert("RGB"))
        return a if a.ndim == 2 else np.ascontiguousarray(a[:, :, ::-1])

    def load_source(self, sh: Sheet) -> np.ndarray:
        return load_page(sh.ref, self._doc_cache)

    # ------------------------------------------------------------ düzenleme
    def rotate(self, sh: Sheet, deg: int = 90):
        img = self.load_processed(sh)
        img = I.rotate90(img, deg)
        if sh.quad is not None:
            sh.quad = I.rotate_quad(sh.quad, deg)
        self._store(sh, img)

    def set_quad(self, sh: Sheet, quad: np.ndarray | None, src: np.ndarray | None = None):
        """Elle köşe belirle (None = otomatiğe dön)."""
        if src is None:
            src = self.load_source(sh)
        if quad is None:
            res = I.process_sheet(src, self.kind, gray=self.gray)
        else:
            res = I.process_sheet(src, self.kind, gray=self.gray, quad=quad)
        sh.quad, sh.found, sh.notes = res.quad, res.found, res.notes
        if quad is not None:
            sh.notes = ["Elle ayarlandı"]
        self._store(sh, res.image)

    def no_crop(self, sh: Sheet):
        src = self.load_source(sh)
        rot = 0
        if sh.quad is not None:  # mevcut yönü koru
            q = np.asarray(sh.quad)
            v = q[1] - q[0]  # çıktının üst kenarının kaynaktaki yönü
            ang = (np.degrees(np.arctan2(v[1], v[0])) + 360) % 360
            rot = {0: 0, 90: 270, 180: 180, 270: 90}[int(round(ang / 90.0)) % 4 * 90]
        q = I.full_quad(src, rot)
        res = I.process_sheet(src, self.kind, gray=self.gray, quad=q)
        sh.quad, sh.found, sh.notes = q, False, ["Kırpma kapalı"]
        self._store(sh, res.image)

    def remove(self, sh: Sheet):
        with self._lock:
            self.sheets = [s for s in self.sheets if s.uid != sh.uid]
        try:
            os.remove(sh.out_path)
        except OSError:
            pass

    def move(self, sh: Sheet, delta: int):
        with self._lock:
            i = next((k for k, s in enumerate(self.sheets) if s.uid == sh.uid), None)
            if i is None:
                return
            j = max(0, min(len(self.sheets) - 1, i + delta))
            self.sheets.insert(j, self.sheets.pop(i))

    # ------------------------------------------------------------ çıktı
    def export(self, out_path: str, per_page: int = 4, quality: int = 75, labels: bool = True,
               progress=None) -> list[str]:
        sheets = list(self.sheets)
        if not sheets:
            raise InputError("Hiç kağıt yok")
        imgs, labs = [], []
        for k, sh in enumerate(sheets):
            imgs.append(self.load_processed(sh))
            labs.append(sh.ref.label)
            if progress:
                progress("Hazırlanıyor", k + 1, len(sheets))
        pages = compose_pages(imgs, labs, per_page=per_page, gray=self.gray, quality=quality,
                              show_labels=labels,
                              progress=(lambda a, b: progress("Sayfalar diziliyor", a, b)) if progress else None)
        if progress:
            progress("PDF yazılıyor", 0, 1)
        return write_image_pdf(pages, out_path, title=os.path.splitext(os.path.basename(out_path))[0])


def default_name(kind: str) -> str:
    d = date.today()
    pre = "sefer_kucuk" if kind == "sefer" else "irsaliye_kucuk"
    return f"{pre}_{d.day:02d}.{d.month:02d}.{d.year}.pdf"


def compress_files(paths: list[str], out_dir: str | None, level: str, gray: bool, progress=None):
    """Genel mod: her PDF'i ayrı ayrı küçült. [(CompressResult | None, hata metni)] döner."""
    files, skipped = expand_paths(paths)
    pdfs = [f for f in files if f.lower().endswith(".pdf")]
    results = []
    for k, f in enumerate(pdfs):
        if progress:
            progress(os.path.basename(f), k, len(pdfs))
        od = out_dir or os.path.dirname(f)
        base = os.path.splitext(os.path.basename(f))[0]
        out = os.path.join(od, f"{base}_kucuk.pdf")
        try:
            results.append((compress_pdf(f, out, level=level, gray=gray), ""))
        except Exception as e:
            results.append((None, f"{os.path.basename(f)}: {e}"))
    if progress:
        progress("Bitti", len(pdfs), len(pdfs))
    return results, [os.path.basename(s) for s in skipped] + [os.path.basename(f) for f in files if not f.lower().endswith(".pdf")]
