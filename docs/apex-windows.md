# APEX Invite Beta for Windows

The build below creates `dist/APEX-Invite-Beta-0.2.0-windows-x64.zip`. Extract the entire ZIP
and double-click `APEX/Apex.exe`. Keep `_internal` beside the executable.
The runtime includes Python, Drive's Data Out receiver, the manual tune sheet
and offline Studio editing/export. See the [tester guide](apex-invite-beta-tester.md).

Use Windows 11 x64 and a browser. Chrome or Edge opens an app window;
otherwise APEX opens the default browser. The download is unsigned, so Windows may show a publisher
or reputation prompt. No code-signing identity was configured for this build.

## Data and updates

The packaged app stores manual profiles, text exports, Studio projects, and
launcher logs in `%LOCALAPPDATA%/APEX Invite Beta`. The source checkout continues
to use `runtime/tuning-companion`; packaging does not migrate or change those
records. Use `--data-dir` only when intentionally selecting another data folder.

To update, finish active work, choose **Quit APEX** from the dashboard's three-dot
menu, extract the new ZIP into a new folder, and open its executable. User data
does not depend on where the executable is located. Closing only the browser
window leaves the helper running; reopening the app reuses it.

Use `Apex.exe` to reconnect instead of a bookmarked port. Exclusive loopback
binding, automatic port fallback, and per-instance health checks remain enabled.
The offline page explains how to reopen the executable. This portable edition
does not register a protocol handler, Windows service, or startup task.

## Package contents

- `Apex.exe`: windowed launcher and bundled helper entry point.
- `_internal`: embedded CPython 3.14, standard library, required native DLLs,
  beta application code, UI and reference data.
- `START-HERE.txt`: short recipient instructions.
- `TESTER-GUIDE.md`: setup, tune sheet, Studio, and troubleshooting.
- `licenses`: Python, runtime dependency, font, data, and application notices.
- `build-info.json`: version, dependency versions, and hashes of package files.

The package includes the bundled OFL VT323 font and an original geometric flag
icon. The frozen helper denies capture, macro input and live Studio routes. The
package omits the live Studio worker, native OCR bridge, private game fixtures and
remote runner. The source workflow retains its existing internal automation. See the
[setup guide](../README.md#connect-forza-telemetry) for the in-game Data Out settings.

## Rebuild

Build on Windows with 64-bit Python 3.14. Build-time Python is only needed by the
maintainer, not by recipients. The isolated build environment stays under runtime.

```powershell
py -3.14 -m venv runtime/apex-build-env
./runtime/apex-build-env/Scripts/python.exe -m pip install -r packaging/requirements-windows.txt
./runtime/apex-build-env/Scripts/python.exe -B scripts/build_apex_windows.py --version 0.2.0
$apexChrome = Join-Path $env:ProgramFiles 'Google/Chrome/Application/chrome.exe'
./runtime/apex-build-env/Scripts/python.exe -B scripts/smoke_apex_windows.py dist/APEX-Invite-Beta-0.2.0-windows-x64.zip --browser $apexChrome
```

Each build has a new staging directory under `build/apex`. The final ZIP and its
`.zip.sha256` sidecar go into `dist`. Rebuilding a version replaces only that
version's generated archive and checksum. Dependencies are pinned; timestamps
and executable metadata mean separate builds are not byte-for-byte identical.

The build follows [PyInstaller's resource and executable path guidance](https://pyinstaller.org/en/stable/runtime-information.html).
Frozen child processes dispatch through `Apex.exe` instead of trying to invoke
Python's `-m` interface. Browser launches temporarily restore the
normal Windows DLL search path as described in
[PyInstaller's external process guidance](https://pyinstaller.org/en/stable/common-issues-and-pitfalls.html#launching-external-programs-from-the-frozen-application).

## Verification

The executable smoke test extracts the actual ZIP into a path containing spaces
and a non-ASCII character. It removes Python from the child process PATH, isolates
LOCALAPPDATA, and verifies every manifest hash. It exercises actual UDP with a
synthetic packet, default and occupied ports, denied automation with a valid
app token, direct worker dispatch rejection, manual profiles and exact text
export, offline Studio, and local data persistence across a move and restart.
Pass `--browser` with a Chromium executable and use Node 24 for the headless UI
checks, including dismiss/reopen, waiting, demo, live, and stale.

The smoke test prints the report path, with a disposable extraction and logs
under the system temp folder. It stops its helper and headless browser on exit.
It leaves existing APEX installs and FH6 sessions alone.

Run the [source checks](../CONTRIBUTING.md#run-the-checks) before packaging.

Record a separate clean Windows 11 x64 guest result when a guest without Python
or APEX is available. Host PATH isolation does not establish that result.

Verify a downloaded ZIP against the adjacent checksum with:

```powershell
Get-FileHash ./APEX-Invite-Beta-0.2.0-windows-x64.zip -Algorithm SHA256
```
