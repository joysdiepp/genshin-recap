"""Repackage the one-file Genshin Recap exe as a normal app folder.

The app's code and libraries are copied across unchanged. The libraries become ordinary files in
_internal/, so the app no longer unpacks itself into a temp folder each time it opens.
Usage (Windows, Python 3.12, pyinstaller==6.22.3):
    python build_folder_app.py "Genshin Recap v2.exe" OUT_DIR v2.2 [--test-update]
--test-update makes a copy that says it is v2.1 and accepts the update on its own. For tests only."""
import marshal
import os
import struct
import sys
import time
import zlib

COOKIE = struct.Struct("!8sIIII64s")
ENTRY = struct.Struct("!IIIIBc")
MAGIC = b"MEI\014\013\012\013\016"
NAME = "Genshin Recap"
# .NET refuses to load an app's own libraries when Windows marked them as downloaded, which it does to
# everything in an unzipped download. This is Microsoft's documented per-app setting for that.
CONFIG = """<?xml version="1.0" encoding="utf-8"?>
<configuration>
  <runtime>
    <loadFromRemoteSources enabled="true"/>
  </runtime>
</configuration>
"""


def read_package(data):
    end = data.rindex(MAGIC)
    _, plen, toc_off, toc_len, pyver, lib = COOKIE.unpack_from(data, end)
    start = end + COOKIE.size - plen
    toc, pos, entries = data[start + toc_off:start + toc_off + toc_len], 0, []
    while pos < len(toc):
        size, off, clen, ulen, comp, kind = ENTRY.unpack_from(toc, pos)
        name = toc[pos + ENTRY.size:pos + size]
        entries.append((name, data[start + off:start + off + clen], ulen, comp, kind))
        pos += size
    return data[:start], entries, pyver, lib


def for_update_test(raw, version):
    auto = compile("def _update_found(self, d):\n    self.update = d\n    self.install_update()\n", "t", "exec")
    auto = next(c for c in auto.co_consts if hasattr(c, "co_code"))

    def swap(co):
        return co.replace(co_consts=tuple(
            auto.replace(co_qualname=k.co_qualname) if getattr(k, "co_name", "") == "_update_found"
            else swap(k) if getattr(k, "co_name", "") == "App" else k for k in co.co_consts))
    co = marshal.loads(raw)
    assert co.co_consts.count(version) == 1
    co = swap(co)
    return marshal.dumps(co.replace(co_consts=tuple("v2.1" if k == version else k for k in co.co_consts)))


def main(src, out, version, *flags):
    from PyInstaller.utils.win32 import versioninfo as vi, winutils
    stub, entries, pyver, lib = read_package(open(src, "rb").read())
    app = os.path.realpath(os.path.join(out, NAME))
    internal = os.path.join(app, "_internal")
    os.makedirs(internal)
    body, table, files = bytearray(), bytearray(), 0
    for name, blob, ulen, comp, kind in entries:
        plain = name.rstrip(b"\0").decode()
        if kind in b"bx":
            path = os.path.realpath(os.path.join(internal, *plain.replace("\\", "/").split("/")))
            assert path.startswith(internal + os.sep), plain
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "wb") as f:
                f.write(zlib.decompress(blob) if comp else blob)
            files += 1
            continue
        assert kind in b"smzo", (plain, kind)
        if plain == "genshin_recap" and "--test-update" in flags:
            raw = for_update_test(zlib.decompress(blob), version)
            blob, ulen = zlib.compress(raw, 9), len(raw)
        table += ENTRY.pack(ENTRY.size + len(name), len(body), len(blob), ulen, comp, kind) + name
        body += blob
    exe = os.path.join(app, NAME + ".exe")
    with open(exe, "wb") as f:
        f.write(stub)
    nums = tuple(int(n) for n in version.lstrip("v").split("."))
    nums = (nums + (0, 0, 0, 0))[:4]
    dotted = ".".join(map(str, nums))
    vi.write_version_info_to_executable(exe, vi.VSVersionInfo(
        ffi=vi.FixedFileInfo(filevers=nums, prodvers=nums, mask=0x3F, flags=0, OS=0x40004, fileType=1, subtype=0),
        kids=[vi.StringFileInfo([vi.StringTable("040904B0", [
                  vi.StringStruct("CompanyName", "joysdiepp"),
                  vi.StringStruct("FileDescription", "Genshin Recap, a quest story overlay (fan project)"),
                  vi.StringStruct("FileVersion", dotted),
                  vi.StringStruct("InternalName", NAME),
                  vi.StringStruct("OriginalFilename", NAME + ".exe"),
                  vi.StringStruct("ProductName", NAME),
                  vi.StringStruct("ProductVersion", dotted)])]),
              vi.VarFileInfo([vi.VarStruct("Translation", [1033, 1200])])]))
    with open(exe, "ab") as f:
        f.write(body + table + COOKIE.pack(MAGIC, len(body) + len(table) + COOKIE.size, len(body), len(table),
                                           pyver, lib))
    winutils.set_exe_build_timestamp(exe, int(time.time()))
    winutils.update_exe_pe_checksum(exe)
    with open(exe + ".config", "w", encoding="utf-8", newline="\r\n") as f:
        f.write(CONFIG)
    print(f"{exe}: {os.path.getsize(exe)} bytes, {files} files in _internal")


if __name__ == "__main__":
    main(*sys.argv[1:])
