# -*- coding: utf-8 -*-
"""开发辅助：看「选关卡」这一步到底卡在哪。

用法：
    1. 游戏里打开传送门，切到要刷的章节（第1章/第2章/第3章）
    2. .venv\\Scripts\\python.exe tools\\map_probe.py

它会做四件事，都不点任何东西（只移动鼠标 + 滚轮）：
    * 打印当前地图区域 OCR 到的所有文字和坐标
    * 往下滚 3 格，再读一次
    * 往上滚 3 格，再读一次
    * 把每一步的截图存到 assets/debug_map_*.png

滚动没反应 / 关卡号认错，看这几段输出就能定位。
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.chdir(ROOT)

import winapi  # noqa: E402

winapi.dpi_aware()

import config  # noqa: E402
import engine as engmod  # noqa: E402
import vision  # noqa: E402


def dump(tag, img, box, eng):
    path = os.path.join(ROOT, "assets", "debug_map_%s.png" % tag)
    img.save(path)
    items = vision.ocr_items(img, box)
    labels = eng._labels_from(items)
    print("\n=== %s  (%s) ===" % (tag, os.path.basename(path)))
    print("地图区域 OCR 到的文字：")
    for it in sorted(items, key=lambda i: (i["cy"], i["cx"])):
        print("  %-14s x=%4d y=%4d score=%.2f"
              % (it["text"].replace("\n", " "), it["cx"], it["cy"], it["score"]))
    if not items:
        print("  （什么都没有）")
    print("按 [章-关] 解析出来：%s" % eng._fmt_stages(tuple(sorted(labels))))
    if not labels:
        print("  !! 一个关卡标签都没认出来，问题在 OCR 区域或文字格式，不在滚动")
    return labels


def main():
    cfg = config.load()
    hwnd = winapi.find_game(cfg["game"]["title_keywords"])
    if not hwnd:
        print("没找到游戏窗口，先把游戏打开")
        return 1
    w, h = winapi.client_size(hwnd)
    print("游戏窗口 hwnd=%d 客户区 %dx%d" % (hwnd, w, h))

    eng = engmod.Engine(cfg, None, lambda t, tag="info": print("[log]", t),
                        lambda s: None)
    eng.hwnd = hwnd
    eng._speed = 1.0

    if not winapi.to_foreground(hwnd):
        print("!! 顶不到前台，滚轮可能不会发给游戏")

    img, items, (mx, my) = eng._map_items()
    box = eng._map_box(w, h)
    print("地图 OCR 框：x %d..%d  y %d..%d" % (box[0], box[2], box[1], box[3]))
    print("滚动落点（客户区）：(%d, %d)" % (mx, my))

    base = dump("0_before", img, box, eng)

    winapi.set_cursor_pos(*winapi.client_to_screen(hwnd, mx, my))
    eng._pause(0.2)
    eng._wheel(-3)                  # 往下滚：看关卡号更大的
    eng._pause(0.6)
    img, _, _ = eng._map_items()
    down = dump("1_after_down", img, box, eng)
    print("往下滚后：%s" % ("有变化" if down != base else "画面没变（滚轮没生效）"))

    eng._wheel(6)                   # 再往上滚 6 格
    eng._pause(0.6)
    img, _, _ = eng._map_items()
    up = dump("2_after_up", img, box, eng)
    print("往上滚后：%s" % ("有变化" if up != base else "画面没变（滚轮没生效）"))

    print("\n截图在 assets/debug_map_*.png，可以直接发给我。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
