# -*- coding: utf-8 -*-
"""
vision.py —— 看屏幕的两件事（全自动版，不需要人工标定 / 教字模）

1. 模板匹配：在画面里找横幅标题、菜单行、按钮图标在哪（归一化互相关，纯 numpy）
2. 数字识别：自动把污染度紫条里的数字切成单个字形，和内置点阵字模 + 已存真字形比对

数字识别说明：
- 程序内置一套 0-9 的标准点阵字模兜底；
- assets/digit_templates/<数字>/*.png 里如果有从游戏里截下来的真字形，优先用它们；
- 全程不需要你手动念数字、不需要 F8 标定。
"""

import colorsys
import os
import numpy as np
from PIL import Image

GLYPH_H = 22
GLYPH_W = 16

ROOT = os.path.dirname(os.path.abspath(__file__))
TPL_DIR = os.path.join(ROOT, "assets", "templates")
DIGIT_TPL_DIR = os.path.join(ROOT, "assets", "digit_templates")


# ------------------------------------------------------------------ 灰度
def to_gray(img):
    """PIL.Image -> float32 灰度数组，0~255。"""
    return np.asarray(img.convert("L"), dtype=np.float32)


def region(img, box):
    """按 (x0, y0, x1, y1) 裁一块，返回 PIL.Image。越界自动夹紧。"""
    x0, y0, x1, y1 = box
    w, h = img.size
    x0 = max(0, min(int(x0), w - 1))
    y0 = max(0, min(int(y0), h - 1))
    x1 = max(x0 + 1, min(int(x1), w))
    y1 = max(y0 + 1, min(int(y1), h))
    return img.crop((x0, y0, x1, y1))


# ------------------------------------------------------------------ 模板匹配
def _ncc(screen, tpl):
    """归一化互相关。screen / tpl 都是 float32 灰度数组。"""
    from numpy.lib.stride_tricks import sliding_window_view

    th, tw = tpl.shape
    sh, sw = screen.shape
    if th > sh or tw > sw:
        return 0.0, 0, 0

    win = sliding_window_view(screen, (th, tw))
    t = tpl - tpl.mean()
    tn = float(np.sqrt((t * t).sum())) + 1e-6

    a = win - win.mean(axis=(2, 3), keepdims=True)
    an = np.sqrt((a * a).sum(axis=(2, 3))) + 1e-6
    num = (a * t).sum(axis=(2, 3))
    score = num / (an * tn)

    idx = np.unravel_index(int(np.argmax(score)), score.shape)
    return float(score[idx]), int(idx[1]), int(idx[0])


def find(screen_img, tpl_img, box=None, min_score=0.70, target_w=420):
    """
    在 screen_img（可选限定 box 区域）里找 tpl_img。
    返回 (score, cx, cy) —— cx/cy 是模板中心在整幅图里的坐标；找不到返回 (score, None, None)。

    为控制内存，先把画面缩到 target_w 宽再做滑窗匹配，坐标再换算回原图。
    """
    off_x = off_y = 0
    src = screen_img
    if box:
        x0, y0, x1, y1 = box
        src = region(screen_img, box)
        off_x, off_y = int(x0), int(y0)

    sw, sh = src.size
    k = min(1.0, target_w / sw)
    if k < 1.0:
        small = src.resize((max(1, int(sw * k)), max(1, int(sh * k))))
        screen = to_gray(small)
        tw = max(2, int(tpl_img.size[0] * k))
        th = max(2, int(tpl_img.size[1] * k))
        tpl = to_gray(tpl_img.resize((tw, th)))
    else:
        screen = to_gray(src)
        tpl = to_gray(tpl_img)
        tw, th = tpl_img.size

    if tpl.shape[0] > screen.shape[0] or tpl.shape[1] > screen.shape[1]:
        return 0.0, None, None

    score, x, y = _ncc(screen, tpl)
    if score < min_score:
        return score, None, None
    # 小图坐标还原到原图
    cx = off_x + int(round(x / k)) + tw // 2
    cy = off_y + int(round(y / k)) + th // 2
    return score, cx, cy


def load_template(name):
    """按文件名（不含路径）从 templates 目录读模板，没有返回 None。"""
    path = os.path.join(TPL_DIR, name)
    if not os.path.exists(path):
        return None
    try:
        return Image.open(path).convert("RGB")
    except Exception:
        return None


