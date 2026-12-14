# Builds dist\bookscan-<version>.zip (portable, no installer) and the update packages (see updater.py).
# Requires Python 3.10 (64-bit). Creates .venv-build next to this script on first run.
#
#   powershell -ExecutionPolicy Bypass -File build_release.ps1                      # build only
#   powershell -ExecutionPolicy Bypass -File build_release.ps1 -Publish -Change fix # build + GitHub release (draft -> publish)
#   -NoUpdate      build without the update check (development build)
#   -UpdateUrl     where the app checks for version.json (default: latest GitHub release)
#   -Change        fix | behavior | feature  (the one-line note shown to users)
#   -NotesFile     release notes (markdown) for -Publish
# Old releases must not be deleted: a new version.json may point to an older release's runtime package.
param(
    [string]$Version = (Get-Date -Format 'yyyy.MM.dd'),
    [string]$Repo = 'rere1123rgb/bookscan',
    [string]$UpdateUrl = '',
    [switch]$NoUpdate,
    [ValidateSet('fix', 'behavior', 'feature')][string]$Change = 'fix',
    [string]$NotesFile = '',
    [switch]$Publish
)
$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
Add-Type -AssemblyName System.IO.Compression
Add-Type -AssemblyName System.IO.Compression.FileSystem
if (-not $UpdateUrl) { $UpdateUrl = "https://github.com/$Repo/releases/latest/download/version.json" }
$notes = @{ fix = '버그를 수정했습니다'; behavior = '비정상 동작을 수정했습니다'; feature = '새로운 기능을 추가했습니다' }

$venv = Join-Path $PSScriptRoot '.venv-build'
$py = Join-Path $venv 'Scripts\python.exe'
if (-not (Test-Path $py)) {
    py -3.10 -m venv $venv
    & $py -m pip install --upgrade pip
    & $py -m pip install -r requirements.txt pyinstaller
    & $py -m pip install --no-deps 'rapidocr_onnxruntime==1.4.4'
}
# An existing build venv may predate a new requirement (e.g. certifi): install whatever is missing
& $py -m pip install -q --disable-pip-version-check -r requirements.txt
if ($LASTEXITCODE) { throw 'pip install failed' }

# Build stamp (yyyyMMddHHmm) = update version number. build_info.py is not in the repository.
$stamp = [long](Get-Date -Format 'yyyyMMddHHmm')
$infoUrl = if ($NoUpdate) { '' } else { $UpdateUrl }
[IO.File]::WriteAllText((Join-Path $PSScriptRoot 'build_info.py'),
    "BUILD = $stamp`nUPDATE_URL = '$infoUrl'`n", (New-Object Text.UTF8Encoding $false))

