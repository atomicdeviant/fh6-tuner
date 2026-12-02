# Connect APEX shortcuts and its offline recovery button to the quiet launcher.
$ErrorActionPreference = 'Stop'
$apexRoot = Split-Path -Parent $PSScriptRoot
$apexLauncher = Join-Path $apexRoot 'tuning_companion/launcher.py'
$apexFolder = Join-Path $apexRoot 'runtime/tuning-companion/launcher'
$apexDesktop = [Environment]::GetFolderPath('Desktop')
$apexShortcutPath = Join-Path $apexDesktop 'APEX.lnk'
$apexBackup = Join-Path $apexFolder 'original-APEX.lnk'
if (-not (Test-Path -LiteralPath $apexLauncher)) { throw 'APEX launcher.py is missing.' }

# A venv can exist while its base interpreter has moved, so test it before use.
$apexPython = $null
$apexCandidates = @(@{Exe=(Join-Path $apexRoot '.venv/Scripts/python.exe');Prefix=@()},
    @{Exe='py';Prefix=@('-3')}, @{Exe='python';Prefix=@()})
foreach ($apexCandidate in $apexCandidates) {
    if (-not (Get-Command $apexCandidate.Exe -ErrorAction SilentlyContinue)) { continue }
    $apexProbeArgs = @($apexCandidate.Prefix) + @('-c', 'import sys; print(sys.executable); sys.exit(sys.version_info < (3,10))')
    # Native stderr (including a broken venv) must not prevent trying the next interpreter.
    $apexOldPreference = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    $apexProbe = & $apexCandidate.Exe @apexProbeArgs 2>$null
    $apexExit = $LASTEXITCODE
    $ErrorActionPreference = $apexOldPreference
    if ($apexExit -eq 0 -and $apexProbe) {
        $apexWindowless = Join-Path (Split-Path -Parent ([string]($apexProbe | Select-Object -Last 1))) 'pythonw.exe'
        if (Test-Path -LiteralPath $apexWindowless) { $apexPython=$apexWindowless; break }
    }
}
if (-not $apexPython) { throw 'A working Python 3.10 or newer installation with pythonw.exe is required.' }
if (-not (Test-Path -LiteralPath $apexShortcutPath)) {
    throw 'Install APEX in Chrome and create its desktop shortcut first.'
}

$apexShell = New-Object -ComObject WScript.Shell
$apexLink = $apexShell.CreateShortcut($apexShortcutPath)
$apexSource = $apexLink
if ([IO.Path]::GetFileName($apexLink.TargetPath) -eq 'pythonw.exe' -and $apexLink.Arguments -eq ('"' + $apexLauncher + '"')) {
    if (-not (Test-Path -LiteralPath $apexBackup)) { throw 'Original APEX shortcut backup is missing.' }
    $apexSource = $apexShell.CreateShortcut($apexBackup)
} elseif ([IO.Path]::GetFileName($apexLink.TargetPath) -notin @('chrome_proxy.exe','chrome.exe')) {
    throw 'The desktop APEX shortcut points to another application. It was left unchanged.'
}
$apexAppMatch = [regex]::Match($apexSource.Arguments, '(?:^|\s)--app-id=([a-p]{32})(?:\s|$)')
$apexProfileMatch = [regex]::Match($apexSource.Arguments, '(?:^|\s)--profile-directory=(?:"([^"]+)"|(\S+))')
if (-not $apexAppMatch.Success -or -not $apexProfileMatch.Success) {
    throw 'The APEX Chrome app ID or profile could not be read. The shortcut was left unchanged.'
}
$apexProfile = if ($apexProfileMatch.Groups[1].Success) { $apexProfileMatch.Groups[1].Value } else { $apexProfileMatch.Groups[2].Value }
if (-not (Test-Path -LiteralPath $apexSource.TargetPath)) { throw 'Chrome is missing. Repair Chrome first.' }

New-Item -ItemType Directory -Path $apexFolder -Force | Out-Null
if (-not (Test-Path -LiteralPath $apexBackup)) { Copy-Item -LiteralPath $apexShortcutPath -Destination $apexBackup }
$apexConfig = @{executable=$apexSource.TargetPath; app_id=$apexAppMatch.Groups[1].Value; profile=$apexProfile}
[IO.File]::WriteAllText((Join-Path $apexFolder 'pwa.json'), ($apexConfig | ConvertTo-Json), (New-Object Text.UTF8Encoding($false)))
$apexIcon = $apexSource.IconLocation
$apexProtocol = 'HKCU:\Software\Classes\apex-companion'
$apexCommandKey = Join-Path $apexProtocol 'shell\open\command'
if (Test-Path -LiteralPath $apexProtocol) {
    $apexExistingCommand = if (Test-Path -LiteralPath $apexCommandKey) { (Get-Item -LiteralPath $apexCommandKey).GetValue('') } else { '' }
    if ($apexExistingCommand -notlike '*tuning_companion*launcher.py*--helper-only*') {
        throw 'The apex-companion URL scheme belongs to another application. It was left unchanged.'
    }
}

