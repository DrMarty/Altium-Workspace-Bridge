"""Run: python3 test/test_bridge.py. Starts the real server on a made-up workspace; Altium is not needed."""
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import fixture                                                       # noqa: E402
from fixture import guid                                             # noqa: E402



class Bridge(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.index = fixture.build(cls.tmp.name)
        env = {**os.environ, "ALTIUMWS_PROGRAMDATA": cls.tmp.name}
        cls.proc = subprocess.Popen([sys.executable, os.path.join(HERE, "..", "bridge", "server.py"), "--port", "0"], env=env, stdout=subprocess.PIPE, text=True)
        cls.port = int(cls.proc.stdout.readline().rsplit(":", 1)[1])

    @classmethod
    def tearDownClass(cls):
        cls.proc.kill()
        cls.proc.wait()
        cls.proc.stdout.close()
        cls.tmp.cleanup()

    def call(self, verb, headers=None, **args):
        req = urllib.request.Request("http://127.0.0.1:%d/command" % self.port, json.dumps({"command": "altiumws_" + verb, "args": args}).encode(),
                                     {"Content-Type": "application/json", **(headers or {})})
        with urllib.request.urlopen(req, timeout=20) as r:
            return json.load(r)

    def ids(self, **args):
        return [c["id"] for c in self.call("search", **args)["results"]]

    def test_status_and_health(self):
        s = self.call("status")
        self.assertEqual((s["success"], s["workspace"], s["components"]), (True, "Acme", len(fixture.PARTS)))
        with urllib.request.urlopen("http://127.0.0.1:%d/health" % self.port) as r:
            self.assertEqual(json.load(r)["led"], "green")

    def test_manifest_and_verbs_agree(self):
        with open(os.path.join(HERE, "..", "bridge", "bridge.json"), encoding="utf-8") as f:
            manifest = json.load(f)
        self.assertEqual(sorted(manifest["verbs"]), sorted(v["name"] for v in self.call("describe")["verbs"]))

    def test_values_are_understood(self):
        for q in ("100nF 0402", "0.1uF 0402", "0.1µF 0402 50V"):
            self.assertEqual(self.ids(query=q), ["CMP-1-1-2"], q)
        self.assertEqual(self.ids(query="4.7k 0603"), ["CMP-2-2-1"])
        self.assertEqual(self.ids(query="4k7"), ["CMP-2-2-1"])

    def test_metric_0402_is_not_0402(self):
        self.assertNotIn("CMP-1-3-1", self.ids(query="100nF 0402"))
        self.assertEqual(self.ids(query="100nF 01005"), ["CMP-1-3-1"])

    def test_wrong_voltage_does_not_match(self):
        self.assertEqual(self.ids(query="100nF 5V"), [])

    def test_mpn_from_part_choice(self):
        c = self.call("component", id="GRM155R71H104KE14D")["component"]
        self.assertEqual((c["id"], c["manufacturer"], c["mpnSource"]), ("CMP-1-1-2", "Murata", "partChoice"))

    def test_component_detail(self):
        c = self.call("component", id="ina190a1idckr")["component"]
        self.assertEqual(c["suppliers"], {"mouser": "595-INA190A1IDCKR"})
        self.assertEqual(c["links"][0]["url"], "https://example.com/ina190.pdf")
        self.assertEqual(c["parameters"]["TCR (ppm/°C)"], "5")
        self.assertEqual({m["kind"] for m in c["models"]}, {"symbol", "footprint"})
        self.assertFalse([k for k in c if k.startswith("_")])

    def test_parameter_missing_from_search_fields_comes_from_revision(self):
        self.assertEqual(self.call("component", id="CMP-1-1-2")["component"]["parameters"]["Voltage (V)"], "50")

    def test_revision_history(self):
        self.assertEqual([r["id"] for r in self.call("component", id="CMP-1-1-2")["component"]["revisions"]], ["CMP-1-1-1", "CMP-1-1-2"])

    def test_repeated_id_is_ambiguous_and_guid_resolves_it(self):
        r = self.call("component", id="CMP-0-1")
        self.assertEqual(r["errorCode"], "ambiguous_component")
        item = guid("CMP-0Zener")
        self.assertIn(item, r["error"])
        self.assertEqual(self.call("component", id=item)["component"]["name"], "Zener")

    def test_superseded_rows_are_ignored(self):
        self.assertEqual(self.ids(query="GHOST"), [])

    def test_placeholders_are_not_mpns(self):
        self.assertEqual({c["id"] for c in self.call("search", hasMpn=False)["results"]}, {"CMP-0-1"})

    def match(self, **line):
        l = self.call("match_bom", lines=[line])["lines"][0]
        return l["status"], [m["id"] for m in l["matches"]]

    def test_match_bom(self):
        self.assertEqual(self.match(ref="U1", mpn="INA190A1IDCKR"), ("exact", ["CMP-3-1-1"]))
        self.assertEqual(self.match(ref="U1", mpn="INA190A1IDCKT"), ("missing", []))
        self.assertEqual(self.match(ref="U1", mpn="INA190A1"), ("near", ["CMP-3-1-1"]))
        self.assertEqual(self.match(ref="C1", value="0.1uF", package="0402"), ("equivalent", ["CMP-1-1-2"]))

    def test_equivalents_meet_every_stated_rating(self):
        self.assertEqual(self.match(ref="C1", value="10uF 25V", package="1210"), ("equivalent", ["CMP-1-2-1"]))
        for line in ({"ref": "C1", "value": "10uF 100V", "package": "1210"}, {"ref": "C1", "value": "10uF C0G", "package": "1210"},
                     {"ref": "R1", "value": "10k 0.1%", "package": "0603"}, {"ref": "R1", "value": "10k NTC", "package": "0603"},
                     {"ref": "R1", "value": "10k", "package": "0603", "description": "1/4W"}):
            self.assertEqual(self.match(**line), ("missing", []), line)

    def test_check_design(self):
        proj = os.path.join(self.tmp.name, "b.PrjPcb")
        with open(proj, "w") as f:
            f.write("[Document1]\nDocumentPath=main.SchDoc\n[Document2]\nDocumentPath=gone.SchDoc\n")
        cap, name = guid("CMP-1-1CAP 100nF 50V X7R 0402"), "CAP 100nF 50V X7R 0402"
        fixture.schematic(os.path.join(self.tmp.name, "main.SchDoc"), [
            {"name": name, "ref": "C1", "item": cap, "rev": guid("CMP-1-1-1" + name), "vault": fixture.WS},
            {"name": name, "ref": "C2", "item": cap, "rev": guid("CMP-1-1-2" + name), "vault": fixture.WS},
            {"name": "X", "ref": "U9", "item": guid("i"), "rev": guid("r"), "vault": guid("elsewhere")},
            {"name": "INA", "ref": "U1", "params": {"MPN": "INA190A1IDCKR"}},
            {"name": "NOPE", "ref": "U2", "params": {"MPN": "NOPE12345", "Note": "µ"}}])
        r = self.call("check_design", path=proj)
        self.assertEqual(r["summary"], {"outdated": 1, "current": 1, "otherWorkspace": 1, "unlinkedAvailable": 1, "unlinkedMissing": 1})
        self.assertEqual((r["groups"][0]["designators"], r["groups"][0]["use"][0]["id"]), (["C1"], "CMP-1-1-2"))
        self.assertEqual([os.path.basename(m) for m in r["missingSheets"]], ["gone.SchDoc"])
        self.assertEqual(self.call("check_design", path=proj + "x")["errorCode"], "design_unreadable")

    def test_where_used_and_audit(self):
        self.assertEqual(self.call("where_used", model="RESC1608X55N")["count"], 2)
        found = {f["check"]: f["count"] for f in self.call("audit")["findings"]}
        self.assertEqual((found["missing_mpn"], found["missing_datasheet"], found["mpn_only_in_part_choice"]), (2, 5, 1))
        self.assertEqual(self.call("audit", checks=["x"])["errorCode"], "bad_argument")

    def test_model_files_stay_in_the_output_folder(self):
        out = os.path.join(self.tmp.name, "out")
        r = {m["kind"]: m for m in self.call("model_files", id="INA190A1IDCKR", outputDir=out)["models"]}
        self.assertFalse(r["symbol"]["cached"])
        self.assertEqual(os.path.dirname(r["footprint"]["savedTo"]), out)
        self.assertEqual(os.listdir(out), ["PCC-SC-70-6-1_SC-70-6.PcbLib"])
        self.assertIn("skipped", next(m for m in self.call("model_files", id="INA190A1IDCKR", outputDir=out)["models"] if m["kind"] == "footprint"))

    def test_index_changes_are_picked_up_and_the_file_is_never_written(self):
        with open(self.index, "rb") as f:
            before = f.read()
        self.call("search", query="res")
        with open(self.index, "rb") as f:
            self.assertEqual(f.read(), before)
        db = sqlite3.connect(self.index)
        db.execute("update ScoredDocumentParams set ParamValue='Murata NEWPART99' where ParamValue='Murata GRM155R71H104KE14D'")
        db.commit()
        self.assertEqual(self.ids(query="NEWPART99"), ["CMP-1-1-2"])
        db.execute("update ScoredDocumentParams set ParamValue='Murata GRM155R71H104KE14D' where ParamValue='Murata NEWPART99'")
        db.commit()
        db.close()

    def test_bad_calls(self):
        self.assertEqual(self.call("nope")["errorCode"], "unknown_verb")
        self.assertEqual(self.call("search")["errorCode"], "argument_required")
        self.assertEqual(self.call("search", query="a", limit="x")["errorCode"], "bad_argument")
        self.assertEqual(self.call("status", workspace="zzz")["errorCode"], "workspace_not_found")
        self.assertEqual(self.call("component", id="ZZZ")["errorCode"], "component_not_found")
        with self.assertRaises(urllib.error.HTTPError) as e:        # what a web page could send without CORS approval
            urllib.request.urlopen(urllib.request.Request("http://127.0.0.1:%d/command" % self.port, b"{}", {"Content-Type": "text/plain"}))
        e.exception.close()


if __name__ == "__main__":
    unittest.main()
