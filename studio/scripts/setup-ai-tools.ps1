# MYVOCAL AI 도구 자동 설치
# 저장소 맨 위의 setup-ai-tools.bat 을 더블클릭하면 이 파일이 실행됩니다.
#
# 설치하는 것 (모두 설치 폴더 한 곳에, 관리자 권한 필요 없음):
#   ffmpeg, OpenUtau 보이스뱅크 실행 환경(ONNX), Demucs, Applio(RVC), DiffSinger, ACE-Step 1.5, 뮤비 그림(SDXL), MFA
# 그리고 MYVOCAL Studio 설정(%APPDATA%\MYVOCAL Studio\data\settings.json)에 경로를 자동으로 넣습니다.
# 다시 실행해도 됩니다: 받아 둔 파일·설치된 패키지는 건너뛰고 확인만 다시 합니다 (실패한 도구 이어서 설치).
#
# 옵션 (보통은 필요 없음):
#   -Root D:\MYVOCAL-AI   설치 폴더 (안 주면 물어봄)
#   -Only ffmpeg,demucs   일부만 설치
#   -Cpu                  NVIDIA 그래픽카드 없이 CPU용으로 설치 (느림)
#   -SkipModels           큰 모델 파일은 받지 않음 (시험용)
#   -Yes                  묻지 않고 기본값으로 진행
#   -DataDir 폴더          설정 파일 폴더 (시험용)
param(
  [string]$Root = '',
  [string]$Only = '',
  [switch]$Cpu,
  [switch]$SkipModels,
  [switch]$Yes,
  [string]$DataDir = ''
)
. (Join-Path $PSScriptRoot 'common.ps1')

$EngineDir = (Resolve-Path (Join-Path $PSScriptRoot '..\engine')).Path

# 도구 저장소 고정 커밋 (MYVOCAL 코드를 이 버전과 대조해서 맞춤)
$Pins = @{
  acestep    = '2e59c9d00d62c86ddb3d3b779203a20663f001f7'   # ace-step/ACE-Step-1.5
  applio     = 'a8e5ad43c4c47f6251b696740bb4c1e64410a65d'   # IAHispano/Applio
  diffsinger = '17d8140b04baf8ad0cff8338bb59d3c6325e3ead'   # openvpi/DiffSinger
}
$VocoderName = 'pc_nsf_hifigan_44.1k_hop512_128bin_2025.02'
$VocoderBase = 'https://github.com/openvpi/vocoders/releases/download/pc-nsf-hifigan-44.1k-hop512-128bin-2025.02'
$AllTools = @('ffmpeg', 'onnx', 'demucs', 'applio', 'diffsinger', 'acestep', 'imagegen', 'mfa')
$ToolNames = @{
  ffmpeg = 'ffmpeg (뮤비 영상)'; onnx = 'OpenUtau 보이스뱅크 실행 환경'; demucs = 'Demucs (보컬/반주 분리)'
  applio = 'Applio (RVC 내 목소리)'; diffsinger = 'DiffSinger (가창 합성·학습)'; acestep = 'ACE-Step 1.5 (곡 만들기)'
  imagegen = '뮤비 그림 (SDXL)'; mfa = 'MFA (자동 라벨링)'
}
$SizeGB = @{ ffmpeg = 0.3; onnx = 1; demucs = 5; applio = 9; diffsinger = 5; acestep = 22; imagegen = 22; mfa = 3 }

function Ask([string]$q, [string]$def) {
  if ($Yes) { return $def }
  $a = Read-Host "$q [$def]"
  if ([string]::IsNullOrWhiteSpace($a)) { return $def }
  return $a.Trim()
}

Write-Host ''
Say '======================================================' 'Green'
Say '  MYVOCAL AI 도구 자동 설치' 'Green'
Say '======================================================' 'Green'

# ---------- 앱이 켜져 있으면 설정이 덮어써질 수 있음 ----------
$running = Get-Process -ErrorAction SilentlyContinue | Where-Object { $_.ProcessName -like 'MYVOCAL Studio*' -or $_.ProcessName -eq 'myvocal-engine' }
if ($running -and -not $Yes) {
  Say 'MYVOCAL Studio 가 켜져 있습니다. 설치가 끝난 뒤 설정이 덮어써지지 않게 앱을 닫고 엔터를 누르세요.' 'Yellow'
  Read-Host | Out-Null
}

