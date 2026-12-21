# MYVOCAL Studio (Electron + 파이썬 엔진)


## 바로 쓰기 (Windows, 더블클릭)

저장소 맨 위 폴더의 bat 파일 세 개:

| 파일 | 하는 일 |
|---|---|
| `setup-ai-tools.bat` | AI 도구 전부 자동 설치 + 앱 설정에 경로 자동 입력. 설치 폴더를 물어봄(엔터 = 남은 공간이 가장 큰 드라이브의 `MYVOCAL-AI`). 다시 실행하면 받아 둔 것은 건너뛰고 실패한 것부터 이어서 함 |
| `run-studio.bat` | 이 소스 폴더에서 앱 바로 켜기 (처음 한 번 파이썬 3.11·Node.js 22 를 `studio\.tools` 에 받음) |
| `build-exe.bat` | 설치 exe 만들기 → `studio\app\dist\MYVOCAL Studio Setup *.exe` (파이썬·Node.js 없으면 받아서 씀) |

`setup-ai-tools.bat` 이 설치하는 것 (관리자 권한 필요 없음, 모두 설치 폴더 한 곳):
ffmpeg, OpenUtau 보이스뱅크 실행 환경(onnxruntime-directml + 보코더), Demucs 4.0.1, Applio(RVC), DiffSinger(+보코더·RMVPE),
ACE-Step 1.5(+기본 모델·12GB용 LM 0.6B), 뮤비 그림(diffusers 0.43 + Animagine XL 4.0 + ControlNet Union + IP-Adapter + VAE + 태거), MFA.
필요한 공간은 대략 70GB(모델 포함), 처음 설치는 인터넷 속도에 따라 몇 시간 걸릴 수 있습니다. 기록은 설치 폴더의 `setup-log.txt`.
NVIDIA 그래픽카드가 없으면 CPU 용으로 설치할지 묻습니다.

시험한 범위 (2026-12-17, GitHub 의 새 Windows 가상 머신, 그래픽카드 없음):
- `setup-ai-tools.bat`: 도구 8개를 하나씩 CPU 모드·큰 모델 빼고(-Cpu -SkipModels) 설치 → 두 번 실행 → 앱 기준 도구 확인 통과.
  Demucs 는 실제로 소리를 분리해 봄, 그림 분석은 실제 태거(wd-swinv2-tagger-v3)로 실행해 봄
- `run-studio.bat`: 파이썬·Node.js 받기, 엔진·앱 준비, 엔진 응답 확인 (창이 뜨는 것은 확인 못 함)
- `build-exe.bat`: CI 빌드를 이 bat 으로 돌려 설치 exe 만들기 → 그 exe 로 앱 시험 48가지 통과
- 시험 안 한 것: NVIDIA 그래픽카드(GPU)로 설치·실행, 큰 모델(ACE-Step·SDXL·ControlNet·IP-Adapter 등) 받기, 실제 PC 에서 더블클릭
내 목소리로 노래하는 데스크탑 앱입니다. 기능은 곡 만들기·커버·악보 가창·뮤비입니다.

- **A. 곡 만들기 (Suno 방식)**: 스타일 설명 + 가사 → ACE-Step 1.5가 반주와 보컬이 있는 곡을 생성 → Demucs로 보컬/반주 분리 → RVC(Applio)로 보컬을 내 목소리로 변환 → 반주와 다시 합치기
  - 커버(기존 곡을 다른 스타일로), 부분 다시 만들기(지정 구간만 새로)도 지원
- **B. 악보 가창 (보컬로이드 방식)**: 피아노롤에 음표 + 한글 가사 입력 →
  1. DiffSinger 체크포인트(직접 학습한 모델)로 합성, 또는
  2. OpenUtau용 DiffSinger 보이스뱅크(ONNX)로 앱 안에서 바로 합성, 또는
  3. 다른 프로그램에서 렌더한 가이드 보컬 WAV 사용
  → (선택) RVC로 내 목소리로 변환 → (선택) 반주와 합치기 (보컬 시작 위치 지정 가능)
- **커버**: 원곡을 원곡 가수와 똑같이가 아니라 내 스타일로 부르기. 두 방식 중 화면에서 고름
  1. 다시 부르기: Demucs 보컬 분리 → 보컬 음높이(RMVPE 또는 YIN) → 음표 나누기 → 가사 음절 배정 → 내 DiffSinger 모델(variance로 내 스타일)
     또는 보이스뱅크로 합성 → (선택) RVC 내 목소리 → 원곡 반주와 합치기. "멜로디만 뽑아서 악보로 열기"로 악보 가창 탭에서 고친 뒤 만들 수도 있음
  2. AI 커버: ACE-Step 커버 + 내 노래들로 학습한 곡 스타일(LoRA) → 보컬 분리 → RVC 내 목소리 → AI 반주 또는 원곡 반주와 합치기
- **뮤비**: 유튜브 커버송 영상처럼 그림 + 천천히 움직이는 화면 + 가사 자막 + 소리 파형으로 MP4 만들기
  - 사람 사진 → 그림: SDXL(애니·일러스트 체크포인트) img2img + ControlNet Union 선화(canny) 모드로 윤곽 유지
  - 캐릭터 그림 → 여러 자세: WD 태거로 그림 분석(머리·눈·옷 태그) → SDXL + ControlNet Union openpose(자세 10가지, 상반신 크게) + IP-Adapter Plus(그림 참조)
  - 가사 시간: 자동(보컬 분리 → 소절 찾기 → 줄마다 시간), 고르게, LRC. 표에서 초 단위로 고치고 LRC로 저장
  - 영상: ffmpeg — 그림마다 흐린 배경 + 비율 유지 그림, 확대/축소 번갈아, 그림 사이 겹쳐 바뀜, ASS 가사 자막(나타나고 사라짐), 제목·부른 사람, 16:9·9:16·1:1
  - 곡 만들기·커버·악보 가창 결과에서 "뮤비 만들기로 보내기"로 노래와 가사를 바로 넘김
