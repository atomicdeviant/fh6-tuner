# APEX Invite Beta tester guide

APEX is a portable Windows 11 x64 companion for Forza Horizon 6. Drive reads the game's optional Data Out feed. The manual tune sheet and Studio work with FH6 closed. This beta keeps game controls in the player's hands.

## Start APEX

1. If you have the SHA-256 sidecar, compare its hash with the output of `Get-FileHash -Algorithm SHA256 -LiteralPath '.\APEX-Invite-Beta-0.2.0-windows-x64.zip'` in PowerShell.
2. Right-click the ZIP and choose **Extract All**. Open the extracted **APEX** folder and double-click **Apex.exe**. Keep **_internal** beside it. APEX opens Chrome, Edge, or your default browser. A separate Python install and administrator rights are unnecessary.
3. The executable is unsigned. If Windows displays a publisher or reputation prompt, verify the source and checksum and follow your organization's Windows policy.

## Connect FH6

1. On the same PC, open **Settings → HUD and Gameplay** in FH6. Set **Data Out** to **On**.
2. Set **Data Out IP Address** and **Data Out IP Port** to the values in Drive's **Connection setup**. The defaults are **127.0.0.1** and **5301**. If FH6 was set to **5300**, update it to match.
3. Leave menus and drive for a few seconds. Drive shows **Connected to FH6** with your car when fresh data arrives. **Waiting for FH6** means the first packet is pending. **FH6 signal stale** means updates stopped. **Demo preview** shows sample instruments and leaves the live connection unverified.

Connection setup opens on the first visit and can be reopened from Drive after you close it. If APEX reports a busy UDP port, close the other receiver or quit APEX and start it with `.\Apex.exe --udp-port 5302` from the extracted folder. Enter that same port in FH6. If the local web port is busy, APEX opens a free web port automatically. Always reopen through **Apex.exe** so the launcher can find it.

## Make a manual Road sheet

1. In Drive, open **Manual tune sheet**. Enter your car, build label, weight, weight balance, drivetrain, tire details, redline, and gear count. Use your current build in FH6 as the reference.
2. Check only adjustments you can access in **Custom Tuning**. Optional spring and aero limits use **lb/in** and **lb**. Enter both bounds or leave the pair blank. Review the form and confirm the build details.
3. With **Road grip** selected, choose **Generate tune sheet**. Review the recommendations by FH6 page, the units, and the locked or unconfirmed controls and assumptions. **Save build** keeps the inputs for reuse. Select a saved build and confirm it again before generating.
4. Use **Copy** or **Download text**. Record your current FH6 values before making changes. Enter values by hand using the nearest available in-game step. These values are starting points for a test drive.

## Work in Studio

Open **Studio** to create artwork, edit layers, upload artwork, save projects and export JSON. Project files are local. The **Export JSON** action exports geometry for the current artwork. **Download project** saves an editable project file. Live Studio import and automated game capture or input are disabled in this edition.

## Quit, update, or report a problem

- Choose **Quit APEX** in Drive's dashboard menu to stop the local helper. Closing the browser window leaves the helper running.
- Profiles, text exports, Studio projects and launcher logs live in `%LOCALAPPDATA%\APEX Invite Beta`. To update, quit APEX and extract the next ZIP into a new folder. User data lives outside the app folder. Browser setup dismissal is specific to the browser profile and local web address.
- When reporting a problem, include the beta version, Windows version, what you tried, and the visible status. For a telemetry problem, include the displayed UDP port and whether the state was waiting, stale, or error. Review screenshots and logs for personal information before sharing them.
