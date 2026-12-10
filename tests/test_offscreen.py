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
        """[1-4] 文字在 (1087, 663)，真正能点的是左边那个圆点（约 1048）。"""
        eng = make_engine(fixture("portal_ch1_popup.png"))
        rec = Recorder()
        eng._click_at = rec
        self.assertTrue(eng.select_stage(1, 4))
        self.assertEqual(len(rec.clicks), 1)
        x, y, why = rec.clicks[0]
        self.assertLess(abs(x - 1048), 25, rec.clicks)   # 点在节点上
        self.assertLess(x, 1087 - 20, rec.clicks)        # 不在文字上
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

    def test_plague_parks_mouse_after_click(self):
        """点完瘟疫节点要把鼠标挪开，不然悬停弹窗会挡住污染度数字。"""
        eng = make_engine(fixture("portal_plague.png"))
        eng.hwnd = 1
        eng.open_portal = lambda: True
        eng.select_difficulty = lambda n: True
        eng.select_tab = lambda n: True
        eng.set_plague_strength = lambda n: True
        eng._pause = lambda *a, **k: None
        eng._map_items = lambda: (None,
                                  [{"cx": 1008, "cy": 676,
                                    "text": "折磨瘟疫之地"}], None)
        order = []

        def click(x, y, why=""):
            order.append(("click", why))
            return True

        eng._click_at = click
        orig_size, orig_pos = engmod.winapi.client_size, engmod.winapi.set_cursor_pos
        engmod.winapi.client_size = lambda h: (1212, 1115)
        engmod.winapi.client_to_screen = lambda h, x, y: (x, y)
        engmod.winapi.set_cursor_pos = lambda *a: order.append(("move", a))
        try:
            self.assertTrue(eng.start_plague_level())
        finally:
            engmod.winapi.client_size = orig_size
            engmod.winapi.set_cursor_pos = orig_pos
        self.assertEqual(order[0][1], "瘟疫节点")
        self.assertEqual(order[-1][0], "move")
        # 挪到左上角空地，不是节点附近
        self.assertLess(order[-1][1][0], 1212 * 0.2)
        self.assertLess(order[-1][1][1], 1115 * 0.2)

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


