# -*- coding: utf-8 -*-
"""
TBH小助手 —— 主程序

竖屏小窗，挂在游戏旁边。自动看污染度、腐蚀装备、刷装备、回瘟疫、开宝箱。
界面识别不再写死坐标：截图后用 OCR 找标题 / 标签 / 按钮，按找到的位置点。

界面用 customtkinter 绘制：无系统标题栏（顶栏自己拖），
浅色/深色主题在 config.json 的 window.theme 里切换。

热键：F10 暂停 / F9 停止。
"""

import os
import queue
import sys
import threading
import time
import tkinter as tk
import traceback

import customtkinter as ctk

import config as cfgmod
import engine as engmod
import hotkeys
import vision
import winapi

ROOT = os.path.dirname(os.path.abspath(__file__))
DIGIT_PATH = os.path.join(ROOT, "assets", "digit_templates")
ERROR_LOG = os.path.join(ROOT, "error.log")


HWND_TOP, HWND_TOPMOST, HWND_NOTOPMOST = 0, -1, -2


def win_setpos(hwnd, after, x, y, cx, cy, flags):
    """SetWindowPos 的薄封装。

    ctypes 默认把 Python int 按 32 位传，HWND_TOPMOST(-1) 会被零扩展成
    0x00000000FFFFFFFF，调用直接失败（错误 1400）。这里显式声明 argtypes，
    after 用真正的 64 位句柄传。
    """
    import ctypes
    from ctypes import wintypes
    u = ctypes.windll.user32
    u.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND,
                               ctypes.c_int, ctypes.c_int,
                               ctypes.c_int, ctypes.c_int, ctypes.c_uint]
    u.SetWindowPos.restype = wintypes.BOOL
    return bool(u.SetWindowPos(wintypes.HWND(hwnd), wintypes.HWND(after),
                               int(x), int(y), int(cx), int(cy), flags))


def round_window(hwnd, radius=20):
    """给无边框窗口裁圆角。

    Win11 的 DWM 圆角（DWMWA_WINDOW_CORNER_PREFERENCE）半径是系统定死的
    （100% 缩放下约 8px，边缘抗锯齿），和设计稿的 20px 差太多；这里直接用
    SetWindowRgn 裁一个 radius 的圆角矩形，形状跟设计稿一致。
    """
    import ctypes
    from ctypes import wintypes
    u = ctypes.windll.user32
    g = ctypes.windll.gdi32
    r = wintypes.RECT()
    u.GetWindowRect(hwnd, ctypes.byref(r))
    w, h = r.right - r.left, r.bottom - r.top
    if w <= 0 or h <= 0:
        return False
    # CreateRoundRectRgn 的椭圆宽高是直径，所以传 radius*2
    rgn = g.CreateRoundRectRgn(0, 0, w + 1, h + 1, radius * 2, radius * 2)
    if not rgn:
        return False
    # 成功后区域归系统所有，不要再 DeleteObject
    return bool(u.SetWindowRgn(hwnd, rgn, True))


def log_exception(exc_type, exc_value, exc_tb):
    """pythonw 下没有控制台，异常写进 error.log，别变成「点了没反应」。"""
    try:
        with open(ERROR_LOG, "a", encoding="utf-8") as f:
            f.write(time.strftime("[%Y-%m-%d %H:%M:%S] "))
            traceback.print_exception(exc_type, exc_value, exc_tb, file=f)
    except Exception:
        pass

UI_F = "Microsoft YaHei UI"
MONO = "Consolas"

# ---- 配色（浅色为默认，深色同结构）
PAL_LIGHT = {
    "page": "#F6F7F9", "card": "#FFFFFF", "soft": "#F1F2F5", "inset": "#ECEEF2",
    "line": "#E7E8EC", "line2": "#D8DAE0",
    "ink": "#18181D", "ink2": "#5B5F69", "ink3": "#8D919B",
    "accent": "#0F9D78", "accent_hi": "#0C8A69", "accent_ink": "#FFFFFF",
    "accent_soft": "#E6F6F0", "accent_text": "#0A7D5F",
    "danger": "#CF4545", "danger_soft": "#FCECEC", "danger_line": "#F3D3D3",
    "amber": "#C4871A", "amber_soft": "#FDF3E0",
    "log_dim": "#4E5158",
}

PAL_DARK = {
    "page": "#121317", "card": "#1B1D22", "soft": "#23252B", "inset": "#191B20",
    "line": "#2A2D34", "line2": "#393D46",
    "ink": "#ECEEF2", "ink2": "#A4A9B4", "ink3": "#71767F",
    "accent": "#19B981", "accent_hi": "#22C98E", "accent_ink": "#08120E",
    "accent_soft": "#16322A", "accent_text": "#4ADCAA",
    "danger": "#E06060", "danger_soft": "#2A1A1C", "danger_line": "#4A2A2E",
    "amber": "#E0A53C", "amber_soft": "#2E2415",
    "log_dim": "#6B7078",
}

RARITY_COLORS = {"灰": "#8B8579", "绿": "#6E9B5E", "蓝": "#5C8BB8",
                 "金": "#D4A53A", "红": "#B8502C"}

FARM_DIFFS = ["普通", "噩梦", "地狱", "折磨"]
PLAGUE_DIFFS = ["噩梦", "地狱", "折磨"]
CHAPTERS = ["第1章", "第2章", "第3章"]


def stage_values(chapter):
    """关卡下拉只放本章的 10 关：1-1..1-10 / 2-1..2-10 / 3-1..3-10。"""
    return ["%d-%d" % (int(chapter), s) for s in range(1, 11)]


def px(size, weight="normal", family=UI_F):
    """负数字号 = 像素，避免高 DPI 下点值被放大。"""
    return ctk.CTkFont(family=family, size=-int(size), weight=weight)


