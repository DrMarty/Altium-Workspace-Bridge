"""Adom Bridge bridge for an Altium workspace component library: altiumws_* verbs. Standard library only."""
import argparse
import collections
import json
import os
import re
import sys
import threading
import time
import traceback
import uuid
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import extension                                 # noqa: E402
import live                                      # noqa: E402
import schfile                                   # noqa: E402
from library import LibraryError, Store, installations, norm_mpn   # noqa: E402

with open(os.path.join(HERE, "bridge.json"), encoding="utf-8") as _f:
    VERSION = json.load(_f)["version"]
STORE = Store()
VERBS = {}
SUPPLIERS = ("mouser", "digikey", "lcsc")


def verb(summary, input=None, output=None, example=None, hint=None, pitfalls=(), related=(), timeout=60, risk="read"):
    def wrap(fn):
        VERBS["altiumws_" + fn.__name__.lstrip("_")] = {
            "fn": fn, "summary": summary, "input": input or {}, "output": output or {}, "example": example or {},
            "hint": hint, "pitfalls": list(pitfalls), "related": ["altiumws_" + r if not r.startswith(("altium_", "adom")) else r for r in related],
            "timeoutSeconds": timeout, "risk": risk}
        return fn
    return wrap


def fail(code, message, hint, **extra):
    return dict({"success": False, "errorCode": code, "error": message, "_hint": hint}, **extra)


def need(args, *names):
    for n in names:
        if args.get(n) in (None, "", [], {}):
            raise LibraryError("argument_required", "Missing argument: %s" % n,
                               "altiumws_describe {\"verb\": \"...\"} lists the arguments and an example.")


def limit_of(args, default):
    try:
        return max(1, min(int(args.get("limit", default)), 2000))
    except (TypeError, ValueError):
        raise LibraryError("bad_argument", "limit must be a whole number.", "Leave limit out for the default of %d." % default)


def brief(c):
    fp = next((m for m in c["models"] if m["kind"] == "footprint"), None)
    out = {k: c[k] for k in ("id", "name", "description", "type", "manufacturer", "mpn", "value", "package", "lifecycle", "suppliers")}
    out["footprint"] = fp["name"] if fp else None
    out["itemGuid"] = c["itemGuid"]
    if c["generic"]:
        out["generic"] = True
    return {k: v for k, v in out.items() if v not in (None, {}, "")}


def full(c, lib):
    out = {k: v for k, v in c.items() if not k.startswith("_")}
    out["revisions"] = sorted(({"id": r.get("HRID"), "revisionGuid": g, "releasedAt": r.get("ReleaseDate"), "note": r.get("ReleaseNote") or None}
                               for g, r in lib.revisions.items() if (r.get("ItemGUID") or "").upper() == c["itemGuid"]),
                              key=lambda r: r["releasedAt"] or "")
    if lib.info["host"]:
        out["previewUrl"] = "https://%s/VaultExplorer.Plugins.Preview.Component/Home/Index/%s" % (lib.info["host"], c["revisionGuid"])
    return out


def source_of(lib):
    return {"workspace": lib.info["name"] or lib.info["workspaceId"], "indexUpdatedAt": lib.info["indexUpdatedAt"], "components": len(lib.components)}


# ---- verbs -------------------------------------------------------------------------------------

@verb("Is the workspace library readable, which workspace, how fresh, how many components.",
      output={"workspace": "string", "indexUpdatedAt": "local time of Altium's last sync", "components": "int"},
      related=("workspaces", "search"))
def status(args, caller):
    return {"version": VERSION, **source_of(STORE.get(args.get("workspace"))),
            "_hint": "Reads are from the index Altium last synced (indexUpdatedAt). Opening Altium's Components panel updates it."}


@verb("Ready to answer? Read-only, loads nothing.", output={"ready": "bool"}, related=("status",))
def readiness(args, caller):
    found = installations()
    return {"ready": bool(found), "version": VERSION, "workspacesFound": len(found),
            "_hint": "Ready: altiumws_search." if found else "Open Altium, connect to the workspace and open the Components panel once."}


@verb("Every verb with its arguments, reply and an example.", {"verb": "optional: one verb"}, example={"verb": "altiumws_search"})
def describe(args, caller):
    want = args.get("verb")
    if want and want not in VERBS:
        return fail("unknown_verb", "No verb named %r." % want, "Leave verb out to list them all.")
    return {"bridge": "altium-workspace", "version": VERSION,
            "verbs": [dict({k: v for k, v in d.items() if k != "fn"}, name=n) for n, d in VERBS.items() if not want or n == want]}


