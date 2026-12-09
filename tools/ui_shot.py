# -*- coding: utf-8 -*-
"""开发辅助：开一次真实窗口，截一张图后自动关闭。

用法（在项目根目录）：
    .venv\\Scripts\\python.exe tools\\ui_shot.py [light|dark]

截图存到 assets/debug_ui.png，用于核对界面效果。
"""
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.chdir(ROOT)

import winapi  # noqa: E402

winapi.dpi_aware()

import tbh_helper  # noqa: E402
from PIL import ImageGrab  # noqa: E402

OUT = os.path.join(ROOT, "assets", "debug_ui.png")
THEME = sys.argv[1] if len(sys.argv) > 1 else "light"

# 截图用临时配置，别把真实 config.json 写脏（但沿用你现在的设置值）
_CFG = os.path.join(os.environ.get("TEMP", ROOT), "tbh_shot_config.json")
if os.path.exists(_CFG):
    os.remove(_CFG)
_real = os.path.join(ROOT, "config.json")
if os.path.exists(_real):
    import shutil
    shutil.copy(_real, _CFG)
tbh_helper.cfgmod.CONFIG_PATH = _CFG

if THEME == "dark":
    _load = tbh_helper.cfgmod.load

    def _dark_load(path=None):
        cfg = _load(path)
        cfg["window"]["theme"] = "dark"
        return cfg

    tbh_helper.cfgmod.load = _dark_load

app = tbh_helper.App()
app._move_to(80, 40)
app.attributes("-alpha", 1.0)
app.attributes("-topmost", True)
app.lift()


def demo():
    """塞一组假数据，方便看满状态下的排版。"""
    app._poll = 231
    app.poll_val.configure(text="231")
    app.delta_lbl.configure(text="较上次 -38")
    app.time_lbl.configure(text="01:12:38")
    app._show_stats({"chests": 12, "corrupt_gain": 48, "corrupt_runs": 3})
    app._set_mode("监控中")
    app._draw_bar()
    app.logbox.configure(state="normal")
    for ts, text, tag in (
            ("12:04:11", "开始 自动挂机", "ok"),
            ("12:05:02", "污染度 214，继续挂机", "info"),
            ("12:06:40", "宝箱已开 ×1", "ok"),
            ("12:08:19", "低于阈值，去腐蚀装备", "warn"),
            ("12:09:55", "污染度 231，继续挂机", "info")):
        app.logbox.insert("end", "%s  %s\n" % (ts, text), tag)
    app.logbox.see("end")
    app.logbox.configure(state="disabled")


def grab_window(hwnd, flag=2):
    """直接让窗口自己画一遍，不受别的窗口遮挡影响。"""
    import ctypes
    from ctypes import wintypes
    from PIL import Image

    u = ctypes.windll.user32
    g = ctypes.windll.gdi32
    rect = wintypes.RECT()
    u.GetWindowRect(hwnd, ctypes.byref(rect))
    w = rect.right - rect.left
    h = rect.bottom - rect.top

    hdc = u.GetWindowDC(hwnd)
    mdc = g.CreateCompatibleDC(hdc)
    bmp = g.CreateCompatibleBitmap(hdc, w, h)
    old = g.SelectObject(mdc, bmp)
    u.PrintWindow(hwnd, mdc, flag)

    class BIH(ctypes.Structure):
        _fields_ = [("biSize", wintypes.DWORD), ("biWidth", wintypes.LONG),
                    ("biHeight", wintypes.LONG), ("biPlanes", wintypes.WORD),
                    ("biBitCount", wintypes.WORD), ("biCompression", wintypes.DWORD),
                    ("biSizeImage", wintypes.DWORD),
                    ("biXPelsPerMeter", wintypes.LONG),
                    ("biYPelsPerMeter", wintypes.LONG),
                    ("biClrUsed", wintypes.DWORD),
                    ("biClrImportant", wintypes.DWORD)]

    bi = BIH()
    bi.biSize = ctypes.sizeof(BIH)
    bi.biWidth = w
    bi.biHeight = -h
    bi.biPlanes = 1
    bi.biBitCount = 32
    bi.biCompression = 0
    buf = ctypes.create_string_buffer(w * h * 4)
    g.GetDIBits(mdc, bmp, 0, h, buf, ctypes.byref(bi), 0)

    g.SelectObject(mdc, old)
    g.DeleteObject(bmp)
    g.DeleteDC(mdc)
    u.ReleaseDC(hwnd, hdc)

    return Image.frombuffer("RGBA", (w, h), buf, "raw", "BGRA", 0, 1).convert("RGB")


def capture():
    try:
        demo()
        app.update_idletasks()
        app.update()

        img = None
        for hwnd in (app.winfo_id(), app._hwnd()):
            for flag in (0, 2):
                try:
                    shot = grab_window(hwnd, flag)
                except Exception:
                    continue
                if shot.getextrema() != ((0, 0), (0, 0), (0, 0)):
                    img = shot
                    break
            if img is not None:
                break

        if img is None:
            # 兜底：把窗口顶到最前，直接截屏幕
            import ctypes
            from ctypes import wintypes
            u = ctypes.windll.user32
            hwnd = app._hwnd()
            u.ShowWindow(hwnd, 5)
            u.BringWindowToTop(hwnd)
            u.SetForegroundWindow(hwnd)
            app.update()
            time.sleep(0.4)
            app.update()
            r = wintypes.RECT()
            u.GetWindowRect(hwnd, ctypes.byref(r))
            img = ImageGrab.grab(bbox=(r.left, r.top, r.right, r.bottom))

        img.save(OUT)
        print("saved", OUT, img.size)
    finally:
        app.on_close()


app.after(1200, capture)
app.mainloop()
