# -*- coding: utf-8 -*-
"""
winapi.py —— 和 Windows 打交道的底座

只做四件事：
  1. 找游戏窗口、拿客户区尺寸
  2. 抓图（PrintWindow，窗口被挡住也能抓到）
  3. 点鼠标（SendInput，会移动真实光标）
  4. 把游戏窗口顶到前台

约定：所有坐标都是**客户区坐标**，原点是客户区左上角。
    这样游戏窗口挪位置、换显示器都不影响标定结果。
"""

import ctypes
import time
from ctypes import wintypes as wt

user32 = ctypes.WinDLL("user32", use_last_error=True)
gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

PW_RENDERFULLCONTENT = 0x00000002

MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
MOUSEEVENTF_RIGHTDOWN = 0x0008
MOUSEEVENTF_RIGHTUP = 0x0010


class POINT(ctypes.Structure):
    _fields_ = [("x", wt.LONG), ("y", wt.LONG)]


class RECT(ctypes.Structure):
    _fields_ = [("left", wt.LONG), ("top", wt.LONG),
                ("right", wt.LONG), ("bottom", wt.LONG)]


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [("biSize", wt.DWORD), ("biWidth", wt.LONG), ("biHeight", wt.LONG),
                ("biPlanes", wt.WORD), ("biBitCount", wt.WORD),
                ("biCompression", wt.DWORD), ("biSizeImage", wt.DWORD),
                ("biXPelsPerMeter", wt.LONG), ("biYPelsPerMeter", wt.LONG),
                ("biClrUsed", wt.DWORD), ("biClrImportant", wt.DWORD)]


WNDENUMPROC = ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)


def dpi_aware():
    """必须在建窗口 / 抓图之前调用，否则高 DPI 下坐标全偏。"""
    try:
        user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
        return
    except Exception:
        pass
    try:
        user32.SetProcessDPIAware()
    except Exception:
        pass


# ------------------------------------------------------------------ 窗口
def window_title(hwnd):
    n = user32.GetWindowTextLengthW(hwnd)
    if n <= 0:
        return ""
    buf = ctypes.create_unicode_buffer(n + 1)
    user32.GetWindowTextW(hwnd, buf, n + 1)
    return buf.value


def window_exstyle(hwnd):
    return user32.GetWindowLongW(hwnd, -20) & 0xffffffff


def list_windows():
    out = []

    def cb(hwnd, _):
        if user32.IsWindowVisible(hwnd):
            t = window_title(hwnd)
            if t:
                r = RECT()
                user32.GetWindowRect(hwnd, ctypes.byref(r))
                out.append({"hwnd": hwnd, "title": t,
                            "x": r.left, "y": r.top,
                            "w": r.right - r.left, "h": r.bottom - r.top,
                            "topmost": bool(window_exstyle(hwnd) & 0x00000008)})
        return True

    user32.EnumWindows(WNDENUMPROC(cb), 0)
    return out


def find_game(keywords):
    """按标题关键字找游戏窗口，找不到返回 None。

    跳过客户区过小 / 最小化的窗口，避免把同名的资源管理器、助手窗口误认成游戏。
    """
    kws = [k.lower() for k in keywords if k]
    for w in list_windows():
        if w["w"] < 120 or w["h"] < 120:
            continue
        low = w["title"].lower()
        for k in kws:
            if k in low:
                return w["hwnd"]
    return None


def client_size(hwnd):
    r = RECT()
    user32.GetClientRect(hwnd, ctypes.byref(r))
    return r.right - r.left, r.bottom - r.top


def is_foreground(hwnd):
    return user32.GetForegroundWindow() == hwnd


def to_foreground(hwnd):
    """把窗口顶到前台。失败会重试一次，仍失败返回 False。"""
    if is_foreground(hwnd):
        return True
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, 9)      # SW_RESTORE
        time.sleep(0.2)
    user32.SetForegroundWindow(hwnd)
    time.sleep(0.12)
    if is_foreground(hwnd):
        return True
    # 有些情况下 SetForegroundWindow 被系统拒绝，用一次最小化再还原绕过
    user32.ShowWindow(hwnd, 6)          # SW_MINIMIZE
    time.sleep(0.1)
    user32.ShowWindow(hwnd, 9)
    user32.SetForegroundWindow(hwnd)
    time.sleep(0.15)
    return is_foreground(hwnd)


def focus_window(hwnd):
    """把窗口顶到前台，并把**键盘焦点**也交给它。

    SetForegroundWindow 常常只改前台窗口，输入焦点还留在别的窗口上，
    结果 Tab / Esc 发过去没反应。借前台线程的输入队列（AttachThreadInput）
    再 SetFocus，才能把焦点真正抢过来。
    """
    to_foreground(hwnd)
    cur = kernel32.GetCurrentThreadId()
    tids = set()
    for w in (user32.GetForegroundWindow(), hwnd):
        tid = user32.GetWindowThreadProcessId(w, None)
        if tid and tid != cur:
            tids.add(tid)
    attached = [t for t in tids if user32.AttachThreadInput(cur, t, True)]
    try:
        user32.SetForegroundWindow(hwnd)
        user32.SetFocus(hwnd)
    finally:
        for t in attached:
            user32.AttachThreadInput(cur, t, False)
    return is_foreground(hwnd)