@verb("The workspaces whose libraries Altium has synced to this PC; the first is the default.",
      output={"workspaces": "[{workspaceId, name, host, installation, lastConnected, indexUpdatedAt}]"})
def workspaces(args, caller):
    return {"workspaces": [{k: v for k, v in i.items() if not k.startswith("_") and k not in ("indexFile", "installationDir")} for i in installations()],
            "_hint": "Pass workspace (id, or part of the name or host) to any verb to use one other than the first."}


@verb("Search the workspace's components. Every word must match; values and units are understood.",
      {"query": "words: MPN, value and package ('100nF 0402 50V'), description", "type": "e.g. Capacitors", "folder": "part of the folder path",
       "manufacturer": "text", "package": "chip size or footprint name", "parameters": "{name: value} that must match",
       "hasMpn": "true: orderable parts only; false: generic parts only", "limit": "int, default 20", "workspace": "optional"},
      {"count": "all matches", "results": "[{id, name, description, manufacturer, mpn, value, package, footprint, suppliers}]"},
      {"query": "100nF 0402 50V X7R"}, related=("component", "place", "facets"))
def search(args, caller):
    lib = STORE.get(args.get("workspace"))
    keys = ("query", "type", "folder", "manufacturer", "package", "parameters", "hasMpn")
    if not any(args.get(k) not in (None, "", {}) for k in keys):
        need(args, "query")
    if args.get("parameters") is not None and not isinstance(args["parameters"], dict):
        return fail("bad_argument", "parameters must be an object.", "Example: {\"parameters\": {\"Dielectric\": \"X7R\"}}")
    hits = lib.search(args.get("query"), args.get("type"), args.get("folder"), args.get("manufacturer"), args.get("package"),
                      args.get("parameters"), args.get("hasMpn"))
    n = limit_of(args, 20)
    hint = ("altiumws_component {id} gives everything about one; altiumws_place puts it on a sheet." if hits else
            "Not in the workspace. Drop a word to widen the search, or source it with adom-parts-search.")
    return {"count": len(hits), "results": [brief(c) for c in hits[:n]], "truncated": len(hits) > n, "source": source_of(lib), "_hint": hint}


@verb("Everything about one component: parameters, approved part choice, supplier numbers, links, symbol, footprints, revisions.",
      {"id": "CMP id, GUID, exact MPN or exact name", "workspace": "optional"},
      {"component": "{id, name, manufacturer, mpn, mpnSource, partChoice, suppliers, links, models, parameters, revisions, ...}"},
      {"id": "INA190A1IDCKR"}, related=("model_files", "place", "where_used"))
def component(args, caller):
    need(args, "id")
    lib = STORE.get(args.get("workspace"))
    return {"component": full(lib.find(args["id"]), lib), "source": source_of(lib)}


@verb("What the library holds: component types, folders, manufacturers, packages and parameter names, with counts.",
      {"by": "type | folder | manufacturer | package | parameter | lifecycle", "limit": "int, default 100", "workspace": "optional"},
      {"values": "[{value, count}]"}, {"by": "type"}, related=("search",))
def facets(args, caller):
    by = args.get("by", "type")
    if by not in ("type", "folder", "manufacturer", "package", "parameter", "lifecycle"):
        return fail("bad_argument", "Cannot group by %r." % by, "Use type, folder, manufacturer, package, parameter or lifecycle.")
    lib, count = STORE.get(args.get("workspace")), collections.Counter()
    for c in lib.components:
        count.update([k for k, v in c["parameters"].items() if v] if by == "parameter" else [c[by] or "(none)"])
    n = limit_of(args, 100)
    return {"by": by, "values": [{"value": v, "count": k} for v, k in count.most_common(n)], "truncated": len(count) > n, "source": source_of(lib)}


@verb("Which lines of a BOM the workspace already has: exact MPN, near MPN, same value and size, or missing.",
      {"lines": "[{ref, mpn, manufacturer, value, package, description}] (give what you know; ratings such as 50V, 1%, X7R in value or description)", "alternatives": "int per line, default 3", "workspace": "optional"},
      {"summary": "{exact, near, equivalent, missing}", "lines": "[{...line, status, matches}]"},
      {"lines": [{"ref": "C1", "value": "100nF", "package": "0402"}, {"ref": "U1", "mpn": "INA190A1IDCKR"}]},
      hint="near and equivalent are candidates, not approvals: check them against the datasheet before using one.",
      pitfalls=("equivalent means same value and chip size, meeting every voltage, power, tolerance and dielectric the line states. "
                "A rating the line leaves out is not checked: put it in value or description.",), related=("check_design", "search", "adom-parts-search"))