- 곡 스타일 학습: 내가 고른 곡들로 ACE-Step LoRA 또는 LoKr(실험적) 학습 → 곡 만들기에서 선택
- 여러 보컬 트랙 (화음·코러스): 트랙별 음소거·솔로·음량·좌우·목소리(RVC)·합성 방식(DiffSinger/보이스뱅크/가이드 WAV), 다른 트랙 음표를 흐리게 표시
- 곡선 편집: 음높이 편차(곡선 칸 표시 범위 ±1·±2·±6·±12반음, 피아노롤 위 직접 그리기 ±12반음)·비브라토(음표별)·에너지·숨소리·유성음·긴장·표현력·성별(gender)·속도(velocity)
- 템포 변화: 곡 중간에 BPM이 바뀌는 악보 (재생·렌더·MIDI 내보내기·가져오기 모두 템포 맵 그대로)
- 마무리: 보컬 EQ·압축·리버브, 음량 맞춤(LUFS)·트루 피크 리미터
- 작업 진행률: 도구 출력의 진행 막대(퍼센트)·에폭 n/m 을 읽어 단계 안에서도 표시
- 악보 가져오기: MIDI(.mid, 가사 메타 이벤트 포함), OpenUtau 프로젝트(.ustx) — 같은 시각에 시작하는 화음은 새 트랙들로 나눔
- 음표별 발음 직접 지정, 띄어쓰기로 단어 경계 지정 (단어 경계 음운 규칙), 형태소 분석(Kiwi)이 필요한 표준 발음 규칙, "발음 보기"
- 자동 라벨 확인·수정 화면 (파형 위 음소 경계 끌기, 음소 수정·나누기·합치기, 구간 재생)
- 프로젝트 파일(`.myvocal`)로 곡 설정·악보·가창 설정을 한 번에 저장/열기, 작업 기록은 앱을 다시 켜도 남음

이 폴더는 `studio-electron` 브랜치 전용입니다. main 브랜치의 Go 네이티브 앱(`desktop/`)과는 별개이며, 그쪽 파일은 수정하지 않았습니다.

## 구조

```
studio/
  app/       Electron 화면 (곡 만들기 / 악보 가창 / 내 목소리 / 작업 / 설정)
  engine/    파이썬 엔진 — Electron이 자식 프로세스로 실행, 표준입출력 JSON으로 통신 (네트워크 포트 안 엶)
    main.py          명령 처리
    pipelines.py     ACE-Step / Demucs / Applio / DiffSinger 실행 흐름
    runners/         ACE-Step 전용 환경에서 실행되는 생성 스크립트
    score.py         악보 검증, DiffSinger .ds 생성, MIDI 내보내기
    tempo.py         템포 맵 (박 ↔ 초)
    korean_g2p.py    한글 → 음소 변환, 음운 변동, DiffSinger 한국어 사전 생성
    korean_morph.py  형태소 분석(kiwipiepy)으로 품사·형태소 경계가 필요한 발음 규칙의 단서 만들기
    onnx_voicebank.py OpenUtau DiffSinger ONNX 보이스뱅크 렌더러 (runners/onnx_runner.py 로 실행)
    labeling.py      MFA 자동 라벨링 → transcriptions.csv, 라벨 확인·수정
    score_import.py  MIDI / USTX 가져오기
    curves.py        곡선(음높이 편차·비브라토·variance·gender·velocity 곡선) 읽기·적용
    mastering.py     보컬 EQ·압축·리버브, 음량 맞춤·리미터
    myvocal-engine.spec  PyInstaller 묶기 설정
    audio.py         믹스, 리샘플
    jobs.py          작업 큐 (한 번에 하나, 취소 가능)
```

### 8~12GB 그래픽카드 대응
각 AI 도구는 **별도 프로세스**로 한 단계씩 실행됩니다. 단계가 끝나면 프로세스가 종료되면서 VRAM이 반환되므로,
곡 생성 모델과 목소리 변환 모델이 동시에 메모리에 올라가지 않습니다. 작업은 큐에 넣어 한 번에 하나만 실행합니다.

ACE-Step 공식 문서의 VRAM 권장값 기준으로 기본 설정은 `acestep-v15-turbo` + `acestep-5Hz-lm-0.6B` + `pt` 방식 + CPU 오프로드입니다.

## 설치 (Windows 기준)

AI 도구들은 서로 의존성이 충돌하므로 **각자 따로 설치**하고, 앱 설정에서 각 도구의 python 경로와 폴더를 지정합니다.

1. **엔진용 파이썬** (가벼운 패키지만):
   ```
   python -m venv engine-venv
   engine-venv\Scripts\pip install -r studio\engine\requirements.txt
   ```
2. **ACE-Step 1.5** — https://github.com/ace-step/ACE-Step-1.5 의 설치 문서(docs/en/INSTALL.md)대로 설치하고 모델을 `checkpoints/`에 받습니다.
3. **Demucs** — `pip install demucs` (별도 환경 권장)
4. **Applio** — https://github.com/IAHispano/Applio 설치 (RVC 학습/변환). 학습 시 Applio가 사전학습 가중치를 받을 수 있습니다.
5. **DiffSinger** (악보 가창을 DiffSinger로 할 때만) — https://github.com/openvpi/DiffSinger 설치.
   학습한 모델은 `DiffSinger/checkpoints/<실험이름>/` 에 있어야 목록에 나옵니다.
