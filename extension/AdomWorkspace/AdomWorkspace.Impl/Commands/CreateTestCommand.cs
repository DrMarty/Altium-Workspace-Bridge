using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Text.RegularExpressions;
using DXP;
using static AdSamples.AdomWorkspace.ReadCommands;

namespace AdSamples.AdomWorkspace
{
    /// <summary>
    /// Creates one test component modelled on an existing one. It only adds: a new item, its first revision, and links
    /// to the symbol and footprints the source already uses. The name must start with ADOM-TEST- and be unused.
    /// Without Commit=true it only reports what it would send.
    /// </summary>
    internal static class CreateTestCommand
    {
        private const string Text = "4884412E-AAD1-4E69-922A-23C1C75250B1";
        private const string Description = "TEST PART made by the Adom workspace bridge. DO NOT USE in a design.";
        private static readonly Regex Identity = new("manufacturer|mpn|supplier|datasheet|^part ?number", RegexOptions.IgnoreCase);

        [HotCommand("CreateTestComponent", "Create one ADOM-TEST- component (Source=<item GUID>|Name=ADOM-TEST-...|Vault=<GUID>[|Symbol=<revision GUID>|Footprint=<revision GUID>|Commit=true])")]
        public static string CreateTestComponent(CommandContext ctx)
        {
            string name = ctx.Get("Name", ""), sourceGuid = ctx.Get("Source", "");
            if (!Regex.IsMatch(name, "^ADOM-TEST-[A-Z0-9]{1,20}$")) throw new UserException("Name must be ADOM-TEST- followed by up to 20 capitals or digits.");
            if (string.IsNullOrEmpty(ctx.Get("Vault"))) throw new UserException("Name the workspace: Vault=<GUID>.");
            IEDMS_Vault v = Vault(ctx);
            if (!v.GetCanUpdate()) throw new UserException("This account may not change that workspace.");

            IInterfaceList same = Wait(v.SearchItems(name, "", "", "", "", "", 10, new TEDMS_GetOptionSet(), Flags(), null, null)).GetItems();
            if ((same?.GetCount() ?? 0) > 0) throw new UserException($"'{name}' already exists. Nothing was created.");

            IULB_Item source = v.ItemByGUID(sourceGuid) ?? throw new UserException("No source component with that GUID.");
            IULB_ItemRevision sourceRev = v.GetLastItemRevision(source.GetGUID()) ?? throw new UserException("The source component has no revision.");
            IInterfaceList sourceLinks = Wait(v.GetItemRevisionLinks(sourceRev.GetGUID(), "", Flags(), null, null)).GetItemRevisionLinks();
            IULB_LifeCycleState initial = InitialState(v, source.GetLifeCycleDefinitionGUID());
            string separator = v.RevisionNamingSchemeByGUID(source.GetRevisionNamingSchemeGUID())?.GetItemRevisionSeparator() ?? "-";

            string itemGuid = Guid.NewGuid().ToString().ToUpperInvariant(), revGuid = Guid.NewGuid().ToString().ToUpperInvariant();
            IULB_Item item = v.CreateItem();
            item.SetGUID(itemGuid);
            item.SetHRID(name);
            item.SetFolderGUID(source.GetFolderGUID());
            item.SetContentTypeGUID(source.GetContentTypeGUID());
            item.SetLifeCycleDefinitionGUID(source.GetLifeCycleDefinitionGUID());
            item.SetRevisionNamingSchemeGUID(source.GetRevisionNamingSchemeGUID());
            item.SetSharingControl(source.GetSharingControl());

            IULB_ItemRevision rev = v.CreateItemRevision();
            rev.SetGUID(revGuid);
            rev.SetItemGUID(itemGuid);
            if (sourceRev.GetRevisionIdLevelCount() != 1)
                throw new UserException($"The source's revision scheme has {sourceRev.GetRevisionIdLevelCount()} levels; this test handles one.");
            rev.ClearRevisionIdLevels();
            rev.AddRevisionIdLevel("1");
            rev.SetRevisionId("1");
            rev.SetHRID(name + separator + "1");
            rev.SetComment(name);
            rev.SetDescription(Description);
            rev.SetFolderGUID(source.GetFolderGUID());
            rev.SetContentTypeGUID(source.GetContentTypeGUID());
            rev.SetLifeCycleStateGUID(initial.GetGUID());
            var parameters = new List<object>();
            var dropped = new List<string>();
            for (int i = 0; i < sourceRev.GetParameterCount(); i++)
            {
                string key = sourceRev.GetParameterName(i), value = sourceRev.GetParameterValue(i);
                if (Identity.IsMatch(key)) { dropped.Add(key); continue; }
                string type = sourceRev.GetParameter(i)?.GetParameterType();
                rev.SetParameterWithRealValue(key, value, string.IsNullOrEmpty(type) ? Text : type, sourceRev.GetParameterRealValue(i));
                parameters.Add(new { name = key, value });
            }

            IInterfaceList links = v.CreateInterfaceList();
            var linked = new List<object>();
            bool footprintDone = false;
            for (int i = 0; i < (sourceLinks?.GetCount() ?? 0); i++)
            {
                if (sourceLinks.Get(i) is not IULB_ItemRevisionLink from) continue;
                if (from.GetHRID() is not string kind || !(kind.StartsWith("SCHLIB") || kind.StartsWith("PCBLIB"))) continue;
                IULB_ItemRevisionLink to = v.CreateItemRevisionLink();
                to.SetGUID(Guid.NewGuid().ToString().ToUpperInvariant());
                to.SetHRID(kind);
                to.SetParentVaultGUID(v.GetVaultGUID());
                to.SetParentItemRevisionGUID(revGuid);
                to.SetChildVaultGUID(from.GetChildVaultGUID());
                string child = ctx.Get(kind.StartsWith("SCHLIB") ? "Symbol" : "Footprint");
                if (string.IsNullOrEmpty(child)) child = from.GetChildItemRevisionGUID();
                else if (kind.StartsWith("PCBLIB") && footprintDone) continue;      // one test footprint replaces them all
                else RequireTestModel(v, child);
                footprintDone |= kind.StartsWith("PCBLIB");
                to.SetChildItemRevisionGUID(child);
                if (from.GetData() is string data) to.SetData(data);
                if (from.GetLinkTypeGUID() is string linkType) to.SetLinkTypeGUID(linkType);
                links.Add(to);
                linked.Add(new { name = kind, childRevisionGuid = child });
            }

            // The component type (Resistors, ...) is a tag on the item.
            IInterfaceList sourceTags = Wait(v.GetItemTags(source.GetGUID(), "", Flags(), null, null)).GetItemTags();
            IInterfaceList tags = v.CreateInterfaceList();
            var tagged = new List<string>();
            for (int i = 0; i < (sourceTags?.GetCount() ?? 0); i++)
            {
                if (sourceTags.Get(i) is not IULB_ItemTag from) continue;
                IULB_ItemTag to = v.CreateItemTag();
                to.SetGUID(Guid.NewGuid().ToString().ToUpperInvariant());
                to.SetItemGUID(itemGuid);
                to.SetTagGUID(from.GetTagGUID());
                tags.Add(to);
                tagged.Add(from.GetTagGUID());
            }

            var plan = new
            {
                itemGuid, revisionGuid = revGuid, name, revision = name + separator + "1", workspace = v.GetHRID(), description = Description,
                folderGuid = source.GetFolderGUID(), firstState = initial.GetHRID(), modelledOn = source.GetHRID(), parameters, droppedParameters = dropped, links = linked, tags = tagged,
            };
            if (!string.Equals(ctx.Get("Commit"), "true", StringComparison.OrdinalIgnoreCase))
                return Json(new { ok = true, committed = false, plan });

            IEDM_Script script = v.CreateScript();
            script.StartAtomicGroup("AdomTestComponent");        // all or nothing
            script.AddItem(item, rev);
            script.ReleaseItemRevision(rev, links, v.CreateDataFoldersList(), "Adom workspace bridge write test");
            if (tags.GetCount() > 0) script.AssignItemTags(tags);
            List<string> problems = Execute(v, script, itemGuid);
            bool ok = problems.Count == 0;
            return Json(new { ok, committed = ok, problems, plan });
        }