def match_bom(args, caller):
    need(args, "lines")
    lib, out, count = STORE.get(args.get("workspace")), [], collections.Counter(exact=0, near=0, equivalent=0, missing=0)
    if not isinstance(args["lines"], list) or not all(isinstance(l, dict) for l in args["lines"]):
        return fail("bad_argument", "lines must be a list of objects.", "Example: {\"lines\": [{\"ref\": \"U1\", \"mpn\": \"INA190A1IDCKR\"}]}")
    n = max(1, int(args.get("alternatives", 3)))
    for line in args["lines"]:
        state, hits = lib.match(line)
        count[state] += 1
        out.append({**line, "status": state, "matchCount": len(hits), "matches": [brief(c) for c in hits[:n]]})
    return {"summary": dict(count), "lines": out, "source": source_of(lib), "_hint": VERBS["altiumws_match_bom"]["hint"]}


@verb("Compare a design's parts with the workspace: linked and current, linked but outdated, or not linked although the workspace has the part.",
      {"path": "a .PrjPcb or .SchDoc on this PC", "workspace": "optional"},
      {"summary": "{current, outdated, otherWorkspace, unknownRevision, unlinkedAvailable, unlinkedNear, unlinkedEquivalent, unlinkedMissing}",
       "groups": "[{status, designators, part, use}]"},
      {"path": "C:/proj/Board.PrjPcb"}, pitfalls=("Reads the saved files: unsaved edits in Altium are not seen.",), related=("match_bom", "place"))
def check_design(args, caller):
    need(args, "path")
    lib = STORE.get(args.get("workspace"))
    try:
        parts, sheets, missing = schfile.read_design(args["path"])
    except (OSError, ValueError) as e:
        return fail("design_unreadable", str(e), "Give the full Windows path of a .PrjPcb or .SchDoc on this PC.")
    if not sheets:
        return fail("no_sheets", "The project lists no schematic sheets.", "Check the path, or pass a .SchDoc.")
    groups, count = {}, collections.Counter()
    for p in parts:
        prm = {k.lower(): v for k, v in p["parameters"].items()}
        mpn = prm.get("manufacturer part number") or prm.get("mpn")
        use = None
        if p["revisionGuid"]:
            old = lib.revisions.get(p["revisionGuid"])
            if p["revisionGuid"] in lib.by_revision:
                state = "current"
            elif p["itemGuid"] in lib.by_item or (old and old["ItemGUID"].upper() in lib.by_item):
                state, use = "outdated", [lib.by_item.get(p["itemGuid"]) or lib.by_item[old["ItemGUID"].upper()]]
            elif p["vaultGuid"] and p["vaultGuid"].replace("-", "").lower() != lib.info["workspaceId"]:
                state = "otherWorkspace"
            else:
                state = "unknownRevision"
        else:
            found, use = lib.match({"mpn": mpn, "ref": p["designator"], "value": prm.get("value") or p["comment"],
                                    "package": prm.get("package") or prm.get("footprint"),
                                    "description": " ".join(filter(None, (p["comment"], prm.get("description"), prm.get("voltage"), prm.get("tolerance"), prm.get("dielectric"))))})
            state = {"exact": "unlinkedAvailable", "near": "unlinkedNear", "equivalent": "unlinkedEquivalent", "missing": "unlinkedMissing"}[found]
        count[state] += 1
        g = groups.setdefault((state, mpn or p["name"], p["comment"], p["revisionGuid"]),
                              {"status": state, "designators": [], "part": {"name": p["name"], "comment": p["comment"], "mpn": mpn,
                                                                            "manufacturer": prm.get("manufacturer")},
                               "use": [brief(c) for c in (use or [])[:3]]})
        g["designators"].append(p["designator"])
    order = ["outdated", "unknownRevision", "otherWorkspace", "unlinkedAvailable", "unlinkedNear", "unlinkedEquivalent", "unlinkedMissing", "current"]
    return {"parts": len(parts), "sheets": [os.path.basename(s) for s in sheets], "missingSheets": missing, "summary": dict(count),
            "groups": sorted(groups.values(), key=lambda g: (order.index(g["status"]), g["designators"][0] or "")), "source": source_of(lib),
            "_hint": "unlinkedAvailable parts can be swapped for the workspace part in `use`. Nothing was changed."}


@verb("Components that use a given footprint or symbol.",
      {"model": "footprint or symbol name or id (PCC-..., SYM-...)", "limit": "int, default 50", "workspace": "optional"},
      {"models": "matching models", "count": "int", "components": "[...]"}, {"model": "RESC1005X40N"}, related=("component",))
