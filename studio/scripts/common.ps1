# MYVOCAL 설치·실행 스크립트 공통 함수 (Windows PowerShell 5.1 / PowerShell 7)
# 이 파일은 UTF-8(BOM) 으로 저장해야 Windows PowerShell 5.1 에서 한글이 깨지지 않습니다.
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'   # Invoke-WebRequest 진행 막대가 내려받기를 아주 느리게 만듦
try { [Console]::OutputEncoding = [Text.Encoding]::UTF8 } catch { }
[Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12

function Say([string]$msg, [string]$color = 'Cyan') { Write-Host $msg -ForegroundColor $color }
function Step([string]$msg) { Write-Host ''; Write-Host "==== $msg ====" -ForegroundColor Yellow }
function Fail([string]$msg) { throw $msg }

function Invoke-Checked {
  # 외부 프로그램 실행, 실패하면 멈춤
  param([string]$Exe, [string[]]$Arguments, [string]$What, [string]$WorkDir = '')
  $old = Get-Location
  try {
    if ($WorkDir) { Set-Location $WorkDir }
    & $Exe @Arguments | Out-Host        # 출력은 화면으로 (함수 반환값에 섞이지 않게)
    if ($LASTEXITCODE -ne 0) { Fail "$What 실패 (종료 코드 $LASTEXITCODE)" }
  } finally { Set-Location $old }
}

function Get-Download {
  # 큰 파일 내려받기: 받는 중에는 .part, 다 받으면 이름 바꿈. 이미 있으면 건너뜀. curl.exe 가 있으면 이어받기·재시도.
  param([string]$Url, [string]$Dest)
  if (Test-Path -LiteralPath $Dest) { Say "  이미 받음: $(Split-Path $Dest -Leaf)" 'DarkGray'; return }
  New-Item -ItemType Directory -Force -Path (Split-Path $Dest) | Out-Null
  $part = "$Dest.part"
  Say "  내려받기: $Url"
  $curl = Get-Command curl.exe -ErrorAction SilentlyContinue
  if ($curl) {
    & $curl.Source -L --fail --retry 5 --retry-delay 3 --retry-all-errors -C - -o $part $Url
    if ($LASTEXITCODE -ne 0) {
      # 서버가 이어받기를 지원하지 않으면 처음부터
      Remove-Item -LiteralPath $part -ErrorAction SilentlyContinue
      & $curl.Source -L --fail --retry 5 --retry-delay 3 -o $part $Url
      if ($LASTEXITCODE -ne 0) { Fail "내려받기 실패: $Url" }
    }
  } else {
    Invoke-WebRequest -Uri $Url -OutFile $part -UseBasicParsing
  }
  Move-Item -LiteralPath $part -Destination $Dest -Force
}

function Expand-Zip {
  # .NET 으로 풀기 (Windows 기본 tar 는 한자 등 일부 파일 이름을 못 풀어서 씀). 같은 파일이 있으면 덮어씀
  param([string]$Zip, [string]$Dest)
  New-Item -ItemType Directory -Force -Path $Dest | Out-Null
  Add-Type -AssemblyName System.IO.Compression.FileSystem
  $base = [IO.Path]::GetFullPath($Dest).TrimEnd('\') + '\'
  $z = [IO.Compression.ZipFile]::OpenRead($Zip)
  try {
    foreach ($e in $z.Entries) {
      $target = [IO.Path]::GetFullPath((Join-Path $base $e.FullName))
      if (-not $target.StartsWith($base, [StringComparison]::OrdinalIgnoreCase)) { Fail "압축 안의 경로가 올바르지 않습니다: $($e.FullName)" }
      if ($e.FullName.EndsWith('/') -or $e.FullName.EndsWith('\')) {
        New-Item -ItemType Directory -Force -Path $target | Out-Null
        continue
      }
      New-Item -ItemType Directory -Force -Path (Split-Path $target) | Out-Null
      [IO.Compression.ZipFileExtensions]::ExtractToFile($e, $target, $true)
    }
  } finally { $z.Dispose() }
}

function Expand-GitHubZip {
  # GitHub 저장소 zip(최상위 폴더 하나)을 풀어서 $Dest 로 옮김
  param([string]$Zip, [string]$Dest)
  if (Test-Path -LiteralPath $Dest) { Remove-Item -LiteralPath $Dest -Recurse -Force }
  $tmp = "$Dest.unzip"
  if (Test-Path -LiteralPath $tmp) { Remove-Item -LiteralPath $tmp -Recurse -Force }
  Expand-Zip $Zip $tmp
  $inner = Get-ChildItem -LiteralPath $tmp -Directory | Select-Object -First 1
  if (-not $inner) { Fail "압축 안에 폴더가 없습니다: $Zip" }
  Move-Item -LiteralPath $inner.FullName -Destination $Dest
  Remove-Item -LiteralPath $tmp -Recurse -Force
}

function Ensure-Uv {
  # uv (파이썬·가상환경·패키지 설치 도구, astral-sh/uv) — $ToolsDir\uv\uv.exe
  param([string]$ToolsDir)
  $uv = Join-Path $ToolsDir 'uv\uv.exe'
  if (-not (Test-Path $uv)) {
    Step 'uv 준비 (파이썬 설치 도구)'
    $zip = Join-Path $ToolsDir 'uv-x86_64-pc-windows-msvc.zip'
    Get-Download 'https://github.com/astral-sh/uv/releases/latest/download/uv-x86_64-pc-windows-msvc.zip' $zip
    Expand-Zip $zip (Join-Path $ToolsDir 'uv')
    Remove-Item -LiteralPath $zip
  }
  return $uv
}

function Get-UvPython {
  # uv 가 관리하는 파이썬 (없으면 설치) 경로
  param([string]$Uv, [string]$Version)
  & $Uv python install $Version | Out-Host
  if ($LASTEXITCODE -ne 0) { Fail "파이썬 $Version 설치 실패" }
  $py = (& $Uv python find $Version | Select-Object -Last 1)
  if ($LASTEXITCODE -ne 0 -or -not $py -or -not (Test-Path $py)) { Fail "파이썬 $Version 을 찾지 못했습니다" }
  return $py.Trim()
}

function Ensure-Node {
  # Node.js 22 (LTS) 휴대용 — $ToolsDir\node. 시스템에 node 22 이상이 있으면 그것을 씀
  param([string]$ToolsDir)
  $sys = Get-Command node.exe -ErrorAction SilentlyContinue
  if ($sys) {
    $v = (& $sys.Source --version) -replace '^v', ''
    if ([int]($v.Split('.')[0]) -ge 22) { return (Split-Path $sys.Source) }
  }
  $dir = Join-Path $ToolsDir 'node'
  if (-not (Test-Path (Join-Path $dir 'node.exe'))) {
    Step 'Node.js 22 준비 (휴대용)'
    $base = 'https://nodejs.org/dist/latest-v22.x'
    $sums = Join-Path $ToolsDir 'node-SHASUMS256.txt'
    if (Test-Path $sums) { Remove-Item $sums }
    Get-Download "$base/SHASUMS256.txt" $sums
    $line = Get-Content $sums | Where-Object { $_ -match '\snode-v22\.\d+\.\d+-win-x64\.zip$' } | Select-Object -First 1
    if (-not $line) { Fail 'Node.js 파일 목록에서 win-x64.zip 을 찾지 못했습니다' }
    $hash, $name = $line -split '\s+'
    $zip = Join-Path $ToolsDir $name
    Get-Download "$base/$name" $zip
    if ((Get-FileHash $zip -Algorithm SHA256).Hash.ToLower() -ne $hash.ToLower()) {
      Remove-Item $zip; Fail 'Node.js 파일 검사값(SHA256)이 맞지 않습니다. 다시 실행하세요'
    }
    Expand-GitHubZip $zip $dir
    Remove-Item $zip
  }
  return $dir
}

function Get-FreeGB([string]$Path) {
  $q = [IO.Path]::GetPathRoot([IO.Path]::GetFullPath($Path))
  $d = New-Object IO.DriveInfo($q)
  return [math]::Round($d.AvailableFreeSpace / 1GB, 1)
}