# Only shortcuts for this exact app/profile, or this launcher, are updated.
$apexTargets = @($apexShortcutPath)
$apexShortcutFolders = @((Join-Path $env:APPDATA 'Microsoft\Windows\Start Menu\Programs'),
    (Join-Path $env:APPDATA 'Microsoft\Internet Explorer\Quick Launch\User Pinned\TaskBar'))
foreach ($apexShortcutFolder in $apexShortcutFolders) {
    $apexTargets += @(Get-ChildItem -LiteralPath $apexShortcutFolder -Filter '*.lnk' -Recurse -ErrorAction SilentlyContinue | ForEach-Object {
        $apexCandidateLink = $apexShell.CreateShortcut($_.FullName)
        $apexCandidateApp = [regex]::Match($apexCandidateLink.Arguments, '(?:^|\s)--app-id=([a-p]{32})(?:\s|$)')
        $apexCandidateProfile = [regex]::Match($apexCandidateLink.Arguments, '(?:^|\s)--profile-directory=(?:"([^"]+)"|(\S+))')
        $apexCandidateProfileName = if ($apexCandidateProfile.Groups[1].Success) { $apexCandidateProfile.Groups[1].Value } else { $apexCandidateProfile.Groups[2].Value }
        if (($apexCandidateLink.Arguments -eq ('"' + $apexLauncher + '"')) -or
            ([IO.Path]::GetFileName($apexCandidateLink.TargetPath) -in @('chrome_proxy.exe','chrome.exe') -and
             $apexCandidateApp.Success -and $apexCandidateApp.Groups[1].Value -eq $apexAppMatch.Groups[1].Value -and
             $apexCandidateProfileName -eq $apexProfile)) { $_.FullName }
    })
}
foreach ($apexTarget in ($apexTargets | Select-Object -Unique)) {
    $apexSha = [Security.Cryptography.SHA256]::Create()
    try { $apexTargetId = ([BitConverter]::ToString($apexSha.ComputeHash([Text.Encoding]::UTF8.GetBytes($apexTarget)))).Replace('-','').Substring(0,16) }
    finally { $apexSha.Dispose() }
    $apexTargetBackup = if ($apexTarget -eq $apexShortcutPath) { $apexBackup } else { Join-Path $apexFolder "shortcut-$apexTargetId.lnk" }
    if (-not (Test-Path -LiteralPath $apexTargetBackup)) {
        Copy-Item -LiteralPath $apexTarget -Destination $apexTargetBackup
        [IO.File]::WriteAllText((Join-Path $apexFolder "shortcut-$apexTargetId.txt"), $apexTarget)
    }
    $apexTargetLink = $apexShell.CreateShortcut($apexTarget)
    $apexTargetLink.TargetPath = $apexPython
    $apexTargetLink.Arguments = '"' + $apexLauncher + '"'
    $apexTargetLink.WorkingDirectory = $apexRoot
    $apexTargetLink.IconLocation = $apexIcon
    $apexTargetLink.Description = 'Start the APEX helper and open the installed APEX app'
    $apexTargetLink.Save()
}

# No service, auto-login task, browser extension, or elevated helper is needed.
New-Item -Path $apexCommandKey -Force | Out-Null
Set-Item -LiteralPath $apexProtocol -Value 'URL:APEX local companion'
New-ItemProperty -LiteralPath $apexProtocol -Name 'URL Protocol' -Value '' -PropertyType String -Force | Out-Null
$apexProtocolCommand = '"' + $apexPython + '" "' + $apexLauncher + '" --helper-only --uri "%1"'
Set-Item -LiteralPath $apexCommandKey -Value $apexProtocolCommand
New-Item -Path (Join-Path $apexProtocol 'DefaultIcon') -Force | Out-Null
Set-Item -LiteralPath (Join-Path $apexProtocol 'DefaultIcon') -Value $apexIcon
Write-Output "APEX shortcuts and offline Start APEX are ready. Original shortcuts are saved in $apexFolder"
