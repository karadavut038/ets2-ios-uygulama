"""Fotoğraf/sayfa görüntüsünden kağıdı bulma, düzleştirme, döndürme ve beyazlatma.

Tüm fonksiyonlar BGR veya gri uint8 numpy dizileriyle çalışır.
Hiçbir fonksiyon dosya sistemine dokunmaz; hatalarda en kötü ihtimalle
görüntüyü kırpmadan döndürür (asla görüntü kaybettirmez).
"""
from __future__ import annotations

from dataclasses import dataclass, field
import math

import cv2
import numpy as np

WORK = 1000  # tespit için çalışma boyutu (uzun kenar, piksel)


@dataclass
class SheetResult:
    image: np.ndarray            # işlenmiş kağıt (gri veya BGR)
    quad: np.ndarray | None      # kaynak görüntüde kağıdın 4 köşesi (x,y), yoksa None
    found: bool                  # kağıt otomatik bulundu mu
    rotation: int = 0            # düzleştirmeden sonra uygulanan dönüş (0/90/180/270, saat yönü)
    notes: list = field(default_factory=list)


# ---------------------------------------------------------------- yardımcılar

def to_gray(img: np.ndarray) -> np.ndarray:
    if img.ndim == 2:
        return img
    if img.shape[2] == 4:
        img = cv2.cvtColor(img, cv2.COLOR_BGRA2BGR)
    return cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)


def ensure_bgr(img: np.ndarray) -> np.ndarray:
    if img.ndim == 2:
        return cv2.cvtColor(img, cv2.COLOR_GRAY2BGR)
    if img.shape[2] == 4:
        return cv2.cvtColor(img, cv2.COLOR_BGRA2BGR)
    return img


def resize_long(img: np.ndarray, long_edge: int) -> tuple[np.ndarray, float]:
    """Uzun kenarı long_edge olacak şekilde küçült (büyütmez). (görüntü, ölçek) döner."""
    h, w = img.shape[:2]
    s = min(1.0, long_edge / max(h, w))
    if s >= 1.0:
        return img, 1.0
    out = cv2.resize(img, (max(1, round(w * s)), max(1, round(h * s))), interpolation=cv2.INTER_AREA)
    return out, s


