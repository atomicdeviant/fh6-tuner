# APEX

APEX is an unofficial Windows companion for Forza Horizon 6. Follow live car
telemetry, record and compare tuning setups, and design vinyl artwork in Studio.
The dashboard opens in your browser, and recordings and projects stay on your PC.

## Run from source

1. Install 64-bit Python 3.10 or newer on Windows 10 or 11. Enable the Python
   launcher (`py`) during installation.
2. On GitHub, open **Code** and clone the repository or choose **Download ZIP**.
   Extract the entire ZIP before opening APEX.
3. Open the checkout or extracted folder and double-click `start_apex.bat`.
   The dashboard opens in Chrome, Edge, or your default browser. The base app
   uses Python's standard library.

The source checkout keeps local data in `runtime/tuning-companion`. Use
**Quit APEX** from the dashboard's three-dot menu to stop the local helper.
For a portable build with Python included, see the [Windows packaging guide](docs/apex-windows.md).

## Connect Forza telemetry

Open **Settings → HUD and Gameplay** in Forza Horizon 6 and configure Data Out.

| Game setting | Value |
| --- | --- |
| Data Out | On |
| Data Out IP Address | `127.0.0.1` |
| Data Out IP Port | `5301` by default. Match the actual port in Drive's Connection setup. |

Return to free roam or a race and drive briefly. The game sends packets while
you drive, and the dashboard uses them to identify your car and fill the live
gauges. [Forza Data Out documentation](https://support.forza.net/hc/en-us/articles/51744149102611-Forza-Horizon-6-Data-Out-Documentation)

Open **Connection setup** next to the connection status on **Drive** to see
the port APEX is listening on. Choose **Demo mode** from the three-dot menu
to try the gauges without opening the game.

## Record and compare a tune

1. Install the **English (United States)** OCR component from Windows language
   options. Set the game menus to English and use a 16:9 game window.
2. Drive briefly to identify your car, then open **Setup** on the **Drive**
   dashboard. Choose **Run tune capture** for the tuning tabs, **Run parts
   capture** for the upgrade menus, or **Run full capture** for both. Follow the
   on-screen prompts and keep the game window focused during capture.
3. Choose a driving mode and review the proposed changes against your recorded
   settings. Open **My cars** to revisit saved builds.

[How APEX uses the driving modes and recorded evidence](docs/drive-improve.md)

## Design vinyls in Studio

Open **Studio** to work with shapes, text, and your own images. Save the project
locally, inspect **Geometry preview**, and select **Export JSON** to export the
artwork. Editing and export work while the game is closed.

The optional live import worker needs its own dependency. In PowerShell, from
the source folder, create the environment the launcher will use.

```powershell
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-studio-worker.txt
.\start_apex.bat
```

If APEX is already running, use **Quit APEX** before restarting it. Live import
requires FH6 on the same PC and an open **Vinyl Group Editor**. Studio supports
starting from an empty editor or an ungrouped circle template whose exact layer
count you enter in the app. Automatic setup uses English menus and a 16:9 game
window and supports artwork up to 2,048 shapes. A prepared template can hold up
to 3,000 layers. Save and reopen the imported group in FH6 to verify the result.

Live Studio import writes to the running game, and compatibility can change
with game updates. Forza restricts unauthorized modifications, and game-side
automation can carry account risk. Review the
[Forza Code of Conduct](https://support.forza.net/hc/en-us/articles/360035563914-Forza-Code-of-Conduct).

## Troubleshooting

- **Dashboard did not open.** Run `start_apex.bat` from the extracted folder
  and check `runtime/tuning-companion/launcher/launch.log` and `helper.log` in
  that same directory. Reopen APEX using the launcher so it can select a free
  web port.
- **No live readings.** Confirm the destination IP and matching UDP port, then
  drive out of the menus. Forza recommends avoiding ports 5200 through 5300.
  Choose **Quit APEX**, run `.\start_apex.bat --udp-port 5301` from the source
  folder, then set the game's Data Out IP Port to `5301`. Close other tools
  listening on that port.
- **OCR or capture stopped.** Check that English (United States) OCR is
  installed, the game menus use English, and the game runs in a 16:9 window.
  Use the same Windows permission level for both apps and hide overlays covering
  menu labels or controls. Review the capture message under **Errors**.
- **Studio reports a layer limit.** Compare Studio's saved-vinyl layer count
  with the available slots on the target car section. FH6 counts unused template
  layers too. Lower artwork conversion detail and import into a smaller template
  to reduce the saved group size.

## Screenshots

These screenshots use APEX's built-in demos and original sample artwork.

### Drive

![Drive dashboard showing telemetry gauges and driving feel controls](docs/screenshots/drive.jpg)

### Setup

![Connection setup showing the Data Out settings and help for a first connection](docs/screenshots/setup.jpg)

### Studio

![Studio vinyl workspace showing the canvas, layers, and geometry preview](docs/screenshots/studio.jpg)

## Contribute

Report bugs and suggest improvements in GitHub Issues, or fork APEX and open a pull request. The [contribution guide](CONTRIBUTING.md) covers the workflow, local checks, and how to share diagnostics safely.

## License

Original APEX code and its documentation are available under the [MIT License](LICENSE).
The APEX name and logo are outside the scope of the code license.

### Third-party notices

Inherited Painter code ships with the [Painter notice](LICENSE.forza-painter) and
[custom importer notice](LICENSE.custom-importer). The
[car-data notice](tuning_companion/data/LICENSE-fh6-tel.txt) and
[VT323 font license](tuning_companion/ui/fonts/OFL.txt) cover those components.
