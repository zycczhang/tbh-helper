# -*- coding: utf-8 -*-
"""
hotkeys.py —— 全局热键

不用 RegisterHotKey，因为游戏占着焦点时系统全局热键经常被吞。
这里挂 WH_KEYBOARD_LL 低层键盘钩子，挂在系统消息链最前面，
前台是游戏也照样能收到。

钩子必须跑在一个有消息循环的线程里，所以这里自己开一个线程：
    hook = KeyboardHook({"F10": "pause", "F9": "stop"}, on_key)
    hook.start()      # 之后按下 F10 就会调 on_key("pause")
    hook.stop()
"""

import ctypes
import threading
import time
from ctypes import wintypes as wt

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

WH_KEYBOARD_LL = 13
WM_KEYDOWN = 0x0100
WM_SYSKEYDOWN = 0x0104
WM_QUIT = 0x0012
PM_REMOVE = 0x0001


class KBDLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [("vkCode", wt.DWORD),
                ("scanCode", wt.DWORD),
                ("flags", wt.DWORD),
                ("time", wt.DWORD),
                ("dwExtraInfo", ctypes.c_void_p)]


HOOKPROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, ctypes.c_int, wt.WPARAM, wt.LPARAM)

user32.SetWindowsHookExW.restype = ctypes.c_void_p
user32.SetWindowsHookExW.argtypes = [ctypes.c_int, HOOKPROC, ctypes.c_void_p, wt.DWORD]
user32.CallNextHookEx.restype = ctypes.c_ssize_t
user32.CallNextHookEx.argtypes = [ctypes.c_void_p, ctypes.c_int, wt.WPARAM, wt.LPARAM]
user32.UnhookWindowsHookEx.argtypes = [ctypes.c_void_p]


def vk_of(name):
    """把 'F9' / 'F10' 之类转成虚拟键码。只支持 F1~F12 和几个常用键。"""
    name = (name or "").strip().upper()
    if name.startswith("F") and name[1:].isdigit():
        n = int(name[1:])
        if 1 <= n <= 12:
            return 0x70 + n - 1
    special = {
        "ESC": 0x1B, "ESCAPE": 0x1B, "SPACE": 0x20,
        "TAB": 0x09, "PAUSE": 0x13, "INSERT": 0x2D, "DELETE": 0x2E,
        "HOME": 0x24, "END": 0x23,
    }
    return special.get(name)


class KeyboardHook(threading.Thread):
    def __init__(self, mapping, on_key, on_error=None):
        super().__init__(daemon=True)
        self.mapping = {}                     # vk(int) -> 语义名
        for k, action in (mapping or {}).items():
            vk = vk_of(k)
            if vk:
                self.mapping[vk] = action
        self.on_key = on_key
        self.on_error = on_error
        self._hook = None
        self._thread_id = None
        self._proc = HOOKPROC(self._handler)   # 必须留引用，否则被 GC 掉就崩
        self._ready = threading.Event()

    def _handler(self, n_code, w_param, l_param):
        try:
            if n_code >= 0 and w_param in (WM_KEYDOWN, WM_SYSKEYDOWN):
                info = ctypes.cast(l_param, ctypes.POINTER(KBDLLHOOKSTRUCT)).contents
                action = self.mapping.get(int(info.vkCode))
                if action:
                    try:
                        self.on_key(action)
                    except Exception as e:
                        if self.on_error:
                            self.on_error(e)
        except Exception:
            pass
        return user32.CallNextHookEx(None, n_code, w_param, l_param)

    def run(self):
        self._thread_id = kernel32.GetCurrentThreadId()
        self._hook = user32.SetWindowsHookExW(WH_KEYBOARD_LL, self._proc, None, 0)
        if not self._hook:
            if self.on_error:
                self.on_error(RuntimeError("装不上键盘钩子，热键不可用"))
            self._ready.set()
            return

        self._ready.set()
        msg = wt.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))

        if self._hook:
            user32.UnhookWindowsHookEx(self._hook)
            self._hook = None

    def wait_ready(self, timeout=2.0):
        self._ready.wait(timeout)
        return bool(self._hook)

    def stop(self):
        if self._thread_id:
            user32.PostThreadMessageW(self._thread_id, WM_QUIT, 0, 0)
        self.join(timeout=1.0)
        # 消息循环万一没退，直接摘钩子，别留着
        if self._hook:
            try:
                user32.UnhookWindowsHookEx(self._hook)
            except Exception:
                pass
            self._hook = None
