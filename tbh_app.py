# -*- coding: utf-8 -*-
"""
tbh_app.py —— TBH小助手 主程序（pywebview 版）

界面是 web/ 下的 HTML/CSS/JS，窗口用系统自带的 Edge WebView2 渲染，
不需要 node / 不需要 build。Python 这边只做三件事：
    * 管一个无边框、圆角、可置顶的小窗口
    * 把引擎的状态、日志、统计喂给页面（页面每 400ms 拉一次 snapshot）
    * 接页面上的按钮：开始 / 暂停 / 停止 / 自检 / 开关 / 设置

启动：
    .venv\\Scripts\\pythonw.exe tbh_app.py
"""

import copy
import ctypes
import os
import sys
import threading
import time
import traceback
from collections import deque
from ctypes import wintypes

import config as cfgmod
import engine as engmod
import winapi
from hotkeys import KeyboardHook

ROOT = os.path.dirname(os.path.abspath(__file__))
WEB = os.path.join(ROOT, "web", "index.html")
TITLE = "TBH小助手"
DIGIT_PATH = os.path.join(ROOT, "assets", "digit_templates")


# ============================================================ 窗口杂活
def log_exception(exc_type, exc_value, exc_tb):
    try:
        with open(os.path.join(ROOT, "error.log"), "a", encoding="utf-8") as f:
            f.write("\n--- %s ---\n" % time.strftime("%Y-%m-%d %H:%M:%S"))
            traceback.print_exception(exc_type, exc_value, exc_tb, file=f)
    except Exception:
        pass


def round_window(hwnd, radius=20):
    """无边框窗口切 20px 圆角（内部一并把边角抹成背景色，免得露黑边）。"""
    try:
        g = ctypes.windll.gdi32
        u = ctypes.windll.user32
        rect = wintypes.RECT()
        u.GetClientRect(wintypes.HWND(hwnd), ctypes.byref(rect))
        w, h = rect.right - rect.left, rect.bottom - rect.top
        if w <= 0 or h <= 0:
            return
        rgn = g.CreateRoundRectRgn(0, 0, w + 1, h + 1, radius * 2, radius * 2)
        u.SetWindowRgn(wintypes.HWND(hwnd), rgn, True)
        g.DeleteObject(rgn)
    except Exception:
        pass


def set_icon_color_bar(hwnd):
    """Win11 的深色标题栏不影响这里（无边框），留个空函数占位。"""
    return


def find_own_window():
    """pywebview 的窗口没有直接给 HWND，按标题找回来。"""
    for w in winapi.list_windows():
        if w["title"].strip() == TITLE:
            return w["hwnd"]
    return None


class Api:
    """页面能调用的所有方法（window.pywebview.api.*）。"""

    def __init__(self, app):
        self._app = app

    # ---------- 状态 ----------
    def snapshot(self):
        return self._app.snapshot()

    # ---------- 运行控制 ----------
    def toggle_run(self):
        return self._app.toggle_run()

    def stop(self):
        return self._app.stop_run()

    def self_check(self):
        self._app.self_check()
        return True

    # ---------- 开关 ----------
    def set_toggle(self, name, on):
        return self._app.set_toggle(name, bool(on))

    # ---------- 设置 ----------
    def save_config(self, patch):
        return self._app.patch_config(patch or {})

    def flush(self):
        self._app.save()
        return True

    def reset_config(self):
        return self._app.reset_config()

    # ---------- 窗口 ----------
    def window_action(self, what):
        return self._app.window_action(what)

    def drag_start(self):
        self._app.drag_start()
        return True


