"""Run: python3 test/test_self_test.py. What altiumws_self_test sends and how it judges the answers; Altium is not needed."""
import os
import sys
import tempfile
import unittest
import uuid
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "..", "bridge")]
import fixture                                 # noqa: E402

TMP = tempfile.TemporaryDirectory()
fixture.build(TMP.name)
os.environ["ALTIUMWS_PROGRAMDATA"] = TMP.name
import live                                    # noqa: E402
import server                                  # noqa: E402
from library import LibraryError               # noqa: E402


class SelfTest(unittest.TestCase):
    def run_it(self, **change):
        vault = str(uuid.UUID(server.STORE.get(None).info["workspaceId"]))
        plan = {"ok": True, "committed": False, "plan": {"name": "x"}}
        good = {"WorkspaceStatus": lambda a: {"vaults": [{"guid": vault.upper(), "enabled": True}]},
                "InspectComponent": lambda a: {"item": {"guid": a["Guid"]}, "latestRevision": {"parameters": [1]}},
                "ListProjects": lambda a: {"ok": True, "repositories": [{"guid": "r"}]},
                "CreateTestComponent": lambda a: plan, "CreateTestProject": lambda a: plan, **change}
        self.sent = []

        def ask(command, args, timeout=45, writing=False, instance=None, rehearse=False):
            self.sent.append((command, args, writing, rehearse))
            live.request_line(command, args, rehearse)              # every command and argument is on the allowed list
            return dict(good.get(command, lambda a: {"ok": True})(args), warnings=["w"])
        with mock.patch.object(live, "ask", ask):
            return server.run("altiumws_self_test", {}, {})

    def test_passes_and_never_writes(self):
        r = self.run_it()
        self.assertEqual((r["success"], r["passed"], len(r["checks"]), r["warnings"]), (True, True, 8, ["w"]), r)
        for command, args, writing, rehearse in self.sent:
            self.assertFalse(writing or "Commit" in args)
            self.assertEqual(rehearse, command in live.WRITES)

    def test_each_fault_is_reported_and_the_rest_still_runs(self):
        def broken(a):
            raise LibraryError("live_command_failed", "MissingMethodException", "x")
        for change in ({"LifeCycles": broken}, {"InspectComponent": lambda a: {}}, {"WorkspaceStatus": lambda a: {"vaults": []}},
                       {"CreateTestComponent": lambda a: {"ok": True, "committed": True, "plan": {"n": 1}}}):
            r = self.run_it(**change)
            self.assertEqual((r["passed"], [c["ok"] for c in r["checks"]].count(False), len(r["checks"])), (False, 1, 8), r)

    def test_not_loaded_is_an_error_not_a_failed_check(self):
        def absent(a):
            raise LibraryError("extension_wrong_build", "x", "reinstall")
        self.assertEqual(self.run_it(WorkspaceStatus=absent)["errorCode"], "extension_wrong_build")


if __name__ == "__main__":
    unittest.main()
