"""Talks to the AdomWorkspace extension inside a running Altium, over its current-user-only named pipe."""
import json
import os
import re
import threading

import extension
from library import LibraryError

PIPES = "\\\\.\\pipe\\"
NAME = re.compile(r"^AdomWorkspace\.(?:HotReload\.)?(\d+)$")          # HotReload: a developer build
END = "\x04"
# The only commands this bridge will send. All of them read.
READS = {"WorkspaceStatus": (), "InspectComponent": ("Guid", "Hrid", "Vault"), "InspectRevision": ("Guid", "Vault"), "LifeCycles": ("Vault",), "DownloadRevision": ("Guid", "Vault"), "ListProjects": ("Match",), "ListFolders": ("Vault",), "TestProjectHistory": ("Name", "Folder", "File", "Vault")}


# The commands that write. Workspace writes accept only items named ADOM-TEST-...; PlacePart and LinkParts change a local sheet.
WRITES = {"CreateTestComponent": ("Source", "Name", "Vault", "Symbol", "Footprint", "Commit"),
          "PlacePart": ("Sheet", "Component", "X", "Y", "Vault", "Designator", "Save"),
          "LinkParts": ("Sheet", "Designators", "Component", "Vault"),
          "CreateTestProject": ("Name", "Description", "Repository", "Vault", "Commit"),
          "MoveTestProject": ("Name", "Folder", "Vault", "Commit"),
          "CheckoutTestProject": ("Name", "Folder", "Vault"),
          "StartTestProject": ("Name", "Folder", "Vault"),
          "PushTestProject": ("Name", "Folder", "Vault"),
          "CommitTestProject": ("Name", "Folder", "Files", "Message", "Vault"),
          "UpdateTestProject": ("Name", "Description", "Vault"),
          "CreateTestModel": ("Source", "Name", "File", "Vault", "Commit")}
# The write commands that only report a plan when Commit is absent.
REHEARSALS = ("CreateTestComponent", "CreateTestProject")


def pipes():
    try:
        return [n for n in os.listdir(PIPES) if NAME.match(n)]
    except OSError:
        return []


def request_line(command, args, writing=False):
    allowed = WRITES if writing else READS
    if command not in allowed:
        raise LibraryError("unknown_command", "No live command named %r." % command, "Use one of: %s." % ", ".join(allowed))
    parts = []
    for k, v in (args or {}).items():
        if k not in allowed[command]:
            raise LibraryError("bad_argument", "%s takes no argument %r." % (command, k), "It takes: %s." % (", ".join(allowed[command]) or "nothing"))
        if not isinstance(v, str) or re.search(r"[|\r\n]", v):
            raise LibraryError("bad_argument", "%s must be plain text without | or line breaks." % k, "Correct the value.")
        parts.append("%s=%s" % (k, v))
    return ("run %s %s" % (command, "|".join(parts))).strip()


def read_reply(stream):
    lines = []
    for raw in stream:
        line = raw.decode("utf-8", "replace").rstrip("\r\n")
        if line.startswith(END):
            return lines, int(line[1:])
        lines.append(line)
    raise LibraryError("live_no_answer", "Altium closed the connection before it finished.", "Check that Altium is still running, then try again.")


def pick(names, instance, processes):
    """The pipe of the Altium meant by a pid or an installation folder name. With several loaded, never a guess."""
    found = [(int(NAME.match(n)[1]), n) for n in names]
    where = {pid: re.split(r"[\\\\/]", path)[-2] for pid, path in processes if path}
    if instance not in (None, ""):
        found = [(pid, n) for pid, n in found if str(instance).lower() in (str(pid), where.get(pid, "").lower())]
    if len(found) == 1:
        return found[0][1]
    known = ", ".join("%s (pid %d)" % (where.get(int(NAME.match(n)[1]), "Altium"), int(NAME.match(n)[1])) for n in names)
    if not found:
        raise LibraryError("no_such_instance", "No Altium called %r has the extension loaded." % instance,
                           "Loaded in: %s. In another one, run altium_run_command {\"command\": \"AdomWorkspace:Start\", \"instance\": \"...\"} first." % known)
    raise LibraryError("live_several", "%d copies of Altium have the extension loaded: %s." % (len(found), known), "Say which one with instance: its name or pid.")


