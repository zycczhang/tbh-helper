# -*- coding: utf-8 -*-
"""
engine.py —— 全自动主循环（基于 OCR 的界面导航）

所有点击位置都在**运行时**从截图里找（OCR 文字 + 像素特征），
不依赖硬编码坐标，换了窗口大小 / 分辨率也不会点偏。

识别到的界面：
    portal  传送门（选图）
    cube    魔方（腐蚀 / 炼金）
    battle  战斗 / 主界面

流程：
    战斗中：自动点掉队伍上方掉下来的宝箱
    每 read_every 秒开一次传送门读污染度：
        P < 腐蚀线   → 开魔方腐蚀；没装备可腐蚀 → 去刷装备关卡
        P ≥ 返场线   → 回瘟疫关卡打瘟疫
        其余        → 关掉弹窗继续挂机
"""

import re
import threading
import time

import vision
import winapi

# 界面上的固定文案
DIFFS = ("普通", "噩梦", "地狱", "折磨")
PLAGUE_DIFFS = ("噩梦", "地狱", "折磨")
CUBE_MODES = ("合成", "炼金术", "腐蚀", "制作", "装饰",
              "雕刻", "铭文", "移除", "供奉", "调谐")

# 装备稀有度（魔方九宫格外框颜色）
RARITIES = ("灰", "绿", "蓝", "金", "红")

# 魔方九宫格：相对「自动填充」文字中心的偏移（1212×1115 实测）
CUBE_SLOT_DX = (12, 62, 112)          # 3 列中心 x
CUBE_SLOT_DY = (-178, -126, -74)      # 3 行中心 y
CUBE_SLOT_HW = 21                     # 单格半宽
CUBE_SLOT_HH = 23                     # 单格半高
CUBE_CONFIRM_DX = 136                 # 「腐蚀」按钮在自动填充右边约 136px
CUBE_MAX_ROUNDS = 12                  # 一次自动腐蚀最多连做几轮（防死循环）

STATE_IDLE = "空闲"
STATE_WATCH = "监控中"
STATE_NAV = "导航"
STATE_CORRUPT = "腐蚀"
STATE_FARM = "刷装备"
STATE_PLAGUE = "瘟疫本"
STATE_PAUSED = "已暂停"

MATCH_MIN = 0.68


class EngineError(Exception):
    pass


