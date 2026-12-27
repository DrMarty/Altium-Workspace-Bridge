using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Text.RegularExpressions;
using DXP;
using static AdSamples.AdomWorkspace.ReadCommands;

namespace AdSamples.AdomWorkspace
{
    /// <summary>Creates and changes test projects only: the name must start with ADOM-TEST-, and working folders stay under AdomWorkspace\test.</summary>
    internal static class ProjectWrites
    {
        private static readonly Regex Allowed = new(@"^ADOM-TEST-[A-Z0-9-]{1,30}$");
        private static readonly string Root = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "AdomWorkspace", "test") + Path.DirectorySeparatorChar;

        [HotCommand("CreateTestProject", "Add one empty test project to the workspace (Name=ADOM-TEST-x|Description=|Repository=<GUID>|Vault=<GUID>|Commit=true)")]
        public static string CreateTestProject(CommandContext ctx)
        {
            IEDMS_ManagedProjectsService service = Service(ctx);
            string name = Name(ctx), repository = ctx.Get("Repository", ""), description = ctx.Get("Description", "");
            if (Find(service, name) != null) throw new UserException($"A project named {name} already exists.");
            IVcsDesignVault store = Store(repository);
            string guid = Guid.NewGuid().ToString().ToUpperInvariant();
            var plan = new { name, description, type = "PcbProject", guid, repositoryGuid = repository, repositoryName = store.GetName(), repositoryPath = guid };
            if (ctx.Get("Commit") != "true") return Json(new { ok = true, committed = false, plan });
            // The identifier is chosen here so that the repository path can equal it, as in every project Altium makes.
            IEDMS_ManagedProject p = service.CreateProject();
            p.SetGUID(guid);
            p.SetHRID(name);
            p.SetDescription(description);
            p.SetProjectType("PcbProject");
            p.SetRepositoryGUID(repository);
            p.SetRepositoryPath(guid);
            bool added = service.AddProject(p, out string given, out string error);
            IEDMS_ManagedProject made = Find(service, name);
            return Json(new { ok = added && made != null, committed = made != null, given, error, plan, project = made == null ? null : ProjectReads.Describe(made) });
        }

        [HotCommand("CheckoutTestProject", "Fetch a test project's files into a new folder (Name=|Folder=|Vault=)")]
        public static string CheckoutTestProject(CommandContext ctx)
        {
            IEDMS_ManagedProject p = Existing(ctx);
            string folder = Folder(ctx);
            if (Directory.Exists(folder) && Directory.EnumerateFileSystemEntries(folder).Any()) throw new UserException("That folder is not empty.");
            Directory.CreateDirectory(folder);
            // The Git provider is asked directly: the checkout calls of the project modules fail on an empty repository.
            IVcsDesignVault store = Store(p.GetRepositoryGUID());
            IVcsProvider git = Manager().GetProviderByType(TProviderType.ptGit) ?? throw new UserException("Altium's Git support is not loaded.");
            string root = store.GetRepositoryAddress(), path = p.GetRepositoryPath();
            IEDesignData_VcsBasedProjectActions actions = Actions();
            var tried = new List<object>();
            var ways = new (string, Func<string>)[]
            {
                ("project object", () => { IVcsProject vcs = git.CreateProject(); vcs.SetLocalProj(folder); return vcs.CheckoutProject(store, path, folder, ""); }),
            };
            foreach (var (way, run) in ways)
            {
                string error = null, result = null;
                try { result = Clean(run(), store); } catch (Exception e) { error = Clean(e.GetBaseException().Message, store); }
                tried.Add(new { way, result, error });
                if (Directory.Exists(folder) && Directory.EnumerateFileSystemEntries(folder).Any()) break;
            }
            return Json(new { ok = Directory.EnumerateFileSystemEntries(folder).Any(), folder, tried, files = Files(folder) });
        }

