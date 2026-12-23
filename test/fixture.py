"""Builds a made-up workspace index, model cache and schematic in Altium's file layouts. No real library data."""
import json
import os
import sqlite3
import struct
import uuid
import zipfile

SYS, PAR = "C623975962814A5FAAD7FA1CD85DA0DB", "DD420E8DDD8B445E911A0601BB2B6D53"
CMP, PCC, SYM = ("CB3C11C4-E317-11DF-B822-12313F0024A2", "CB09A478-E317-11DF-B822-12313F0024A2", "CB22DA24-E317-11DF-B822-12313F0024A2")
WS = "11111111-2222-3333-4444-555555555555"
STATE = "706004B5-0000-0000-0000-000000000001"
guid = lambda s: str(uuid.uuid5(uuid.NAMESPACE_URL, s)).upper()


def encode(name):
    return "".join(ch if ch.isascii() and (ch.isalnum()) else "_%02X" % ord(ch) for ch in name)


PARTS = [
    # id, name, description, type, params, choice, footprint (name, description)
    ("CMP-1-1-2", "CAP 100nF 50V X7R 0402", "MLCC 100nF, ±10%, 50V, X7R, 0402", "Capacitors", {"Value": "100n", "Voltage (V)": "50", "Tolerance (%)": "±10"},
     "Murata GRM155R71H104KE14D", ("CAPC1005X55N", "Chip Capacitor, 0402 (Metric 1005)")),
    ("CMP-1-2-1", "CAP 10µF 25V X7R 1210", "MLCC 10µF, ±10%, 25V, X7R, 1210", "Capacitors", {"Value": "10μ", "Voltage (V)": "25", "Manufacturer": "Murata", "Manufacturer Part Number": "GRM32ER71E106KA12L"},
     "Murata GRM32ER71E106KA12L", ("CAPC3225X270N", "Chip Capacitor, 1210 (Metric 3225)")),
    ("CMP-1-3-1", "CAP 100nF 25V X7R 01005", "MLCC 100nF, 25V, X7R", "Capacitors", {"Value": "100n", "Voltage (V)": "25", "Manufacturer Part Number": "TINYCAP1"},
     "Murata TINYCAP1", ("CAPC0402X20N", "Chip Capacitor, 01005 (Metric 0402)")),
    ("CMP-2-1-1", "RES 10K 1% 0.1W", "Thick film 10K, 1%, 0603", "Resistors", {"Value": "10K", "Tolerance (%)": "1", "Power (W)": "0.1", "Manufacturer": "Yageo", "Manufacturer Part Number": "RC0603FR-0710KL"},
     "Yageo RC0603FR-0710KL", ("RESC1608X55N", "Chip Resistor, 0603 (Metric 1608)")),
    ("CMP-2-2-1", "RES 4K7 1% 0.1W", "Thick film 4K7, 1%, 0603", "Resistors", {"Value": "4K7", "Tolerance (%)": "1", "Manufacturer": "Yageo", "Manufacturer Part Number": "RC0603FR-074K7L"},
     "Yageo RC0603FR-074K7L", ("RESC1608X55N", "Chip Resistor, 0603 (Metric 1608)")),
    ("CMP-3-1-1", "INA190A1IDCKR", "Current-sense amplifier", "Integrated Circuits\\Amplifiers",
     {"Manufacturer": "Texas Instruments", "Manufacturer Part Number": "INA190A1IDCKR", "Mouser Part #": "595-INA190A1IDCKR", "LCSC Part #": "none found",
      "ComponentLink1Description": "Datasheet", "ComponentLink1URL": "https://example.com/ina190.pdf", "TCR (ppm/°C)": "5"},
     "Texas Instruments INA190A1IDCKR", ("SC-70-6", "SC-70-6")),
    ("CMP-0-1", "Resistor", "Generic resistor", "Resistors", {"Value": "?", "Manufacturer": "?", "Manufacturer Part Number": "MPN Undefined"}, "MPN Undefined MPN Undefined", None),
    ("CMP-0-1", "Zener", "Generic zener", "Diodes", {"Manufacturer Part Number": "=Name"}, "", None),
]


