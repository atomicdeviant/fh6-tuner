"""Paths and child processes shared by source and standalone Windows builds."""
from contextlib import contextmanager
import ctypes
import os
from pathlib import Path
import sys
import threading

RESOURCE_ROOT = Path(__file__).resolve().parent.parent
_external_lock = threading.RLock()


def frozen():
    return bool(getattr(sys, 'frozen', False))


def invite_beta():
    return frozen()


def default_data_dir(root=RESOURCE_ROOT):
    if invite_beta():
        return Path(os.environ.get('LOCALAPPDATA') or Path.home() / 'AppData/Local') / 'APEX Invite Beta'
    return Path(root) / 'runtime/tuning-companion'


def child_command(role, root=RESOURCE_ROOT):
    if role not in ('server', 'studio-worker'):
        raise ValueError('Unknown APEX process role')
    if frozen():
        if role != 'server':
            raise ValueError('Live Studio is unavailable in the APEX invite beta.')
        return [sys.executable, '--apex-' + role]
    if role == 'server':
        return [sys.executable, '-m', 'tuning_companion.server']
    return [sys.executable, str(Path(root) / 'src/apex_studio_worker.py')]


def child_environment():
    env = {**os.environ, 'PYTHONDONTWRITEBYTECODE': '1'}
    if frozen():
        # This helper must outlive the short-lived desktop launcher.
        env['PYINSTALLER_RESET_ENVIRONMENT'] = '1'
    return env


@contextmanager
def external_program():
    """Let browsers and Windows PowerShell load their own system DLLs."""
    if not frozen() or os.name != 'nt':
        yield
        return
    with _external_lock:
        kernel = ctypes.WinDLL('kernel32', use_last_error=True)
        kernel.GetDllDirectoryW.argtypes = (ctypes.c_uint32, ctypes.c_wchar_p)
        kernel.GetDllDirectoryW.restype = ctypes.c_uint32
        kernel.SetDllDirectoryW.argtypes = (ctypes.c_wchar_p,)
        kernel.SetDllDirectoryW.restype = ctypes.c_int
        previous = ctypes.create_unicode_buffer(32768)
        kernel.GetDllDirectoryW(len(previous), previous)
        if not kernel.SetDllDirectoryW(None):
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            yield
        finally:
            kernel.SetDllDirectoryW(previous.value or None)
