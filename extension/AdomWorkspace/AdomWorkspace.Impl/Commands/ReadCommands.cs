using System;
using System.Collections.Generic;
using System.Text.Json;
using DXP;

namespace AdSamples.AdomWorkspace
{
    /// <summary>
    /// Read-only commands, each returning JSON. Nothing here adds, updates or deletes, and nothing reads the
    /// session handle or access token: Altium makes the calls with its own connection.
    /// </summary>
    internal static class ReadCommands
    {
        private const int TimeoutSeconds = 20;

        [HotCommand("WorkspaceStatus", "Workspaces this Altium session is connected to, and what the user may do")]
        public static string WorkspaceStatus(CommandContext ctx)
        {
            IEDMS_VaultManager manager = Manager();
            var vaults = new List<object>();
            for (int i = 0; i < manager.GetInstalledVaultCount(); i++)
            {
                int index = i;
                IEDMS_Vault v = manager.GetInstalledVault(i);
                if (v == null) continue;
                vaults.Add(new
                {
                    index,
                    name = Try(() => v.GetHRID()),
                    guid = Try(() => v.GetVaultGUID()),
                    enabled = Try(() => v.GetEnabled()),
                    canUpdate = Try(() => v.GetCanUpdate()),
                    isAdmin = Try(() => v.GetIsAdminUser()),
                    isGuest = Try(() => v.GetIsGuestUser()),
                });
            }
            return Json(new { ok = true, vaults });
        }

        [HotCommand("InspectComponent", "One component's latest revision, parameters and links (Hrid=<item HRID> or Guid=<item GUID>)")]
        public static string InspectComponent(CommandContext ctx)
        {
            IEDMS_Vault v = Vault(ctx);
            string guid = ctx.Get("Guid"), hrid = ctx.Get("Hrid");
            if (string.IsNullOrEmpty(guid) && string.IsNullOrEmpty(hrid))
                throw new UserException("Pass Guid=<item GUID> or Hrid=<item HRID>. Prefer Guid: names are not always unique.");
            IULB_Item item = string.IsNullOrEmpty(guid) ? v.ItemByHRID(hrid) : v.ItemByGUID(guid);
            if (item == null)
                throw new UserException("No such item in the workspace.");

            var parameters = new List<object>();
            for (int i = 0; i < item.GetParameterCount(); i++)
                parameters.Add(new { name = item.GetParameterName(i), value = item.GetParameterValue(i) });

            IULB_ItemRevision rev = v.GetLastItemRevision(item.GetGUID());
            var links = new List<object>();
            if (rev != null)
            {
                IULB_ItemRevisionLinksResult r = Wait(v.GetItemRevisionLinks(rev.GetGUID(), "", Flags(), null, null));
                IInterfaceList list = r.GetItemRevisionLinks();
                for (int i = 0; i < (list?.GetCount() ?? 0); i++)
                    if (list.Get(i) is IULB_ItemRevisionLink l)
                        links.Add(new { name = l.GetHRID(), childRevisionGuid = l.GetChildItemRevisionGUID(), childVaultGuid = l.GetChildVaultGUID(), linkTypeGuid = l.GetLinkTypeGUID(), data = l.GetData(), parameters = Parameters(l) });
            }
            return Json(new
            {
                ok = true,
                item = new
                {
                    guid = item.GetGUID(), hrid = item.GetHRID(), description = item.GetDescription(),
                    folderGuid = item.GetFolderGUID(), contentTypeGuid = item.GetContentTypeGUID(),
                    lifeCycleDefinitionGuid = item.GetLifeCycleDefinitionGUID(),
                    revisionNamingSchemeGuid = item.GetRevisionNamingSchemeGUID(),
                },
                latestRevision = rev == null ? null : new
                {
                    guid = rev.GetGUID(), hrid = rev.GetHRID(), lifeCycleStateGuid = rev.GetLifeCycleStateGUID(),
                    revisionId = rev.GetRevisionId(), description = rev.GetDescription(), comment = rev.GetComment(),
                    folderGuid = rev.GetFolderGUID(), ancestorGuid = rev.GetAncestorRevisionGUID(), contentTypeGuid = rev.GetContentTypeGUID(),
                    parameters = Parameters(rev), files = Try(() => Files(Vault(ctx), rev.GetGUID())),
                    canUpdate = Try(() => rev.GetCanUpdate()), canCreate = Try(() => rev.GetCanCreate()),
                    canDelete = Try(() => rev.GetCanDelete()),
                },
                parameters,
                links,
            });
        }

        [HotCommand("InspectRevision", "One revision of any kind, with its files and links (Guid=<revision GUID>)")]
        public static string InspectRevision(CommandContext ctx)
        {
            IEDMS_Vault v = Vault(ctx);
            IULB_ItemRevision rev = v.ItemRevisionByGUID(ctx.Get("Guid", "")) ?? throw new UserException("No such revision in the workspace.");
            IULB_Item item = v.ItemByGUID(rev.GetItemGUID());
            IInterfaceList list = Wait(v.GetItemRevisionLinks(rev.GetGUID(), "", Flags(), null, null)).GetItemRevisionLinks();
            var links = new List<object>();
            for (int i = 0; i < (list?.GetCount() ?? 0); i++)
                if (list.Get(i) is IULB_ItemRevisionLink l) links.Add(new { name = l.GetHRID(), childRevisionGuid = l.GetChildItemRevisionGUID(), data = l.GetData() });
            IInterfaceList tagList = Wait(v.GetItemTags(rev.GetItemGUID(), "", Flags(), null, null)).GetItemTags();
            var tags = new List<string>();
            for (int i = 0; i < (tagList?.GetCount() ?? 0); i++)
                if (tagList.Get(i) is IULB_ItemTag tag) tags.Add(tag.GetTagGUID());
            return Json(new
            {
                ok = true, guid = rev.GetGUID(), hrid = rev.GetHRID(), revisionId = rev.GetRevisionId(), levels = rev.GetRevisionIdLevelCount(),
                comment = rev.GetComment(), description = rev.GetDescription(), stateGuid = rev.GetLifeCycleStateGUID(), dataSize = Try(() => rev.GetDataSize()),
                ancestorGuid = rev.GetAncestorRevisionGUID(), parameters = Parameters(rev), files = Try(() => Files(v, rev.GetGUID())), links, tags,
                item = item == null ? null : new { guid = item.GetGUID(), hrid = item.GetHRID(), description = item.GetDescription(), folderGuid = item.GetFolderGUID(), contentTypeGuid = item.GetContentTypeGUID(), lifeCycleDefinitionGuid = item.GetLifeCycleDefinitionGUID(), revisionNamingSchemeGuid = item.GetRevisionNamingSchemeGUID() },
            });
        }