class TestSelectStageScroll(unittest.TestCase):
    """地图滚动找关卡：认得出、滚得动、滚不动要大声报错。"""

    def setUp(self):
        self._orig_cursor = engmod.winapi.set_cursor_pos
        engmod.winapi.set_cursor_pos = lambda *a, **k: None

    def tearDown(self):
        engmod.winapi.set_cursor_pos = self._orig_cursor

    def _eng(self, frames, moves):
        """frames：每轮 _map_items 给一帧标签；moves：每次滚动后「动没动」。"""
        eng = make_engine(fixture("portal_ch1_popup.png"))
        eng._pause = lambda *a, **k: None
        eng._thumb_settled = lambda tries=6: "frame"
        self.frames = list(frames)
        self.moves = list(moves)
        eng.scrolled = []

        def map_items():
            frame = self.frames.pop(0) if len(self.frames) > 1 else self.frames[0]
            return (None,
                    [{"cx": 1000 + i, "cy": 500 + i * 20,
                      "text": "%d-%d" % k, "score": 0.9}
                     for i, k in enumerate(frame)],
                    (1006, 624))
        eng._map_items = map_items

        def scroll(direction, mx, my, prev):
            eng.scrolled.append(direction)
            moved = self.moves.pop(0) if self.moves else False
            return moved, "frame"
        eng._scroll_map = scroll

        eng.clicks = []
        eng._click_at = (lambda x, y, why="":
                         eng.clicks.append((x, y, why)) or True)
        return eng

    def test_clicks_when_already_visible(self):
        eng = self._eng([[(1, 1), (1, 2)]], [])
        self.assertTrue(eng.select_stage(1, 2))
        self.assertEqual(len(eng.clicks), 1)
        self.assertEqual(eng.clicks[0][1], 520)          # 第二行的 y
        self.assertEqual(eng.scrolled, [])

    def test_scrolls_until_stage_appears(self):
        eng = self._eng([[(1, 1)], [(1, 2), (1, 3)]], [True])
        self.assertTrue(eng.select_stage(1, 3))
        self.assertEqual(eng.scrolled, [-1])             # 先往下滚
        self.assertIn("1-3", eng.clicks[0][2])

    def test_keeps_scrolling_while_frames_change(self):
        """画面一直在动就继续滚，不能因为这一步还没看见就掉头。"""
        eng = self._eng([[(1, 1)]] * 4 + [[(1, 2)]], [True] * 4)
        self.assertTrue(eng.select_stage(1, 2))
        self.assertEqual(eng.scrolled, [-1, -1, -1, -1])

    def test_flips_once_when_scroll_does_nothing(self):
        """一开始这个方向就滚不动（已经在地图顶端）→ 掉头一次。"""
        eng = self._eng([[(1, 1)]], [False, False])
        self.assertFalse(eng.select_stage(1, 7))
        self.assertEqual(eng.scrolled, [-1, 1])

    def test_stops_at_edge_after_sweeping(self):
        """已经滚过一段、然后滚不动 = 到底了，别再来回滚。"""
        eng = self._eng([[(1, 1)]], [True, True, False])
        logs = []
        eng._log = lambda t, tag="info": logs.append(t)
        self.assertFalse(eng.select_stage(1, 7))
        self.assertEqual(eng.scrolled, [-1, -1, -1])
        self.assertTrue(any("滚到头" in t for t in logs), logs)

    def test_thumb_diff_detects_movement(self):
        """像素差判断：同一张图差 0，换一张明显不同的图要超过阈值。"""
        a = fixture("portal_ch1_popup.png").convert("L").resize((64, 64))
        b = fixture("portal_plague.png").convert("L").resize((64, 64))
        self.assertEqual(engmod.Engine._thumb_diff(a, a), 0)
        self.assertGreater(engmod.Engine._thumb_diff(a, b),
                           engmod.Engine.THUMB_MOVED)