        private const string SymbolType = "CB22DA24-E317-11DF-B822-12313F0024A2", FootprintType = "CB09A478-E317-11DF-B822-12313F0024A2";

        [HotCommand("CreateTestModel", "Upload one ADOM-TEST- symbol or footprint (Source=<revision GUID to model it on>|Name=ADOM-TEST-...|File=<.SchLib/.PcbLib>|Vault=<GUID>[|Commit=true])")]
        public static string CreateTestModel(CommandContext ctx)
        {
            string name = ctx.Get("Name", ""), file = ctx.Get("File", "");
            if (!Regex.IsMatch(name, "^ADOM-TEST-[A-Z0-9-]{1,30}$")) throw new UserException("Name must be ADOM-TEST- followed by up to 30 capitals, digits or hyphens.");
            if (string.IsNullOrEmpty(ctx.Get("Vault"))) throw new UserException("Name the workspace: Vault=<GUID>.");
            IEDMS_Vault v = Vault(ctx);
            if (!v.GetCanUpdate()) throw new UserException("This account may not change that workspace.");
            IULB_ItemRevision sourceRev = v.ItemRevisionByGUID(ctx.Get("Source", "")) ?? throw new UserException("No source revision with that GUID.");
            IULB_Item source = v.ItemByGUID(sourceRev.GetItemGUID()) ?? throw new UserException("The source item is missing.");
            string type = source.GetContentTypeGUID().ToUpperInvariant();
            string extension = type == SymbolType ? ".SchLib" : type == FootprintType ? ".PcbLib" : throw new UserException("The source is neither a symbol nor a footprint.");
            if (!File.Exists(file) || !Path.GetExtension(file).Equals(extension, StringComparison.OrdinalIgnoreCase)) throw new UserException($"File must be an existing {extension}.");
            if (sourceRev.GetRevisionIdLevelCount() != 1) throw new UserException("The source's revision scheme has more than one level.");
            IInterfaceList same = Wait(v.SearchItems(name, "", "", "", "", "", 10, new TEDMS_GetOptionSet(), Flags(), null, null)).GetItems();
            if ((same?.GetCount() ?? 0) > 0) throw new UserException($"'{name}' already exists. Nothing was created.");

            IULB_LifeCycleState initial = InitialState(v, source.GetLifeCycleDefinitionGUID());
            string separator = v.RevisionNamingSchemeByGUID(source.GetRevisionNamingSchemeGUID())?.GetItemRevisionSeparator() ?? "-";
            string itemGuid = Guid.NewGuid().ToString().ToUpperInvariant(), revGuid = Guid.NewGuid().ToString().ToUpperInvariant();
            IULB_Item item = v.CreateItem();
            item.SetGUID(itemGuid);
            item.SetHRID(name);
            item.SetFolderGUID(source.GetFolderGUID());
            item.SetContentTypeGUID(source.GetContentTypeGUID());
            item.SetLifeCycleDefinitionGUID(source.GetLifeCycleDefinitionGUID());
            item.SetRevisionNamingSchemeGUID(source.GetRevisionNamingSchemeGUID());
            item.SetSharingControl(source.GetSharingControl());
            IULB_ItemRevision rev = v.CreateItemRevision();
            rev.SetGUID(revGuid);
            rev.SetItemGUID(itemGuid);
            rev.ClearRevisionIdLevels();
            rev.AddRevisionIdLevel("1");
            rev.SetRevisionId("1");
            rev.SetHRID(name + separator + "1");
            rev.SetComment(name);
            rev.SetDescription(Description);
            rev.SetFolderGUID(source.GetFolderGUID());
            rev.SetContentTypeGUID(source.GetContentTypeGUID());
            rev.SetLifeCycleStateGUID(initial.GetGUID());
            var plan = new { itemGuid, revisionGuid = revGuid, name, revision = name + separator + "1", kind = extension == ".SchLib" ? "symbol" : "footprint", workspace = v.GetHRID(),
                description = Description, folderGuid = source.GetFolderGUID(), file = Path.GetFileName(file), sha256 = Hash(file), modelledOn = source.GetHRID() };
            if (!string.Equals(ctx.Get("Commit"), "true", StringComparison.OrdinalIgnoreCase))
                return Json(new { ok = true, committed = false, plan });

            // The workspace takes a folder, not a file: hand it one that holds only this library.
            string folder = Path.Combine(Path.GetTempPath(), "AdomWorkspace-" + revGuid);
            Directory.CreateDirectory(folder);
            try
            {
                File.Copy(file, Path.Combine(folder, Path.GetFileName(file)));
                IULB_DataFoldersList folders = v.CreateDataFoldersList();
                folders.Add(TULB_ReleasedFileType.eReleasedFileType_Released, folder);
                IEDM_Script script = v.CreateScript();
                script.StartAtomicGroup("AdomTestModel");
                script.AddItem(item, rev);
                script.ReleaseItemRevision(rev, v.CreateInterfaceList(), folders, "Adom workspace bridge write test");
                List<string> problems = Execute(v, script, itemGuid);
                return Json(new { ok = problems.Count == 0, committed = problems.Count == 0, problems, plan });
            }
            finally { Directory.Delete(folder, true); }
        }

