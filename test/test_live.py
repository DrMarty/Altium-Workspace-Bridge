"""Run: python3 test/test_live.py. The pipe protocol and the command allowlist; Altium is not needed."""
import io
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "bridge"))
import extension                               # noqa: E402
import live                                    # noqa: E402
from library import LibraryError               # noqa: E402


class Live(unittest.TestCase):
    def code(self, fn, *a):
        with self.assertRaises(LibraryError) as e:
            fn(*a)
        return e.exception.code

    def test_line(self):
        self.assertEqual(live.request_line("InspectComponent", {"Guid": "AB-1"}), "run InspectComponent Guid=AB-1")
        self.assertEqual(live.request_line("WorkspaceStatus", {}), "run WorkspaceStatus")

    def test_only_listed_reads_and_no_injection(self):
        self.assertEqual(self.code(live.request_line, "DeleteItems", {}), "unknown_command")
        self.assertEqual(self.code(live.request_line, "LifeCycles", {"Guid": "x"}), "bad_argument")
        self.assertEqual(self.code(live.request_line, "InspectComponent", {"Hrid": "a|Cmd=b"}), "bad_argument")
        self.assertEqual(self.code(live.request_line, "InspectComponent", {"Hrid": "a\nrun b"}), "bad_argument")

    def test_write_command_needs_the_write_path(self):
        args = {"Name": "ADOM-TEST-1", "Commit": "true"}
        self.assertEqual(self.code(live.request_line, "CreateTestComponent", args), "unknown_command")
        self.assertEqual(live.request_line("CreateTestComponent", args, True), "run CreateTestComponent Name=ADOM-TEST-1|Commit=true")
        self.assertEqual(self.code(live.request_line, "LifeCycles", {}, True), "unknown_command")

    def test_reply(self):
        good = io.BytesIO(b'working\n{"ok": true, "n": "\xc2\xb5"}\n\x040\n')
        self.assertEqual(live.parse(*live.read_reply(good)), {"ok": True, "n": "\u00b5"})
        self.assertEqual(self.code(lambda: live.parse(*live.read_reply(io.BytesIO(b"No such item\n\x041\n")))), "live_command_failed")
        self.assertEqual(self.code(lambda: live.parse(*live.read_reply(io.BytesIO(b'{"ok": true}\n\x041\n')))), "live_command_failed")
        stale = b'[hot] Reload deferred until the running module code completes.\n{"ok": true}\n\x040\n'
        self.assertEqual(self.code(lambda: live.parse(*live.read_reply(io.BytesIO(stale)))), "live_busy")
        self.assertEqual(self.code(live.parse, ["BUSY: Altium is still running an earlier command."], 1), "live_busy")
        self.assertTrue(live.NAME.match("AdomWorkspace.123") and live.NAME.match("AdomWorkspace.HotReload.123"))
        self.assertEqual(self.code(live.request_line, "CommitTestProject", {"Name": "ADOM-TEST-1"}), "unknown_command")
        self.assertEqual(self.code(live.read_reply, io.BytesIO(b"half")), "live_no_answer")

    def test_which_altium(self):
        a, b = "AdomWorkspace.11", "AdomWorkspace.HotReload.22"
        procs = [(11, r"C:\Program Files\Altium\AD26\X2.EXE"), (22, r"D:\Altium\ADDevelop\X2.EXE")]
        self.assertEqual(live.pick([a], None, []), a)
        self.assertEqual((live.pick([a, b], "ad26", procs), live.pick([a, b], 22, procs)), (a, b))
        self.assertEqual(self.code(live.pick, [a, b], None, procs), "live_several")
        self.assertEqual(self.code(live.pick, [a], "ADDevelop", procs), "no_such_instance")

    def test_not_loaded(self):
        self.assertEqual(self.code(live.ask, "WorkspaceStatus", {}), "live_not_loaded")

    def answer(self, version="26.12.2.8", health="ok", pipe="AdomWorkspace.11", command="WorkspaceStatus", args=None, **how):
        """ask() against a made-up Altium: an ordinary file stands in for the pipe, so the request can be read back."""
        exe = "/pf/ADDevelop/X2.EXE"
        item = {"install": "ADDevelop", "name": "Altium", "version": version, "folder": "/pf/ADDevelop", "running": True, "health": health, "fix": "reinstall"}
        with tempfile.TemporaryDirectory() as t:
            open(os.path.join(t, pipe), "w").close()
            with mock.patch.multiple(live, PIPES=t + "/", read_reply=lambda p: (['{"ok": true}'], 0)), \
                    mock.patch.multiple(extension, running=lambda: [(11, exe)], survey=lambda **k: [item], file_version=lambda p: version):
                try:
                    return live.ask(command, args or {}, **how)
                finally:
                    with open(os.path.join(t, pipe)) as f:
                        self.sent = f.read()

    def test_untested_altium_reads_with_a_warning_and_never_writes(self):
        write = {"command": "PlacePart", "args": {"X": "1"}, "writing": True}
        self.assertNotIn("warnings", self.answer())
        self.assertTrue(self.answer(**write)["ok"])
        self.assertIn("run PlacePart", self.sent)
        for version in ("26.12.3.1", "27.0.0.1", None):
            self.assertIn("not been tested", self.answer(version)["warnings"][0])
            for command in live.WRITES:
                self.assertEqual((self.code(lambda: self.answer(version, command=command, writing=True)), self.sent), ("altium_untested", ""))

    def test_a_different_extension_never_writes(self):
        write = {"command": "PlacePart", "args": {"X": "1"}, "writing": True}
        for health in ("wrong_build", "different_version", "incomplete"):
            self.assertIn("reinstall", self.answer(health=health)["warnings"][0])
            self.assertEqual((self.code(lambda: self.answer(health=health, **write)), self.sent), ("extension_" + health, ""))
        self.assertTrue(self.answer(health="different_version", pipe="AdomWorkspace.HotReload.11", **write)["ok"])     # a developer build

    def test_rehearsals_never_commit(self):
        self.assertTrue(self.answer("99.0.0.0", command="CreateTestProject", args={"Name": "x"}, rehearse=True)["ok"])
        self.assertEqual((self.code(lambda: self.answer(command="CreateTestProject", args={"Commit": "true"}, rehearse=True)), self.sent), ("bad_argument", ""))
        self.assertEqual((self.code(lambda: self.answer(command="PlacePart", rehearse=True)), self.sent), ("bad_argument", ""))

    def test_why_nothing_is_loaded(self):
        item = {"install": "AD26", "name": "Altium", "version": "26", "running": True, "health": "wrong_build", "fix": "reinstall"}
        self.assertEqual((live.not_loaded([item]).code, live.not_loaded([item]).hint), ("extension_wrong_build", "reinstall"))
        self.assertIn("AdomWorkspace:Start", live.not_loaded([{**item, "health": "ok"}]).hint)
        self.assertIn("altium_launch", live.not_loaded([{**item, "running": False}]).hint)


if __name__ == "__main__":
    unittest.main()
