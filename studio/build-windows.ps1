# MYVOCAL Studio Windows 설치 파일 만들기
# 사용 (studio 폴더에서): powershell -ExecutionPolicy Bypass -File .\build-windows.ps1
# 결과: studio\app\dist\MYVOCAL Studio Setup *.exe  (엔진은 실행 파일로 같이 들어감, 파이썬 설치 불필요)
$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot

Write-Host '[1/4] 엔진용 가상환경 준비'
Set-Location "$root\engine"
if (-not (Test-Path .venv)) { python -m venv .venv }
.\.venv\Scripts\python -m pip install --upgrade pip
.\.venv\Scripts\python -m pip install -r requirements.txt -r requirements-dev.txt

Write-Host '[2/4] 엔진 테스트'
.\.venv\Scripts\python -m unittest discover tests
if ($LASTEXITCODE -ne 0) { throw '엔진 테스트 실패' }

Write-Host '[3/4] 엔진 실행 파일 만들기 (PyInstaller)'
.\.venv\Scripts\pyinstaller --noconfirm myvocal-engine.spec
if ($LASTEXITCODE -ne 0) { throw 'PyInstaller 실패' }
$ping = '{"id":1,"method":"ping"}' + "`n" + '{"id":2,"method":"shutdown"}' + "`n"
$out = $ping | & .\dist\myvocal-engine\myvocal-engine.exe --data-dir "$env:TEMP\myvocal-engine-check"
if (-not ($out -match '"version"')) { throw "엔진 실행 확인 실패: $out" }

Write-Host '[4/4] 설치 파일 만들기 (electron-builder)'
Set-Location "$root\app"
npm ci
npm run check
npx electron-builder --win --publish never
if ($LASTEXITCODE -ne 0) { throw 'electron-builder 실패' }
Write-Host '완료: studio\app\dist'
