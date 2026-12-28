"""Installs, updates or removes the AdomWorkspace extension in any Altium Designer on this PC that hosts a supported .NET version."""
import datetime
import glob
import json
import mmap
import os
import re
import shutil
import struct
import tempfile
import time
import xml.etree.ElementTree as ET
from xml.sax.saxutils import escape

from library import LibraryError

HERE = os.path.dirname(os.path.abspath(__file__))
ABOUT = os.path.join(HERE, "about.json")                     # what Altium shows about the extension
TESTED = os.path.join(HERE, "tested.json")
NAME = "AdomWorkspace"
GUID = "62022D7A-A542-4E24-B4F1-A0D138B08195"
BUILDS = r"SOFTWARE\Altium\Builds"


# ---- what is on this PC -------------------------------------------------------------------------

def registry_builds():
    """[{key, name, folder, version}] as Altium's installer recorded them."""
    import winreg
    out = []
    try:
        root = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, BUILDS, 0, winreg.KEY_READ | winreg.KEY_WOW64_64KEY)
    except OSError:
        return out
    with root:
        for i in range(winreg.QueryInfoKey(root)[0]):
            key = winreg.EnumKey(root, i)
            with winreg.OpenKey(root, key) as k:
                def value(name):
                    try:
                        return str(winreg.QueryValueEx(k, name)[0]).strip()
                    except OSError:
                        return ""
                out.append({"key": key, "name": value("Display Name") or value("Name") or key, "folder": value("ProgramsInstallPath").rstrip("\\/"),
                            "uniqueId": value("UniqueID"), "version": value("FullBuild") or value("Version")})
    return out


def running():
    """[(pid, full path)] of the running X2.EXE processes; the path is None when Windows does not give it."""
    import ctypes
    from ctypes import wintypes as w

    class Entry(ctypes.Structure):
        _fields_ = [("size", w.DWORD), ("usage", w.DWORD), ("pid", w.DWORD), ("heap", ctypes.c_size_t), ("module", w.DWORD), ("threads", w.DWORD),
                    ("parent", w.DWORD), ("pri", ctypes.c_long), ("flags", w.DWORD), ("exe", ctypes.c_wchar * 260)]
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateToolhelp32Snapshot.restype = w.HANDLE
    k.CreateToolhelp32Snapshot.argtypes = [w.DWORD, w.DWORD]
    for f in (k.Process32FirstW, k.Process32NextW):
        f.argtypes = [w.HANDLE, ctypes.POINTER(Entry)]
    k.OpenProcess.restype = w.HANDLE
    k.OpenProcess.argtypes = [w.DWORD, w.BOOL, w.DWORD]
    k.QueryFullProcessImageNameW.argtypes = [w.HANDLE, w.DWORD, w.LPWSTR, ctypes.POINTER(w.DWORD)]
    k.CloseHandle.argtypes = [w.HANDLE]
    snap = k.CreateToolhelp32Snapshot(2, 0)
    if snap in (None, w.HANDLE(-1).value):
        raise LibraryError("cannot_check", "Windows did not list the running programs.", "Try again.")
    found, e = [], Entry()
    e.size = ctypes.sizeof(Entry)
    try:
        more = k.Process32FirstW(snap, ctypes.byref(e))
        while more:
            if e.exe.lower() == "x2.exe":
                path, h = None, k.OpenProcess(0x1000, False, e.pid)          # query limited information
                if h:
                    buf, n = ctypes.create_unicode_buffer(32768), w.DWORD(32768)
                    if k.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(n)):
                        path = buf.value
                    k.CloseHandle(h)
                found.append((e.pid, path))
            more = k.Process32NextW(snap, ctypes.byref(e))
    finally:
        k.CloseHandle(snap)
    return found


def hosted_net(folder):
    """The .NET version Altium hosts, such as net10.0; None for one too old to host it."""
    try:
        with open(os.path.join(folder, "X2.runtimeconfig.json"), encoding="utf-8-sig") as f:
            m = re.search(r'"tfm"\s*:\s*"(net\d+\.\d+)', f.read())
        return m and m[1]
    except OSError:
        return None


_VERSIONS = {}


def file_version(path):
    """A program file's own version, such as 26.12.2.8, from its version resource; None when it cannot be read."""
    try:
        st = os.stat(path)
        key = (path, st.st_mtime_ns, st.st_size)
        if key not in _VERSIONS:
            found = None
            with open(path, "rb") as f, mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as m:
                at = m.find(b"\xbd\x04\xef\xfe\x00\x00\x01\x00")            # VS_FIXEDFILEINFO: signature, structure version 1.0
                if at >= 0:
                    high, low = struct.unpack_from("<II", m, at + 8)
                    found = "%d.%d.%d.%d" % (high >> 16, high & 0xFFFF, low >> 16, low & 0xFFFF)
            _VERSIONS[key] = found
        return _VERSIONS[key]
    except (OSError, ValueError, struct.error):
        return None


def tested_versions():
    with open(TESTED, encoding="utf-8") as f:
        return json.load(f)["versions"]