def rotate90(img: np.ndarray, deg: int) -> np.ndarray:
    """Saat yönünde 0/90/180/270 derece döndür."""
    k = (deg // 90) % 4
    if k == 0:
        return img
    code = {1: cv2.ROTATE_90_CLOCKWISE, 2: cv2.ROTATE_180, 3: cv2.ROTATE_90_COUNTERCLOCKWISE}[k]
    return cv2.rotate(img, code)


def order_quad(pts: np.ndarray) -> np.ndarray:
    """4 noktayı sol-üst, sağ-üst, sağ-alt, sol-alt sırasına koy."""
    pts = np.asarray(pts, dtype=np.float32).reshape(4, 2)
    c = pts.mean(axis=0)
    ang = np.arctan2(pts[:, 1] - c[1], pts[:, 0] - c[0])
    pts = pts[np.argsort(ang)]  # -pi..pi : sol-üstten başlayarak saat yönü (y aşağı)
    # sol-üst = x+y en küçük olan
    i = int(np.argmin(pts.sum(axis=1)))
    return np.roll(pts, -i, axis=0)


def quad_angles_ok(q: np.ndarray, lo=50.0, hi=130.0) -> bool:
    for i in range(4):
        a, b, c = q[i - 1], q[i], q[(i + 1) % 4]
        v1, v2 = a - b, c - b
        n = np.linalg.norm(v1) * np.linalg.norm(v2)
        if n < 1e-6:
            return False
        ang = math.degrees(math.acos(float(np.clip(np.dot(v1, v2) / n, -1, 1))))
        if not lo <= ang <= hi:
            return False
    return True


# ---------------------------------------------------------------- kağıt tespiti

def _fit_quad(contour: np.ndarray) -> np.ndarray | None:
    hull = cv2.convexHull(contour)
    peri = cv2.arcLength(hull, True)
    for eps in (0.01, 0.015, 0.02, 0.03, 0.04, 0.05, 0.065, 0.08):
        ap = cv2.approxPolyDP(hull, eps * peri, True)
        if len(ap) == 4:
            return order_quad(ap.reshape(4, 2))
        if len(ap) < 4:
            break
    box = cv2.boxPoints(cv2.minAreaRect(hull))
    return order_quad(box)


def _score_quad(q, contour_area, L, img_area, line_mask) -> float:
    qa = cv2.contourArea(q.astype(np.float32))
    if qa < 1:
        return -1
    frac = qa / img_area
    if frac < 0.06 or frac > 1.0001:
        return -1
    fill = min(contour_area / qa, 1.0)
    if fill < 0.80:
        return -1
    if not quad_angles_ok(q):
        return -1
    h, w = L.shape
    m = np.zeros((h, w), np.uint8)
    cv2.fillConvexPoly(m, q.astype(np.int32), 255)
    inside = cv2.mean(L, mask=m)[0]
    ring = cv2.dilate(m, cv2.getStructuringElement(cv2.MORPH_RECT, (25, 25))) & ~m
    contrast = 0.0
    if cv2.countNonZero(ring) > 0.01 * img_area:
        contrast = inside - cv2.mean(L, mask=ring)[0]
        if contrast < 12:
            return -1
    else:
        contrast = 30.0  # kağıt neredeyse tüm kareyi kaplıyor
    # kağıdın içinde baskı çizgisi/yazı olması güven verir
    lines_in = cv2.countNonZero(line_mask & m) / max(1.0, qa) if line_mask is not None else 0
    return frac * fill ** 3 * min(contrast, 60) / 60 * (1 + min(lines_in * 20, 1.0))


def find_paper(img: np.ndarray) -> tuple[np.ndarray | None, float]:
    """Kaynak görüntüde kağıdın 4 köşesini bul. (köşeler kaynak ölçeğinde, skor)"""
    small, s = resize_long(ensure_bgr(img), WORK)
    h, w = small.shape[:2]
    img_area = float(h * w)
    lab = cv2.cvtColor(small, cv2.COLOR_BGR2LAB)
    L = cv2.GaussianBlur(lab[:, :, 0], (5, 5), 0)
    sat = cv2.cvtColor(small, cv2.COLOR_BGR2HSV)[:, :, 1]
    otsu, _ = cv2.threshold(L, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    line_mask = _line_mask(L, w)

    masks = []
    for t in (otsu, otsu - 20, otsu + 20, otsu - 40):
        t = float(np.clip(t, 40, 245))
        masks.append((L > t).astype(np.uint8) * 255)
        masks.append(((L > t) & (sat < 70)).astype(np.uint8) * 255)
    # yerel aydınlatmaya göre (gölgeli kağıt için)
    blur_bg = cv2.GaussianBlur(L, (0, 0), 41)
    masks.append(((L.astype(np.int16) - blur_bg) > -8).astype(np.uint8) * 255 & (L > otsu * 0.7).astype(np.uint8) * 255)
    # kenar tabanlı (klasik belge tarayıcı)
    med = float(np.median(L))
    edges = cv2.Canny(L, max(10, 0.5 * med), min(255, 1.2 * med + 30))
    edges = cv2.dilate(edges, np.ones((3, 3), np.uint8))
    ecs, _ = cv2.findContours(edges, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    edge_fill = np.zeros((h, w), np.uint8)
    for c in sorted(ecs, key=cv2.contourArea, reverse=True)[:3]:
        cv2.drawContours(edge_fill, [c], -1, 255, -1)
    masks.append(cv2.erode(edge_fill, np.ones((3, 3), np.uint8)))

    best, best_score = None, 0.0
    for m in masks:
        for ok in (3, 7, 13):
            mm = cv2.morphologyEx(m, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (ok, ok)))
            cs, _ = cv2.findContours(mm, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
            for c in sorted(cs, key=cv2.contourArea, reverse=True)[:3]:
                ca = cv2.contourArea(c)
                if ca < 0.05 * img_area:
                    break
                q = _fit_quad(c)
                sc = _score_quad(q, ca, L, img_area, line_mask)
                if sc > best_score:
                    best, best_score = q, sc
    if best is None:
        return None, 0.0
    return (best / s).astype(np.float32), best_score


def warp_quad(img: np.ndarray, quad: np.ndarray, max_long: int = 2400) -> np.ndarray:
    q = order_quad(quad)
    wt = (np.linalg.norm(q[1] - q[0]) + np.linalg.norm(q[2] - q[3])) / 2
    ht = (np.linalg.norm(q[3] - q[0]) + np.linalg.norm(q[2] - q[1])) / 2
    sc = min(1.0, max_long / max(wt, ht, 1))
    W, H = max(8, int(round(wt * sc))), max(8, int(round(ht * sc)))
    dst = np.float32([[0, 0], [W - 1, 0], [W - 1, H - 1], [0, H - 1]])
    M = cv2.getPerspectiveTransform(q.astype(np.float32), dst)
    return cv2.warpPerspective(img, M, (W, H), flags=cv2.INTER_AREA if sc < 1 else cv2.INTER_LINEAR,
                               borderMode=cv2.BORDER_CONSTANT, borderValue=(255, 255, 255))


def expand_quad(quad: np.ndarray, top: float, bottom: float, left: float, right: float) -> np.ndarray:
    """Dörtgeni kendi (düzleştirilmiş) düzleminde oranlarla genişlet; kaynak koordinatında döner."""
    q = order_quad(quad)
    W = max(1.0, (np.linalg.norm(q[1] - q[0]) + np.linalg.norm(q[2] - q[3])) / 2)
    H = max(1.0, (np.linalg.norm(q[3] - q[0]) + np.linalg.norm(q[2] - q[1])) / 2)
    M = cv2.getPerspectiveTransform(np.float32([[0, 0], [W, 0], [W, H], [0, H]]), q)
    ex = np.float32([[-left * W, -top * H], [W * (1 + right), -top * H],
                     [W * (1 + right), H * (1 + bottom)], [-left * W, H * (1 + bottom)]])
    return cv2.perspectiveTransform(ex.reshape(-1, 1, 2), M).reshape(4, 2)


# ---------------------------------------------------------------- çizgi / yön

def _ink(gray: np.ndarray) -> np.ndarray:
    return cv2.adaptiveThreshold(gray, 255, cv2.ADAPTIVE_THRESH_MEAN_C, cv2.THRESH_BINARY_INV, 25, 12)


def _line_mask(gray_small: np.ndarray, w: int) -> np.ndarray:
    ink = _ink(gray_small)
    hl = cv2.morphologyEx(ink, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (max(8, w // 6), 1)))
    vl = cv2.morphologyEx(ink, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (1, max(8, w // 12))))
    return hl | vl


def _hline_rows(gray: np.ndarray) -> tuple[int, float]:
    """Uzun yatay çizgi sayısı ve bu çizgilerin ortalama dikey konumu (0..1)."""
    g, _ = resize_long(gray, 800)
    h, w = g.shape
    ink = _ink(g)
    hl = cv2.morphologyEx(ink, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (max(8, int(w * 0.35)), 1)))
    prof = (hl > 0).sum(axis=1) > w * 0.3
    rows, y = [], 0
    while y < h:
        if prof[y]:
            y0 = y
            while y < h and prof[y]:
                y += 1
            rows.append((y0 + y) / 2 / h)
        y += 1
    if not rows:
        return 0, 0.5
    return len(rows), float(np.mean(rows))


def _text_line_strength(gray: np.ndarray) -> float:
    """Yazı satırları yatay mı? Yatay izdüşüm profilinin dalgalanması."""
    if min(gray.shape[:2]) < 16:
        return 0.0
    g, _ = resize_long(gray, 700)
    ink = _ink(g).astype(np.float32) / 255
    p = ink.mean(axis=1)
    if p.size < 10:
        return 0.0
    return float(np.std(np.diff(p)))


def _upright_score_sefer(gray: np.ndarray) -> tuple[int, float]:
    """(yatay çizgi sayısı, diklik skoru). Skor > 0: başlık üstte, boş satırlar altta."""
    if min(gray.shape[:2]) < 16:
        return 0, 0.0
    n, my = _hline_rows(gray)
    g, _ = resize_long(gray, 600)
    ink = _ink(g).astype(np.float32) / 255
    h = ink.shape[0]
    if h < 8:
        return n, 0.0
    top = float(ink[: h // 4].mean())
    bot = float(ink[-h // 4:].mean())
    return n, (my - 0.5) * 2 + (top - bot) * 8


def auto_orientation(gray: np.ndarray, kind: str) -> int:
    """Kağıdın dik durması için gereken saat yönü dönüşü (0/90/180/270)."""
    h, w = gray.shape[:2]
    if kind == "sefer":
        n0, s0 = _upright_score_sefer(gray)
        n1, s1 = _upright_score_sefer(rotate90(gray, 90))
        ar = w / max(h, 1)
        if ar >= 1.15:      # sevk kağıdı tablosu yataydır
            axis0 = True
        elif ar <= 1 / 1.15:
            axis0 = False
        elif max(n0, n1) >= 4:
            axis0 = n0 >= n1
        else:
            axis0 = w >= h
        if axis0:
            return 0 if s0 >= 0 else 180
        return 90 if s1 >= 0 else 270
    # belge: yazı satırları yatay olmalı
    s0 = _text_line_strength(gray)
    s1 = _text_line_strength(rotate90(gray, 90))
    return 0 if s0 >= s1 * 0.9 else 90

def _thin_ink(gray_small: np.ndarray) -> np.ndarray:
    ink = _ink(gray_small)
    thick = cv2.morphologyEx(ink, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (6, 6)))
    return ink & ~cv2.dilate(thick, np.ones((5, 5), np.uint8))


def _segments(gray_small: np.ndarray, frac: float = 0.12, thin: np.ndarray | None = None):
    """İnce mürekkepten doğru parçaları (Hough). [(x1,y1,x2,y2), ...]"""
    h, w = gray_small.shape
    if thin is None:
        thin = _thin_ink(gray_small)
    L = max(12, int(min(h, w) * frac))
    segs = cv2.HoughLinesP(thin, 1, np.pi / 360, threshold=max(20, L // 2), minLineLength=L, maxLineGap=max(6, L // 12))
    if segs is None:
        return np.zeros((0, 4), np.float32)
    return _ridge_filter(gray_small, segs.reshape(-1, 4).astype(np.float32))


def _ridge_filter(gray_small: np.ndarray, segs: np.ndarray, d: float = 4.0) -> np.ndarray:
    """Basılı çizgileri (iki yanı da açık renk) kağıt kenarlarından/gölgelerden ayır."""
    if len(segs) == 0:
        return segs
    g = cv2.GaussianBlur(gray_small, (3, 3), 0).astype(np.float32)
    h, w = g.shape
    t = np.linspace(0.1, 0.9, 15, dtype=np.float32)
    p1, p2 = segs[:, None, :2], segs[:, None, 2:]
    pts = p1 + (p2 - p1) * t[None, :, None]                      # (n,15,2)
    dv = p2[:, 0] - p1[:, 0]
    nrm = np.stack([-dv[:, 1], dv[:, 0]], 1) / np.maximum(np.linalg.norm(dv, axis=1, keepdims=True), 1e-6)
    def sample(q):
        x = np.clip(q[..., 0], 0, w - 1)
        y = np.clip(q[..., 1], 0, h - 1)
        return cv2.remap(g, x.astype(np.float32), y.astype(np.float32), cv2.INTER_LINEAR)
    c = np.minimum.reduce([sample(pts + nrm[:, None, :] * k) for k in (-1.0, 0.0, 1.0)])
    a = sample(pts + nrm[:, None, :] * d)
    b = sample(pts - nrm[:, None, :] * d)
    a2 = sample(pts + nrm[:, None, :] * d * 2.5)
    b2 = sample(pts - nrm[:, None, :] * d * 2.5)
    ridge = (np.minimum(a, b) - c > 10) & (np.abs(a2 - b2) < 22)
    return segs[ridge.mean(axis=1) >= 0.6]


def _apply_h(M: np.ndarray, pts: np.ndarray) -> np.ndarray:
    return cv2.perspectiveTransform(pts.reshape(-1, 1, 2).astype(np.float32), M).reshape(-1, 2)


def find_grid_quad(img: np.ndarray, work: int = 1400) -> tuple[np.ndarray | None, dict]:
    """Basılı ızgaranın (tablo + başlık kutuları) dış sınırı. Kıvrık/katlı kağıtlara dayanıklı.
    Dönüş: (kaynak ölçeğinde 4 köşe ya da None, bilgi sözlüğü)"""
    g, s = resize_long(to_gray(img), work)
    h, w = g.shape
    thin = _thin_ink(g)
    segs = _segments(g, 0.035, thin)
    info = {"segments": int(len(segs))}
    if len(segs) < 8:
        return None, info
    ang = np.degrees(np.arctan2(segs[:, 3] - segs[:, 1], segs[:, 2] - segs[:, 0])) % 180
    length = np.hypot(segs[:, 2] - segs[:, 0], segs[:, 3] - segs[:, 1])
    # baskın yön (tablo eğikse bile): uzunluk ağırlıklı açı histogramı
    hist = np.bincount((ang.astype(int)) % 180, weights=length, minlength=180)
    hist = hist + np.roll(hist, 1) + np.roll(hist, -1) + np.roll(hist, 2) + np.roll(hist, -2)
    a0 = int(np.argmax(hist))
    d1 = np.minimum(np.abs(ang - a0), 180 - np.abs(ang - a0))
    d2 = np.minimum(np.abs(ang - (a0 + 90) % 180), 180 - np.abs(ang - (a0 + 90) % 180))
    keep = (d1 < 20) | (d2 < 20)
    segs, d1 = segs[keep], d1[keep]
    canvas = np.zeros((h, w), np.uint8)
    for x1, y1, x2, y2 in segs:
        cv2.line(canvas, (int(x1), int(y1)), (int(x2), int(y2)), 255, 3)
    k = max(9, int(min(h, w) * 0.025)) | 1
    blob = cv2.morphologyEx(canvas, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_RECT, (k, k)))
    n, lab, st, _ = cv2.connectedComponentsWithStats(blob)
    if n < 2:
        return None, info
    mids = ((segs[:, :2] + segs[:, 2:]) / 2).astype(int)
    mids[:, 0] = np.clip(mids[:, 0], 0, w - 1)
    mids[:, 1] = np.clip(mids[:, 1], 0, h - 1)
    best = None
    for i in np.argsort(-st[1:, cv2.CC_STAT_AREA])[:3] + 1:
        x, y, bw, bh, area = st[i]
        if bw < w * 0.2 or bh < h * 0.08:
            continue
        inside = lab[mids[:, 1], mids[:, 0]] == i
        n_main = int(np.count_nonzero(inside & (d1 < 20)))
        n_cross = int(np.count_nonzero(inside & (d1 >= 20)))
        if n_main < 6 or n_cross < 2:
            continue
        sel = segs[inside]
        pts = sel.reshape(-1, 2)
        hull = cv2.convexHull(pts.astype(np.float32))
        cands = []
        ql = _fit_quad_lines(sel[d1[inside] < 20], sel[d1[inside] >= 20], hull)
        if ql is not None:
            cands.append(ql)
        cands.append(_fit_quad_enclosing(hull))
        cands.append(order_quad(cv2.boxPoints(cv2.minAreaRect(hull))))
        q = None
        for c in cands:  # ilk geçerli aday (sıra: çizgi tabanlı, zarf, en küçük dikdörtgen)
            ca = cv2.contourArea(c)
            if ca > 0 and quad_angles_ok(c, 55, 125) and cv2.contourArea(hull) / ca > 0.75:
                q = c
                break
        if q is None:
            q = cands[-1]
        score = n_main + n_cross
        if best is None or score > best[0]:
            best = (score, q, n_main, n_cross)
    if best is None:
        return None, info
    info.update(lines=best[2], cross=best[3])
    return (order_quad(best[1]) / s).astype(np.float32), info


def find_content_quad(img: np.ndarray, work: int = 1000) -> tuple[np.ndarray | None, float]:
    """Basılı yazı/çizgi yoğunluğunun en büyük bloğu (belge içeriği). Kağıt kenarı görünmese de çalışır.
    Dönüş: (kaynak ölçeğinde dörtgen ya da None, içerik alanının görüntüye oranı)"""
    g, s = resize_long(to_gray(img), work)
    h, w = g.shape
    thin = _thin_ink(g)
    n, lab, st, _ = cv2.connectedComponentsWithStats(thin, connectivity=8)
    if n < 20:
        return None, 0.0
    area = st[:, cv2.CC_STAT_AREA]
    bw, bh = st[:, cv2.CC_STAT_WIDTH], st[:, cv2.CC_STAT_HEIGHT]
    # harf boyutunda parçalar (çok küçük gürültü ve çok büyük gölgeler hariç)
    keep = (area >= 4) & (bw < w * 0.5) & (bh < h * 0.08)
    keep[0] = False
    ink = keep[lab].astype(np.uint8) * 255
    k = max(5, int(min(h, w) * 0.03)) | 1
    dens = cv2.boxFilter(ink.astype(np.float32) / 255, -1, (k, k))
    mask = (dens > 0.10).astype(np.uint8) * 255
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_RECT, (k * 2 + 1, k * 2 + 1)))
    m2, lab2, st2, _ = cv2.connectedComponentsWithStats(mask)
    if m2 < 2:
        return None, 0.0
    mass = np.array([float(ink[lab2 == i].sum()) for i in range(m2)]) if m2 < 60 else \
        np.bincount(lab2.ravel(), weights=(ink.ravel() > 0).astype(np.float64), minlength=m2)
    mass[0] = 0
    main = int(np.argmax(mass))
    x, y, ww, hh = st2[main, :4]
    sel = np.zeros_like(mask)
    for i in range(1, m2):
        if mass[i] < mass[main] * 0.12:
            continue
        xi, yi, wi, hi = st2[i, :4]
        gapx = max(0, max(x, xi) - min(x + ww, xi + wi))
        gapy = max(0, max(y, yi) - min(y + hh, yi + hi))
        if i == main or (gapx < w * 0.08 and gapy < h * 0.08):
            sel[lab2 == i] = 255
    pts = cv2.findNonZero(sel & ink)
    if pts is None or len(pts) < 50:
        return None, 0.0
    hull = cv2.convexHull(pts)
    box = order_quad(cv2.boxPoints(cv2.minAreaRect(hull)))
    frac = cv2.contourArea(box) / float(h * w)
    if frac < 0.03:
        return None, frac
    return (box / s).astype(np.float32), frac


def _fit_quad_lines(Hs: np.ndarray, Vs: np.ndarray, hull: np.ndarray) -> np.ndarray | None:
    """Her kenarın eğimini o kenara en yakın çizgilerden ölç, kenarı tüm zarfı kapsayacak kadar dışarı it."""
    if len(Hs) < 2 or len(Vs) < 2:
        return None
    hull = hull.reshape(-1, 2).astype(np.float64)

    def side(segs, normal_sign, axis_vec):
        # axis_vec: kenar doğrultusunun kabaca yönü; normal = dışarı
        d = segs[:, 2:] - segs[:, :2]
        d = d * np.where((d @ axis_vec) < 0, -1, 1)[:, None]
        L = np.linalg.norm(d, axis=1)
        nrm = np.stack([-axis_vec[1], axis_vec[0]]) * normal_sign
        mids = (segs[:, :2] + segs[:, 2:]) / 2
        pos = mids @ nrm
        lo, hi = pos.min(), pos.max()
        near = pos >= hi - (hi - lo) * 0.12          # dış kenara en yakın parçalar
        if not np.any(near):
            return None
        dd = (d[near] / L[near, None]) * L[near, None]  # uzunluk ağırlıklı ortalama yön
        v = dd.sum(axis=0)
        v = v / max(np.linalg.norm(v), 1e-9)
        n = np.array([-v[1], v[0]])
        if n @ nrm < 0:
            n = -n
        off = float(np.max(hull @ n))                 # tüm zarfı kapsasın
        return n, off

    ex = np.array([1.0, 0.0])
    ey = np.array([0.0, 1.0])
    # Hs: satır çizgileri; yönleri x'e yakın değilse eksenleri değiştir
    hd = Hs[:, 2:] - Hs[:, :2]
    if np.mean(np.abs(hd[:, 0])) < np.mean(np.abs(hd[:, 1])):
        ex, ey = ey, ex
    top = side(Hs, -1, ex)
    bot = side(Hs, 1, ex)
    lef = side(Vs, 1, ey)
    rig = side(Vs, -1, ey)
    if None in (top, bot, lef, rig):
        return None

    def inter(a, b):
        A = np.array([a[0], b[0]])
        if abs(np.linalg.det(A)) < 1e-9:
            return None
        return np.linalg.solve(A, np.array([a[1], b[1]]))
    pts = [inter(top, lef), inter(top, rig), inter(bot, rig), inter(bot, lef)]
    if any(p is None or not np.all(np.isfinite(p)) for p in pts):
        return None
    return order_quad(np.array(pts, np.float32))


def _fit_quad_enclosing(hull: np.ndarray) -> np.ndarray:
    """Dış bükey zarfı kapsayan (köşeleri kesmeyen) 4 köşeli yaklaşım."""
    hull = hull.reshape(-1, 2).astype(np.float32)
    peri = cv2.arcLength(hull.reshape(-1, 1, 2), True)
    q = None
    for eps in (0.01, 0.02, 0.03, 0.045, 0.06, 0.08, 0.1):
        ap = cv2.approxPolyDP(hull.reshape(-1, 1, 2), eps * peri, True).reshape(-1, 2)
        if len(ap) == 4:
            q = order_quad(ap)
            break
        if len(ap) < 4:
            break
    if q is None:
        return order_quad(cv2.boxPoints(cv2.minAreaRect(hull)))
    # kenarları dışarı it: her kenarı, zarfın o kenarın dışında kalan en uzak noktasına kadar kaydır
    lines = []
    for i in range(4):
        a, b = q[i], q[(i + 1) % 4]
        d = b - a
        nrm = np.array([d[1], -d[0]], np.float32) / max(np.linalg.norm(d), 1e-6)
        c = q.mean(axis=0)
        if np.dot(c - a, nrm) > 0:
            nrm = -nrm  # dışa doğru
        off = float(np.max((hull - a) @ nrm))
        lines.append((a + nrm * max(off, 0), d))
    out = []
    for i in range(4):
        p1, d1 = lines[i - 1]
        p2, d2 = lines[i]
        A = np.array([d1, -d2]).T
        if abs(np.linalg.det(A)) < 1e-6:
            return q
        t = np.linalg.solve(A, p2 - p1)
        out.append(p1 + d1 * t[0])
    return order_quad(np.array(out, np.float32))


def whiten(img: np.ndarray, gray: bool = True, strength: float = 1.0) -> np.ndarray:
    """Gölgeyi, buruşukluk lekelerini ve kağıt sarılığını sil; yazıyı koyulaştır.
    Arka plan, yazı çizgilerinden biraz kalın bir maksimum filtresiyle yerel olarak
    tahmin edilir; böylece kıvrım gölgeleri ve kağıt dışındaki büyük koyu alanlar da beyazlar.
    strength 0..1: 1 = en temiz, 0 = en yumuşak (soluk kalem için)."""
    chans = [to_gray(img)] if (gray or img.ndim == 2) else list(cv2.split(ensure_bgr(img)))
    h, w = chans[0].shape
    k = max(7, int(max(h, w) * 0.008) | 1)
    se = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k))
    strength = float(np.clip(strength, 0, 1))
    lo = 70 + 40 * strength
    hi = 238 - 13 * strength
    gam = 1.0 + 0.3 * strength
    lut = np.clip((np.arange(256, dtype=np.float32) - lo) * 255.0 / (hi - lo), 0, 255)
    lut = (255 * (lut / 255) ** gam).astype(np.uint8)
    out = []
    for c in chans:
        bg = cv2.dilate(c, se)
        bg = cv2.GaussianBlur(bg, (0, 0), k * 0.5)
        bg = np.maximum(bg, 30)
        norm = cv2.divide(c, bg, scale=255)
        out.append(cv2.LUT(norm, lut))
    return out[0] if len(out) == 1 else cv2.merge(out)

def trim_border(img: np.ndarray, frac: float = 0.006) -> np.ndarray:
    h, w = img.shape[:2]
    dx, dy = int(w * frac), int(h * frac)
    if w - 2 * dx < 16 or h - 2 * dy < 16:
        return img
    return img[dy:h - dy, dx:w - dx]


# ---------------------------------------------------------------- ana işlem

# kağıt türüne göre tablo çevresine bırakılacak pay (tablo boyutuna oranla)
MARGINS = {
    "sefer": dict(top=0.17, bottom=0.11, left=0.045, right=0.045),   # üstte isim, altta imza/isim
    "belge": dict(top=0.05, bottom=0.05, left=0.04, right=0.04),
}


def detect_crop(img: np.ndarray, kind: str = "sefer") -> tuple[np.ndarray | None, int, str]:
    """Otomatik kırpma dörtgeni (kaynak koordinatında, dik konuma göre sıralı), dönüş ve yöntem.
    Dönen dörtgenin 0. köşesi çıktının sol-üst köşesi olur; dönüş zaten içine işlenmiştir."""
    img = ensure_bgr(img)
    q, method = None, "none"
    if kind == "sefer":
        try:
            q, _info = find_grid_quad(img)
            method = "grid"
        except Exception:
            q = None
        if q is None:
            try:
                q, _ = find_paper(img)
                method = "paper"
            except Exception:
                q = None
        if q is None:
            try:
                q, _ = find_content_quad(img)
                method = "content"
            except Exception:
                q = None
    else:
        pq = cq = None
        try:
            pq, _ = find_paper(img)
        except Exception:
            pq = None
        try:
            cq, _ = find_content_quad(img)
        except Exception:
            cq = None
        if pq is not None and cq is not None:
            # kağıt, yazı bloğuna göre çok büyükse büyük ihtimalle masa/klavyeyle birleşmiştir
            pa, ca = cv2.contourArea(pq), cv2.contourArea(cq)
            if pa <= ca * 3.0:
                q, method = pq, "paper"
            else:
                q, method = cq, "content"
        elif pq is not None:
            q, method = pq, "paper"
        elif cq is not None:
            q, method = cq, "content"
    if q is None:
        return None, 0, "none"
    tight = to_gray(warp_quad(img, q, 1400))
    k = auto_orientation(tight, kind)
    q = np.roll(order_quad(q), k // 90, axis=0)   # q[0] artık çıktının sol-üstü
    if method == "grid":
        q = expand_quad_oriented(q, **MARGINS["sefer"])
    elif method == "content":
        q = expand_quad_oriented(q, **MARGINS["belge"])
    return q.astype(np.float32), k, method

def expand_quad_oriented(q: np.ndarray, top: float, bottom: float, left: float, right: float) -> np.ndarray:
    """Sıralaması korunmuş (q[0]=çıktının sol-üstü) dörtgeni genişlet."""
    W = max(1.0, (np.linalg.norm(q[1] - q[0]) + np.linalg.norm(q[2] - q[3])) / 2)
    H = max(1.0, (np.linalg.norm(q[3] - q[0]) + np.linalg.norm(q[2] - q[1])) / 2)
    M = cv2.getPerspectiveTransform(np.float32([[0, 0], [W, 0], [W, H], [0, H]]), q.astype(np.float32))
    ex = np.float32([[-left * W, -top * H], [W * (1 + right), -top * H],
                     [W * (1 + right), H * (1 + bottom)], [-left * W, H * (1 + bottom)]])
    return cv2.perspectiveTransform(ex.reshape(-1, 1, 2), M).reshape(4, 2)


def warp_oriented(img: np.ndarray, q: np.ndarray, max_long: int = 2400) -> np.ndarray:
    """q[0]→sol-üst, q[1]→sağ-üst, q[2]→sağ-alt, q[3]→sol-alt olacak şekilde düzleştir."""
    q = np.asarray(q, np.float32).reshape(4, 2)
    wt = (np.linalg.norm(q[1] - q[0]) + np.linalg.norm(q[2] - q[3])) / 2
    ht = (np.linalg.norm(q[3] - q[0]) + np.linalg.norm(q[2] - q[1])) / 2
    sc = min(1.0, max_long / max(wt, ht, 1))
    W, H = max(8, int(round(wt * sc))), max(8, int(round(ht * sc)))
    M = cv2.getPerspectiveTransform(q, np.float32([[0, 0], [W - 1, 0], [W - 1, H - 1], [0, H - 1]]))
    return cv2.warpPerspective(ensure_bgr(img), M, (W, H), flags=cv2.INTER_AREA if sc < 1 else cv2.INTER_CUBIC,
                               borderMode=cv2.BORDER_CONSTANT, borderValue=(255, 255, 255))


def full_quad(img: np.ndarray, rotation: int = 0) -> np.ndarray:
    """Tüm görüntüyü kapsayan, istenen dönüşe göre sıralı dörtgen."""
    h, w = img.shape[:2]
    q = np.float32([[0, 0], [w - 1, 0], [w - 1, h - 1], [0, h - 1]])
    return np.roll(q, (rotation // 90) % 4, axis=0)


def rotate_quad(q: np.ndarray, deg: int) -> np.ndarray:
    """Çıktıyı saat yönünde deg kadar döndürmek = köşe sırasını kaydırmak."""
    return np.roll(np.asarray(q, np.float32).reshape(4, 2), (deg // 90) % 4, axis=0)


def process_sheet(img: np.ndarray, kind: str = "sefer", gray: bool = True,
                  quad: np.ndarray | None = None, auto_crop: bool = True,
                  max_long: int = 2200) -> SheetResult:
    """Bir fotoğrafı/sayfayı işle.

    kind: "sefer" (yatay sevk kağıdı) veya "belge" (irsaliye vb.)
    quad: elle/önceden belirlenmiş, sıralı kırpma dörtgeni (kaynak ölçeğinde). Verilirse
          otomatik tespit atlanır; q[0] çıktının sol-üst köşesidir.
    auto_crop: False ise kırpma yapılmaz (yalnızca döndürme + beyazlatma).
    """
    img = ensure_bgr(img)
    notes = []
    found = False
    rot = 0
    try:
        if quad is not None:
            q = np.asarray(quad, np.float32).reshape(4, 2)
            found = True
        elif auto_crop:
            q, rot, method = detect_crop(img, kind)
            if q is None:
                g, _ = resize_long(to_gray(img), 1400)
                rot = auto_orientation(g, kind)
                q = full_quad(img, rot)
                notes.append("Kağıt otomatik bulunamadı – tüm fotoğraf kullanıldı")
            else:
                found = True
        else:
            g, _ = resize_long(to_gray(img), 1400)
            rot = auto_orientation(g, kind)
            q = full_quad(img, rot)
        paper = warp_oriented(img, q, max_long)
    except Exception as e:  # güvenlik: asla görüntü kaybetme
        q = full_quad(img, 0)
        paper, _ = resize_long(img, max_long)
        notes.append(f"Kırpma hatası: {e}")
        found = False
    out = whiten(paper, gray=gray)
    return SheetResult(out, q, found, rot, notes)