6. **onnxruntime 환경** (OpenUtau 보이스뱅크로 부를 때만) — `pip install onnxruntime-gpu numpy pyyaml soundfile`
   (AMD/인텔 그래픽은 `onnxruntime-directml`, 그 경우 설정의 장치를 `dml`로)
7. **Montreal Forced Aligner** (DiffSinger 자동 라벨링을 할 때만) — conda로 설치 (`conda install -c conda-forge montreal-forced-aligner`), 설정에 `mfa.exe` 경로 지정
8. **앱 실행**
   ```
   cd studio\app
   npm install
   npm start
   ```
   처음 실행 시 설정 탭에서 엔진용 python 경로를 넣고 "적용 후 재시작" → 도구 경로 입력 → "저장" → "도구 확인".

### Windows 설치 파일
`studio\build-windows.ps1` 이 엔진 테스트 → 엔진 실행 파일(PyInstaller) → 설치 파일(electron-builder) 순서로 만듭니다.
설치본에는 엔진이 실행 파일로 들어 있어서 **엔진용 파이썬은 따로 설치하지 않아도 됩니다** (AI 도구 4개는 용량 때문에 계속 따로 설치).
GitHub Actions `studio-windows.yml` 이 `studio-electron` 브랜치에 푸시될 때 같은 과정을 Windows에서 실행하고 설치 파일을 올립니다.

#### 코드 서명
설치 파일 서명은 **인증서 정보가 있을 때만** 합니다 (없으면 지금처럼 서명 없이 만듦). GitHub 저장소 Settings → Secrets 에 넣으면 CI가 씁니다.
- 인증서 파일 방식: `WIN_CSC_LINK`(.pfx/.p12 파일을 base64로 바꾼 값 또는 https 주소), `WIN_CSC_KEY_PASSWORD`
  (electron-builder 26.18 코드에서 `WIN_CSC_LINK` → `CSC_LINK` 순으로 읽고, 빈 값이면 서명을 건너뛰는 것을 확인)
- Azure Trusted Signing 방식: `AZURE_TENANT_ID`, `AZURE_CLIENT_ID`, `AZURE_CLIENT_SECRET`, `MYVOCAL_AZURE_ENDPOINT`,
  `MYVOCAL_AZURE_ACCOUNT`(코드 서명 계정 이름), `MYVOCAL_AZURE_PROFILE`(인증서 프로필 이름), `MYVOCAL_AZURE_PUBLISHER`(인증서의 게시자 이름)
  — 일곱 개가 모두 있으면 `win.azureSignOptions` 로 서명
- 참고: CA/B Forum 코드 서명 기준(2023년 6월 1일부터)에 따라 새로 발급되는 코드 서명 인증서의 개인 키는 하드웨어 보안 모듈·토큰에서만
  만들고 보관해야 해서, 내보낼 수 있는 .pfx 파일은 그 전에 발급된 인증서에서만 나옵니다. 새 인증서라면 클라우드 서명(Azure Trusted Signing 등)이 CI에 맞습니다.
- 서명 정보가 있는데 결과가 서명되지 않았으면 빌드를 실패로 처리합니다. 실제 인증서로는 시험하지 않았습니다.

엔진 묶는 방식으로 PyInstaller(onedir)를 고른 이유: 파이썬·패키지가 한 폴더에 들어가 바로 실행되고,
Windows 임베디드 파이썬처럼 `._pth`·pip 설정을 따로 맞출 필요가 없습니다. 러너(`runners/*.py`)와 러너가 쓰는 모듈은
각 AI 도구의 파이썬이 읽어야 해서 .py 원본 그대로 함께 넣습니다.

## 사용 순서

1. **내 목소리** 탭에서 녹음 (데이터셋 폴더에 WAV로 저장됨)
2. 같은 탭에서 **RVC 학습** → 끝나면 목소리 모델 목록에 나옴
3. **곡 만들기** 탭: 스타일/가사 입력 → 목소리 모델 선택 → 곡 만들기
4. **커버** 탭: 원곡 파일 → 방식(다시 부르기 / AI 커버) → 목소리 모델 → 커버 만들기
5. **뮤비** 탭: 사진 → 그림 또는 캐릭터 그림 → 여러 자세 → 노래·가사 → 가사 시간 맞추기 → 뮤비 만들기
6. **악보 가창** 탭: 피아노롤에 음표 입력 → 가사 넣기 → 가창 만들기
7. 진행 상황과 로그는 **작업** 탭, 결과 파일은 각 탭과 "폴더 열기"

## 뮤비 그림 준비 (이미지 AI 환경)

뮤비 그림은 별도 python 환경에서 돌립니다 (설정 탭 "뮤비 그림").
- 설치 예: `python -m venv mv-env` → `mv-env\Scripts\pip install torch --index-url https://download.pytorch.org/whl/cu124`
  → `mv-env\Scripts\pip install diffusers transformers accelerate safetensors onnxruntime-gpu huggingface_hub pillow opencv-python`
  (torch 설치 주소는 그래픽카드 드라이버에 맞는 것을 PyTorch 누리집에서 확인하세요)
- 그림 모델: SDXL 체크포인트 한 개(.safetensors, 애니·일러스트 모델). 직접 받아서 파일 경로를 넣습니다.
  `.safetensors` 한 파일을 쓸 때 diffusers 가 처음 한 번 SDXL 설정 파일을 Hugging Face 에서 받습니다.
