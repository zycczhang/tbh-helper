# -*- coding: utf-8 -*-
"""
vision.py —— 看屏幕的两件事

1. 模板匹配：在一块区域里找一个按钮图标在哪（归一化互相关，纯 numpy，不依赖 opencv）
2. 数字识别：把污染度那种像素字切成单个字形，和学过的字模比相似度

数字识别不要求你提前准备字库：程序会让你把框里的数字念给它听（比如输入 "711"），
它自己把字形切出来记住。见 DigitReader.learn()
"""

import os
import numpy as np

GLYPH_H = 22
GLYPH_W = 16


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

    win = sliding_window_view(screen, (th, tw))       # (sh-th+1, sw-tw+1, th, tw)
    t = tpl - tpl.mean()
    tn = float(np.sqrt((t * t).sum())) + 1e-6

    a = win - win.mean(axis=(2, 3), keepdims=True)
    an = np.sqrt((a * a).sum(axis=(2, 3))) + 1e-6
    num = (a * t).sum(axis=(2, 3))
    score = num / (an * tn)

    idx = np.unravel_index(int(np.argmax(score)), score.shape)
    return float(score[idx]), int(idx[1]), int(idx[0])


def find(screen_img, tpl_img, box=None, scales=(1.0,), min_score=0.72):
    """
    在 screen_img（可选限定 box 区域）里找 tpl_img。
    返回 (score, cx, cy) —— cx/cy 是模板中心在**整幅图**里的坐标；找不到返回 (score, None, None)。
    """
    off_x = off_y = 0
    src = screen_img
    if box:
        x0, y0, x1, y1 = box
        src = region(screen_img, box)
        off_x, off_y = int(x0), int(y0)

    screen = to_gray(src)
    best = (-1.0, 0, 0, tpl_img.size)
    for s in scales:
        if abs(s - 1.0) < 1e-3:
            t = tpl_img
        else:
            nw = max(2, int(round(tpl_img.size[0] * s)))
            nh = max(2, int(round(tpl_img.size[1] * s)))
            t = tpl_img.resize((nw, nh))
        tpl = to_gray(t)
        if tpl.shape[0] > screen.shape[0] or tpl.shape[1] > screen.shape[1]:
            continue
        sc, x, y = _ncc(screen, tpl)
        if sc > best[0]:
            best = (sc, x, y, t.size)

    score, x, y, (tw, th) = best
    if score < min_score:
        return score, None, None
    cx = off_x + x + tw // 2
    cy = off_y + y + th // 2
    return score, cx, cy


# ------------------------------------------------------------------ 数字识别
class DigitReader:
    """
    用法：
        dr = DigitReader("assets/digits.npz")
        dr.learn(crop_img, "711")     # 教它认这一次显示的数字
        dr.save()
        value, conf = dr.read(crop_img)
    """

    def __init__(self, path):
        self.path = path
        self.samples = {}          # digit(str) -> list[np.ndarray]
        self.threshold = 150       # 亮度阈值，背景暗、字亮
        self.load()

    # ---------------- 切字
    def _glyphs(self, img):
        """返回 [(x0,x1,y0,y1), ...]，按从左到右。"""
        g = to_gray(img)
        if g.size == 0:
            return []
        # 用相对阈值，避免不同配色下失效
        lo, hi = float(g.min()), float(g.max())
        thr = lo + (hi - lo) * 0.45
        if hi - lo < 25:
            return []
        mask = g > thr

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

        # 只合并真正粘连或明显是碎片的块，别把相邻两个数字并成一个
        widths = sorted(r[1] - r[0] for r in runs)
        med = widths[len(widths) // 2] if widths else 1
        merged = []
        for r in runs:
            w = r[1] - r[0]
            gap = (r[0] - merged[-1][1]) if merged else 99
            if merged and (gap == 0 or (gap <= 1 and w < med * 0.45)):
                merged[-1] = (merged[-1][0], r[1])
            else:
                merged.append(r)

        out = []
        for x0, x1 in merged:
            if x1 - x0 < 2:
                continue
            sub = mask[:, x0:x1]
            rows = np.where(sub.any(axis=1))[0]
            if len(rows) == 0:
                continue
            out.append((x0, x1, int(rows[0]), int(rows[-1]) + 1))
        return out

    def _norm_glyph(self, img, box):
        from PIL import Image
        x0, x1, y0, y1 = box
        g = img.crop((x0, y0, x1, y1)).convert("L")
        g = g.resize((GLYPH_W, GLYPH_H), Image.BILINEAR)
        a = np.asarray(g, dtype=np.float32).ravel()
        a = a - a.mean()
        n = float(np.linalg.norm(a)) + 1e-6
        return a / n

    # ---------------- 学习
    def learn(self, img, text):
        """教一次。text 是这张图上显示的数字，比如 "711"。"""
        text = "".join(ch for ch in str(text) if ch.isdigit())
        boxes = self._glyphs(img)
        if len(boxes) != len(text):
            raise ValueError("切出 %d 个字形，但你输入了 %d 个数字（%s）"
                             % (len(boxes), len(text), text))
        for box, ch in zip(boxes, text):
            self.samples.setdefault(ch, []).append(self._norm_glyph(img, box))

    # ---------------- 识别
    def read(self, img):
        boxes = self._glyphs(img)
        if not boxes:
            return "", 0.0
        if not self.samples:
            return "", 0.0

        digits, confs = [], []
        for box in boxes:
            v = self._norm_glyph(img, box)
            best_d, best_s = None, -2.0
            for d, arrs in self.samples.items():
                for a in arrs:
                    s = float(np.dot(v, a))
                    if s > best_s:
                        best_s, best_d = s, d
            digits.append(best_d)
            confs.append(best_s)

        out = "".join(d or "?" for d in digits)
        return out, float(np.mean(confs)) if confs else 0.0

    # ---------------- 存取
    def save(self):
        if not self.samples:
            return
        os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
        flat = {}
        for d, arrs in self.samples.items():
            flat["d" + d] = np.stack(arrs)
        np.savez_compressed(self.path, **flat)

    def load(self):
        if not os.path.exists(self.path):
            return
        try:
            data = np.load(self.path)
            for k in data.files:
                if k.startswith("d"):
                    self.samples[k[1:]] = [row for row in data[k]]
        except Exception:
            self.samples = {}

    @property
    def known_digits(self):
        return sorted(self.samples.keys())