def not_loaded(items, instance=None):
    """Why no running Altium answers: the extension is absent, broken, built for another .NET version, or just not started."""
    open_now = [i for i in items if i["running"] and str(instance or i["install"]).lower() == i["install"].lower()]
    broken = [i for i in open_now if i["health"] != "ok"]
    if open_now and len(broken) == len(open_now):
        i = broken[0]
        return LibraryError("extension_" + i["health"], "The extension in %s %s cannot be used: %s." % (i["name"], i["version"], i["health"].replace("_", " ")), i["fix"])
    return LibraryError("live_not_loaded", "The AdomWorkspace extension is not loaded in Altium.",
                        "Run altium_run_command {\"command\": \"AdomWorkspace:Start\"} once per Altium session." if open_now else "Start Altium (altium_launch) first.")


def check(pipe, processes, items):
    """What is wrong with using this Altium: [(error code, message, what to do)]. Empty for a tested version with this bridge's own extension."""
    m = NAME.match(pipe)
    path = next((p for pid, p in processes if pid == int(m[1])), None)
    item = next((i for i in items if path and extension.same(os.path.dirname(path), i["folder"])), None)
    version, out = path and extension.file_version(path), []
    if not extension.is_tested(version):
        out.append(("altium_untested", "This bridge has not been tested on Altium %s." % (version or "of unknown version"),
                    "Reads still work; writes are refused. Look for a newer version of this bridge. altiumws_self_test shows what works."))
    if "HotReload" not in pipe and (item is None or item["health"] != "ok"):
        out.append(("extension_" + (item["health"] if item else "unknown"), "The extension loaded in Altium is not the one this bridge carries.",
                    (item and item["fix"]) or "altiumws_extension {\"action\": \"status\"} shows each installation."))
    return out


def ask(command, args, timeout=45, writing=False, instance=None, rehearse=False):
    """Send one command. Every call checks the Altium that will answer: on one that is not tested, reads carry a warning and writes are refused.
    rehearse: a write command as a dry run, for the self-test; it can never carry Commit."""
    if rehearse and (command not in REHEARSALS or "Commit" in args):
        raise LibraryError("bad_argument", "%s cannot be rehearsed like that." % command, "Report this as a fault in the bridge.")
    line, names = request_line(command, args, writing or rehearse), pipes()
    if not names:
        raise not_loaded(extension.survey() if os.name == "nt" else [], instance)
    processes = extension.running()
    try:
        pipe = pick(names, instance, processes)
    except LibraryError as e:
        why = not_loaded(extension.survey(), instance) if e.code == "no_such_instance" else e
        raise why if why.code.startswith("extension_") else e
    problems = check(pipe, processes, extension.survey(exes=[p for _, p in processes]))
    if problems and writing:
        raise LibraryError(problems[0][0], problems[0][1] + " Nothing was sent.", problems[0][2])
    box = {}

    def work():
        try:
            with open(PIPES + pipe, "r+b", buffering=0) as p:
                p.write((line + "\n").encode("utf-8"))
                box["reply"] = read_reply(p)
        except Exception as e:                      # handed to the waiting thread
            box["error"] = e

    t = threading.Thread(target=work, daemon=True)
    t.start()
    t.join(timeout)
    if t.is_alive():
        raise LibraryError("live_timeout", "Altium did not answer within %d s." % timeout, "A dialog may be open in Altium: check altium_check_dialogs.")
    if isinstance(box.get("error"), LibraryError):
        raise box["error"]
    if "error" in box:
        raise LibraryError("live_failed", "Could not talk to Altium: %s" % box["error"], "Try again; if it repeats, restart Altium.")
    out = parse(*box["reply"])
    if problems:
        out["warnings"] = ["%s %s" % (message, hint) for _, message, hint in problems]
    return out


def parse(lines, code):
    if any("Reload deferred" in text or text.startswith("BUSY:") for text in lines):
        raise LibraryError("live_busy", "An earlier command is still open in Altium, so the answer to this one is not used.",
                           "A message box is probably waiting: list Altium's windows with altium_window_info and look at any small one.")
    for text in reversed(lines):
        if text.startswith("{"):
            try:
                out = json.loads(text)
            except ValueError:
                continue
            if code == 0:
                return out
    raise LibraryError("live_command_failed", "\n".join(lines)[:2000] or "Altium gave no reason (exit %d)." % code, "Correct the arguments and try again.")
