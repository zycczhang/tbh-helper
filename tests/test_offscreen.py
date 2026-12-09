# -*- coding: utf-8 -*-
"""
离线回归测试：拿真实游戏截图验证识别 / 导航逻辑。

    .venv\\Scripts\\python.exe -m pytest tests -q
    # 或者不装 pytest:
    .venv\\Scripts\\python.exe tests\\test_offscreen.py

重点验证：
    identify()           标题识别
    read_pollution()     传送门底部紫条 / 魔方左上角数字
    select_difficulty()  难度下拉：先点开，再选下面那行（不会点回标题本身）
    select_tab()         章节标签
    select_stage()       地图里的 [章节-关卡] 标签
    find_chests()        战斗画面宝箱
"""

import os
import sys
import unittest

from PIL import Image

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import config  # noqa: E402
import engine as engmod  # noqa: E402
import vision  # noqa: E402

FIX = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures")


def fixture(name):
    return Image.open(os.path.join(FIX, name)).convert("RGB")


class Recorder:
    """替换 _click_at，只记录点击位置。"""

    def __init__(self):
        self.clicks = []

    def __call__(self, x, y, why=""):
        self.clicks.append((int(x), int(y), why))
        return True


def make_engine(img):
    cfg = config.load()
    eng = engmod.Engine(cfg, None, lambda t, tag="info": None, lambda s: None)
    eng.hwnd = 0
    eng._capture = lambda: img
    eng._wait = lambda *a, **k: True
    eng._foreground = lambda: True
    eng._esc = lambda: None
    eng._wheel = lambda n: None
    eng.set_cursor = None
    return eng


class TestIdentify(unittest.TestCase):
    def test_portal(self):
        eng = make_engine(fixture("portal_plague.png"))
        self.assertEqual(eng.identify(eng._capture()), "portal")

    def test_cube(self):
        eng = make_engine(fixture("cube_corrupt.png"))
        self.assertEqual(eng.identify(eng._capture()), "cube")

    def test_portal_with_dropdown(self):
        eng = make_engine(fixture("portal_dropdown.png"))
        self.assertEqual(eng.identify(eng._capture()), "portal")


class TestPollution(unittest.TestCase):
    def test_portal_bar(self):
        eng = make_engine(fixture("portal_plague.png"))
        img = eng._capture()
        self.assertEqual(eng.read_pollution(img, "portal"), 483)

    def test_cube_number(self):
        eng = make_engine(fixture("cube_corrupt.png"))
        img = eng._capture()
        self.assertEqual(eng.read_pollution(img, "cube"), 563)

    def test_chapter_view_has_no_bar(self):
        eng = make_engine(fixture("portal_ch1_popup.png"))
        img = eng._capture()
        self.assertIsNone(eng.read_pollution(img, "portal"))


class TestStageParse(unittest.TestCase):
    def test_parse(self):
        f = engmod.Engine._parse_stage
        self.assertEqual(f("[1-5]"), (1, 5))
        self.assertEqual(f("3-10"), (3, 10))
        self.assertEqual(f("[2-4] 燃烧村庄"), (2, 4))
        self.assertIsNone(f("瘟疫强度"))
        self.assertIsNone(f("第1章"))


