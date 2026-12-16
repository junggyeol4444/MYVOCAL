# MYVOCAL Studio Windows 설치 파일 만들기
# 사용: 저장소 맨 위 build-exe.bat 더블클릭 (파이썬·Node.js 가 없으면 받아서 씀)
#   또는 studio 폴더에서: powershell -ExecutionPolicy Bypass -File .\build-windows.ps1 (python·node 가 PATH 에 있어야 함)
#   MYVOCAL_BUILD_PYTHON: 엔진 가상환경을 만들 파이썬 경로 (비우면 PATH 의 python), MYVOCAL_SKIP_TESTS=1: 엔진 테스트 건너뜀
# 결과: studio\app\dist\MYVOCAL Studio Setup *.exe  (엔진은 실행 파일로 같이 들어감, 파이썬 설치 불필요)
#
# 코드 서명 (환경 변수가 있을 때만, 없으면 서명하지 않고 만듦):
#  - 인증서 파일(.pfx/.p12): WIN_CSC_LINK (경로·https 주소·base64), WIN_CSC_KEY_PASSWORD
#  - Azure Trusted Signing: AZURE_TENANT_ID, AZURE_CLIENT_ID, AZURE_CLIENT_SECRET 와
#    MYVOCAL_AZURE_ENDPOINT, MYVOCAL_AZURE_ACCOUNT, MYVOCAL_AZURE_PROFILE, MYVOCAL_AZURE_PUBLISHER
$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot

Write-Host '[1/4] 엔진용 가상환경 준비'
Set-Location "$root\engine"
$basePy = if ($env:MYVOCAL_BUILD_PYTHON) { $env:MYVOCAL_BUILD_PYTHON } else { 'python' }
if (-not (Test-Path .venv\Scripts\python.exe)) {
  & $basePy -m venv .venv
  if ($LASTEXITCODE -ne 0) { throw "엔진 가상환경 만들기 실패 ($basePy)" }
}
.\.venv\Scripts\python -m pip install --upgrade pip
.\.venv\Scripts\python -m pip install -r requirements.txt -r requirements-dev.txt

Write-Host '[2/4] 엔진 테스트'
if ($env:MYVOCAL_SKIP_TESTS -eq '1') {
  Write-Host '  건너뜀 (MYVOCAL_SKIP_TESTS=1)'
} else {
  .\.venv\Scripts\python -m unittest discover tests
  if ($LASTEXITCODE -ne 0) { throw '엔진 테스트 실패' }
}

Write-Host '[3/4] 엔진 실행 파일 만들기 (PyInstaller)'
.\.venv\Scripts\pyinstaller --noconfirm myvocal-engine.spec
if ($LASTEXITCODE -ne 0) { throw 'PyInstaller 실패' }
$ping = '{"id":1,"method":"ping"}' + "`n" + '{"id":2,"method":"korean.morph_status"}' + "`n" + '{"id":3,"method":"shutdown"}' + "`n"
$out = $ping | & .\dist\myvocal-engine\myvocal-engine.exe --data-dir "$env:TEMP\myvocal-engine-check"
if (-not ($out -match '"version"')) { throw "엔진 실행 확인 실패: $out" }
if (-not ($out -match '"available": true')) { throw "실행 파일 안에서 형태소 분석기를 불러오지 못했습니다: $out" }

Write-Host '[4/4] 설치 파일 만들기 (electron-builder)'
Set-Location "$root\app"
npm ci
npm run check
$signArgs = @()
$azureReady = $true
foreach ($v in 'AZURE_TENANT_ID', 'AZURE_CLIENT_ID', 'AZURE_CLIENT_SECRET', 'MYVOCAL_AZURE_ENDPOINT',
                'MYVOCAL_AZURE_ACCOUNT', 'MYVOCAL_AZURE_PROFILE', 'MYVOCAL_AZURE_PUBLISHER') {
  if ([string]::IsNullOrWhiteSpace([Environment]::GetEnvironmentVariable($v))) { $azureReady = $false }
}
if ($azureReady) {
  Write-Host '코드 서명: Azure Trusted Signing'
  $signArgs = @("-c.win.azureSignOptions.endpoint=$env:MYVOCAL_AZURE_ENDPOINT",
                "-c.win.azureSignOptions.codeSigningAccountName=$env:MYVOCAL_AZURE_ACCOUNT",
                "-c.win.azureSignOptions.certificateProfileName=$env:MYVOCAL_AZURE_PROFILE",
                "-c.win.azureSignOptions.publisherName=$env:MYVOCAL_AZURE_PUBLISHER")
} elseif (-not [string]::IsNullOrWhiteSpace($env:WIN_CSC_LINK)) {
  Write-Host '코드 서명: 인증서 파일 (WIN_CSC_LINK)'
} else {
  Write-Host '코드 서명: 인증서 정보가 없어 서명하지 않습니다'
}
npx electron-builder --win --publish never @signArgs
if ($LASTEXITCODE -ne 0) { throw 'electron-builder 실패' }
$signed = $signArgs.Count -gt 0 -or -not [string]::IsNullOrWhiteSpace($env:WIN_CSC_LINK)
Get-ChildItem "$root\app\dist\*.exe" | ForEach-Object {
  $sig = Get-AuthenticodeSignature $_.FullName
  Write-Host "서명 상태: $($_.Name) -> $($sig.Status)"
  if ($signed -and $sig.Status -eq 'NotSigned') { throw "서명 정보가 있는데 서명되지 않았습니다: $($_.Name)" }
}
Write-Host '완료: studio\app\dist'