class App:
    def __init__(self):
        self.cfg = cfgmod.load()
        self.window = None
        self.hwnd = None
        self.api = Api(self)

        self.engine = None
        self.hook = None
        self.started_at = None
        self.phase = engmod.STATE_IDLE
        self.pollution = None
        self._lock = threading.Lock()
        self._logs = deque(maxlen=200)
        self._log_id = 0            # 自增序号：界面靠它只追加新行，不重画整块
        self._checking = False

    # ============================================================ 日志
    def log(self, text, tag="info"):
        with self._lock:
            self._log_id += 1
            self._logs.append({"id": self._log_id,
                               "t": time.strftime("%H:%M:%S"),
                               "text": str(text), "tag": tag})

    # ============================================================ 状态
    def snapshot(self):
        now = time.time()
        eng = self.engine
        running = bool(eng is not None and eng.is_alive())
        paused = bool(running and eng.paused)
        phase = self.phase if running else engmod.STATE_IDLE
        if paused:
            phase = engmod.STATE_PAUSED
        stats = dict(eng.stats) if eng else {"chests_farm": 0, "chests_plague": 0,
                                             "corrupt_gain": 0, "corrupt_runs": 0}
        with self._lock:
            # 全量给界面：日志框自己能滚、能选中复制
            logs = list(self._logs)
        next_corrupt = None
        if running and getattr(eng, "next_corrupt", None):
            next_corrupt = max(0, int(eng.next_corrupt - now))
        return {
            "running": running,
            "paused": paused,
            "phase": phase,
            "sub": self._sub_text(phase),
            "pollution": self.pollution,
            "uptime": int(now - self.started_at) if (running and self.started_at) else 0,
            "stats": stats,
            "logs": logs,
            "next_corrupt": next_corrupt,
            "config": self.cfg,
        }

    def _sub_text(self, phase):
        farm = self.cfg["farm"]
        pl = self.cfg["plague"]
        if phase == engmod.STATE_FARM:
            return "第%d章 · %s %d-%d" % (int(farm["chapter"]), farm["difficulty"],
                                          int(farm["chapter"]), int(farm["stage"]))
        if phase == engmod.STATE_PLAGUE:
            return "%s · 强度 %d" % (pl["difficulty"], int(pl["strength"]))
        if phase == engmod.STATE_CORRUPT:
            rs = "/".join(self.cfg["corrupt"].get("rarities") or []) or "未选"
            return "魔方 · %s" % rs
        if phase == engmod.STATE_PAUSED:
            return "按 F10 继续"
        if phase == engmod.STATE_WATCH:
            return "每 %d 秒读一次污染度" % int(self.cfg["pollution"]["read_every"])
        return "点「开始」后自动跑"

    # ============================================================ 运行
    def toggle_run(self):
        eng = self.engine
        if eng is not None and eng.is_alive():
            if eng.paused:
                eng.resume()
                self.log("继续", "ok")
            else:
                eng.pause()
                self.log("暂停", "warn")
            return {"running": True, "paused": eng.paused}
        self.start_run()
        return {"running": bool(self.engine and self.engine.is_alive()),
                "paused": False}

    def start_run(self):
        self.save()
        digits = None
        try:
            import vision
            digits = vision.DigitReader(DIGIT_PATH)
        except Exception:
            pass
        self.engine = engmod.Engine(self.cfg, digits, self.log,
                                    self._on_state)
        self.engine.on_pollution = self._on_pollution
        self.engine.on_stats = lambda s: None
        self.pollution = None
        self.engine.start()
        self.started_at = time.time()
        self.log("开始", "ok")

    def stop_run(self):
        eng = self.engine
        if eng is not None:
            eng.stop()
            try:
                eng.join(1.5)
            except RuntimeError:
                pass
            self.engine = None
        self.started_at = None
        self.pollution = None
        self.phase = engmod.STATE_IDLE
        winapi.release_mouse()
        return {"running": False, "paused": False}

    def self_check(self):
        if self._checking:
            self.log("自检正在进行…", "dim")
            return
        if self.engine is not None and self.engine.is_alive():
            self.log("正在挂机，先停止再自检", "warn")
            return
        self._checking = True
        threading.Thread(target=self._self_check_worker, daemon=True).start()

    def _self_check_worker(self):
        try:
            hwnd = winapi.find_game(self.cfg["game"]["title_keywords"])
            if not hwnd:
                self.log("自检：没找到游戏窗口，先打开游戏", "warn")
                return
            probe = engmod.Engine(self.cfg, None, self.log, self._on_state)
            probe.hwnd = hwnd
            probe.on_pollution = self._on_pollution
            probe.self_check()
        except Exception as e:
            self.log("自检出错：%s" % e, "err")
        finally:
            self._checking = False

    def _on_state(self, s):
        self.phase = s

    def _on_pollution(self, p):
        self.pollution = p

    # ============================================================ 开关 / 设置
    def set_toggle(self, name, on):
        if name == "chest":
            self.cfg["chest"]["enabled"] = on
        elif name == "corrupt":
            self.cfg["corrupt"]["enabled"] = on
            if self.engine is not None:
                self.engine.sync_auto_corrupt()
        self.log(("打开 " if on else "关闭 ") +
                 ("自动开宝箱" if name == "chest" else "自动腐蚀装备"), "act")
        self.save()
        return True

    def patch_config(self, patch):
        """把页面改的一项合并进配置，顺手让运行中的引擎看到。"""
        self.cfg = cfgmod._deep_merge(self.cfg, patch)
        if self.engine is not None:
            self.engine.cfg = self.cfg
            if "corrupt" in patch:
                self.engine.sync_auto_corrupt()
        self.save()
        return self.cfg

    def reset_config(self):
        self.cfg = copy.deepcopy(cfgmod.DEFAULT)
        if self.engine is not None:
            self.engine.cfg = self.cfg
            self.engine.sync_auto_corrupt()
        self.save()
        return self.cfg

    def save(self):
        try:
            w = self.cfg["window"]
            if self.window is not None:
                try:
                    w["x"], w["y"] = int(self.window.x), int(self.window.y)
                except Exception:
                    pass
            cfgmod.save(self.cfg)
        except Exception as e:
            self.log("保存配置失败：%s" % e, "warn")

    # ============================================================ 窗口
    def window_action(self, what):
        if what == "minimize":
            try:
                self.window.minimize()
            except Exception:
                pass
            return True
        if what == "close":
            self.quit()
            return True
        if what == "topmost":
            on = not bool(self.cfg["window"].get("topmost", False))
            self.cfg["window"]["topmost"] = on
            try:
                self.window.on_top = on
            except Exception:
                pass
            if self.hwnd:
                HWND_TOPMOST, HWND_NOTOPMOST = -1, -2
                SWP_NOMOVE, SWP_NOSIZE, SWP_NOACTIVATE = 0x2, 0x1, 0x10
                winapi_setpos(self.hwnd, HWND_TOPMOST if on else HWND_NOTOPMOST,
                              0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE)
            self.save()
            return on
        return False

    def drag_start(self):
        threading.Thread(target=self._drag_loop, daemon=True).start()

    def _drag_loop(self):
        """按住标题栏拖窗口：鼠标往哪走，窗口跟到哪，离开窗口也不断。"""
        hwnd = self.hwnd
        if not hwnd:
            return
        u = ctypes.windll.user32
        u.GetCursorPos.restype = None
        start = winapi.cursor_pos()
        try:
            wx, wy = int(self.window.x), int(self.window.y)
        except Exception:
            wx, wy = self.cfg["window"].get("x") or 0, self.cfg["window"].get("y") or 0
        while u.GetAsyncKeyState(0x01) & 0x8000:
            cx, cy = winapi.cursor_pos()
            winapi_setpos(hwnd, 0, wx + cx - start[0], wy + cy - start[1], 0, 0,
                          0x1 | 0x4 | 0x10)      # NOSIZE|NOZORDER|NOACTIVATE
            time.sleep(1 / 120.0)
        self.save()

    def quit(self):
        try:
            self.stop_run()
        except Exception:
            pass
        try:
            if self.hook:
                self.hook.stop()
        except Exception:
            pass
        self.save()
        try:
            self.window.destroy()
        except Exception:
            os._exit(0)

    # ============================================================ 启动
    def boot(self, window):
        self.window = window
        self.hwnd = find_own_window()
        if self.hwnd:
            # pywebview 先把窗口当带边框的窗口建（Size = 420×840），
            # 再切成无边框时以「客户区不变」为准，于是实际只剩 404×801。
            # 这里按配置再定一次尺寸，保证就是 420×840。
            w = int(self.cfg["window"]["width"])
            h = int(self.cfg["window"]["height"])
            x, y = self.cfg["window"].get("x"), self.cfg["window"].get("y")
            flags = 0x4 | 0x10                     # NOZORDER | NOACTIVATE
            if x is None or y is None:
                flags |= 0x1                       # 位置没存过就别动
                x, y = 0, 0
            winapi_setpos(self.hwnd, 0, int(x), int(y), w, h, flags)
            round_window(self.hwnd, 20)
            if self.cfg["window"].get("topmost"):
                self.window.on_top = True
        self.log("就绪。先点「自检」看一眼界面，再点「开始」挂机。", "dim")
        self._install_hotkeys()

    def _install_hotkeys(self):
        hk = self.cfg.get("hotkeys", {})
        mapping = {str(hk.get("pause", "F10")).upper(): "pause",
                   str(hk.get("stop", "F9")).upper(): "stop"}
        try:
            self.hook = KeyboardHook(mapping, self._on_hotkey)
            self.hook.start()
        except Exception as e:
            self.log("热键没挂上：%s" % e, "warn")

    def _on_hotkey(self, action):
        if action == "stop":
            self.stop_run()
        else:
            self.toggle_run()