- ControlNet Union(`xinsir/controlnet-union-sdxl-1.0`), IP-Adapter(`h94/IP-Adapter`), VAE(`madebyollin/sdxl-vae-fp16-fix`),
  태거(`SmilingWolf/wd-swinv2-tagger-v3`)는 이름만 두면 처음 쓸 때 받아서 캐시에 저장합니다. 미리 받은 폴더를 넣어도 됩니다.
- 12GB 그래픽카드(3080 Ti 등): "모델 나눠 올리기"(enable_model_cpu_offload)를 켜 두세요. 각 모델 크기 합이 12GB를 넘어서 필요한 부분만 GPU에 올립니다.
- 영상은 ffmpeg 실행 파일(ffmpeg.exe)을 설정에 넣습니다. 가사 글꼴 기본값은 "Malgun Gothic"(맑은 고딕)입니다.

## 자동 라벨링 (DiffSinger 학습 데이터)

"내 목소리" 탭에서 녹음 파일마다 가사를 넣고 "자동 라벨링 (MFA)" → `transcriptions.csv`(ph_seq, ph_dur, ph_num, note_seq, note_dur) 생성 → "설정 파일 만들기" → "학습 시작".

- 도구로 **Montreal Forced Aligner의 `mfa train`** 을 골랐습니다. MFA는 공식 한국어 정렬 모델이 있지만 MFA 고유 음소 체계라서
  DiffSinger 사전과 맞지 않습니다. 그래서 이 앱의 한국어 음소 사전으로 사용자 녹음에 직접 학습하면서 정렬 결과를 받습니다.
  SOFA(노래용 정렬기)는 한국어 공개 모델을 찾지 못했습니다.
- 녹음이 적으면 정렬이 부정확할 수 있습니다. "라벨 수정" 탭에서 파형을 보며 경계를 고칠 수 있고, 저장하면 ph_num·음표를 다시 계산합니다.
- 음높이(note_seq)는 YIN(de Cheveigné & Kawahara, 2002: 누적 평균 정규화 차이 함수, 임계값 0.15, 포물선 보간)으로
  프레임별 음높이를 구하고 음표 구간의 중앙값을 씁니다. 가짜 톱니파(82~880Hz)에서는 오차 1% 이내였지만 실제 노래 녹음으로는
  확인하지 않았으니 variance 모델 학습 전에 라벨 수정 화면에서 확인하세요.
- 가사의 띄어쓰기는 단어 경계로, 형태소 분석 규칙도 같이 적용해 MFA에 넘길 발음을 만듭니다.

## OpenUtau 보이스뱅크(ONNX) 렌더

OpenUtau 소스의 DiffSinger 렌더러 입력 규칙을 옮겼습니다. 지원: acoustic + 보코더, 다국어, 다화자, variance(energy/breathiness 등) 예측,
음소 길이 예측(dsdur/), 음높이 예측(dspitch/).
- 가사 → 음소는 보이스뱅크의 `dsdur/dsdict-ko.yaml`(없으면 다른 폴더의 dsdict) 한글 음절 항목을 씁니다. 음운 변동 적용 후 발음으로 찾습니다.
- 길이 예측은 OpenUtau처럼 예측한 길이를 음표 시작 위치에 맞춰 늘이고 줄입니다. 화면에서 끄거나, 보이스뱅크에 모델이 없으면 규칙 방식으로 배분합니다.
- 음높이 예측도 끄거나 모델이 없으면 악보 음높이를 부드럽게 이은 곡선을 씁니다.
- 곡선: 음높이 편차·비브라토는 예측(또는 악보) 음높이에 더하고, 에너지·숨소리·유성음·긴장은 OpenUtau와 같은 방식
  (예측값 + 곡선값×12/100, 긴장은 /20)으로 variance 예측값에 더합니다. 표현력은 음높이 예측 모델에 넣습니다.
- 성별(gender)·속도(velocity): acoustic 모델이 key shift / speed 입력을 받을 때(dsconfig `use_key_shift_embed`·`use_speed_embed`)
  OpenUtau(DiffSingerRenderer)와 같은 식으로 넣습니다. gender 100 = 포먼트 12반음(양수는 아래로)이고, 모델 학습 범위
  `augmentation_args.random_pitch_shifting.range` 로 나눠 넣습니다 (이 값이 dsconfig에 없으면 gender 곡선을 쓸 때 오류).
  velocity 는 2^((값-100)/100) — 100이 원래 속도, 100 늘 때마다 2배. 모델이 받지 않는 곡선은 작업 로그에 표시합니다.
- 발음(형태소 분석 규칙 포함)은 엔진이 미리 계산해서 넘기므로 onnxruntime 쪽 python에는 형태소 분석기가 없어도 됩니다.
- 악보가 0초 근처에서 시작해도 앞 쉼을 0초 이전까지 두고 렌더한 뒤 앞부분을 잘라내서, 자음으로 시작하는 첫 음표도 길이 예측을 씁니다.
- 보이스뱅크에 `dsvocoder/` 가 없으면 설정에서 보코더 폴더(OpenUtau의 Dependencies 안 보코더 폴더)를 지정하세요.

## 곡선 편집

악보 화면 아래 곡선 레인에서 그립니다 (왼쪽 끌기: 그리기, 오른쪽 끌기: 지우기). 그린 구간에만 값이 저장되고 나머지는 기본값입니다.

