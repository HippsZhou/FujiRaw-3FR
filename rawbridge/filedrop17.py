"""Explorer file drops for RAW Bridge's own Windows client area."""
import ctypes as c
from ctypes import wintypes as w
import queue


WM_DROPFILES = 0x0233
WM_NCDESTROY = 0x0082
UINT_PTR = c.c_size_t
SUBCLASS_PROC = c.WINFUNCTYPE(c.c_ssize_t, w.HWND, w.UINT, w.WPARAM,
                              w.LPARAM, UINT_PTR, UINT_PTR)
shell = c.WinDLL("shell32", use_last_error=True)
common = c.WinDLL("comctl32", use_last_error=True)
shell.DragAcceptFiles.argtypes = [w.HWND, w.BOOL]
shell.DragAcceptFiles.restype = None
shell.DragQueryFileW.argtypes = [w.HANDLE, w.UINT, w.LPWSTR, w.UINT]
shell.DragQueryFileW.restype = w.UINT
shell.DragFinish.argtypes = [w.HANDLE]
shell.DragFinish.restype = None
common.SetWindowSubclass.argtypes = [w.HWND, SUBCLASS_PROC, UINT_PTR, UINT_PTR]
common.SetWindowSubclass.restype = w.BOOL
common.RemoveWindowSubclass.argtypes = [w.HWND, SUBCLASS_PROC, UINT_PTR]
common.RemoveWindowSubclass.restype = w.BOOL
common.DefSubclassProc.argtypes = [w.HWND, w.UINT, w.WPARAM, w.LPARAM]
common.DefSubclassProc.restype = c.c_ssize_t


def read_drop(handle):
    paths = []
    for index in range(shell.DragQueryFileW(handle, 0xffffffff, None, 0)):
        length = shell.DragQueryFileW(handle, index, None, 0)
        if length:
            buf = c.create_unicode_buffer(length + 1)
            if shell.DragQueryFileW(handle, index, buf, len(buf)):
                paths.append(buf.value)
    return tuple(paths)


class FileDrop:
    def __init__(self, root, on_files):
        self.root = root
        self.on_files = on_files
        self.pending = queue.SimpleQueue()
        self.enabled = False
        self.proc = SUBCLASS_PROC(self._receive)
        # Tk creates its outer Windows frame at layout time. Register the
        # client and wrapper so Explorer also accepts drops over child controls.
        root.update_idletasks()
        handles = {root.winfo_id(), int(root.wm_frame(), 0)}
        self.targets = {hwnd for hwnd in handles if hwnd and
                        common.SetWindowSubclass(hwnd, self.proc, id(self), 0)}
        if not self.targets:
            raise OSError("无法初始化文件拖放")
        self.enable(True)
        self.timer = root.after(80, self._dispatch)

    def enable(self, value):
        self.enabled = value
        for hwnd in self.targets:
            shell.DragAcceptFiles(hwnd, value)

    def _receive(self, hwnd, msg, wp, lp, key, data):
        # Never enter Tk or open files inside the native message handler.
        if msg == WM_DROPFILES:
            try:
                if self.enabled:
                    self.pending.put(read_drop(wp))
            finally:
                shell.DragFinish(wp)
            return 0
        if msg == WM_NCDESTROY:
            common.RemoveWindowSubclass(hwnd, self.proc, key)
            self.targets.discard(hwnd)
        return common.DefSubclassProc(hwnd, msg, wp, lp)

    def _dispatch(self):
        self.timer = self.root.after(80, self._dispatch)
        while not self.pending.empty():
            paths = self.pending.get_nowait()
            if self.enabled:
                self.on_files(paths)

    def close(self):
        self.root.after_cancel(self.timer)
        self.enable(False)
        for hwnd in self.targets:
            common.RemoveWindowSubclass(hwnd, self.proc, id(self))
        self.targets.clear()