def build(root):
    inst = os.path.join(root, "Altium Designer Test {00000000-0000-0000-0000-000000000000}")
    cache = os.path.join(inst, "ComponentPanelCache")
    os.makedirs(cache)
    with open(os.path.join(cache, "lastconnection.data"), "w", encoding="utf-8") as f:
        f.write('<?xml version="1.0"?><LastConnectionInfo><ServerGuid>%s</ServerGuid><ServerName>Acme</ServerName>'
                "<ServerUrl>https://acme.365.altium.com/vault/?cls=soap</ServerUrl></LastConnectionInfo>" % WS)
    path = os.path.join(cache, "%s-USER-v20.sqlite" % WS.replace("-", ""))
    db = sqlite3.connect(path)
    db.executescript("""
      create table LifecycleStates(Guid, IsApplicable, Content, UpdatedAt, ExpireAt);
      create table ItemRevisions(Guid, Content, UpdatedAt, ExpireAt);
      create table ItemRevisionLinks(Guid, ParentRevisionGuid, Content, UpdatedAt, ExpireAt);
      create table ScoredDocuments(Guid, Text, ItemGuid, CategoryId, LifeCycleStateGuid, Content, UpdatedAt, ExpireAt);
      create table ScoredDocumentParams(Guid, ScoredDocumentGuid, ParamType, ParamName, ParamValue);""")
    db.execute("insert into LifecycleStates values(?,1,?,'','')", (STATE, json.dumps({"HRID": "Released"}).encode()))

    def revision(hrid, name, desc, ctype, params=()):
        item, _, no = hrid.rpartition("-")
        unique = hrid + name                       # ids repeat in real workspaces; GUIDs do not
        body = {"GUID": guid(unique), "HRID": hrid, "ItemHRID": item, "ItemGUID": guid(item + name), "Comment": name, "Description": desc,
                "ContentTypeGUID": ctype, "ReleaseDate": "2026-01-0%sT00:00:00" % no,
                "RevisionParameters": {"$values": [{"HRID": k, "ParameterValue": v} for k, v in dict(params).items()]}}
        db.execute("insert into ItemRevisions values(?,?,'','')", (body["GUID"], json.dumps(body).encode()))
        return body
    revision("CMP-1-1-1", "CAP 100nF 50V X7R 0402", "old", CMP)
    n = 0
    for hrid, name, desc, ctype, params, choice, fp in PARTS:
        r = revision(hrid, name, desc, CMP, params)
        doc = "R_" + r["GUID"].lower()
        db.execute("insert into ScoredDocuments values(?,?,?,?,?,null,'','')", (doc, "", r["ItemGUID"].lower(), ctype + "\\", STATE))
        fields = {"Comment" + SYS: name, "DynamicData" + SYS: choice, "FolderFullPath" + SYS: "Components\\%s\\" % ctype,
                  "ModifiedBy" + PAR: "Pat", **{encode(k) + PAR: v for k, v in params.items() if k != "Voltage (V)"}}
        for k, v in fields.items():
            n += 1
            db.execute("insert into ScoredDocumentParams values(?,?,3,?,?)", (str(n), doc, k, v))
        for kind, model in (("sym", ("SYM-" + hrid, name, "symbol", SYM)), ("fp", fp and ("PCC-%s-1" % fp[0], fp[0], fp[1], PCC))):
            if model:
                m = guid(model[0] + model[1])
                if not db.execute("select 1 from ItemRevisions where Guid=?", (m,)).fetchone():
                    revision(*model)
                data = json.dumps({"Footprint": {"FootprintIndex": 0, "IsDefaultFootprint": True}}) if kind == "fp" else ""
                db.execute("insert into ItemRevisionLinks values(?,?,?,'','')", (guid(doc + kind), r["GUID"], json.dumps({"ChildItemRevisionGUID": m, "Data": data}).encode()))
    db.execute("insert into ScoredDocumentParams values('x','R_superseded',3,?,?)", ("Comment" + SYS, "GHOST"))
    db.commit()
    db.close()
    vault = os.path.join(inst, "AltiumVaultCache", "abc")
    os.makedirs(vault)
    with zipfile.ZipFile(os.path.join(vault, guid("PCC-SC-70-6-1SC-70-6").lower() + ".zip"), "w") as z:
        z.writestr("Released/../../evil.PcbLib", b"footprint")
    return path


def ole(stream):
    """A minimal compound file holding one FileHeader stream of 4096 bytes or more."""
    stream += b"\0" * max(0, 4096 - len(stream))
    count = (len(stream) + 511) // 512
    free, end = 0xFFFFFFFF, 0xFFFFFFFE
    fat = [0xFFFFFFFD, end] + [i + 3 for i in range(count - 1)] + [end]
    fat += [free] * (128 - len(fat))
    head = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\0" * 16 + struct.pack("<HHHHH", 0x3E, 3, 0xFFFE, 9, 6) + b"\0" * 6
    head += struct.pack("<IIIIIIIII", 0, 1, 1, 0, 4096, end, 0, end, 0) + struct.pack("<109I", 0, *[free] * 108)

    def entry(name, kind, start, size):
        raw = name.encode("utf-16-le")
        return raw.ljust(64, b"\0") + struct.pack("<HBB", len(raw) + 2, kind, 1) + struct.pack("<III", free, free, 1 if kind == 5 else free) + b"\0" * 36 + struct.pack("<IQ", start, size)
    directory = entry("Root Entry", 5, end, 0) + entry("FileHeader", 2, 2, len(stream)) + b"\0" * 256
    return head + struct.pack("<128I", *fat) + directory + stream.ljust(count * 512, b"\0")


def schematic(path, parts):
    recs = ["|HEADER=Protel for Windows - Schematic Capture Binary File Version 5.0"]
    owners = []
    for p in parts:
        owners.append(len(recs) - 1)
        recs.append("|RECORD=1|LibReference=%s|ItemGUID=%s|RevisionGUID=%s|VaultGUID=%s" % (p["name"], p.get("item", ""), p.get("rev", ""), p.get("vault", "")))
    for o, p in zip(owners, parts):
        recs.append("|RECORD=34|OwnerIndex=%d|Name=Designator|Text=%s" % (o, p["ref"]))
        for k, v in p.get("params", {}).items():
            recs.append("|RECORD=41|OwnerIndex=%d|%%UTF8%%Text=%s|Name=%s" % (o, v, k))
    blob = b"".join(struct.pack("<I", len(r.encode()) + 1) + r.encode() + b"\0" for r in recs)
    with open(path, "wb") as f:
        f.write(ole(blob))
