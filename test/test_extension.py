"""Run: python3 test/test_extension.py. Installing into and removing from made-up Altium installations; Altium is not needed."""
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "bridge"))
import extension                               # noqa: E402
from library import LibraryError               # noqa: E402

G1, G2 = "{11111111-1111-1111-1111-111111111111}", "{22222222-2222-2222-2222-222222222222}"
LIST = '\ufeff<?xml version="1.0" encoding="UTF-8"?>\r\n<Extensions>\r\n  <Item HRID="Other &amp; more" Guid="A">\r\n    <Path>x</Path>\r\n  </Item>\r\n</Extensions>\r\n'


class Extension(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        t = self.tmp.name
        self.builds = []
        for key, folder, net in (("Altium Designer " + G1, "AD26", "net8.0"), ("Altium Designer Develop " + G2, "ADDevelop", "net10.0"), ("Altium Designer {33333333-3333-3333-3333-333333333333}", "AD24", None)):
            os.makedirs(os.path.join(t, "pf", folder))
            open(os.path.join(t, "pf", folder, "X2.EXE"), "w").close()
            if net:
                with open(os.path.join(t, "pf", folder, "X2.runtimeconfig.json"), "w") as f:
                    f.write('{"runtimeOptions": {"tfm": "%s"}}' % net)
            ext = os.path.join(t, "pd", "Altium", key, "Extensions")
            os.makedirs(ext)
            os.makedirs(os.path.join(t, "pd", "Altium", key + "_Security"))
            with open(os.path.join(ext, "ExtensionsRegistry.xml"), "w", encoding="utf-8", newline="") as f:
                f.write(LIST)
            self.builds.append({"key": key, "name": key.split(" {")[0], "folder": os.path.join(t, "pf", folder), "version": "26"})
        for net in ("net8.0", "net10.0"):
            os.makedirs(os.path.join(t, "here", "extension", net))
            with open(os.path.join(t, "here", "extension", net, "AdomWorkspace.dll"), "w") as f:
                f.write(net)
        self.patch = mock.patch.object(extension, "HERE", os.path.join(t, "here"))
        self.patch.start()

    def tearDown(self):
        self.patch.stop()
        self.tmp.cleanup()

    def survey(self, *exes):
        return extension.survey(self.builds, list(exes), os.path.join(self.tmp.name, "pd"))

    def item(self, name, *exes):
        return extension.choose(self.survey(*exes), name)

    def code(self, fn, *a):
        with self.assertRaises(LibraryError) as e:
            fn(*a)
        return e.exception.code

    def test_install_update_remove_restores_the_list(self):
        for name, net in (("AD26", "net8.0"), ("ADDevelop", "net10.0")):
            for version in ("1.0.0.0", "1.1.0.0"):
                r = extension.change("install", self.item(name), version)
                i = self.item(name)
                self.assertEqual((r["build"], i["registered"], i["installedVersion"]), (net, True, version))
                with open(os.path.join(os.path.dirname(i["listFile"]), "AdomWorkspace", "AdomWorkspace.dll")) as f:
                    self.assertEqual(f.read(), net)
            extension.change("remove", self.item(name), None)
            i = self.item(name)
            self.assertEqual((i["registered"], i["filesPresent"], extension.read(i["listFile"])), (False, False, LIST))
            self.assertFalse(extension.change("remove", i, None)["changed"])

    def test_refusals(self):
        self.assertEqual(self.code(extension.choose, self.survey(), None), "which_install")
        self.assertEqual(self.code(extension.choose, self.survey(), "AD99"), "no_such_install")
        self.assertEqual(self.code(extension.change, "install", self.item("AD24"), "1"), "not_supported")
        self.assertEqual(self.code(extension.change, "install", self.item("AD26", None), "1"), "altium_running")
        exe = os.path.join(self.builds[1]["folder"], "X2.EXE")
        self.assertEqual(self.code(extension.change, "install", self.item("ADDevelop", exe), "1"), "altium_running")
        self.assertFalse(self.item("AD26", exe)["running"])

    def test_failed_write_puts_everything_back(self):
        extension.change("install", self.item("AD26"), "1.0.0.0")
        i = self.item("AD26")
        before = extension.read(i["listFile"])
        with mock.patch.object(extension, "write", side_effect=PermissionError("no")):
            self.assertEqual(self.code(extension.change, "install", i, "2.0.0.0"), "access_denied")
            self.assertEqual(self.code(extension.change, "remove", i, None), "access_denied")
        self.assertEqual(extension.read(i["listFile"]), before)
        self.assertEqual(sorted(d for d in os.listdir(os.path.dirname(i["listFile"])) if ".bak" not in d), ["AdomWorkspace", "ExtensionsRegistry.xml"])


if __name__ == "__main__":
    unittest.main()