def find_native(screen_img, tpl_img, box=None, min_score=0.70):
    """1:1 模板匹配（不缩放）。界面里的图标像素尺寸固定，缩放反而会失配。

    返回 (score, cx, cy)；找不到返回 (score, None, None)。
    """
    off_x = off_y = 0
    src = screen_img
    if box:
        src = region(screen_img, box)
        off_x, off_y = int(box[0]), int(box[1])
    screen = to_gray(src)
    tpl = to_gray(tpl_img)
    if tpl.shape[0] > screen.shape[0] or tpl.shape[1] > screen.shape[1]:
        return 0.0, None, None
    score, x, y = _ncc(screen, tpl)
    if score < min_score:
        return score, None, None
    th, tw = tpl.shape
    return score, off_x + x + tw // 2, off_y + y + th // 2


# ------------------------------------------------------------------ OCR
_OCR = None
_OCR_FAILED = False
_OCR_LOCK = None


def get_ocr():
    """全局共用一个 RapidOCR 实例（加载模型很慢，只加载一次）。"""
    global _OCR, _OCR_FAILED, _OCR_LOCK
    if _OCR is None and not _OCR_FAILED:
        try:
            from rapidocr_onnxruntime import RapidOCR
            _OCR = RapidOCR()
        except Exception:
            _OCR_FAILED = True
    return _OCR