class TestNavigation(unittest.TestCase):
    def test_select_tab_clicks_tab(self):
        eng = make_engine(fixture("portal_plague.png"))
        rec = Recorder()
        eng._click_at = rec
        self.assertTrue(eng.select_tab("第2章"))
        self.assertEqual(len(rec.clicks), 1)
        x, y, why = rec.clicks[0]
        # 第2章 标签实测在 (941, 436) 附近
        self.assertLess(abs(x - 941), 25, rec.clicks)
        self.assertLess(abs(y - 436), 20, rec.clicks)

    def test_select_difficulty_picks_row_not_header(self):
        """下拉是开着的：应先点标题，再点列表里那一行。"""
        eng = make_engine(fixture("portal_dropdown.png"))
        rec = Recorder()
        eng._click_at = rec
        self.assertTrue(eng.select_difficulty("噩梦"))
        self.assertGreaterEqual(len(rec.clicks), 2, rec.clicks)
        # 第二次点击必须比第一次低（列表在标题下面）
        self.assertGreater(rec.clicks[1][1], rec.clicks[0][1] + 10, rec.clicks)
        # 噩梦行实测 y≈436
        self.assertLess(abs(rec.clicks[1][1] - 436), 20, rec.clicks)

    def test_select_difficulty_same_skips(self):
        eng = make_engine(fixture("portal_plague.png"))
        rec = Recorder()
        eng._click_at = rec
        self.assertTrue(eng.select_difficulty("折磨"))
        self.assertEqual(rec.clicks, [])

    def test_select_stage_clicks_label(self):
        eng = make_engine(fixture("portal_ch1_popup.png"))
        rec = Recorder()
        eng._click_at = rec
        self.assertTrue(eng.select_stage(1, 4))
        self.assertEqual(len(rec.clicks), 1)
        x, y, why = rec.clicks[0]
        # [1-4] 标签实测 (1087, 663)
        self.assertLess(abs(x - 1087), 30, rec.clicks)
        self.assertLess(abs(y - 663), 25, rec.clicks)

    def test_select_stage_missing_returns_false(self):
        eng = make_engine(fixture("portal_ch1_popup.png"))
        rec = Recorder()
        eng._click_at = rec
        self.assertFalse(eng.select_stage(1, 10))
        self.assertEqual(rec.clicks, [])

    def test_plague_node_clicked_a_bit_below_flag_top(self):
        """瘟疫节点按文字上方 35px 点；按 50px 会偏上点空。"""
        eng = make_engine(fixture("portal_plague.png"))
        rec = Recorder()
        eng._click_at = rec
        eng.open_portal = lambda: True
        eng.select_difficulty = lambda n: True
        eng.select_tab = lambda n: True
        eng.set_plague_strength = lambda n: True
        eng.close_panels = lambda: None
        eng._pause = lambda *a, **k: None
        eng._map_items = lambda: (None,
                                  [{"cx": 1008, "cy": 676,
                                    "text": "折磨瘟疫之地"}], None)
        eng.start_plague_level()
        x, y, why = rec.clicks[-1]
        self.assertEqual((x, why), (1008, "瘟疫节点"))
        self.assertLess(y, 676)          # 还在文字上方
        self.assertGreater(y, 676 - 50)  # 但比 50px 低，落在旗子上

    def test_start_plague_keeps_portal_open(self):
        """回瘟疫后传送门留着，污染度实时看得到。"""
        eng = make_engine(fixture("portal_plague.png"))
        eng.open_portal = lambda: True
        eng.select_difficulty = lambda n: True
        eng.select_tab = lambda n: True
        eng.set_plague_strength = lambda n: True
        eng._click_at = lambda x, y, why="": True
        eng._pause = lambda *a, **k: None
        eng._map_items = lambda: (None,
                                  [{"cx": 1008, "cy": 676,
                                    "text": "折磨瘟疫之地"}], None)
        closed = []
        eng.close_panels = lambda: closed.append(1)
        self.assertTrue(eng.start_plague_level())
        self.assertEqual(closed, [])
        self.assertTrue(eng._in_plague)