def where_used(args, caller):
    need(args, "model")
    lib, want = STORE.get(args.get("workspace")), args["model"].strip().lower()
    models, hits = {}, []
    for c in lib.components:
        found = [m for m in c["models"] if want in ((m["name"] or "").lower(), (m["id"] or "").lower())]
        if found:
            hits.append(c)
            models.update({m["revisionGuid"]: {k: m[k] for k in ("kind", "id", "name", "revisionGuid")} for m in found})
    n = limit_of(args, 50)
    return {"models": list(models.values()), "count": len(hits), "components": [brief(c) for c in hits[:n]], "source": source_of(lib),
            "_hint": None if hits else "Names must match exactly. altiumws_component lists a component's models."}


@verb("The symbol and footprint libraries (.SchLib, .PcbLib) behind a component, from the files Altium has already downloaded.",
      {"id": "component id, MPN or name", "outputDir": "optional: a folder on this PC to copy them to", "workspace": "optional"},
      {"models": "[{kind, id, name, cached, savedTo}]"}, {"id": "INA190A1IDCKR", "outputDir": "C:/work/lib"},
      pitfalls=("Altium only downloads a model when a part is placed or previewed: cached:false means not on this PC yet.",),
      related=("component", "place"), risk="write")
def model_files(args, caller):
    need(args, "id")
    lib = STORE.get(args.get("workspace"))
    c, out, target = lib.find(args["id"]), [], args.get("outputDir")
    if target and not os.path.isabs(target):
        return fail("bad_argument", "outputDir must be a full path.", "Example: C:/work/lib")
    for m in c["models"]:
        if m["kind"] not in ("symbol", "footprint"):
            continue
        found = lib.model_file(m["revisionGuid"])
        row = {"kind": m["kind"], "id": m["id"], "name": m["name"], "default": m["default"], "cached": bool(found)}
        if found and target:
            os.makedirs(target, exist_ok=True)
            safe = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", "%s_%s" % (m["id"], m["name"]))
            dest = os.path.join(target, safe + os.path.splitext(found[1])[1])
            if os.path.exists(dest) and not args.get("overwrite"):
                row["skipped"] = "exists: %s (pass overwrite:true to replace it)" % dest
            else:
                with zipfile.ZipFile(found[0]) as z, open(dest, "wb") as f:
                    f.write(z.read(found[1]))
                row["savedTo"] = dest
        out.append(row)
    return {"component": c["id"], "models": out,
            "_hint": None if all(m["cached"] for m in out) else "Some are not on this PC. Place or preview the part in Altium once, then retry."}


@verb("Gaps in the library: components with no maker, MPN, description, datasheet, footprint or supplier number, and duplicate MPNs.",
      {"checks": "optional list of check names", "type": "optional component type", "folder": "optional folder", "limit": "ids per check, default 20", "workspace": "optional"},
      {"checked": "int", "findings": "[{check, count, components}]"}, {"type": "Integrated Circuits"},
      pitfalls=("Generic parts (no MPN by design) are counted only under missing_mpn.",), related=("facets", "component"))
def audit(args, caller):
    lib = STORE.get(args.get("workspace"))
    comps = lib.search("", args.get("type"), args.get("folder"))
    real = [c for c in comps if c["mpn"]]
    by_mpn = collections.defaultdict(list)
    for c in real:
        by_mpn[norm_mpn(c["mpn"])].append(c)
    has = lambda c, kind: any(m["kind"] == kind for m in c["models"])
    tests = {
        "missing_mpn": [c for c in comps if not c["mpn"]],
        "missing_manufacturer": [c for c in real if not c["manufacturer"]],
        "mpn_only_in_part_choice": [c for c in real if c["mpnSource"] == "partChoice"],
        "missing_description": [c for c in real if not c["description"]],
        "missing_datasheet": [c for c in real if not c["links"]],
        "missing_footprint": [c for c in real if not has(c, "footprint")],
        "missing_symbol": [c for c in real if not has(c, "symbol")],
        "missing_supplier_number": [c for c in real if not c["suppliers"]],
        "duplicate_mpn": [c for group in by_mpn.values() if len(group) > 1 for c in group],
    }
    chosen = args.get("checks") or list(tests)
    bad = [c for c in chosen if c not in tests]
    if bad:
        return fail("bad_argument", "Unknown checks: %s" % ", ".join(bad), "Available: " + ", ".join(tests))
    n = limit_of(args, 20)
    return {"checked": len(comps), "findings": [{"check": k, "count": len(tests[k]), "components": [
        {"id": c["id"], "name": c["name"], "mpn": c["mpn"]} for c in tests[k][:n]]} for k in chosen], "source": source_of(lib)}


