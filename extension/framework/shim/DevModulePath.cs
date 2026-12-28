// Debug builds only: where the hot-reloaded module is, found at run time so no user's folder is compiled in.
namespace Altium.Designer.HotReload
{
    internal static class HotReloadBuild
    {
        public static string ModulePath => System.IO.Path.Combine(
            System.Environment.GetFolderPath(System.Environment.SpecialFolder.LocalApplicationData), "AdomWorkspace", "module", "AdomWorkspace.Impl.dll");
    }
}