# ---------- 설치할 도구 ----------
$Tools = if ($Only) { $Only.Split(',') | ForEach-Object { $_.Trim().ToLower() } | Where-Object { $_ } } else { $AllTools }
foreach ($t in $Tools) { if ($AllTools -notcontains $t) { Fail "모르는 도구: $t (가능: $($AllTools -join ', '))" } }

# ---------- 그래픽카드 ----------
$gpu = $null
$smi = Get-Command nvidia-smi.exe -ErrorAction SilentlyContinue
if ($smi) {
  $gpu = (& $smi.Source --query-gpu=name,memory.total,driver_version --format=csv,noheader 2>$null | Select-Object -First 1)
}
if ($Cpu) {
  Say '그래픽카드: CPU 모드로 설치합니다 (-Cpu)' 'Yellow'
} elseif ($gpu) {
  Say "그래픽카드: $gpu"
} else {
  Say 'NVIDIA 그래픽카드(nvidia-smi)를 찾지 못했습니다. 드라이버가 설치되어 있는지 확인하세요.' 'Yellow'
  $a = Ask 'CPU 모드로 설치할까요? (y = CPU 모드, n = 그래도 GPU 용으로 설치)' 'y'
  if ($a -match '^[yY]') { $Cpu = $true }
}
$TorchIndex = if ($Cpu) { 'https://download.pytorch.org/whl/cpu' } else { 'https://download.pytorch.org/whl/cu128' }

# ---------- 설치 폴더 ----------
function Default-Root {
  $best = $null
  foreach ($d in [IO.DriveInfo]::GetDrives()) {
    if ($d.DriveType -eq 'Fixed' -and $d.IsReady) {
      if (-not $best -or $d.AvailableFreeSpace -gt $best.AvailableFreeSpace) { $best = $d }
    }
  }
  if (-not $best) { return 'C:\MYVOCAL-AI' }
  return (Join-Path $best.RootDirectory.FullName 'MYVOCAL-AI')
}
$need = 0; foreach ($t in $Tools) { $need += $SizeGB[$t] }
while ($true) {
  if (-not $Root) {
    Say ''
    Say "설치할 도구: $(($Tools | ForEach-Object { $ToolNames[$_] }) -join ', ')"
    Say "필요한 공간: 대략 $([math]::Ceiling($need)) GB (모델 포함, 실제와 다를 수 있음)"
    $Root = Ask '설치 폴더 (영문·숫자만, 띄어쓰기 없이)' (Default-Root)
  }
  if ($Root -match '[^\x21-\x7E]') {
    Say '설치 폴더 경로에 한글·띄어쓰기가 있으면 일부 도구(MFA, DiffSinger)가 실패합니다. 영문 경로로 다시 적어 주세요.' 'Red'
    if ($Yes) { Fail '설치 폴더 경로가 올바르지 않습니다' }
    $Root = ''; continue
  }
  try { $Root = [IO.Path]::GetFullPath($Root) } catch { Say "경로가 올바르지 않습니다: $Root" 'Red'; $Root = ''; continue }
  New-Item -ItemType Directory -Force -Path $Root | Out-Null
  $free = Get-FreeGB $Root
  Say "설치 폴더: $Root (남은 공간 $free GB)"
  if ($free -lt $need) {
    Say "남은 공간이 필요한 공간(대략 $([math]::Ceiling($need)) GB)보다 적습니다." 'Yellow'
    $a = Ask '그래도 계속할까요? (y/n)' 'n'
    if ($a -notmatch '^[yY]') { if ($Yes) { Fail '공간 부족' }; $Root = ''; continue }
  }
  break
}

$Tools_ = Join-Path $Root 'tools'
$DoneDir = Join-Path $Root '.done'
New-Item -ItemType Directory -Force -Path $Tools_, $DoneDir, (Join-Path $Root 'downloads') | Out-Null
$Log = Join-Path $Root 'setup-log.txt'
try { Start-Transcript -Path $Log -Append | Out-Null } catch { }