        [HotCommand("DownloadRevision", "Save a revision's released files into a new folder under %TEMP%\\AdomWorkspace-read (Guid=<revision GUID>)")]
        public static string DownloadRevision(CommandContext ctx)
        {
            IEDMS_Vault v = Vault(ctx);
            if (!Guid.TryParse(ctx.Get("Guid"), out Guid guid)) throw new UserException("Pass Guid=<revision GUID>.");
            string folder = Path.Combine(Path.GetTempPath(), "AdomWorkspace-read", guid + "-" + DateTime.Now.ToString("HHmmssfff"));
            Directory.CreateDirectory(folder);
            IEDM_AsyncFileResult r = v.DownloadDataFilesForItemRevision(ctx.Get("Guid"), new TULB_ReleasedFileTypeSet(TULB_ReleasedFileType.eReleasedFileType_Released), folder,
                Flags(), null, null) ?? throw new UserException("The workspace returned no result.");
            if (!r.WaitUntilDone(30) || !r.IsDone()) throw new UserException("The download did not finish within 30 s.");
            var files = Directory.GetFiles(folder, "*", SearchOption.AllDirectories).Select(f => new { path = f, size = new FileInfo(f).Length, sha256 = Hash(f) }).ToList();
            return Json(new { ok = files.Count > 0, folder, files });
        }

