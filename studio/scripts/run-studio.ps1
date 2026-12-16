# MYVOCAL Studio 를 저장소 소스에서 바로 실행 (설치 없이)
# 저장소 맨 위의 run-studio.bat 을 더블클릭하면 이 파일이 실행됩니다.
# 처음 한 번: 파이썬 3.11(uv)·Node.js 22(휴대용)를 studio\.tools 에 받고, 엔진 가상환경·앱 패키지를 설치합니다.
# 그다음부터는 바뀐 것만 확인하고 바로 켭니다.
param([switch]$NoLaunch)
. (Join-Path $PSScriptRoot 'common.ps1')

$Studio = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$ToolsDir = Join-Path $Studio '.tools'
New-Item -ItemType Directory -Force -Path $ToolsDir | Out-Null
$env:UV_CACHE_DIR = Join-Path $ToolsDir 'cache\uv'
$env:UV_PYTHON_INSTALL_DIR = Join-Path $ToolsDir 'python'
$env:UV_PYTHON_PREFERENCE = 'only-managed'

$uv = Ensure-Uv $ToolsDir

Step '엔진 (파이썬 3.11 가상환경)'
$venv = Join-Path $Studio 'engine\.venv'
Invoke-Checked $uv @('venv', '--allow-existing', '--python', '3.11', $venv) '엔진 가상환경 만들기'
$py = Join-Path $venv 'Scripts\python.exe'
Invoke-Checked $uv @('pip', 'install', '--python', $py, '-r', (Join-Path $Studio 'engine\requirements.txt')) '엔진 패키지 설치'

Step '앱 (Node.js · Electron)'
$nodeDir = Ensure-Node $ToolsDir
$env:Path = "$nodeDir;$env:Path"
$app = Join-Path $Studio 'app'
$lock = Join-Path $app 'package-lock.json'
$stamp = Join-Path $app 'node_modules\.myvocal-lock.sha256'
$want = (Get-FileHash $lock -Algorithm SHA256).Hash
$have = if (Test-Path $stamp) { (Get-Content $stamp -Raw).Trim() } else { '' }
$electron = Join-Path $app 'node_modules\electron\dist\electron.exe'
if ($have -ne $want -or -not (Test-Path $electron)) {
  Invoke-Checked (Join-Path $nodeDir 'npm.cmd') @('ci', '--no-audit', '--no-fund') '앱 패키지 설치 (npm ci)' $app
  Set-Content -LiteralPath $stamp -Value $want -Encoding ASCII
} else {
  Say '  앱 패키지: 바뀐 것 없음' 'DarkGray'
}
if (-not (Test-Path $electron)) {
  # Electron 45 패키지는 설치 때 본체를 자동으로 받지 않음 -> install.js 로 받음
  Invoke-Checked (Join-Path $nodeDir 'node.exe') @('install.js') 'Electron 본체 받기' (Join-Path $app 'node_modules\electron')
}
if (-not (Test-Path $electron)) { Fail "Electron 실행 파일이 없습니다: $electron" }

if ($NoLaunch) { Say '준비 완료 (실행은 하지 않음)' 'Green'; exit 0 }

Step 'MYVOCAL Studio 켜기'
$env:MYVOCAL_PYTHON = $py
$p = Start-Process -FilePath $electron -ArgumentList "`"$app`"" -PassThru
Start-Sleep -Seconds 4
if ($p.HasExited) { Fail "앱이 바로 꺼졌습니다 (종료 코드 $($p.ExitCode))" }
Say '켜졌습니다. 이 창은 닫아도 됩니다.' 'Green'