        [HotCommand("StartTestProject", "Make a folder of design files the working copy of an empty test project. Local only; commit and push follow (Name=|Folder=|Vault=)")]
        public static string StartTestProject(CommandContext ctx)
        {
            IEDMS_ManagedProject p = Existing(ctx);
            string folder = Folder(ctx), git = Path.Combine(folder, ".git");
            if (!Directory.Exists(folder) || Directory.GetFiles(folder, "*.PrjPcb").Length != 1) throw new UserException("The folder must hold exactly one .PrjPcb.");
            if (Directory.Exists(git)) throw new UserException("That folder is already a working copy.");
            string address = Address(Store(p.GetRepositoryGUID()), p.GetRepositoryPath());
            if (address.Contains('@')) throw new UserException("The repository address holds a user name, so it is not written to disk.");
            // Altium's own Import leaves the project out of the remote address, so the empty working copy is written here in the form Altium uses.
            foreach (string d in new[] { "objects/info", "objects/pack", "refs/heads", "refs/tags", "info" }) Directory.CreateDirectory(Path.Combine(git, d));
            File.WriteAllText(Path.Combine(git, "HEAD"), "ref: refs/heads/master\n");
            File.WriteAllText(Path.Combine(git, "config"), "[core]\n\tbare = false\n\trepositoryformatversion = 0\n\tfilemode = false\n\tsymlinks = false\n\tignorecase = true\n\tlogallrefupdates = true\n"
                + "[remote \"origin\"]\n\turl = " + address + "\n\tfetch = +refs/heads/*:refs/remotes/origin/*\n[branch \"master\"]\n\tremote = origin\n\tmerge = refs/heads/master\n");
            return Json(new { ok = true, folder, files = Files(folder) });
        }

        [HotCommand("PushTestProject", "Send a test project's commits to the workspace (Name=|Folder=|Vault=)")]
        public static string PushTestProject(CommandContext ctx)
        {
            IEDMS_ManagedProject p = Existing(ctx);
            IVcsProject vcs = Open(Manager(), Folder(ctx), p);
            var git = vcs as IGitVcsProject ?? throw new UserException("Not a Git project.");
            IVcsDesignVault store = Store(p.GetRepositoryGUID());
            object before = Try(() => git.GetAheadCount());
            string error = null; int? result = null;
            try { result = git.Push(); } catch (Exception e) { error = Clean(e.GetBaseException().Message, store); }
            return Json(new { ok = error == null, error, result, aheadBefore = before, aheadAfter = Try(() => git.GetAheadCount()), revision = Try(() => git.GetCurrentRevision()) });
        }

        [HotCommand("CommitTestProject", "Commit named files of a checked-out test project (Name=|Folder=|Files=a,b|Message=|Vault=)")]
        public static string CommitTestProject(CommandContext ctx)
        {
            IEDMS_ManagedProject p = Existing(ctx);
            string folder = Folder(ctx), message = ctx.Get("Message", "");
            if (message.Length == 0) throw new UserException("Give a Message.");
            IVcsManager manager = Manager();
            IVcsProject vcs = Open(manager, folder, p);
            IVcsFileNames all = manager.GetVcsFileNamesFactory().GetEmptyList(), fresh = manager.GetVcsFileNamesFactory().GetEmptyList();
            var status = new List<object>();
            foreach (string file in (ctx.Get("Files") ?? "").Split(',', StringSplitOptions.RemoveEmptyEntries | StringSplitOptions.TrimEntries))
            {
                string path = Path.GetFullPath(Path.Combine(folder, file));
                if (!path.StartsWith(folder + Path.DirectorySeparatorChar, StringComparison.OrdinalIgnoreCase) || !File.Exists(path)) throw new UserException("Not a file in that folder: " + file);
                all.Add(path);
                status.Add(new { file, before = Try(() => manager.GetStatusString(vcs, path)) });
                fresh.Add(path);
            }
            if (all.GetCount() == 0) throw new UserException("Name the files: Files=a,b.");
            IVcsDesignVault store = Store(p.GetRepositoryGUID());
            string added = Clean(Try(() => vcs.Add(fresh, message, new TVcsAddFlagSet()))?.ToString(), store);
            string committed = Clean(Try(() => manager.GetProviderByType(TProviderType.ptGit).Commit(Address(store, p.GetRepositoryPath()), folder, message, all))?.ToString(), store);
            return Json(new { ok = true, folder, status, added, committed });
        }

        [HotCommand("TestProjectHistory", "Revisions of one file of a checked-out test project (Name=|Folder=|File=|Vault=)")]
        public static string TestProjectHistory(CommandContext ctx)
        {
            IEDMS_ManagedProject p = Existing(ctx);
            string folder = Folder(ctx), path = Path.Combine(folder, ctx.Get("File", ""));
            IVcsManager manager = Manager();
            IVcsProject vcs = Open(manager, folder, p);
            IVcsRevisions revisions = manager.GetRevisions(vcs, path);
            var list = new List<object>();
            for (int i = 0; i < (revisions?.GetCount() ?? 0); i++)
            {
                var r = revisions.GetItems(i) as IVcsRevisionInfo;
                if (r != null) list.Add(new { revision = Try(() => r.GetRevision()), comment = Try(() => r.GetComment()), date = Try(() => DateTime.FromOADate(r.GetDateTime())) });
            }
            return Json(new { ok = true, project = ProjectReads.Describe(p), url = Try(() => Service(ctx).GetProjectUrl(p.GetGUID())), location = Try(() => vcs.GetLocationInRepository(path)), status = Try(() => manager.GetStatusString(vcs, path)), revisions = list });
        }

