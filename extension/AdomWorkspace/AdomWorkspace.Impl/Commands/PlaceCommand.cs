using System;
using System.Collections.Generic;
using System.Globalization;
using System.Linq;
using System.Text.RegularExpressions;
using DXP;
using SCH;
using static AdSamples.AdomWorkspace.ReadCommands;

namespace AdSamples.AdomWorkspace
{
    /// <summary>
    /// Places one workspace component on an open sheet: Altium loads it by its ID, and it is added to the sheet only when
    /// it is the revision that was asked for. No panel, no clicks.
    /// </summary>
    internal static class PlaceCommand
    {
        private const int CoordPerMil = 10000;      // the schematic editor's internal unit

        [HotCommand("PlacePart", "Place a workspace component on a sheet (Sheet=<full path of the .SchDoc>|Component=<revision GUID>|X=<mil>|Y=<mil>|Vault=<GUID>[|Designator=U1|Save=true])")]
        public static string PlacePart(CommandContext ctx)
        {
            IEDMS_Vault v = Vault(ctx);
            int x = Mils(ctx, "X"), y = Mils(ctx, "Y");
            string designator = ctx.Get("Designator");
            if (designator != null && !Regex.IsMatch(designator, @"^[A-Za-z][A-Za-z0-9_]{0,15}\??$")) throw new UserException("Designator must be like U1 or U?.");
            IULB_ItemRevision rev = v.ItemRevisionByGUID(ctx.Get("Component", "")) ?? throw new UserException("The workspace did not return that component revision. If Altium has just started it may still be connecting: try again in a minute.");
            ISch_ServerInterface server = SCH.GlobalVars.SchServer ?? throw new UserException("The schematic editor is not loaded.");
            string path = ctx.Get("Sheet", "");
            if (!System.IO.Path.IsPathFullyQualified(path) || !path.EndsWith(".SchDoc", StringComparison.OrdinalIgnoreCase) || !System.IO.File.Exists(path))
                throw new UserException("Sheet must be the full path of an existing .SchDoc.");
            IClient client = DXP.GlobalVars.Client;
            IServerDocument file = client.GetDocumentByPath(path) ?? client.OpenDocument("SCH", path) ?? throw new UserException("Altium could not open that sheet.");
            ISch_Document sheet = server.GetSchDocumentByPath(path) ?? throw new UserException("Altium opened the file, but not as a schematic sheet.");
            if (designator != null && !designator.EndsWith("?") && Parts(sheet).Any(p => string.Equals(Designator(p), designator, StringComparison.OrdinalIgnoreCase)))
                throw new UserException($"{designator} is already on that sheet.");

            ISch_Component part = server.LoadComponent(EDP.TLibIdentifierKind.eLibIdentifierKind_VaultName, v.GetHRID(), rev.GetHRID())
                                  ?? throw new UserException("Altium could not load that component from the workspace.");
            if (!Same(part.GetState_RevisionGUID(), rev.GetGUID()) || !Same(part.GetState_ItemGUID(), rev.GetItemGUID()))
                throw new UserException($"Altium loaded a different component ({part.GetState_DesignItemId()}); nothing was placed.");

            IProcessControl undo = (server as IServerModule)?.GetProcessControl() ?? DXP.GlobalVars.Client.GetServerModuleByName("Sch")?.GetProcessControl();
            undo?.PreProcess(sheet, "");
            try
            {
                if (designator != null) part.GetState_SchDesignator().SetState_Text(designator);
                part.MoveToXY(x * CoordPerMil, y * CoordPerMil);
                sheet.RegisterSchObjectInContainer(part);
                server.GetState_RobotManager().SendMessage(sheet, SCH.SCHConstant.BroadCast, SCH.SCHConstant.SCHMPrimitiveRegistration, part);
            }
            finally { undo?.PostProcess(sheet, ""); }
            sheet.GraphicallyInvalidate();

            string id = part.GetState_UniqueId();
            ISch_Component found = Parts(sheet).FirstOrDefault(p => p.GetState_UniqueId() == id && Same(p.GetState_RevisionGUID(), rev.GetGUID()));
            if (found == null) return Json(new { ok = false, error = "The part is not on the sheet after placing it." });
            file.SetModified(true);
            bool saved = ctx.Get("Save") == "true" && file.DoFileSave("");
            var at = found.GetState_Location();
            return Json(new
            {
                ok = true,
                saved,
                placed = new
                {
                    designator = Designator(found), uniqueId = id, id = found.GetState_DesignItemId(), itemGuid = found.GetState_ItemGUID(), revisionGuid = found.GetState_RevisionGUID(),
                    xMil = at.X / (double)CoordPerMil, yMil = at.Y / (double)CoordPerMil
                }
            });
        }

        private static int Mils(CommandContext ctx, string name) =>
            int.TryParse(ctx.Get(name), NumberStyles.AllowLeadingSign, CultureInfo.InvariantCulture, out int n) && Math.Abs(n) <= 100000 ? n : throw new UserException(name + " must be a whole number of mils.");

        private static bool Same(string a, string b) => Guid.TryParse(a, out var x) && Guid.TryParse(b, out var y) && x == y;

        private static string Designator(ISch_Component c) => c.GetState_SchDesignator()?.GetState_Text();

        private static List<ISch_Component> Parts(ISch_Document sheet)
        {
            var parts = new List<ISch_Component>();
            ISch_Iterator iterator = sheet.SchIterator_Create();
            var kinds = new SCH.TObjectSet();
            kinds.Add(SCH.TObjectId.eSchComponent);
            iterator.AddFilter_ObjectSet(kinds);
            for (var c = iterator.FirstSchObject() as ISch_Component; c != null; c = iterator.NextSchObject() as ISch_Component) parts.Add(c);
            sheet.SchIterator_Destroy(ref iterator);
            return parts;
        }
    }
}
