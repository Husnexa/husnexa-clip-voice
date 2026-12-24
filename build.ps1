# Builds dist\Husnexa Clip Voice\ and dist\Husnexa-Clip-Voice-Windows.zip
# Run:  powershell -ExecutionPolicy Bypass -File build.ps1
$ErrorActionPreference = "Stop"
$here = $PSScriptRoot
$name = "Husnexa Clip Voice"
$venv = Join-Path $here "build\env"
$py = Join-Path $venv "Scripts\python.exe"

if (-not (Test-Path $py)) {
    python -m venv $venv
    if ($LASTEXITCODE) { throw "Could not create the build environment." }
}
& $py -m pip install -q --disable-pip-version-check pyinstaller==6.22.3
if ($LASTEXITCODE) { throw "Could not install PyInstaller." }

# The helper scripts run in the AI environment's own Python, so they are bundled as plain files.
$data = @()
foreach ($f in "icon.ico", "app_icon.png", "logo_small.png", "logo_small_dark.png", "separate_voice.py", "transcribe.py") {
    $data += "--add-data"
    $data += (Join-Path $here $f) + ";."
}
& $py -m PyInstaller --noconfirm --clean --windowed --onedir --log-level WARN --name $name `
    --icon (Join-Path $here "icon.ico") --distpath (Join-Path $here "dist") --workpath (Join-Path $here "build\work") `
    --specpath (Join-Path $here "build") @data (Join-Path $here "video_to_audio.py")
if ($LASTEXITCODE) { throw "PyInstaller failed." }

$app = Join-Path $here "dist\$name"
Copy-Item (Join-Path $here "LICENSE") (Join-Path $app "LICENSE.txt")
$zip = Join-Path $here "dist\Husnexa-Clip-Voice-Windows.zip"
Compress-Archive -Path $app -DestinationPath $zip -Force
Write-Host ("Ready: {0} ({1:N1} MB)" -f $zip, ((Get-Item $zip).Length / 1MB))
