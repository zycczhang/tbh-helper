# -*- coding: utf-8 -*-
"""开发辅助：地图到底怎么滚。

用引擎自己的判断（画面像素差）测一次：往上滚 8 格、再往下滚 8 格，
每一步都打印地图上的关卡标签和画面差。

用法（游戏里打开传送门、切到任意章节）：
    .venv\\Scripts\\python.exe tools\\map_scroll_probe.py
"""
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.chdir(ROOT)

import winapi  # noqa: E402

winapi.dpi_aware()

import config  # noqa: E402
import engine as engmod  # noqa: E402
import vision  # noqa: E402


def main():
    cfg = config.load()
    hwnd = winapi.find_game(cfg["game"]["title_keywords"])
    if not hwnd:
        print("没找到游戏窗口")
        return 1
    w, h = winapi.client_size(hwnd)
    print("客户区 %dx%d" % (w, h))

    eng = engmod.Engine(cfg, None, lambda t, tag="info": print("[log]", t),
                        lambda s: None)
    eng.hwnd = hwnd
    box = eng._map_box(w, h)

    def report(tag, thumb):
        img = winapi.capture(hwnd)
        img.save(os.path.join(ROOT, "assets", "debug_scroll_%s.png" % tag))
        keys = sorted("%d-%d" % k for k in eng._labels_from(
            vision.ocr_items(img, box)))
        print("  %-10s %s" % (tag, keys))
        return keys

    # 先收拾干净：可能开着仓库/英雄面板，或者上次拖拽没松开鼠标
    winapi.release_mouse()
    eng.close_panels()
    if not eng.open_portal():
        print("打不开传送门")
        return 1
    eng.select_tab("第1章")
    print("前台？", winapi.is_foreground(hwnd))
    thumb = eng._thumb_settled()
    _BASE_THUMB[0] = thumb
    base = report("before", thumb)

    # 往上滚（+）：应该看到关卡号更大的
    px, py = winapi.client_to_screen(hwnd, int(w * 0.74), int(h * 0.56))
    winapi.set_cursor_pos(px - 40, py - 25)      # 先晃一下，让游戏收到一次 mouse move
    time.sleep(0.15)
    winapi.set_cursor_pos(px, py)
    time.sleep(0.25)
    eng._wheel(8)
    thumb = eng._thumb_settled()
    up = report("after_up", thumb)
    print("  画面差 %.2f（阈值 %.1f）→ %s"
          % (eng._thumb_diff(_BASE_THUMB[0], thumb), eng.THUMB_MOVED,
             "动了" if eng._thumb_diff(_BASE_THUMB[0], thumb) > eng.THUMB_MOVED
             else "没动"))
    _BASE_THUMB[0] = thumb

    # 往下滚（-），一次滚很多，并连续采样看有没有哪一帧动过
    winapi.set_cursor_pos(px - 40, py - 25)
    time.sleep(0.15)
    winapi.set_cursor_pos(px, py)
    time.sleep(0.25)
    # 先在左上方空地左键点一下（地图背景，不是节点），再滚
    winapi.click(hwnd, int(w * 0.72), int(h * 0.50))
    time.sleep(0.5)
    frames = []
    for i in range(30):
        winapi.user32.mouse_event(0x0800, 0, 0, -120, 0)
        time.sleep(0.08)
        if i % 6 == 5:
            frames.append(eng._map_thumb())
    time.sleep(0.8)
    thumb = eng._thumb_settled()
    moved_frames = [eng._thumb_diff(_BASE_THUMB[0], f) for f in frames]
    print("  滚动过程采样差：%s" % ["%.1f" % d for d in moved_frames])
    down = report("after_down", thumb)
    print("  画面差 %.2f → %s"
          % (eng._thumb_diff(_BASE_THUMB[0], thumb),
             "动了" if eng._thumb_diff(_BASE_THUMB[0], thumb) > eng.THUMB_MOVED
             else "没动"))
    _BASE_THUMB[0] = thumb

    print("\n初始 %s / 上滚后 %s / 下滚后 %s" % (base, up, down))
    print("截图：assets/debug_scroll_*.png")
    return 0


_BASE_THUMB = [None]

if __name__ == "__main__":
    sys.exit(main())
