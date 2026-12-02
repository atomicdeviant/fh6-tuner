# APEX portable Windows app

The build below creates `dist/APEX-0.1.0-windows-x64.zip`. Extract the entire ZIP
and double-click `APEX/Apex.exe`. Keep `_internal` beside the executable.
Python and the Studio worker dependencies are included.

Windows 10/11 x64 and a browser are required. Chrome or Edge opens an app window;
otherwise APEX opens the default browser. Tuning capture uses the Windows English
OCR language component. The download is unsigned, so Windows may show a publisher
or reputation prompt. No code-signing identity was configured for this build.

## Data and updates

The packaged app stores cars, recorded settings, tuning history, profiles, Studio
projects, and diagnostics in `%LOCALAPPDATA%/APEX`. The source checkout continues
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

- `Apex.exe`: windowed launcher and dispatch for the bundled helper/Studio worker.
- `_internal`: embedded CPython 3.14, standard library, required native DLLs,
  psutil, Pillow, application code, UI, OCR bridge, and reference data.
- `START-HERE.txt`: short recipient instructions.
- `licenses`: Python, runtime dependency, font, data, and application notices.
- `build-info.json`: version, dependency versions, and hashes of package files.

The package includes the bundled OFL VT323 font and an original geometric flag
icon. APEX creates recordings and other local app data on first use. See the
[setup guide](../README.md#connect-forza-telemetry) for the in-game Data Out settings.

## Rebuild

Build on Windows with 64-bit Python 3.14. Build-time Python is only needed by the
maintainer, not by recipients. The isolated build environment stays under runtime.

```powershell
py -3.14 -m venv runtime/apex-build-env
./runtime/apex-build-env/Scripts/python.exe -m pip install -r packaging/requirements-windows.txt
./runtime/apex-build-env/Scripts/python.exe -B scripts/build_apex_windows.py --version 0.1.0
./runtime/apex-build-env/Scripts/python.exe -B scripts/smoke_apex_windows.py dist/APEX-0.1.0-windows-x64.zip
```

Each build has a new staging directory under `build/apex`. The final ZIP and its
`.zip.sha256` sidecar go into `dist`. Rebuilding a version replaces only that
version's generated archive and checksum. Dependencies are pinned; timestamps
and executable metadata mean separate builds are not byte-for-byte identical.

The build follows [PyInstaller's resource and executable path guidance](https://pyinstaller.org/en/stable/runtime-information.html).
Frozen child processes dispatch through `Apex.exe` instead of trying to invoke
Python's `-m` interface. Browser and PowerShell launches temporarily restore the
normal Windows DLL search path as described in
[PyInstaller's external process guidance](https://pyinstaller.org/en/stable/common-issues-and-pitfalls.html#launching-external-programs-from-the-frozen-application).

## Verification

The executable smoke test extracts the actual ZIP into a path containing spaces
and a non-ASCII character. It removes Python from the child process PATH, isolates
LOCALAPPDATA, verifies every manifest hash, starts bundled OCR on a generated
image, checks UI/Studio/offline resources, handles an occupied web port, reuses
the warm helper, and preserves a saved profile and Studio project after moving
the extracted app and restarting it. Studio worker dispatch is tested with an
existing cancellation request before game discovery or memory writes.

Results are saved in `runtime/apex-package-validation.json`. The disposable
extracted folder and logs remain under runtime for diagnosis; the test shuts its
helpers down. Existing Apex sessions and game operations are not used by the test.

Run the [source checks](../CONTRIBUTING.md#run-the-checks) before packaging.

The build was tested on this Windows 11 machine with Python absent from the
packaged app's PATH. It has not yet been tested on a separate clean Windows 10/11
VM, signed with a publisher certificate, or uploaded as a public release.

Verify a downloaded ZIP against the adjacent checksum with:

```powershell
Get-FileHash ./APEX-0.1.0-windows-x64.zip -Algorithm SHA256
```