| 곡선 | 범위 | 쓰이는 곳 |
|---|---|---|
| 음높이 편차 | ±12반음 (곡선 칸 표시 범위는 ±1·±2·±6·±12 중 선택) | DiffSinger(.ds)·ONNX 모두 |
| 비브라토 (음표별: 깊이·속도·시작) | 깊이 0~2반음, 3~10Hz | DiffSinger(.ds)·ONNX 모두 |
| 에너지·숨소리·유성음·긴장 | -100~100 | ONNX 보이스뱅크에서 acoustic이 그 값을 받고 variance 모델이 있을 때 |
| 표현력 | 0~100 | ONNX 보이스뱅크의 음높이 예측 모델이 표현력 입력을 받을 때 |
| 성별 (gender) | -100~100 (기본 0) | acoustic 모델이 key shift 입력을 받을 때 (ONNX 보이스뱅크·DiffSinger 체크포인트) |
| 속도 (velocity) | 0~200 (기본 100) | acoustic 모델이 speed 입력을 받을 때 (ONNX 보이스뱅크·DiffSinger 체크포인트) |

DiffSinger 체크포인트(.ckpt) 경로: variance 모델을 쓰면 energy·breathiness·voicing·tension 예측도 요청하고
(모델이 예측하도록 학습되지 않은 항목은 DiffSinger가 무시), 예측된 값에 곡선을 OpenUtau 방식으로 더합니다.
적용하지 못한 곡선은 작업 로그에 표시됩니다. variance 모델이 없으면 음높이 편차·비브라토만 반영됩니다.
성별·속도는 체크포인트 폴더의 `config.yaml` 에 `use_key_shift_embed`·`use_speed_embed`(성별은 학습 범위도)가 있을 때
.ds 의 `gender`·`velocity` 시퀀스로 넣습니다 (DiffSinger `ds_acoustic.py` 가 읽는 형식).

## 템포 변화

악보 화면의 "템포 변화" 줄에서 넣습니다: 피아노롤 위쪽 마디 줄을 클릭해 커서(주황색)를 옮기고 BPM을 적은 뒤 "커서 위치에 넣기".
0박에 넣으면 처음 템포(BPM 칸)가 바뀝니다. 넣은 템포는 칩으로 보이고(클릭: 커서 이동, ×: 빼기), 피아노롤 위쪽 줄에 청록색으로 표시됩니다.
- 모든 트랙 공통이고, 미리듣기·악보 길이 표시·렌더(.ds/ONNX)·곡선·비브라토 시간 계산이 템포 맵을 따릅니다.
- 악보 JSON: `"bpm"`(처음 템포) + `"tempos": [[박, BPM], ...]` (0박보다 뒤, 20~300 BPM, 같은 위치 두 개 불가)
- MIDI 내보내기는 템포 이벤트를 넣고, MIDI·USTX 가져오기는 파일의 박 위치와 템포 변화를 그대로 가져옵니다
  (예전처럼 첫 템포 기준 시간으로 바꾸지 않음). 범위(20~300) 밖 BPM은 범위 안으로 바꾸고 알려 줍니다.

## 여러 보컬 트랙

악보 화면 위 트랙 칸에서 트랙을 추가하고 "편집"으로 바꿔 가며 음표를 넣습니다. 가창 만들기를 누르면 켜진 트랙을 하나씩 렌더하고
(트랙마다 목소리(RVC) 변환 가능) 반주와 함께 음량·좌우 위치대로 합칩니다.
트랙 칸 아래 "트랙 합성"에서 편집 중인 트랙의 합성 방식·모델(DiffSinger 체크포인트, 보이스뱅크 폴더, 가이드 WAV)을 따로 정할 수 있고,
비워 두면 아래 "가창 만들기"의 공통 설정을 따릅니다.

## 마무리 (믹싱·마스터링)

- 보컬: 저역 정리(80Hz 하이패스), 선명하게(3kHz +3dB), 압축(약: -20dB 3:1 / 강: -24dB 5:1), 리버브(합성 잔향 약 1.6초)
- 결과: ITU-R BS.1770 통합 음량(pyloudnorm)으로 목표 LUFS에 맞춘 뒤 리미터.
  트루 피크는 ITU-R BS.1770-5 Annex 2의 4배 오버샘플링 보간 필터(4 위상 × 12 탭, 표의 계수 그대로)로 재고,
  넘으면 리미터를 다시 맞춥니다. 표준 필터는 48kHz 입력 기준으로 정의되어 있으며, 다른 샘플레이트(44.1kHz 등)에도 같은 계수를 씁니다.
  (부동소수점 계산이라 표준 그림의 -12.04dB 감쇠·복원 단계는 생략)
- 곡 만들기: 보컬 처리는 "내 목소리로 바꾸기"를 쓸 때 보컬에만, 음량 맞춤은 결과 전체에 적용

## 곡 스타일 학습 (ACE-Step LoRA)

ACE-Step 1.5 저장소의 `train.py fixed`(Side-Step)로 전처리 → 학습합니다. 결과는 앱 데이터 폴더 `lora/<이름>/output/final/` 에 저장되고 곡 만들기에서 고를 수 있습니다.
- ACE-Step 문서 기준 일반 LoRA 학습 권장 VRAM은 16GB 이상이고, 10GB 미만은 랭크 16·AdamW 8비트·인코더 CPU 이동을 권합니다. 앱 기본값이 이 설정입니다.
- ACE-Step 문서 안내대로 LoRA를 쓸 때는 LM 없이 생성합니다.
- LoKr: Side-Step의 `--adapter-type lokr`(기본 차원 64, 알파 128)로 학습합니다. Side-Step 문서에 실험적 기능으로 되어 있습니다.
  ACE-Step 현재 코드(`load_lora`)는 `lokr_weights.safetensors` 폴더를 불러올 수 있지만(lycoris-lora 패키지 필요),
  Side-Step 문서 일부에는 Gradio에서 못 불러온다고 되어 있어 실제 동작은 확인이 필요합니다.
