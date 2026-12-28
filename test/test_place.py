"""Run: python3 test/test_place.py. What altiumws_place sends and what it accepts as done; Altium is not needed."""
import os
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "..", "bridge")]
import fixture                                 # noqa: E402

TMP = tempfile.TemporaryDirectory()
fixture.build(TMP.name)
os.environ["ALTIUMWS_PROGRAMDATA"] = TMP.name
import live                                    # noqa: E402
import schfile                                 # noqa: E402
import server                                  # noqa: E402


class Place(unittest.TestCase):
    def setUp(self):
        self.rev = server.STORE.get(None).find("INA190A1IDCKR")["revisionGuid"]

    def place(self, reply, in_file=True, **args):
        rows = [{"designator": "U1", "revisionGuid": self.rev}] if in_file else []
        with mock.patch.object(live, "ask", return_value=reply) as self.ask, mock.patch.object(schfile, "read_sheet", return_value=rows):
            return server.run("altiumws_place", {"id": "INA190A1IDCKR", "sheet": "C:/a.SchDoc", "x": 1000, "y": 2000, "designator": "U1", **args}, {})

    def good(self, **more):
        return {"ok": True, "saved": True, "placed": {"designator": "U1", "revisionGuid": self.rev.lower()}, **more}

    def test_sends_the_revision_by_guid_and_checks_the_file(self):
        self.assertTrue(self.place(self.good(), instance="AD26")["verified"])
        command, sent = self.ask.call_args[0][:2]
        self.assertEqual((command, sent["Component"], sent["Sheet"], sent["X"], sent["Save"]), ("PlacePart", self.rev, "C:\\a.SchDoc", "1000", "true"))
        self.assertEqual(sent["Vault"].replace("-", ""), server.STORE.get(None).info["workspaceId"])
        self.assertEqual(self.ask.call_args[1]["instance"], "AD26")
        live.request_line(command, sent, True)                      # every argument is on the allowed list

    def test_never_reports_a_part_that_is_not_there(self):
        self.assertEqual(self.place(self.good(), in_file=False)["errorCode"], "not_in_file")
        self.assertEqual(self.place(self.good(saved=False))["errorCode"], "not_saved")
        self.assertEqual(self.place({"ok": False, "error": "x"})["errorCode"], "not_placed")
        self.assertEqual(self.place(self.good(placed={"designator": "U1", "revisionGuid": "other"}))["errorCode"], "not_placed")

    def test_without_saving_it_is_not_called_verified(self):
        r = self.place(self.good(saved=False), save=False)
        self.assertEqual((r["success"], r["verified"]), (True, False))
        self.assertNotIn("Save", self.ask.call_args[0][1])

    def test_bad_position(self):
        self.assertEqual(self.place(self.good(), x=10.5)["errorCode"], "bad_argument")
        self.ask.assert_not_called()


if __name__ == "__main__":
    unittest.main()