class TestMapBox(unittest.TestCase):
    """地图 OCR 框必须把面板底部包进去，否则 1-1 会被切掉认成「L-L」。"""

    def test_box_reaches_bottom_stage(self):
        for w, h in ((1212, 1115), (1920, 1032), (1600, 900)):
            x0, y0, x1, y1 = engmod.Engine._map_box(w, h)
            self.assertGreaterEqual(y1, int(h * 0.78), (w, h))
            self.assertGreater(x1, x0)
            self.assertGreater(y1, y0)

    def test_box_covers_bottom_row_with_margin(self):
        """最后一关（约 0.71h）离框底至少留 50px，OCR 才不会啃到边。"""
        w, h = 1212, 1115
        _x0, _y0, _x1, y1 = engmod.Engine._map_box(w, h)
        self.assertGreater(y1 - int(h * 0.71), 50)

    def test_parse_stage_survives_ocr_confusables(self):
        """关卡号字体细，OCR 把「1-1」认成「L-L」也要能救回来。"""
        p = engmod.Engine._parse_stage
        self.assertEqual(p("[L-L]"), (1, 1))
        self.assertEqual(p("I-I"), (1, 1))
        self.assertEqual(p("[1-7】]"), (1, 7))
        self.assertEqual(p("3—10"), (3, 10))
        self.assertIsNone(p("第1章"))
        self.assertIsNone(p("LV.90"))
        self.assertIsNone(p("折磨瘟疫之地"))

    def _map_img(self, node_fill):
        from PIL import Image, ImageDraw
        img = Image.new("RGB", (320, 260), (200, 182, 140))
        d = ImageDraw.Draw(img)
        d.ellipse((84, 74, 116, 106), fill=node_fill,
                  outline=(70, 50, 30), width=3)
        return img

    def test_click_point_lands_on_node_circle(self):
        """点的是文字左边那个圆点，不是文字本身。"""
        eng = make_engine(fixture("portal_ch1_popup.png"))
        it = {"cx": 175, "cy": 90, "x0": 165, "y0": 78, "x1": 205, "y1": 102}
        x, y = eng._stage_click_point(self._map_img((250, 246, 236)), it)
        self.assertLessEqual(abs(x - 100), 6, (x, y))
        self.assertEqual(y, 90)

    def test_click_point_works_for_red_node(self):
        """1-10 的节点是红的，不能只认白色。"""
        eng = make_engine(fixture("portal_ch1_popup.png"))
        it = {"cx": 175, "cy": 90, "x0": 165, "y0": 78, "x1": 205, "y1": 102}
        x, _ = eng._stage_click_point(self._map_img((200, 40, 40)), it)
        self.assertLessEqual(abs(x - 100), 6, x)

    def test_click_point_falls_back_left_of_text(self):
        """带子里什么都没有时，退回「文字左边一点」，至少别点在文字上。"""
        eng = make_engine(fixture("portal_ch1_popup.png"))
        from PIL import Image
        it = {"cx": 175, "cy": 90, "x0": 165, "y0": 78, "x1": 205, "y1": 102}
        x, y = eng._stage_click_point(
            Image.new("RGB", (320, 260), (200, 182, 140)), it)
        self.assertLess(x, 165)
        self.assertEqual(y, 90)

    def test_labels_ignore_noise(self):
        eng = make_engine(fixture("portal_ch1_popup.png"))
        items = [{"cx": 1, "cy": 1, "text": t}
                 for t in ("第1章", "H", "折磨瘟疫之地", "进入", "LV.90")]
        self.assertEqual(eng._labels_from(items), {})

    def test_labels_read_bottom_stage(self):
        eng = make_engine(fixture("portal_ch1_popup.png"))
        items = [{"cx": 1044, "cy": 792, "text": "(1-1)"},
                 {"cx": 1077, "cy": 759, "text": "[1-2]"}]
        labels = eng._labels_from(items)
        self.assertIn((1, 1), labels)
        self.assertIn((1, 2), labels)

    def test_thumb_uses_same_box(self):
        """缩略图必须和 OCR 用同一块地图，否则「动没动」判的不是同一张图。"""
        eng = make_engine(fixture("portal_ch1_popup.png"))
        img = fixture("portal_ch1_popup.png")
        w, h = img.size
        box = engmod.Engine._map_box(w, h)
        expected = img.crop(box).resize((64, 64)).convert("L")
        self.assertEqual(list(eng._map_thumb(img).getdata()),
                         list(expected.getdata()))