@verb("Place a workspace component on a schematic sheet, with its workspace link, symbol, footprint and parameters. Altium loads it by ID: no panel and no clicks.",
      {"id": "component id, MPN or name", "sheet": "full Windows path of the .SchDoc; opened when it is not open", "x": "mils, whole number", "y": "mils, whole number",
       "designator": "optional, such as U1; must be free on that sheet", "save": "bool, default true; saves the whole sheet, with any other unsaved change on it", "workspace": "optional",
       "instance": "which Altium, by folder name (AD26) or pid; needed when several have the extension loaded"},
      {"placed": "{designator, itemGuid, revisionGuid, xMil, yMil}", "saved": "bool", "verified": "true once the part is found in the saved file"},
      {"id": "INA190A1IDCKR", "sheet": "C:/proj/Main.SchDoc", "x": 3000, "y": 2000, "designator": "U1"},
      pitfalls=("Needs the extension installed and loaded once per Altium session (AdomWorkspace:Start), and Altium signed in to that workspace.",
                "After a timeout, read the sheet back before trying again: the part may be there."),
      related=("search", "check_design", "extension", "altium_sch_connect", "altium_annotate"), risk="write")
def place(args, caller):
    need(args, "id", "sheet", "x", "y")
    lib = STORE.get(args.get("workspace"))
    c = lib.find(args["id"])
    try:
        x, y = (int(args[k]) for k in ("x", "y"))
        if (x, y) != (float(args["x"]), float(args["y"])):
            raise ValueError
    except (TypeError, ValueError):
        return fail("bad_argument", "x and y must be whole numbers of mils.", "Correct the position.")
    sheet, save = str(args["sheet"]).replace("/", "\\"), args.get("save", True) is not False
    sent = {"Sheet": sheet, "Component": c["revisionGuid"], "X": str(x), "Y": str(y), "Vault": str(uuid.UUID(lib.info["workspaceId"]))}
    if args.get("designator"):
        sent["Designator"] = str(args["designator"])
    if save:
        sent["Save"] = "true"
    out = live.ask("PlacePart", sent, 55, writing=True, instance=args.get("instance"))
    placed = out.get("placed") or {}
    if not out.get("ok") or (placed.get("revisionGuid") or "").strip("{}").upper() != c["revisionGuid"]:
        return fail("not_placed", out.get("error") or "Altium did not confirm the part.", "Look at the sheet before trying again.", component=brief(c), placed=placed)
    if save and not out.get("saved"):
        return fail("not_saved", "The part is on the open sheet, but Altium did not save the file.", "Save it with altium_save.", component=brief(c), placed=placed)
    if save and not any(p["designator"] == placed.get("designator") and p["revisionGuid"] == c["revisionGuid"] for p in schfile.read_sheet(args["sheet"])):
        return fail("not_in_file", "Altium saved the sheet, but the part is not in the file.", "Look at the sheet in Altium.", component=brief(c), placed=placed)
    return {"placed": placed, "saved": save, "verified": save, "component": brief(c),
            "_hint": "Wire it with altium_sch_connect; altium_annotate numbers a '?' designator."}


@verb("Read from the workspace itself, through the AdomWorkspace extension in the running Altium: connection and rights, one component as it is now, lifecycle definitions.",
      {"command": "WorkspaceStatus (default), InspectComponent, InspectRevision, DownloadRevision, ListProjects or LifeCycles", "guid": "InspectComponent: item GUID (itemGuid in other replies); InspectRevision: revision GUID",
       "name": "InspectComponent: item name, when no guid", "vault": "workspace GUID, only when several are connected", "match": "ListProjects: part of the project name", "instance": "which Altium, by folder name (AD26) or pid; needed when several have the extension loaded"},
      {"command": "string", "data": "the workspace's answer"}, {"command": "InspectComponent", "guid": "<itemGuid>"},
      pitfalls=("Needs the extension installed and loaded once per Altium session (AdomWorkspace:Start).",), related=("component", "status"))
def live_read(args, caller):
    command = args.get("command") or "WorkspaceStatus"
    sent = {k: args[a] for k, a in (("Guid", "guid"), ("Hrid", "name"), ("Vault", "vault"), ("Match", "match")) if args.get(a)}
    data = live.ask(command, sent, instance=args.get("instance"))
    return {"command": command, "data": data, **({"warnings": data.pop("warnings")} if "warnings" in data else {})}


@verb("Check that this Altium and the extension still work together: reads and dry runs only, nothing is changed. Run it after Altium or this bridge was updated.",
      {"workspace": "optional", "instance": "which Altium, by folder name (AD26) or pid; needed when several have the extension loaded"},
      {"passed": "bool", "checks": "[{check, ok, ms, detail}]", "warnings": "an untested Altium version, or an extension that is not this bridge's"},
      pitfalls=("A pass on an untested Altium does not open it for writes; that takes a bridge version that lists it.",), related=("extension", "live_read"))
