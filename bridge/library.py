"""Read-only view of an Altium workspace library, from the index Altium keeps on this PC.

Altium's Components panel syncs the signed-in workspace's component library into a SQLite file under
%ProgramData%\\Altium\\<installation>\\ComponentPanelCache. This module copies that file, reads the
copy, and never opens Altium's own file with SQLite (so it can never lock Altium out) or writes to it.
"""
import collections
import glob
import json
import os
import re
import shutil
import sqlite3
import tempfile
import threading
import time
import urllib.parse
import xml.etree.ElementTree as ET
import zipfile

SYS = "C623975962814A5FAAD7FA1CD85DA0DB"   # suffix of Altium's own search fields
PAR = "DD420E8DDD8B445E911A0601BB2B6D53"   # suffix of component parameters and derived fields
COMPONENT = "CB3C11C4-E317-11DF-B822-12313F0024A2"
FOOTPRINT = "CB09A478-E317-11DF-B822-12313F0024A2"
SYMBOL = "CB22DA24-E317-11DF-B822-12313F0024A2"
KINDS = {COMPONENT: "component", FOOTPRINT: "footprint", SYMBOL: "symbol"}

# Derived or bookkeeping fields that are not component parameters.
NOT_PARAMS = re.compile(r"^(ACL|AppType|Cat|ComponentType|ContentType|CreatedBy|ModifiedBy|ItemHRID|LatestRevision|"
                        r"LifeCycle|NamingSchemeGuid|ReleaseDate|ReleaseDateNum|FootprintName\d+|"
                        r"FootprintDescription\d+|FootprintRevisionID\d+)$")
UNSET = re.compile(r"^(\?.*|=.*|mpn undefined|undefined|n/?a|none( found.*)?|-|tbd)$", re.I)


class LibraryError(Exception):
    def __init__(self, code, message, hint):
        super().__init__(message)
        self.code, self.hint = code, hint


def program_data():
    return os.environ.get("ALTIUMWS_PROGRAMDATA") or os.path.join(os.environ.get("ProgramData", r"C:\ProgramData"), "Altium")


def clean(v):
    """A parameter value, or None when it is a placeholder such as '?', '=Name' or 'none found'."""
    v = (v or "").strip()
    return None if not v or UNSET.match(v) else v


# ---- quantities and packages -------------------------------------------------------------------

MULT = {"p": 1e-12, "n": 1e-9, "u": 1e-6, "µ": 1e-6, "μ": 1e-6, "m": 1e-3, "": 1.0, "k": 1e3, "K": 1e3, "M": 1e6, "G": 1e9}
UNIT = {"f": "F", "h": "H", "hz": "Hz", "ohm": "Ohm", "ohms": "Ohm", "r": "Ohm", "ω": "Ohm", "Ω": "Ohm", "v": "V", "w": "W", "a": "A"}
QTY = re.compile(r"^(\d+(?:\.\d+)?)\s*([pnuµμmkKMG]?)(Hz|hz|F|f|H|h|Ohms?|ohms?|Ω|Ω|R|V|v|W|w|A|a)?$")
RKM = re.compile(r"^(\d+)([RrkKMpnuµm])(\d+)([FHΩ]?)$")


def quantity(tok, default=None):
    """'100nF' -> ('F', 1e-07); '4k7' -> ('Ohm', 4700); '0.1u' with default 'F'. None if not a quantity."""
    tok = tok.strip().lstrip("±")
    m = RKM.match(tok)
    if m:
        whole, mult, frac, unit = m.groups()
        value = float(whole + "." + frac)
        if mult in "Rr":
            return ("Ohm", value)
        kind = {"F": "F", "H": "H"}.get(unit) or ("Ohm" if mult in "kKM" else default)
        return (kind, value * MULT[mult]) if kind else None
    m = QTY.match(tok)
    if not m:
        return None
    num, mult, unit = m.groups()
    if unit:
        kind = UNIT.get(unit) or UNIT.get(unit.lower())
    elif mult and mult in "kKM":
        kind = "Ohm"
    else:
        kind = default
    return (kind, float(num) * MULT[mult]) if kind else None