def is_tested(version):
    return bool(version) and ".".join(version.split(".")[:3]) in tested_versions()


def built_for(folder):
    """The .NET version an extension folder was built for, such as net8.0."""
    try:
        with open(os.path.join(folder, NAME + ".dll"), "rb") as f:
            m = re.search(rb"\.NETCoreApp,Version=v(\d+\.\d+)", f.read())
        return m and "net" + m[1].decode()
    except OSError:
        return None


def health(item):
    """(state, what to do) of the extension in one installation. Compares the installed files with the ones this bridge carries."""
    again = "Ask the user, close %s (altium_close, never forced), then altiumws_extension {\"action\": \"install\", \"install\": \"%s\"}." % (item["name"], item["install"])
    if not item["listFile"] or not (item["registered"] or item["filesPresent"]):
        return ("not_installed", again) if item["supported"] else ("not_supported", item["reason"])
    if not (item["registered"] and item["filesPresent"]):
        return "incomplete", again
    target = os.path.join(os.path.dirname(item["listFile"]), NAME)
    if built_for(target) != item["hostsNet"]:
        return "wrong_build", again if item["supported"] else item["reason"] + " Updating this bridge may bring one."
    source = os.path.join(HERE, "extension", item["hostsNet"])
    if not os.path.isdir(source):
        return "not_supported", item["reason"]
    try:
        for name in os.listdir(source):
            with open(os.path.join(source, name), "rb") as a, open(os.path.join(target, name), "rb") as b:
                if a.read() != b.read():
                    return "different_version", again
    except OSError:
        return "incomplete", again
    return "ok", None


def data_folder(build, program_data):
    """The installation's folder under ProgramData: named after its registry key, or ending in its unique id."""
    base = os.path.join(program_data, "Altium")
    ids = {i.upper() for v in (build["key"], build.get("uniqueId", "")) for i in re.findall(r"\{[0-9A-Fa-f-]{36}\}", v)}
    hits = [d for d in glob.glob(os.path.join(glob.escape(base), "*")) if os.path.isdir(d)
            and (os.path.basename(d).lower() == build["key"].lower() or any(os.path.basename(d).upper().endswith(i) for i in ids))]
    return hits[0] if len(hits) == 1 else None


def bundled():
    return sorted(os.path.basename(d) for d in glob.glob(os.path.join(HERE, "extension", "net*")) if os.path.exists(os.path.join(d, NAME + ".dll")))


def same(a, b):
    return os.path.normcase(os.path.normpath(a)) == os.path.normcase(os.path.normpath(b))


def survey(builds=None, exes=None, program_data=None):
    builds = registry_builds() if builds is None else builds
    exes = [path for _, path in running()] if exes is None else exes
    program_data = program_data or os.environ.get("ProgramData", r"C:\ProgramData")
    out = []
    for b in builds:
        if not b["folder"] or not os.path.exists(os.path.join(b["folder"], "X2.EXE")):
            continue
        net, data = hosted_net(b["folder"]), data_folder(b, program_data)
        listing = data and os.path.join(data, "Extensions", "ExtensionsRegistry.xml")
        item = {"install": os.path.basename(b["folder"]), "name": b["name"], "version": file_version(os.path.join(b["folder"], "X2.EXE")) or b["version"], "folder": b["folder"], "hostsNet": net,
                "running": any(e is None or same(os.path.dirname(e), b["folder"]) for e in exes),
                "listFile": listing if listing and os.path.exists(listing) else None, "registered": False, "installedVersion": None, "filesPresent": False}
        item["supported"] = bool(net in bundled() and item["listFile"])
        if not item["supported"]:
            item["reason"] = ("This Altium does not host .NET, which the extension needs (26.1 or later)." if not net else
                              "No build of the extension for %s is included." % net if net not in bundled() else "Its extension list was not found.")
        if item["listFile"]:
            node = next((i for i in entries(read(item["listFile"])) if i.get("HRID") == NAME), None)
            item["registered"] = node is not None
            item["installedVersion"] = node.findtext("Version") if node is not None else None
            item["filesPresent"] = os.path.isdir(os.path.join(data, "Extensions", NAME))
        item["tested"] = is_tested(item["version"])
        item["health"], fix = health(item)
        if fix:
            item["fix"] = fix
        out.append(item)
    return out


# ---- the extension list ---------------------------------------------------------------------------

def read(path):
    with open(path, encoding="utf-8", newline="") as f:
        return f.read()


def entries(text):
    return list(ET.fromstring(text.lstrip("\ufeff")))


def listed(text):
    return [i.get("HRID") for i in entries(text)]


def without(text):
    return re.sub(r'[ \t]*<Item HRID="%s"[^>]*>.*?</Item>[ \t]*(\r?\n)?' % NAME, "", text, flags=re.S)


def ole_date(stamp):
    """Altium keeps dates as days since 30 December 1899, in local time."""
    return "%.10f" % ((stamp - datetime.datetime(1899, 12, 30)).total_seconds() / 86400)


