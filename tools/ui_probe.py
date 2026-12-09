# -*- coding: utf-8 -*-
"""开发辅助：模拟一次启动，检查窗口是否可见、在最前、尺寸正确。

用法：.venv\\Scripts\\python.exe tools\\ui_probe.py
检查完自动关窗，不写真实 config.json。
"""
import ctypes
import os
import shutil
import sys
from ctypes import wintypes

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.chdir(ROOT)

import winapi  # noqa: E402

winapi.dpi_aware()

import tbh_helper  # noqa: E402

_CFG = os.path.join(os.environ.get("TEMP", ROOT), "tbh_probe_config.json")
if os.path.exists(_CFG):
    os.remove(_CFG)
_real = os.path.join(ROOT, "config.json")
if os.path.exists(_real):
    shutil.copy(_real, _CFG)
tbh_helper.cfgmod.CONFIG_PATH = _CFG

u = ctypes.windll.user32
fails = []


def check(ok, msg):
    print(("PASS  " if ok else "FAIL  ") + msg)
    if not ok:
        fails.append(msg)


app = tbh_helper.App()


def probe():
    # 刚启动时其它程序可能又抢到前面（比如终端），这里再拎一次，
    # 检查「拎到最前」这个动作本身有效。
    app._raise_window()
    app.update_idletasks()
    hwnd = app._hwnd()
    r = wintypes.RECT()
    u.GetWindowRect(hwnd, ctypes.byref(r))
    w, h = r.right - r.left, r.bottom - r.top

    check(bool(u.IsWindowVisible(hwnd)), "window is visible (IsWindowVisible)")
    check(not u.IsIconic(hwnd), "window is not minimized")
    check((w, h) == (420, 840), "window size is 420x840 (got %dx%d)" % (w, h))

    # 窗口中心不落在屏幕外
    vx, vy = u.GetSystemMetrics(76), u.GetSystemMetrics(77)
    vw, vh = u.GetSystemMetrics(78), u.GetSystemMetrics(79)
    cx, cy = r.left + w // 2, r.top + h // 2
    check(vx <= cx <= vx + vw and vy <= cy <= vy + vh,
          "window center on screen (%d,%d)" % (cx, cy))

    # 启动后应该排到普通窗口的最前面：上面只允许有「置顶」窗口
    GWL_EXSTYLE, WS_EX_TOPMOST = -20, 0x00000008

    def title(h):
        n = u.GetWindowTextLengthW(h)
        b = ctypes.create_unicode_buffer(n + 2)
        u.GetWindowTextW(h, b, n + 1)
        c = ctypes.create_unicode_buffer(256)
        u.GetClassNameW(h, c, 256)
        return "%s [%s]" % (b.value, c.value)

    prev = u.GetWindow(hwnd, 3)  # GW_HWNDPREV
    above = []
    while prev:
        if u.IsWindowVisible(prev) and not u.GetWindow(prev, 4):  # GW_OWNER
            ex = u.GetWindowLongW(prev, GWL_EXSTYLE)
            if not ex & WS_EX_TOPMOST:
                above.append(title(prev))
        prev = u.GetWindow(prev, 3)
    check(not above, "front of normal windows (non-topmost above: %s)"
          % ("; ".join(above) or "none"))

    ours = u.GetWindowLongW(hwnd, GWL_EXSTYLE)
    check(not ours & WS_EX_TOPMOST,
          "not stuck topmost when 置顶 is off")

    # 圆角 + 不透明：直接看屏幕上窗口左上角那一块
    from PIL import ImageGrab
    page = (246, 247, 249)  # PAL_LIGHT["page"]
    shot = ImageGrab.grab(bbox=(r.left - 4, r.top - 4,
                                r.left + 60, r.top + 460)).convert("RGB")
    outside = shot.getpixel((0, 0))          # 窗口外面的桌面
    corner = shot.getpixel((4, 4))           # 窗口最角上
    inside = shot.getpixel((4 + 2, 4 + 424))  # 窗口左边缘的空白处

    def near(a, b, tol=3):
        return all(abs(x - y) <= tol for x, y in zip(a, b))

    check(near(corner, outside),
          "corner is cut (outside %s, corner %s)" % (outside, corner))
    check(inside == page,
          "background fully opaque (inside %s, page %s)" % (inside, page))

    print("\n%d failed" % len(fails))
    app.on_close()
    sys.exit(1 if fails else 0)


app.after(1400, probe)
app.mainloop()