        [HotCommand("LifeCycles", "The workspace's lifecycle definitions")]
        public static string LifeCycles(CommandContext ctx)
        {
            IULB_LifeCycleDefinitionsResult r = Wait(Vault(ctx).GetAllLifeCycleDefinitions(Flags(), null, null));
            IInterfaceList list = r.GetLifeCycleDefinitions();
            var definitions = new List<object>();
            for (int i = 0; i < (list?.GetCount() ?? 0); i++)
            {
                if (list.Get(i) is not IULB_LifeCycleDefinition d) continue;
                var states = new List<object>();
                for (int s = 0; s < d.GetStageCount(); s++)
                {
                    IULB_LifeCycleStage stage = d.GetStage(s);
                    for (int n = 0; n < stage.GetStateCount(); n++)
                    {
                        IULB_LifeCycleState state = stage.GetState(n);
                        states.Add(new { guid = state.GetGUID(), name = state.GetHRID(), initial = state.GetIsInitialState(), applicable = state.GetIsApplicable() });
                    }
                }
                definitions.Add(new { guid = d.GetGUID(), name = d.GetHRID(), states });
            }
            return Json(new { ok = true, definitions });
        }

        internal static List<object> Parameters(IEDM_ParameterizedRecord record)
        {
            var found = new List<object>();
            for (int i = 0; i < record.GetParameterCount(); i++)
            {
                IEDM_Parameter p = record.GetParameter(i);
                found.Add(new { name = record.GetParameterName(i), value = record.GetParameterValue(i), type = Try(() => p.GetParameterType()), system = record.GetIsSystemParameter(i) });
            }
            return found;
        }

        internal static List<string> Files(IEDMS_Vault v, string revisionGuid)
        {
            var found = new List<string>();
            foreach (TULB_ReleasedFileType type in Enum.GetValues<TULB_ReleasedFileType>())
            {
                IInterfaceList folders = Wait(v.GetDataFilesForItemRevision(revisionGuid, new TULB_ReleasedFileTypeSet(type), Flags(), null, null)).GetDataFolders();
                for (int i = 0; i < (folders?.GetCount() ?? 0); i++)
                    if (folders.Get(i) is IULB_DataFolder f) Walk(f, type.ToString(), found);
            }
            return found;
        }

        private static void Walk(IULB_DataFolder folder, string path, List<string> found)
        {
            path += "/" + folder.GetHRID();
            for (int i = 0; i < folder.GetFileCount(); i++) found.Add(path + "/" + folder.GetFile(i).GetHRID());
            for (int i = 0; i < folder.GetFolderCount(); i++) Walk(folder.GetFolder(i), path, found);
        }

        private static IEDMS_VaultManager Manager() =>
            EDP.Utils.GetVaultManager() ?? throw new UserException("Altium's workspace manager is not available.");

        internal static IEDMS_Vault Vault(CommandContext ctx)
        {
            IEDMS_VaultManager manager = Manager();
            int count = manager.GetInstalledVaultCount();
            string wanted = ctx.Get("Vault");
            if (count == 0) throw new UserException("Altium is not signed in to a workspace.");
            if (string.IsNullOrEmpty(wanted))
            {
                if (count > 1) throw new UserException($"{count} workspaces are installed: pass Vault=<GUID> from WorkspaceStatus.");
                return manager.GetInstalledVault(0);
            }
            for (int i = 0; i < count; i++)
            {
                IEDMS_Vault v = manager.GetInstalledVault(i);
                if (v != null && string.Equals(v.GetVaultGUID(), wanted, StringComparison.OrdinalIgnoreCase)) return v;
            }
            throw new UserException("No installed workspace has that GUID.");
        }

        internal static TEDMS_VaultFlagSet Flags() => new(TEDMS_VaultFlag.edmsWait, TEDMS_VaultFlag.edmsForceRefresh);

        internal static T Wait<T>(T result) where T : class, IEDM_AsyncBasicResult
        {
            if (result == null) throw new UserException("The workspace returned no result.");
            if (!result.WaitUntilDone(TimeoutSeconds) || !result.IsDone())
                throw new UserException($"The workspace did not answer within {TimeoutSeconds} s.");
            IEDM_RecordResultList outcome = result.GetResult();
            if (outcome != null && !outcome.GetSuccess())
                throw new UserException("The workspace refused the request: " + outcome.GetMessage() + " " + outcome.GetFirstErrorMessage());
            return result;
        }

        internal static object Try<T>(Func<T> read)
        {
            try { return read(); }
            catch (Exception e) { return "unreadable: " + e.GetType().Name; }
        }

        internal static string Json(object value) => JsonSerializer.Serialize(value);
    }
}