def self_test(args, caller):
    lib, instance, checks, warnings = STORE.get(args.get("workspace")), args.get("instance"), [], []
    vault = str(uuid.UUID(lib.info["workspaceId"]))
    part = next((c for c in lib.components if c.get("mpn") and c.get("revisionGuid")), None)
    if not part:
        return fail("nothing_to_test_with", "The workspace library has no part with an MPN.", "Open the Components panel in Altium so that it syncs the library.")

    def step(name, command, sent, good, **how):
        started, data = time.time(), {}
        try:
            data = live.ask(command, sent, 20, instance=instance, **how)
            for w in data.pop("warnings", []):
                if w not in warnings:
                    warnings.append(w)
            problem = good(data)
        except LibraryError as e:
            if e.code in ("live_several", "live_not_loaded", "no_such_instance") or e.code.startswith("extension_"):
                raise
            problem = "%s: %s" % (e.code, e)
        except (KeyError, TypeError, AttributeError) as e:
            problem = "unexpected answer: %s %s" % (type(e).__name__, e)
        checks.append({"check": name, "ok": not problem, "ms": round((time.time() - started) * 1000), **({"detail": problem} if problem else {})})
        return data
    same = lambda a, b: (a or "").strip("{}").upper() == (b or "").strip("{}").upper()
    step("connected to the workspace", "WorkspaceStatus", {}, lambda d: None if any(same(v["guid"], vault) and v["enabled"] for v in d["vaults"]) else "Altium is not connected to it")
    step("read a component", "InspectComponent", {"Guid": part["itemGuid"], "Vault": vault},
         lambda d: None if same(d["item"]["guid"], part["itemGuid"]) and d["latestRevision"]["parameters"] else "not the part that was asked for")
    step("read a revision", "InspectRevision", {"Guid": part["revisionGuid"], "Vault": vault}, lambda d: None if d.get("ok") else "no answer")
    step("read the lifecycles", "LifeCycles", {"Vault": vault}, lambda d: None if d.get("ok") else "no answer")
    step("read the folders", "ListFolders", {"Vault": vault}, lambda d: None if d.get("ok") else "no answer")
    projects = step("list the projects", "ListProjects", {}, lambda d: None if d.get("ok") else "no answer")
    planned = lambda d: None if d.get("ok") and d["committed"] is False and d["plan"] else "the dry run did not come back as a plan"
    name = "ADOM-TEST-SELF%s" % uuid.uuid4().hex[:8].upper()
    step("plan a component (dry run)", "CreateTestComponent", {"Source": part["itemGuid"], "Name": name, "Vault": vault}, planned, rehearse=True)
    store = next((r for r in projects.get("repositories") or [] if r.get("guid")), None)
    if store:
        step("plan a project (dry run)", "CreateTestProject", {"Name": name, "Repository": store["guid"], "Vault": vault}, planned, rehearse=True)
    passed = all(c["ok"] for c in checks)
    return {"passed": passed, "checks": checks, "usedPart": part["id"], "warnings": warnings,
            "_hint": None if passed else "Do not write to the workspace from this Altium until the failed checks are understood."}


@verb("Create one test component (ADOM-TEST-...) in the workspace, modelled on an existing part. A dry run unless commit is true.",
      {"source": "itemGuid of the part to model it on", "name": "ADOM-TEST- plus up to 20 capitals or digits", "vault": "workspace GUID (required)",
       "symbol": "optional: revision GUID of an ADOM-TEST- symbol to use instead", "footprint": "optional: same for the footprint",
       "commit": "true to create it; ask the user first", "instance": "which Altium, by folder name (AD26) or pid; needed when several have the extension loaded"},
      {"committed": "bool", "plan": "what is or would be sent"}, pitfalls=("After a timeout, read the plan's itemGuid back before trying again.",),
      related=("live_read",), risk="write")
def create_test_component(args, caller):
    need(args, "source", "name", "vault")
    return send_test("CreateTestComponent", args, Symbol="symbol", Footprint="footprint")


@verb("Upload one test symbol or footprint (ADOM-TEST-...) to the workspace. A dry run unless commit is true.",
      {"source": "revision GUID of an existing symbol or footprint, for folder and lifecycle", "name": "ADOM-TEST- plus up to 30 capitals, digits or hyphens",
       "file": "Windows path of a .SchLib or .PcbLib that holds only this item", "vault": "workspace GUID (required)", "commit": "true to upload it; ask the user first", "instance": "which Altium, by folder name (AD26) or pid; needed when several have the extension loaded"},
      {"committed": "bool", "plan": "what is or would be sent"}, pitfalls=("After a timeout, read the plan's revisionGuid back before trying again.",),
      related=("create_test_component", "live_read"), risk="write")