def same_qty(a, b):
    return a[0] == b[0] and abs(a[1] - b[1]) <= 1e-6 * max(abs(a[1]), abs(b[1]), 1e-30)


CHIP = {"01005", "0201", "0402", "0603", "0805", "1206", "1210", "1218", "1806", "1808", "1812", "2010", "2220", "2512"}
CHIP_RE = re.compile(r"(?<![\w.])(%s)(?![\w.])" % "|".join(sorted(CHIP, key=len, reverse=True)))
IMPERIAL_RE = re.compile(r"\b(\d{4,5}) \(Metric \d{4}\)")


def chip_size(name, footprints):
    """Imperial chip size, from the default footprint, else the component's name. Metric codes are never returned."""
    for fp in footprints[:1]:
        m = IMPERIAL_RE.search(fp.get("description") or "")
        if m:
            return m.group(1)
    m = CHIP_RE.search(name or "")
    return m.group(1) if m else None


DIELECTRIC = re.compile(r"\b(C0G|NP0|U2J|X5R|X6S|X7R|X7S|X7T|X8R|X8L|Y5V|Z5U)\b", re.I)
THERMISTOR = re.compile(r"\b(NTC|PTC|thermistor|varistor)\b", re.I)


def ratings(text):
    """What a part's text promises beyond its value: voltage, power, tolerance (%), dielectric, thermistor."""
    out = {}
    for kind, pat in (("voltage", r"(?<![\w.])(\d+(?:\.\d+)?)\s?(k?)V(?:DC)?\b"), ("power", r"(?<![\w.])(\d+(?:\.\d+)?)\s?(m?)W\b"),
                      ("tolerance", r"(?<![\w.])(\d+(?:\.\d+)?)()\s?%")):
        m = re.search(pat, text)
        if m:
            out[kind] = float(m.group(1)) * {"k": 1e3, "m": 1e-3, "": 1}[m.group(2)]
    m = re.search(r"(?<![\w.])1/(\d+)\s?W\b", text)
    if m:
        out["power"] = 1 / float(m.group(1))
    m = DIELECTRIC.search(text)
    if m:
        out["dielectric"] = m.group(1).upper().replace("NP0", "C0G")
    if THERMISTOR.search(text):
        out["thermistor"] = True
    return out


def meets(have, want):
    """True when a part with ratings `have` satisfies every rating stated in `want`; an unknown rating does not."""
    return (all(k not in want or have.get(k, 0) >= want[k] * 0.999 for k in ("voltage", "power"))
            and ("tolerance" not in want or have.get("tolerance", 1e9) <= want["tolerance"] * 1.001)
            and ("dielectric" not in want or have.get("dielectric") == want["dielectric"])
            and have.get("thermistor") == want.get("thermistor"))


def norm_mpn(s):
    return re.sub(r"[^A-Z0-9]", "", (s or "").upper())


# ---- finding and copying the index -------------------------------------------------------------

def installations():
    """Every workspace index on this PC, most recently updated first."""
    found = []
    for folder in glob.glob(os.path.join(glob.escape(program_data()), "*", "ComponentPanelCache")):
        inst = os.path.dirname(folder)
        conn = {}
        try:
            for el in ET.parse(os.path.join(folder, "lastconnection.data")).getroot():
                conn[el.tag] = (el.text or "").strip()
        except (OSError, ET.ParseError):
            pass
        for f in glob.glob(os.path.join(glob.escape(folder), "*.sqlite")):
            guid = os.path.basename(f).split("-")[0].lower()
            st = os.stat(f)
            last = conn.get("ServerGuid", "").replace("-", "").lower() == guid
            found.append({
                "workspaceId": guid,
                "name": conn.get("ServerName") if last else None,
                "host": urllib.parse.urlparse(conn.get("ServerUrl", "")).hostname if last else None,
                "installation": re.sub(r"\s*\{.*\}$", "", os.path.basename(inst)),
                "lastConnected": last,
                "indexFile": f, "installationDir": inst,
                "sizeMB": round(st.st_size / 1e6, 1),
                "indexUpdatedAt": time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(st.st_mtime)),
                "_mtime": st.st_mtime,
            })
    # The PC's current workspace is the one last connected to; an old one may have a newer file date.
    return sorted(found, key=lambda w: (w["lastConnected"], w["_mtime"]), reverse=True)