# uv 가 받는 파이썬·패키지 캐시도 설치 폴더에 (C 드라이브를 쓰지 않게, 같은 드라이브면 하드링크로 공간 절약)
$env:UV_CACHE_DIR = Join-Path $Root 'cache\uv'
$env:UV_PYTHON_INSTALL_DIR = Join-Path $Root 'python'
$env:UV_PYTHON_PREFERENCE = 'only-managed'
$env:UV_LINK_MODE = 'hardlink'
$env:HF_HOME = Join-Path $Root 'cache\huggingface'
$env:PYTHONUTF8 = '1'
$uv = Ensure-Uv $Tools_
$Py311 = Get-UvPython $uv '3.11'
$Dl = Join-Path $Root 'downloads'

# ---------- 설정 기록 ----------
$Settings = @{}
function Save-Settings {
  if ($Settings.Count -eq 0) { return }
  $f = Join-Path $Root 'settings-update.json'
  ($Settings | ConvertTo-Json -Depth 6) | Set-Content -LiteralPath $f -Encoding UTF8
  $args_ = @((Join-Path $PSScriptRoot 'write_settings.py'), '--engine', $EngineDir, '--updates', $f,
             '--report', (Join-Path $Root 'tools-check.json'))
  if ($DataDir) { $args_ += @('--data-dir', $DataDir) }
  & $Py311 @args_
  if ($LASTEXITCODE -ne 0) { Fail '설정 저장 실패' }
}
function Mark-Done([string]$tool, [string]$ver) { Set-Content -LiteralPath (Join-Path $DoneDir $tool) -Value $ver -Encoding ASCII }
function New-Venv([string]$dir, [string]$pyver) {
  Invoke-Checked $uv @('venv', '--allow-existing', '--python', $pyver, $dir) "가상환경 만들기 ($dir)"
  return (Join-Path $dir 'Scripts\python.exe')
}
function Pip([string]$py, [string[]]$pkgs) {
  Invoke-Checked $uv (@('pip', 'install', '--python', $py) + $pkgs) "패키지 설치 ($($pkgs -join ' '))"
}
function Torch([string]$py, [string[]]$pkgs) {
  Pip $py ($pkgs + @('--index-url', $TorchIndex))
}
$Mode = if ($Cpu) { 'cpu' } else { 'gpu' }
$ModelsTag = if ($SkipModels) { 'nomodels' } else { 'models' }

# ---------- 도구별 설치 ----------
function Install-ffmpeg {
  $dir = Join-Path $Root 'ffmpeg'
  $exe = Get-ChildItem -LiteralPath $dir -Recurse -Filter ffmpeg.exe -ErrorAction SilentlyContinue | Select-Object -First 1
  if (-not $exe) {
    $zip = Join-Path $Dl 'ffmpeg-master-latest-win64-gpl.zip'
    Get-Download 'https://github.com/BtbN/FFmpeg-Builds/releases/download/latest/ffmpeg-master-latest-win64-gpl.zip' $zip
    Expand-Zip $zip $dir
    $exe = Get-ChildItem -LiteralPath $dir -Recurse -Filter ffmpeg.exe | Select-Object -First 1
    if (-not $exe) { Fail 'ffmpeg.exe 를 찾지 못했습니다' }
  }
  Invoke-Checked $exe.FullName @('-hide_banner', '-version') 'ffmpeg 실행 확인'
  $Settings['ffmpeg'] = @{ command = $exe.FullName }
  return 'btbn-latest'
}

function Install-onnx {
  $py = New-Venv (Join-Path $Root 'onnx-env') '3.11'
  $rt = if ($Cpu) { 'onnxruntime' } else { 'onnxruntime-directml' }
  Pip $py @('numpy', 'pyyaml', 'soundfile', 'kiwipiepy', $rt)
  Invoke-Checked $py @('-c', 'import onnxruntime as o; print(''onnxruntime'', o.__version__, o.get_available_providers())') 'onnxruntime 확인'
  # OpenUtau 보이스뱅크용 보코더 (보이스뱅크에 보코더가 없을 때 씀)
  $vdir = Join-Path $Root "vocoders\$VocoderName"
  if (-not (Get-ChildItem -LiteralPath $vdir -Recurse -Filter vocoder.yaml -ErrorAction SilentlyContinue)) {
    $z = Join-Path $Dl "$VocoderName.oudep.zip"
    Get-Download "$VocoderBase/$VocoderName.oudep" $z
    Expand-Zip $z $vdir
  }
  $vy = Get-ChildItem -LiteralPath $vdir -Recurse -Filter vocoder.yaml | Select-Object -First 1
  if (-not $vy) { Fail '보코더(vocoder.yaml)를 찾지 못했습니다' }
  $dev = if ($Cpu) { 'cpu' } else { 'dml' }
  $Settings['onnx'] = @{ python = $py; device = $dev; vocoder = $vy.DirectoryName }
  return "1-$Mode"
}