class TestChests(unittest.TestCase):
    def test_two_chests(self):
        found = vision.find_chests(fixture("battle_two_chests.png"))
        self.assertEqual(len(found), 2, found)
        xs = sorted(round(f[0]) for f in found)
        self.assertLess(abs(xs[0] - 558), 20, found)
        self.assertLess(abs(xs[1] - 637), 20, found)

    def test_blue_chest(self):
        """蓝色品质箱子的边框是浅蓝不是白，照样得认出来。"""
        found = vision.find_chests(fixture("battle_blue_chest.png"))
        self.assertEqual(len(found), 1, found)
        cx, cy, ww, hh = found[0]
        self.assertLess(abs(cx - 597), 12, found)
        self.assertLess(abs(cy - 929), 12, found)
        self.assertTrue(60 <= ww <= 90, found)

    def test_blue_chest_in_panel_band(self):
        """面板开着时从 0.81 往下扫，蓝箱子也在那条带子里。"""
        found = vision.find_chests(fixture("battle_blue_chest.png"),
                                   y0_ratio=0.81)
        self.assertEqual(len(found), 1, found)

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

    def test_live_four_grey_five_gold(self):
        """实机截图：前 4 格是灰装、后 5 格是金装。

        老实现取格子外圈的颜色，会扫到隔壁格子的金色描边，
        9 格全判成金，灰装还被当成「勾选外」右键退回了背包。
        """
        eng = make_engine(fixture("cube_live_4grey_5gold.png"))
        auto = {"cx": 946, "cy": 665}
        got = [vision.cell_rarity(eng._capture().crop(box))
               for _cx, _cy, box in eng._cube_slots(auto)]
        self.assertEqual(got, ["灰"] * 4 + ["金"] * 5)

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
        eng.cfg["corrupt"]["rarities"] = ["灰"]
        eng.open_cube = lambda: True
        eng.read_pollution = lambda img=None, ui=None: 500
        eng._select_cube_mode = lambda n: True
        eng._find_auto_fill = lambda img=None: {"cx": 946, "cy": 668}
        eng._evict_unwanted = lambda auto, wanted: (1, 2)
        clicks = []
        eng._click_at = lambda x, y, why="": clicks.append(why) or True
        self.assertIsNone(eng.corrupt_all())
        self.assertFalse(any("确认腐蚀" in c for c in clicks), clicks)

    def test_corrupt_clicks_confirm_at_right_of_auto_fill(self):
        eng = make_engine(fixture("cube_corrupt.png"))
        eng.cfg["corrupt"]["rarities"] = ["灰"]
        eng.open_cube = lambda: True
        eng.read_pollution = lambda img=None, ui=None: 500
        eng._select_cube_mode = lambda n: True
        eng._find_auto_fill = lambda img=None: {"cx": 946, "cy": 668}
        eng._evict_unwanted = lambda auto, wanted: (0, 0)
        eng.cube_slots = lambda img=None: (None, ["灰"] * 9)
        clicks = []
        eng._click_at = lambda x, y, why="": clicks.append((x, y, why)) or True
        self.assertEqual(eng.corrupt_all(max_rounds=1), 0)
        confirm = [c for c in clicks if "确认腐蚀" in c[2]]
        self.assertEqual(len(confirm), 1, clicks)
        self.assertEqual(confirm[0][0], 946 + engmod.CUBE_CONFIRM_DX)
        self.assertEqual(confirm[0][1], 668)


def slots_seq(seq):
    """按顺序吐出 cube_slots 的返回值，用完就重复最后一个（模拟画面稳定）。"""
    it = iter(seq)
    last = [None]

    def f(img=None):
        try:
            last[0] = next(it)
        except StopIteration:
            pass
        return last[0]

    return f