def with_item(text, folder, version, now=None):
    with open(ABOUT, encoding="utf-8") as f:
        about = json.load(f)
    fields = (("Path", folder), ("Status", "0"), ("VaultGuid", ""), ("CreatedBy", about["createdBy"]), ("CategoryGuid", "793A1F67-0B22-4E01-A5DE-3176A1E8C60D"),
              ("CategoryName", ""), ("ReadMe", ""), ("Help", about["help"]), ("Requirements", ""), ("Title", about["title"]), ("ShortDescription", about["short"]),
              ("LongDescription", "\n\n".join(about["long"])), ("SmallImage", ""), ("LargeImage", ""), ("Version", version), ("VersionGuid", ""),
              ("ReleasedDate", ole_date(datetime.datetime.fromisoformat(about["released"]))), ("ReleaseNotes", about["notes"]),
              ("DateInstalled", ole_date(now or datetime.datetime.now())))
    item = ('  <Item HRID="%s" Guid="%s">\n' % (NAME, GUID) + "".join("    <%s>%s</%s>\n" % (k, escape(v), k) for k, v in fields)
            + '    <PlatformVersions>\n      <DXP BuildNumber="1.0.6.0"/>\n      <EDP BuildNumber="10.0.6.0"/>\n'
            + '      <MaxDXP BuildNumber="0.0.0.0"/>\n      <MaxEDP BuildNumber="0.0.0.0"/>\n    </PlatformVersions>\n  </Item>\n')
    at = text.rindex("</Extensions>")
    return text[:at] + (item.replace("\n", "\r\n") if "\r\n" in text else item) + text[at:]


def write(path, text):
    """Replace the file in one step, so Altium never sees half a list."""
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path), suffix=".adom-tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as f:
            f.write(text)
        shutil.copymode(path, tmp)
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.remove(tmp)
        raise


# ---- install and remove ---------------------------------------------------------------------------

def choose(items, wanted):
    if wanted:
        hits = [i for i in items if wanted.lower() in (i["install"].lower(), i["name"].lower(), i["folder"].lower())]
        if len(hits) != 1:
            raise LibraryError("no_such_install", "No Altium installation called %r." % wanted, "Use one of: %s." % ", ".join(i["install"] for i in items))
        return hits[0]
    usable = [i for i in items if i["supported"]]
    if not usable:
        raise LibraryError("host_app_not_installed", "No Altium Designer on this PC can load the extension.", "altiumws_extension {\"action\": \"status\"} gives the reason for each installation.")
    if len(usable) > 1:
        raise LibraryError("which_install", "Several Altium installations can take the extension.", "Ask the user, then pass install: %s." % " or ".join(i["install"] for i in usable))
    return usable[0]


def change(action, item, version):
    if action == "install" and not item["supported"]:
        raise LibraryError("not_supported", item["reason"], "Nothing was changed.")
    if not item["listFile"]:
        raise LibraryError("not_supported", "Its extension list was not found.", "Nothing was changed.")
    if item["running"]:
        raise LibraryError("altium_running", "%s is running. Nothing was changed." % item["name"], "Save the user's work and close it (altium_close, never forced), then try again.")
    listing = item["listFile"]
    target = os.path.join(os.path.dirname(listing), NAME)
    old = read(listing)
    before = listed(old)
    if action == "remove" and NAME not in before and not os.path.isdir(target):
        return {"install": item["install"], "changed": False}
    new = without(old)
    if action == "install":
        new = with_item(new, target, version)
    after, want = listed(new), [n for n in before if n != NAME] + ([NAME] if action == "install" else [])
    if after != want:
        raise LibraryError("list_not_understood", "The edited extension list would not match the original.", "Nothing was changed. Report this with the Altium version.")
    fresh, aside = target + ".adom-new", target + ".adom-old"          # only folders this function makes
    try:
        for leftover in (fresh, aside):
            shutil.rmtree(leftover, ignore_errors=True)
        backup = "%s.adom-%s.bak" % (listing, time.strftime("%Y%m%d-%H%M%S"))
        shutil.copyfile(listing, backup)
        if action == "install":
            shutil.copytree(os.path.join(HERE, "extension", item["hostsNet"]), fresh, copy_function=shutil.copyfile)
        if os.path.isdir(target):
            os.rename(target, aside)
        try:
            if action == "install":
                os.rename(fresh, target)
            write(listing, new)
        except BaseException:                                          # put everything back as it was
            shutil.rmtree(target, ignore_errors=True)
            if os.path.isdir(aside):
                os.rename(aside, target)
            raise
        shutil.rmtree(aside, ignore_errors=True)
    except OSError as e:
        shutil.rmtree(fresh, ignore_errors=True)
        raise LibraryError("access_denied" if isinstance(e, PermissionError) else "write_failed", "Windows refused the change: %s" % e,
                           "The extension list is as it was. This Windows user may need write access to %s." % os.path.dirname(listing))
    if listed(read(listing)) != want:
        raise LibraryError("write_failed", "The extension list does not read back as written.", "Restore the backup: %s" % backup)
    return {"install": item["install"], "changed": True, "build": item["hostsNet"] if action == "install" else None,
            "extensionsListed": {"before": len(before), "after": len(after)}, "backup": backup}