function Install-demucs {
  $py = New-Venv (Join-Path $Root 'demucs-env') '3.11'
  Torch $py @('torch==2.7.1', 'torchaudio==2.7.1')
  Pip $py @('demucs==4.0.1', 'soundfile', 'numpy<2')
  # 시험 분리 (모델 htdemucs 를 처음 받으면서 설치 확인)
  $test = Join-Path $Dl 'demucs-test'
  New-Item -ItemType Directory -Force -Path $test | Out-Null
  $wav = Join-Path $test 'silence.wav'
  Invoke-Checked $py @('-c', "import numpy as np, soundfile as sf; t=np.arange(88200)/44100; sf.write(r'$wav', np.stack([0.1*np.sin(2*np.pi*220*t)]*2, 1).astype('float32'), 44100)") '시험 소리 만들기'
  $dargs = @('-m', 'demucs.separate', '-n', 'htdemucs', '--two-stems', 'vocals', '-o', $test, $wav)
  if ($Cpu) { $dargs += @('-d', 'cpu') }
  Invoke-Checked $py $dargs 'Demucs 시험 분리'
  if (-not (Get-ChildItem -LiteralPath $test -Recurse -Filter vocals.wav)) { Fail 'Demucs 시험 분리 결과가 없습니다' }
  $Settings['demucs'] = @{ python = $py }
  return "4.0.1-$Mode"
}

function Install-applio {
  $dir = Join-Path $Root 'Applio'
  if (-not (Test-Path (Join-Path $dir 'core.py'))) {
    $zip = Join-Path $Dl "Applio-$($Pins.applio).zip"
    Get-Download "https://github.com/IAHispano/Applio/archive/$($Pins.applio).zip" $zip
    Expand-GitHubZip $zip $dir
  }
  $py = New-Venv (Join-Path $dir 'env') '3.12'
  # Applio 공식 설치(run-install.bat)와 같은 방식
  Invoke-Checked $uv @('pip', 'install', '--python', $py, '-r', (Join-Path $dir 'requirements.txt'),
                       '--extra-index-url', $TorchIndex, '--index-strategy', 'unsafe-best-match') 'Applio 패키지 설치'
  if (-not $SkipModels) {
    Invoke-Checked $py @('core.py', 'prerequisites') 'Applio 기본 모델 받기 (rmvpe 등)' $dir
  }
  $Settings['applio'] = @{ python = $py; root = $dir }
  return "$($Pins.applio)-$Mode-$ModelsTag"
}

