# -*- coding: utf-8 -*-
"""config.py —— 配置读写。所有可调项都在这里，UI 只改内存里的这份。

全自动版本：不再需要 F8 手动标定。界面元素位置用「相对客户区的比例」描述，
窗口挪位置、换显示器都不影响；模板匹配作为兜底，识别不到再按比例点。
"""

import copy
import json
import os

CONFIG_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "config.json")

DEFAULT = {
    "app": {
        "name": "TBH小助手",
        "version": "0.3.0",
    },
    "game": {
        # 按顺序匹配窗口标题，命中即用（避免用过短的缩写，防止误匹配同名窗口）
        "title_keywords": ["TaskBarHero", "Task Bar Hero", "塔斯克巴"],
        "click_delay": 0.7,        # 每次点击后等多久（秒）
        "ui_delay": 1.2,           # 界面切换后等多久
        "menu_key": "TAB",         # 打开/关闭主菜单的键
    },
    "pollution": {
        "low": 200,                # 低于这个数就去腐蚀装备
        "return": 400,             # 高于这个数就回瘟疫挂机
        "read_every": 30.0,        # 多久开一次传送门读污染度（秒）
        "min_confidence": 0.45,    # 数字识别最低置信度
    },
    # 界面布局：坐标都是相对客户区宽/高的比例，自动适配窗口大小
    "ui": {
        # 底部一排八角按钮（主菜单，贴着右下角）
        "menu_button_y": 0.717,         # 按钮排垂直中心（比例）
        "btn_portal_x": 0.620,          # 传送门按钮中心 x 比例
        "btn_cube_x": 0.563,            # 魔方按钮中心 x 比例
        # 魔方弹窗左侧竖排菜单里的「腐蚀」行（旧版界面兜底用）
        "corrupt_row_x": 0.24,
        "corrupt_row_y": 0.35,
        # 模板文件名（assets/templates/ 下），用于识别当前在哪个界面
        "tpl_portal_title": "portal_title.png",
        "tpl_cube_title": "cube_title.png",
        "tpl_corrupt_row": "cube_corrupt_row.png",
    },
    # 刷装备关卡：4 个难度 × 3 个章节 × 每章 10 关
    "farm": {
        "difficulty": "普通",       # 普通 / 噩梦 / 地狱 / 折磨
        "chapter": 1,               # 1~3
        "stage": 1,                 # 1~10
        "wait": 120,                # 进刷装备关卡后挂多久再腐蚀一次、看污染度（秒）
    },
    # 瘟疫关卡：只有 噩梦 / 地狱 / 折磨 三个难度，数值是「瘟疫强度」
    "plague": {
        "difficulty": "折磨",       # 噩梦 / 地狱 / 折磨
        "strength": 2,              # 瘟疫强度（1 起，箭头加减）
    },
    # 自动开宝箱：战斗中队伍上方会掉宝箱，浅色边框（白箱、蓝箱都算）
    "chest": {
        "enabled": True,
        "check_every": 1.2,         # 多久扫一次（秒）
        "min_w": 45,                # 宝箱外框宽度范围（像素）
        "max_w": 130,
    },
    "corrupt": {
        # 自动腐蚀装备：和自动开宝箱一样是个开关，到点去魔方一直腐蚀到
        # 没有勾选稀有度的装备为止，然后再关面板
        "enabled": True,
        "every_minutes": 3,        # 每隔多少分钟腐蚀一次
        # 只腐蚀勾选的稀有度；其余的在九宫格里右键退回背包
        "rarities": ["灰", "绿"],
        "mode": "click",           # click 或 drag（腐蚀是点进去还是拖进去）
    },
    "fallback": {
        "chapter": "第2章",
        "stage": "2-4",
        "retry_every": 600,        # 退守后每隔多久试一次腐蚀（秒）
    },
    "safety": {
        "max_hours": 8.0,
    },
    "hotkeys": {
        "pause": "F10",
        "stop": "F9",
    },
    "window": {
        "width": 420,
        "height": 840,
        "opacity": 1.0,           # 1.0 = 完全不透明，小于 1 的整数会让背景透出桌面
        "theme": "light",          # light / dark
        "topmost": False,          # 启动时是否置顶（界面上有「置顶」按钮）
        "x": None,                 # 记住上次的位置，None 表示用默认位置
        "y": None,
    },
}


def _deep_merge(base, over):
    out = copy.deepcopy(base)
    for k, v in (over or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = v
    return out


def load(path=None):
    path = path or CONFIG_PATH
    if not os.path.exists(path):
        return copy.deepcopy(DEFAULT)
    try:
        with open(path, "r", encoding="utf-8") as f:
            user = json.load(f)
        return _deep_merge(DEFAULT, user)
    except Exception:
        return copy.deepcopy(DEFAULT)


def save(cfg, path=None):
    path = path or CONFIG_PATH
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)
