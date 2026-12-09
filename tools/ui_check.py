# -*- coding: utf-8 -*-
"""开发辅助：不靠肉眼，逐项检查新界面的控件是否真的在改配置。

用法（在项目根目录）：
    .venv\\Scripts\\python.exe tools\\ui_check.py

用临时配置文件跑，不会动你的 config.json。
"""
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.chdir(ROOT)

import winapi  # noqa: E402

winapi.dpi_aware()

import config as cfgmod  # noqa: E402
import tbh_helper  # noqa: E402

tmp = os.path.join(tempfile.gettempdir(), "tbh_ui_check_config.json")
if os.path.exists(tmp):
    os.remove(tmp)
cfgmod.CONFIG_PATH = tmp

fails = []


def check(name, ok, detail=""):
    print(("PASS " if ok else "FAIL ") + name + ("  " + detail if detail else ""))
    if not ok:
        fails.append(name)


import time  # noqa: E402

app = tbh_helper.App()
app._move_to(80, 40)
for _ in range(10):
    app.update()
    time.sleep(0.04)

# 1. 窗口尺寸与无边框
check("窗口 420x840", (app.winfo_width(), app.winfo_height()) == (420, 840),
      "%dx%d" % (app.winfo_width(), app.winfo_height()))
check("无系统标题栏", bool(app.overrideredirect()))

# 2. 顶栏可拖动（CTk 的 bind 挂在内部 canvas 上）
check("顶栏绑定了拖动",
      bool(app.header._canvas.bind("<ButtonPress-1>")),
      str(app.header._canvas.bind("<ButtonPress-1>"))[:40])


class FakeEvent:
    def __init__(self, widget, x, y):
        self.widget = widget
        self.x_root = x
        self.y_root = y


x0, y0 = app.winfo_x(), app.winfo_y()
app._drag_press(FakeEvent(app.header._canvas, x0 + 50, y0 + 10))
app._drag_move(FakeEvent(app.header._canvas, x0 + 70, y0 + 30))
app._drag_release()
app.update()
check("拖动标题栏移动窗口",
      (app.winfo_x(), app.winfo_y()) != (x0, y0),
      "%s -> %s" % ((x0, y0), (app.winfo_x(), app.winfo_y())))

# 从按钮上按下不应该拖动
app._drag_off = None
inner = app.btn_pin._text_label
app._drag_press(FakeEvent(inner, 0, 0))
check("按钮上按下不拖动", app._drag_off is None)
app._drag_off = None
app._move_to(80, 40)
app.update()

# 3. 章节分段：切换后关卡列表只剩本章
app.chap_seg.select("2 章", fire=True)
check("章节切到 2", app.cfg["farm"]["chapter"] == 2, str(app.cfg["farm"]["chapter"]))
stages = app.stage_menu.cget("values")
check("关卡列表是 2 章 10 关", stages == tbh_helper.stage_values(2), str(stages[:3]))
check("关卡回到 2-1", app.cfg["farm"]["stage"] == 1, str(app.cfg["farm"]["stage"]))

# 4. 难度 / 瘟疫分段
app.farm_seg.select("地狱", fire=True)
check("刷装备难度", app.cfg["farm"]["difficulty"] == "地狱")
app.plague_seg.select("地狱", fire=True)
check("瘟疫难度", app.cfg["plague"]["difficulty"] == "地狱")

# 5. 稀有度胶囊
app._toggle_chip("蓝")
check("勾上蓝", "蓝" in app.cfg["corrupt"]["rarities"], str(app.cfg["corrupt"]["rarities"]))
app._toggle_chip("蓝")
check("再点取消蓝", "蓝" not in app.cfg["corrupt"]["rarities"])

# 6. 宝箱开关
before = bool(app.cfg["chest"]["enabled"])
app.sw._click()
check("宝箱开关取反", bool(app.cfg["chest"]["enabled"]) != before,
      str(app.cfg["chest"]["enabled"]))

# 7. 数值步进
low0 = app.cfg["pollution"]["low"]
app.low_field.bump(1)
check("阈值 +10", app.cfg["pollution"]["low"] == low0 + 10, str(app.cfg["pollution"]["low"]))
app.low_field.set(320)
app.low_field._commit()
check("阈值手改 320", app.cfg["pollution"]["low"] == 320, str(app.cfg["pollution"]["low"]))

# 8. 污染度进度条
ret = int(app.cfg["pollution"]["return"])
app._set_pollution(231)
check("进度条比例", abs(app.pbar.get() - 231 / ret) < 0.01,
      "%.3f vs %.3f" % (app.pbar.get(), 231 / ret))
check("低于阈值提示", app.spill_lbl.cget("text") == "需要腐蚀",
      app.spill_lbl.cget("text"))
app._set_pollution(ret + 5)
check("够返场提示", app.spill_lbl.cget("text") == "已够返场",
      app.spill_lbl.cget("text"))

# 9. 配置真的落盘
app._save()
import json
saved = json.load(open(tmp, encoding="utf-8"))
check("配置已保存", saved["farm"]["chapter"] == 2 and saved["window"]["theme"] in ("light", "dark"))

# 10. 没引擎时停止不报错
app.stop_run()
check("停止后回到空闲", app.mode_lbl.cget("text") == "空闲", app.mode_lbl.cget("text"))

# 11. 所有控件都在窗口内
bad = []


def walk(w):
    for c in w.winfo_children():
        if c.winfo_ismapped():
            x, y = c.winfo_rootx() - app.winfo_rootx(), c.winfo_rooty() - app.winfo_rooty()
            if x < -1 or y < -1 or x + c.winfo_width() > 421 or y + c.winfo_height() > 841:
                bad.append((c.__class__.__name__, x, y, c.winfo_width(), c.winfo_height()))
        walk(c)


walk(app)
check("控件没有溢出窗口", not bad, str(bad[:3]))

app.on_close()
print()
print("FAILED:", fails if fails else "none")
sys.exit(1 if fails else 0)