class TestCorruptRefill(unittest.TestCase):
    """腐蚀一轮之后要再点一次「自动填充」。

    一次填充只塞 9 格，这 9 格全是不想要的颜色时，背包里可能还有想要的；
    直接判「没装备可腐蚀」就会错误地退出腐蚀流程。
    """

    def _eng(self, seq, readings=None):
        readings = list(readings or (500, 560))
        eng = make_engine(fixture("cube_corrupt.png"))
        eng._pause = lambda *a, **k: None
        eng.open_cube = lambda: True
        eng.read_pollution = (lambda img=None, ui=None:
                              readings.pop(0) if readings else 560)
        eng._select_cube_mode = lambda n: True
        eng._find_auto_fill = lambda img=None: {"cx": 946, "cy": 668}
        eng._evict_unwanted = lambda auto, wanted: (1, 0)
        eng.cfg["corrupt"]["rarities"] = ["灰"]
        eng.clicks = []
        eng._click_at = (lambda x, y, why="":
                         eng.clicks.append(why) or True)
        eng.cube_slots = slots_seq(seq)
        return eng

    def test_refills_after_evicting_unwanted(self):
        """第一批全是蓝的，退回后要再填一次，第二批有灰的就要腐蚀。"""
        eng = self._eng([
            (None, ["蓝"] * 9), (None, ["蓝"] * 9),
            (None, ["灰"] * 3 + [None] * 6), (None, ["灰"] * 3 + [None] * 6),
        ])
        self.assertEqual(eng.corrupt_all(max_rounds=1), 60)
        self.assertEqual(eng.clicks.count("自动填充"), 2, eng.clicks)
        self.assertEqual(eng.clicks.count("确认腐蚀"), 1, eng.clicks)

    def test_gives_up_when_only_unwanted_keeps_coming(self):
        """退回去的又原样填回来 = 背包里就剩这些，才判没装备。"""
        eng = self._eng([(None, ["蓝"] * 9)] * 4)
        self.assertIsNone(eng.corrupt_all())
        self.assertNotIn("确认腐蚀", eng.clicks)
        self.assertGreaterEqual(eng.clicks.count("自动填充"), 2, eng.clicks)

    def test_waits_for_fill_animation(self):
        """刚点完自动填充抓到空格（动画没播完），不能马上判空。"""
        eng = self._eng([
            (None, [None] * 9), (None, ["灰"] * 9), (None, ["灰"] * 9),
        ])
        self.assertEqual(eng.corrupt_all(max_rounds=1), 60)
        self.assertEqual(eng.clicks.count("确认腐蚀"), 1, eng.clicks)

    def test_empty_bag_still_not_counted(self):
        eng = self._eng([(None, [None] * 9)] * 3)
        self.assertIsNone(eng.corrupt_all())
        self.assertNotIn("确认腐蚀", eng.clicks)


class TestCorruptUntilEmpty(unittest.TestCase):
    """到点之后要一直腐蚀到没有能腐蚀的装备，而不是腐蚀一轮九宫格就走。"""

    def _eng(self, seq, readings):
        eng = make_engine(fixture("cube_corrupt.png"))
        eng._pause = lambda *a, **k: None
        eng.open_cube = lambda: True
        eng.read_pollution = (lambda img=None, ui=None:
                              readings.pop(0) if readings else 400)
        eng._select_cube_mode = lambda n: True
        eng._find_auto_fill = lambda img=None: {"cx": 946, "cy": 668}
        eng._evict_unwanted = lambda auto, wanted: (0, 0)
        eng.cfg["corrupt"]["rarities"] = ["灰"]
        eng.clicks = []
        eng._click_at = (lambda x, y, why="":
                         eng.clicks.append(why) or True)
        eng.cube_slots = slots_seq(seq)
        eng.closed = []
        eng.close_panels = lambda: eng.closed.append(1)
        return eng

    def test_keeps_corrupting_until_grid_runs_out(self):
        """填 → 腐蚀 → 再填 → 再腐蚀，直到自动填充填不进能腐蚀的为止。"""
        eng = self._eng([
            (None, ["灰"] * 9), (None, ["灰"] * 9), (None, ["灰"] * 9),
            (None, ["灰"] * 3 + [None] * 6), (None, ["灰"] * 3 + [None] * 6),
            (None, ["灰"] * 3 + [None] * 6),
            (None, [None] * 9), (None, [None] * 9),
        ], readings=[500, 560, 590])
        self.assertEqual(eng.corrupt_all(), 90)
        self.assertEqual(eng.clicks.count("确认腐蚀"), 2, eng.clicks)
        self.assertEqual(eng.stats["corrupt_runs"], 2)
        self.assertEqual(eng.stats["corrupt_gain"], 90)
        self.assertEqual(len(eng.closed), 1, "面板只该在最后关一次")

    def test_round_cap_stops_runaway_loop(self):
        """背包一直补货时也不能无限腐蚀，到上限就停，等下一次定时。"""
        eng = self._eng([(None, ["灰"] * 9)], readings=[500])
        eng.read_pollution = lambda img=None, ui=None: 500
        self.assertEqual(eng.corrupt_all(max_rounds=3), 0)
        self.assertEqual(eng.clicks.count("确认腐蚀"), 3, eng.clicks)
        self.assertEqual(eng.stats["corrupt_runs"], 3)