class TestChests(unittest.TestCase):
    def test_two_chests(self):
        found = vision.find_chests(fixture("battle_two_chests.png"))
        self.assertEqual(len(found), 2, found)
        xs = sorted(round(f[0]) for f in found)
        self.assertLess(abs(xs[0] - 558), 20, found)
        self.assertLess(abs(xs[1] - 637), 20, found)

    def test_chest_behind_portal(self):
        """传送门开着时战斗还在跑，宝箱照样能识别出来。"""
        found = vision.find_chests(fixture("portal_plague.png"))
        self.assertEqual(len(found), 1, found)

    def test_chest_in_panel_band(self):
        """面板开着时只点面板下方那条带子，宝箱还是找得到。"""
        found = vision.find_chests(fixture("portal_plague.png"), y0_ratio=0.81)
        self.assertEqual(len(found), 1, found)

    def test_sword_slash_is_not_a_chest(self):
        """剑光白斑不是宝箱：实测会把下面那条亮斜线当成箱子点。"""
        self.assertEqual(vision.find_chests(fixture("battle_slash.png")), [])

    def test_damage_number_is_not_a_chest(self):
        """伤害数字的白字也不是宝箱。"""
        self.assertEqual(vision.find_chests(fixture("battle_no_menu.png")), [])

    def test_watch_chests_keeps_panel_open(self):
        eng = make_engine(fixture("portal_plague.png"))
        clicked, esced = [], []
        eng._click_at = lambda x, y, why="": clicked.append(why) or True
        eng._esc = lambda: esced.append(1)
        orig = vision.find_chests
        vision.find_chests = lambda img, **k: [(500, 950, 70, 48)]
        try:
            self.assertEqual(eng.watch_chests(eng._capture(), panel_open=True), 1)
        finally:
            vision.find_chests = orig
        self.assertEqual(len(clicked), 1, clicked)
        self.assertEqual(esced, [], "传送门开着时不该按 Esc 把它关掉")

    def test_watch_chests_esc_when_no_panel(self):
        eng = make_engine(fixture("battle_two_chests.png"))
        esced = []
        eng._click_at = lambda x, y, why="": True
        eng._esc = lambda: esced.append(1)
        orig = vision.find_chests
        vision.find_chests = lambda img, **k: [(500, 950, 70, 48)]
        try:
            eng.watch_chests(eng._capture())
        finally:
            vision.find_chests = orig
        self.assertEqual(len(esced), 1)


