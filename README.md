# Altium Workspace bridge

Gives an AI in Adom fast, read-only access to the component library in your Altium workspace, through the Altium on your
PC. It is an Adom Bridge bridge: verbs start with `altiumws_`. See [SKILL.md](SKILL.md) for the verbs.

## How it works

Altium's Components panel syncs the workspace library into a SQLite file under
`%ProgramData%\Altium\<installation>\ComponentPanelCache`. The bridge copies that file, reads the copy, and reloads when
Altium updates it. It needs no Altium 365 API access, token or password, and works while Altium is closed.

- `bridge/library.py`: finds and copies the index; components, search, BOM matching, cached models
- `bridge/schfile.py`: placed parts and their workspace links from `.PrjPcb` and `.SchDoc`
- `bridge/server.py`: the verbs and the HTTP server
- `test/`: runs the real server on a made-up workspace; no Altium needed

Python standard library only.

## Limits

- The index layout is Altium's own and undocumented (checked with Altium Designer Develop 26, index version 20). If an update
  changes it, verbs answer `index_unreadable`.
- No live stock or prices.
- Placing a part on a sheet is experimental; it uses the Altium bridge's click-based placement, which failed when tested.
- Creating or editing workspace components is not supported.

## Develop

    python3 test/test_bridge.py
    scripts/dev-install.sh        # test, build, install on this PC and pin; publishes nothing
