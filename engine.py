# -*- coding: utf-8 -*-
"""
engine.py —— 干活的那个循环

循环很简单，只有三条判断：

    读到污染度 P
      P < 补货线   → 去方块里腐蚀一轮
                     腐蚀完 P 没涨=没料了 → 去退守关卡刷装备
      P >= 返场线  → 回瘟疫本
      其他         → 等一会再读

其实游戏自己会重复同一关，所以"刷"这一层不用我们管，
程序真正要做的只有：看数字、补货、换图。
"""

import os
import threading
import time

import numpy as np
from PIL import Image

import config as cfgmod
import vision
import winapi

ROOT = os.path.dirname(os.path.abspath(__file__))

STATE_IDLE = "空闲"
STATE_WATCH = "监控中"
STATE_CORRUPT = "腐蚀"
STATE_FALLBACK = "退守"
STATE_PLAGUE = "瘟疫本"
STATE_PAUSED = "已暂停"


class EngineError(Exception):
    pass


class Engine(threading.Thread):
    def __init__(self, cfg, digits, log, on_state):
        super().__init__(daemon=True)
        self.cfg = cfg
        self.digits = digits
        self._log = log
        self._on_state = on_state

        self.hwnd = None
        self.stop_event = threading.Event()
        self.pause_event = threading.Event()

        self._tpl_cache = {}
        self._dry = bool(cfg["safety"]["dry_run"])
        self._last_pollution = None

    # ------------------------------------------------------------ 工具
    def log(self, text, tag="info"):
        self._log(text, tag)

    def state(self, s):
        self._on_state(s)

    def _anchor(self, name):
        a = self.cfg.get("anchors", {}).get(name)
        if not a or a.get("x") is None:
            raise EngineError("还没标定「%s」，先点界面上的「标定」" % name)
        return a

    def _tpl(self, name):
        if name in self._tpl_cache:
            return self._tpl_cache[name]
        a = self._anchor(name)
        path = a.get("tpl")
        if not path:
            self._tpl_cache[name] = None
            return None
        full = path if os.path.isabs(path) else os.path.join(ROOT, path)
        img = Image.open(full).convert("RGB") if os.path.exists(full) else None
        self._tpl_cache[name] = img
        return img

    def _foreground(self):
        if winapi.is_foreground(self.hwnd):
            return True
        ok = winapi.to_foreground(self.hwnd)
        if not ok:
            self.log("顶不到前台，可能被别的窗口挡着", "warn")
        return ok

    def _click(self, name, why=""):
        a = self._anchor(name)
        label = "[演练] " if self._dry else ""
        self.log("%s点击 %s %s" % (label, name, why), "act")
        if self._dry:
            return True
        if not self._foreground():
            return False
        winapi.click(self.hwnd, a["x"], a["y"])
        time.sleep(float(self.cfg["game"]["click_delay"]))
        return True

    def _wait(self, seconds):
        """可被停止打断的等待。"""
        end = time.time() + seconds
        while time.time() < end:
            if self.stop_event.is_set():
                return False
            if self.pause_event.is_set():
                return True
            time.sleep(0.15)
        return True

    # ------------------------------------------------------------ 读污染度
    def read_pollution(self, img=None):
        box = self.cfg["pollution"].get("region")
        if not box:
            self.log("还没圈定污染度的数字区域", "warn")
            return None
        if img is None:
            try:
                img = winapi.capture(self.hwnd)
            except Exception as e:
                self.log("抓图失败：%s" % e, "warn")
                return None
        crop = vision.region(img, box)
        text, conf = self.digits.read(crop)
        if not text or set(text) - set("0123456789"):
            return None
        if conf < float(self.cfg["pollution"]["min_confidence"]):
            self.log("污染度读不准（%s，置信 %.2f）" % (text, conf), "warn")
            return None
        self._last_pollution = int(text)
        return int(text)

    # ------------------------------------------------------------ 动作
    def enter_plague(self):
        self.state(STATE_PLAGUE)
        return self._click("plague_enter", "→ 进瘟疫本")

    def enter_fallback(self):
        self.state(STATE_FALLBACK)
        fb = self.cfg["fallback"]
        self.log("断粮了，转去 %s %s 刷装备" % (fb["chapter"], fb["stage"]), "warn")
        return self._click("fallback_entry", "→ 退守关卡")

    def corrupt_once(self):
        """
        走一遍腐蚀流程，返回污染度变化量。
        变化量 <= 0 就说明没料可腐蚀了。
        """
        self.state(STATE_CORRUPT)
        before = self.read_pollution()
        if before is None:
            return None

        ok = self._click("cube_button", "打开方块")
        if not ok:
            return None
        self._wait(float(self.cfg["game"]["ui_delay"]))

        self._click("cube_tab_corrupt", "切到腐蚀页")
        self._wait(0.6)

        rounds = max(1, int(self.cfg["corrupt"].get("rounds", 1)))
        for i in range(rounds):
            if self.stop_event.is_set():
                break
            self._click("cube_confirm", "确认腐蚀")
            self._wait(1.0)

        # 关掉方块界面：有标定关按钮就点，没有就按 Esc
        close = self.cfg.get("anchors", {}).get("cube_close")
        if close and close.get("x") is not None and not self._dry:
            self._click("cube_close", "关闭方块")
        elif not self._dry:
            self._foreground()
            self.press_key(0x1B)      # ESC
        self._wait(1.0)

        after = self.read_pollution()
        if after is None or before is None:
            return None
        d = after - before
        self.log("腐蚀一轮：%d → %d（%+d）" % (before, after, d), "ok")
        return d

    def press_key(self, vk, up=True):
        import ctypes
        winapi.user32.keybd_event(vk, 0, 0, 0)
        time.sleep(0.03)
        winapi.user32.keybd_event(vk, 0, 2, 0)

    def open_chests(self, img=None):
        """看到蓝箱就点。没标定就跳过。"""
        tpl = None
        try:
            tpl = self._tpl("chest_blue")
        except EngineError:
            return 0
        if tpl is None:
            return 0
        if img is None:
            img = winapi.capture(self.hwnd)
        score, x, y = vision.find(img, tpl, min_score=0.78)
        if x is None:
            return 0
        self.log("看到蓝箱（%.2f）" % score, "act")
        if not self._dry and self._foreground():
            winapi.click(self.hwnd, x, y)
            time.sleep(float(self.cfg["game"]["click_delay"]))
        return 1

    # ------------------------------------------------------------ 主循环
    def run(self):
        self.stop_event.clear()
        try:
            self._loop()
        except EngineError as e:
            self.log(str(e), "err")
        except Exception as e:
            self.log("循环异常：%s" % e, "err")
        finally:
            winapi.release_mouse()
            self.state(STATE_IDLE)
            self.log("已停止", "warn")

    def _loop(self):
        hwnd = winapi.find_game(self.cfg["game"]["title_keywords"])
        if not hwnd:
            raise EngineError("找不到游戏窗口，先把游戏打开")
        self.hwnd = hwnd

        missing = cfgmod.missing_anchors(self.cfg)
        if missing:
            names = "、".join(missing)
            raise EngineError("还没标定：%s" % names)

        w, h = winapi.client_size(hwnd)
        self.log("找到窗口 hwnd=%d，客户区 %dx%d" % (hwnd, w, h))

        try:
            probe = winapi.capture(hwnd)
            ratio = winapi.screen_nonblack(probe)
            if ratio < 0.02:
                self.log("抓图是黑屏，这游戏可能抓不到画面", "err")
            else:
                self.log("抓图正常（非黑 %.0f%%）" % (ratio * 100))
        except Exception as e:
            self.log("抓图失败：%s" % e, "err")
            return

        low = int(self.cfg["pollution"]["low"])
        ret = int(self.cfg["pollution"]["return"])
        every = float(self.cfg["pollution"]["read_every"])
        started = time.time()
        max_s = float(self.cfg["safety"]["max_hours"]) * 3600

        self.state(STATE_WATCH)
        while not self.stop_event.is_set():
            if self.pause_event.is_set():
                self.state(STATE_PAUSED)
                time.sleep(0.3)
                continue

            if time.time() - started > max_s:
                self.log("到运行时长上限了，收工", "warn")
                break

            try:
                p = self.read_pollution()
            except Exception as e:
                self.log("读污染度出错：%s" % e, "warn")
                p = None

            if p is None:
                self.state(STATE_WATCH)
                if not self._wait(every):
                    break
                continue

            self.state(STATE_WATCH)

            if p < low:
                d = self.corrupt_once()
                if d is None or d <= 0:
                    self.enter_fallback()
                    if not self._wait(float(self.cfg["fallback"]["retry_every"])):
                        break
                else:
                    if not self._wait(every):
                        break
            elif p >= ret:
                self.enter_plague()
                if not self._wait(60):
                    break
            else:
                self.open_chests()
                if not self._wait(every):
                    break

    # ------------------------------------------------------------ 控制
    def pause(self):
        self.pause_event.set()

    def resume(self):
        self.pause_event.clear()

    @property
    def paused(self):
        return self.pause_event.is_set()

    def stop(self):
        self.stop_event.set()
        self.pause_event.clear()