def ocr_items(img, box=None):
    """识别画面里的文字，返回 [{text, cx, cy, x0, y0, x1, y1, score}]。

    box 为 (x0, y0, x1, y1) 裁剪区域；返回的坐标已经换算回整幅图。
    只对面板区域做 OCR，整图识别要 1.8 秒，区域识别 0.3~0.6 秒。
    """
    ocr = get_ocr()
    if ocr is None:
        return []
    off_x = off_y = 0
    src = img
    if box:
        src = region(img, box)
        off_x, off_y = int(box[0]), int(box[1])
    try:
        res, _ = ocr(np.asarray(src.convert("RGB")))
    except Exception:
        return []
    out = []
    for item in (res or []):
        try:
            pts, text, score = item
        except Exception:
            continue
        xs = [p[0] for p in pts]
        ys = [p[1] for p in pts]
        x0, x1 = int(min(xs)) + off_x, int(max(xs)) + off_x
        y0, y1 = int(min(ys)) + off_y, int(max(ys)) + off_y
        out.append({"text": str(text), "score": float(score),
                    "x0": x0, "y0": y0, "x1": x1, "y1": y1,
                    "cx": (x0 + x1) // 2, "cy": (y0 + y1) // 2})
    return out


# ------------------------------------------------------------------ 宝箱
def find_chests(img, y0_ratio=0.70, y1_ratio=0.86,
                min_w=45, max_w=130, min_density=8,
                min_h=30, max_h=80, row_fill=0.80,
                min_v=120, sat_max=110):
    """在战斗画面**上方**找宝箱。

    宝箱特征：浅色描边的方框（约 70x48），框里是深色图标。
    用「浅色像素在竖直方向成列」来找，比模板匹配快一个数量级，
    而且不受图标内容（不同掉落物）影响。

    浅色**不能只认白色**：普通箱子是白/银框，品质箱子整块带色——
    实测蓝箱子主体 RGB≈(140,205,225)，有些部位只有 (124,194,215)，
    按「每个通道都要 >175」的老判据整块都进不来，宝箱就漏了。
    所以判据改成「最暗的通道也够亮 + 饱和度不高」（min_v / sat_max），
    白、浅灰、浅蓝、蓝都算浅色，深色图标和纯彩色（伤害数字、剑光）不算。

    战斗画面（角色、血条、剑光、伤害数字）固定在窗口最下面一条，
    从 y≈0.86 开始；宝箱掉在它上面（实测 y≈0.83），所以**只扫到 0.86 为止**，
    战斗画面里的白斑根本不会进入识别。

    另外要求有一条**几乎铺满整个宽度的浅色横边**（宝箱的上下边），
    剑光、伤害数字这类白斑是斜的/碎的，没有这样的横边。

    返回 [(cx, cy, w, h), ...]。
    """
    a = np.asarray(img.convert("RGB")).astype(int)
    h, w = a.shape[:2]
    y0, y1 = int(h * y0_ratio), int(h * y1_ratio)
    if y1 <= y0:
        return []
    band = a[y0:y1]
    mx = band.max(axis=2)
    mn = band.min(axis=2)
    light = (mn > min_v) & ((mx - mn) < sat_max)
    col = light.sum(axis=0)
    runs, start = [], None
    for x, c in enumerate(col):
        if c >= min_density and start is None:
            start = x
        elif c < min_density and start is not None:
            runs.append((start, x))
            start = None
    if start is not None:
        runs.append((start, len(col)))

    out = []
    for x0, x1 in runs:
        ww = x1 - x0
        if not (min_w <= ww <= max_w):
            continue
        sub = light[:, x0:x1]
        on = sub.sum(axis=1) > ww * 0.30
        # 竖直方向切成连续段：宝箱是独立的一段，下面的血条 / 名字会被分开
        segs, s = [], None
        for yv, v in enumerate(on):
            if v and s is None:
                s = yv
            elif not v and s is not None:
                segs.append((s, yv))
                s = None
        if s is not None:
            segs.append((s, len(on)))
        for ry0, ry1 in segs:
            hh = ry1 - ry0
            if not (min_h <= hh <= max_h):
                continue
            # 白色横边几乎占满整行宽度才算宝箱（剑光/数字没有这种边）
            if light[ry0:ry1, x0:x1].sum(axis=1).max() < ww * row_fill:
                continue
            out.append(((x0 + x1) // 2, y0 + (ry0 + ry1) // 2, ww, hh))
            break
    return out


# ------------------------------------------------------------------ 魔方九宫格
def cell_rarity(cell, empty_bright=40, sat_min=0.25):
    """判断魔方九宫格一格的稀有度：灰 / 绿 / 蓝 / 金 / 红；空格返回 None。

    格子里的底色就是稀有度：灰装是深灰底，绿/蓝/金/红装是整块彩色底。
    取**四角小块的平均色**——图标在中间、Lv.xx 白字在下面，四角一定是底色。

    （早先取的是「外圈那一圈」，会扫到隔壁格子的金色描边和格子之间的金线，
    实测 4 灰 5 金被整片读成金，连灰装都被右键退回了背包。）
    """
    a = np.asarray(cell.convert("RGB"), dtype=np.int16)
    if a.size == 0:
        return None
    if int((a.max(axis=2) > 150).sum()) < empty_bright:
        return None                      # 没有图标 / 等级字 = 空格

    h, w = a.shape[:2]
    p = max(3, min(8, w // 7))
    corners = np.concatenate([a[:p, :p].reshape(-1, 3),
                              a[:p, -p:].reshape(-1, 3),
                              a[-p:, :p].reshape(-1, 3),
                              a[-p:, -p:].reshape(-1, 3)])
    avg = corners.mean(axis=0)
    r, g, b = [max(0.0, min(255.0, float(v))) / 255.0 for v in avg]
    hue, sat = colorsys.rgb_to_hsv(r, g, b)[:2]
    if sat < sat_min:
        return "灰"                      # 底色没有饱和色 = 灰装
    hue *= 360.0
    if hue < 20 or hue > 340:
        return "红"
    if hue < 60:
        return "金"
    if hue < 175:
        return "绿"
    if hue < 265:
        return "蓝"
    return "灰"                          # 紫色图标溢出等杂物按灰处理


# ------------------------------------------------------------------ 污染度紫条定位
def find_pollution_band(img, min_score=0.55):
    """
    在画面底部找污染度紫色横条，返回数字裁剪框 (x0,y0,x1,y1)；找不到返回 None。

    紫条特征：底部 20% 高度内，成段出现的紫色像素（R、B 偏高，G 偏低），
    横向长度明显大于其他紫色块。
    """
    a = np.asarray(img.convert("RGB"))
    h, w = a.shape[:2]
    r, g, b = a[:, :, 0].astype(int), a[:, :, 1].astype(int), a[:, :, 2].astype(int)
    purple = (r > 80) & (b > 90) & (g < 90) & (r - g > 25) & (b - g > 25)

    band_rows = purple[int(h * 0.62):, :]
    rows = band_rows.sum(axis=1)
    # 紫条行：紫色像素占比高
    cand = np.where(rows > w * 0.2)[0]
    if len(cand) == 0:
        return None
    y0_rel, y1_rel = int(cand.min()), int(cand.max())
    y0 = int(h * 0.62) + y0_rel
    y1 = int(h * 0.62) + y1_rel

    # 在紫条行内找紫色段的左右边界
    seg = purple[y0:y1 + 1, :]
    cols = seg.sum(axis=0)
    on = np.where(cols > (y1 - y0 + 1) * 0.3)[0]
    if len(on) == 0:
        return None
    x0, x1 = int(on.min()), int(on.max())
    # 必须是横条（宽高比足够大），排除方形装备框
    if (x1 - x0) / max(1, y1 - y0) < 3.0:
        return None
    # 上下留一点边，包住浅色数字
    pad_y = max(2, int((y1 - y0) * 0.18))
    return (x0, max(0, y0 - pad_y), x1, min(h, y1 + pad_y))


def find_top_pollution_bar(img):
    """
    找弹窗顶部那条深灰底、紫边框的污染度条（实况魔方/传送门顶部显示数字那条）。
    返回数字裁剪框 (x0,y0,x1,y1)；找不到返回 None。
    只在上 35% 画面里找，避开左侧菜单的紫色高亮行。
    """
    a = np.asarray(img.convert("RGB"))
    h, w = a.shape[:2]
    r, g, b = a[:, :, 0].astype(int), a[:, :, 1].astype(int), a[:, :, 2].astype(int)
    purple = (r > 80) & (b > 90) & (g < 90) & (r - g > 20) & (b - g > 20)

    top = purple[:int(h * 0.35), :]
    rows = top.sum(axis=1)
    cand = np.where(rows > 8)[0]
    if len(cand) == 0:
        return None
    y0, y1 = int(cand.min()), int(cand.max())

    seg = top[y0:y1 + 1, :]
    cols = seg.sum(axis=0)
    on = np.where(cols > (y1 - y0 + 1) * 0.15)[0]
    if len(on) == 0:
        return None
    x0, x1 = int(on.min()), int(on.max())
    if x1 - x0 < 50:
        return None
    # 必须是横条（宽高比足够大），排除方形装备框
    if (x1 - x0) / max(1, y1 - y0) < 3.0:
        return None
    # 收掉四周边框，避免紫色轮廓被当成笔画连成整段
    pad_x, pad_y = 7, 3
    return (x0 + pad_x, max(0, y0 - pad_y), x1 - pad_x, min(h, y1 + pad_y))


# ------------------------------------------------------------------ 数字识别
# 内置标准 3x5 点阵字模兜底
_FONT = {
    "0": ("111", "101", "101", "101", "111"),
    "1": ("010", "110", "010", "010", "111"),
    "2": ("111", "001", "111", "100", "111"),
    "3": ("111", "001", "111", "001", "111"),
    "4": ("101", "101", "111", "001", "001"),
    "5": ("111", "100", "111", "001", "111"),
    "6": ("111", "100", "111", "101", "111"),
    "7": ("111", "001", "010", "010", "010"),
    "8": ("111", "101", "111", "101", "111"),
    "9": ("111", "101", "111", "001", "111"),
}


def _render_builtin(digit):
    """把内置点阵渲染成 GLYPH_W x GLYPH_H 的灰度向量（已归一化）。"""
    from PIL import Image as _Image
    rows = _FONT[digit]
    gh = len(rows)
    gw = len(rows[0])
    arr = np.zeros((gh, gw), dtype=np.float32)
    for y, row in enumerate(rows):
        for x, ch in enumerate(row):
            arr[y, x] = 255.0 if ch == "1" else 0.0
    im = _Image.fromarray(arr.astype("uint8")).resize(
        (GLYPH_W, GLYPH_H), _Image.BILINEAR)
    v = np.asarray(im, dtype=np.float32).ravel()
    v = v - v.mean()
    return v / (float(np.linalg.norm(v)) + 1e-6)


class DigitReader:
    """
    用法：
        dr = DigitReader()
        value, conf = dr.read(crop_img)

    识别后端：优先 RapidOCR（离线 onnx，数字识别准）；RapidOCR 不可用时
    回退到内置点阵 / 真字形模板匹配。
    """

    def __init__(self, tpl_dir=DIGIT_TPL_DIR):
        self.tpl_dir = tpl_dir
        self.samples = {}          # digit(str) -> list[归一化灰度向量]
        self._ocr = None
        self._ocr_failed = False
        self._load_real_templates()

    def _ensure_ocr(self):
        """延迟加载 RapidOCR 模型；失败标记后不再重试。"""
        if self._ocr is None and not self._ocr_failed:
            try:
                from rapidocr_onnxruntime import RapidOCR
                self._ocr = RapidOCR()
            except Exception:
                self._ocr_failed = True
        return self._ocr

    @staticmethod
    def _extract_digits(text):
        """从 OCR 文本里取分子数字：按 '/' 取前段，再抽数字字符。"""
        head = text.split("/")[0]
        return "".join(ch for ch in head if ch.isdigit())

    # ---------------- 真字形模板加载
    def _load_real_templates(self):
        if not os.path.isdir(self.tpl_dir):
            return
        for d in "0123456789":
            ddir = os.path.join(self.tpl_dir, d)
            if not os.path.isdir(ddir):
                continue
            for fn in sorted(os.listdir(ddir)):
                if not fn.lower().endswith(".png"):
                    continue
                try:
                    im = Image.open(os.path.join(ddir, fn)).convert("L")
                    im = im.resize((GLYPH_W, GLYPH_H), Image.BILINEAR)
                    v = np.asarray(im, dtype=np.float32).ravel()
                    v = v - v.mean()
                    v = v / (float(np.linalg.norm(v)) + 1e-6)
                    self.samples.setdefault(d, []).append(v)
                except Exception:
                    continue

    # ---------------- 切字
    def _glyphs(self, img):
        """返回 [(x0,x1,y0,y1), ...]，按从左到右。

        条内左侧常带徽章/图标，和右侧数字之间有大间隔；这里按大间隔聚类成簇，
        只保留最右侧的数字簇，并排除满格边框竖线。
        """
        g = to_gray(img)
        if g.size == 0:
            return []
        lo, hi = float(g.min()), float(g.max())
        thr = lo + (hi - lo) * 0.45
        if hi - lo < 25:
            return []
        mask = g > thr
        gh = mask.shape[0]

        col = mask.any(axis=0)
        runs, start = [], None
        for x, on in enumerate(col):
            if on and start is None:
                start = x
            elif not on and start is not None:
                runs.append((start, x))
                start = None
        if start is not None:
            runs.append((start, len(col)))

        # 按大间隔（>6px）聚成簇
        clusters, cur = [], []
        for r in runs:
            if cur and r[0] - cur[-1][1] > 6:
                clusters.append(cur)
                cur = []
            cur.append(r)
        if cur:
            clusters.append(cur)
        if not clusters:
            return []
        # 数字在最右侧一簇
        digits = clusters[-1]

        out = []
        for x0, x1 in digits:
            if x1 - x0 < 2:
                continue
            sub = mask[:, x0:x1]
            rows = np.where(sub.any(axis=1))[0]
            if len(rows) == 0:
                continue
            y0, y1 = int(rows[0]), int(rows[-1]) + 1
            bw, bh = x1 - x0, y1 - y0
            # 排除满格边框竖线：窄且高、宽高比很小
            if bh >= gh * 0.85 and bw <= bh * 0.22:
                continue
            out.append((x0, x1, y0, y1))
        return out

    def _norm_glyph(self, img, box):
        x0, x1, y0, y1 = box
        g = img.crop((x0, y0, x1, y1)).convert("L")
        g = g.resize((GLYPH_W, GLYPH_H), Image.BILINEAR)
        a = np.asarray(g, dtype=np.float32).ravel()
        a = a - a.mean()
        n = float(np.linalg.norm(a)) + 1e-6
        return a / n

    # ---------------- 识别
    def _match(self, v):
        best_d, best_s = None, -2.0
        # 真字形优先
        for d, arrs in self.samples.items():
            for a in arrs:
                s = float(np.dot(v, a))
                if s > best_s:
                    best_s, best_d = s, d
        # 内置点阵兜底
        for d in _FONT:
            a = _render_builtin(d)
            s = float(np.dot(v, a))
            if s > best_s:
                best_s, best_d = s, d
        return best_d, best_s

    def read(self, img):
        # 1) 优先 RapidOCR
        ocr = self._ensure_ocr()
        if ocr is not None:
            try:
                arr = np.asarray(img.convert("RGB"))
                res, _ = ocr(arr)
                if res:
                    texts, confs = [], []
                    for _, text, score in res:
                        texts.append(text)
                        confs.append(float(score))
                    digits = self._extract_digits("".join(texts))
                    if digits:
                        return digits, float(np.mean(confs))
            except Exception:
                pass

        # 2) 兜底：内置点阵 / 真字形模板
        boxes = self._glyphs(img)
        if not boxes:
            return "", 0.0

        digits, confs = [], []
        for box in boxes:
            v = self._norm_glyph(img, box)
            d, s = self._match(v)
            digits.append(d)
            confs.append(s)

        out = "".join(d or "?" for d in digits)
        return out, float(np.mean(confs)) if confs else 0.0

    @property
    def known_digits(self):
        return sorted(set(self.samples.keys()) | set(_FONT.keys()))
