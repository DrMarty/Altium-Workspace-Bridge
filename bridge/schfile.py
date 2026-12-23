"""Read placed parts and their workspace links from .PrjPcb and .SchDoc files. Read-only; Altium not needed."""
import os
import re
import struct

FREE, END = 0xFFFFFFFF, 0xFFFFFFFE


def ole_stream(path, wanted):
    """One stream of an OLE compound file, by name."""
    with open(path, "rb") as f:
        data = f.read()
    if data[:8] != b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1":
        raise ValueError("not an Altium binary document: %s" % os.path.basename(path))
    size, mini = 1 << struct.unpack_from("<H", data, 30)[0], 1 << struct.unpack_from("<H", data, 32)[0]
    nfat, dir_start = struct.unpack_from("<I", data, 44)[0], struct.unpack_from("<I", data, 48)[0]
    cutoff, minifat_start = struct.unpack_from("<I", data, 56)[0], struct.unpack_from("<I", data, 60)[0]
    difat_start = struct.unpack_from("<I", data, 68)[0]
    sector = lambda n: data[(n + 1) * size:(n + 2) * size]
    difat = list(struct.unpack_from("<109I", data, 76))
    seen = set()
    while difat_start < END and difat_start not in seen:
        seen.add(difat_start)
        row = struct.unpack("<%dI" % (size // 4), sector(difat_start))
        difat += row[:-1]
        difat_start = row[-1]
    fat = []
    for s in difat[:nfat]:
        if s < END:
            fat += struct.unpack("<%dI" % (size // 4), sector(s))

    def chain(start, table):
        out, seen = [], set()
        while start < END and start < len(table) and start not in seen:
            seen.add(start)
            out.append(start)
            start = table[start]
        return out
    directory = b"".join(sector(s) for s in chain(dir_start, fat))
    entries = []
    for i in range(0, len(directory), 128):
        e = directory[i:i + 128]
        n = struct.unpack_from("<H", e, 64)[0]
        entries.append((e[:max(n - 2, 0)].decode("utf-16-le", "replace"), struct.unpack_from("<I", e, 116)[0], struct.unpack_from("<I", e, 120)[0]))
    for name, start, length in entries:
        if name == wanted:
            if length >= cutoff:
                return b"".join(sector(s) for s in chain(start, fat))[:length]
            minifat = []
            for s in chain(minifat_start, fat):
                minifat += struct.unpack("<%dI" % (size // 4), sector(s))
            pool = b"".join(sector(s) for s in chain(entries[0][1], fat))
            return b"".join(pool[s * mini:(s + 1) * mini] for s in chain(start, minifat))[:length]
    raise ValueError("no %s stream in %s" % (wanted, os.path.basename(path)))


def records(blob):
    pos = 0
    while pos + 4 <= len(blob):
        head = struct.unpack_from("<I", blob, pos)[0]
        length, kind = head & 0xFFFFFF, head >> 24
        body = blob[pos + 4:pos + 4 + length]
        pos += 4 + length
        fields = {}
        if kind == 0:
            for part in body.rstrip(b"\0").split(b"|"):
                k, eq, v = part.partition(b"=")
                if not eq:
                    continue
                key = k.decode("latin1").upper()
                if key.startswith("%UTF8%"):
                    fields[key[6:]] = v.decode("utf-8", "replace")
                else:
                    fields.setdefault(key, v.decode("cp1252", "replace"))
        yield fields


def read_sheet(path):
    """[{designator, name, comment, itemGuid, revisionGuid, vaultGuid, parameters}] for every part on a sheet."""
    parts, params = {}, []
    for index, r in enumerate(list(records(ole_stream(path, "FileHeader")))[1:]):   # the first is the file header
        kind = r.get("RECORD")
        if kind == "1":
            parts[index] = {"designator": None, "name": r.get("DESIGNITEMID") or r.get("LIBREFERENCE"), "comment": None,
                            "itemGuid": r.get("ITEMGUID", "").strip("{}").upper() or None,
                            "revisionGuid": r.get("REVISIONGUID", "").strip("{}").upper() or None,
                            "vaultGuid": r.get("VAULTGUID", "").strip("{}").upper() or None,
                            "sheet": os.path.basename(path), "parameters": {}}
        elif kind in ("34", "41"):
            params.append((kind, r))
    for kind, r in params:
        owner = parts.get(int(r.get("OWNERINDEX", "0") or 0))
        if not owner:
            continue
        if kind == "34":
            owner["designator"] = r.get("TEXT")
        elif r.get("NAME", "").lower() == "comment":
            owner["comment"] = r.get("TEXT")
        elif r.get("NAME"):
            owner["parameters"][r["NAME"]] = r.get("TEXT", "")
    return list(parts.values())


def project_sheets(path):
    if path.lower().endswith(".schdoc"):
        return [path]
    with open(path, "rb") as f:
        text = f.read().decode("utf-8-sig", "replace")
    base = os.path.dirname(path)
    found = [os.path.normpath(os.path.join(base, p.strip().replace("\\", os.sep)))
             for p in re.findall(r"(?im)^DocumentPath=(.+\.SchDoc)\s*$", text)]
    return list(dict.fromkeys(found))


def read_design(path):
    """(parts, sheets, missing sheets). The parts of one multi-part symbol are reported once."""
    sheets = project_sheets(path)
    parts, seen, missing = [], set(), []
    for s in sheets:
        if not os.path.exists(s):
            missing.append(s)
            continue
        for p in read_sheet(s):
            key = (p["designator"], p["name"])
            if p["designator"] and not p["designator"].endswith("?") and key in seen:
                continue
            seen.add(key)
            parts.append(p)
    return parts, sheets, missing