def _stamp(path):
    st = os.stat(path)
    with open(path, "rb") as f:
        head = f.read(28)
    return st.st_mtime_ns, st.st_size, head[24:28]    # SQLite's change counter


def snapshot(path, dest):
    """Copy a live SQLite file consistently: no journal beside it, and unchanged across the copy."""
    for _ in range(20):
        if not os.path.exists(path + "-journal"):
            before = _stamp(path)
            shutil.copyfile(path, dest)
            if _stamp(path) == before and not os.path.exists(path + "-journal"):
                return before
        time.sleep(0.5)
    raise LibraryError("index_busy", "Altium kept writing its component index while it was being copied.",
                       "Altium is syncing the workspace. Wait a few seconds and retry the same call.")


# ---- the library -------------------------------------------------------------------------------

def _decode(name):
    group = None
    if name.endswith(SYS):
        name, group = name[:-32], "sys"
    elif name.endswith(PAR):
        name, group = name[:-32], "par"
    return group, re.sub(r"_([0-9A-F]{2})", lambda m: chr(int(m.group(1), 16)), name)


class Library:
    def __init__(self, info):
        self.info = info
        started = time.time()
        tmp = tempfile.mkdtemp(prefix="altiumws-")
        try:
            copy = os.path.join(tmp, "index.sqlite")
            self.stamp = snapshot(info["indexFile"], copy)
            db = sqlite3.connect("file:%s?mode=ro&immutable=1" % urllib.parse.quote(copy.replace("\\", "/")), uri=True)
            try:
                self._read(db)
            except sqlite3.Error as e:
                raise LibraryError("index_unreadable", "Altium's component index has a layout this bridge does not know: %s" % e,
                                   "Altium may have changed the format in an update. Report it with the Altium version; "
                                   "altium_workspace_search still works through the Components panel.")
            finally:
                db.close()
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        self.load_ms = round((time.time() - started) * 1000)

    def _read(self, db):
        states = {g.upper(): json.loads(c) for g, c in db.execute("select Guid,Content from LifecycleStates") if c}
        self.revisions = {}
        for guid, content in db.execute("select Guid,Content from ItemRevisions"):
            if content:
                self.revisions[guid.upper()] = json.loads(content)
        links = collections.defaultdict(list)
        for parent, content in db.execute("select ParentRevisionGuid,Content from ItemRevisionLinks"):
            if content:
                links[(parent or "").upper()].append(json.loads(content))
        docs = {g: (item, cat, state) for g, item, cat, state in
                db.execute("select Guid,ItemGuid,CategoryId,LifeCycleStateGuid from ScoredDocuments")}
        fields = collections.defaultdict(dict)
        for guid, name, value in db.execute("select ScoredDocumentGuid,ParamName,ParamValue from ScoredDocumentParams"):
            if guid in docs:                       # rows of superseded revisions stay behind in Altium's index
                fields[guid][_decode(name)] = value or ""
        self.components = [self._component(g, docs[g], fields[g], links, states) for g in docs]
        self.components.sort(key=lambda c: c["id"])
        self.by_item = {c["itemGuid"]: c for c in self.components}
        self.by_revision = {c["revisionGuid"]: c for c in self.components}

    def _component(self, guid, doc, f, links, states):
        rev_guid = guid.split("_", 1)[-1].upper()
        rev = self.revisions.get(rev_guid, {})
        s = lambda k: f.get(("sys", k), "")
        # The search fields leave out some parameters; the revision's own list is complete.
        params = {k: v for (grp, k), v in f.items() if grp == "par" and not NOT_PARAMS.match(k)}
        for p in ((rev.get("RevisionParameters") or {}).get("$values") or []):
            params[p["HRID"]] = p.get("ParameterValue") or ""
        models = []
        for l in links.get(rev_guid, []):
            child = self.revisions.get((l.get("ChildItemRevisionGUID") or "").upper())
            if not child:
                continue
            default = False
            try:
                default = bool(json.loads(l.get("Data") or "{}").get("Footprint", {}).get("IsDefaultFootprint"))
            except ValueError:
                pass
            models.append({"kind": KINDS.get(child.get("ContentTypeGUID"), "other"), "id": child.get("HRID"),
                           "name": child.get("Comment"), "description": child.get("Description"),
                           "revisionGuid": child["GUID"].upper(), "default": default})
        models.sort(key=lambda m: (m["kind"], not m["default"], m["id"] or ""))
        fps = [m for m in models if m["kind"] == "footprint"]
        name = rev.get("Comment") or s("Comment")
        pick = lambda *names: next((clean(params[n]) for n in names if clean(params.get(n))), None)
        mpn = pick("Manufacturer Part Number", "Manufacturer_Part_Number", "MPN")
        maker = pick("Manufacturer", "Manufacturer_Name")
        # Altium indexes the approved part choice as one string, 'Maker MPN'.
        choice = re.sub(r"\s+", " ", s("DynamicData")).strip()
        choice = None if not choice or "undefined" in choice.lower() or re.fullmatch(r"[?= ]+|.*=Name", choice) else choice
        source = "parameter" if mpn else None
        if not mpn and choice and " " in choice:
            mpn, source = choice.rsplit(" ", 1)[1], "partChoice"
            maker = maker or choice.rsplit(" ", 1)[0]
        docs_links = [{"description": params.get("ComponentLink%dDescription" % i), "url": params["ComponentLink%dURL" % i]}
                      for i in range(1, 10) if clean(params.get("ComponentLink%dURL" % i))]
        for k, v in params.items():
            if "datasheet" in k.lower() and re.match(r"https?://", v or "") and v not in [d["url"] for d in docs_links]:
                docs_links.append({"description": k, "url": v})
        state = states.get((doc[2] or "").upper(), {})
        c = {
            "id": rev.get("HRID") or s("HRID"), "item": rev.get("ItemHRID") or f.get(("par", "ItemHRID"), ""),
            "name": name, "description": rev.get("Description") or s("Description"),
            "type": (doc[1] or "").strip("\\") or None, "folder": s("FolderFullPath").strip("\\") or None,
            "manufacturer": maker, "mpn": mpn, "mpnSource": source, "partChoice": choice,
            "value": clean(params.get("Value")), "package": chip_size(name, fps),
            "suppliers": {k: v for k, v in (("mouser", pick("Mouser Part #")), ("digikey", pick("DigiKey Part #")),
                                            ("lcsc", pick("LCSC Part #"))) if v},
            "lifecycle": state.get("HRID"), "links": docs_links, "models": models, "parameters": params,
            "revisionGuid": rev_guid, "itemGuid": (rev.get("ItemGUID") or doc[0] or "").upper(),
            "releasedAt": rev.get("ReleaseDate"), "releasedBy": f.get(("par", "ModifiedBy")) or None,
            "releaseNote": rev.get("ReleaseNote") or s("ReleaseNote") or None,
        }
        c["generic"] = mpn is None
        kind = self._value_kind(c)
        qty = []
        for text in (c["value"], name, c["description"]):
            for tok in re.split(r"[\s,;/]+", text or ""):
                q = quantity(tok, kind if tok == c["value"] else None)
                if q and not any(same_qty(q, x) for x in qty):
                    qty.append(q)
        c["_kind"], c["_qty"] = kind, qty
        c["_primary"] = quantity(c["value"], kind) if c["value"] else next((q for q in qty if q[0] == kind), None)
        c["_ratings"] = ratings(" ".join([name or "", c["description"] or ""]))
        for key, names in (("voltage", ("Voltage (V)", "Max Working Voltage (V)")), ("power", ("Power (W)",)), ("tolerance", ("Tolerance (%)",))):
            m = re.match(r"±?(\d+(?:\.\d+)?)$", pick(*names) or "")
            if m:
                c["_ratings"][key] = float(m.group(1))
        c["_blob"] = " ".join([c["id"], c["item"], name or "", c["description"] or "", choice or "", maker or "", mpn or "",
                               c["type"] or "", c["folder"] or ""] + [m["name"] or "" for m in models]
                              + [v for k, v in params.items() if v and not v.startswith("=")]).lower()
        c["_mpns"] = {norm_mpn(x) for x in (mpn, choice.rsplit(" ", 1)[-1] if choice else None, name) if x and norm_mpn(x)}
        return c

    @staticmethod
    def _value_kind(c):
        t = ((c["type"] or "") + " " + (c["folder"] or "")).lower()
        for word, kind in (("capacitor", "F"), ("resistor", "Ohm"), ("inductor", "H")):
            if word in t:
                return kind
        return None

    # ---- queries

    def find(self, key):
        """One component by revision id, item id, GUID, exact MPN or exact name. Raises when unknown or ambiguous."""
        k = (key or "").strip()
        up = k.upper().strip("{}")
        hits = [c for c in self.components if up in (c["id"].upper(), c["revisionGuid"], c["itemGuid"])]
        hits = hits or [c for c in self.components if up == c["item"].upper()]
        hits = hits or [c for c in self.components if norm_mpn(k) and norm_mpn(k) in c["_mpns"]]
        if len(hits) == 1:
            return hits[0]
        if hits:
            raise LibraryError("ambiguous_component", "%d components match %r: %s" % (
                len(hits), key, "; ".join("%s %s [%s]" % (c["id"], c["name"], c["itemGuid"]) for c in hits[:10])),
                               "Repeat the call with the GUID in brackets: ids and MPNs can repeat in a workspace, GUIDs cannot.")
        raise LibraryError("component_not_found", "No component in the workspace index matches %r." % key,
                           "Use altiumws_search for a looser search. If the part was added to the workspace very recently, open "
                           "Altium's Components panel so Altium syncs its index, then retry.")

    def search(self, query="", type=None, folder=None, manufacturer=None, package=None, parameters=None, has_mpn=None):
        toks = [t for t in re.split(r"[\s,;]+", (query or "").strip()) if t]
        whole = norm_mpn(query)
        out = []
        for c in self.components:
            if type and type.lower() not in (c["type"] or "").lower():
                continue
            if folder and folder.lower().replace("/", "\\") not in (c["folder"] or "").lower():
                continue
            if manufacturer and manufacturer.lower() not in ((c["manufacturer"] or "") + " " + (c["partChoice"] or "")).lower():
                continue
            if package and package.lower() != (c["package"] or "").lower() and not any(
                    package.lower() in (m["name"] or "").lower() for m in c["models"] if m["kind"] == "footprint"):
                continue
            if has_mpn is not None and has_mpn != (c["mpn"] is not None):
                continue
            if parameters and not all(self._param_match(c, k, v) for k, v in parameters.items()):
                continue
            score = self._score(c, toks, whole)
            if score is not None:
                out.append((score, c))
        out.sort(key=lambda x: (-x[0], x[1]["generic"], x[1]["name"] or "", x[1]["id"]))
        return [c for _, c in out]

    @staticmethod
    def _score(c, toks, whole):
        score = 0
        if whole and whole in c["_mpns"]:
            score += 100
        for t in toks:
            low = t.lower()
            if low in CHIP and c["package"]:
                if low != c["package"]:
                    return None                    # '0402' must not match a metric 0402 or a digit run in an MPN
                score += 5
                continue
            q = quantity(t, c["_kind"])
            if q and c["_primary"] and same_qty(q, c["_primary"]):
                score += 10
            elif q and any(same_qty(q, x) for x in c["_qty"]):
                score += 4
            elif q and re.fullmatch(r"[\d.]+\D{0,4}\d*\D?", t) and q[0] in ("F", "H", "Ohm", "V", "W", "A", "Hz") and c["_qty"] and not re.search(
                    r"(?<![\w.])%s(?![\w.])" % re.escape(low), c["_blob"]):
                return None                        # '10V' must not match inside '110V'
            elif low in c["_blob"]:
                score += 3 if low in (c["name"] or "").lower() else 1
            elif norm_mpn(t) and len(norm_mpn(t)) >= 5 and any(norm_mpn(t) in m for m in c["_mpns"]):
                score += 3
            else:
                return None
        return score

    @staticmethod
    def _param_match(c, name, want):
        have = next((v for k, v in c["parameters"].items() if k.lower() == name.lower()), None)
        if have is None:
            return False
        a, b = quantity(str(want)), quantity(have)
        return str(want).lower() in have.lower() or bool(a and b and same_qty(a, b))

    def match(self, line):
        """Where a BOM line stands against the workspace: exact, near, equivalent or missing."""
        mpn = line.get("mpn")
        key = norm_mpn(mpn)
        if key:
            exact = [c for c in self.components if key in c["_mpns"]]
            if exact:
                return "exact", exact
            if len(key) >= 6:
                near = [c for c in self.components if any(len(m) >= 6 and (m.startswith(key) or key.startswith(m)) for m in c["_mpns"])]
                if near:
                    return "near", near
        value, package = line.get("value"), line.get("package")
        chip = CHIP_RE.search(package or "")
        want = ratings(" ".join(str(line.get(k) or "") for k in ("value", "description", "voltage", "tolerance", "dielectric", "power")))
        ref = re.match(r"[A-Za-z]*", str(line.get("ref") or line.get("designator") or "")).group(0).upper()
        kind = {"R": "Ohm", "C": "F", "L": "H"}.get(ref[:1]) if ref in ("R", "C", "L", "RN", "FB") else None
        if value and chip:
            for tok in re.split(r"[\s,;/]+", value):
                q = quantity(tok, kind)
                if q and q[0] in ("F", "Ohm", "H"):
                    same = [c for c in self.components if c["_primary"] and same_qty(q, c["_primary"]) and c["package"] == chip.group(1)
                            and c["mpn"] and meets(c["_ratings"], want)]
                    if same:
                        return "equivalent", sorted(same, key=lambda c: (c["_ratings"].get("voltage", 0), c["id"]))
                    break
        return "missing", []

    def model_file(self, revision_guid):
        """Altium's cached file for a symbol or footprint revision, or None if Altium has not downloaded it."""
        pattern = os.path.join(glob.escape(self.info["installationDir"]), "AltiumVaultCache", "*", "*.zip")
        for f in glob.glob(pattern):
            if os.path.basename(f)[:-4].upper() == revision_guid:
                try:
                    with zipfile.ZipFile(f) as z:
                        for n in z.namelist():
                            if n.lower().endswith((".schlib", ".pcblib")):
                                return f, n
                except (OSError, zipfile.BadZipFile):
                    return None
        return None


class Store:
    """The loaded libraries, reloaded when Altium has updated an index."""
    def __init__(self):
        self.lock, self.loaded = threading.Lock(), {}

    def pick(self, workspace=None):
        found = installations()
        if not found:
            raise LibraryError("no_workspace_index", "Altium has not synced a workspace component library on this PC.",
                               "Open Altium, sign in, connect to the workspace and open the Components panel once; Altium builds the "
                               "index then. altium_signin_status says whether a workspace is connected.")
        if workspace:
            w = workspace.lower().replace("-", "")
            hits = [i for i in found if i["workspaceId"] == w or w in (i["name"] or "").lower().replace("-", "")
                    or w in (i["host"] or "").lower().replace("-", "")]
            if not hits:
                raise LibraryError("workspace_not_found", "No synced workspace matches %r." % workspace,
                                   "altiumws_workspaces lists the ones on this PC.")
            return hits[0]
        return found[0]

    def get(self, workspace=None):
        info = self.pick(workspace)
        with self.lock:
            lib = self.loaded.get(info["indexFile"])
            if lib is None or lib.stamp != _stamp(info["indexFile"]):
                lib = self.loaded[info["indexFile"]] = Library(info)
            else:
                lib.info = info
            return lib
