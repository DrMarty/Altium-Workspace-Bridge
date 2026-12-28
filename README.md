# Altium Workspace bridge

Gives an AI in Adom fast access to the component library in your Altium workspace, through the Altium on your
PC. It is an Adom Bridge bridge: verbs start with `altiumws_`. See [SKILL.md](SKILL.md) for the verbs.

## How it works

Altium's Components panel syncs the workspace library into a SQLite file under
`%ProgramData%\Altium\<installation>\ComponentPanelCache`. The bridge copies that file, reads the copy, and reloads when
Altium updates it. It needs no Altium 365 API access, token or password, and works while Altium is closed.

- `bridge/library.py`: finds and copies the index; components, search, BOM matching, cached models
- `bridge/schfile.py`: placed parts and their workspace links from `.PrjPcb` and `.SchDoc`
- `bridge/server.py`: the verbs and the HTTP server
- `bridge/live.py`: talks to the extension in the running Altium
- `bridge/extension.py`: installs, updates and removes that extension (`altiumws_extension`)
- `extension/`: the Altium extension, C#
- `test/`: runs the real server on a made-up workspace; no Altium needed

The bridge uses the Python standard library only.

## The Altium extension

The live verbs need a small extension inside Altium. It works through the connection Altium already has, as whoever is signed
in there, and never reads a password or token. Only the same Windows user can connect to it. It adds no menus.

In Altium it is listed as **Adom Workspace Bridge** (user menu > Extensions and Updates > Installed). That text is in
[bridge/about.json](bridge/about.json); `scripts/draw-icon.py` draws the images.

`altiumws_extension` lists the Altium installations on the PC and installs into or removes from the one you name, while it is
closed. It backs up Altium's extension list first. Two builds are included, one for each .NET version Altium hosts:

| Altium Designer | Build | Checked |
|---|---|---|
| 26.12 and later | net10.0 | runs in Develop 26.12.2 |
| 26.1 to 26.11 | net8.0 | runs in 26.10.1 |

### When Altium is updated

An update can move Altium to another .NET version or change what the extension relies on. So every live call checks the Altium
that will answer:

- **Altium version not in [bridge/tested.json](bridge/tested.json)** (first three parts, such as 26.12.2): reads work and carry
  a warning, writes are refused.
- **Extension missing, built for another .NET version, or not this bridge's**: writes are refused, and the reply says how to
  reinstall. `altiumws_extension` shows the state of each installation.

`altiumws_self_test` tries the connection, the reads and two dry runs, and changes nothing.

To add a version to the list: update Altium, `scripts/build-extension.sh`, `scripts/check-sdk.sh` (reports any change in the
Altium SDK members the extension uses, against `extension/sdk-used/`), `altiumws_self_test`, then place a part on a scratch sheet
with the version added to a local copy of the list.

Diagram: [docs/architecture.html](docs/architecture.html).

## Limits

- The index layout is Altium's own and undocumented (checked with Altium Designer Develop 26, index version 20). If an update
  changes it, verbs answer `index_unreadable`.
- No live stock or prices.
- Placing a part (`altiumws_place`) has been run on 26.10.1 and Develop 26.12.2. Taking a placed part through to a board has not been tried.
- Workspace writes are limited to test items named `ADOM-TEST-...` for now. This is a guardrail for testing; it goes when the
  review and approval step is built.

## Develop

    for t in test/test_*.py; do python3 $t; done
    scripts/build-extension.sh    # needs the .NET 10 SDK and the Altium versions to build against
    scripts/dev-install.sh        # test, build, install on this PC and pin; publishes nothing

`build-extension.sh debug` makes a build that picks up new commands without restarting Altium (`update-extension.sh`).
The release build has none of that code.

## Licence

[MIT](LICENSE). The extension is built on Altium's sample framework, also MIT: see
[extension/LICENSE-altium-samples](extension/LICENSE-altium-samples).
