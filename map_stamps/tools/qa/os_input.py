"""OS-level input for the isolated QA game window only (Windows Python, ctypes SendInput; no compiled helpers).
Keys are sent only after the window of the given PID is in the foreground. Never point it at a real profile session.

usage: os_input.py <pid> dragalt <x> <y> <tx> <ty>    left-drag a native line and press/release Alt mid-drag
       os_input.py <pid> stamp <x> <y> <tx> <ty>      Alt down at canvas (x,y), move to (tx,ty), Alt up
       os_input.py <pid> alttab <x> <y> <tx> <ty>     Alt down, move, Tab while Alt held, Alt up (window loses focus)
       os_input.py <pid> focus
Canvas coordinates are the game's 1920x1080 base; converted with the window's client size.
"""
import ctypes
import ctypes.wintypes as wt
import sys
import time

user32 = ctypes.WinDLL("user32", use_last_error=True)
ULONG_PTR = ctypes.c_size_t


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", wt.WORD), ("wScan", wt.WORD), ("dwFlags", wt.DWORD), ("time", wt.DWORD), ("dwExtraInfo", ULONG_PTR)]


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", wt.LONG), ("dy", wt.LONG), ("mouseData", wt.DWORD), ("dwFlags", wt.DWORD), ("time", wt.DWORD), ("dwExtraInfo", ULONG_PTR)]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [("uMsg", wt.DWORD), ("wParamL", wt.WORD), ("wParamH", wt.WORD)]


class _U(ctypes.Union):
    _fields_ = [("ki", KEYBDINPUT), ("mi", MOUSEINPUT), ("hi", HARDWAREINPUT)]


class INPUT(ctypes.Structure):
    _anonymous_ = ("u",)
    _fields_ = [("type", wt.DWORD), ("u", _U)]


VK_LMENU, VK_TAB = 0xA4, 0x09
KEYEVENTF_KEYUP = 0x2
MOUSEEVENTF_MOVE = 0x1


def key(vk, up=False):
    scan = user32.MapVirtualKeyW(vk, 0)
    inp = INPUT(type=1, ki=KEYBDINPUT(wVk=vk, wScan=scan, dwFlags=KEYEVENTF_KEYUP if up else 0))
    if user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT)) != 1:
        raise OSError(ctypes.get_last_error())


def mouse(flags):
    inp = INPUT(type=0, mi=MOUSEINPUT(dwFlags=flags))
    if user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT)) != 1:
        raise OSError(ctypes.get_last_error())


def window_for(pid):
    found = []
    proc = ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)

    def callback(hwnd, _):
        owner = wt.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))
        if owner.value == pid and user32.IsWindowVisible(hwnd):
            found.append(hwnd)
        return True
    user32.EnumWindows(proc(callback), 0)
    if not found:
        raise SystemExit("no visible window for pid")
    return found[0]


def client_rect(hwnd):
    rect = wt.RECT()
    user32.GetClientRect(hwnd, ctypes.byref(rect))
    origin = wt.POINT(0, 0)
    user32.ClientToScreen(hwnd, ctypes.byref(origin))
    return origin.x, origin.y, rect.right, rect.bottom


def to_screen(hwnd, x, y):
    ox, oy, w, h = client_rect(hwnd)
    return int(ox + x * w / 1920.0), int(oy + y * h / 1080.0)


def focus(hwnd):
    """Bring the QA game window to the front (attach to the foreground thread's input queue)."""
    kernel32 = ctypes.WinDLL("kernel32")
    user32.ShowWindow(hwnd, 9)  # SW_RESTORE
    current = kernel32.GetCurrentThreadId()
    foreground = user32.GetWindowThreadProcessId(user32.GetForegroundWindow(), None)
    attached = foreground and foreground != current and user32.AttachThreadInput(current, foreground, True)
    user32.BringWindowToTop(hwnd)
    user32.SetForegroundWindow(hwnd)
    if attached:
        user32.AttachThreadInput(current, foreground, False)
    time.sleep(0.4)
    return user32.GetForegroundWindow() == hwnd


def glide(hwnd, a, b, steps=16, delay=0.016):
    ax, ay = to_screen(hwnd, *a)
    bx, by = to_screen(hwnd, *b)
    for i in range(1, steps + 1):
        user32.SetCursorPos(int(ax + (bx - ax) * i / steps), int(ay + (by - ay) * i / steps))
        time.sleep(delay)


def main():
    pid, mode = int(sys.argv[1]), sys.argv[2]
    hwnd = window_for(pid)
    focused = focus(hwnd)
    print("foreground:", focused)
    if mode == "focus" or not focused:
        return
    x, y, tx, ty = map(float, sys.argv[3:7])
    sx, sy = to_screen(hwnd, x, y)
    user32.SetCursorPos(sx, sy)
    time.sleep(0.25)
    if mode == "dragalt":  # native line in progress, then Alt: must not open the wheel
        mouse(0x2)
        glide(hwnd, (x, y), ((x + tx) / 2, (y + ty) / 2), steps=8)
        key(VK_LMENU)
        glide(hwnd, ((x + tx) / 2, (y + ty) / 2), (tx, ty), steps=8)
        key(VK_LMENU, up=True)
        time.sleep(0.2)
        mouse(0x4)
        time.sleep(0.5)
        return
    key(VK_LMENU)
    time.sleep(0.15)
    glide(hwnd, (x, y), (tx, ty))
    time.sleep(0.35)
    if mode == "alttab":
        key(VK_TAB)
        time.sleep(0.05)
        key(VK_TAB, up=True)
        time.sleep(0.4)
    key(VK_LMENU, up=True)
    time.sleep(0.5)
    print("foreground after:", user32.GetForegroundWindow() == hwnd)
    if mode == "alttab":
        print("refocus:", focus(hwnd))


if __name__ == "__main__":
    main()