def create_test_model(args, caller):
    need(args, "source", "name", "vault", "file")
    return send_test("CreateTestModel", args, File="file")


@verb("Link parts already placed on an open sheet to a workspace component revision. Changes the open sheet only; save it afterwards.",
      {"sheet": "Windows path of the open .SchDoc", "designators": "R1,R2", "component": "component revision GUID", "vault": "workspace GUID (required)", "instance": "which Altium, by folder name (AD26) or pid; needed when several have the extension loaded"},
      {"linked": "[{designator, itemGuid, revisionGuid}]"}, related=("check_design",), risk="write")
def link_parts(args, caller):
    need(args, "sheet", "designators", "component", "vault")
    out = live.ask("LinkParts", {k: args[k.lower()] for k in ("Sheet", "Designators", "Component", "Vault")}, 55, writing=True, instance=args.get("instance"))
    if not out.get("ok"):
        return fail("not_all_linked", "Some of the named parts were not found on the sheet.", "Check the designators.", linked=out.get("linked"))
    return {"linked": out["linked"], "_hint": "Save the sheet (altium_save)."}


PROJECT_ACTIONS = {"create": ("CreateTestProject", ("description", "repository", "commit")), "checkout": ("CheckoutTestProject", ("folder",)),
                   "start": ("StartTestProject", ("folder",)), "push": ("PushTestProject", ("folder",)),
                   "commit": ("CommitTestProject", ("folder", "files", "message")), "describe": ("UpdateTestProject", ("description",)),
                   "move": ("MoveTestProject", ("folder", "commit")),
                   "history": ("TestProjectHistory", ("folder", "file"))}


@verb("Create a test project (ADOM-TEST-...) in the workspace, check it out, commit files to it, or change its description. Other projects are refused.",
      {"action": "create | start | commit | push | checkout | describe | move | history", "name": "ADOM-TEST- plus up to 30 capitals, digits or hyphens", "vault": "workspace GUID (required)",
       "description": "create, describe", "repository": "create: repository GUID from live_read ListProjects", "commit": "create, move: true to do it; otherwise a dry run",
       "folder": "start, commit, push, checkout, history: folder under %LOCALAPPDATA%\\AdomWorkspace\\test", "files": "commit: a.PrjPcb,b.SchDoc", "file": "history: one file name", "message": "commit: the comment", "instance": "which Altium, by folder name (AD26) or pid; needed when several have the extension loaded"},
      {"result": "what Altium reported"}, pitfalls=("Read the project back (checkout into a new folder) to confirm a commit.",),
      related=("live_read",), risk="write")
def test_project(args, caller):
    need(args, "action", "name", "vault")
    if args["action"] not in PROJECT_ACTIONS:
        return fail("bad_argument", "No action named %r." % args["action"], "Use one of: %s." % ", ".join(PROJECT_ACTIONS))
    command, takes = PROJECT_ACTIONS[args["action"]]
    sent = {"Name": args["name"], "Vault": args["vault"]}
    for k in takes:
        if k == "commit":
            if args.get("commit") is True:
                sent["Commit"] = "true"
        elif args.get(k):
            sent[k.capitalize()] = args[k]
    out = live.ask(command, sent, 55, writing=command in live.WRITES, instance=args.get("instance"))
    if not out.get("ok"):
        return fail("workspace_refused", str(out.get("error") or "no reason given"), "List the projects (live_read ListProjects) to see what exists.", result=out)
    return {"result": out}


def send_test(command, args, **more):
    sent = {"Source": args["source"], "Name": args["name"], "Vault": args["vault"], **{k: args[a] for k, a in more.items() if args.get(a)}}
    if args.get("commit") is True:
        sent["Commit"] = "true"
    out = live.ask(command, sent, 55, writing=True, instance=args.get("instance"))
    if not out.get("ok"):
        return fail("workspace_refused", "; ".join(out.get("problems") or ["no reason given"]), "Read plan.itemGuid back to confirm nothing was created.", plan=out.get("plan"))
    return {"committed": out["committed"], "plan": out["plan"]}


