"""Set UTF-8 for the bundled Windows Nemo CLI without changing its code."""
import ctypes
import sys
from ctypes import wintypes as W
from pathlib import Path
from xml.dom import minidom

kernel = ctypes.WinDLL("kernel32", use_last_error=True)
P = ctypes.c_void_p
RT_MANIFEST, EXE_MANIFEST = P(24), P(1)
asm3 = "urn:schemas-microsoft-com:asm.v3"
utf8_settings = "http://schemas.microsoft.com/SMI/2019/WindowsSettings"


def api(name, result, *args):
    func = getattr(kernel, name)
    func.restype, func.argtypes = result, args
    return func


load = api("LoadLibraryExW", W.HMODULE, W.LPCWSTR, W.HANDLE, W.DWORD)
find = api("FindResourceExW", W.HANDLE, W.HMODULE, P, P, W.WORD)
size = api("SizeofResource", W.DWORD, W.HMODULE, W.HANDLE)
load_resource = api("LoadResource", W.HANDLE, W.HMODULE, W.HANDLE)
lock = api("LockResource", P, W.HANDLE)
free = api("FreeLibrary", W.BOOL, W.HMODULE)
begin = api("BeginUpdateResourceW", W.HANDLE, W.LPCWSTR, W.BOOL)
update = api("UpdateResourceW", W.BOOL, W.HANDLE, P, P, W.WORD, P, W.DWORD)
end = api("EndUpdateResourceW", W.BOOL, W.HANDLE, W.BOOL)


def set_manifest(path):
    resource_languages = []
    callback = ctypes.WINFUNCTYPE(W.BOOL, W.HMODULE, P, P, W.WORD, W.LPARAM)

    @callback
    def collect(_module, _type, _name, language, _param):
        resource_languages.append(language)
        return True

    enumerate_languages = api("EnumResourceLanguagesW", W.BOOL, W.HMODULE, P, P, callback, W.LPARAM)
    module = load(str(path), None, 2)
    if not module:
        raise ctypes.WinError(ctypes.get_last_error())
    manifests = {}
    try:
        enumerate_languages(module, RT_MANIFEST, EXE_MANIFEST, collect, 0)
        for language in resource_languages:
            res = find(module, RT_MANIFEST, EXE_MANIFEST, language)
            manifests[language] = ctypes.string_at(lock(load_resource(module, res)), size(module, res))
    finally:
        free(module)
    if not manifests:
        manifests[0] = b'<assembly manifestVersion="1.0" xmlns="urn:schemas-microsoft-com:asm.v1"><assemblyIdentity name="NeMo.Speech.Windows" version="0.3.1.0" type="win32"/></assembly>'
    handle = begin(str(path), False)
    if not handle:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        for language, raw in manifests.items():
            doc = minidom.parseString(raw.rstrip(b"\x00"))
            app = next(iter(doc.getElementsByTagNameNS(asm3, "application")), None)
            if app is None:
                app = doc.createElementNS(asm3, "application")
                app.setAttribute("xmlns", asm3)
                doc.documentElement.appendChild(app)
            settings = next(iter(app.getElementsByTagNameNS(asm3, "windowsSettings")), None)
            if settings is None:
                qualified = f"{app.prefix}:windowsSettings" if app.prefix else "windowsSettings"
                settings = doc.createElementNS(asm3, qualified)
                app.appendChild(settings)
            node = next(iter(settings.getElementsByTagNameNS(utf8_settings, "activeCodePage")), None)
            if node is None:
                node = doc.createElementNS(utf8_settings, "activeCodePage")
                node.setAttribute("xmlns", utf8_settings)
                settings.appendChild(node)
            while node.firstChild:
                node.removeChild(node.firstChild)
            node.appendChild(doc.createTextNode("UTF-8"))
            blob = doc.toxml(encoding="UTF-8")
            buffer = ctypes.create_string_buffer(blob)
            if not update(handle, RT_MANIFEST, EXE_MANIFEST, language, buffer, len(blob)):
                raise ctypes.WinError(ctypes.get_last_error())
    except Exception:
        end(handle, True)
        raise
    if not end(handle, False):
        raise ctypes.WinError(ctypes.get_last_error())
    print("UTF-8 Win32 manifest set:", path)


if __name__ == "__main__":
    for argument in sys.argv[1:]:
        set_manifest(Path(argument).resolve())
