"""Small native adapter for the user-operated FH6 tuning hotkeys.

No hooks, process memory access, injected libraries or background game input.
"""
from __future__ import annotations

import ctypes as C
from ctypes import wintypes as W
import os
from pathlib import Path
import struct
import threading
import time
import zlib


class ControlError(RuntimeError):
    pass


class FocusLost(ControlError):
    """No input was sent because FH6 is no longer the visible target."""
    pass


class ModifierHeld(ControlError):
    """No input was sent because a keyboard modifier is still pressed."""
    pass


class RecheckAfterPause(ControlError):
    """An interrupted burst must be read back before any more slider input."""
    pass


class KEYBDINPUT(C.Structure):
    _fields_ = [("wVk", W.WORD), ("wScan", W.WORD), ("dwFlags", W.DWORD),
                ("time", W.DWORD), ("dwExtraInfo", C.c_size_t)]


class MOUSEINPUT(C.Structure):
    _fields_ = [("dx", W.LONG), ("dy", W.LONG), ("mouseData", W.DWORD),
                ("dwFlags", W.DWORD), ("time", W.DWORD), ("dwExtraInfo", C.c_size_t)]


class INPUTUNION(C.Union):
    _fields_ = [("ki", KEYBDINPUT), ("mi", MOUSEINPUT)]


class INPUT(C.Structure):
    _anonymous_ = ("u",)
    _fields_ = [("type", W.DWORD), ("u", INPUTUNION)]


class BITMAPINFOHEADER(C.Structure):
    _fields_ = [("biSize", W.DWORD), ("biWidth", W.LONG), ("biHeight", W.LONG),
                ("biPlanes", W.WORD), ("biBitCount", W.WORD), ("biCompression", W.DWORD),
                ("biSizeImage", W.DWORD), ("biXPelsPerMeter", W.LONG),
                ("biYPelsPerMeter", W.LONG), ("biClrUsed", W.DWORD), ("biClrImportant", W.DWORD)]


def png_bytes(width, height, bgra):
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    rgb = bytearray(width * height * 3)
    rgb[0::3], rgb[1::3], rgb[2::3] = bgra[2::4], bgra[1::4], bgra[0::4]
    stride = width * 3
    rows = b"".join(b"\0" + rgb[y * stride:(y + 1) * stride] for y in range(height))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(rows, 3)) + chunk(b"IEND", b""))