- 곡 폴더에 곡과 같은 이름의 `.lyrics.txt`(또는 `.txt`) 가사, `.caption.txt` 설명, `.json`(bpm·keyscale 등)을 넣을 수 있습니다.
- 직접 만든 곡이나 사용 권한이 있는 곡만 학습에 쓰세요.

## 한국어 관련

- ACE-Step 1.5는 가사 언어 코드에 `ko`가 있습니다 (코드의 `VALID_LANGUAGES`에서 확인). 실제 한국어 발음 품질은 직접 들어봐야 압니다.
- DiffSinger 저장소에는 한국어 사전이 없습니다. 이 앱의 `korean_g2p.py`가 한글 음절 11,172자 전체에 대한 사전을 만듭니다.
  - 초성 / 모음(이중모음 포함 하나로) / 받침 대표음 7개(K N T L M P NG) 방식
  - 음운 변동 처리: ㅎ 탈락·격음화, 연음, 구개음화, 받침 대표음, 비음화, 유음화, 경음화, ㅢ→ㅣ (악보 화면에서 켜고 끌 수 있음)
    - 겹받침 연음의 ㅅ 은 된소리 (제14항: 넋이 → 넉씨, 값을 → 갑쓸, 없어 → 업써)
    - ㄷ 으로 소리 나는 ㅅ·ㅈ·ㅊ·ㅌ 뒤 ㅎ 은 [ㅌ] (제12항 붙임 2: 옷 한 벌 → 오탄벌, 낮 한때 → 나탄때, 꽃향기 → 꼬턍기),
      받침 ㅈ(ㄵ)+ㅎ 은 한 단어 안에서 [ㅊ] (꽂히다 → 꼬치다, 앉히다 → 안치다)
    - 넓죽하다 → 넙쭈카다, 넓둥글다 → 넙뚱글다 (제10항 다만)
    - 표준 발음법 예시 155개로 시험 (형태소 분석이 필요한 젊다·밟는 포함). 줄넘기 → 줄럼끼 는 분석기가 한 명사로 보아서 맞지 않음
  - 이어진 음표끼리만 적용되고 쉼표에서 끊깁니다.
  - 가사를 띄어 써서 넣으면 단어 경계로 표시됩니다. 경계 뒤가 모음이면 받침을 대표음으로 바꾼 뒤 넘깁니다 (맛 없다 → 마덥따, 닭 앞에 → 다가페).
  - 규칙으로 안 되는 곳은 음표별 "발음 직접 지정"을 쓰면 그 발음 그대로 부릅니다. 앞뒤 음절과의 변동은 직접 지정한 음절이
    바뀌지 않을 때만 다른 쪽에 적용합니다 (각[지정]+도 → 각또, 국+물[지정] → 궁물, 닭[지정]+이 → 닭이).
  - "발음 보기"를 누르면 렌더 때와 같은 방식으로 계산한 발음을 가사 아래에 보여 줍니다.
- 형태소 분석 규칙 ("형태소 분석 규칙" 체크, 기본 켜짐): 형태소 분석기 Kiwi(kiwipiepy, Apache-2.0)로 품사·형태소 경계를 보고
  표준 발음법의 다음 규칙을 더 적용합니다. 엔진 설치본에 들어 있고, 처음 쓸 때 모델을 불러옵니다 (리눅스에서 잰 값: 약 1초, 분석기를 불러온 파이썬 프로세스 메모리 약 330MB).
  - 제24·25항: 어간 받침 ㄴ(ㄵ)·ㅁ(ㄻ)·ㄼ·ㄾ 뒤 어미의 ㄱ·ㄷ·ㅅ·ㅈ 된소리 (신고 → 신꼬, 앉고 → 안꼬, 넓게 → 널께, 핥다 → 할따).
    피동·사동의 '-기-'(안기다, 감기다)와 명사+조사(신도)는 해당 없음
  - 제27항: 관형사형 -(으)ㄹ 뒤 ㄱ·ㄷ·ㅂ·ㅅ·ㅈ 된소리 (할 것을 → 할꺼슬, 볼 수 → 볼쑤, 갈게요 → 갈께요, 할수록 → 할쑤록)
  - 제29항 ㄴ 첨가: 앞이 자음으로 끝나고 뒤 첫음절이 이·야·여·요·유일 때 (뒤에서 비음화·유음화)
    · 한 단어 안: 분석기가 두 형태소로 나눈 경우만 (콩엿 → 콩녇, 직행열차 → 지캥녈차, 영업용 → 영엄뇽, 맨입 → 맨닙, 한여름 → 한녀름).
      접두사는 표준 발음법 예시에 나온 것(맨·한·홑·신)만 — 불일치처럼 ㄴ 첨가가 없는 한자어 접두사가 있어서
    · 띄어 쓴 두 단어(제29항 붙임 2, 이어서 한 마디로 부를 때) — 표준 발음법 예시에 있는 짜임만: 관형사형+명사(할 일 → 할릴,
      먹은 엿 → 머근녇), 명사+용언(옷 입다 → 온닙따), 부사+용언(잘 입다 → 잘립따), 수사+명사(삼 연대 → 삼년대).
      붙여 쓴 수사+수사(서른여섯 → 서른녀섣)는 한 단어 안 규칙으로 적용. 띄어 쓴 명사+명사(마음속 이야기)는 적용하지 않음
    · 다만 조항의 예외 송별연·등용문은 넣지 않음
  - 제10항 다만: 밟- 은 자음 앞에서 [밥] (밟고 → 밥꼬, 밟는 → 밤는) / 제11항 다만: 용언 어간 ㄺ 은 ㄱ 앞에서 [ㄹ] (맑게 → 말께, 읽고 → 일꼬)
  - **적용하지 않는 것**: 제26항(한자어 ㄹ 뒤 된소리: 갈등 → 갈뜽), 제28항(사이시옷 없는 합성어 된소리: 문고리 → 문꼬리),
    분석기가 한 단어로 보는 합성어의 ㄴ 첨가(솜이불, 꽃잎, 담요, 서울역 등은 Kiwi가 한 명사로 분석해서 적용되지 않음) —
    낱말마다 달라서 사전 정보가 필요합니다. 이런 곳은 "발음 직접 지정"을 쓰세요.
  - 형태소 분석 결과는 문맥에 따라 달라질 수 있습니다 (예: "안다"를 '알다'로 분석). 붙임 2는 두 단어를 끊어 부르면 맞지 않을 수 있습니다.
