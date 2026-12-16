# MYVOCAL Studio 설치 exe 만들기
# 저장소 맨 위의 build-exe.bat 을 더블클릭하면 이 파일이 실행됩니다.
# 파이썬 3.11(uv)·Node.js 22(휴대용)가 없으면 studio\.tools 에 받아서 쓰고, studio\build-windows.ps1 (CI 와 같은 빌드)을 돌립니다.
# 결과: studio\app\dist\MYVOCAL Studio Setup *.exe
param([switch]$SkipTests)
. (Join-Path $PSScriptRoot 'common.ps1')

$Studio = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$ToolsDir = Join-Path $Studio '.tools'
New-Item -ItemType Directory -Force -Path $ToolsDir | Out-Null
$env:UV_CACHE_DIR = Join-Path $ToolsDir 'cache\uv'
$env:UV_PYTHON_INSTALL_DIR = Join-Path $ToolsDir 'python'
$env:UV_PYTHON_PREFERENCE = 'only-managed'

$uv = Ensure-Uv $ToolsDir
Step '파이썬 3.11 준비'
$env:MYVOCAL_BUILD_PYTHON = Get-UvPython $uv '3.11'
Say "  $env:MYVOCAL_BUILD_PYTHON"
$nodeDir = Ensure-Node $ToolsDir
$env:Path = "$nodeDir;$env:Path"
Say "  Node.js: $(& (Join-Path $nodeDir 'node.exe') --version)"
if (-not (Get-Command ffmpeg -ErrorAction SilentlyContinue)) {
  # 엔진 테스트 중 뮤비 영상 시험에 ffmpeg 가 필요함
  $ff = Get-ChildItem -LiteralPath (Join-Path $ToolsDir 'ffmpeg') -Recurse -Filter ffmpeg.exe -ErrorAction SilentlyContinue | Select-Object -First 1
  if (-not $ff) {
    Step 'ffmpeg 준비 (엔진 테스트용)'
    $zip = Join-Path $ToolsDir 'ffmpeg.zip'
    Get-Download 'https://github.com/BtbN/FFmpeg-Builds/releases/download/latest/ffmpeg-master-latest-win64-gpl.zip' $zip
    Expand-Zip $zip (Join-Path $ToolsDir 'ffmpeg')
    Remove-Item $zip
    $ff = Get-ChildItem -LiteralPath (Join-Path $ToolsDir 'ffmpeg') -Recurse -Filter ffmpeg.exe | Select-Object -First 1
  }
  $env:Path = "$($ff.DirectoryName);$env:Path"
}

Step '빌드 (엔진 테스트 → 엔진 exe → 설치 exe)'
if ($SkipTests) { $env:MYVOCAL_SKIP_TESTS = '1' }
& (Join-Path $Studio 'build-windows.ps1')
if (-not $?) { Fail '빌드 실패' }
$out = Get-ChildItem (Join-Path $Studio 'app\dist\*.exe') | Sort-Object LastWriteTime -Descending | Select-Object -First 1
if (-not $out) { Fail '설치 exe 를 찾지 못했습니다' }
Write-Host ''
Say "만든 설치 파일: $($out.FullName)" 'Green'
if (-not $env:CI) { Start-Process explorer.exe -ArgumentList "/select,`"$($out.FullName)`"" }
