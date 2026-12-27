using System;
using System.Collections.Generic;
using DXP;
using static AdSamples.AdomWorkspace.ReadCommands;

namespace AdSamples.AdomWorkspace
{
    internal static class ProjectProbe
    {
        [HotCommand("ProbeProjects", "Which server modules answer the project calls, and the focused project's repository state. Reads only.")]
        public static string ProbeProjects(CommandContext ctx)
        {
            IClient client = DXP.GlobalVars.Client;
            var found = new List<object>();
            foreach (string name in new[] { "VersionControl", "EDesignData", "EDesignDataInterface", "WorkspaceManager", "EDMSInterface", "Vcs_Git_Unicode", "GitVCS" })
            {
                IServerModule m = null;
                string error = null;
                try { m = client.GetServerModuleByName(name); } catch (Exception e) { error = e.Message; }
                if (m == null) { found.Add(new { name, loaded = false, error }); continue; }
                found.Add(new
                {
                    name, loaded = true,
                    providers = Try(() => ((IVcsBasedProjectCommands)m).GetVcsProvidersCount()),
                    commandsVault = Try(() => Vault(((IVcsBasedProjectCommands)m).GetDesignVaultByGUID(ctx.Get("Repository", "")))),
                    actions = Try(() => ((IEDesignDataInterface)m).GetVcsBasedProjectActions() is { } a ? $"present={a.GetRepositoryForManagedProjectsPresent()} {Vault(a.GetDesignVaultByName(ctx.Get("Name", "Versioned Storage")))}" : "null"),
                });
            }
            IDXPProject project = client.GetDXPWorkspace().DM_FocusedProject();
            var vcs = project?.DM_GetVCSProject() as IVcsProject;
            return Json(new
            {
                ok = true, found,
                focused = project?.DM_ProjectFullPath(), managedGuid = Try(() => project?.DM_ManagedProjectGUID()), hasVcs = vcs != null,
                provider = Try(() => vcs?.ProviderType().ToString()), location = Try(() => vcs?.GetLocationInRepository(System.IO.Path.GetDirectoryName(project.DM_ProjectFullPath()))),
            });
        }

        // Repository addresses can carry credentials, so only the fact that one is set is reported.
        private static string Vault(IVcsDesignVault v) => v == null ? "null" : $"'{v.GetName()}' {v.GetProviderType()} {v.GetRepositoryType()} active={v.GetActivated()} hasAddress={!string.IsNullOrEmpty(v.GetRepositoryAddress())} workdir={v.GetDefaultWorkingCopy()}";
    }
}