- DiffSinger 학습에는 노래 녹음별 음소 위치 라벨(`transcriptions.csv`)이 필요합니다. "내 목소리" 탭의 자동 라벨링(MFA)으로 만들거나
  다른 도구로 만든 라벨을 쓸 수 있습니다. 라벨에 쓰는 음소는 이 앱 사전과 같은 이름이어야 합니다.

## 검증한 것 / 안 한 것

검증한 것 (이 저장소의 테스트 — 엔진 65개):
- `studio/engine/tests/` — 실제 AI 모델 대신 **가짜 도구**(같은 명령줄 인자를 받는 스크립트)로 전체 흐름 연결 확인:
  녹음 저장 → RVC 학습 → 곡 생성 → 분리 → 변환 → 믹스 / 악보 → .ds → variance → acoustic → 믹스 / 설정 생성 → 학습, 작업 취소, 통신
- 한글 음소 변환, 음운 변동 예시 24개, .ds 형식(음소 수·길이 합계·ph_num), MIDI 파일, 믹스
- OpenUtau 보이스뱅크 렌더: 실제 모델과 입력 이름·모양·자료형을 맞춘 작은 가짜 ONNX 모델로 입력 연결 확인
- 자동 라벨링: 가짜 MFA(TextGrid 출력)로 transcriptions.csv 생성 확인, 커버/부분 다시 만들기 인자 전달, 작업 기록 복원
- PyInstaller로 묶은 엔진 실행 파일(리눅스에서)로 ONNX 렌더 작업까지 실행 확인
- 길이·음높이 예측: 가짜 모델로 음표 길이 합 = 프레임 수, 예측 음높이가 acoustic에 들어가는지 확인
- MIDI 내보내기→가져오기 왕복, USTX(템포 변화·화음·"+" 이어 부르기) 가져오기, 라벨 수정 저장 후 ph_num 재계산
- 곡선: 점 사이 간격 규칙, variance 값 적용·제한, 비브라토가 f0에 들어가는지, ONNX acoustic 입력·DiffSinger 예측 .ds에 반영
- 마스터링: 목표 LUFS ±0.5 이내, 피크 ≤ 설정값 / 여러 트랙 렌더·합치기 / LoRA 학습 인자(랭크·옵티마이저·인코더 CPU)·불러오기
- 트랙별 합성 방식(DiffSinger·보이스뱅크·가이드 섞어서), 체크포인트 경로 variance 곡선, 첫 음표 자음 길이 예측,
  단계 안 진행률, LoKr 학습 인자·불러오기, 트루 피크 ≤ 설정값
- 템포 맵(박↔초 왕복, 검증 오류), 템포가 바뀌는 악보의 음표·비브라토·곡선 시간, MIDI 템포 이벤트 내보내기→가져오기 왕복,
  화음 MIDI → 멜로디 층(예전 단음 결과와 같음) + 화음 층, USTX 템포 맵 유지
- 형태소 분석 규칙: 고정해 둔 Kiwi 분석 결과로 규칙 단서 19개 예시, 실제 Kiwi(0.25.1)로 표준 발음법 예시 발음 확인,
  분석기가 없는 환경에서도 테스트 통과, 직접 지정한 발음 주변 변동, 엔진이 미리 계산한 발음을 외부 렌더러가 그대로 쓰는지
- YIN 음높이: 톱니파 82~880Hz 오차 1% 이내, 무음·잡음은 무성음, 프레임 시간 위치
- 트루 피크: 표준 계수 표의 대칭, 임펄스 응답 값, 샘플 사이 피크 신호
- gender·velocity: OpenUtau 식 값, 가짜 ONNX acoustic 입력에 들어가는지, 학습 범위 없으면 오류, 체크포인트 .ds 시퀀스
- PyInstaller로 묶은 엔진(리눅스)에서 형태소 분석기 불러오기, 템포·형태소 규칙·gender/velocity 가 든 악보를
  DiffSinger(가짜)·ONNX(가짜) 트랙으로 렌더 확인
- 엔진에 잘못된 값을 넣어도 꺼지지 않고 오류로 답하는지 (명령 33개 × 잘못된 값 14가지)
- YIN: 직류 치우침이 있는 녹음의 조용한 구간은 무성음
- 커버 멜로디 추출: 합성한 노래 소리로 확인 — 같은 높이 반복 음 나누기, 넓은 비브라토(±0.6반음)는 한 음, 미끄러지며 이어 부른 두 음,
  음표 120개 중 115개 이상 시작 시간(±60ms)·높이 일치, 가사가 음표보다 많을 때(긴 음표 나누기)·적을 때(이어 부르기), 줄 = 소절 배정.
  가짜 Demucs·가짜 RMVPE·가짜 DiffSinger·가짜 ACE-Step 으로 커버 두 방식 전체 흐름 연결