def mix(c1, c2, t):
    """把颜色 c1 按比例 t 混向 c2，用来做胶囊/淡淡的高亮底。"""
    try:
        a = tuple(int(c1[i:i + 2], 16) for i in (1, 3, 5))
        b = tuple(int(c2[i:i + 2], 16) for i in (1, 3, 5))
        return "#%02X%02X%02X" % tuple(
            int(round(a[i] + (b[i] - a[i]) * t)) for i in range(3))
    except Exception:
        return c2


class NumberField(ctk.CTkFrame):
    """[-] 数值 [+]，数字也可以直接改。"""

    def __init__(self, parent, value, lo, hi, step, pal, command=None,
                 width=38, height=34, font_size=14):
        super().__init__(parent, fg_color=pal["soft"], corner_radius=10,
                         border_width=1, border_color=pal["line"], height=height)
        self.pal = pal
        self.lo, self.hi, self.step = lo, hi, step
        self.command = command
        self.var = tk.StringVar(value=str(value))

        self._btn("−", -1, 28).pack(side="left", padx=(2, 0), pady=2)
        self.entry = ctk.CTkEntry(self, textvariable=self.var, width=width,
                                  height=height - 8, corner_radius=7,
                                  fg_color=pal["soft"], border_width=0,
                                  text_color=pal["ink"], justify="center",
                                  font=px(font_size, "bold", MONO))
        self.entry.pack(side="left", pady=2)
        self.entry.bind("<Return>", self._commit)
        self.entry.bind("<FocusOut>", self._commit)
        self._btn("+", 1, 28).pack(side="left", padx=(0, 2), pady=2)

    def _btn(self, text, sign, size):
        return ctk.CTkButton(self, text=text, width=size, height=size,
                             corner_radius=7, fg_color="transparent",
                             hover_color=self.pal["inset"],
                             text_color=self.pal["ink2"],
                             font=px(15, "bold", MONO),
                             command=lambda: self.bump(sign))

    def bump(self, sign):
        try:
            v = int(self.var.get())
        except Exception:
            v = self.lo
        v = max(self.lo, min(self.hi, v + sign * self.step))
        self.var.set(str(v))
        self._fire()

    def _commit(self, _=None):
        try:
            v = int(self.var.get())
        except Exception:
            v = self.lo
        v = max(self.lo, min(self.hi, v))
        self.var.set(str(v))
        self._fire()

    def _fire(self):
        if self.command:
            self.command(self.get())

    def get(self):
        try:
            return int(self.var.get())
        except Exception:
            return self.lo

    def set(self, v):
        self.var.set(str(v))


class Segmented(ctk.CTkFrame):
    """分段选择：比下拉少一次点击，当前项一眼能看到。"""

    def __init__(self, parent, values, pal, command=None, height=34,
                 font_size=13):
        super().__init__(parent, fg_color=pal["soft"], corner_radius=11,
                         border_width=1, border_color=pal["line"])
        self.pal = pal
        self.values = list(values)
        self.command = command
        self._value = self.values[0]
        self._buttons = {}

        for v in self.values:
            b = ctk.CTkButton(
                self, text=v, width=1, height=height - 4, corner_radius=8,
                fg_color="transparent", hover_color=pal["inset"],
                text_color=pal["ink2"], font=px(font_size),
                command=lambda v=v: self.select(v, fire=True))
            b.pack(side="left", expand=True, fill="x", padx=(1, 0), pady=2)
            self._buttons[v] = b
        self._paint()

    def _paint(self):
        for v, b in self._buttons.items():
            on = (v == self._value)
            b.configure(fg_color=self.pal["card"] if on else "transparent",
                        text_color=self.pal["ink"] if on else self.pal["ink2"],
                        hover_color=self.pal["card"] if on else self.pal["inset"],
                        font=px(13, "bold" if on else "normal"))

    def select(self, value, fire=False):
        if value not in self._buttons:
            return
        self._value = value
        self._paint()
        if fire and self.command:
            self.command(value)

    def get(self):
        return self._value

    def set(self, value):
        self.select(value, fire=False)


class Toggle(tk.Canvas):
    """自绘开关：圆角胶囊 + 白色圆钮，比 CTkSwitch 更贴合设计稿。"""

    def __init__(self, parent, variable, command, pal, width=40, height=22,
                 bg=None):
        super().__init__(parent, width=width, height=height,
                         bg=bg or pal["card"], highlightthickness=0, bd=0,
                         cursor="hand2")
        self.pal = pal
        self.var = variable
        self.command = command
        self.w, self.h = width, height
        self.bind("<Button-1>", self._click)
        self._draw()

    def _click(self, _e=None):
        self.var.set(not bool(self.var.get()))
        self._draw()
        if self.command:
            self.command()

    def _draw(self):
        self.delete("all")
        p = self.pal
        h = self.h
        r = h // 2
        on = bool(self.var.get())
        fill = p["accent"] if on else p["line2"]
        self.create_oval(0, 0, h, h, fill=fill, outline="")
        self.create_oval(self.w - h, 0, self.w, h, fill=fill, outline="")
        self.create_rectangle(r, 0, self.w - r, h, fill=fill, outline="")
        pad = 3
        d = h - pad * 2
        x = (self.w - d - pad) if on else pad
        self.create_oval(x, pad, x + d, pad + d, fill="#FFFFFF", outline="")


