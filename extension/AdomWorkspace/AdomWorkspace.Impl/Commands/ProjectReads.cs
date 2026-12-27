using System;
using System.Collections.Generic;
using DXP;
using static AdSamples.AdomWorkspace.ReadCommands;

namespace AdSamples.AdomWorkspace
{
    /// <summary>Read-only commands about the connected workspace's projects.</summary>
    internal static class ProjectReads
    {
        [HotCommand("ListProjects", "Projects in the connected workspace and the repositories that hold them (Match=<text>)")]
        public static string ListProjects(CommandContext ctx)
        {
            IEDMS_DXPServerManager server = Server();
            IEDMS_ManagedProjectsService service = server.GetProjectsService() ?? throw new UserException("The project service is not available.");
            if (!service.LoadProjects(true, out string error)) throw new UserException("The workspace would not list its projects: " + error);
            string match = ctx.Get("Match", "");
            var projects = new List<object>();
            int count = service.GetProjectsCount();
            for (int i = 0; i < count; i++)
            {
                IEDMS_ManagedProject p = service.GetProjects(i);
                if (p == null || (match.Length > 0 && p.GetHRID()?.Contains(match, StringComparison.OrdinalIgnoreCase) != true)) continue;
                projects.Add(Describe(p));
            }
            var repositories = new List<object>();
            IEDMS_VCSManager vcs = server.GetVCSManager();
            for (int i = 0; i < (vcs?.GetVCSRepositoriesCount() ?? 0); i++)
            {
                int n = i;
                repositories.Add(new { guid = vcs.GetVCSRepositoryGUID(i), name = vcs.GetVCSRepositoryName(i), provider = Try(() => vcs.GetVCSProviderType(n).ToString()), type = Try(() => vcs.GetVCSRepositoryType(n).ToString()) });
            }
            return Json(new { ok = true, workspace = server.GetEnterpriseVault()?.GetHRID(), workspaceGuid = server.GetEnterpriseVault()?.GetVaultGUID(), total = count, projects, repositories });
        }

        internal static object Describe(IEDMS_ManagedProject p) => new
        {
            guid = p.GetGUID(), name = p.GetHRID(), description = p.GetDescription(), type = p.GetProjectType(),
            repositoryGuid = p.GetRepositoryGUID(), repositoryPath = p.GetRepositoryPath(),
            created = Try(() => DateTime.FromOADate(p.GetCREATEDAT())), modified = Try(() => DateTime.FromOADate(p.GetLastModifiedAt())),
        };

        internal static IEDMS_DXPServerManager Server()
        {
            IEDMS_DXPServerManager server = EDP.Utils.GetDXPServerManager();
            if (server == null || !server.IsConnected()) throw new UserException("Altium is not signed in to a workspace.");
            return server;
        }
    }
}