        private static string Hash(string file) => Convert.ToHexString(System.Security.Cryptography.SHA256.HashData(File.ReadAllBytes(file)));

        private static void RequireTestModel(IEDMS_Vault v, string revisionGuid)
        {
            IULB_ItemRevision r = v.ItemRevisionByGUID(revisionGuid) ?? throw new UserException("No symbol or footprint revision " + revisionGuid + ".");
            if (r.GetHRID()?.StartsWith("ADOM-TEST-") != true) throw new UserException("A replacement symbol or footprint must itself be an ADOM-TEST- item.");
        }

        internal static List<string> Execute(IEDMS_Vault v, IEDM_Script script, string itemGuid)
        {
            IEDM_AsyncScriptResult result = v.ExecuteScript("Adom test", script, new TEDMS_VaultFlagSet(TEDMS_VaultFlag.edmsWait, TEDMS_VaultFlag.edmsRefreshAfterAddUpdate), null, null)
                ?? throw new UserException("The workspace returned no result. Check whether " + itemGuid + " exists before trying again.");
            if (!result.WaitUntilDone(30) || !result.IsDone())
                throw new UserException("No answer within 30 s. Check whether " + itemGuid + " exists before trying again.");
            var problems = new List<string>();
            IEDM_ScriptResult outcome = result.GetResult();
            if (outcome == null) problems.Add("no result");
            else if (!outcome.GetSuccess()) problems.Add($"{outcome.GetFaultCode()} {outcome.GetMessage()}".Trim());
            for (int g = 0; g < (outcome?.GetAtomicGroupCount() ?? 0); g++)
            {
                IEDM_ScriptAtomicGroupResult group = outcome.GetAtomicGroup(g);
                if (!group.GetSuccess()) problems.Add($"group: {group.GetFaultCode()} {group.GetMessage()}");
                for (int c = 0; c < group.GetCommandCount(); c++)
                    if (group.GetCommand(c) is { } command && !command.GetSuccess()) problems.Add($"step {c + 1}: {command.GetFaultCode()} {command.GetMessage()}");
            }
            return problems;
        }

        private static IULB_LifeCycleState InitialState(IEDMS_Vault v, string definitionGuid)
        {
            IInterfaceList all = Wait(v.GetAllLifeCycleDefinitions(Flags(), null, null)).GetLifeCycleDefinitions();
            for (int i = 0; i < all.GetCount(); i++)
                if (all.Get(i) is IULB_LifeCycleDefinition d && string.Equals(d.GetGUID(), definitionGuid, StringComparison.OrdinalIgnoreCase))
                    for (int s = 0; s < d.GetStageCount(); s++)
                        for (int n = 0; n < d.GetStage(s).GetStateCount(); n++)
                            if (d.GetStage(s).GetState(n).GetIsInitialState()) return d.GetStage(s).GetState(n);
            throw new UserException("The source's lifecycle has no initial state.");
        }
    }
}