- 뮤비 그림: 가짜 torch·diffusers·transformers 와 작은 진짜 ONNX 태거로 연결 확인 — 태거 입력(흰 바탕 정사각형, BGR, 0~255, 448),
  태그 분류(일반 0·캐릭터 4·등급 9)·기준값, 자세 태그 빼기, ControlNet Union 모드(선화 3·openpose 0), IP-Adapter Plus(ViT-H) 불러오기,
  그림 크기(64의 배수), 자세 뼈대 그림(OpenPose 색·순서, 눈으로 확인). diffusers 최신 코드(0.44.0.dev0)와 호출 인자 대조
- 뮤비 영상: 실제 ffmpeg 로 1920×1080 영상·소리·길이·ASS 자막 확인, LRC 읽기·쓰기, 가사 줄 ↔ 소절 시간, 장면 나누기
- Windows CI(GitHub Actions)에서 엔진 테스트, 엔진 실행 파일, 설치 파일 생성 성공
- **Windows 새 가상 머신에서 설치된 앱 시험** (CI 작업 `test-installed-app-windows`, windows-2022):
  빌드한 설치 파일을 조용히 설치(`/S`) → 설치된 앱을 Playwright(Electron)로 실행해 화면을 직접 조작 → 다시 실행 → 조용히 제거.
  가짜 AI 도구로 48가지 확인 (커버 4가지·뮤비 9가지 포함): 창 열림, 첫 실행(설정 없음)·묶인 엔진 연결, 설정 입력 후 도구 6개 준비, 가짜 마이크 녹음, RVC 학습,
  자동 라벨링, DiffSinger 설정·학습, 라벨 수정(형태소 규칙·YIN), 곡 만들기(생성→분리→내 목소리→믹스)·커버·LoRA 학습·사용,
  발음 보기(Kiwi), 템포 변화, 곡선 마우스 그리기, 빈 트랙 오류 알림, 키보드 복사·붙여넣기, 트랙 3개 렌더+반주 믹스,
  MIDI 내보내기, 화음 MIDI 가져오기, 프로젝트 저장·열기, 다시 실행 후 설정·작업 기록·결과 목록 복원, 화면·콘솔 오류 없음,
  제거 후 앱·엔진 파일 삭제. 결과 화면 캡처는 CI 결과물 `MYVOCAL-Studio-Windows-app-test` 에 있습니다.
- Electron 앱을 가상 화면(Xvfb)에서 실행해 엔진 연결, 각 탭 화면, 곡 만들기·악보 가창 버튼 → 결과 재생 목록까지 확인
  (커버 탭: 다시 부르기·멜로디 뽑아 악보로 열기·AI 커버(LoRA+원곡 반주), 뮤비 탭: 결과 보내기·사진 → 그림·여러 자세·미리보기·가사 시간·영상·재생
  — Windows 새 가상 머신 설치본 시험 48가지 모두 통과(CI, 2026-12-15),
  템포 넣기·빼기·표시, 스크롤해도 보이는 마디 줄 클릭, 곡선 칸 표시 범위·성별·속도, 발음 보기, 화음 MIDI → 트랙 추가·다시 가져오기,
  트랙별 합성 렌더, 곡 만들기, 자동 라벨링 → 라벨 수정 화면, 프로젝트 저장·열기 — 화면 오류·콘솔 오류 없음)

**안 한 것**:
- 실제 GPU에서 ACE-Step / Demucs / Applio / DiffSinger 모델 실행 (개발 환경에 GPU 없음)
- 사용자 PC(실기기) Windows에서 실행 — GitHub의 Windows 가상 머신(그래픽카드 없음)에서는 설치·실행·제거까지 확인
- 실제 OpenUtau 보이스뱅크·실제 MFA로 실행, 실제 노래 녹음으로 YIN 음높이 추정
- 실제 노래(반주가 섞였다 분리된 보컬, 리버브·화음 포함)로 커버 멜로디 추출 정확도, 실제 Applio RMVPE 실행
- 실제 SDXL·ControlNet·IP-Adapter·태거로 그림 생성 (그림 품질, 캐릭터가 닮는 정도, 12GB에서 걸리는 시간·메모리)
- Windows 에서 ffmpeg 가사 글꼴(맑은 고딕) 표시
- 실제 인증서로 코드 서명
- 음질, 한국어 발음 품질, 생성 속도
- 각 도구 명령어는 해당 저장소의 코드·문서를 읽고 맞췄지만, 도구 쪽 버전이 바뀌면 인자가 달라질 수 있습니다

테스트 실행: `cd studio/engine && pip install -r requirements.txt -r requirements-dev.txt && python -m unittest discover tests`

설치된 앱 시험 (직접 돌릴 때):
- Windows: `.\studio\test-windows-app.ps1 -Installer "<설치 파일.exe>" -Out <결과 폴더>` (python 에 numpy scipy soundfile pyyaml onnx onnxruntime 필요,
  설치·제거까지 함)
- 이미 설치했거나 묶은 앱으로만: `python studio/app/test/make_fakes.py --out <폴더>` 다음
  `cd studio/app && npm ci && node test/e2e.js --exe "<앱 실행 파일>" --fakes <폴더>/fakes.json --out <결과 폴더>`