class TestStopRequested(unittest.TestCase):
    """点停止必须立刻停：等待中的动作要抛 StopRequested，不能继续点。"""

    def _raw(self):
        """不 patch _wait 的引擎，才能测到真实的等待逻辑。"""
        cfg = config.load()
        eng = engmod.Engine(cfg, None, lambda t, tag="info": None, lambda s: None)
        eng.hwnd = 0
        return eng

    def test_wait_raises_when_stopped(self):
        eng = self._raw()
        eng.stop_event.set()
        with self.assertRaises(engmod.StopRequested):
            eng._wait(1.0)

    def test_poll_until_raises_when_stopped(self):
        eng = self._raw()
        eng.stop_event.set()
        with self.assertRaises(engmod.StopRequested):
            eng._poll_until(lambda: False, 1.0)

    def test_click_chain_aborts_after_stop(self):
        """停止标志一置上，接下来的点击链要立刻断掉，不能继续连点。"""
        eng = self._raw()
        clicks = []
        eng._foreground = lambda: True
        orig = engmod.winapi.click
        engmod.winapi.click = lambda *a, **k: clicks.append(a)
        try:
            eng.stop_event.set()
            with self.assertRaises(engmod.StopRequested):
                for _ in range(3):
                    eng._click_at(10, 10, "测试")
        finally:
            engmod.winapi.click = orig
        self.assertEqual(len(clicks), 1)

    def test_run_swallows_stop_without_error_log(self):
        eng = make_engine(fixture("battle_two_chests.png"))
        logs = []
        eng._log = lambda t, tag="info": logs.append((t, tag))

        def boom():
            raise engmod.StopRequested()

        eng._loop = boom
        eng.run()
        text = "".join(t for t, _ in logs)
        self.assertNotIn("循环异常", text)
        self.assertIn("已停止", text)


