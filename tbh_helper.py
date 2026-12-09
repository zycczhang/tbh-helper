# -*- coding: utf-8 -*-
"""
TBH小助手 —— 主程序

竖屏小窗，挂在游戏旁边。自动看污染度、腐蚀装备、刷装备、回瘟疫、开宝箱。
界面识别不再写死坐标：截图后用 OCR 找标题 / 标签 / 按钮，按找到的位置点。

热键：F10 暂停 / F9 停止。
"""

import os
import queue
import threading
import time
import tkinter as tk
from tkinter import messagebox

import config as cfgmod
import engine as engmod
import hotkeys
import vision
import winapi

ROOT = os.path.dirname(os.path.abspath(__file__))
DIGIT_PATH = os.path.join(ROOT, "assets", "digit_templates")

# ---- 配色（深色暖调，和游戏 UI 接近）
BG = "#12100D"
CARD = "#1B1813"
CARD2 = "#221E18"
INSET = "#161310"
LINE = "#2C261D"
LINE2 = "#3B3226"
INK = "#EDE7D9"
INK2 = "#A69C88"
INK3 = "#6C6457"
AMBER = "#E0B32E"
AMBER_HI = "#F0C64A"
RUST = "#B8502C"
JADE = "#5F9470"
BLUE = "#6F9BC9"

F_UI = ("Microsoft YaHei UI", 9)
F_SMALL = ("Microsoft YaHei UI", 8)
F_TINY = ("Microsoft YaHei UI", 7)
F_NUM = ("Consolas", 26, "bold")
F_NUM_S = ("Consolas", 9)

RARITY_COLORS = {"灰": "#8B8579", "绿": "#6E9B5E", "蓝": "#5C8BB8",
                 "金": "#D4A53A", "红": "#B8502C"}

FARM_DIFFS = ["普通", "噩梦", "地狱", "折磨"]
PLAGUE_DIFFS = ["噩梦", "地狱", "折磨"]
CHAPTERS = ["第1章", "第2章", "第3章"]


def stage_values(chapter):
    """关卡下拉只放本章的 10 关：1-1..1-10 / 2-1..2-10 / 3-1..3-10。"""
    return ["%d-%d" % (int(chapter), s) for s in range(1, 11)]


