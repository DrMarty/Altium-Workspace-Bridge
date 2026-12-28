"""Run: python3 test/test_extension.py. Installing into and removing from made-up Altium installations; Altium is not needed."""
import datetime
import os
import struct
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
                f.write(self.dll(net))
        self.patch = mock.patch.object(extension, "HERE", os.path.join(t, "here"))
        self.patch.start()

    @staticmethod
    def dll(net, more=""):
        return "MZ.. .NETCoreApp,Version=v%s ..%s" % (net[3:], more)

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
                    self.assertEqual(f.read(), self.dll(net))
            extension.change("remove", self.item(name), None)
            i = self.item(name)
            self.assertEqual((i["registered"], i["filesPresent"], extension.read(i["listFile"])), (False, False, LIST))
            self.assertFalse(extension.change("remove", i, None)["changed"])

    def installed(self, name, file="AdomWorkspace.dll"):
        return os.path.join(os.path.dirname(self.item(name)["listFile"]), "AdomWorkspace", file)

    def test_what_altium_shows(self):
        extension.change("install", self.item("AD26"), "1.0.0.0")
        item = next(i for i in extension.entries(extension.read(self.item("AD26")["listFile"])) if i.get("HRID") == extension.NAME)
        for tag in ("Title", "CreatedBy", "ShortDescription", "LongDescription", "ReleaseNotes", "Help"):
            self.assertTrue(item.findtext(tag).strip(), tag)
        self.assertLessEqual(len(item.findtext("ShortDescription")), 120)
        self.assertGreater(float(item.findtext("ReleasedDate")), 46000)
        self.assertAlmostEqual(float(item.findtext("DateInstalled")), float(extension.ole_date(datetime.datetime.now())), delta=0.01)
        self.assertEqual(extension.ole_date(datetime.datetime(2026, 10, 23)), "46318.0000000000")          # as Altium wrote it that day
        images = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "extension", "AdomWorkspace", "AdomWorkspace", "Images")
        for name, size in ((".SmallImage.png", 64), (".LargeImage.png", 198)):
            with open(os.path.join(images, name), "rb") as f:
                self.assertEqual(struct.unpack(">II", f.read(24)[16:]), (size, size))

    def test_health(self):
        self.assertEqual([i["health"] for i in self.survey()], ["not_installed", "not_installed", "not_supported"])
        extension.change("install", self.item("AD26"), "1.0.0.0")
        self.assertEqual(self.item("AD26")["health"], "ok")
        self.assertNotIn("fix", self.item("AD26"))
        with open(self.installed("AD26"), "w") as f:
            f.write(self.dll("net8.0", "older"))
        self.assertEqual(self.item("AD26")["health"], "different_version")
        # An Altium update moves it to another .NET version: the installed build no longer fits, and installing again mends it.
        with open(os.path.join(self.builds[0]["folder"], "X2.runtimeconfig.json"), "w") as f:
            f.write('{"runtimeOptions": {"tfm": "net10.0"}}')
        i = self.item("AD26")
        self.assertEqual(i["health"], "wrong_build")
        self.assertIn('"install": "AD26"', i["fix"])
        extension.change("install", i, "1.0.0.0")
        self.assertEqual(self.item("AD26")["health"], "ok")
        os.remove(self.installed("AD26"))
        self.assertNotEqual(self.item("AD26")["health"], "ok")
        # A .NET version there is no build for.
        extension.change("install", self.item("ADDevelop"), "1.0.0.0")
        with open(os.path.join(self.builds[1]["folder"], "X2.runtimeconfig.json"), "w") as f:
            f.write('{"runtimeOptions": {"tfm": "net12.0"}}')
        self.assertEqual(self.item("ADDevelop")["health"], "wrong_build")
        # The entry or the folder went missing.
        listing = self.item("AD26")["listFile"]
        extension.write(listing, extension.without(extension.read(listing)))
        self.assertEqual(self.item("AD26")["health"], "incomplete")

    def test_version_comes_from_the_program_file(self):
        exe = os.path.join(self.builds[0]["folder"], "X2.EXE")
        self.assertIsNone(extension.file_version(exe))                # empty file
        with open(exe, "wb") as f:
            f.write(b"\0" * 99 + struct.pack("<IIII", 0xFEEF04BD, 0x10000, 26 << 16 | 12, 2 << 16 | 8) + b"\0" * 40)
        self.assertEqual(self.item("AD26")["version"], "26.12.2.8")
        self.assertTrue(self.item("AD26")["tested"])
        self.assertEqual([extension.is_tested(v) for v in ("26.12.2.9", "26.12.3.1", "26.12.20.1", "26.13.0.1", "", None)], [True, False, False, False, False, False])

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
