"""Platform paths shared by the GUI and bundled macOS runtime."""
import os
import subprocess
import sys
from pathlib import Path

MAC = sys.platform == "darwin"


def data_directory(root):
    if MAC:
        return Path.home() / "Library/Application Support/Transcriptor"
    return Path(os.environ.get("LOCALAPPDATA", str(root))) / "TranscriptionStudio"


def executable(root, folder, name):
    matches = sorted((Path(root) / folder).rglob(name + (".exe" if os.name == "nt" else "")))
    if not matches:
        raise FileNotFoundError(f"Не найден {name} в комплекте приложения ({folder}).")
    return matches[0]


def python_executable(runtime):
    return Path(runtime) / ("bin/python3" if MAC else "python.exe")


def sound_settings():
    if MAC:
        subprocess.Popen(["open", "x-apple.systempreferences:com.apple.preference.sound"])
    else:
        os.startfile("ms-settings:sound")


def lock_data_directory(data):
    """Hold an OS lock for the lifetime of the desktop process."""
    data.mkdir(parents=True, exist_ok=True)
    handle = (data / "instance.lock").open("a+b")
    try:
        if os.name == "nt":
            import msvcrt
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError as exc:
        handle.close()
        raise OSError("Папка данных занята другим экземпляром Транскрибатора.") from exc
    return handle