class WindowsGame:
    def __init__(self):
        if os.name != "nt":
            raise ControlError("Screenshot hotkeys require Windows 10 or 11.")
        self.user = C.WinDLL("user32", use_last_error=True)
        self.kernel = C.WinDLL("kernel32", use_last_error=True)
        self.gdi = C.WinDLL("gdi32", use_last_error=True)
        # Pointer declarations are essential on 64-bit Windows.
        signatures = [
            (self.user, "GetForegroundWindow", [], W.HWND),
            (self.user, "GetWindowThreadProcessId", [W.HWND, C.POINTER(W.DWORD)], W.DWORD),
            (self.user, "GetClientRect", [W.HWND, C.POINTER(W.RECT)], W.BOOL),
            (self.user, "ClientToScreen", [W.HWND, C.POINTER(W.POINT)], W.BOOL),
            (self.user, "IsIconic", [W.HWND], W.BOOL),
            (self.user, "GetDC", [W.HWND], W.HDC),
            (self.user, "ReleaseDC", [W.HWND, W.HDC], C.c_int),
            (self.user, "SendInput", [W.UINT, C.POINTER(INPUT), C.c_int], W.UINT),
            (self.user, "GetAsyncKeyState", [C.c_int], C.c_short),
            (self.user, "SetThreadDpiAwarenessContext", [C.c_void_p], C.c_void_p),
            (self.kernel, "OpenProcess", [W.DWORD, W.BOOL, W.DWORD], W.HANDLE),
            (self.kernel, "QueryFullProcessImageNameW", [W.HANDLE, W.DWORD, W.LPWSTR, C.POINTER(W.DWORD)], W.BOOL),
            (self.kernel, "CloseHandle", [W.HANDLE], W.BOOL),
            (self.gdi, "CreateCompatibleDC", [W.HDC], W.HDC),
            (self.gdi, "CreateCompatibleBitmap", [W.HDC, C.c_int, C.c_int], W.HBITMAP),
            (self.gdi, "SelectObject", [W.HDC, W.HANDLE], W.HANDLE),
            (self.gdi, "DeleteObject", [W.HANDLE], W.BOOL),
            (self.gdi, "DeleteDC", [W.HDC], W.BOOL),
            (self.gdi, "BitBlt", [W.HDC, C.c_int, C.c_int, C.c_int, C.c_int, W.HDC, C.c_int, C.c_int, W.DWORD], W.BOOL),
            (self.gdi, "GetDIBits", [W.HDC, W.HBITMAP, W.UINT, W.UINT, C.c_void_p, C.c_void_p, W.UINT], C.c_int),
        ]
        for dll, name, args, result in signatures:
            fn = getattr(dll, name)
            fn.argtypes, fn.restype = args, result

    def foreground(self):
        self.user.SetThreadDpiAwarenessContext(C.c_void_p(-4))
        hwnd = self.user.GetForegroundWindow()
        pid = W.DWORD()
        self.user.GetWindowThreadProcessId(hwnd, C.byref(pid))
        handle = self.kernel.OpenProcess(0x1000, False, pid.value)
        if not handle:
            raise FocusLost("Bring Forza Horizon 6 to the foreground before using a hotkey.")
        try:
            name, size = C.create_unicode_buffer(32768), W.DWORD(32768)
            if not self.kernel.QueryFullProcessImageNameW(handle, 0, name, C.byref(size)):
                raise ControlError("Could not identify the foreground game.")
            if Path(name.value).name.lower() != "forzahorizon6.exe":
                raise FocusLost("FH6 must be in the foreground. Open Tune Car, then use the hotkey.")
        finally:
            self.kernel.CloseHandle(handle)
        rect, point = W.RECT(), W.POINT(0, 0)
        if (self.user.IsIconic(hwnd) or not self.user.GetClientRect(hwnd, C.byref(rect))
                or not self.user.ClientToScreen(hwnd, C.byref(point))):
            raise FocusLost("The FH6 window is not visible.")
        width, height = rect.right, rect.bottom
        if not (640 <= width <= 8192 and 400 <= height <= 4320):
            raise ControlError("Unsupported game window size. Use a normal window or borderless mode.")
        return {"hwnd": hwnd, "pid": pid.value, "x": point.x, "y": point.y, "width": width, "height": height}

    def guard(self, expected):
        if self.foreground() != expected:
            raise FocusLost("Game focus or window position changed.")

    def capture(self, path, expected=None):
        window = self.foreground()
        if expected is not None and expected != window:
            raise FocusLost("Game window changed.")
        width, height = window["width"], window["height"]
        screen = self.user.GetDC(None)
        memory = self.gdi.CreateCompatibleDC(screen)
        bitmap = self.gdi.CreateCompatibleBitmap(screen, width, height)
        if not screen or not memory or not bitmap:
            if bitmap: self.gdi.DeleteObject(bitmap)
            if memory: self.gdi.DeleteDC(memory)
            if screen: self.user.ReleaseDC(None, screen)
            raise ControlError("Windows could not allocate a screenshot.")
        previous = self.gdi.SelectObject(memory, bitmap)
        try:
            if not self.gdi.BitBlt(memory, 0, 0, width, height, screen, window["x"], window["y"], 0x40CC0020):
                raise ControlError("Screenshot capture failed. Try borderless window mode.")
            self.gdi.SelectObject(memory, previous)
            header = BITMAPINFOHEADER(C.sizeof(BITMAPINFOHEADER), width, -height, 1, 32, 0, 0, 0, 0, 0, 0)
            pixels = C.create_string_buffer(width * height * 4)
            if self.gdi.GetDIBits(screen, bitmap, 0, height, pixels, C.byref(header), 0) != height:
                raise ControlError("Windows could not read the screenshot.")
            self.guard(window)
            self.pixels = pixels.raw
            self.size = (width, height)
            self.layout = None
            Path(path).write_bytes(png_bytes(width, height, pixels.raw))
            return window
        finally:
            self.gdi.SelectObject(memory, previous)
            self.gdi.DeleteObject(bitmap)
            self.gdi.DeleteDC(memory)
            self.user.ReleaseDC(None, screen)

    def set_layout(self, layout):
        self.layout = layout

    def row_appearance(self, y):
        """Classify empty space between the row label and its slider."""
        width, height = self.size
        colors = []
        table = (getattr(self,'layout',None) or {}).get('regions',{}).get('table')
        samples = [table[0]+(table[1]-table[0])*f for f in (.43,.47,.51)] if table else (.47,.49,.51)
        for fraction in samples:
            offset = (min(height - 1, max(0, int(y))) * width + int(width * fraction)) * 4
            colors.append(self.pixels[offset:offset + 3])
        if sum(all(channel < 35 for channel in pixel) for pixel in colors) >= 2:
            return "selected"
        if sum(all(channel > 210 for channel in pixel) for pixel in colors) >= 2:
            return "available"
        return "unknown"

    def row_locked(self, y):
        from .setting_locks import padlock_at
        bounds = (getattr(self,'layout',None) or {}).get('regions',{}).get('locks')
        return padlock_at(self.pixels, *self.size, y, bounds=bounds)

    def wait_modifiers(self, stop):
        deadline = time.monotonic() + 4
        while any(self.user.GetAsyncKeyState(key) & 0x8000 for key in (0x10, 0x11, 0x12, 0x5B, 0x5C)):
            if stop.wait(.03):
                raise ControlError("Stopped by you.")
            if time.monotonic() > deadline:
                raise ModifierHeld("Release Shift, Ctrl, Alt and the Windows keys, then Continue.")

    def key(self, key, expected, stop):
        self.guard(expected)
        if stop.is_set():
            raise ControlError("Stopped by you. Some settings may already have changed.")
        if any(self.user.GetAsyncKeyState(k) & 0x8000 for k in (0x10, 0x11, 0x12, 0x5B, 0x5C)):
            raise ModifierHeld("Release Shift, Ctrl, Alt and the Windows keys, then Continue.")
        vk = {"left": 0x25, "right": 0x27, "up": 0x26, "down": 0x28,
              "page_up": 0x21, "page_down": 0x22, "enter": 0x0D, "escape": 0x1B, "toggle": 0x59}[key]
        scan = {"left": 0x4B, "right": 0x4D, "up": 0x48, "down": 0x50,
                "page_up": 0x49, "page_down": 0x51, "enter": 0x1C, "escape": 0x01, "toggle": 0x15}[key]
        flags = 0x0008 | (0 if key in ("enter", "escape", "toggle") else 0x0001)
        down = INPUT(type=1, ki=KEYBDINPUT(vk, scan, flags, 0, 0))
        up = INPUT(type=1, ki=KEYBDINPUT(vk, scan, flags | 0x0002, 0, 0))
        if self.user.SendInput(1, C.byref(down), C.sizeof(INPUT)) != 1:
            raise ControlError("Windows rejected the input. Run FH6 and APEX at the same permission level.")
        try:
            stop.wait(.035)
        finally:
            self.user.SendInput(1, C.byref(up), C.sizeof(INPUT))


