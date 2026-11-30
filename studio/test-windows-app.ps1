# MYVOCAL Studio Windows 앱 시험: 설치 파일로 설치 → 앱 실행·조작(가짜 AI 도구) → 다시 실행 → 제거
# 사용 (저장소 루트에서): powershell -File .\studio\test-windows-app.ps1 -Installer <설치 파일 .exe> -Out <결과 폴더>
# 필요: python (numpy scipy soundfile pyyaml onnx onnxruntime), node 22
param(
  [Parameter(Mandatory = $true)][string]$Installer,
  [Parameter(Mandatory = $true)][string]$Out
)
$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
New-Item -ItemType Directory -Force -Path $Out | Out-Null
$Out = (Resolve-Path $Out).Path

Write-Host "[1/5] 조용히 설치: $Installer"
$p = Start-Process -FilePath $Installer -ArgumentList '/S' -Wait -PassThru
if ($p.ExitCode -ne 0) { throw "설치 실패 (종료 코드 $($p.ExitCode))" }
$exe = Get-ChildItem "$env:LOCALAPPDATA\Programs" -Recurse -Filter 'MYVOCAL Studio.exe' -ErrorAction SilentlyContinue | Select-Object -First 1
if (-not $exe) { throw '설치된 MYVOCAL Studio.exe 를 찾지 못했습니다' }
$installDir = $exe.DirectoryName
Write-Host "설치 위치: $installDir"
$engineExe = Join-Path $installDir 'resources\engine-bin\myvocal-engine.exe'
if (-not (Test-Path $engineExe)) { throw "설치본에 엔진 실행 파일이 없습니다: $engineExe" }
$uninstaller = Get-ChildItem $installDir -Filter 'Uninstall*.exe' | Select-Object -First 1
if (-not $uninstaller) { throw '제거 프로그램이 없습니다' }
$running = Get-Process -Name 'MYVOCAL Studio' -ErrorAction SilentlyContinue
if ($running) { throw '조용한 설치 뒤에 앱이 저절로 실행되었습니다' }

Write-Host '[2/5] 가짜 AI 도구·샘플 만들기'
$fakes = Join-Path $env:RUNNER_TEMP 'myvocal-fakes'
python "$root\app\test\make_fakes.py" --out $fakes
if ($LASTEXITCODE -ne 0) { throw '가짜 도구 만들기 실패' }

Write-Host '[3/5] 시험 도구 설치 (playwright-core)'
Set-Location "$root\app"
$env:ELECTRON_SKIP_BINARY_DOWNLOAD = '1'
npm ci
if ($LASTEXITCODE -ne 0) { throw 'npm ci 실패' }

Write-Host '[4/5] 설치된 앱 실행·조작 시험'
node test\e2e.js --exe $exe.FullName --fakes (Join-Path $fakes 'fakes.json') --out $Out
$e2e = $LASTEXITCODE
Get-Process -Name 'MYVOCAL Studio', 'myvocal-engine' -ErrorAction SilentlyContinue | Stop-Process -Force

Write-Host '[5/5] 조용히 제거'
$u = Start-Process -FilePath $uninstaller.FullName -ArgumentList '/S', "_?=$installDir" -Wait -PassThru
Write-Host "제거 프로그램 종료 코드: $($u.ExitCode)"
Start-Sleep -Seconds 3
$left = Test-Path (Join-Path $installDir 'MYVOCAL Studio.exe')
$leftEngine = Test-Path $engineExe
Write-Host "제거 후 앱 실행 파일 남음: $left / 엔진 남음: $leftEngine"
$summary = @{ e2e_exit = $e2e; uninstall_exit = $u.ExitCode; app_exe_left = $left; engine_left = $leftEngine; install_dir = $installDir }
$summary | ConvertTo-Json | Set-Content -Encoding utf8 (Join-Path $Out 'install-uninstall.json')
if ($e2e -ne 0) { throw "앱 시험 실패 (자세한 내용: $Out\e2e-result.json)" }
if ($u.ExitCode -ne 0 -or $left -or $leftEngine) { throw '제거가 제대로 되지 않았습니다' }
Write-Host '설치 → 실행 → 제거 시험 통과'
