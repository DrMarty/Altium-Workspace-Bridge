using System;
using System.Collections.Generic;
using System.Linq;
using DXP;
using SCH;
using static AdSamples.AdomWorkspace.ReadCommands;

namespace AdSamples.AdomWorkspace
{
    /// <summary>Links parts already placed on an open local sheet to a component in the workspace. Changes the open sheet only.</summary>
    internal static class LinkCommand
    {
        [HotCommand("LinkParts", "Link placed parts to a workspace component (Sheet=<path of the open .SchDoc>|Designators=R1,R2|Component=<revision GUID>|Vault=<GUID>)")]
        public static string LinkParts(CommandContext ctx)
        {
            IEDMS_Vault v = Vault(ctx);
            IULB_ItemRevision rev = v.ItemRevisionByGUID(ctx.Get("Component", "")) ?? throw new UserException("No such component revision.");
            var wanted = (ctx.Get("Designators") ?? "").Split(',', StringSplitOptions.RemoveEmptyEntries | StringSplitOptions.TrimEntries).ToHashSet(StringComparer.OrdinalIgnoreCase);
            if (wanted.Count == 0) throw new UserException("Name the parts: Designators=R1,R2.");
            string symbol = null;
            IInterfaceList links = Wait(v.GetItemRevisionLinks(rev.GetGUID(), "", Flags(), null, null)).GetItemRevisionLinks();
            for (int i = 0; i < links.GetCount(); i++)
                if (links.Get(i) is IULB_ItemRevisionLink l && l.GetHRID()?.StartsWith("SCHLIB") == true) symbol = l.GetChildItemRevisionGUID();
            IULB_ItemRevision symbolRev = symbol == null ? null : v.ItemRevisionByGUID(symbol);

            ISch_ServerInterface server = SCH.GlobalVars.SchServer ?? throw new UserException("The schematic editor is not loaded.");
            ISch_Document sheet = server.GetSchDocumentByPath(ctx.Get("Sheet", "")) ?? throw new UserException("That sheet is not open.");
            var parts = new List<ISch_Component>();
            ISch_Iterator iterator = sheet.SchIterator_Create();
            var kinds = new SCH.TObjectSet();
            kinds.Add(SCH.TObjectId.eSchComponent);
            iterator.AddFilter_ObjectSet(kinds);
            for (var c = iterator.FirstSchObject() as ISch_Component; c != null; c = iterator.NextSchObject() as ISch_Component) parts.Add(c);
            sheet.SchIterator_Destroy(ref iterator);

            ISch_RobotManager robot = server.GetState_RobotManager();
            var done = new List<object>();
            foreach (ISch_Component c in parts)
            {
                string designator = c.GetState_SchDesignator()?.GetState_Text();
                if (designator == null || !wanted.Contains(designator)) continue;
                robot.SendMessage(c, SCH.SCHConstant.BroadCast, SCH.SCHConstant.SCHMBeginModify, SCH.SCHConstant.NoEventData);
                c.SetState_VaultGUID(v.GetVaultGUID());
                c.SetState_ItemGUID(rev.GetItemGUID());
                c.SetState_RevisionGUID(rev.GetGUID());
                c.SetState_DesignItemId(rev.GetItemHRID());
                if (symbolRev != null)
                {
                    c.SetState_SymbolVaultGUID(v.GetVaultGUID());
                    c.SetState_SymbolItemGUID(symbolRev.GetItemGUID());
                    c.SetState_SymbolRevisionGUID(symbolRev.GetGUID());
                }
                robot.SendMessage(c, SCH.SCHConstant.BroadCast, SCH.SCHConstant.SCHMEndModify, SCH.SCHConstant.NoEventData);
                done.Add(new { designator, itemGuid = c.GetState_ItemGUID(), revisionGuid = c.GetState_RevisionGUID() });
            }
            return Json(new { ok = done.Count == wanted.Count, linked = done });
        }
    }
}
