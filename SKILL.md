---
name: altium-workspace-bridge
description: >-
  Search, inspect and check the component library in the organisation's Altium workspace (Altium 365) through the
  Altium on the user's PC: altiumws_* verbs. Use before sourcing or creating any part, and when asked "do we have
  this part", "search our altium library", "which BOM lines are in our workspace", "use our workspace parts", "check
  this design against our library", "are these parts out of date", "what uses this footprint", or "audit the library".
---

# altium-workspace-bridge

```bash
adom-bridge --ai-thread "<your thread name>" altiumws_<verb> '<json args>'
```

**Look in the workspace first.** Before sourcing, importing or drawing a part for this organisation, check whether the
workspace already has it. A part that is there carries an approved maker and MPN, symbol and footprint.

| Goal | Verb |
|---|---|
| Find a part by MPN, value, package or description | `altiumws_search {"query":"100nF 0402 50V X7R"}` |
| Everything about one part | `altiumws_component {"id":"<CMP id, GUID, MPN or name>"}` |
| Which BOM lines the workspace has | `altiumws_match_bom {"lines":[{"ref":"C1","value":"100nF 50V","package":"0402"},{"ref":"U1","mpn":"..."}]}` |
| A design against the workspace: outdated, unlinked, missing | `altiumws_check_design {"path":"C:/proj/Board.PrjPcb"}` |
| Types, folders, makers, parameter names | `altiumws_facets {"by":"type"}` |
| Parts that use a footprint or symbol | `altiumws_where_used {"model":"RESC1005X40N"}` |
| Missing datasheets, makers, supplier numbers; duplicates | `altiumws_audit {}` |
| The .SchLib / .PcbLib behind a part | `altiumws_model_files {"id":"...","outputDir":"C:/work/lib"}` |
| Put a part on a sheet (needs the extension) | `altiumws_place {"id":"INA190A1IDCKR","sheet":"C:/proj/Main.SchDoc","x":3000,"y":2000,"designator":"U1"}` |
| Read the workspace as it is now (needs the extension) | `altiumws_live_read {"command":"WorkspaceStatus"}` |
| Is the Altium extension installed? Install or remove it | `altiumws_extension {"action":"status"}` |
| Does it all still work after an update? Changes nothing | `altiumws_self_test {}` |
| Every verb, with arguments | `altiumws_describe {}` |

## What to know

- **Where the data comes from.** Altium's Components panel keeps an index of the whole library on the PC. The bridge reads
  a copy, so Altium can be closed, nothing comes to the front, and the workspace cannot be changed. `source.indexUpdatedAt`
  says how fresh it is; opening the Components panel updates it.
- **`mpn` may come from the part choice** (`mpnSource: "partChoice"`): many passives have an approved part choice and an empty
  MPN parameter. Use `manufacturer` + `mpn`, not the raw parameters.
- **Ids can repeat** across components. When a call answers `ambiguous_component`, use the GUID it lists.
- **`equivalent` is a candidate, not an approval.** It meets the ratings the line states and says nothing about ones it does
  not. Always pass voltage, tolerance and dielectric when you know them.
- **`check_design` reads saved files.** Save in Altium first.
- **Live stock and price** are not in the index. Take the maker and MPN from `altiumws_component` to `adom-parts-search`.
- **`altiumws_place` loads the part by ID inside Altium**: no panel, no clicks, and Altium stays in the background. It opens
  the sheet when needed, saves the whole sheet unless `save` is false, and reports `verified` only after finding the part in
  the saved file. It refuses a designator that is already on that sheet. Wiring is a separate step.
- **Placeholder text on a placed part** ("CommentString", "MPNString") comes from the workspace component itself. Report it as a
  library fault; do not correct it on the sheet.
- **The live verbs need the extension**: with that Altium closed and the user's agreement, `altiumws_extension
  {"action":"install"}`; then once per Altium session `altium_run_command {"command":"AdomWorkspace:Start"}`.
- **After an Altium update**: on a version this bridge has not been tested on, reads carry a `warnings` entry and writes are refused
  (`altium_untested`). Tell the user; do not work around it. `extension_wrong_build` or `extension_different_version` means the
  extension needs reinstalling: offer it, and follow the reply's hint.
- **Two Altiums open**: name one with `instance` (`AD26`, `ADDevelop` or a pid) in the live verbs.
- **Writes to the workspace accept only test items for now** (`ADOM-TEST-...`), a guardrail until the review step exists.
  Creating and uploading are dry runs unless `commit` is true. Ask before each one.