@verb("Install, update or remove the Altium extension that the live verbs need, or list the Altium installations and whether each has it.",
      {"action": "status (default) | install | remove", "install": "which Altium, as status lists it; needed when several could take it"},
      {"installations": "status: [{install, name, version, hostsNet, supported, running, registered, installedVersion, tested, health, fix}]", "changed": "install, remove: bool"},
      {"action": "status"},
      pitfalls=("That Altium must be closed for install and remove. This verb never closes it.",
                "After installing, start Altium and run altium_run_command {\"command\": \"AdomWorkspace:Start\"} once per session."),
      related=("live_read",), risk="write")
def _extension(args, caller):
    action = args.get("action") or "status"
    if action not in ("status", "install", "remove"):
        return fail("bad_argument", "No action named %r." % action, "Use status, install or remove.")
    items = extension.survey()
    if action == "status":
        wrong = [i for i in items if i["health"] not in ("ok", "not_installed", "not_supported")]
        return {"installations": items, "bundledBuilds": extension.bundled(), "testedAltiumVersions": extension.tested_versions(), "version": VERSION,
                "_hint": "Needs reinstalling in: %s. Offer it to the user; each one's fix says how." % ", ".join(i["install"] for i in wrong) if wrong else None}
    item = extension.choose(items if action == "install" else [{**i, "supported": bool(i["listFile"] and i["registered"])} for i in items], args.get("install"))
    return {**extension.change(action, item, VERSION + ".0"),
            "_hint": "Start Altium, then altium_run_command {\"command\": \"AdomWorkspace:Start\"}." if action == "install" else None}


@verb("Called by Adom Bridge when this bridge is removed. Takes the extension out of every Altium that is closed.")
def uninstall(args, caller):
    removed, left = [], []
    for item in extension.survey() if os.name == "nt" else []:
        if item["registered"] or item["filesPresent"]:
            try:
                removed.append(extension.change("remove", item, None)["install"])
            except LibraryError as e:
                left.append({"install": item["install"], "reason": str(e)})
    return {"removed": removed, "left": left, "_hint": "Close Altium and run altiumws_extension {\"action\": \"remove\"} before removing this bridge." if left else None}


# ---- server ------------------------------------------------------------------------------------

def run(command, args, caller):
    started = time.time()
    entry = VERBS.get(command)
    if not entry:
        out = fail("unknown_verb", "No verb named %r." % command, "altiumws_describe lists the verbs.")
    elif not isinstance(args, dict):
        out = fail("bad_argument", "Arguments must be a JSON object.", "altiumws_describe shows an example for each verb.")
    else:
        try:
            out = {"success": True, **entry["fn"](args, caller)}
        except LibraryError as e:
            out = fail(e.code, str(e), e.hint)
        except Exception as e:                   # a bug must reach the caller as a reply, and the log as a traceback
            traceback.print_exc()
            out = fail("internal_error", "%s: %s" % (type(e).__name__, e), "This is a fault in the bridge. Report it with the call that caused it.")
    out.setdefault("windowEtiquette", "background")
    out["durationMs"] = round((time.time() - started) * 1000)
    if out.get("_hint", 0) is None:
        del out["_hint"]
    return out


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def reply(self, body, code=200):
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path.split("?")[0] == "/health":
            n = len(installations())
            self.reply({"ok": True, "version": VERSION, "led": "green" if n else "yellow",
                        "summary": "ready" if n else "no workspace synced"})
        else:
            self.reply({"error": "not found"}, 404)

    def do_POST(self):
        raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        # Web pages cannot set this content type without a CORS preflight, which is never granted.
        if self.path.split("?")[0] != "/command" or "application/json" not in (self.headers.get("Content-Type") or ""):
            return self.reply({"error": "POST JSON to /command"}, 404)
        try:
            body = json.loads(raw or b"{}")
            command, args = body.get("command"), body.get("args") or {}
        except (ValueError, AttributeError):
            return self.reply(fail("bad_request", "The request body is not a JSON object.", "Send {command, args}."), 400)
        caller = {k: v for k, v in self.headers.items() if k.lower().startswith("x-adom-caller-")}
        self.reply(run(command, args, caller))

    def log_message(self, fmt, *a):
        if "/health" not in (a[0] if a else ""):
            print(time.strftime("%H:%M:%S"), fmt % a, flush=True)


def warm():
    try:
        lib = STORE.get()
        print("loaded %d components in %d ms" % (len(lib.components), lib.load_ms), flush=True)
    except LibraryError as e:
        print("not loaded: %s" % e, flush=True)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=0)
    port = ap.parse_known_args()[0].port
    server = ThreadingHTTPServer((os.environ.get("ADOM_BIND_HOST", "127.0.0.1"), port), Handler)
    print("altium-workspace bridge %s on 127.0.0.1:%d" % (VERSION, server.server_address[1]), flush=True)
    threading.Thread(target=warm, daemon=True).start()
    server.serve_forever()
