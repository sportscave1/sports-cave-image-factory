# Installs only the separate per-user design host. Never changes the Edge extension.
[CmdletBinding()]
param([switch]$Register, [string]$Stage)
$ErrorActionPreference = 'Stop'
$repo = Split-Path $PSScriptRoot
$name = 'au.com.sportscave.protected_design'
$origin = 'chrome-extension://cakljpcnjfimphkifglkhhilafmkpnmc/'
$homePath = Join-Path $env:USERPROFILE 'AppData\Local\SportsCave\DesignSources'
$registry = "HKCU:\Software\Microsoft\Edge\NativeMessagingHosts\$name"
if ($Register) {
    if ($Stage -or (Test-Path $registry)) { throw 'Use a fresh, dedicated design registration.' }
    $Stage = Join-Path $homePath 'host-1.7.114'
} elseif (!$Stage) { throw 'Supply an empty staging path or use -Register.' }
if (Test-Path -LiteralPath $Stage) { throw 'Existing package preserved.' }
$python = (Get-Command python -CommandType Application | Select-Object -First 1).Source
& $python -E -B -c "import psd_tools, PIL, cryptography; assert psd_tools.__version__ == '1.26.1'"
if ($LASTEXITCODE) { throw 'Check local Python and psd-tools.' }
$Stage = (New-Item -ItemType Directory -Path $Stage).FullName
New-Item -ItemType Directory -Path "$Stage\scripts\photoshop" | Out-Null
foreach ($file in @('design_scene.py','scripts\photoshop\design_scene.jsx','scripts\photoshop\studio_background.png',
    'design_blocked_photo.py','scripts\photoshop\blocked_design.jsx',
    'design_layered_review.py','scripts\photoshop\layered_review.jsx',
    'auto_editions_psd_repair.py','design_protected_contract.py','design_protected_native.py','design_protected_photo.py',
    'design_protected_handoff.py','design_protected_source.py','product_upload_lifecycle.py','product_upload_intake.py',
    'product_upload_dropbox.py','psd_directory.py','scripts\photoshop_dispatch.py','scripts\design_processor.py',
    'scripts\photoshop\verify_design_original.jsx','scripts\photoshop\verify_review_badge.jsx')) {
    Copy-Item -LiteralPath (Join-Path $repo $file) -Destination (Join-Path $Stage $file)
}
# Reuse the reviewed Edge stdio launcher with the same explicit extension origin.
$code = (Get-Content "$PSScriptRoot\MockupStudio.cs" -Raw).Replace('mockup_host.py','design_protected_native.py').Replace('-I -B','-E -B')
if (!$code.Contains('design_protected_native.py') -or !$code.Contains($origin)) {throw 'Unexpected launcher source'}
Set-Content -LiteralPath "$Stage\launcher.cs" -Value $code -Encoding UTF8
Set-Content -LiteralPath "$Stage\python.txt" -Value $python -Encoding UTF8
$exe = Join-Path $Stage 'ProtectedDesign.exe'
& "$env:WINDIR\Microsoft.NET\Framework64\v4.0.30319\csc.exe" /nologo /target:exe "/out:$exe" "$Stage\launcher.cs"
if ($LASTEXITCODE) {throw 'Design host compilation failed'}
$manifest = Join-Path $Stage "$name.json"
@{name=$name; description='Protected Photoshop design handoff'; type='stdio'; path=$exe; allowed_origins=@($origin)} |
    ConvertTo-Json | Set-Content -LiteralPath $manifest -Encoding ascii
if ($Register) {
    if (Test-Path "$homePath\signing.key") { throw 'Existing signing key preserved.' }
    & $python -E -B -c "from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey; import sys; k=Ed25519PrivateKey.generate(); open(sys.argv[1],'xb').write(k.private_bytes_raw()); print('Verification key:',k.public_key().public_bytes_raw().hex())" "$homePath\signing.key"
    if ($LASTEXITCODE) {throw 'Key generation failed'}
    & $python -E -B -c "import subprocess,sys,struct,json; b=json.dumps(dict(action='ping')).encode(); r=subprocess.run(sys.argv[1:],input=struct.pack('<I',len(b))+b,capture_output=True,timeout=15,check=True);assert json.loads(r.stdout[4:])==dict(version='1.7.114',protocol='SC_PROTECTED_V1')" $exe $origin
    if ($LASTEXITCODE) {throw 'Design host check failed before registration'}
    New-Item -Path $registry -Value $manifest | Out-Null
    if ((Get-Item $registry).GetValue('') -ne $manifest) {throw 'Registration check failed'}
}
Write-Output $manifest
