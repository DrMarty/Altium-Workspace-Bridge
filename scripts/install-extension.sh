#!/usr/bin/env bash
# install-extension.sh install|remove|status   Puts the built extension into Altium Designer Develop, or takes it out.
# Altium must be closed for install and remove (it is asked, never closed, here). The extension list is backed up first.
set -euo pipefail
cd "$(dirname "$0")/.."
python3 -I - "${1:-status}" <<'PY'
import glob, json, os, re, shutil, subprocess, sys, time
import xml.etree.ElementTree as ET
action, NAME = sys.argv[1], "AdomWorkspace"
found = glob.glob("/mnt/c/ProgramData/Altium/Altium Designer Develop {*}/Extensions/ExtensionsRegistry.xml")
if len(found) != 1: sys.exit("ERROR: expected one Altium Designer Develop, found %d" % len(found))
reg = found[0]; home = os.path.dirname(reg); target = os.path.join(home, NAME)
module = "/mnt/c/Users/User/AppData/Local/AdomWorkspace/module"
win = lambda p: "C:" + p[len("/mnt/c"):].replace("/", "\\")
with open(reg, encoding="utf-8", newline="") as f: text = f.read()
names = [i.get("HRID") for i in ET.fromstring(text)]
if action == "status":
    print("registered:", NAME in names, "| files:", os.path.isdir(target), "| module:", os.path.isdir(module), "| extensions listed:", len(names)); sys.exit()
r = subprocess.run(["adom-bridge", "--ai-thread", "altium-workspace-bridge", "altium_instances", "{}"], capture_output=True, text=True, timeout=60)
d = json.loads(r.stdout)
if not d.get("success"): sys.exit("ERROR: cannot tell whether Altium is running: " + str(d.get("error")))
if d.get("count"): sys.exit("ERROR: Altium is running. Close it first; nothing was changed.")
pattern = r'[ \t]*<Item HRID="%s"[^>]*>.*?</Item>\r?\n' % NAME
new = re.sub(pattern, "", text, flags=re.S)
if action == "install":
    guid = re.search(r"<ExtensionGuid>(.*?)<", open("extension/AdomWorkspace/AdomWorkspace/AdomWorkspace.csproj").read())[1].upper()
    if not os.path.exists("dist/extension/shim/AdomWorkspace.dll"): sys.exit("ERROR: run scripts/build-extension.sh first.")
    blank = lambda *t: "".join("    <%s></%s>\n" % (x, x) for x in t)
    item = ('  <Item HRID="%s" Guid="%s">\n    <Path>%s</Path>\n    <Status>0</Status>\n' % (NAME, guid, win(target)) + blank("VaultGuid")
            + "    <CreatedBy>Adom user</CreatedBy>\n    <CategoryGuid>793A1F67-0B22-4E01-A5DE-3176A1E8C60D</CategoryGuid>\n" + blank("CategoryName", "ReadMe", "Help", "Requirements")
            + "    <Title>Adom Workspace link</Title>\n    <ShortDescription>Lets the Altium Workspace bridge read the connected workspace.</ShortDescription>\n" + blank("LongDescription", "SmallImage", "LargeImage")
            + "    <Version>0.1.0.0</Version>\n" + blank("VersionGuid") + "    <ReleasedDate>0</ReleasedDate>\n" + blank("ReleaseNotes") + "    <DateInstalled>0</DateInstalled>\n    <PlatformVersions>\n"
            + '      <DXP BuildNumber="1.0.6.0"/>\n      <EDP BuildNumber="10.0.6.0"/>\n      <MaxDXP BuildNumber="0.0.0.0"/>\n      <MaxEDP BuildNumber="0.0.0.0"/>\n    </PlatformVersions>\n  </Item>\n')
    if "\r\n" in text: item = item.replace("\n", "\r\n")
    at = new.rindex("</Extensions>"); new = new[:at] + item + new[at:]
elif action != "remove": sys.exit("ERROR: use install, remove or status")
after = [i.get("HRID") for i in ET.fromstring(new)]
others = [n for n in names if n != NAME]
if after != others + ([NAME] if action == "install" else []): sys.exit("ERROR: the edited list would not match; nothing was changed.")
backup = reg + ".adom-" + time.strftime("%Y%m%d-%H%M%S") + ".bak"; shutil.copy2(reg, backup)
if open(backup, "rb").read() != open(reg, "rb").read(): sys.exit("ERROR: backup failed; nothing was changed.")
for src, dst in (("dist/extension/shim", target), ("dist/extension/module", module)):
    if os.path.isdir(dst): shutil.rmtree(dst)          # only ever these two folders, both created by this script
    if action == "install": shutil.copytree(src, dst, copy_function=shutil.copyfile)
with open(reg, "w", encoding="utf-8", newline="") as f: f.write(new)
print("OK: %s. Extensions listed: %d -> %d. Backup: %s" % (action, len(names), len(after), win(backup)))
PY