class Hotkeys:
    def __init__(self, callback):
        self.callback = callback
        self.stop = threading.Event()
        self.ready = threading.Event()
        self.error = ""
        self.thread = None

    def start(self):
        if self.thread:
            return
        self.thread = threading.Thread(target=self._loop, daemon=True, name="apex-hotkeys")
        self.thread.start()
        self.ready.wait(2)

    def _loop(self):
        user = C.WinDLL("user32", use_last_error=True)
        registered = []
        try:
            for ident, vk in ((1, 0x77), (2, 0x78), (3, 0x79)):
                if not user.RegisterHotKey(None, ident, 0x4003, vk):
                    raise ControlError("Ctrl+Alt+F8/F9/F10 is already in use. Close the other hotkey app and restart APEX.")
                registered.append(ident)
            self.ready.set()
            message = W.MSG()
            while not self.stop.wait(.015):
                while user.PeekMessageW(C.byref(message), None, 0x312, 0x312, 1):
                    self.callback({1: "scan", 2: "apply", 3: "stop"}[message.wParam])
        except Exception as exc:
            self.error = str(exc)
            self.ready.set()
        finally:
            for ident in registered:
                user.UnregisterHotKey(None, ident)

    def close(self):
        self.stop.set()
        if self.thread:
            self.thread.join(2)
