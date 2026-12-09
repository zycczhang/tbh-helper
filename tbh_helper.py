# -*- coding: utf-8 -*-
"""
TBH小助手 —— 主程序

竖屏小窗，挂在游戏旁边。只做三件事：看污染度、补货腐蚀、断粮退守。

第一次使用顺序：
    1. 打开游戏，停在能看到污染度数字的界面
    2. 点「区域」框住分子那个数字（左键定左上角，右键定右下角）
    3. 点「数字」，把框里的数字念给程序听，重复几次凑齐 0~9
    4. 点「标定」，按提示依次把鼠标停在各个按钮上，按 F8 记录
    5. 保持「演练模式」开，点开始看它挑的地方对不对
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
TPL_DIR = os.path.join(ROOT, "assets", "templates")
DIGIT_PATH = os.path.join(ROOT, "assets", "digits.npz")

BG = "#14120F"
PANEL = "#1C1913"
PANEL2 = "#241F18"
INSET = "#181510"
LINE = "#332C22"
LINE2 = "#463B2B"
INK = "#E9E3D5"
INK2 = "#A79E8C"
INK3 = "#6E665A"
AMBER = "#D9B22B"
RUST = "#B0512F"
JADE = "#5E8B6E"

F_UI = ("Microsoft YaHei UI", 9)
F_SMALL = ("Microsoft YaHei UI", 8)
F_TINY = ("Microsoft YaHei UI", 7)
F_NUM = ("Consolas", 22)
F_NUM_S = ("Consolas", 9)

RARITY_COLORS = {"灰": "#8B8579", "白": "#CFC9B8", "绿": "#6E9B5E",
                 "蓝": "#5C8BB8", "紫": "#8C6BB0", "橙": "#C8813B"}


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

        self._build_ui()
        self._install_hook()
        self.protocol("WM_DELETE_WINDOW", self.on_close)
        self.after(120, self._drain)
        self.after(500, self._tick)
        self.log("就绪。第一次用先点「区域」和「数字」。", "dim")

    # ================================================================ UI
    def _build_ui(self):
        w = int(self.cfg["window"]["width"])
        h = int(self.cfg["window"]["height"])
        self.title("TBH小助手")
        self.configure(bg=BG)
        self.geometry("%dx%d" % (w, h))
        self.resizable(False, True)
        try:
            self.attributes("-topmost", bool(self.cfg["window"]["topmost"]))
            self.attributes("-alpha", float(self.cfg["window"]["opacity"]))
        except Exception:
            pass

        # ---- 标题栏
        bar = tk.Frame(self, bg="#221D16", height=28)
        bar.pack(fill="x")
        bar.pack_propagate(False)
        self.dot = tk.Label(bar, text="●", fg=INK3, bg="#221D16", font=("", 8))
        self.dot.pack(side="left", padx=(10, 5))
        tk.Label(bar, text="TBH小助手", fg=INK, bg="#221D16",
                 font=("Microsoft YaHei UI", 9, "bold")).pack(side="left")

        body = tk.Frame(self, bg=BG)
        body.pack(fill="both", expand=True, padx=12, pady=9)

        # ---- 状态条
        strip = tk.Frame(body, bg=PANEL2, highlightbackground=LINE2,
                         highlightthickness=1)
        strip.pack(fill="x", pady=(0, 9))
        self.mode_lbl = tk.Label(strip, text="空闲", fg=AMBER, bg=PANEL2,
                                 font=F_UI, anchor="w")
        self.mode_lbl.pack(side="left", padx=8, pady=4)
        self.time_lbl = tk.Label(strip, text="00:00:00", fg=INK3, bg=PANEL2,
                                 font=F_NUM_S)
        self.time_lbl.pack(side="right", padx=8)

        # ---- 污染度
        head = tk.Frame(body, bg=BG)
        head.pack(fill="x")
        tk.Label(head, text="污染度", fg=INK3, bg=BG, font=F_SMALL).pack(side="left")
        self.poll_val = tk.Label(head, text="--", fg=AMBER, bg=BG, font=F_NUM)
        self.poll_val.pack(side="right")

        self.bar = tk.Canvas(body, height=10, bg=INSET, highlightthickness=1,
                             highlightbackground=LINE2)
        self.bar.pack(fill="x", pady=(3, 4))
        self.bar.bind("<Configure>", lambda e: self._draw_bar())

        foot = tk.Frame(body, bg=BG)
        foot.pack(fill="x", pady=(0, 10))
        tk.Label(foot, text="补货线 %d" % self.cfg["pollution"]["low"],
                 fg=RUST, bg=BG, font=F_TINY).pack(side="left")
        self.spill_lbl = tk.Label(foot, text="", fg=AMBER, bg=BG, font=F_TINY)
        self.spill_lbl.pack(side="right")
        tk.Label(foot, text="返场线 %d" % self.cfg["pollution"]["return"],
                 fg=AMBER, bg=BG, font=F_TINY).pack(side="right", padx=(0, 8))

        # ---- 主按钮
        row = tk.Frame(body, bg=BG)
        row.pack(fill="x", pady=(0, 12))
        self.btn_go = tk.Button(row, text="开始  F10", command=self.toggle_run,
                                bg=AMBER, fg="#17140F", activebackground="#E5BE3A",
                                font=("Microsoft YaHei UI", 9, "bold"),
                                relief="flat", bd=0, pady=8, cursor="hand2")
        self.btn_go.pack(side="left", expand=True, fill="x")
        tk.Button(row, text="停止  F9", command=self.stop_run,
                  bg="#3A1E16", fg="#D08A70", activebackground="#4A2419",
                  activeforeground="#E8A78C", font=F_UI, relief="flat", bd=0,
                  pady=8, cursor="hand2").pack(side="left", expand=True,
                                               fill="x", padx=(6, 0))

        # ---- 退守
        self._section(body, "退守")
        fb = tk.Frame(body, bg="#1B2520", highlightbackground="#3A4A3F",
                      highlightthickness=1)
        fb.pack(fill="x", pady=(0, 12))
        tk.Label(fb, text="断粮时去这儿刷装备", fg="#7FB393", bg="#1B2520",
                 font=F_TINY).pack(anchor="w", padx=8, pady=(6, 2))
        frow = tk.Frame(fb, bg="#1B2520")
        frow.pack(fill="x", padx=8, pady=(0, 6))

        self.chapter_var = tk.StringVar(value=self.cfg["fallback"]["chapter"])
        self.stage_var = tk.StringVar(value=self.cfg["fallback"]["stage"])
        self._dark_option(frow, self.chapter_var, ["第1章", "第2章", "第3章"])
        self._dark_option(frow, self.stage_var,
                          ["1-1", "1-2", "1-3", "1-4", "1-5",
                           "2-1", "2-2", "2-3", "2-4", "2-5",
                           "3-1", "3-2", "3-3", "3-4", "3-5"])

        # ---- 腐蚀规则
        self._section(body, "腐蚀规则")
        tk.Label(body, text="稀有度不高于", fg=INK2, bg=BG,
                 font=F_SMALL).pack(anchor="w")
        chiprow = tk.Frame(body, bg=BG)
        chiprow.pack(fill="x", pady=(3, 7))
        self.chips = {}
        for name in ("灰", "白", "绿", "蓝", "紫"):
            lb = tk.Label(chiprow, text=name, font=F_SMALL, cursor="hand2",
                          padx=8, pady=2)
            lb.pack(side="left", padx=(0, 4))
            lb.bind("<Button-1>", lambda e, n=name: self._toggle_chip(n))
            self.chips[name] = lb
        self._refresh_chips()

        srow = tk.Frame(body, bg=BG)
        srow.pack(fill="x", pady=(0, 6))
        tk.Label(srow, text="等级不超过方块", fg=INK2, bg=BG,
                 font=F_SMALL).pack(side="left")
        self.cap_var = tk.StringVar(value=str(self.cfg["corrupt"]["level_cap"]))
        e = tk.Entry(srow, textvariable=self.cap_var, width=4, bg=INSET, fg=INK,
                     insertbackground=INK, relief="flat", font=F_NUM_S,
                     justify="right", highlightthickness=1,
                     highlightbackground=LINE2)
        e.pack(side="left", padx=6)
        tk.Label(srow, text="级", fg=INK3, bg=BG, font=F_TINY).pack(side="left")

        self.dry_var = tk.BooleanVar(value=bool(self.cfg["safety"]["dry_run"]))
        dry = tk.Checkbutton(body, text="演练模式（只记录，不真的点）",
                             variable=self.dry_var, command=self._sync_dry,
                             bg=BG, fg=INK, selectcolor=INSET, activebackground=BG,
                             activeforeground=INK, font=F_SMALL, anchor="w",
                             bd=0, highlightthickness=0)
        dry.pack(fill="x", pady=(0, 10))

        # ---- 今日
        self._section(body, "今日")
        self.stat_poll = self._kv(body, "净污染度", "+0")
        self.stat_corrupt = self._kv(body, "腐蚀累计", "0 件")
        tk.Frame(body, bg=BG, height=10).pack()

        # ---- 日志
        self._section(body, "日志")
        self.logbox = tk.Text(body, height=8, bg=INSET, fg=INK2, bd=0,
                              relief="flat", font=("Consolas", 8), wrap="word",
                              insertbackground=INK, padx=6, pady=4,
                              highlightthickness=1, highlightbackground=LINE)
        self.logbox.pack(fill="both", expand=True)
        for tag, color in (("info", INK2), ("ok", JADE), ("warn", AMBER),
                           ("err", RUST), ("act", "#7FA8D8"), ("dim", "#4E4740")):
            self.logbox.tag_config(tag, foreground=color)
        self.logbox.configure(state="disabled")

        # ---- 底部工具
        tools = tk.Frame(self, bg=BG)
        tools.pack(fill="x", padx=12, pady=(0, 8))
        for text, cmd in (("区域", self.pick_region), ("数字", self.teach_digit),
                          ("标定", self.calibrate), ("试读", self.test_read),
                          ("配置", self.open_config)):
            tk.Button(tools, text=text, command=cmd, bg=PANEL2, fg=INK2,
                      activebackground=PANEL, activeforeground=INK,
                      font=F_TINY, relief="flat", bd=0, padx=6, pady=4,
                      cursor="hand2").pack(side="left", expand=True, fill="x",
                                           padx=(0, 4))

    def _section(self, parent, title):
        f = tk.Frame(parent, bg=BG)
        f.pack(fill="x", pady=(0, 5))
        tk.Label(f, text=title, fg=INK3, bg=BG, font=F_TINY).pack(side="left")
        tk.Frame(f, bg=LINE, height=1).pack(side="left", fill="x",
                                            expand=True, padx=(8, 0), pady=(5, 0))

    def _kv(self, parent, k, v):
        f = tk.Frame(parent, bg=BG)
        f.pack(fill="x", pady=1)
        tk.Label(f, text=k, fg=INK2, bg=BG, font=F_SMALL).pack(side="left")
        val = tk.Label(f, text=v, fg=INK, bg=BG, font=F_SMALL)
        val.pack(side="right")
        return val

    def _dark_option(self, parent, var, values):
        m = tk.OptionMenu(parent, var, *values)
        m.configure(bg=INSET, fg=INK, activebackground=PANEL, activeforeground=INK,
                    relief="flat", bd=0, highlightthickness=1,
                    highlightbackground=LINE2, font=F_SMALL, width=6,
                    indicatoron=True)
        m["menu"].configure(bg=PANEL2, fg=INK, activebackground=AMBER,
                            activeforeground="#17140F", font=F_SMALL)
        m.pack(side="left", padx=(0, 6))
        return m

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
        self.after(120, self._drain)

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
        h = max(c.winfo_height(), 8)
        p = None
        try:
            p = int(self.poll_val.cget("text"))
        except Exception:
            p = None
        ret = max(1, int(self.cfg["pollution"]["return"]))
        low = int(self.cfg["pollution"]["low"])

        fill_w = 0 if p is None else int(min(1.0, p / ret) * (w - 2))
        if fill_w:
            c.create_rectangle(1, 1, fill_w, h - 1, fill=PANEL2, outline="")
            x = 1
            while x < fill_w:
                c.create_rectangle(x, 1, min(x + 4, fill_w), h - 1,
                                   fill="#E5BE3A" if p > ret else AMBER, outline="")
                x += 6
        mx = 1 + int(low / ret * (w - 2))
        c.create_line(mx, 0, mx, h, fill=RUST)
        if p is not None and p > ret:
            self.spill_lbl.configure(text="已够返场")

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

    def _sync_dry(self):
        self.cfg["safety"]["dry_run"] = bool(self.dry_var.get())
        self._save()

    def _save(self):
        # 从界面回收几个值
        self.cfg["fallback"]["chapter"] = self.chapter_var.get()
        self.cfg["fallback"]["stage"] = self.stage_var.get()
        try:
            self.cfg["corrupt"]["level_cap"] = int(self.cap_var.get())
        except Exception:
            pass
        try:
            cfgmod.save(self.cfg)
        except Exception as e:
            self.log("存配置失败：%s" % e, "err")

    # ================================================================ 热键
    def _install_hook(self):
        mapping = {self.cfg["hotkeys"]["pause"]: "pause",
                   self.cfg["hotkeys"]["stop"]: "stop"}
        self.hook = hotkeys.KeyboardHook(mapping, self._on_hotkey,
                                         lambda e: self.log(str(e), "err"))
        self.hook.start()
        if not self.hook.wait_ready():
            self.log("热键没装上，只能点按钮", "err")
        else:
            self.log("热键就绪：%s 暂停 / %s 停止"
                     % (self.cfg["hotkeys"]["pause"], self.cfg["hotkeys"]["stop"]),
                     "dim")

    def _on_hotkey(self, action):
        # 这段跑在钩子线程里，不能直接碰 tkinter，只能往队列扔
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
        if not self.cfg["pollution"].get("region"):
            messagebox.showwarning("还没圈区域",
                                   "先点「区域」，把污染度那个数字框起来。")
            return
        if not self.digits.known_digits:
            messagebox.showwarning("还不认识数字",
                                   "先点「数字」，把框里的数字念给程序听。")
            return

        self.engine = engmod.Engine(self.cfg, self.digits,
                                    self.log, lambda s: self.q.put(("state", s)))
        # 把读到的污染度也推给界面
        orig_read = self.engine.read_pollution

        def read_and_report(*a, **kw):
            v = orig_read(*a, **kw)
            if v is not None:
                self.q.put(("pollution", v))
            return v

        self.engine.read_pollution = read_and_report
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

    # ================================================================ 标定
    def _game_hwnd(self):
        hwnd = winapi.find_game(self.cfg["game"]["title_keywords"])
        if not hwnd:
            messagebox.showerror("找不到游戏", "先把游戏窗口打开。")
        return hwnd

    def _wait_f8(self, prompt):
        """
        弹一个置顶小窗，等用户把鼠标停在目标上按 F8。
        返回客户区坐标，或 None（取消）。
        """
        top = tk.Toplevel(self)
        top.title("定位")
        top.configure(bg=BG)
        top.attributes("-topmost", True)
        top.geometry("+%d+%d" % (self.winfo_x() + 20, self.winfo_y() + 40))
        tk.Label(top, text=prompt, fg=INK, bg=BG, font=F_UI,
                 wraplength=320, justify="left").pack(padx=14, pady=(12, 4))
        tk.Label(top, text="把鼠标停在目标上，按 F8 记录；Esc 取消",
                 fg=AMBER, bg=BG, font=F_SMALL).pack(padx=14, pady=(0, 12))

        result = {"pos": None, "done": False}

        def on_key(action):
            if action == "pick":
                result["pos"] = winapi.cursor_pos()
                result["done"] = True
            elif action == "cancel":
                result["done"] = True

        hk = hotkeys.KeyboardHook({"F8": "pick", "ESC": "cancel"}, on_key)
        hk.start()
        hk.wait_ready()
        try:
            while not result["done"]:
                top.update()
                time.sleep(0.03)
        finally:
            hk.stop()
            top.destroy()

        if not result["pos"]:
            return None
        hwnd = self._game_hwnd()
        if not hwnd:
            return None
        return winapi.screen_to_client(hwnd, *result["pos"])

    def calibrate(self):
        hwnd = self._game_hwnd()
        if not hwnd:
            return
        os.makedirs(TPL_DIR, exist_ok=True)
        self.withdraw()
        try:
            for key, desc in cfgmod.ANCHOR_PROMPTS:
                pos = self._wait_f8(desc)
                if pos is None:
                    self.log("跳过 %s" % key, "warn")
                    continue
                x, y = pos
                try:
                    img = winapi.capture(hwnd)
                except Exception as e:
                    self.log("抓图失败：%s" % e, "err")
                    continue
                half = 22
                box = (x - half, y - half, x + half, y + half)
                crop = vision.region(img, box)
                name = key + ".png"
                path = os.path.join(TPL_DIR, name)
                crop.save(path)
                self.cfg["anchors"][key] = {
                    "x": int(x), "y": int(y),
                    "tpl": os.path.join("assets", "templates", name),
                }
                self.log("记下 %s → (%d, %d)" % (key, x, y), "ok")
            cfgmod.save(self.cfg)
        finally:
            self.deiconify()

    def pick_region(self):
        hwnd = self._game_hwnd()
        if not hwnd:
            return
        self.withdraw()
        try:
            p1 = self._wait_f8("第一步：鼠标停在污染度数字的**左上角**")
            if p1 is None:
                return
            p2 = self._wait_f8("第二步：鼠标停在同一个数字的**右下角**")
            if p2 is None:
                return
            box = [min(p1[0], p2[0]), min(p1[1], p2[1]),
                   max(p1[0], p2[0]), max(p1[1], p2[1])]
            self.cfg["pollution"]["region"] = box
            self._save()
            self.log("污染度区域 = %s" % box, "ok")
            # 顺手把当前画面存一张，方便教学数字时对照
            try:
                img = winapi.capture(hwnd)
                vision.region(img, box).resize(
                    (vision.region(img, box).width * 3,
                     vision.region(img, box).height * 3)).save(
                    os.path.join(ROOT, "assets", "last_pollution.png"))
            except Exception:
                pass
        finally:
            self.deiconify()

    def teach_digit(self):
        hwnd = self._game_hwnd()
        if not hwnd:
            return
        box = self.cfg["pollution"].get("region")
        if not box:
            messagebox.showwarning("先圈区域", "点「区域」把数字框起来。")
            return
        try:
            img = winapi.capture(hwnd)
        except Exception as e:
            messagebox.showerror("抓图失败", str(e))
            return
        crop = vision.region(img, box)
        big = crop.resize((crop.width * 3, crop.height * 3))

        top = tk.Toplevel(self)
        top.title("教学数字")
        top.configure(bg=BG)
        top.attributes("-topmost", True)
        tk.Label(top, text="框里现在显示的数字是：", fg=INK, bg=BG,
                 font=F_UI).pack(padx=12, pady=(12, 6))
        photo = self._to_photo(big)
        lb = tk.Label(top, image=photo, bg=INSET, bd=1)
        lb.image = photo
        lb.pack(padx=12)
        var = tk.StringVar()
        e = tk.Entry(top, textvariable=var, bg=INSET, fg=AMBER, font=F_NUM_S,
                     insertbackground=INK, relief="flat", justify="center",
                     highlightthickness=1, highlightbackground=LINE2)
        e.pack(padx=12, pady=8, fill="x")
        e.focus_set()

        def do_learn():
            text = var.get().strip()
            if not text.isdigit():
                messagebox.showwarning("只填数字", "只填数字本身，比如 711", parent=top)
                return
            try:
                self.digits.learn(crop, text)
                self.digits.save()
                self.log("学会了：%s（现在认识 %s）"
                         % (text, "".join(self.digits.known_digits)), "ok")
                top.destroy()
            except Exception as ex:
                messagebox.showerror("学不会", str(ex), parent=top)

        tk.Button(top, text="记住了", command=do_learn, bg=AMBER, fg="#17140F",
                  relief="flat", bd=0, pady=6, cursor="hand2").pack(
            padx=12, pady=(0, 12), fill="x")

    def test_read(self):
        hwnd = self._game_hwnd()
        if not hwnd:
            return
        box = self.cfg["pollution"].get("region")
        if not box:
            self.log("还没圈区域", "warn")
            return
        try:
            img = winapi.capture(hwnd)
            crop = vision.region(img, box)
            text, conf = self.digits.read(crop)
            if text:
                self.log("试读：%s（置信 %.2f）" % (text, conf),
                         "ok" if conf >= 0.55 else "warn")
                if text.isdigit():
                    self._set_pollution(int(text))
            else:
                self.log("读不出来，先点「数字」教它", "warn")
        except Exception as e:
            self.log("试读失败：%s" % e, "err")

    def _to_photo(self, pil_img):
        from PIL import ImageTk
        return ImageTk.PhotoImage(pil_img)

    def open_config(self):
        path = cfgmod.CONFIG_PATH
        if not os.path.exists(path):
            self._save()
        try:
            os.startfile(path)          # Windows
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