function Install-diffsinger {
  $dir = Join-Path $Root 'DiffSinger'
  if (-not (Test-Path (Join-Path $dir 'scripts\infer.py'))) {
    $zip = Join-Path $Dl "DiffSinger-$($Pins.diffsinger).zip"
    Get-Download "https://github.com/openvpi/DiffSinger/archive/$($Pins.diffsinger).zip" $zip
    Expand-GitHubZip $zip $dir
  }
  $py = New-Venv (Join-Path $dir '.venv') '3.10'
  Torch $py @('torch==2.7.1')
  # lightning 2.3 이 pkg_resources(setuptools)를 씀 — uv 가상환경에는 setuptools 가 기본으로 없음.
  # 나중 setuptools 에서 pkg_resources 가 빠질 경우를 막으려고 81 미만으로 고정 (Windows CI 에서 이 버전으로 확인)
  Pip $py @('-r', (Join-Path $dir 'requirements.txt'), 'setuptools<81')
  # 보코더(NSF-HiFiGAN) 와 음높이 추출기(RMVPE) — DiffSinger 설정 파일이 찾는 위치에
  $ck = Join-Path $dir 'checkpoints'
  if (-not (Test-Path (Join-Path $ck "$VocoderName\model.ckpt"))) {
    $z = Join-Path $Dl "$VocoderName.zip"
    Get-Download "$VocoderBase/$VocoderName.zip" $z
    Expand-Zip $z $ck
  }
  if (-not (Test-Path (Join-Path $ck 'rmvpe\model.pt'))) {
    $z = Join-Path $Dl 'rmvpe.zip'
    Get-Download 'https://github.com/yxlllc/RMVPE/releases/download/230917/rmvpe.zip' $z
    Expand-Zip $z (Join-Path $ck 'rmvpe')
  }
  foreach ($f in @("$VocoderName\model.ckpt", 'rmvpe\model.pt')) {
    if (-not (Test-Path (Join-Path $ck $f))) { Fail "DiffSinger 파일이 없습니다: checkpoints\$f" }
  }
  Invoke-Checked $py @('-c', 'import torch, lightning, librosa; print(''torch'', torch.__version__, ''cuda'', torch.cuda.is_available())') 'DiffSinger 환경 확인'
  $Settings['diffsinger'] = @{ python = $py; root = $dir }
  return "$($Pins.diffsinger)-$Mode"
}

function Install-acestep {
  $dir = Join-Path $Root 'ACE-Step-1.5'
  if (-not (Test-Path (Join-Path $dir 'acestep\handler.py'))) {
    $zip = Join-Path $Dl "ACE-Step-1.5-$($Pins.acestep).zip"
    Get-Download "https://github.com/ace-step/ACE-Step-1.5/archive/$($Pins.acestep).zip" $zip
    Expand-GitHubZip $zip $dir
  }
  # ACE-Step 공식 설치: uv sync (잠금 파일 그대로)
  Invoke-Checked $uv @('sync', '--frozen') 'ACE-Step 패키지 설치 (uv sync)' $dir
  $py = Join-Path $dir '.venv\Scripts\python.exe'
  $ck = Join-Path $dir 'checkpoints'
  if (-not $SkipModels) {
    # 기본 모델(DiT turbo·VAE·텍스트 인코더·LM 1.7B) + 12GB 그래픽카드용 LM 0.6B
    $dlexe = Join-Path $dir '.venv\Scripts\acestep-download.exe'
    Invoke-Checked $dlexe @('--model', 'acestep-5Hz-lm-0.6B', '--dir', $ck) 'ACE-Step 모델 받기' $dir
  } else {
    New-Item -ItemType Directory -Force -Path $ck | Out-Null
  }
  Invoke-Checked $py @('-c', 'import acestep.handler, acestep.llm_inference; print(''ACE-Step OK'')') 'ACE-Step 불러오기 확인' $dir
  $Settings['acestep'] = @{ python = $py; root = $dir }
  return "$($Pins.acestep)-$ModelsTag"
}

function Install-imagegen {
  $py = New-Venv (Join-Path $Root 'imagegen-env') '3.11'
  Torch $py @('torch==2.7.1', 'torchvision==0.22.1')
  Pip $py @('diffusers==0.43.0', 'transformers', 'accelerate', 'safetensors', 'huggingface_hub', 'onnxruntime',
            'pillow', 'opencv-python-headless', 'numpy')
  Invoke-Checked $py @('-c', 'import torch, diffusers, transformers; from diffusers import StableDiffusionXLControlNetUnionPipeline, StableDiffusionXLControlNetUnionImg2ImgPipeline, ControlNetUnionModel; print(''diffusers'', diffusers.__version__, ''cuda'', torch.cuda.is_available())') '이미지 AI 환경 확인'
  $models = Join-Path $Root 'models'
  $out = Join-Path $Root 'models\fetched.json'
  $fargs = @((Join-Path $PSScriptRoot 'fetch_models.py'), '--dest', $models, '--out', $out)
  if ($SkipModels) { $fargs += @('--only', 'config,tagger') }   # 시험용: 작은 것만 (빈 인자는 PowerShell 5.1 이 빼 버려서 아예 안 넘김)
  Invoke-Checked $py $fargs '그림 모델 받기'
  $got = Get-Content -LiteralPath $out -Raw -Encoding UTF8 | ConvertFrom-Json
  $s = @{ python = $py; device = $(if ($Cpu) { 'cpu' } else { 'cuda' }); offload = $true }
  foreach ($k in 'checkpoint', 'config', 'controlnet', 'ip_adapter', 'vae', 'tagger') {
    if ($got.PSObject.Properties.Name -contains $k) { $s[$k] = $got.$k }
  }
  $Settings['imagegen'] = $s
  return "diffusers-0.43.0-$Mode-$ModelsTag"
}