        [HotCommand("UpdateTestProject", "Change a test project's description (Name=|Description=|Vault=)")]
        public static string UpdateTestProject(CommandContext ctx)
        {
            IEDMS_ManagedProject p = Existing(ctx);
            object before = ProjectReads.Describe(p);
            p.SetDescription(ctx.Get("Description", ""));
            bool ok = Service(ctx).UpdateProject(p, out string error);
            return Json(new { ok, error, before, after = ProjectReads.Describe(Find(Service(ctx), p.GetHRID())) });
        }

        // Every project has its own Git repository below the store's address.
        private static string Address(IVcsDesignVault store, string path) => store.GetRepositoryAddress().TrimEnd('/') + "/" + path + ".git";

        // Repository addresses can carry credentials, so they never leave this process.
        private static string Clean(string text, IVcsDesignVault store) => Regex.Replace(text ?? "", @"\w+://\S+", "<repository address>").Replace(store.GetRepositoryAddress() ?? "\0", "<repository address>");

        private static IVcsProject Open(IVcsManager manager, string folder, IEDMS_ManagedProject p)
        {
            if (!Directory.Exists(Path.Combine(folder, ".git"))) throw new UserException("That folder is not a checked-out project.");
            IVcsProject vcs = manager.GetProviderByType(TProviderType.ptGit)?.CreateProject() ?? throw new UserException("Altium's Git support is not loaded.");
            vcs.SetLocalProj(folder);
            vcs.LinkLocalFolder(folder);
            if (!File.ReadAllText(Path.Combine(folder, ".git", "config")).Contains("/" + p.GetRepositoryPath() + ".git", StringComparison.OrdinalIgnoreCase)) throw new UserException("That folder does not belong to " + p.GetHRID() + ".");
            return vcs;
        }

        private static object Files(string folder) => Directory.EnumerateFiles(folder, "*", SearchOption.AllDirectories).Select(f => Path.GetRelativePath(folder, f)).Where(f => !f.StartsWith(".git")).ToList();

        private static string Folder(CommandContext ctx)
        {
            string folder = Path.GetFullPath(ctx.Get("Folder", "x")).TrimEnd('\\');
            if (!folder.StartsWith(Root, StringComparison.OrdinalIgnoreCase)) throw new UserException("The folder must be under " + Root);
            return folder;
        }

        private static string Name(CommandContext ctx)
        {
            string name = ctx.Get("Name", "");
            return Allowed.IsMatch(name) ? name : throw new UserException("Only names like ADOM-TEST-PCB are allowed.");
        }

        private static IEDMS_ManagedProject Existing(CommandContext ctx) => Find(Service(ctx), Name(ctx)) ?? throw new UserException("No such test project.");

        private static IEDMS_ManagedProjectsService Service(CommandContext ctx)
        {
            IEDMS_DXPServerManager server = ProjectReads.Server();
            string wanted = ctx.Get("Vault", ""), connected = server.GetEnterpriseVault()?.GetVaultGUID() ?? "";
            if (!string.Equals(wanted.Trim('{', '}'), connected.Trim('{', '}'), StringComparison.OrdinalIgnoreCase) || wanted == "") throw new UserException($"Altium is connected to {connected}, not to the workspace named.");
            return server.GetProjectsService() ?? throw new UserException("The project service is not available.");
        }

        private static IEDMS_ManagedProject Find(IEDMS_ManagedProjectsService service, string name)
        {
            if (!service.LoadProjects(true, out string error)) throw new UserException("The workspace would not list its projects: " + error);
            for (int i = 0; i < service.GetProjectsCount(); i++)
                if (string.Equals(service.GetProjects(i)?.GetHRID(), name, StringComparison.OrdinalIgnoreCase)) return service.GetProjects(i);
            return null;
        }

        private static IVcsManager Manager() => DXP.GlobalVars.Client.GetServerModuleByName("VersionControl") as IVcsManager ?? throw new UserException("Altium's version control is not loaded.");
        private static IVcsBasedProjectCommands Commands() => DXP.GlobalVars.Client.GetServerModuleByName("VersionControl") as IVcsBasedProjectCommands ?? throw new UserException("Altium's version control is not loaded.");
        private static IEDesignData_VcsBasedProjectActions Actions() => (DXP.GlobalVars.Client.GetServerModuleByName("EDesignData") as IEDesignDataInterface)?.GetVcsBasedProjectActions() ?? throw new UserException("Altium's project actions are not available.");
        private static IVcsDesignVault Store(string guid) => Commands().GetDesignVaultByGUID(guid) ?? throw new UserException("No such repository: " + guid);
    }
}
