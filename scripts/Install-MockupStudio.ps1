# Only a per-user native host. No daemon, public port or Dropbox token.
[CmdletBinding()]
param([string]$VendorSource, [switch]$TestOnly)
$ErrorActionPreference = 'Stop'
$id = 'cakljpcnjfimphkifglkhhilafmkpnmc'
$origin = "chrome-extension://$id/"
$name = 'au.com.sportscave.mockup_studio'
$python = (& python -c "import sys;print(sys.executable)").Trim()
if ($TestOnly) {
    $root = Join-Path $env:TEMP ('MockupStudio-' + [guid]::NewGuid())
} else {
    if (!(Test-Path -LiteralPath "$env:LOCALAPPDATA\Microsoft\Edge\User Data\Default\Local Extension Settings\$id")) {
        throw 'Expected the paired Sports Cave Companion.'
    }
    $root = Join-Path $env:LOCALAPPDATA 'SportsCave\Companion\MockupStudio'
}
New-Item -ItemType Directory -Path "$root\photoshop" -Force | Out-Null
foreach ($file in 'mockup_host.py','ad_frame.py','empty_frame_geometry.py','product_room_host.py','review_product_room.py','mockup_corners.py','photoshop_dispatch.py','photoshop\mockup_studio.jsx') {
    Copy-Item -LiteralPath (Join-Path $PSScriptRoot $file) -Destination (Join-Path $root $file)
}
if ($VendorSource) {
    New-Item -ItemType Directory -Path "$root\vendor" -Force | Out-Null
    Get-ChildItem -LiteralPath $VendorSource | Copy-Item -Destination "$root\vendor" -Recurse -Force
} else {
    & $python -m pip install --only-binary=:all: --target "$root\vendor" --upgrade opencv-python-headless==5.1.0.95 numpy==2.5.5 pillow==13.0.0 requests==2.34.2
    if ($LASTEXITCODE) { throw 'Python dependency setup failed.' }
}
[IO.File]::WriteAllText("$root\python.txt", $python)
$exe = Join-Path $root 'MockupStudio.exe'
& "$env:WINDIR\Microsoft.NET\Framework64\v4.0.30319\csc.exe" /nologo /target:exe "/out:$exe" "$PSScriptRoot\MockupStudio.cs"
if ($LASTEXITCODE) { throw 'Studio host compilation failed.' }
@'
import json,subprocess,struct,sys,threading
p=subprocess.Popen(sys.argv[1:],stdin=subprocess.PIPE,stdout=subprocess.PIPE,creationflags=subprocess.CREATE_NO_WINDOW)
data=b'{"ping":true}'
timer=threading.Timer(20,p.kill)
timer.start()
try:
    p.stdin.write(struct.pack('<I',len(data))+data)
    p.stdin.flush()
    response=p.stdout.read(4)
    assert response and json.loads(p.stdout.read(struct.unpack('<I',response)[0]))=={'type':'ready','version':1}
    p.stdin.close()
    assert p.wait(timeout=20)==0
finally:
    timer.cancel()
    if p.poll() is None: p.kill()
'@ | & $python - $exe $origin
if ($LASTEXITCODE) { throw 'Studio handshake failed.' }
Write-Output "Verified Photoshop host at $exe"
if ($TestOnly) { return }
$manifest = Join-Path $root "$name.json"
$config = @{name=$name;description='Mockup Studio Photoshop host';path=$exe;type='stdio';allowed_origins=@($origin)}
[IO.File]::WriteAllText($manifest, ($config | ConvertTo-Json), [Text.UTF8Encoding]::new($false))
$key = "HKCU:\Software\Microsoft\Edge\NativeMessagingHosts\$name"
New-Item -Path $key -Force | Out-Null
Set-Item -LiteralPath $key -Value $manifest
if ((Get-Item -LiteralPath $key).GetValue('') -ne $manifest) { throw 'Host registration failed.' }
Write-Output 'Mockup Studio is registered for the paired Edge Companion.'
