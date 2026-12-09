# -*- coding: utf-8 -*-
"""
build_templates.py —— 从 assets/source 里的游戏截图自动裁出模板。

首次运行 / 模板缺失时由程序自动调用，也可以手动跑：
    .venv\\Scripts\\python.exe build_templates.py

裁出的模板放到 assets/templates/：
    portal_title.png       传送门横幅标题
    cube_title.png         魔方横幅标题
    cube_corrupt_row.png  魔方左侧菜单里的「腐蚀」高亮行
"""

import os
from PIL import Image

ROOT = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(ROOT, "assets", "source")
TPL = os.path.join(ROOT, "assets", "templates")
os.makedirs(TPL, exist_ok=True)


def crop_save(src_name, box, out_name):
    im = Image.open(os.path.join(SRC, src_name)).convert("RGB")
    c = im.crop(box)
    c.save(os.path.join(TPL, out_name))
    print("  %s  <-  %s  box=%s  size=%s" % (out_name, src_name, box, c.size))


def build():
    # portal.png 418x550：红底横幅标题带（含金色文字）
    crop_save("portal.png", (24, 28, 394, 68), "portal_title.png")
    # cube.png 431x561：红底横幅标题带
    crop_save("cube.png", (24, 30, 407, 66), "cube_title.png")
    # cube.png：左侧菜单「腐蚀」高亮行（第 3 行），x 20~205
    crop_save("cube.png", (20, 192, 205, 232), "cube_corrupt_row.png")


if __name__ == "__main__":
    build()
