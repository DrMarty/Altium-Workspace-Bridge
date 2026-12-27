using System;
using System.Collections.Generic;
using System.Linq;
using System.Text.RegularExpressions;
using DXP;
using static AdSamples.AdomWorkspace.ReadCommands;

namespace AdSamples.AdomWorkspace
{
    /// <summary>Workspace folders.</summary>
    internal static class FolderCommands
    {
        [HotCommand("ListFolders", "The workspace's folders and their types (Vault=<GUID>)")]
        public static string ListFolders(CommandContext ctx)
        {
            IEDMS_Vault v = Vault(ctx);
            IInterfaceList types = Wait(v.GetAllFolderTypes(Flags(), null, null)).GetFolderTypes();
            var kinds = new List<object>();
            for (int i = 0; i < (types?.GetCount() ?? 0); i++)
                if (types.Get(i) is IULB_FolderType t) kinds.Add(new { guid = t.GetGUID(), name = t.GetHRID() });
            IInterfaceList list = Wait(v.GetAllFolders(Flags(), null, null)).GetFolders();
            var folders = new List<object>();
            for (int i = 0; i < (list?.GetCount() ?? 0); i++)
                if (list.Get(i) is IULB_Folder f) Walk(f, folders);
            return Json(new { ok = true, types = kinds, folders });
        }

        [HotCommand("MoveTestProject", "Put a test project into a folder below Projects, adding the folder if needed (Name=ADOM-TEST-x|Folder=ADOM_TEST|Vault=<GUID>|Commit=true)")]
        public static string MoveTestProject(CommandContext ctx)
        {
            string name = ctx.Get("Name", ""), folderName = ctx.Get("Folder", "");
            if (!Regex.IsMatch(name, "^ADOM-TEST-[A-Z0-9-]{1,30}$")) throw new UserException("Only names like ADOM-TEST-PCB are allowed.");
            if (!Regex.IsMatch(folderName, "^ADOM_TEST(_[A-Z0-9]{1,20})?$")) throw new UserException("Only the folder ADOM_TEST, or ADOM_TEST_x, is allowed.");
            if (string.IsNullOrEmpty(ctx.Get("Vault"))) throw new UserException("Name the workspace: Vault=<GUID>.");
            IEDMS_Vault v = Vault(ctx);
            if (!v.GetCanUpdate()) throw new UserException("This account may not change that workspace.");
            string catalog = null;
            IInterfaceList types = Wait(v.GetAllFolderTypes(Flags(), null, null)).GetFolderTypes();
            for (int i = 0; i < types.GetCount(); i++)
                if (types.Get(i) is IULB_FolderType t && t.GetHRID() == "altium-project-catalog") catalog = t.GetGUID();
            var all = new List<IULB_Folder>();
            IInterfaceList list = Wait(v.GetAllFolders(Flags(), null, null)).GetFolders();
            for (int i = 0; i < list.GetCount(); i++)
                if (list.Get(i) is IULB_Folder f) Collect(f, all);
            // The root is recognised by its type, not its name: a workspace may rename it.
            var roots = all.Where(f => f.GetFolderTypeGUID() == catalog && !all.Any(o => o.GetGUID() == f.GetParentFolderGUID() && o.GetFolderTypeGUID() == catalog)).ToList();
            if (catalog == null || roots.Count != 1) throw new UserException($"Expected one root folder for projects, found {roots.Count}.");
            var projects = all.Where(f => f.GetHRID() == name).ToList();
            if (projects.Count != 1) throw new UserException($"Expected one entry named {name}, found {projects.Count}.");
            IULB_Folder project = projects[0], root = roots[0];
            IULB_Folder target = all.FirstOrDefault(f => f.GetParentFolderGUID() == root.GetGUID() && string.Equals(f.GetHRID(), folderName, StringComparison.OrdinalIgnoreCase));
            if (target != null && target.GetFolderTypeGUID() != catalog) throw new UserException(folderName + " exists but does not hold projects.");
            bool adding = target == null;
            if (adding)
            {
                target = v.CreateFolder();
                target.SetGUID(Guid.NewGuid().ToString().ToUpperInvariant());
                target.SetHRID(folderName);
                target.SetParentFolderGUID(root.GetGUID());
                target.SetFolderTypeGUID(catalog);
                target.SetSharingControl(root.GetSharingControl());
            }
            var plan = new { workspace = v.GetHRID(), addFolder = adding ? root.GetHRID() + "/" + folderName : null, folderGuid = target.GetGUID(), project = name, projectGuid = project.GetGUID(), fromFolder = project.GetParentFolderGUID() };
            if (project.GetParentFolderGUID() == target.GetGUID()) throw new UserException(name + " is already in " + folderName + ".");
            if (ctx.Get("Commit") != "true") return Json(new { ok = true, committed = false, plan });
            if (adding)
            {
                IEDM_Script script = v.CreateScript();
                script.StartAtomicGroup("AdomAddFolder");
                script.AddFolder(target);
                List<string> problems = CreateTestCommand.Execute(v, script, null);
                if (problems.Count > 0) return Json(new { ok = false, committed = false, error = string.Join("; ", problems), plan });
            }
            // Updating a folder with a new parent reports success and changes nothing, so the move has its own call.
            IULB_MoveRecord move = v.CreateMoveRecord();
            move.SetGUID(project.GetGUID());
            move.SetParentGUID(target.GetGUID());
            IInterfaceList moves = v.CreateInterfaceList();
            moves.Add(move);
            Wait(v.MoveObjects(moves, TEDM_ObjectClass.eObjectClass_Folder, new TEDMS_VaultFlagSet(TEDMS_VaultFlag.edmsWait, TEDMS_VaultFlag.edmsRefreshAfterAddUpdate), null, null));
            var now = new List<IULB_Folder>();
            IInterfaceList after = Wait(v.GetAllFolders(Flags(), null, null)).GetFolders();
            for (int i = 0; i < after.GetCount(); i++)
                if (after.Get(i) is IULB_Folder f) Collect(f, now);
            bool moved = now.FirstOrDefault(f => f.GetGUID() == project.GetGUID())?.GetParentFolderGUID() == target.GetGUID();
            return Json(new { ok = moved, committed = moved, error = moved ? null : "The workspace accepted the move, but the project is not in the folder.", plan });
        }

        private static void Collect(IULB_Folder f, List<IULB_Folder> found)
        {
            if (found.All(o => o.GetGUID() != f.GetGUID())) found.Add(f);
            for (int i = 0; i < f.GetSubFolderCount(); i++) Collect(f.GetSubFolder(i), found);
        }

        private static void Walk(IULB_Folder f, List<object> found)
        {
            found.Add(Describe(f));
            for (int i = 0; i < f.GetSubFolderCount(); i++) Walk(f.GetSubFolder(i), found);
        }

        internal static object Describe(IULB_Folder f) => new
        {
            guid = f.GetGUID(), name = f.GetHRID(), parent = f.GetParentFolderGUID(), type = f.GetFolderTypeGUID(), description = f.GetDescription(),
            sharing = f.GetSharingControl(), attributes = f.GetAttributes(), naming = f.GetNamingScheme(), active = f.GetIsActive(),
        };
    }
}