class StopRequested(Exception):
    """用户点了停止。

    等待点直接抛出去，把正在做的那一串点击整个掐断——只靠「等完再检查
    标志位」的话，_wait 会瞬间返回，后面的点击会以最快的速度全点出去。
    """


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

        self._speed = 1.0              # 固定等待的倍率：自检时调小
        self._farming = False          # 现在是不是在刷装备关卡里
        self._in_plague = False        # 现在是不是已经在瘟疫关卡里（别重复点节点）
        self._last_pollution = None
        self._last_img = None
        # 本次运行的统计：开了多少宝箱、腐蚀一共拿到多少污染度
        self.stats = {"chests_farm": 0, "chests_plague": 0,
                      "corrupt_gain": 0, "corrupt_runs": 0}
        # 自动腐蚀：开关 + 间隔（分钟）+ 下一次的时间
        self.corrupt_enabled = True
        self.corrupt_every = 3.0
        self.next_corrupt = None
        self.sync_auto_corrupt()

    # ============================================================ 基础
    def log(self, text, tag="info"):
        self._log(text, tag)

    def state(self, s):
        self._on_state(s)

    def _foreground(self):
        if winapi.is_foreground(self.hwnd):
            return True
        ok = winapi.to_foreground(self.hwnd)
        if not ok:
            self.log("顶不到前台，可能被别的窗口挡着", "warn")
        return ok

    def _click_at(self, x, y, why=""):
        """按客户区绝对坐标点击。"""
        self.log("点击 %s (%d,%d)" % (why, x, y), "act")
        if not self._foreground():
            return False
        winapi.click(self.hwnd, int(x), int(y))
        self._pause(float(self.cfg["game"]["click_delay"]))
        return True

    def _right_click_at(self, x, y, why=""):
        """右键：魔方九宫格里把装备退回背包。"""
        self.log("右键 %s (%d,%d)" % (why, x, y), "act")
        if not self._foreground():
            return False
        winapi.click(self.hwnd, int(x), int(y), button="right")
        self._pause(float(self.cfg["game"]["click_delay"]))
        return True

    def _click_ratio(self, rx, ry, why=""):
        w, h = winapi.client_size(self.hwnd)
        return self._click_at(int(rx * w), int(ry * h), why)

    def _park_mouse(self):
        """把鼠标挪到窗口左上角的空地上。

        游戏里鼠标悬停在节点上会弹说明框，读污染度时正好挡在数字上；
        点完就把指针挪开，等它自己收起来。
        """
        try:
            w, h = winapi.client_size(self.hwnd)
            x, y = int(w * 0.06), int(h * 0.06)
            winapi.set_cursor_pos(*winapi.client_to_screen(self.hwnd, x, y))
            self._pause(0.4)
        except Exception:
            pass

    def _esc(self):
        # Esc 同样只发给有键盘焦点的窗口，先抢焦点（不点鼠标，避免误触弹窗）
        winapi.focus_window(self.hwnd)
        winapi.user32.keybd_event(0x1B, 0, 0, 0)
        time.sleep(0.04)
        winapi.user32.keybd_event(0x1B, 0, 2, 0)

    def _wheel(self, notches):
        """滚轮：负数是向下滚（看到更靠上的关卡节点）。"""
        self.log("滚动地图 %+d" % notches, "dim")
        for _ in range(abs(notches)):
            winapi.user32.mouse_event(0x0800, 0, 0, -120 if notches < 0 else 120, 0)
            time.sleep(0.10)

    def _wait(self, seconds):
        end = time.time() + seconds
        while time.time() < end:
            if self.stop_event.is_set():
                raise StopRequested()
            if self.pause_event.is_set():
                return True
            time.sleep(0.12)
        return True

    def _pause(self, seconds):
        """界面切换的固定等待；自检时 _speed < 1，会整体缩短。"""
        return self._wait(max(0.0, float(seconds) * self._speed))

    def _poll_until(self, fn, timeout, interval=0.2):
        """轮询直到条件成立，成立就立刻返回，不再干等固定时间。"""
        end = time.time() + float(timeout)
        while True:
            if self.stop_event.is_set():
                raise StopRequested()
            try:
                if fn():
                    return True
            except Exception:
                pass
            left = end - time.time()
            if left <= 0:
                return False
            time.sleep(min(interval, left))

    # ============================================================ 抓图 / 识别
    def _capture(self):
        img = winapi.capture(self.hwnd)
        self._last_img = img
        return img

    def _ocr(self, img, box=None):
        if img is None:
            img = self._last_img
        items = vision.ocr_items(img, box)
        if not items and not getattr(self, "_ocr_warned", False) \
                and vision.get_ocr() is None:
            self._ocr_warned = True
            self.log("OCR 不可用，检查 rapidocr-onnxruntime 是否装好", "err")
        return items

    def identify(self, img):
        """只看标题条判断当前在哪个弹窗。"""
        w, h = img.size
        box = (int(w * 0.28), int(h * 0.250), w, int(h * 0.335))
        texts = "".join(i["text"].replace(" ", "") for i in self._ocr(img, box))
        if "传送门" in texts:
            return "portal"
        if "魔方" in texts:
            return "cube"
        if "仓库" in texts:
            return "warehouse"
        return "battle"

    def read_pollution(self, img=None, ui=None):
        """传送门底部紫条 / 魔方左上角小紫框里的污染度。"""
        if img is None:
            img = self._capture()
        if ui is None:
            ui = self.identify(img)
        w, h = img.size

        min_conf = float(self.cfg["pollution"].get("min_confidence", 0.45))

        if ui == "portal":
            items = self._ocr(img, (int(w * 0.66), int(h * 0.690),
                                    int(w * 0.998), int(h * 0.740)))
            for it in items:
                m = re.search(r"(\d+)\s*/\s*(\d+)", it["text"])
                if m and it["score"] >= min_conf:
                    self._last_pollution = int(m.group(1))
                    return int(m.group(1))
            return None

        if ui == "cube":
            # 数字在魔方窗口左上角、标题栏上方；框放宽一点，防止第一位被切
            items = self._ocr(img, (int(w * 0.695), int(h * 0.243),
                                    int(w * 0.860), int(h * 0.286)))
            for it in items:
                m = re.search(r"(\d{2,5})", it["text"])
                if m and it["score"] >= min_conf:
                    self._last_pollution = int(m.group(1))
                    return int(m.group(1))
            return None
        return None

    # ============================================================ 打开 / 关闭弹窗
    def _press_menu_key(self):
        from hotkeys import vk_of
        vk = vk_of(self.cfg["game"].get("menu_key", "TAB")) or 0x09
        winapi.user32.keybd_event(vk, 0, 0, 0)
        time.sleep(0.04)
        winapi.user32.keybd_event(vk, 0, 2, 0)

    def close_panels(self):
        """Esc 关掉当前弹窗（这个游戏里 Esc 连底部菜单一起关）。"""
        self._esc()
        # 关弹窗是"必须等完"的状态变化，不跟自检一起加速
        self._wait(0.5)

    def _menu_visible(self, img=None):
        """底部菜单栏（背包 / 编队 那一排）是不是开着。

        Tab 是开关式的：关着按一下打开，开着再按一下就关掉，
        所以按 Tab 之前必须先看一眼，不能盲按。
        """
        if img is None:
            img = self._capture()
        w, h = img.size
        box = (int(w * 0.30), int(h * 0.60), int(w * 0.72), int(h * 0.73))
        texts = "".join(i["text"].replace(" ", "") for i in self._ocr(img, box))
        return ("背包" in texts) or ("编队" in texts)

    def _focus_game(self):
        """把键盘焦点真正交给游戏。

        Tab / Esc 只发给「有键盘焦点」的窗口：光用 SetForegroundWindow 把窗口
        顶到前台，焦点常常还在助手窗口上，按 Tab 就毫无反应。

        战斗画面 → 鼠标点一下**底部战斗带的水平中间**拿焦点；
        弹窗/别的页面开着 → 不点，免得误触按钮，只抢焦点。

        要点在战斗画面本身上（底下那条有角色、地面），点上面那块黑天空
        游戏收不到，键盘焦点还是拿不到。横向别用 0.35w（老版本）：
        那一点是左下角的「下一关」入口，点一下就进下一关。
        """
        img = self._capture()
        if self.identify(img) != "battle":
            winapi.focus_window(self.hwnd)
            return False

        w, h = img.size
        x, y = int(w * 0.5), int(h * 0.92)
        # 战斗带上方的天空是黑的；英雄页 / 背包页开着时那块被面板盖满，
        # 这时点下去会点到面板上的按钮，只抢焦点不点。
        if not self._is_empty(img, int(w * 0.5), int(h * 0.45)):
            self.log("上面那块被面板占着，只抢焦点不点", "dim")
            winapi.focus_window(self.hwnd)
            return False

        self.log("点一下战斗画面中间拿焦点 (%d,%d)" % (x, y), "act")
        winapi.to_foreground(self.hwnd)
        winapi.click(self.hwnd, x, y)
        self._pause(float(self.cfg["game"]["click_delay"]) * 0.6)
        return True

    @staticmethod
    def _is_empty(img, x, y, half=30, bright=90, max_bright_px=20):
        """(x, y) 周围一小块是不是空地：没有按钮/图标那种亮像素。

        战斗画面上方是纯黑背景，中间一定是空的；背包 / 英雄页开着时
        同一块地方全是装备图标，这时候宁可只抢焦点也不点。
        """
        g = vision.to_gray(img)
        h, w = g.shape[:2]
        x0, x1 = max(0, x - half), min(w, x + half)
        y0, y1 = max(0, y - half), min(h, y + half)
        if x1 <= x0 or y1 <= y0:
            return False
        return int((g[y0:y1, x0:x1] > bright).sum()) <= max_bright_px

    def _ensure_menu(self):
        """确保菜单栏开着；返回菜单当前是否可见。"""
        if self._menu_visible():
            self.log("菜单已开，跳过 Tab", "dim")
            return True
        self._focus_game()
        self.log("按 Tab 打开菜单", "act")
        self._press_menu_key()
        # 不干等：轮询菜单，出现就立刻返回
        return self._poll_until(self._menu_visible, 2.0, interval=0.2)

    def _open_panel(self, btn_key, title, state):
        """打开传送门 / 魔方：有别的弹窗先 Esc，再按菜单状态决定 Tab，最后点按钮。"""
        self.state(state)
        cur = self.identify(self._capture())
        if cur == title:
            return True

        ui = self.cfg["ui"]
        for attempt in range(2):
            if attempt == 0 and cur != "battle":
                self.close_panels()          # Esc 关弹窗（顺带把菜单关了）
            self._ensure_menu()
            self._click_ratio(ui[btn_key], ui["menu_button_y"], title + "按钮")
            # 轮询标题条：面板一出来就返回，不干等 ui_delay
            wait = float(self.cfg["game"]["ui_delay"]) * 1.8
            if self._poll_until(
                    lambda: self.identify(self._capture()) == title,
                    wait, interval=0.25):
                return True
            self.log("第 %d 次没打开%s" % (attempt + 1, title), "warn")
        return False

    def open_portal(self):
        ok = self._open_panel("btn_portal_x", "portal", STATE_NAV)
        if not ok:
            self.log("没打开传送门", "warn")
        return ok

    def open_cube(self):
        ok = self._open_panel("btn_cube_x", "cube", STATE_CORRUPT)
        if not ok:
            self.log("没打开魔方", "warn")
        return ok

    # ============================================================ 传送门导航
    def _find_text(self, items, want, exact=True, min_y=None, max_y=None):
        out = []
        for it in items:
            t = it["text"].replace(" ", "")
            if (t == want) if exact else (want in t):
                if min_y is not None and it["cy"] < min_y:
                    continue
                if max_y is not None and it["cy"] > max_y:
                    continue
                out.append(it)
        out.sort(key=lambda i: i["cy"])
        return out

    def select_difficulty(self, name):
        """点开难度下拉，选目标难度。"""
        img = self._capture()
        w, h = img.size
        head_box = (int(w * 0.745), int(h * 0.328), int(w * 0.925), int(h * 0.365))
        items = self._ocr(img, head_box)
        cur = None
        for it in items:
            if it["text"].strip() in DIFFS:
                cur = it
                break
        if cur is None:
            self.log("没找到难度按钮", "warn")
            return False
        if cur["text"].strip() == name:
            return True

        self._click_at(cur["cx"], cur["cy"], "难度下拉")
        self._pause(0.6)

        img = self._capture()
        list_box = (int(w * 0.72), int(h * 0.345), int(w * 0.96), int(h * 0.51))
        items = self._ocr(img, list_box)
        hits = [it for it in items
                if it["text"].strip() == name and it["cy"] > cur["cy"] + 4]
        if not hits:
            self.log("难度下拉里没找到「%s」" % name, "warn")
            self._esc()
            self._pause(0.4)
            return False
        self._click_at(hits[0]["cx"], hits[0]["cy"], "难度 %s" % name)
        self._pause(0.8)
        return True

    def select_tab(self, title):
        """点章节 / 瘟疫之地标签。"""
        img = self._capture()
        w, h = img.size
        box = (int(w * 0.655), int(h * 0.362), int(w * 0.998), int(h * 0.418))
        items = self._ocr(img, box)
        hits = self._find_text(items, title, exact=False)
        if not hits:
            self.log("没找到标签「%s」" % title, "warn")
            return False
        self._click_at(hits[0]["cx"], hits[0]["cy"], "标签 %s" % title)
        self._pause(0.8)
        return True

    # 地图面板的 OCR 框。下边界必须压到面板底部：1-1 是整张图最下面那个
    # 关卡，框短一点它就被切掉一半，OCR 会把「1-1」认成「L-L」，于是
    # 程序以为没有这一关，滚到底就放弃了。
    MAP_BOX = (0.645, 0.400, 0.998, 0.782)

    @classmethod
    def _map_box(cls, w, h):
        x0, y0, x1, y1 = cls.MAP_BOX
        return (int(w * x0), int(h * y0), int(w * x1), int(h * y1))

    MAP_OCR_SCALE = 1.5      # 关卡号很小，放大 1.5 倍 OCR 才不会把 1-1 认成 L-L

    def _map_items(self):
        img = self._capture()
        w, h = img.size
        x0, y0, x1, y1 = self._map_box(w, h)
        crop = img.crop((x0, y0, x1, y1))
        s = self.MAP_OCR_SCALE
        up = crop.resize((int(crop.width * s), int(crop.height * s)))
        items = self._ocr(up, (0, 0, up.width, up.height))
        for it in items:                       # 坐标换回整张截图
            for k in ("x0", "x1"):
                it[k] = int(it[k] / s) + x0
            for k in ("y0", "y1"):
                it[k] = int(it[k] / s) + y0
            it["cx"] = (it["x0"] + it["x1"]) // 2
            it["cy"] = (it["y0"] + it["y1"]) // 2
        return img, items, (int(w * 0.83), int(h * 0.56))

    # 关卡号字体很细，OCR 常把数字 1 认成 L / l / I（「1-1」→「L-L」）。
    # 只在「看起来像关卡号」的文字上做这层替换，中英文标题不受影响。
    STAGE_CONFUSABLES = str.maketrans({"L": "1", "l": "1", "I": "1",
                                       "|": "1", "O": "0", "o": "0",
                                       "S": "5", "B": "8"})

    @classmethod
    def _parse_stage(cls, text):
        m = re.search(r"(\d+)\s*[-–—]\s*(\d+)", text)
        if not m and re.search(r"[-–—]", text) and not re.search(r"[一-鿿]", text):
            fixed = text.translate(cls.STAGE_CONFUSABLES)
            m = re.search(r"(\d+)\s*[-–—]\s*(\d+)", fixed)
        if not m:
            return None
        return int(m.group(1)), int(m.group(2))

    MAP_SCROLL_NOTCHES = 8      # 一格只挪几个像素，滚 10 格才过一个关卡
    MAP_ROUNDS = 14
    THUMB_MOVED = 1.0           # 缩略图平均像素差超过这个值 = 地图真的动了

    def _stage_click_point(self, img, it):
        """关卡文字左边那个圆形节点才是可点的按钮，点文字没用。

        节点不一定是白色的（1-10 关就是红的），所以不按颜色找，而是在
        文字左侧那条带子里找「上下起伏最厉害」的一列——圆点有亮芯和深色
        描边，比底图花哨得多。找不到就退回固定偏移。
        """
        cx = it.get("cx", 0)
        x0 = it.get("x0", cx)
        x1 = it.get("x1", cx)
        y0 = it.get("y0", it.get("cy", 0))
        y1 = it.get("y1", it.get("cy", 0))
        if img is None or x1 <= x0:       # 没有截图/没有文字框，按经验偏移
            return x0 - max(8, int((y1 - y0 or 22) * 0.85)), it.get("cy", y0)
        hgt = max(8, y1 - y0)
        cy = (y0 + y1) // 2
        left = max(0, x0 - int(hgt * 3.2))
        band = img.convert("L").crop(
            (left, cy - int(hgt * 0.9), max(left + 2, x0 - 1), cy + int(hgt * 0.9)))
        w, bh = band.size
        expect = int(hgt * 0.85)
        if w < 4 or bh < 4:
            return x0 - expect, cy
        px = list(band.getdata())
        stds = []
        for col in range(w):
            c = px[col::w]
            m = sum(c) / len(c)
            stds.append((sum((v - m) ** 2 for v in c) / len(c)) ** 0.5)
        top = max(stds)
        if top < 12:                      # 一条平带子，认不出节点
            return x0 - expect, cy
        keep = [i for i, s in enumerate(stds) if s >= top * 0.6]
        runs, cur = [], [keep[0]]
        for i in keep[1:]:
            if i - cur[-1] <= 2:
                cur.append(i)
            else:
                runs.append(cur)
                cur = [i]
        runs.append(cur)
        best = min(runs, key=lambda r: abs(left + sum(r) / len(r) - (x0 - expect)))
        return left + int(sum(best) / len(best)), cy

    def _labels_from(self, items):
        """OCR 结果 → {(章,关): item}。"""
        out = {}
        for it in items:
            key = self._parse_stage(it["text"])
            if key:
                out[key] = it
        return out

    @staticmethod
    def _fmt_stages(keys):
        return " ".join("%d-%d" % k for k in keys) or "（没认到标签）"

    def _map_thumb(self, img=None):
        """地图区域的 64×64 灰度缩略图，用来判断「滚了没有」。"""
        img = img or self._capture()
        w, h = img.size
        return img.crop(self._map_box(w, h)).resize((64, 64)).convert("L")

    @staticmethod
    def _thumb_diff(a, b):
        from PIL import ImageChops, ImageStat
        if a is None or b is None:
            return 255.0
        return ImageStat.Stat(ImageChops.difference(a, b)).mean[0]

    def _thumb_settled(self, tries=8):
        """等这次滚动彻底停住，返回停下来那一帧。

        滚轮事件到游戏真正画出来有延迟：刚滚完立刻连拍两帧，拿到的还是
        一模一样的静止画面，会被误判成「没滚动」。所以先等画面动起来，
        动过之后再等到它停。
        """
        prev = self._map_thumb()
        started = False
        for _ in range(tries):
            self._pause(0.25)
            cur = self._map_thumb()
            if self._thumb_diff(prev, cur) > 0.5:
                started = True
                prev = cur
                continue
            if started:
                return cur
        return prev

    def _scroll_map(self, direction, mx, my, prev):
        """滚一下，返回 (地图是否真的动了, 新帧)。

        不能拿「OCR 认到的关卡标签变没变」当依据：滚 2 格只挪几个像素，
        标签根本不会变，会被误判成「滚到头了」，然后掉头、再判没变化、
        直接放弃——真正的原因却是滚得太少。
        """
        # 滚轮只会发给「鼠标下面那个窗口」，先确认游戏还在前台
        self._foreground()
        winapi.set_cursor_pos(*winapi.client_to_screen(self.hwnd, mx, my))
        self._pause(0.15)
        self._wheel(direction * self.MAP_SCROLL_NOTCHES)
        cur = self._thumb_settled()
        return self._thumb_diff(prev, cur) > self.THUMB_MOVED, cur

    def select_stage(self, chapter, stage):
        """在章节地图里滚到目标关卡并点它（点标签会弹「进入」框）。

        1-1 在地图最下面，关卡号越大越靠上；地图打开时停在最上面，
        滚轮往下（-120）才能看到低号关卡。每滚一次都用画面差判断动没动，
        一直滚到看见目标，或者两边都到头。
        """
        want = (int(chapter), int(stage))
        direction = -1                       # 先往下滚
        flipped = False
        moved_any = False
        prev = self._thumb_settled()

        for round_no in range(1, self.MAP_ROUNDS + 1):
            img, items, (mx, my) = self._map_items()
            labels = self._labels_from(items)
            if want in labels:
                x, y = self._stage_click_point(img, labels[want])
                self._click_at(x, y, "关卡 %d-%d" % want)
                self._pause(0.8)
                return True
            self.log("地图第 %d 轮：%s"
                     % (round_no, self._fmt_stages(tuple(sorted(labels)))), "dim")

            moved, prev = self._scroll_map(direction, mx, my, prev)
            if moved:
                moved_any = True
                continue

            # 没动：不是滚到头了，就是滚轮根本没送到地图上
            if moved_any or flipped:
                self.log("地图已经滚到头，没有关卡 %d-%d（看到过：%s）"
                         % (want[0], want[1],
                            self._fmt_stages(tuple(sorted(labels)))), "err")
                return False
            self.log("这个方向滚不动，换个方向", "dim")
            direction = -direction
            flipped = True

        self.log("地图里没找到关卡 %d-%d（看到过：%s）"
                 % (want[0], want[1],
                    self._fmt_stages(tuple(sorted(labels)))), "err")
        return False

    def click_enter(self):
        """关卡预览弹窗里的「进入」。弹窗有时要等一下才出来，重试两次。"""
        for attempt in range(2):
            img = self._capture()
            w, h = img.size
            box = (int(w * 0.54), int(h * 0.44), int(w * 0.96), int(h * 0.76))
            hits = self._find_text(self._ocr(img, box), "进入", exact=False)
            if hits:
                self._click_at(hits[0]["cx"], hits[0]["cy"], "进入")
                self._pause(1.0)
                return True
            if attempt == 0:
                self._pause(0.7)
        return False

    def set_plague_strength(self, target):
        """用 瘟疫强度 左右箭头把数值调到目标。"""
        for _ in range(40):
            img = self._capture()
            w, h = img.size
            box = (int(w * 0.76), int(h * 0.468), int(w * 0.90), int(h * 0.505))
            num = None
            for it in self._ocr(img, box):
                if re.fullmatch(r"\d{1,2}", it["text"].strip()):
                    num = it
                    break
            if num is None:
                self.log("读不到瘟疫强度", "warn")
                return False
            val = int(num["text"].strip())
            if val == int(target):
                return True
            step = 1 if int(target) > val else -1
            self._click_at(num["cx"] + step * 29, num["cy"], "强度 %+d" % step)
            self._pause(0.35)
        self.log("瘟疫强度没调到位", "warn")
        return False

    def start_farm_level(self):
        farm = self.cfg["farm"]
        ch, st = int(farm["chapter"]), int(farm["stage"])
        self.state(STATE_FARM)
        self.log("去刷装备：%s 第%d章 %d-%d"
                 % (farm["difficulty"], ch, ch, st), "warn")
        if not self.open_portal():
            return False
        self.select_difficulty(farm["difficulty"])
        if not self.select_tab("第%d章" % ch):
            return False
        self._pause(0.5)
        if not self.select_stage(ch, st):
            return False
        # 普通关卡会弹「进入」确认框；瘟疫点是直接进的
        self.click_enter()
        self._pause(1.2)
        self.close_panels()
        self._farming = True
        self._in_plague = False
        return True

    def start_plague_level(self):
        pl = self.cfg["plague"]
        self.state(STATE_PLAGUE)
        self.log("回瘟疫：%s 强度 %d" % (pl["difficulty"], int(pl["strength"])), "ok")
        if not self.open_portal():
            return False
        self.select_difficulty(pl["difficulty"])
        if not self.select_tab("瘟疫之地"):
            return False
        self._pause(0.6)
        self.set_plague_strength(int(pl["strength"]))

        img, items, _ = self._map_items()
        node = None
        for it in items:
            t = it["text"].replace(" ", "")
            if t.endswith("瘟疫之地") and len(t) > 4:
                node = it
                break
        if node is not None:
            # 节点标记在文字正上方（旗子 + 光圈）；实测点太靠上会落空，往下收一点
            self._click_at(node["cx"], node["cy"] - 35, "瘟疫节点")
            self._pause(2.0)
            # 鼠标停在节点上会浮出说明弹窗，挡住左上角的污染度数字
            self._park_mouse()
        else:
            self.log("没找到瘟疫节点", "warn")
            return False
        # 传送门留着不关：面板开着战斗照常跑，底部/左上角污染度实时更新
        self.log("传送门留着开，污染度实时可见", "dim")
        self._farming = False
        self._in_plague = True
        return True

    # ============================================================ 腐蚀
    def _cube_mode(self):
        """读魔方顶部的模式下拉当前值。"""
        img = self._capture()
        w, h = img.size
        box = (int(w * 0.70), int(h * 0.328), int(w * 0.93), int(h * 0.365))
        for it in self._ocr(img, box):
            if it["text"].strip() in CUBE_MODES:
                return it
        return None

    def _select_cube_mode(self, name):
        """把魔方模式切到 name（腐蚀 / 炼金术 …）。切换成功返回 True。"""
        cur = self._cube_mode()
        if cur is None:
            self.log("魔方里没找到模式下拉", "warn")
            return False
        if cur["text"].strip() == name:
            return True

        self._click_at(cur["cx"], cur["cy"], "模式下拉")
        self._pause(0.6)
        img = self._capture()
        w, h = img.size
        box = (int(w * 0.66), int(h * 0.345), int(w * 0.98), int(h * 0.63))
        hits = [it for it in self._ocr(img, box)
                if it["text"].strip() == name and it["cy"] > cur["cy"] + 4]
        if not hits:
            self.log("模式下拉里没找到「%s」" % name, "warn")
            self._esc()
            self._pause(0.4)
            return False
        self._click_at(hits[0]["cx"], hits[0]["cy"], "模式 " + name)
        self._pause(0.8)
        return True

    def _find_auto_fill(self, img=None):
        """找「自动填充」按钮。它下面的九宫格位置也靠它定位。"""
        if img is None:
            img = self._capture()
        for it in self._ocr(img):
            if "自动填充" in it["text"]:
                return it
        return None

    # ---------------------------------------------------------- 九宫格
    def _cube_slots(self, auto):
        """九宫格 9 个格子的 (中心x, 中心y, 截图框)，相对自动填充按钮定位。"""
        out = []
        for dy in CUBE_SLOT_DY:
            for dx in CUBE_SLOT_DX:
                cx = int(auto["cx"] + dx)
                cy = int(auto["cy"] + dy)
                out.append((cx, cy, (cx - CUBE_SLOT_HW, cy - CUBE_SLOT_HH,
                                     cx + CUBE_SLOT_HW, cy + CUBE_SLOT_HH)))
        return out

    def cube_slots(self, img=None):
        """读九宫格 9 格的稀有度；空格是 None；找不到自动填充返回 None。

        返回 (auto, [9 个稀有度])。
        """
        if img is None:
            img = self._capture()
        auto = self._find_auto_fill(img)
        if auto is None:
            return None, None
        return auto, [vision.cell_rarity(img.crop(box))
                      for _cx, _cy, box in self._cube_slots(auto)]

    def _evict_unwanted(self, auto, wanted):
        """右键把九宫格里没勾选的稀有度退回背包。

        返回 (退回件数, 最后还剩几件不该在格子里的)。
        """
        evicted = 0
        remaining = 0
        for _round in range(3):
            img = self._capture()
            hits = []
            for cx, cy, box in self._cube_slots(auto):
                r = vision.cell_rarity(img.crop(box))
                if r is not None and r not in wanted:
                    hits.append((cx, cy, r))
            remaining = len(hits)
            if not hits:
                break
            for cx, cy, r in hits:
                self._right_click_at(cx, cy, "退回%s装备" % r)
                evicted += 1
                self._pause(0.35)
        return evicted, remaining

    def _grid_after_fill(self, auto, tries=8):
        """点完自动填充后，等九宫格不再变化再读一次。

        填充有动画，固定等 0.9 秒容易在动画中间抓到空格，于是把「还没填完」
        当成「一件都没有」，白白判成没装备可腐蚀。
        """
        prev = None
        for _ in range(tries):
            got, slots = self.cube_slots()
            if got is None:
                got = auto           # 没识别到按钮就沿用一开始的位置
            if slots is not None and slots == prev:
                return got, slots    # 连续两次一样 = 画面稳定了
            prev = slots
            self._pause(0.4)
        return auto, prev

    def _fill_until_corrodible(self, auto, wanted, max_fills=4):
        """反复「自动填充 → 退回没勾选的」，直到格子里出现要腐蚀的装备。

        一次只塞 9 格。这 9 格全是不想要的颜色时，背包里可能还有想要的，
        必须再填一次才看得出来；只有「退回去的又原样填回来」才说明背包里
        真的没有能腐蚀的了。

        返回 (auto, 阵容)；确实没有可腐蚀的返回 (None, None)。
        """
        last_sig = None
        for _ in range(max_fills):
            self._click_at(auto["cx"], auto["cy"], "自动填充")
            auto, slots = self._grid_after_fill(auto)
            if slots is None:
                self.log("没找到「自动填充」按钮", "warn")
                return None, None

            if any(r in wanted for r in slots):
                evicted, left = self._evict_unwanted(auto, wanted)
                if evicted:
                    self.log("退回 %d 件没勾选的稀有度" % evicted, "dim")
                if left:
                    # 还有不该腐蚀的装备留在格子里，宁可不做也不能溶掉
                    self.log("九宫格里还剩 %d 件没勾选的装备，这轮不腐蚀" % left,
                             "err")
                    return None, None
                _a, after = self.cube_slots()
                if after is None:
                    after = slots
                self.log("腐蚀阵容：%s" % "".join(r or "·" for r in after), "dim")
                return auto, after

            if not any(slots):
                self.log("九宫格是空的，没装备可腐蚀", "warn")
                return None, None

            # 这批全是不想要的：退回背包，再填一次看下一批
            sig = tuple(slots)
            _evicted, left = self._evict_unwanted(auto, wanted)
            if left:
                self.log("九宫格里还剩 %d 件没勾选的装备，这轮不腐蚀" % left, "err")
                return None, None
            if sig == last_sig:
                self.log("填进来的全是不勾选的稀有度（%s），没装备可腐蚀"
                         % "".join(r or "·" for r in slots), "warn")
                return None, None
            last_sig = sig
            self.log("这批没有要腐蚀的稀有度，退回后再填一次", "dim")

        self.log("连填 %d 次都没有能腐蚀的装备" % max_fills, "warn")
        return None, None

    def _corrupt_round(self, auto, wanted):
        """腐蚀一轮：自动填充 → 退回没勾选的 → 点腐蚀 → 读污染度。

        返回 (是否真腐蚀了, auto, 腐蚀后的污染度)。
        """
        auto, slots = self._fill_until_corrodible(auto, wanted)
        if slots is None:
            return False, auto, None

        # 自动填充右边的「腐蚀」按钮
        self._click_at(auto["cx"] + CUBE_CONFIRM_DX, auto["cy"], "确认腐蚀")
        # 腐蚀有动画，等它放完再读污染度
        self._pause(1.6)
        return True, auto, self.read_pollution(ui="cube")

    def corrupt_all(self, max_rounds=None):
        """定时腐蚀的一次任务：开魔方，一直腐蚀到没有能腐蚀的装备为止。

        到点不是「腐蚀一轮九宫格就走」，而是填满 → 腐蚀 → 再填 → 再腐蚀，
        直到「自动填充」填进来的东西里一件勾选稀有度都没有，才关面板退出。

        返回这次一共涨了多少污染度；一件都没腐蚀返回 None。
        """
        if max_rounds is None:
            max_rounds = CUBE_MAX_ROUNDS
        self.state(STATE_CORRUPT)
        if not self.open_cube():
            return None
        try:
            if not self._select_cube_mode("腐蚀"):
                return None

            auto = self._find_auto_fill()
            if auto is None:
                self.log("没找到「自动填充」按钮", "warn")
                return None

            wanted = set(str(r)
                         for r in (self.cfg["corrupt"].get("rarities") or [])
                         if str(r) in RARITIES)
            if not wanted:
                self.log("一个稀有度都没勾选，这轮不腐蚀", "warn")
                return None

            last = self.read_pollution(ui="cube")
            total = 0
            rounds = 0
            while rounds < max_rounds:
                ok, auto, after = self._corrupt_round(auto, wanted)
                if not ok:
                    break
                rounds += 1
                self._stat("corrupt_runs", 1)
                if last is not None and after is not None:
                    d = after - last
                    total += d
                    self._stat("corrupt_gain", d)
                    self.log("腐蚀第 %d 轮：%s → %s（%+d）"
                             % (rounds, last, after, d), "ok")
                else:
                    self.log("腐蚀第 %d 轮（污染度没读出来）" % rounds, "ok")
                if after is not None:
                    last = after

            if rounds == 0:
                return None
            if rounds >= max_rounds:
                self.log("连腐蚀 %d 轮还有装备，先停下，等下一轮定时"
                         % max_rounds, "warn")
            else:
                self.log("腐蚀完了，一共动 %d 轮" % rounds, "ok")
            return total
        finally:
            self.close_panels()
            self._pause(0.6)

    # ============================================================ 宝箱
    def watch_chests(self, img, panel_open=False, count=True):
        ch = self.cfg["chest"]
        if not ch.get("enabled", True):
            return 0
        # 宝箱只在战斗画面上方那条带子里找：
        # 面板开着时从面板下方开始（免得把面板里的东西当成宝箱），
        # 到 y=0.86 为止（再往下就是战斗画面，不参与识别）
        y0 = 0.81 if panel_open else 0.70
        found = vision.find_chests(img, y0_ratio=y0,
                                   min_w=int(ch.get("min_w", 50)),
                                   max_w=int(ch.get("max_w", 110)))
        if not found:
            return 0
        opened = 0
        for cx, cy, ww, hh in found:
            self.log("宝箱 %d,%d (%dx%d)" % (cx, cy, ww, hh), "act")
            if self._click_at(cx, cy, "宝箱"):
                opened += 1
        if count and opened:
            # 瘟疫本和装备本分开记：两边掉的箱子价值不一样
            self._stat("chests_plague" if self._in_plague else "chests_farm",
                       opened)
        self._pause(0.5)
        if not panel_open:
            self._esc()
        return len(found)

    # ============================================================ 读污染度
    def poll(self):
        """读一次污染度：哪个面板开着就读哪个，都没开才去开传送门。

        魔方页左上角也有污染度数字，正在腐蚀时不用再切成传送门来回切。
        """
        img = self._capture()
        ui = self.identify(img)
        if ui in ("portal", "cube"):
            p = self.read_pollution(img, ui)
            if p is not None:
                return p
        if not self.open_portal():
            return None
        img = self._capture()
        p = self.read_pollution(img, "portal")
        if p is not None:
            return p
        if self.select_tab("瘟疫之地"):
            self._pause(0.5)
            return self.read_pollution(self._capture(), "portal")
        return None

    # ============================================================ 流水线自检
    def self_check(self):
        """把主循环用到的界面操作按顺序走一遍，每步当场验证。

        顺序：抓图 → 关弹窗 → 菜单(Tab) → 传送门 → 污染度 → 刷装备地图
              → 瘟疫(难度/强度/节点) → 魔方 → 模式 → 腐蚀 → 自动填充 → 宝箱

        只做可回退的操作：不点「确认腐蚀」，不进任何关卡。
        返回是否全部通过。
        """
        if self.hwnd is None:
            self.hwnd = winapi.find_game(self.cfg["game"]["title_keywords"])
        if not self.hwnd:
            self.log("自检：没找到游戏窗口，先打开游戏", "err")
            return False

        results = []
        speed_backup = self._speed
        self._speed = 0.3                    # 界面切换的固定等待缩到 30%
        self.stop_event.clear()

        def step(name, fn):
            if self.stop_event.is_set():
                return None
            self.log("自检 ▸ %s" % name, "dim")
            t0 = time.time()
            try:
                res = fn()
            except StopRequested:
                raise
            except Exception as e:
                res = (False, "异常：%s" % e)
            if not isinstance(res, tuple):
                res = (bool(res), "")
            ok, detail = res
            ms = (time.time() - t0) * 1000
            self.log("自检 %s %s（%.0fms）%s"
                     % ("✓" if ok else "✗", name, ms,
                        ("：" + detail) if detail else ""),
                     "ok" if ok else "warn")
            results.append(bool(ok))
            return ok

        # ---- 各步实现：都复用主循环里的同一套方法
        def s_capture():
            ratio = winapi.screen_nonblack(self._capture())
            return ratio >= 0.02, "非黑 %.0f%%" % (ratio * 100)

        def s_clean():
            ui = self.identify(self._capture())
            if ui == "battle":
                return True, "当前已在战斗画面"
            self.close_panels()
            self._pause(0.6)
            ui = self.identify(self._capture())
            return ui == "battle", "Esc 之后界面 = " + ui

        def s_menu():
            ok = self._ensure_menu()
            return ok, "底部菜单栏可见" if ok else "Tab 之后还是没看到菜单栏"

        def s_portal():
            ok = self.open_portal()
            return ok, "标题条识别为「传送门」" if ok else "没打开传送门"

        def s_pollution():
            p = self.read_pollution(self._capture(), "portal")
            note = ""
            if p is None and self.select_tab("瘟疫之地"):
                self._pause(0.5)
                p = self.read_pollution(self._capture(), "portal")
                note = "（切到瘟疫之地后读到）"
            if p is None:
                return False, "底部污染条没读出来"
            self._last_pollution = p
            self._on_pollution(p)
            return True, "污染度 %d%s" % (p, note)

        def s_farm():
            farm = self.cfg["farm"]
            ch = int(farm["chapter"])
            if not self.select_difficulty(farm["difficulty"]):
                return False, "难度没切到「%s」" % farm["difficulty"]
            if not self.select_tab("第%d章" % ch):
                return False, "没找到「第%d章」标签" % ch
            self._pause(0.5)
            _img, items, _pt = self._map_items()
            keys = [k for k in (self._parse_stage(it["text"]) for it in items) if k]
            if not keys:
                return False, "地图里没解析出 [章-关] 标签"
            return True, "第%d章 %s，识别到 %d 个关卡" % (ch, farm["difficulty"], len(keys))

        def s_plague():
            pl = self.cfg["plague"]
            if not self.select_tab("瘟疫之地"):
                return False, "没找到「瘟疫之地」标签"
            self._pause(0.6)
            if not self.select_difficulty(pl["difficulty"]):
                return False, "难度没切到「%s」" % pl["difficulty"]
            target = int(pl["strength"])
            if not self.set_plague_strength(target):
                return False, "瘟疫强度没调到 %d" % target
            _img, items, _pt = self._map_items()
            node = any(it["text"].replace(" ", "").endswith("瘟疫之地")
                       and len(it["text"].replace(" ", "")) > 4 for it in items)
            if not node:
                return False, "地图里没找到瘟疫节点"
            return True, "%s 强度 %d，节点已找到" % (pl["difficulty"], target)

        def s_cube():
            ok = self.open_cube()
            return ok, "标题条识别为「魔方」" if ok else "没打开魔方"

        def s_mode():
            cur = self._cube_mode()
            if cur is None:
                return False, "没读到模式下拉"
            return True, "当前模式「%s」" % cur["text"].strip()

        def s_corrupt():
            if not self._select_cube_mode("腐蚀"):
                return False, "模式没切到腐蚀"
            cur = self._cube_mode()
            got = cur["text"].strip() if cur else ""
            return got == "腐蚀", "当前模式「%s」" % (got or "没读到")

        def s_auto():
            it = self._find_auto_fill()
            if it is None:
                return False, "没找到「自动填充」按钮"
            return True, "自动填充 (%d,%d)，只检测不点" % (it["cx"], it["cy"])

        def s_grid():
            img = self._capture()
            auto, slots = self.cube_slots(img)
            if auto is None or slots is None:
                return False, "定位不到九宫格（没找到自动填充）"
            n = sum(1 for r in slots if r)
            return True, "9 格已定位，%d 件装备（%s）" % (
                n, "".join(r or "·" for r in slots))

        def s_chest():
            self.close_panels()
            self._pause(0.8)
            ch = self.cfg["chest"]
            found = vision.find_chests(self._capture(),
                                       min_w=int(ch.get("min_w", 50)),
                                       max_w=int(ch.get("max_w", 110)))
            return True, "识别到 %d 个宝箱" % len(found)

        try:
            step("抓图", s_capture)
            step("关闭弹窗回到战斗", s_clean)
            step("菜单（Tab 开关）", s_menu)
            step("打开传送门", s_portal)
            step("读污染度", s_pollution)
            step("切换刷装备地图", s_farm)
            step("切换瘟疫（难度/强度/节点）", s_plague)
            step("打开魔方", s_cube)
            step("读魔方模式", s_mode)
            step("切换为腐蚀", s_corrupt)
            step("识别九宫格", s_grid)
            step("检查自动填充", s_auto)
            step("收尾 + 宝箱检测", s_chest)
        finally:
            try:
                self.close_panels()
            finally:
                self._speed = speed_backup
            self.state(STATE_IDLE)

        total = len(results)
        passed = sum(1 for r in results if r)
        if total == 0:
            self.log("自检中止", "warn")
            return False
        if passed == total:
            self.log("自检完成：%d 步全部通过" % total, "ok")
        else:
            self.log("自检完成：%d/%d 步通过，失败的是上面标 ✗ 的步骤"
                     % (passed, total), "warn")
        return passed == total

    # ============================================================ 主循环
    def run(self):
        self.stop_event.clear()
        try:
            self._loop()
        except StopRequested:
            pass                        # 用户点停止，正常退出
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

        w, h = winapi.client_size(hwnd)
        self.log("找到窗口 hwnd=%d，客户区 %dx%d" % (hwnd, w, h))

        try:
            probe = self._capture()
            ratio = winapi.screen_nonblack(probe)
            if ratio < 0.02:
                self.log("抓图是黑屏，这游戏可能抓不到画面", "err")
            else:
                self.log("抓图正常（非黑 %.0f%%）" % (ratio * 100))
        except Exception as e:
            self.log("抓图失败：%s" % e, "err")
            return

        started = time.time()
        max_s = float(self.cfg["safety"]["max_hours"]) * 3600
        chest_every = float(self.cfg["chest"].get("check_every", 1.2))
        read_every = float(self.cfg["pollution"].get("read_every", 30.0))
        farm_wait = float(self.cfg["farm"].get("wait", 120))
        last_chest = 0.0
        poll_after = 0.0

        # 自动腐蚀是独立开关：隔 every_minutes 分钟去魔方腐蚀一次，
        # 和污染度阈值无关（阈值只决定刷装备还是刷瘟疫）
        self.sync_auto_corrupt()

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
                img = self._capture()
                ui = self.identify(img)
            except Exception as e:
                self.log("抓图出错：%s" % e, "warn")
                if not self._wait(2):
                    break
                continue

            panel_open = ui in ("portal", "cube")

            # 宝箱一直扫；传送门/魔方开着时只点面板下面那条战斗带
            if ui != "warehouse":
                if time.time() - last_chest >= chest_every:
                    last_chest = time.time()
                    try:
                        self.watch_chests(img, panel_open=panel_open)
                    except StopRequested:
                        raise
                    except Exception as e:
                        self.log("开宝箱出错：%s" % e, "warn")

            if ui == "warehouse":
                self.close_panels()
                if not self._wait(0.8):
                    break
                continue

            # 到点了就腐蚀一轮（开关关着时 next_corrupt 为 None）
            if self.next_corrupt is not None and time.time() >= self.next_corrupt:
                self.next_corrupt = time.time() + self.corrupt_every * 60
                try:
                    self.log("到自动腐蚀时间了，开魔方", "act")
                    d = self.corrupt_all()
                    if d is None:
                        self.log("这次没腐蚀到东西（没装备或没进到魔方）", "dim")
                    elif d < 0:
                        self.log("腐蚀没涨污染度（%+d）" % d, "dim")
                except StopRequested:
                    raise
                except Exception as e:
                    self.log("自动腐蚀出错：%s" % e, "warn")
                if not self._wait(0.6):
                    break
                continue

            # 还没到下一次读污染度：传送门开着就留着，数字实时可看
            if time.time() < poll_after:
                self.state(self._run_state())
                if not self._wait(chest_every):
                    break
                continue

            poll_after = time.time() + read_every
            p = self.poll()                  # 传送门开着就直接读，没开才打开
            if p is None:
                self.log("读不到污染度", "dim")
                if not self._wait(1.0):
                    break
                continue

            mode = ("刷装备中" if self._farming
                    else ("瘟疫中" if self._in_plague else "战斗中"))
            self.log("污染度 %d（%s）" % (p, mode), "ok")
            poll_after = time.time() + self._handle_pollution(p, read_every, farm_wait)
            continue

    def _handle_pollution(self, p, read_every, farm_wait):
        """按污染度执行动作，返回下一次读污染度的间隔（秒）。

        p ≥ 返场线      → 回瘟疫
        p < 腐蚀线      → 腐蚀；腐蚀不动且没在刷装备 → 去刷装备
        （刷装备期间）  → 每 farm_wait 秒腐蚀一次、看一眼污染度
        其余           → 什么都不做，传送门留着开
        """
        low = int(self.cfg["pollution"]["low"])
        ret = int(self.cfg["pollution"]["return"])
        self._on_pollution(p)

        if p >= ret:
            if self._in_plague:
                # 已经在瘟疫关里：污染度打到返场线以上是正常的，
                # 再点一次节点会把正在打的关重开，这里只等
                self.log("已在瘟疫关卡（%d ≥ %d），继续打" % (p, ret), "dim")
                return read_every
            self.log("够返场线 %d，回瘟疫" % ret, "ok")
            self.start_plague_level()
            return read_every

        if p < low:
            # 低污染 = 该刷装备了；腐蚀不在这里做，由「自动腐蚀装备」的
            # 定时开关单独驱动（见 _loop 里的 next_corrupt）
            if self._farming:
                self.log("污染度 %d 仍低于 %d，继续刷装备" % (p, low), "dim")
                return farm_wait
            self.log("低于 %d，去刷装备关卡" % low, "warn")
            ok = self.start_farm_level()
            return farm_wait if ok else read_every

        # 中间值：传送门留着开，方便实时看污染度
        self.state(self._run_state())
        return read_every

    def _run_state(self):
        """当前该显示的状态：刷装备 / 瘟疫本 / 普通监控。"""
        if self._farming:
            return STATE_FARM
        if self._in_plague:
            return STATE_PLAGUE
        return STATE_WATCH

    def _on_pollution(self, p):
        cb = getattr(self, "on_pollution", None)
        if cb:
            try:
                cb(p)
            except Exception:
                pass

    def _stat(self, key, n=1):
        """累加一项统计并通知界面。"""
        self.stats[key] = self.stats.get(key, 0) + n
        cb = getattr(self, "on_stats", None)
        if cb:
            try:
                cb(dict(self.stats))
            except Exception:
                pass

    # ============================================================ 控制
    def sync_auto_corrupt(self):
        """按配置重设自动腐蚀开关和倒计时。

        界面上的开关 / 间隔改完立刻调它，运行中也能生效。
        """
        c = self.cfg["corrupt"]
        self.corrupt_enabled = bool(c.get("enabled", True))
        try:
            self.corrupt_every = max(1.0, float(c.get("every_minutes", 3) or 3))
        except (TypeError, ValueError):
            self.corrupt_every = 3.0
        self.next_corrupt = (time.time() + self.corrupt_every * 60
                             if self.corrupt_enabled else None)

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