class App(ctk.CTk):
    def __init__(self):
        super().__init__()
        self.cfg = cfgmod.load()
        self.pal = PAL_DARK if self.cfg["window"].get("theme") == "dark" else PAL_LIGHT
        self.digits = vision.DigitReader(DIGIT_PATH)
        self.engine = None
        self.hook = None

        self.q = queue.Queue()
        self.started_at = None
        self.running = False
        self._checking = False
        self._poll = None
        self._last_poll = None
        self._drag_off = None
        self._drag_moved = False
        self._last_stats = {"chests": 0, "corrupt_gain": 0, "corrupt_runs": 0}

        self._build_ui()
        self._install_hook()
        self.protocol("WM_DELETE_WINDOW", self.on_close)
        self.after(100, self._drain)
        self.after(500, self._tick)
        self.log("就绪。可先点「自检」检查界面，再点「开始」自动挂机。", "dim")

    # ================================================================ UI
    def _build_ui(self):
        p = self.pal
        w = int(self.cfg["window"]["width"])
        h = int(self.cfg["window"]["height"])

        ctk.set_widget_scaling(1.0)
        ctk.set_window_scaling(1.0)
        self.title("TBH小助手")
        self.configure(fg_color=p["page"])
        self.geometry("%dx%d" % (w, h))
        self.minsize(w, h)
        self.resizable(False, False)
        # 不透明度 >= 1 就别碰 -alpha：Tk 一旦设了 -alpha 窗口就变分层窗口，
        # 整窗半透明，背景会透出桌面。默认 1.0，完全不透明。
        try:
            alpha = float(self.cfg["window"].get("opacity", 1.0))
            if alpha < 0.999:
                self.attributes("-alpha", alpha)
        except Exception:
            pass
        self.topmost = bool(self.cfg["window"].get("topmost", False))
        try:
            self.attributes("-topmost", self.topmost)
        except Exception:
            pass

        # 无边框窗口会按内容尺寸还原，用一个固定尺寸的普通 Frame 把窗口撑住
        # （tk.Frame 的 width/height 立刻生效，CTkFrame 要晚一拍）
        self.root = tk.Frame(self, bg=p["page"], width=w, height=h,
                             highlightthickness=0, bd=0)
        self.root.pack_propagate(False)
        self.root.pack(fill="both", expand=True)

        self._build_header()
        self._build_hero()
        self._build_actions()
        self._build_foot()
        self._build_settings()

        # 顶栏整条可拖动（按钮除外）
        self._bind_drag(self.header)

        # 先按尺寸摆好，再切无边框：Tk 切到 overrideredirect 时会按内容重排，
        # 此时内容已经是 420x840，窗口才不会缩回去。
        # 注意：这里不能再 withdraw()/deiconify()，无边框窗口那样会一直隐藏。
        self.update_idletasks()
        self.overrideredirect(True)
        self.geometry("%dx%d" % (w, h))
        self.update_idletasks()
        self._force_size(w, h)
        self._restore_pos(w, h)
        self.round_corners()
        self.lift()
        self.after(80, self._raise_window)
        self.after(60, self._draw_bar)

    def round_corners(self):
        """无边框窗口裁 20px 圆角，跟设计稿一致。尺寸固定，裁一次就够。"""
        try:
            round_window(self._hwnd(), 20)
        except Exception:
            pass

    def _hwnd(self):
        import ctypes
        u = ctypes.windll.user32
        return int(u.GetParent(self.winfo_id()) or self.winfo_id())

    def _force_size(self, w, h):
        """无边框窗口在 Tk 里尺寸会晚一拍才生效，直接用 Win32 定死。"""
        try:
            SWP_NOMOVE, SWP_NOZORDER, SWP_NOACTIVATE = 0x0002, 0x0004, 0x0010
            win_setpos(self._hwnd(), HWND_TOP, 0, 0, w, h,
                       SWP_NOMOVE | SWP_NOZORDER | SWP_NOACTIVATE)
        except Exception:
            pass

    def _raise_window(self):
        """把窗口拎到最前面，但不抢焦点（抢焦点会把游戏切出去）。

        无边框窗口启动时 Tk 的 lift() 经常压不过别的窗口，这里用
        「置顶一下就撤」的办法：先 HWND_TOPMOST 再 HWND_NOTOPMOST，
        窗口排到最前，焦点仍然留在原处。
        """
        try:
            import ctypes
            u = ctypes.windll.user32
            hwnd = self._hwnd()
            u.ShowWindow(hwnd, 5)          # SW_SHOW
            u.BringWindowToTop(hwnd)
            SWP_NOMOVE, SWP_NOSIZE, SWP_NOACTIVATE = 0x0002, 0x0001, 0x0010
            flags = SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE
            win_setpos(hwnd, HWND_TOPMOST, 0, 0, 0, 0, flags)
            if not self.topmost:
                # 置顶一下再撤，只为了排到 z 序最前
                win_setpos(hwnd, HWND_NOTOPMOST, 0, 0, 0, 0, flags)
        except Exception:
            pass

    def _window_pos(self):
        try:
            import ctypes
            from ctypes import wintypes
            r = wintypes.RECT()
            ctypes.windll.user32.GetWindowRect(self._hwnd(), ctypes.byref(r))
            return int(r.left), int(r.top)
        except Exception:
            return self.winfo_x(), self.winfo_y()

    def _screen_bounds(self):
        """整个虚拟桌面（多显示器也算），用来判断窗口位置合不合法。"""
        try:
            import ctypes
            u = ctypes.windll.user32
            return (u.GetSystemMetrics(76), u.GetSystemMetrics(77),
                    u.GetSystemMetrics(78), u.GetSystemMetrics(79))
        except Exception:
            return 0, 0, self.winfo_screenwidth(), self.winfo_screenheight()

    def _restore_pos(self, w, h):
        """回到上次的位置；没有记录就贴主屏右边，别落在左上角。"""
        vx, vy, vw, vh = self._screen_bounds()
        x = self.cfg["window"].get("x")
        y = self.cfg["window"].get("y")
        if isinstance(x, int) and isinstance(y, int):
            x = max(vx - w + 80, min(x, vx + vw - 80))
            y = max(vy, min(y, vy + vh - 80))
        else:
            x, y = vx + vw - w - 40, vy + 40
        self._move_to(x, y)

    def _remember_pos(self):
        x, y = self._window_pos()
        self.cfg["window"]["x"] = x
        self.cfg["window"]["y"] = y

    def _move_to(self, x, y):
        """frameless 下 Tk 的 geometry() 会把窗口缩回内容尺寸，移动只能走 Win32。"""
        try:
            SWP_NOSIZE, SWP_NOZORDER, SWP_NOACTIVATE = 0x0001, 0x0004, 0x0010
            win_setpos(self._hwnd(), HWND_TOP, x, y, 0, 0,
                       SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE)
        except Exception:
            pass

    # ---------- 顶栏（同时充当标题栏）
    def _build_header(self):
        p = self.pal
        self.header = ctk.CTkFrame(self.root, fg_color="transparent", corner_radius=0)
        self.header.pack(fill="x", padx=16, pady=(12, 4))

        ctk.CTkLabel(self.header, text="T", width=26, height=26, corner_radius=9,
                     fg_color=p["accent"], text_color=p["accent_ink"],
                     font=px(13, "bold")).pack(side="left")
        ctk.CTkLabel(self.header, text="TBH 小助手", text_color=p["ink"],
                     font=px(14, "bold")).pack(side="left", padx=(8, 5))
        ctk.CTkLabel(self.header, text="v%s" % self.cfg["app"]["version"],
                     text_color=p["ink3"], font=px(11)).pack(side="left")
        ctk.CTkFrame(self.header, fg_color="transparent", width=1, height=1).pack(
            side="left", fill="both", expand=True)

        self.pill = ctk.CTkFrame(self.header, fg_color=p["soft"], corner_radius=12)
        self.pill.pack(side="left", padx=(0, 6))
        self.dot = ctk.CTkLabel(self.pill, text="●", width=12, height=22,
                                text_color=p["ink3"], font=px(7))
        self.dot.pack(side="left", padx=(8, 1))
        self.mode_lbl = ctk.CTkLabel(self.pill, text="空闲", height=22,
                                     text_color=p["ink2"], font=px(12))
        self.mode_lbl.pack(side="left", padx=(0, 9))

        self._ghost(self.header, "配置", self.open_config, 42).pack(side="left")
        self.btn_pin = self._ghost(self.header, "置顶", self.toggle_topmost, 42)
        self.btn_pin.pack(side="left", padx=2)
        self._ghost(self.header, "✕", self.on_close, 26,
                    hover=p["danger_soft"], color=p["ink2"]).pack(side="left")
        self._paint_pin()

    def _ghost(self, parent, text, cmd, width, hover=None, color=None):
        p = self.pal
        return ctk.CTkButton(parent, text=text, width=width, height=26,
                             corner_radius=8, fg_color="transparent",
                             hover_color=hover or p["soft"],
                             text_color=color or p["ink2"],
                             font=px(12), command=cmd)

    def _paint_pin(self):
        p = self.pal
        if self.topmost:
            self.btn_pin.configure(fg_color=p["accent_soft"],
                                   text_color=p["accent_text"],
                                   hover_color=p["accent_soft"])
        else:
            self.btn_pin.configure(fg_color="transparent",
                                   text_color=p["ink2"],
                                   hover_color=p["soft"])

    def toggle_topmost(self):
        self.topmost = not self.topmost
        try:
            self.attributes("-topmost", self.topmost)
        except Exception:
            pass
        self.cfg["window"]["topmost"] = self.topmost
        self._paint_pin()
        self._save()

    # ---------- 污染度
    def _build_hero(self):
        p = self.pal
        hero = ctk.CTkFrame(self.root, fg_color="transparent", corner_radius=0)
        hero.pack(fill="x", padx=16, pady=(0, 12))

        top = ctk.CTkFrame(hero, fg_color="transparent", height=18)
        top.pack(fill="x")
        ctk.CTkLabel(top, text="污染度", height=18, anchor="w",
                     text_color=p["ink3"], font=px(12)).pack(side="left")
        self.time_lbl = ctk.CTkLabel(top, text="00:00:00", height=18,
                                     anchor="e", text_color=p["ink3"],
                                     font=px(12, family=MONO))
        self.time_lbl.pack(side="right")

        valrow = ctk.CTkFrame(hero, fg_color="transparent")
        valrow.pack(fill="x", pady=(1, 8))
        self.poll_val = ctk.CTkLabel(valrow, text="--", height=42, anchor="w",
                                     text_color=p["ink"], font=px(34, "bold", MONO))
        self.poll_val.pack(side="left")
        ctk.CTkLabel(valrow, text="/ %d" % int(self.cfg["pollution"]["return"]),
                     height=24, text_color=p["ink3"],
                     font=px(12, family=MONO)).pack(side="left", padx=(6, 0),
                                                    pady=(12, 0))
        self.delta_lbl = ctk.CTkLabel(valrow, text="", height=24, anchor="e",
                                      text_color=p["ink3"], font=px(11))
        self.delta_lbl.pack(side="right", pady=(12, 0))

        self.barwrap = ctk.CTkFrame(hero, fg_color="transparent", height=10)
        self.barwrap.pack(fill="x")
        self.barwrap.pack_propagate(False)
        self.pbar = ctk.CTkProgressBar(self.barwrap, height=10, corner_radius=5,
                                       fg_color=p["inset"],
                                       progress_color=p["accent"], border_width=0)
        self.pbar.pack(fill="x", pady=0)
        self.pbar.set(0)
        self.tick = ctk.CTkFrame(self.barwrap, width=2, height=18,
                                 corner_radius=1, fg_color=p["danger"])
        self.tick.place(relx=0.9, rely=0.5, anchor="center")

        self.scale = ctk.CTkFrame(hero, fg_color="transparent", height=16)
        self.scale.pack(fill="x")
        self.scale.pack_propagate(False)
        ctk.CTkLabel(self.scale, text="0", height=14, text_color=p["ink3"],
                     font=px(10, family=MONO)).place(x=0, y=2)
        self.scale_low = ctk.CTkLabel(self.scale, text="", height=14,
                                      text_color=p["danger"],
                                      font=px(10, "bold", MONO))
        self.scale_low.place(relx=0.9, y=2, anchor="n")
        self.scale_top = ctk.CTkLabel(self.scale, text="360", height=14,
                                      text_color=p["ink3"],
                                      font=px(10, family=MONO))
        self.scale_top.place(relx=1.0, y=2, anchor="ne")

        hint = ctk.CTkFrame(hero, fg_color="transparent")
        hint.pack(fill="x", pady=(1, 0))
        self.hint_lbl = ctk.CTkLabel(hint, text="", height=16, anchor="w",
                                     text_color=p["ink3"], font=px(11))
        self.hint_lbl.pack(side="left")
        self.spill_lbl = ctk.CTkLabel(hint, text="", height=16, anchor="e",
                                      text_color=p["ink3"], font=px(11, "bold"))
        self.spill_lbl.pack(side="right")
        self._update_hint()

    # ---------- 主操作
    def _build_actions(self):
        p = self.pal
        row = ctk.CTkFrame(self.root, fg_color="transparent", corner_radius=0)
        row.pack(fill="x", padx=16, pady=(0, 12))

        self.btn_go = ctk.CTkButton(row, text="开始  F10", height=42,
                                    corner_radius=12, fg_color=p["accent"],
                                    hover_color=p["accent_hi"],
                                    text_color=p["accent_ink"],
                                    font=px(14, "bold"), command=self.toggle_run)
        self.btn_go.pack(side="left", expand=True, fill="x")

        ctk.CTkButton(row, text="停止  F9", height=42, corner_radius=12,
                      fg_color=p["danger_soft"], hover_color=mix(
                          p["danger_soft"], p["danger"], 0.12),
                      text_color=p["danger"], border_width=1,
                      border_color=p["danger_line"], font=px(14, "bold"),
                      command=self.stop_run).pack(side="left", expand=True,
                                                  fill="x", padx=(8, 0))

        ctk.CTkButton(row, text="自检", width=50, height=42, corner_radius=12,
                      fg_color=p["soft"], hover_color=p["inset"],
                      border_width=1, border_color=p["line"],
                      text_color=p["ink2"], font=px(13),
                      command=self.self_check).pack(side="left", padx=(8, 0))

    # ---------- 设置卡
    def _build_settings(self):
        p = self.pal
        wrap = ctk.CTkFrame(self.root, fg_color="transparent", corner_radius=0)
        wrap.pack(fill="both", expand=True, padx=16, pady=(0, 10))
        card = ctk.CTkFrame(wrap, fg_color=p["card"], corner_radius=16,
                            border_width=1, border_color=p["line"])
        card.pack(fill="x")

        # -- 污染阈值
        g = self._group(card, "污染阈值", "运行中也能改")
        r = self._row(g)
        ctk.CTkLabel(r, text="低于", height=24, text_color=p["ink2"],
                     font=px(13)).pack(side="left")
        self.low_field = NumberField(r, self.cfg["pollution"]["low"], 0, 2000, 10,
                                     p, command=self._set_low)
        self.low_field.pack(side="left", padx=(10, 0))
        ctk.CTkLabel(r, text="去腐蚀", height=24, text_color=p["ink3"],
                     font=px(12)).pack(side="right")

        r = self._row(g)
        ctk.CTkLabel(r, text="高于", height=24, text_color=p["ink2"],
                     font=px(13)).pack(side="left")
        self.ret_field = NumberField(r, self.cfg["pollution"]["return"], 0, 2000,
                                     10, p, command=self._set_return)
        self.ret_field.pack(side="left", padx=(10, 0))
        ctk.CTkLabel(r, text="回瘟疫", height=24, text_color=p["ink3"],
                     font=px(12)).pack(side="right")

        # -- 刷装备关卡
        self._sep(card)
        g = self._group(card, "刷装备关卡", "没装备可腐蚀时来刷")
        self.farm_seg = Segmented(g, FARM_DIFFS, p, command=lambda _v: self._on_farm())
        self.farm_seg.pack(fill="x", pady=(0, 6))
        self.farm_seg.set(self.cfg["farm"]["difficulty"])

        r = self._row(g)
        self.chap_seg = Segmented(r, ["1 章", "2 章", "3 章"], p,
                                  command=lambda _v: self._on_chapter())
        self.chap_seg.pack(side="left", expand=True, fill="x")
        self.chap_seg.set("%d 章" % int(self.cfg["farm"]["chapter"]))

        self.stage_var = tk.StringVar(value="%d-%d" % (
            int(self.cfg["farm"]["chapter"]), int(self.cfg["farm"]["stage"])))
        self.stage_menu = ctk.CTkOptionMenu(
            r, values=stage_values(self._chapter_num()), variable=self.stage_var,
            width=66, height=34, corner_radius=10, fg_color=p["soft"],
            button_color=p["soft"], button_hover_color=p["inset"],
            text_color=p["ink"], dropdown_fg_color=p["card"],
            dropdown_hover_color=p["soft"], dropdown_text_color=p["ink"],
            font=px(12), dropdown_font=px(12), anchor="w",
            command=lambda _v: self._on_farm())
        self.stage_menu.pack(side="left", padx=(8, 0))
        self._rebuild_stages()

        # -- 瘟疫关卡
        self._sep(card)
        g = self._group(card, "瘟疫关卡", "返回时打的瘟疫")
        r = self._row(g)
        self.plague_seg = Segmented(r, PLAGUE_DIFFS, p,
                                    command=lambda _v: self._on_plague())
        self.plague_seg.pack(side="left", expand=True, fill="x")
        self.plague_seg.set(self.cfg["plague"]["difficulty"])
        ctk.CTkLabel(r, text="强度", height=24, text_color=p["ink2"],
                     font=px(13)).pack(side="left", padx=(10, 6))
        self.strength_field = NumberField(
            r, self.cfg["plague"]["strength"], 1, 50, 1, p,
            command=self._set_strength, width=32)
        self.strength_field.pack(side="left")

        # -- 选项
        self._sep(card)
        g = self._group(card, "选项")
        r = self._row(g)
        ctk.CTkLabel(r, text="自动开宝箱", height=24, text_color=p["ink2"],
                     font=px(13)).pack(side="left")
        self.chest_var = tk.BooleanVar(value=bool(self.cfg["chest"]["enabled"]))
        self.sw = Toggle(r, self.chest_var, self._sync_chest, p)
        self.sw.pack(side="right")

        r = self._row(g)
        ctk.CTkLabel(r, text="腐蚀稀有度", height=24, text_color=p["ink2"],
                     font=px(13)).pack(side="left")
        chips = ctk.CTkFrame(r, fg_color="transparent")
        chips.pack(side="right")
        self.chips = {}
        for name in ("灰", "绿", "蓝", "金", "红"):
            b = ctk.CTkButton(chips, text=name, width=42, height=28,
                              corner_radius=14, border_width=1, font=px(12),
                              command=lambda n=name: self._toggle_chip(n))
            b.pack(side="left", padx=(6, 0))
            self.chips[name] = b
        self._refresh_chips()

    def _group(self, parent, title, sub=""):
        p = self.pal
        g = ctk.CTkFrame(parent, fg_color=p["card"], corner_radius=0)
        g.pack(fill="x", padx=14, pady=(12, 12))
        if title:
            t = ctk.CTkFrame(g, fg_color="transparent", height=18)
            t.pack(fill="x")
            ctk.CTkLabel(t, text=title, height=18, anchor="w",
                         text_color=p["ink3"], font=px(12)).pack(side="left")
            if sub:
                ctk.CTkLabel(t, text=sub, height=18, anchor="e",
                             text_color=p["ink3"], font=px(11)).pack(side="right")
        return g

    def _row(self, parent):
        r = ctk.CTkFrame(parent, fg_color=self.pal["card"], corner_radius=0)
        r.pack(fill="x", pady=(8, 0))
        return r

    def _sep(self, parent):
        ctk.CTkFrame(parent, fg_color=self.pal["line"], height=1,
                     corner_radius=0).pack(fill="x", padx=14)

    # ---------- 底部：统计 + 日志
    def _build_foot(self):
        p = self.pal
        foot = ctk.CTkFrame(self.root, fg_color="transparent", corner_radius=0)
        foot.pack(side="bottom", fill="x", padx=16, pady=(0, 12))

        st = ctk.CTkFrame(foot, fg_color="transparent", height=20)
        st.pack(fill="x")
        ctk.CTkLabel(st, text="宝箱已开", height=20, text_color=p["ink3"],
                     font=px(12)).pack(side="left")
        self.stat_chest = ctk.CTkLabel(st, text="0 个", height=20,
                                       text_color=p["ink"], font=px(13, "bold"))
        self.stat_chest.pack(side="left", padx=(5, 0))
        ctk.CTkFrame(st, fg_color=p["line2"], width=1, height=11,
                     corner_radius=0).pack(side="left", padx=12)
        ctk.CTkLabel(st, text="腐蚀获得", height=20, text_color=p["ink3"],
                     font=px(12)).pack(side="left")
        self.stat_gain = ctk.CTkLabel(st, text="+0", height=20,
                                      text_color=p["ink"], font=px(13, "bold"))
        self.stat_gain.pack(side="left", padx=(5, 0))

        box = ctk.CTkFrame(foot, fg_color=p["card"], corner_radius=14,
                           border_width=1, border_color=p["line"], height=124)
        box.pack(fill="x", pady=(6, 0))
        box.pack_propagate(False)
        self.logbox = tk.Text(box, height=5, bg=p["card"], fg=p["ink2"], bd=0,
                              relief="flat", font=(MONO, -12), wrap="word",
                              insertbackground=p["ink"], padx=12, pady=9,
                              highlightthickness=0, spacing1=1, spacing3=1)
        self.logbox.pack(fill="both", expand=True)
        for tag, color in (("info", p["ink2"]), ("ok", p["accent_text"]),
                           ("warn", p["amber"]), ("err", p["danger"]),
                           ("act", p["accent_text"]), ("dim", p["log_dim"])):
            self.logbox.tag_config(tag, foreground=color)
        self.logbox.configure(state="disabled")

    # ---------- 拖动无边框窗口
    def _bind_drag(self, widget):
        widget.bind("<ButtonPress-1>", self._drag_press, add="+")
        widget.bind("<B1-Motion>", self._drag_move, add="+")
        widget.bind("<ButtonRelease-1>", self._drag_release, add="+")
        for child in widget.winfo_children():
            self._bind_drag(child)

    def _is_button(self, widget):
        w = widget
        while w is not None:
            if isinstance(w, ctk.CTkButton):
                return True
            w = getattr(w, "master", None)
        return False

    def _drag_press(self, e):
        if self._is_button(e.widget):
            self._drag_off = None
            return
        self._drag_off = (e.x_root - self.winfo_x(), e.y_root - self.winfo_y())

    def _drag_move(self, e):
        if not self._drag_off:
            return
        self._drag_moved = True
        self._move_to(e.x_root - self._drag_off[0], e.y_root - self._drag_off[1])

    def _drag_release(self, _e=None):
        if self._drag_off and self._drag_moved:
            self.update_idletasks()
            self._remember_pos()
            self._save()
        self._drag_off = None
        self._drag_moved = False

    # ================================================================ 配置同步
    def _set_low(self, v):
        self.cfg["pollution"]["low"] = v
        self._save()
        self._update_hint()
        self._draw_bar()

    def _set_return(self, v):
        self.cfg["pollution"]["return"] = v
        self._save()
        self._update_hint()
        self._draw_bar()

    def _set_strength(self, v):
        self.cfg["plague"]["strength"] = v
        self._save()

    def _chapter_num(self):
        return int(self.cfg["farm"]["chapter"])

    def _chapter_from_seg(self):
        return ["1 章", "2 章", "3 章"].index(self.chap_seg.get()) + 1

    def _rebuild_stages(self):
        """关卡下拉只保留本章的 10 关。"""
        stages = stage_values(self._chapter_num())
        self.stage_menu.configure(values=stages)
        if self.stage_var.get() not in stages:
            self.stage_var.set(stages[0])
        self.stage_menu.set(self.stage_var.get())

    def _on_chapter(self):
        ch = self._chapter_from_seg()
        self.cfg["farm"]["chapter"] = ch
        stages = stage_values(ch)
        if self.stage_var.get().split("-")[0] != str(ch):
            self.stage_var.set(stages[0])
        self._rebuild_stages()
        self._on_farm()

    def _on_farm(self):
        self.cfg["farm"]["difficulty"] = self.farm_seg.get()
        ch = self._chapter_from_seg()
        try:
            st = int(self.stage_var.get().split("-")[1])
        except Exception:
            st = 1
        self.cfg["farm"]["chapter"] = ch
        self.cfg["farm"]["stage"] = st
        self._save()

    def _on_plague(self):
        self.cfg["plague"]["difficulty"] = self.plague_seg.get()
        self._save()

    def _sync_chest(self):
        self.cfg["chest"]["enabled"] = bool(self.chest_var.get())
        self._save()

    def _save(self):
        try:
            cfgmod.save(self.cfg)
        except Exception as e:
            self.log("存配置失败：%s" % e, "err")

    # ================================================================ 小工具
    def log(self, text, tag="info"):
        self.q.put(("log", (text, tag)))

    def _drain(self):
        try:
            while True:
                kind, payload = self.q.get_nowait()
                if kind == "log":
                    text, tag = payload
                    self.logbox.configure(state="normal")
                    ts = time.strftime("%H:%M:%S")
                    self.logbox.insert("end", "%s  %s\n" % (ts, text), tag)
                    self.logbox.see("end")
                    self.logbox.configure(state="disabled")
                elif kind == "state":
                    self._set_mode(payload)
                elif kind == "pollution":
                    self._set_pollution(payload)
                elif kind == "stats":
                    self._show_stats(payload)
                elif kind == "hotkey":
                    if payload == "pause":
                        self.toggle_run()
                    elif payload == "stop":
                        self.stop_run()
        except queue.Empty:
            pass
        self.after(100, self._drain)

    def _tick(self):
        if self.started_at and self.running:
            s = int(time.time() - self.started_at)
            self.time_lbl.configure(text="%02d:%02d:%02d"
                                    % (s // 3600, (s % 3600) // 60, s % 60))
        self.after(500, self._tick)

    def _set_mode(self, text):
        """顶部状态胶囊：空闲灰 / 运行绿 / 暂停黄。"""
        p = self.pal
        if text == "已暂停":
            fg, color, dot = p["amber_soft"], p["amber"], p["amber"]
        elif text == "空闲":
            fg, color, dot = p["soft"], p["ink2"], p["ink3"]
        else:
            fg, color, dot = p["accent_soft"], p["accent_text"], p["accent"]
        self.pill.configure(fg_color=fg)
        self.mode_lbl.configure(text=text, text_color=color)
        self.dot.configure(text_color=dot)

    def _set_pollution(self, p):
        self._last_poll = self._poll
        self._poll = p
        self.poll_val.configure(text=str(p))
        if self._last_poll is not None and self._last_poll != p:
            d = p - self._last_poll
            self.delta_lbl.configure(text="较上次 %+d" % d)
        self._draw_bar()

    def _show_stats(self, s):
        """更新「宝箱已开 / 腐蚀获得」两项统计。"""
        self._last_stats = dict(s)
        total = int(s.get("chests_farm", 0)) + int(s.get("chests_plague", 0))
        self.stat_chest.configure(text="%d 个" % total)
        self.stat_gain.configure(text="%+d" % int(s.get("corrupt_gain", 0)))

    def _update_hint(self):
        low = int(self.cfg["pollution"]["low"])
        ret = int(self.cfg["pollution"]["return"])
        self.hint_lbl.configure(text="低于 %d 去腐蚀 · 高于 %d 回瘟疫" % (low, ret))
        self.scale_low.configure(text=str(low))
        self.scale_top.configure(text=str(ret))

    def _draw_bar(self):
        p = self.pal
        ret = max(1, int(self.cfg["pollution"]["return"]))
        low = int(self.cfg["pollution"]["low"])
        val = self._poll or 0
        self.pbar.set(max(0.0, min(1.0, val / ret)))
        relx = max(0.0, min(1.0, low / ret))
        self.tick.place_configure(relx=relx)
        self.scale_low.place_configure(relx=relx)

        if self._poll is None:
            self.spill_lbl.configure(text="")
        elif self._poll >= ret:
            self.spill_lbl.configure(text="已够返场", text_color=p["accent_text"])
        elif self._poll < low:
            self.spill_lbl.configure(text="需要腐蚀", text_color=p["amber"])
        else:
            self.spill_lbl.configure(text="")

    def _refresh_chips(self):
        p = self.pal
        chosen = set(self.cfg["corrupt"]["rarities"])
        for name, btn in self.chips.items():
            base = RARITY_COLORS[name]
            if name in chosen:
                bg = mix(base, p["card"], 0.82 if p is PAL_LIGHT else 0.78)
                fg = base if p is PAL_LIGHT else mix(base, "#FFFFFF", 0.28)
                btn.configure(fg_color=bg, hover_color=bg, text_color=fg,
                              border_color=bg)
            else:
                btn.configure(fg_color=p["soft"], hover_color=p["inset"],
                              text_color=p["ink3"], border_color=p["line"])

    def _toggle_chip(self, name):
        r = self.cfg["corrupt"]["rarities"]
        if name in r:
            r.remove(name)
        else:
            r.append(name)
        self._refresh_chips()
        self._save()

    # ================================================================ 热键
    def _install_hook(self):
        mapping = {self.cfg["hotkeys"]["pause"]: "pause",
                   self.cfg["hotkeys"]["stop"]: "stop"}
        self.hook = hotkeys.KeyboardHook(mapping, self._on_hotkey,
                                         lambda e: self.log(str(e), "err"))
        self.hook.start()

        def report():
            if self.hook.wait_ready(2.0):
                self.log("热键就绪：%s 暂停 / %s 停止"
                         % (self.cfg["hotkeys"]["pause"],
                            self.cfg["hotkeys"]["stop"]), "dim")
            else:
                self.log("热键没装上，只能点按钮", "err")
        threading.Thread(target=report, daemon=True).start()

    def _on_hotkey(self, action):
        self.q.put(("hotkey", action))

    # ================================================================ 运行
    def toggle_run(self):
        if self.engine and self.engine.is_alive():
            if self.engine.paused:
                self.engine.resume()
                self.running = True
                self.btn_go.configure(text="暂停  F10")
                self._set_mode("监控中")
                self.log("继续", "ok")
            else:
                self.engine.pause()
                self.running = False
                self.btn_go.configure(text="继续  F10")
                self._set_mode("已暂停")
                self.log("暂停", "warn")
            return
        self.start_run()

    def start_run(self):
        self._save()
        self.engine = engmod.Engine(self.cfg, self.digits,
                                    self.log, lambda s: self.q.put(("state", s)))
        self.engine.on_pollution = lambda p: self.q.put(("pollution", p))
        self.engine.on_stats = lambda s: self.q.put(("stats", s))
        self._last_stats = {"chests": 0, "corrupt_gain": 0, "corrupt_runs": 0}
        self._show_stats(self._last_stats)
        self.engine.start()
        self.started_at = time.time()
        self.running = True
        self.btn_go.configure(text="暂停  F10")
        self._set_mode("监控中")
        self.log("开始", "ok")

    def stop_run(self):
        had_engine = self.engine is not None
        eng = self.engine
        if eng:
            eng.stop()
            # 等后台线程真的退出再放行：不然它可能还握着鼠标在点下一格，
            # 用户以为停了，画面却还在动。最多等 1.5 秒，不会卡住界面多久。
            try:
                eng.join(1.5)
            except RuntimeError:
                pass
            self.engine = None
        self.running = False
        self.started_at = None
        self._poll = None
        self._last_poll = None
        self.delta_lbl.configure(text="")
        self.poll_val.configure(text="--")
        self._draw_bar()
        self.btn_go.configure(text="开始  F10")
        self._set_mode("空闲")
        self.time_lbl.configure(text="00:00:00")
        winapi.release_mouse()
        s = self._last_stats or {}
        if had_engine and (s.get("chests_farm") or s.get("chests_plague")
                           or s.get("corrupt_runs")):
            self.log("本次统计：装备本宝箱 %d 个，瘟疫本宝箱 %d 个，"
                     "腐蚀 %d 轮共获得污染度 %+d"
                     % (int(s.get("chests_farm", 0)),
                        int(s.get("chests_plague", 0)),
                        int(s.get("corrupt_runs", 0)),
                        int(s.get("corrupt_gain", 0))), "ok")
        self._last_stats = {"chests": 0, "corrupt_gain": 0, "corrupt_runs": 0}
        # 「已停止」由引擎线程退出时打印，保证这句话出现时真的已经停了

    # ================================================================ 自检
    def self_check(self):
        """流水线自检：真实点一遍界面，每一步都验证。

        放到后台线程，避免卡住界面（OCR 首次加载要 1~2 秒）。
        """
        if self._checking:
            self.log("自检正在进行…", "dim")
            return
        if self.engine and self.engine.is_alive():
            self.log("正在挂机，先停止再自检", "warn")
            return
        self._checking = True
        self.log("自检开始（会真实点界面，不会确认腐蚀、不会进关卡）…", "dim")
        threading.Thread(target=self._self_check_worker, daemon=True).start()

    def _self_check_worker(self):
        try:
            hwnd = winapi.find_game(self.cfg["game"]["title_keywords"])
            if not hwnd:
                self.log("自检：没找到游戏窗口，先打开游戏", "warn")
                return
            probe = engmod.Engine(self.cfg, self.digits, self.log,
                                  lambda s: self.q.put(("state", s)))
            probe.hwnd = hwnd
            probe.on_pollution = lambda p: self.q.put(("pollution", p))
            probe.self_check()
        except Exception as e:
            self.log("自检出错：%s" % e, "err")
        finally:
            self._checking = False

    def open_config(self):
        path = cfgmod.CONFIG_PATH
        if not os.path.exists(path):
            self._save()
        try:
            os.startfile(path)
        except Exception:
            self.log("配置在 %s" % path, "dim")

    # ================================================================ 退出
    def on_close(self):
        try:
            self.stop_run()
        except Exception:
            pass
        try:
            if self.hook:
                self.hook.stop()
        except Exception:
            pass
        winapi.release_mouse()
        try:
            if self.winfo_viewable():
                self._remember_pos()
        except Exception:
            pass
        self._save()
        self.destroy()


def main():
    sys.excepthook = log_exception
    winapi.dpi_aware()
    ctk.set_appearance_mode("light")
    try:
        app = App()
        app.report_callback_exception = log_exception
        app.mainloop()
    except Exception:
        log_exception(*sys.exc_info())
        raise


if __name__ == "__main__":
    main()
