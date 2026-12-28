"""Run: python3 test/test_live.py. The pipe protocol and the command allowlist; Altium is not needed."""
import io
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "bridge"))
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


if __name__ == "__main__":
    unittest.main()
