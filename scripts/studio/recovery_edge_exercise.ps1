param([Parameter(Mandatory)][ValidatePattern('^[a-f0-9]{32}$')][string]$Nonce)
# Exercise a disposable unpaired copy only. Never select a user's Edge window.
$ErrorActionPreference = 'Stop'
$edge = Join-Path ${env:ProgramFiles(x86)} 'Microsoft\Edge\Application\msedge.exe'
$root = Join-Path $env:LOCALAPPDATA "SportsCave\RecoveryFix\edge-tests\$Nonce"
$extension = Join-Path $root 'copy'
$profile = Join-Path $root 'profile'
if (!(Test-Path -LiteralPath "$extension\probe.html") -or (Test-Path -LiteralPath $profile)) {
    throw 'Expected a staged copy and unused profile'
}
$params = @('--no-first-run','--no-default-browser-check','--disable-sync',
    ('--user-data-dir="' + $profile + '"'), ('--load-extension="' + $extension + '"'))
$isolated = Start-Process -FilePath $edge -ArgumentList $params -WindowStyle Hidden -PassThru
try {
    for ($i=0; $i -lt 55 -and !$isolated.HasExited; $i++) {
        Start-Sleep -Milliseconds 500
        $isolated.Refresh()
        if ($isolated.MainWindowTitle.StartsWith("Recovery reloaded $Nonce ")) {
            Write-Output "reloaded $Nonce"
            exit 0
        }
    }
    throw 'No post-reload receipt from the unpaired Edge profile.'
} finally {
    if (!$isolated.HasExited) {
        $isolated.Refresh()
        [void]$isolated.CloseMainWindow()
    }
}