function Install-mfa {
  $mm = Join-Path $Tools_ 'micromamba.exe'
  Get-Download 'https://github.com/mamba-org/micromamba-releases/releases/download/2.9.0-0/micromamba-win-64' $mm
  $env_ = Join-Path $Root 'mfa-env'
  $mfa = Join-Path $env_ 'Scripts\mfa.exe'
  if (-not (Test-Path $mfa)) {
    # MFA 공식 설치 방법: conda-forge 의 montreal-forced-aligner
    Invoke-Checked $mm @('create', '-y', '-r', (Join-Path $Root 'mamba'), '-p', $env_, '-c', 'conda-forge',
                         'montreal-forced-aligner') 'MFA 설치 (conda-forge)'
  }
  if (-not (Test-Path $mfa)) { Fail 'mfa.exe 를 찾지 못했습니다' }
  # conda 환경은 활성화해야 DLL(libsndfile, Kaldi 등)을 찾음 -> micromamba run 으로 부르는 mfa.cmd 를 만들어 앱에 넣음
  $wrap = Join-Path $Root 'mfa.cmd'
  $lines = @('@echo off', "`"$mm`" run -r `"$(Join-Path $Root 'mamba')`" -p `"$env_`" mfa %*", 'exit /b %ERRORLEVEL%')
  Set-Content -LiteralPath $wrap -Value $lines -Encoding ASCII
  Invoke-Checked $wrap @('version') 'MFA 실행 확인'
  $Settings['mfa'] = @{ command = $wrap }
  return 'conda-forge'
}

# ---------- 실행 ----------
$results = [ordered]@{}
foreach ($t in $Tools) {
  Step "$($ToolNames[$t])"
  try {
    $marker = Join-Path $DoneDir $t
    if (Test-Path $marker) {
      Say "  이전에 설치함 ($((Get-Content $marker -Raw).Trim())) — 받아 둔 파일은 건너뛰고 확인만 다시 합니다" 'DarkGray'
    }
    $ver = @(& "Install-$t")[-1]
    Mark-Done $t "$ver"
    Save-Settings
    $results[$t] = '완료'
    Say "  완료: $($ToolNames[$t])" 'Green'
  } catch {
    $results[$t] = "실패: $($_.Exception.Message)"
    Say "  실패: $($_.Exception.Message)" 'Red'
  }
}

Step '결과'
foreach ($k in $results.Keys) {
  $c = if ($results[$k] -eq '완료') { 'Green' } else { 'Red' }
  Say ("  {0,-34} {1}" -f $ToolNames[$k], $results[$k]) $c
}
Write-Host ''
Say 'MYVOCAL Studio 도구 준비 상태 (앱 설정 탭의 "도구 확인"과 같은 기준):'
$cargs = @((Join-Path $PSScriptRoot 'write_settings.py'), '--engine', $EngineDir)
if ($DataDir) { $cargs += @('--data-dir', $DataDir) }
& $Py311 @cargs
Write-Host ''
Say "설치 폴더: $Root"
Say "기록 파일: $Log"
try { Stop-Transcript | Out-Null } catch { }
$failed = @($results.Values | Where-Object { $_ -ne '완료' }).Count
if ($failed -gt 0) {
  Say "$failed 개 도구가 실패했습니다. 기록 파일을 확인하고 다시 실행하면 실패한 것부터 이어서 합니다." 'Yellow'
  exit 1
}
Say '모두 끝났습니다. MYVOCAL Studio 를 켜면 설정이 들어가 있습니다.' 'Green'
exit 0