class TestFocusBeforeTab(unittest.TestCase):
    """Tab 只发给有键盘焦点的窗口，按之前必须先点一下战斗画面。"""

    def test_focus_click_lands_on_the_battle_strip(self):
        """点底部战斗带的水平中间。

        老版本点 (0.35w, 0.92h)，正好落在左下角的「下一关」入口上，
        每拿一次焦点就进一关；点上面的黑天空游戏又收不到，焦点拿不到。
        """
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
        self.assertLess(abs(x - 1212 // 2), 8, calls)
        # 落在最下面那条战斗带里（实测内容带在 y 956~1054）
        self.assertGreater(y, int(1115 * 0.85), calls)
        self.assertLess(y, int(1115 * 0.97), calls)
        # 别落回左下角那块「下一关」入口
        self.assertGreater(x, int(1212 * 0.4), calls)

    def test_sky_is_not_empty_when_panels_open(self):
        """战斗带上方的天空：纯战斗画面是黑的，英雄/背包页开着时被面板盖满。"""
        busy = fixture("battle_two_chests.png")
        w, h = busy.size
        self.assertFalse(engmod.Engine._is_empty(busy, w // 2, int(h * 0.45)))
        self.assertTrue(engmod.Engine._is_empty(
            fixture("battle_no_menu.png"), w // 2, int(h * 0.45)))

    def test_focus_skips_click_when_panels_are_open(self):
        """英雄页/背包页开着时上面那块全是装备格，点下去会误触，只能抢焦点。"""
        eng = make_engine(fixture("battle_two_chests.png"))
        # 标题上认不出英雄页，identify 会当成 battle：正好验证「看天空」这道保险
        eng.identify = lambda img: "battle"
        calls = []
        orig = (engmod.winapi.click, engmod.winapi.focus_window)
        engmod.winapi.click = lambda h, x, y: calls.append((x, y))
        engmod.winapi.focus_window = lambda h: True
        try:
            self.assertFalse(eng._focus_game())
        finally:
            engmod.winapi.click, engmod.winapi.focus_window = orig
        self.assertEqual(calls, [])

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
        # 别跟着用户当前的勾选走：这里测的是决策，不是稀有度
        cfg["corrupt"]["rarities"] = ["灰"]
        return engmod.Engine(cfg, None, lambda t, tag="info": None, lambda s: None)

    def test_return_to_plague(self):
        eng = self._eng()
        called = []
        eng.start_plague_level = lambda: called.append("plague")
        self.assertEqual(eng._handle_pollution(600, 30, 120), 30)
        self.assertEqual(called, ["plague"])

    def test_low_pollution_never_corrupts(self):
        """腐蚀不再由污染度触发，只走「自动腐蚀装备」的定时开关。"""
        eng = self._eng()
        eng.corrupt_all = lambda: (_ for _ in ()).throw(
            AssertionError("污染度低不该顺手腐蚀"))
        eng.start_farm_level = lambda: True
        self.assertEqual(eng._handle_pollution(300, 30, 120), 120)

    def test_farming_keeps_interval(self):
        eng = self._eng()
        eng._farming = True
        eng.start_farm_level = lambda: (_ for _ in ()).throw(
            AssertionError("已经在刷了，不该重新进"))
        self.assertEqual(eng._handle_pollution(300, 30, 120), 120)

    def test_no_rarity_selected_still_uses_threshold(self):
        """稀有度没勾只影响腐蚀本身，不该影响刷装备的判断。"""
        eng = self._eng()
        eng.cfg["corrupt"]["rarities"] = []
        eng.corrupt_all = lambda: (_ for _ in ()).throw(
            AssertionError("没勾稀有度就别去开魔方"))
        started = []
        eng.start_farm_level = lambda: started.append(1) or True
        self.assertEqual(eng._handle_pollution(300, 30, 120), 120)
        self.assertEqual(started, [1])

    def test_no_gear_goes_farming(self):
        eng = self._eng()

        def fake_start():
            eng._farming = True
            return True

        eng.start_farm_level = fake_start
        self.assertEqual(eng._handle_pollution(300, 30, 120), 120)
        self.assertTrue(eng._farming)

    def test_keep_farming_does_not_reenter_level(self):
        eng = self._eng()
        eng._farming = True
        eng.corrupt_all = lambda: 0
        eng.start_farm_level = lambda: (_ for _ in ()).throw(
            AssertionError("已经在刷装备关卡里了，不该重新进"))
        self.assertEqual(eng._handle_pollution(300, 30, 120), 120)

    def test_middle_value_only_waits(self):
        eng = self._eng()
        eng.corrupt_all = lambda: (_ for _ in ()).throw(AssertionError("不该腐蚀"))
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


class TestPollAndCorruptTimer(unittest.TestCase):
    """污染度就地读、自动腐蚀按自己的节奏走。"""

    def test_poll_reads_whichever_panel_is_open(self):
        eng = make_engine(fixture("cube_corrupt.png"))
        eng.identify = lambda img: "cube"
        eng.read_pollution = lambda img=None, ui=None: 321
        eng.open_portal = lambda: (_ for _ in ()).throw(
            AssertionError("魔方开着时不该再去开传送门"))
        self.assertEqual(eng.poll(), 321)

    def test_poll_falls_back_to_portal(self):
        eng = make_engine(fixture("battle_no_menu.png"))
        eng.identify = lambda img: "battle"
        eng.open_portal = lambda: True
        eng.read_pollution = lambda img=None, ui=None: 88
        self.assertEqual(eng.poll(), 88)

    def test_auto_corrupt_timer_follows_config(self):
        cfg = config.load()
        cfg["corrupt"]["enabled"] = True
        cfg["corrupt"]["every_minutes"] = 5
        eng = engmod.Engine(cfg, None, lambda t, tag="info": None,
                            lambda s: None)
        self.assertTrue(eng.corrupt_enabled)
        self.assertAlmostEqual(eng.corrupt_every, 5)
        self.assertIsNotNone(eng.next_corrupt)

        cfg["corrupt"]["enabled"] = False
        eng.sync_auto_corrupt()
        self.assertFalse(eng.corrupt_enabled)
        self.assertIsNone(eng.next_corrupt)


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
        self.assertEqual(eng.stats["chests_farm"], 2)
        self.assertEqual(got[-1]["chests_farm"], 2)

    def test_chests_split_by_where_we_are(self):
        """瘟疫本和装备本分开计数。"""
        eng = self._eng()
        eng._click_at = lambda x, y, why="": True
        orig = vision.find_chests
        vision.find_chests = lambda img, **k: [(500, 950, 70, 48)]
        try:
            eng.watch_chests(eng._capture())
            eng._in_plague = True
            eng.watch_chests(eng._capture())
        finally:
            vision.find_chests = orig
        self.assertEqual(eng.stats["chests_farm"], 1)
        self.assertEqual(eng.stats["chests_plague"], 1)

    def test_failed_click_not_counted(self):
        eng = self._eng()
        eng._click_at = lambda x, y, why="": False
        orig = vision.find_chests
        vision.find_chests = lambda img, **k: [(500, 950, 70, 48)]
        try:
            eng.watch_chests(eng._capture())
        finally:
            vision.find_chests = orig
        self.assertEqual(eng.stats["chests_farm"], 0)

    def test_self_check_can_skip_counting(self):
        eng = self._eng()
        eng._click_at = lambda x, y, why="": True
        orig = vision.find_chests
        vision.find_chests = lambda img, **k: [(500, 950, 70, 48)]
        try:
            self.assertEqual(eng.watch_chests(eng._capture(), count=False), 1)
        finally:
            vision.find_chests = orig
        self.assertEqual(eng.stats["chests_farm"], 0)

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
        self.assertEqual(eng.corrupt_all(max_rounds=1), 60)
        self.assertEqual(eng.corrupt_all(max_rounds=1), 60)
        self.assertEqual(eng.stats["corrupt_gain"], 120)
        self.assertEqual(eng.stats["corrupt_runs"], 2)
        self.assertEqual(got[-1]["corrupt_gain"], 120)

    def test_corrupt_empty_grid_not_counted(self):
        eng = self._cube_eng([500, 500])
        eng.cube_slots = lambda img=None: (None, [None] * 9)
        self.assertIsNone(eng.corrupt_all())
        self.assertEqual(eng.stats["corrupt_gain"], 0)
        self.assertEqual(eng.stats["corrupt_runs"], 0)


class TestStageValues(unittest.TestCase):
    def test_each_chapter_has_its_ten(self):
        import tbh_helper
        for ch in (1, 2, 3):
            vals = tbh_helper.stage_values(ch)
            self.assertEqual(vals, ["%d-%d" % (ch, s) for s in range(1, 11)])
            self.assertTrue(all(v.startswith("%d-" % ch) for v in vals))


class TestApiSurface(unittest.TestCase):
    def test_api_exposes_only_methods(self):
        """Api 对象上不能挂公开属性。

        pywebview 启动时会把 js_api 对象的公开属性递归遍历一遍，
        只要有一个公开的 App / Window 引用，它就会一路走到
        window.native.browser.webview 里跨线程碰 COM，窗口直接卡死。
        """
        import tbh_app
        api = tbh_app.Api(None)
        public = [n for n in vars(api) if not n.startswith("_")]
        self.assertEqual(public, [])
        for name in ("snapshot", "toggle_run", "set_toggle", "save_config",
                     "window_action", "drag_start"):
            self.assertTrue(callable(getattr(api, name)), name)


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