def winapi_setpos(hwnd, after, x, y, cx, cy, flags):
    u = ctypes.windll.user32
    u.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int,
                               ctypes.c_int, ctypes.c_int, ctypes.c_int,
                               ctypes.c_uint]
    u.SetWindowPos.restype = wintypes.BOOL
    return bool(u.SetWindowPos(wintypes.HWND(hwnd), wintypes.HWND(after),
                               int(x), int(y), int(cx), int(cy), int(flags)))


def main():
    sys.excepthook = log_exception
    winapi.dpi_aware()

    try:
        import webview
    except ImportError:
        msg = ("缺少 pywebview，界面起不来。\n\n"
               "双击 安装环境.bat，或者在项目目录执行：\n"
               ".venv\\Scripts\\python.exe -m pip install pywebview")
        print(msg)
        try:
            import tkinter as tk
            from tkinter import messagebox
            r = tk.Tk()
            r.withdraw()
            messagebox.showerror("TBH小助手", msg)
            r.destroy()
        except Exception:
            pass
        return 1

    app = App()
    app.log("TBH小助手 启动", "dim")

    win = webview.create_window(
        TITLE, WEB,
        width=int(app.cfg["window"]["width"]),
        height=int(app.cfg["window"]["height"]),
        frameless=True,
        easy_drag=False,
        resizable=False,
        background_color="#F6F7F9",
        js_api=app.api,
    )
    app.window = win

    def ready():
        app.boot(win)

    def closed():
        # Alt+F4 之类不经过「关闭」按钮的退出，也要把引擎停掉
        try:
            if app.engine is not None:
                app.engine.stop()
        except Exception:
            pass

    win.events.loaded += ready
    win.events.closed += closed
    webview.start(gui="edgechromium")
    return 0


if __name__ == "__main__":
    sys.exit(main())