class NumberField(tk.Frame):
    """[-] 数值 [+]，数字也可以直接改。"""

    def __init__(self, parent, value, lo, hi, step, command=None, width=4, bg=CARD):
        super().__init__(parent, bg=bg)
        self.lo, self.hi, self.step = lo, hi, step
        self.command = command
        self.var = tk.StringVar(value=str(value))

        self._btn("−", -1).pack(side="left")
        self.entry = tk.Entry(self, textvariable=self.var, width=width,
                              bg=INSET, fg=AMBER, insertbackground=AMBER,
                              relief="flat", bd=0, justify="center",
                              font=("Consolas", 10, "bold"),
                              highlightthickness=1, highlightbackground=LINE2)
        self.entry.pack(side="left", padx=3)
        self.entry.bind("<Return>", self._commit)
        self.entry.bind("<FocusOut>", self._commit)
        self._btn("+", 1).pack(side="left")

    def _btn(self, text, sign):
        b = tk.Button(self, text=text, width=2, bg=CARD2, fg=INK2,
                      activebackground=LINE2, activeforeground=INK,
                      relief="flat", bd=0, font=("Consolas", 10, "bold"),
                      cursor="hand2", command=lambda: self.bump(sign))
        return b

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


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.cfg = cfgmod.load()
        self.digits = vision.DigitReader(DIGIT_PATH)
        self.engine = None
        self.hook = None

        self.q = queue.Queue()
        self.started_at = None
        self.running = False
        self._checking = False

        self._build_ui()
        self._install_hook()
        self.protocol("WM_DELETE_WINDOW", self.on_close)
        self.after(100, self._drain)
        self.after(500, self._tick)
        self.log("就绪。打开游戏后点「开始」即可自动挂机。", "dim")
        self.after(500, self.self_check)

    # ================================================================ UI
    def _build_ui(self):
        w = int(self.cfg["window"]["width"])
        h = int(self.cfg["window"]["height"])
        self.title("TBH小助手")
        self.configure(bg=BG)
        self.geometry("%dx%d" % (w, h))
        self.minsize(400, 620)
        self.resizable(False, True)
        try:
            self.attributes("-alpha", float(self.cfg["window"]["opacity"]))
        except Exception:
            pass

        # ---- 标题栏
        bar = tk.Frame(self, bg=CARD2, height=30)
        bar.pack(fill="x")
        bar.pack_propagate(False)
        self.dot = tk.Label(bar, text="●", fg=INK3, bg=CARD2, font=("", 8))
        self.dot.pack(side="left", padx=(12, 6))
        tk.Label(bar, text="TBH 小助手", fg=INK, bg=CARD2,
                 font=("Microsoft YaHei UI", 10, "bold")).pack(side="left")
        tk.Label(bar, text="v%s" % self.cfg["app"]["version"], fg=INK3, bg=CARD2,
                 font=F_TINY).pack(side="right", padx=10)
        self.mode_lbl = tk.Label(bar, text="空闲", fg=AMBER, bg=CARD2, font=F_SMALL)
        self.mode_lbl.pack(side="right", padx=8)

        # 工具条先占住底部，避免内容多时被挤出窗口
        tools = tk.Frame(self, bg=BG)
        tools.pack(side="bottom", fill="x", padx=12, pady=(0, 10))
        for text, cmd in (("自检", self.self_check), ("试读", self.test_read),
                          ("配置", self.open_config)):
            tk.Button(tools, text=text, command=cmd, bg=CARD2, fg=INK2,
                      activebackground=LINE, activeforeground=INK,
                      font=F_TINY, relief="flat", bd=0, padx=6, pady=5,
                      cursor="hand2").pack(side="left", expand=True, fill="x",
                                           padx=(0, 5))

        body = tk.Frame(self, bg=BG)
        body.pack(fill="both", expand=True, padx=12, pady=(10, 8))

        # ---- 污染度卡片
        card = self._card(body)
        head = tk.Frame(card, bg=CARD)
        head.pack(fill="x", padx=12, pady=(10, 0))
        tk.Label(head, text="污染度", fg=INK3, bg=CARD, font=F_SMALL).pack(side="left")
        self.time_lbl = tk.Label(head, text="00:00:00", fg=INK3, bg=CARD, font=F_NUM_S)
        self.time_lbl.pack(side="right")
        self.poll_val = tk.Label(card, text="--", fg=AMBER, bg=CARD, font=F_NUM,
                                 anchor="w")
        self.poll_val.pack(fill="x", padx=12, pady=(0, 2))

        self.bar = tk.Canvas(card, height=18, bg=CARD, highlightthickness=0)
        self.bar.pack(fill="x", padx=12, pady=(4, 4))
        self.bar.bind("<Configure>", lambda e: self._draw_bar())

        rows = tk.Frame(card, bg=CARD)
        rows.pack(fill="x", padx=12, pady=(0, 10))
        r1 = tk.Frame(rows, bg=CARD)
        r1.pack(fill="x", pady=2)
        tk.Label(r1, text="低于", fg=INK2, bg=CARD, font=F_SMALL).pack(side="left")
        self.low_field = NumberField(r1, self.cfg["pollution"]["low"], 0, 2000, 10,
                                     command=self._set_low)
        self.low_field.pack(side="left", padx=6)
        tk.Label(r1, text="去腐蚀", fg=INK3, bg=CARD, font=F_SMALL).pack(side="left")

        r2 = tk.Frame(rows, bg=CARD)
        r2.pack(fill="x", pady=2)
        tk.Label(r2, text="高于", fg=INK2, bg=CARD, font=F_SMALL).pack(side="left")
        self.ret_field = NumberField(r2, self.cfg["pollution"]["return"], 0, 2000, 10,
                                     command=self._set_return)
        self.ret_field.pack(side="left", padx=6)
        tk.Label(r2, text="回瘟疫", fg=INK3, bg=CARD, font=F_SMALL).pack(side="left")
        self.spill_lbl = tk.Label(r2, text="", fg=JADE, bg=CARD, font=F_TINY)
        self.spill_lbl.pack(side="right")

        # ---- 刷装备关卡
        card2 = self._card(body)
        self._card_title(card2, "刷装备关卡", "没装备可腐蚀时来这儿刷")
        row = tk.Frame(card2, bg=CARD)
        row.pack(fill="x", padx=12, pady=(0, 12))
        self.farm_diff = tk.StringVar(value=self.cfg["farm"]["difficulty"])
        self.farm_ch = tk.StringVar(value="第%d章" % int(self.cfg["farm"]["chapter"]))
        self.farm_st = tk.StringVar(value="%d-%d" % (int(self.cfg["farm"]["chapter"]),
                                                     int(self.cfg["farm"]["stage"])))
        self._option(row, self.farm_diff, FARM_DIFFS, 5, self._on_farm)
        self._option(row, self.farm_ch, CHAPTERS, 5, self._on_chapter)
        self.farm_st_menu = self._option(row, self.farm_st, stage_values(1), 5,
                                         self._on_farm)
        self._rebuild_stages()

        # ---- 瘟疫关卡
        card3 = self._card(body)
        self._card_title(card3, "瘟疫关卡", "返回时打的瘟疫")
        row2 = tk.Frame(card3, bg=CARD)
        row2.pack(fill="x", padx=12, pady=(0, 12))
        self.plague_diff = tk.StringVar(value=self.cfg["plague"]["difficulty"])
        self._option(row2, self.plague_diff, PLAGUE_DIFFS, 5, self._on_plague)
        tk.Label(row2, text="强度", fg=INK2, bg=CARD, font=F_SMALL).pack(side="left",
                                                                       padx=(14, 6))
        self.strength_field = NumberField(row2, self.cfg["plague"]["strength"], 1, 50, 1,
                                          command=self._set_strength)
        self.strength_field.pack(side="left")

        # ---- 选项
        opt = tk.Frame(body, bg=BG)
        opt.pack(fill="x", pady=(8, 0))
        self.chest_var = tk.BooleanVar(value=bool(self.cfg["chest"]["enabled"]))
        self._check(opt, "自动开宝箱", self.chest_var, self._sync_chest).pack(side="left")
        self.dry_var = tk.BooleanVar(value=bool(self.cfg["safety"]["dry_run"]))
        self._check(opt, "演练模式", self.dry_var, self._sync_dry).pack(side="left",
                                                                     padx=(16, 0))

        # ---- 腐蚀规则
        cr = tk.Frame(body, bg=BG)
        cr.pack(fill="x", pady=(8, 2))
        tk.Label(cr, text="腐蚀稀有度", fg=INK3, bg=BG, font=F_TINY).pack(side="left",
                                                                       padx=(2, 6))
        self.chips = {}
        for name in ("灰", "绿", "蓝", "金", "红"):
            lb = tk.Label(cr, text=name, font=F_TINY, cursor="hand2",
                          padx=7, pady=2)
            lb.pack(side="left", padx=(0, 4))
            lb.bind("<Button-1>", lambda e, n=name: self._toggle_chip(n))
            self.chips[name] = lb
        self._refresh_chips()

        # ---- 主按钮
        row3 = tk.Frame(body, bg=BG)
        row3.pack(fill="x", pady=(10, 10))
        self.btn_go = tk.Button(row3, text="开始   F10", command=self.toggle_run,
                                bg=AMBER, fg="#17140F", activebackground=AMBER_HI,
                                activeforeground="#17140F",
                                font=("Microsoft YaHei UI", 10, "bold"),
                                relief="flat", bd=0, pady=9, cursor="hand2")
        self.btn_go.pack(side="left", expand=True, fill="x")
        tk.Button(row3, text="停止  F9", command=self.stop_run,
                  bg="#3A1C14", fg="#D08A70", activebackground="#4A2419",
                  activeforeground="#E8A78C", font=F_UI, relief="flat", bd=0,
                  pady=9, cursor="hand2").pack(side="left", expand=True,
                                               fill="x", padx=(8, 0))

        # ---- 今日
        st = tk.Frame(body, bg=CARD)
        st.pack(fill="x", pady=(0, 8))
        self.stat_poll = self._stat(st, "净污染度", "+0")
        self.stat_corrupt = self._stat(st, "腐蚀累计", "0 件")

        # ---- 日志
        self.logbox = tk.Text(body, height=7, bg=INSET, fg=INK2, bd=0,
                              relief="flat", font=("Consolas", 8), wrap="word",
                              insertbackground=INK, padx=8, pady=6,
                              highlightthickness=1, highlightbackground=LINE)
        self.logbox.pack(fill="both", expand=True)
        for tag, color in (("info", INK2), ("ok", JADE), ("warn", AMBER),
                           ("err", RUST), ("act", BLUE), ("dim", "#4E4740")):
            self.logbox.tag_config(tag, foreground=color)
        self.logbox.configure(state="disabled")

        # ---- 底部工具（已提前 pack 到窗口底部）

    def _card(self, parent):
        f = tk.Frame(parent, bg=CARD, highlightbackground=LINE,
                     highlightthickness=1)
        f.pack(fill="x", pady=(0, 8))
        return f

    def _card_title(self, card, title, hint=""):
        f = tk.Frame(card, bg=CARD)
        f.pack(fill="x", padx=12, pady=(9, 6))
        tk.Label(f, text=title, fg=INK, bg=CARD,
                 font=("Microsoft YaHei UI", 9, "bold")).pack(side="left")
        if hint:
            tk.Label(f, text=hint, fg=INK3, bg=CARD, font=F_TINY).pack(side="right")

    def _check(self, parent, text, var, command):
        return tk.Checkbutton(parent, text=text, variable=var, command=command,
                              bg=BG, fg=INK2, selectcolor=INSET,
                              activebackground=BG, activeforeground=INK,
                              font=F_SMALL, anchor="w", bd=0,
                              highlightthickness=0, cursor="hand2")

    def _stat(self, parent, k, v):
        f = tk.Frame(parent, bg=CARD)
        f.pack(side="left", expand=True, fill="x", padx=12, pady=8)
        tk.Label(f, text=k, fg=INK3, bg=CARD, font=F_TINY).pack(anchor="w")
        val = tk.Label(f, text=v, fg=INK, bg=CARD, font=F_SMALL)
        val.pack(anchor="w")
        return val

    def _option(self, parent, var, values, width, command):
        m = tk.OptionMenu(parent, var, *values, command=lambda _v: command())
        m.configure(bg=INSET, fg=INK, activebackground=CARD2, activeforeground=INK,
                    relief="flat", bd=0, highlightthickness=1,
                    highlightbackground=LINE2, font=F_SMALL, width=width,
                    cursor="hand2")
        m["menu"].configure(bg=CARD2, fg=INK, activebackground=AMBER,
                            activeforeground="#17140F", font=F_SMALL)
        m.pack(side="left", padx=(0, 6))
        return m

    # ================================================================ 配置同步
    def _set_low(self, v):
        self.cfg["pollution"]["low"] = v
        self._save()
        self._draw_bar()

    def _set_return(self, v):
        self.cfg["pollution"]["return"] = v
        self._save()
        self._draw_bar()

    def _set_strength(self, v):
        self.cfg["plague"]["strength"] = v
        self._save()

    def _chapter_num(self):
        return int(self.farm_ch.get().replace("第", "").replace("章", ""))

    def _rebuild_stages(self):
        """关卡下拉只保留本章的 10 关（启动时也要重建一次）。"""
        stages = stage_values(self._chapter_num())
        menu = self.farm_st_menu["menu"]
        menu.delete(0, "end")
        for s in stages:
            menu.add_command(label=s, command=lambda v=s: self._pick_stage(v))
        if self.farm_st.get() not in stages:
            self.farm_st.set(stages[0])
        self._on_farm()

    def _on_chapter(self):
        self._rebuild_stages()

    def _pick_stage(self, value):
        self.farm_st.set(value)
        self._on_farm()

    def _on_farm(self):
        self.cfg["farm"]["difficulty"] = self.farm_diff.get()
        ch = int(self.farm_ch.get().replace("第", "").replace("章", ""))
        st = int(self.farm_st.get().split("-")[1])
        self.cfg["farm"]["chapter"] = ch
        self.cfg["farm"]["stage"] = st
        self._save()

    def _on_plague(self):
        self.cfg["plague"]["difficulty"] = self.plague_diff.get()
        self._save()

    def _sync_chest(self):
        self.cfg["chest"]["enabled"] = bool(self.chest_var.get())
        self._save()

    def _sync_dry(self):
        self.cfg["safety"]["dry_run"] = bool(self.dry_var.get())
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
                    self.mode_lbl.configure(text=payload)
                elif kind == "pollution":
                    self._set_pollution(payload)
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

    def _set_pollution(self, p):
        self.poll_val.configure(text=str(p))
        self._draw_bar()

    def _draw_bar(self):
        c = self.bar
        c.delete("all")
        w = max(c.winfo_width(), 10)
        h = max(c.winfo_height(), 10)
        try:
            p = int(self.poll_val.cget("text"))
        except Exception:
            p = None
        ret = max(1, int(self.cfg["pollution"]["return"]))
        low = int(self.cfg["pollution"]["low"])

        pad = 1
        inner = w - 2 * pad
        # 底槽
        c.create_rectangle(pad, 4, w - pad, h - 4, fill=INSET, outline=LINE)
        # 填充
        if p is not None and p > 0:
            fill_w = pad + int(min(1.0, p / ret) * inner)
            color = JADE if p >= ret else AMBER
            c.create_rectangle(pad + 1, 5, max(pad + 2, fill_w), h - 5,
                               fill=color, outline="")
        # 腐蚀线
        if ret > 0:
            lx = pad + int(min(1.0, low / ret) * inner)
            c.create_line(lx, 1, lx, h - 1, fill=RUST, width=2)
        # 返场刻度
        c.create_line(w - pad - 1, 1, w - pad - 1, h - 1, fill=LINE2, width=2)
        if p is not None and p >= ret:
            self.spill_lbl.configure(text="已够返场", fg=JADE)
        elif p is not None and p < low:
            self.spill_lbl.configure(text="需要腐蚀", fg=AMBER)
        else:
            self.spill_lbl.configure(text="")

    def _refresh_chips(self):
        chosen = set(self.cfg["corrupt"]["rarities"])
        for n, lb in self.chips.items():
            if n in chosen:
                lb.configure(bg=RARITY_COLORS[n], fg="#1A1712")
            else:
                lb.configure(bg=INSET, fg=INK3)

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
                self.dot.configure(fg=JADE)
                self.log("继续", "ok")
            else:
                self.engine.pause()
                self.running = False
                self.btn_go.configure(text="继续  F10")
                self.dot.configure(fg=AMBER)
                self.log("暂停", "warn")
            return
        self.start_run()

    def start_run(self):
        self._save()
        self.engine = engmod.Engine(self.cfg, self.digits,
                                    self.log, lambda s: self.q.put(("state", s)))
        self.engine.on_pollution = lambda p: self.q.put(("pollution", p))
        self.engine.start()
        self.started_at = time.time()
        self.running = True
        self.btn_go.configure(text="暂停  F10")
        self.dot.configure(fg=JADE)
        mode = "演练" if self.cfg["safety"]["dry_run"] else "实跑"
        self.log("开始（%s）" % mode, "ok")

    def stop_run(self):
        if self.engine:
            self.engine.stop()
            self.engine = None
        self.running = False
        self.started_at = None
        self.btn_go.configure(text="开始  F10")
        self.dot.configure(fg=INK3)
        self.mode_lbl.configure(text="空闲")
        self.time_lbl.configure(text="00:00:00")
        winapi.release_mouse()
        self.log("已停止", "warn")

    # ================================================================ 自检 / 试读
    def _game_hwnd(self):
        hwnd = winapi.find_game(self.cfg["game"]["title_keywords"])
        if not hwnd:
            messagebox.showerror("找不到游戏", "先把游戏窗口打开。")
        return hwnd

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

    def test_read(self):
        hwnd = self._game_hwnd()
        if not hwnd:
            return
        threading.Thread(target=self._test_read_worker, args=(hwnd,),
                         daemon=True).start()

    def _test_read_worker(self, hwnd):
        try:
            img = winapi.capture(hwnd)
        except Exception as e:
            self.log("抓图失败：%s" % e, "err")
            return
        probe = engmod.Engine(self.cfg, self.digits, self.log, lambda s: None)
        probe.hwnd = hwnd
        ui = probe.identify(img)
        p = probe.read_pollution(img, ui)
        if p is not None:
            self.q.put(("pollution", p))
            self.log("试读：界面 %s，污染度 %d" % (ui, p), "ok")
        else:
            self.log("试读：界面 %s，读不出污染度" % ui, "warn")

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
        self._save()
        self.destroy()


def main():
    winapi.dpi_aware()
    app = App()
    app.mainloop()


if __name__ == "__main__":
    main()
