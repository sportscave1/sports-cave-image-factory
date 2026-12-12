# Install the narrowly scoped Edge bridge for this PC's existing unpacked Companion.
[CmdletBinding()]
param([switch]$TestOnly)
$ErrorActionPreference = 'Stop'
$framework = "$env:WINDIR\Microsoft.NET\Framework64\v4.0.30319"
$refs = @('UIAutomationClient','UIAutomationTypes','WindowsBase') | ForEach-Object { "/reference:$framework\WPF\$_.dll" }
$source = Join-Path $PSScriptRoot 'ProdigiSpark.cs'
if ($TestOnly) {
    $test = Join-Path $env:TEMP ("ProdigiSparkTest-" + [guid]::NewGuid() + ".exe")
    & "$framework\csc.exe" /nologo /main:SparkTest "/out:$test" @refs $source "$PSScriptRoot\..\tests\ProdigiSparkTest.cs"
    if ($LASTEXITCODE) { throw 'Spark test compilation failed.' }
    & $test
    if ($LASTEXITCODE) { throw 'Spark test failed.' }
    return
}
$id = 'cakljpcnjfimphkifglkhhilafmkpnmc'
if (!(Test-Path -LiteralPath "$env:LOCALAPPDATA\Microsoft\Edge\User Data\Default\Local Extension Settings\$id")) {
    throw 'This bridge is restricted to the paired Sports Cave Edge installation.'
}
$homeDir = Join-Path $env:LOCALAPPDATA 'SportsCave\Companion\ProdigiSpark'
New-Item -ItemType Directory -Path $homeDir -Force | Out-Null
$exe = Join-Path $homeDir 'ProdigiSpark.exe'
& "$framework\csc.exe" /nologo /target:exe "/out:$exe" @refs $source
if ($LASTEXITCODE) { throw 'Spark host compilation failed.' }
$name = 'au.com.sportscave.prodigi'
$manifest = Join-Path $homeDir "$name.json"
$hostConfig = @{name=$name;description='Sports Cave Prodigi verification via Spark';path=$exe;type='stdio';allowed_origins=@("chrome-extension://$id/")}
[IO.File]::WriteAllText($manifest, ($hostConfig | ConvertTo-Json), [Text.UTF8Encoding]::new($false))
$key = "HKCU:\Software\Microsoft\Edge\NativeMessagingHosts\$name"
New-Item -Path $key -Force | Out-Null
Set-Item -LiteralPath $key -Value $manifest
if ((Get-Item -LiteralPath $key).GetValue('') -ne $manifest) { throw 'Edge registration failed.' }
Write-Output 'Registered the Prodigi Spark host for the existing Sports Cave Companion.'