try {
    & $py -m PyInstaller --noconfirm --clean --windowed --name bookscan `
        --add-data 'models;models' `
        --collect-data rapidocr_onnxruntime `
        --collect-data certifi `
        --collect-submodules winrt `
        --hidden-import build_info `
        --exclude-module tkinter --exclude-module sympy --exclude-module matplotlib `
        app.py
    if ($LASTEXITCODE) { throw 'PyInstaller failed' }
} finally {
    Remove-Item (Join-Path $PSScriptRoot 'build_info.py') -ErrorAction SilentlyContinue   # 소스 실행에 남지 않게
}
# Not used by the app: OpenCV's video I/O (ffmpeg) and Qt's software OpenGL fallback
Get-ChildItem dist\bookscan\_internal -Recurse -Include 'opencv_videoio_ffmpeg*.dll', 'opengl32sw.dll' | Remove-Item
Remove-Item -Recurse -Force dist\bookscan\_internal\pythonwin -ErrorAction SilentlyContinue
# VC++ runtime next to everything that needs it: onnxruntime/pyclipper load in analysis processes that never import
# PySide6, so a PC without the VC++ redistributable would otherwise fail to load them
Copy-Item dist\bookscan\_internal\PySide6\msvcp140*.dll dist\bookscan\_internal\
Copy-Item README.md, THIRD_PARTY_NOTICES.md, '바로가기 만들기.bat' dist\bookscan\
# The update check needs the certifi CA bundle on PCs whose Windows root store is not filled yet
if (-not (Test-Path dist\bookscan\_internal\certifi\cacert.pem)) { throw 'certifi\cacert.pem missing from the build' }

# runtime id after all post-processing, with the same rule the app uses (updater.runtime_id_of)
$rt = & $py -c "import sys; sys.path.insert(0, '.'); import updater; i, n = updater.runtime_id_of(r'dist\bookscan\_internal'); print(i, n)"
if ($LASTEXITCODE) { throw 'runtime id failed' }
$runtimeId, $runtimeFiles = $rt.Trim().Split(' ')
[IO.File]::WriteAllText((Join-Path $PSScriptRoot 'dist\bookscan\runtime.id'), $runtimeId, (New-Object Text.ASCIIEncoding))
$stamp | Set-Content -Encoding Ascii dist\build-stamp.txt

# Full zip for people (unchanged layout: bookscan\...)
$zip = "dist\bookscan-$Version.zip"
if (Test-Path $zip) { Remove-Item $zip }
Compress-Archive -Path dist\bookscan -DestinationPath $zip -CompressionLevel Optimal

# Update packages (flat, relative to the install folder)
$src = Join-Path $PSScriptRoot 'dist\bookscan'
$upd = Join-Path $PSScriptRoot 'dist\update'
if (Test-Path $upd) { Remove-Item $upd -Recurse -Force }
New-Item -ItemType Directory -Force $upd | Out-Null
function New-Zip([string]$Path, [string[]]$Rel) {
    $z = [IO.Compression.ZipFile]::Open($Path, 'Create', [Text.Encoding]::UTF8)
    try {
        foreach ($r in $Rel) {
            [void][IO.Compression.ZipFileExtensions]::CreateEntryFromFile($z, (Join-Path $src $r), $r.Replace('\', '/'), 'Optimal')
        }
    } finally { $z.Dispose() }
}
$appRel = @('bookscan.exe', 'README.md', 'THIRD_PARTY_NOTICES.md', '바로가기 만들기.bat', '_internal\base_library.zip')
$intl = Join-Path $src '_internal'
$rtRel = @(Get-ChildItem -LiteralPath $intl -Recurse -File | ForEach-Object { '_internal\' + $_.FullName.Substring($intl.Length + 1) } |
    Where-Object { $_ -ne '_internal\base_library.zip' })
if ($rtRel.Count -ne [int]$runtimeFiles) { throw "runtime file count mismatch $($rtRel.Count) / $runtimeFiles" }
$extra = @(Get-ChildItem -LiteralPath $src -File | Where-Object { $appRel -notcontains $_.Name -and $_.Name -ne 'runtime.id' })
if ($extra) { throw ('files not in any update package: ' + ($extra.Name -join ', ')) }
$appZip = Join-Path $upd 'bookscan-app.zip'
$rtZip = Join-Path $upd 'bookscan-runtime.zip'
New-Zip $appZip $appRel
New-Zip $rtZip $rtRel

function Sha([string]$f) { (Get-FileHash -LiteralPath $f -Algorithm SHA256).Hash.ToLower() }
$tag = "v$Version"
$base = "https://github.com/$Repo/releases/download/$tag"
$rtEntry = [ordered]@{ url = "$base/bookscan-runtime.zip"; size = (Get-Item $rtZip).Length; sha256 = (Sha $rtZip); id = $runtimeId; files = [int]$runtimeFiles }
$rtSame = $false
if ($Publish) {
    # Previous version.json: the most recent published release other than this tag. If its runtime is the same, reuse it.
    try {
        $prevTag = gh release list --repo $Repo --exclude-drafts --json tagName --jq '.[].tagName' | Where-Object { $_ -and $_ -ne $tag } | Select-Object -First 1
        if ($prevTag) {
            $prev = Invoke-RestMethod -UseBasicParsing "https://github.com/$Repo/releases/download/$prevTag/version.json"
            if ($prev.runtime -and $prev.runtime.id -eq $runtimeId -and $prev.runtime.url -and $prev.runtime.sha256) {
                $rtEntry = [ordered]@{ url = $prev.runtime.url; size = [long]$prev.runtime.size; sha256 = $prev.runtime.sha256; id = $runtimeId; files = [int]$runtimeFiles }
                $rtSame = $true
                Write-Output "  runtime unchanged since $prevTag - reusing its package"
            }
        }
    } catch { Write-Output "  no previous version.json ($($_.Exception.Message)) - uploading runtime" }
}
$manifest = [ordered]@{
    version = $stamp
    date    = '{0}.{1}.{2}' -f "$stamp".Substring(0, 4), "$stamp".Substring(4, 2), "$stamp".Substring(6, 2)
    note    = $notes[$Change]
    app     = [ordered]@{ url = "$base/bookscan-app.zip"; size = (Get-Item $appZip).Length; sha256 = (Sha $appZip) }
    runtime = $rtEntry
}
$json = Join-Path $upd 'version.json'
[IO.File]::WriteAllText($json, (ConvertTo-Json $manifest -Depth 4), (New-Object Text.UTF8Encoding $false))

Get-Item $zip, $appZip, $rtZip | Select-Object Name, @{n = 'MB'; e = { [math]::Round($_.Length / 1MB, 1) } }
Write-Output "build $stamp  update check: $(if ($infoUrl) { $infoUrl } else { 'off' })  runtime id $($runtimeId.Substring(0, 12)) ($runtimeFiles files)"

if (-not $Publish) { return }
if ($NoUpdate) { throw 'refusing to publish a build without the update check' }
# Draft first: assets are uploaded before the release becomes 'latest', so nobody sees a release without version.json.
$title = "$Version (베타)"
$args1 = @('release', 'create', $tag, $zip, '--repo', $Repo, '--draft', '--title', $title, '--target', 'main')
if ($NotesFile) { $args1 += @('--notes-file', $NotesFile) } else { $args1 += @('--notes', $notes[$Change]) }
gh @args1
if ($LASTEXITCODE) { throw 'gh release create failed' }
$up = @($appZip); if (-not $rtSame) { $up += $rtZip }
gh release upload $tag @up --repo $Repo --clobber
if ($LASTEXITCODE) { throw 'zip upload failed' }
gh release upload $tag $json --repo $Repo --clobber
if ($LASTEXITCODE) { throw 'version.json upload failed' }
gh release edit $tag --repo $Repo --draft=false --latest
if ($LASTEXITCODE) { throw 'publish failed' }
Write-Output "published $tag"
