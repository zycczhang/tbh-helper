# -*- coding: utf-8 -*-
"""config.py —— 配置读写。所有可调项都在这里，UI 只改内存里的这份。"""

import copy
import json
import os

CONFIG_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "config.json")

DEFAULT = {
    "app": {
        "name": "TBH小助手",
        "version": "0.1.0",
    },
    "game": {
        # 按顺序匹配窗口标题，命中即用
        "title_keywords": ["Task Bar Hero", "TBH", "塔斯克巴"],
        "click_delay": 0.7,        # 每次点击后等多久（秒）
        "ui_delay": 1.2,           # 界面切换后等多久
    },
    "pollution": {
        "low": 200,                # 低于这个数就补货
        "return": 400,             # 高于这个数就返场
        "region": None,            # [x0, y0, x1, y1] 只框住分子那个数字
        "read_every": 5.0,         # 多久读一次（秒）
        "min_confidence": 0.55,
    },
    "corrupt": {
        "rarities": ["灰", "白", "绿"],
        "level_cap": 20,
        "mode": "click",           # click 或 drag（腐蚀是点进去还是拖进去）
        "rounds": 1,               # 一次补货转几轮方块
    },
    "fallback": {
        "chapter": "第2章",
        "stage": "2-4",
        "retry_every": 600,        # 退守后每隔多久试一次腐蚀（秒）
    },
    "safety": {
        "dry_run": True,
        "max_hours": 8.0,
    },
    "hotkeys": {
        "pause": "F10",
        "stop": "F9",
    },
    # 标定结果：名字 -> {"x": 客户区x, "y": 客户区y, "tpl": "assets/templates/xxx.png"}
    "anchors": {},
    "window": {
        "width": 386,
        "height": 780,
        "topmost": True,           # 置顶，免得被游戏盖住
        "opacity": 0.96,
    },
}

# 需要标定的东西：key -> 给人看的说明
ANCHOR_PROMPTS = [
    ("cube_button", "方块按钮（能打开合成/腐蚀界面的那个）"),
    ("cube_tab_corrupt", "方块界面里的「腐蚀」页签"),
    ("cube_confirm", "腐蚀界面右下角那个确认按钮"),
    ("plague_enter", "「折磨瘟疫之地」的入口旗帜"),
    ("fallback_entry", "退守用的关卡节点（第X章某一关）"),
    ("chest_blue", "蓝色宝箱（战斗区里出现的那种，可选）"),
]

OPTIONAL_ANCHORS = {"chest_blue"}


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


def missing_anchors(cfg):
    """返回还没标定的必需项。"""
    got = cfg.get("anchors", {})
    out = []
    for key, _desc in ANCHOR_PROMPTS:
        if key in OPTIONAL_ANCHORS:
            continue
        if got.get(key, {}).get("x") is None:
            out.append(key)
    return out
