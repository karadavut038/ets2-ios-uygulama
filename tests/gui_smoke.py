"""Arayüzü gerçekten açıp ana akışları çalıştıran duman testi (Xvfb / Windows'ta çalışır)."""
import os, sys, time, shutil, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import tkinter as tk
from pdfkucult import app as A

SHOT = os.environ.get("SHOT_DIR")
def shot(root, name):
    if not SHOT:
        return
    root.update(); time.sleep(0.3); root.update()
    try:
        from PIL import ImageGrab
        x, y, w, h = root.winfo_rootx(), root.winfo_rooty(), root.winfo_width(), root.winfo_height()
        ImageGrab.grab(bbox=(x, y, x + w, y + h), xdisplay=os.environ.get("DISPLAY") if sys.platform.startswith("linux") else None).save(os.path.join(SHOT, name))
    except Exception as e:
        print("ekran görüntüsü alınamadı:", e)

def pump(root, cond, timeout=300):
    t = time.time()
    while not cond():
        root.update(); time.sleep(0.03)
        if time.time() - t > timeout:
            raise TimeoutError("zaman aşımı")

def main(inputs, workdir):
    logpath = A.setup_logging()
    root = A.TkinterDnD.Tk() if A.DND_OK else tk.Tk()
    errors = []
    root.report_callback_exception = lambda e, v, tb: errors.append(repr(v))
    app = A.App(root, logpath)
    A.messagebox.showinfo = lambda *a, **k: print("INFO:", a[1] if len(a) > 1 else a)
    A.messagebox.showwarning = lambda *a, **k: print("UYARI:", a[1] if len(a) > 1 else a)
    A.messagebox.showerror = lambda *a, **k: errors.append(a[1] if len(a) > 1 else a)
    A.messagebox.askyesno = lambda *a, **k: True
    root.update()
    shot(root, "1_bos.png")
    app.v_dir.set(workdir)
    app.add_paths(inputs)
    pump(root, lambda: not app.busy)
    n = len(app.session.sheets)
    print("kağıt:", n)
    assert n > 0, "kağıt eklenmedi"
    shot(root, "2_onizleme.png")
    sh = app.session.sheets[0]
    app.rotate(sh); app.rotate(sh); app.rotate(sh); app.rotate(sh)
    app.move(app.session.sheets[1], -1) if n > 1 else None
    # köşe düzenleyici
    src = app.session.load_source(sh)
    ed = A.CornerEditor(root, src, sh.quad, sh.ref.label, lambda q: app.session.set_quad(sh, q, src))
    root.update(); shot(ed, "3_koseler.png") if SHOT else None
    ed.rot(); ed.rot(); ed.rot(); ed.rot(); ed.auto(); ed.apply()
    app.update_card_image(sh)
    app.preview(sh); root.update()
    for w in root.winfo_children():
        if isinstance(w, tk.Toplevel):
            w.destroy()
    app.remove(app.session.sheets[-1]); n -= 1
    app.v_per.set("4")
    app.go(); pump(root, lambda: not app.busy)
    assert app.last_outputs and all(os.path.exists(p) for p in app.last_outputs), "çıktı yok"
    assert all(os.path.dirname(p) == os.path.abspath(workdir) for p in app.last_outputs), "yanlış klasör"
    print("çıktı:", app.last_outputs, [os.path.getsize(p) for p in app.last_outputs])
    shot(root, "4_kaydedildi.png")
    # renk ve tür değişimi (yeniden işleme)
    app.v_gray.set(False); app.gray_changed(); pump(root, lambda: not app.busy)
    app.v_mode.set("belge"); app.mode_changed(); pump(root, lambda: not app.busy)
    assert len(app.session.sheets) == n
    # genel mod
    app.v_mode.set("genel"); app.mode_changed()
    pdfs = [p for p in inputs if p.lower().endswith(".pdf")]
    app.add_paths(pdfs); root.update()
    app.go(); pump(root, lambda: not app.busy)
    shot(root, "5_genel.png")
    print("genel çıktı:", app.last_outputs)
    assert app.last_outputs and all(os.path.exists(p) for p in app.last_outputs), "genel çıktı yok"
    assert all(os.path.dirname(p) == os.path.abspath(workdir) for p in app.last_outputs), "yanlış klasör"
    app.v_mode.set("sefer"); app.mode_changed(); pump(root, lambda: not app.busy)
    app.clear(); root.update()
    app.on_close()
    if errors:
        print("HATALAR:", errors); return 1
    print("GUI TESTİ BAŞARILI"); return 0

if __name__ == "__main__":
    sys.exit(main(sys.argv[2:], sys.argv[1]))
