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


def ask(command, args, timeout=45, writing=False, instance=None):
    line, names = request_line(command, args, writing), pipes()
    if not names:
        raise LibraryError("live_not_loaded", "The AdomWorkspace extension is not loaded in Altium.",
                           "Run altium_run_command {\"command\": \"AdomWorkspace:Start\"} once per Altium session. Not installed yet: altiumws_extension {\"action\": \"install\"}.")
    pipe = pick(names, instance, extension.running() if len(names) > 1 or instance not in (None, "") else [])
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
    return parse(*box["reply"])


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