# ------------------------------------------------------------------ 抓图
def capture(hwnd):
    """抓客户区，返回 PIL.Image（RGB）。失败抛 RuntimeError。"""
    from PIL import Image

    w, h = client_size(hwnd)
    if w <= 0 or h <= 0:
        raise RuntimeError("客户区尺寸为 0，窗口可能已最小化")

    hdc_win = user32.GetDC(hwnd)
    hdc_mem = gdi32.CreateCompatibleDC(hdc_win)
    hbmp = gdi32.CreateCompatibleBitmap(hdc_win, w, h)
    old = gdi32.SelectObject(hdc_mem, hbmp)
    try:
        ok = user32.PrintWindow(hwnd, hdc_mem, PW_RENDERFULLCONTENT)

        bmi = BITMAPINFOHEADER()
        bmi.biSize = ctypes.sizeof(BITMAPINFOHEADER)
        bmi.biWidth = w
        bmi.biHeight = -h               # 负数 = 自上而下，省一次翻转
        bmi.biPlanes = 1
        bmi.biBitCount = 32
        bmi.biCompression = 0           # BI_RGB

        buf = ctypes.create_string_buffer(w * h * 4)
        got = gdi32.GetDIBits(hdc_mem, hbmp, 0, h, buf,
                              ctypes.byref(bmi), 0)
        if got != h:
            raise RuntimeError("GetDIBits 取回 %d 行，期望 %d 行" % (got, h))

        img = Image.frombuffer("RGBA", (w, h), buf.raw, "raw", "BGRA", 0, 1)
        img = img.convert("RGB")
        return img
    finally:
        gdi32.SelectObject(hdc_mem, old)
        gdi32.DeleteObject(hbmp)
        gdi32.DeleteDC(hdc_mem)
        user32.ReleaseDC(hwnd, hdc_win)


def screen_nonblack(img):
    """粗判抓图是不是黑屏，返回非黑像素占比。Unity 有时 PrintWindow 拿不到画面。"""
    try:
        import numpy as np
        a = np.asarray(img.convert("L"), dtype="uint8")
        if a.size == 0:
            return 0.0
        return float((a > 12).mean())
    except Exception:
        return 1.0


# ------------------------------------------------------------------ 鼠标
def cursor_pos():
    p = POINT()
    user32.GetCursorPos(ctypes.byref(p))
    return p.x, p.y


def set_cursor_pos(x, y):
    user32.SetCursorPos(int(x), int(y))


def client_to_screen(hwnd, x, y):
    p = POINT(int(x), int(y))
    user32.ClientToScreen(hwnd, ctypes.byref(p))
    return p.x, p.y


def screen_to_client(hwnd, x, y):
    p = POINT(int(x), int(y))
    user32.ScreenToClient(hwnd, ctypes.byref(p))
    return p.x, p.y


def click(hwnd, x, y, button="left"):
    """真实点击。会移动光标。调用前请确保窗口在前台。"""
    sx, sy = client_to_screen(hwnd, x, y)
    set_cursor_pos(sx, sy)
    time.sleep(0.03)
    if button == "right":
        down, up = MOUSEEVENTF_RIGHTDOWN, MOUSEEVENTF_RIGHTUP
    else:
        down, up = MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP
    user32.mouse_event(down, 0, 0, 0, 0)
    time.sleep(0.04)
    user32.mouse_event(up, 0, 0, 0, 0)


def drag(hwnd, x1, y1, x2, y2, steps=12):
    """按住拖拽。腐蚀如果是拖进去的，用这个。"""
    sx1, sy1 = client_to_screen(hwnd, x1, y1)
    sx2, sy2 = client_to_screen(hwnd, x2, y2)
    set_cursor_pos(sx1, sy1)
    time.sleep(0.05)
    user32.mouse_event(MOUSEEVENTF_LEFTDOWN, 0, 0, 0, 0)
    time.sleep(0.06)
    for i in range(1, steps + 1):
        set_cursor_pos(sx1 + (sx2 - sx1) * i / steps,
                       sy1 + (sy2 - sy1) * i / steps)
        time.sleep(0.012)
    time.sleep(0.06)
    user32.mouse_event(MOUSEEVENTF_LEFTUP, 0, 0, 0, 0)


def release_mouse():
    """兜底：任何退出路径都要调一次，防止卡在按下状态。"""
    for _ in range(2):
        user32.mouse_event(MOUSEEVENTF_LEFTUP, 0, 0, 0, 0)
        user32.mouse_event(MOUSEEVENTF_RIGHTUP, 0, 0, 0, 0)
        time.sleep(0.02)