class TestCubeGrid(unittest.TestCase):
    """魔方九宫格：定位 + 按外框颜色认稀有度。"""

    # cube_grid.png 里九宫格每一格的内框（实测）
    COLS = [(131, 170), (181, 220), (231, 270)]
    ROWS = [(184, 232), (236, 284), (288, 336)]

    def test_cell_rarities(self):
        img = fixture("cube_grid.png")
        got = []
        for y0, y1 in self.ROWS:
            for x0, x1 in self.COLS:
                got.append(vision.cell_rarity(img.crop((x0, y0, x1, y1))))
        self.assertEqual(got, ["灰", "绿", "蓝", "金", "红",
                               None, None, None, None])

    def test_slot_geometry_from_auto_fill(self):
        eng = make_engine(fixture("cube_corrupt.png"))
        auto = {"cx": 946, "cy": 668}
        slots = eng._cube_slots(auto)
        self.assertEqual(len(slots), 9)
        centers = [(cx, cy) for cx, cy, _box in slots]
        # 实测：3 列 958/1008/1058，3 行 490/541/592
        self.assertEqual([c[0] for c in centers[:3]], [958, 1008, 1058])
        self.assertEqual([c[1] for c in centers[::3]], [490, 542, 594])

    def test_rarities_on_empty_fixture(self):
        """老截图里九宫格是空的：9 格都应该读成空格。"""
        eng = make_engine(fixture("cube_corrupt.png"))
        auto = {"cx": 946, "cy": 668}
        img = eng._capture()
        got = [vision.cell_rarity(img.crop(box))
               for _cx, _cy, box in eng._cube_slots(auto)]
        self.assertEqual(got, [None] * 9)

    def _grid_engine(self):
        """用 cube_grid.png 当画面，九宫格框直接给实测坐标。"""
        eng = make_engine(fixture("cube_grid.png"))
        boxes = [((x0 + x1) // 2, (y0 + y1) // 2, (x0, y0, x1, y1))
                 for y0, y1 in self.ROWS for x0, x1 in self.COLS]
        eng._cube_slots = lambda auto: boxes
        eng._right_click_at = lambda x, y, why="": True
        return eng

    def test_evict_unwanted(self):
        """勾了灰：绿蓝金红 4 件都要右键退回；退回后格子空了就停。"""
        eng = self._grid_engine()
        full = eng._capture()
        blank = Image.new("RGB", full.size, (0, 0, 0))
        calls = {"n": 0}

        def cap():
            calls["n"] += 1
            return full if calls["n"] == 1 else blank

        eng._capture = cap
        n, left = eng._evict_unwanted({"cx": 0, "cy": 0}, {"灰"})
        self.assertEqual(n, 4)
        self.assertEqual(left, 0)

    def test_evict_refuses_to_stop_while_unwanted_left(self):
        """格子里的东西退不掉（画面不变）时，不能假装成功。"""
        eng = self._grid_engine()
        n, left = eng._evict_unwanted({"cx": 0, "cy": 0}, {"灰"})
        self.assertEqual(n, 12)          # 3 轮，每轮 4 件
        self.assertEqual(left, 4)

    def test_corrupt_skips_confirm_when_unwanted_left(self):
        eng = make_engine(fixture("cube_corrupt.png"))
        eng.open_cube = lambda: True
        eng.read_pollution = lambda img=None, ui=None: 500
        eng._select_cube_mode = lambda n: True
        eng._find_auto_fill = lambda img=None: {"cx": 946, "cy": 668}
        eng._evict_unwanted = lambda auto, wanted: (1, 2)
        clicks = []
        eng._click_at = lambda x, y, why="": clicks.append(why) or True
        self.assertIsNone(eng.corrupt_once())
        self.assertFalse(any("确认腐蚀" in c for c in clicks), clicks)

    def test_corrupt_clicks_confirm_at_right_of_auto_fill(self):
        eng = make_engine(fixture("cube_corrupt.png"))
        eng.open_cube = lambda: True
        eng.read_pollution = lambda img=None, ui=None: 500
        eng._select_cube_mode = lambda n: True
        eng._find_auto_fill = lambda img=None: {"cx": 946, "cy": 668}
        eng._evict_unwanted = lambda auto, wanted: (0, 0)
        eng.cube_slots = lambda img=None: (None, ["灰"] * 9)
        clicks = []
        eng._click_at = lambda x, y, why="": clicks.append((x, y, why)) or True
        self.assertEqual(eng.corrupt_once(), 0)
        confirm = [c for c in clicks if "确认腐蚀" in c[2]]
        self.assertEqual(len(confirm), 1, clicks)
        self.assertEqual(confirm[0][0], 946 + engmod.CUBE_CONFIRM_DX)
        self.assertEqual(confirm[0][1], 668)


class TestFocusBeforeTab(unittest.TestCase):
    """Tab 只发给有键盘焦点的窗口，按之前必须先点一下战斗画面。"""

    def test_focus_click_on_battle(self):
        eng = make_engine(fixture("battle_no_menu.png"))
        calls = []
        orig = (engmod.winapi.client_size, engmod.winapi.to_foreground,
                engmod.winapi.click)
        engmod.winapi.client_size = lambda h: (1212, 1115)
        engmod.winapi.to_foreground = lambda h: True
        engmod.winapi.click = lambda h, x, y: calls.append((x, y))
        try:
            self.assertTrue(eng._focus_game())
        finally:
            (engmod.winapi.client_size, engmod.winapi.to_foreground,
             engmod.winapi.click) = orig
        self.assertEqual(len(calls), 1, calls)
        x, y = calls[0]
        # 落在最下面那条战斗画面里（实测内容带在 y 956~1054）
        self.assertTrue(0 < x < 1212 and 0 < y < 1115, calls)
        self.assertGreater(y, int(1115 * 0.85), calls)
        self.assertLess(y, int(1115 * 0.97), calls)

    def test_focus_does_not_click_inside_panel(self):
        eng = make_engine(fixture("portal_plague.png"))
        calls = []
        orig = (engmod.winapi.click, engmod.winapi.focus_window)
        engmod.winapi.click = lambda h, x, y: calls.append((x, y))
        engmod.winapi.focus_window = lambda h: True
        try:
            self.assertFalse(eng._focus_game())
        finally:
            engmod.winapi.click, engmod.winapi.focus_window = orig
        self.assertEqual(calls, [])

    def test_ensure_menu_focuses_then_tabs(self):
        eng = make_engine(fixture("battle_no_menu.png"))
        order = []
        eng._wait = lambda *a, **k: True
        eng._menu_visible = lambda img=None: False
        eng._focus_game = lambda: order.append("focus") or True
        eng._press_menu_key = lambda: order.append("tab")
        self.assertFalse(eng._ensure_menu())
        self.assertEqual(order, ["focus", "tab"])

    def test_ensure_menu_skips_when_visible(self):
        eng = make_engine(fixture("battle_no_menu.png"))
        order = []
        eng._menu_visible = lambda img=None: True
        eng._focus_game = lambda: order.append("focus") or True
        eng._press_menu_key = lambda: order.append("tab")
        self.assertTrue(eng._ensure_menu())
        self.assertEqual(order, [])


class TestSelfCheckPipeline(unittest.TestCase):
    """自检流水线：顺序、汇总、失败不中断（用假方法跑，不碰真窗口）。"""

    STEPS = [
        "抓图", "关闭弹窗回到战斗", "菜单（Tab 开关）", "打开传送门",
        "读污染度", "切换刷装备地图", "切换瘟疫（难度/强度/节点）",
        "打开魔方", "读魔方模式", "切换为腐蚀", "识别九宫格",
        "检查自动填充", "收尾 + 宝箱检测",
    ]

    def _probe(self, **over):
        cfg = config.load()
        self.logs = []
        eng = engmod.Engine(cfg, None,
                            lambda t, tag="info": self.logs.append((t, tag)),
                            lambda s: None)
        eng.hwnd = 1234
        eng._wait = lambda *a, **k: True
        eng._capture = lambda: ("fake-image")
        eng.close_panels = lambda: None
        eng.identify = lambda img=None: "battle"
        eng._ensure_menu = lambda: True
        eng.open_portal = lambda: True
        eng.read_pollution = lambda img=None, ui=None: 520
        eng.select_tab = lambda t: True
        eng.select_difficulty = lambda n: True
        eng._map_items = lambda: (None, [
            {"text": "[1-1]"},
            {"text": "[3-10] 瘟疫之地"},
        ], (0, 0))
        eng.set_plague_strength = lambda n: True
        eng.open_cube = lambda: True
        eng._cube_mode = lambda: {"text": "腐蚀"}
        eng._select_cube_mode = lambda n: True
        eng._find_auto_fill = lambda img=None: {"cx": 900, "cy": 700,
                                                "text": "自动填充"}
        eng.cube_slots = lambda img=None: (
            {"cx": 900, "cy": 700}, [None] * 9)
        for k, v in over.items():
            setattr(eng, k, v)
        return eng

    def _patch_globals(self):
        orig = (engmod.winapi.screen_nonblack, engmod.vision.find_chests)
        engmod.winapi.screen_nonblack = lambda img: 1.0
        engmod.vision.find_chests = lambda img, **k: []
        return orig

    def _restore_globals(self, orig):
        engmod.winapi.screen_nonblack, engmod.vision.find_chests = orig

    def test_all_steps_in_order(self):
        orig = self._patch_globals()
        try:
            eng = self._probe()
            self.assertTrue(eng.self_check())
        finally:
            self._restore_globals(orig)
        seen = [t[len("自检 ▸ "):] for t, _ in self.logs if t.startswith("自检 ▸ ")]
        self.assertEqual(seen, self.STEPS)
        self.assertTrue(any("全部通过" in t for t, _ in self.logs), self.logs)

    def test_failure_keeps_going_and_reports(self):
        orig = self._patch_globals()
        try:
            eng = self._probe(open_cube=lambda: False)
            self.assertFalse(eng.self_check())
        finally:
            self._restore_globals(orig)
        # 魔方失败后，后面的模式 / 腐蚀 / 宝箱步骤照样跑
        seen = [t[len("自检 ▸ "):] for t, _ in self.logs if t.startswith("自检 ▸ ")]
        self.assertEqual(seen, self.STEPS)
        failed = [t for t, tag in self.logs if t.startswith("自检 ✗")]
        self.assertTrue(any("打开魔方" in t for t in failed), failed)
        self.assertTrue(any("12/13" in t for t, _ in self.logs), self.logs)

    def test_no_window(self):
        cfg = config.load()
        logs = []
        eng = engmod.Engine(cfg, None, lambda t, tag="info": logs.append(t),
                            lambda s: None)
        orig = engmod.winapi.find_game
        engmod.winapi.find_game = lambda *a, **k: 0
        try:
            self.assertFalse(eng.self_check())
        finally:
            engmod.winapi.find_game = orig
        self.assertTrue(any("没找到游戏窗口" in t for t in logs), logs)


class TestFarmCycle(unittest.TestCase):
    """污染度决策：腐蚀 → 没货去刷装备 → 每 farm_wait 秒一轮。"""

    def _eng(self):
        cfg = config.load()
        cfg["pollution"]["low"] = 400
        cfg["pollution"]["return"] = 500
        return engmod.Engine(cfg, None, lambda t, tag="info": None, lambda s: None)

    def test_return_to_plague(self):
        eng = self._eng()
        called = []
        eng.start_plague_level = lambda: called.append("plague")
        self.assertEqual(eng._handle_pollution(600, 30, 120), 30)
        self.assertEqual(called, ["plague"])

    def test_corrupt_when_not_farming(self):
        eng = self._eng()
        eng.corrupt_once = lambda: 16
        self.assertEqual(eng._handle_pollution(300, 30, 120), 30)

    def test_corrupt_then_farm_wait_while_farming(self):
        eng = self._eng()
        eng._farming = True
        eng.corrupt_once = lambda: 16
        self.assertEqual(eng._handle_pollution(300, 30, 120), 120)

    def test_no_gear_goes_farming(self):
        eng = self._eng()
        eng.corrupt_once = lambda: None

        def fake_start():
            eng._farming = True
            return True

        eng.start_farm_level = fake_start
        self.assertEqual(eng._handle_pollution(300, 30, 120), 120)
        self.assertTrue(eng._farming)

    def test_keep_farming_does_not_reenter_level(self):
        eng = self._eng()
        eng._farming = True
        eng.corrupt_once = lambda: 0
        eng.start_farm_level = lambda: (_ for _ in ()).throw(
            AssertionError("已经在刷装备关卡里了，不该重新进"))
        self.assertEqual(eng._handle_pollution(300, 30, 120), 120)

    def test_middle_value_only_waits(self):
        eng = self._eng()
        eng.corrupt_once = lambda: (_ for _ in ()).throw(AssertionError("不该腐蚀"))
        eng.start_plague_level = lambda: (_ for _ in ()).throw(AssertionError("不该回瘟疫"))
        self.assertEqual(eng._handle_pollution(450, 30, 120), 30)

    def test_already_in_plague_does_not_reenter(self):
        """已经在瘟疫关里就别再点一次节点，否则会把正在打的关卡重开。"""
        eng = self._eng()
        eng._in_plague = True
        eng.start_plague_level = lambda: (_ for _ in ()).throw(
            AssertionError("已经在瘟疫里，不该重新进"))
        self.assertEqual(eng._handle_pollution(600, 30, 120), 30)

    def test_not_in_plague_returns_to_plague(self):
        eng = self._eng()
        eng._in_plague = False
        called = []
        eng.start_plague_level = lambda: called.append("plague") or True
        self.assertEqual(eng._handle_pollution(600, 30, 120), 30)
        self.assertEqual(called, ["plague"])

    def test_run_state_follows_where_we_are(self):
        eng = self._eng()
        self.assertEqual(eng._run_state(), engmod.STATE_WATCH)
        eng._in_plague = True
        self.assertEqual(eng._run_state(), engmod.STATE_PLAGUE)
        eng._farming = True
        self.assertEqual(eng._run_state(), engmod.STATE_FARM)


class TestStats(unittest.TestCase):
    """统计：开了多少宝箱、腐蚀一共拿到多少污染度。"""

    def _eng(self):
        eng = make_engine(fixture("battle_two_chests.png"))
        eng._pause = lambda *a, **k: None
        return eng

    def test_chests_counted_per_click(self):
        eng = self._eng()
        opened = []
        eng._click_at = lambda x, y, why="": opened.append((x, y)) or True
        got = []
        eng.on_stats = got.append
        orig = vision.find_chests
        vision.find_chests = lambda img, **k: [(500, 950, 70, 48),
                                               (600, 950, 70, 48)]
        try:
            self.assertEqual(eng.watch_chests(eng._capture()), 2)
        finally:
            vision.find_chests = orig
        self.assertEqual(len(opened), 2, opened)
        self.assertEqual(eng.stats["chests"], 2)
        self.assertEqual(got[-1]["chests"], 2)

    def test_failed_click_not_counted(self):
        eng = self._eng()
        eng._click_at = lambda x, y, why="": False
        orig = vision.find_chests
        vision.find_chests = lambda img, **k: [(500, 950, 70, 48)]
        try:
            eng.watch_chests(eng._capture())
        finally:
            vision.find_chests = orig
        self.assertEqual(eng.stats["chests"], 0)

    def test_self_check_can_skip_counting(self):
        eng = self._eng()
        eng._click_at = lambda x, y, why="": True
        orig = vision.find_chests
        vision.find_chests = lambda img, **k: [(500, 950, 70, 48)]
        try:
            self.assertEqual(eng.watch_chests(eng._capture(), count=False), 1)
        finally:
            vision.find_chests = orig
        self.assertEqual(eng.stats["chests"], 0)

    def _cube_eng(self, readings):
        eng = make_engine(fixture("cube_corrupt.png"))
        eng._pause = lambda *a, **k: None
        eng.open_cube = lambda: True
        eng.read_pollution = lambda img=None, ui=None: readings.pop(0)
        eng._select_cube_mode = lambda n: True
        eng._find_auto_fill = lambda img=None: {"cx": 946, "cy": 668}
        eng._evict_unwanted = lambda auto, wanted: (0, 0)
        eng._click_at = lambda x, y, why="": True
        eng.cfg["corrupt"]["rarities"] = ["灰"]
        return eng

    def test_corrupt_gain_accumulates_over_rounds(self):
        eng = self._cube_eng([500, 560, 560, 620])
        eng.cube_slots = lambda img=None: (None, ["灰"] * 9)
        got = []
        eng.on_stats = got.append
        self.assertEqual(eng.corrupt_once(), 60)
        self.assertEqual(eng.corrupt_once(), 60)
        self.assertEqual(eng.stats["corrupt_gain"], 120)
        self.assertEqual(eng.stats["corrupt_runs"], 2)
        self.assertEqual(got[-1]["corrupt_gain"], 120)

    def test_corrupt_empty_grid_not_counted(self):
        eng = self._cube_eng([500, 500])
        eng.cube_slots = lambda img=None: (None, [None] * 9)
        self.assertIsNone(eng.corrupt_once())
        self.assertEqual(eng.stats["corrupt_gain"], 0)
        self.assertEqual(eng.stats["corrupt_runs"], 0)


class TestStageValues(unittest.TestCase):
    def test_each_chapter_has_its_ten(self):
        import tbh_helper
        for ch in (1, 2, 3):
            vals = tbh_helper.stage_values(ch)
            self.assertEqual(vals, ["%d-%d" % (ch, s) for s in range(1, 11)])
            self.assertTrue(all(v.startswith("%d-" % ch) for v in vals))


class TestDefaults(unittest.TestCase):
    def test_level_structure(self):
        cfg = config.load()
        self.assertIn(cfg["farm"]["difficulty"], ("普通", "噩梦", "地狱", "折磨"))
        self.assertIn(int(cfg["farm"]["chapter"]), (1, 2, 3))
        self.assertIn(int(cfg["farm"]["stage"]), range(1, 11))
        self.assertIn(cfg["plague"]["difficulty"], ("噩梦", "地狱", "折磨"))
        self.assertGreaterEqual(int(cfg["plague"]["strength"]), 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
