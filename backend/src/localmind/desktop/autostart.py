"""Start LocalMind when the user signs in to Windows (per-user Run entry; no admin rights)."""

import sys

_RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
_VALUE = "LocalMind"


def supported() -> bool:
    """Only the installed Windows app has an executable to register."""
    return sys.platform == "win32" and bool(getattr(sys, "frozen", False))


def enabled() -> bool:
    if sys.platform != "win32":
        return False
    if not supported():
        return False
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _RUN_KEY) as key:
            winreg.QueryValueEx(key, _VALUE)
    except OSError:
        return False
    return True


def set_enabled(enable: bool) -> None:
    if sys.platform != "win32" or not supported():
        raise RuntimeError("Starting with Windows is only available in the installed app")
    import winreg

    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
        if enable:
            # --background: start without opening the browser.
            winreg.SetValueEx(key, _VALUE, 0, winreg.REG_SZ, f'"{sys.executable}" --background')
        else:
            try:
                winreg.DeleteValue(key, _VALUE)
            except FileNotFoundError:
                pass
