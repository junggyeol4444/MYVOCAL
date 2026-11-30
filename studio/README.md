# MYVOCAL Studio (Electron + 파이썬 엔진)

내 목소리로 노래하는 데스크탑 앱입니다. 기능은 두 가지입니다.

- **A. 곡 만들기 (Suno 방식)**: 스타일 설명 + 가사 → ACE-Step 1.5가 반주와 보컬이 있는 곡을 생성 → Demucs로 보컬/반주 분리 → RVC(Applio)로 보컬을 내 목소리로 변환 → 반주와 다시 합치기
  - 커버(기존 곡을 다른 스타일로), 부분 다시 만들기(지정 구간만 새로)도 지원
- **B. 악보 가창 (보컬로이드 방식)**: 피아노롤에 음표 + 한글 가사 입력 →
  1. DiffSinger 체크포인트(직접 학습한 모델)로 합성, 또는
  2. OpenUtau용 DiffSinger 보이스뱅크(ONNX)로 앱 안에서 바로 합성, 또는
  3. 다른 프로그램에서 렌더한 가이드 보컬 WAV 사용
  → (선택) RVC로 내 목소리로 변환 → (선택) 반주와 합치기 (보컬 시작 위치 지정 가능)
- 곡 스타일 학습: 내가 고른 곡들로 ACE-Step LoRA 또는 LoKr(실험적) 학습 → 곡 만들기에서 선택
- 여러 보컬 트랙 (화음·코러스): 트랙별 음소거·솔로·음량·좌우·목소리(RVC)·합성 방식(DiffSinger/보이스뱅크/가이드 WAV), 다른 트랙 음표를 흐리게 표시
- 곡선 편집: 음높이 편차(곡선 칸 ±2반음, 피아노롤 위 직접 그리기 ±12반음)·비브라토(음표별)·에너지·숨소리·유성음·긴장·표현력
- 마무리: 보컬 EQ·압축·리버브, 음량 맞춤(LUFS)·트루 피크 리미터
- 작업 진행률: 도구 출력의 진행 막대(퍼센트)·에폭 n/m 을 읽어 단계 안에서도 표시
- 악보 가져오기: MIDI(.mid, 가사 메타 이벤트 포함), OpenUtau 프로젝트(.ustx)
- 음표별 발음 직접 지정, 띄어쓰기로 단어 경계 지정 (단어 경계 음운 규칙)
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
    korean_g2p.py    한글 → 음소 변환, 음운 변동, DiffSinger 한국어 사전 생성
    onnx_voicebank.py OpenUtau DiffSinger ONNX 보이스뱅크 렌더러 (runners/onnx_runner.py 로 실행)
    labeling.py      MFA 자동 라벨링 → transcriptions.csv, 라벨 확인·수정
    score_import.py  MIDI / USTX 가져오기
    curves.py        곡선(음높이 편차·비브라토·variance 곡선) 읽기·적용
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

엔진 묶는 방식으로 PyInstaller(onedir)를 고른 이유: 파이썬·패키지가 한 폴더에 들어가 바로 실행되고,
Windows 임베디드 파이썬처럼 `._pth`·pip 설정을 따로 맞출 필요가 없습니다. 러너(`runners/*.py`)와 러너가 쓰는 모듈은
각 AI 도구의 파이썬이 읽어야 해서 .py 원본 그대로 함께 넣습니다.

## 사용 순서

1. **내 목소리** 탭에서 녹음 (데이터셋 폴더에 WAV로 저장됨)
2. 같은 탭에서 **RVC 학습** → 끝나면 목소리 모델 목록에 나옴
3. **곡 만들기** 탭: 스타일/가사 입력 → 목소리 모델 선택 → 곡 만들기
4. **악보 가창** 탭: 피아노롤에 음표 입력 → 가사 넣기 → 가창 만들기
5. 진행 상황과 로그는 **작업** 탭, 결과 파일은 각 탭과 "폴더 열기"

## 자동 라벨링 (DiffSinger 학습 데이터)

"내 목소리" 탭에서 녹음 파일마다 가사를 넣고 "자동 라벨링 (MFA)" → `transcriptions.csv`(ph_seq, ph_dur, ph_num, note_seq, note_dur) 생성 → "설정 파일 만들기" → "학습 시작".

- 도구로 **Montreal Forced Aligner의 `mfa train`** 을 골랐습니다. MFA는 공식 한국어 정렬 모델이 있지만 MFA 고유 음소 체계라서
  DiffSinger 사전과 맞지 않습니다. 그래서 이 앱의 한국어 음소 사전으로 사용자 녹음에 직접 학습하면서 정렬 결과를 받습니다.
  SOFA(노래용 정렬기)는 한국어 공개 모델을 찾지 못했습니다.
- 녹음이 적으면 정렬이 부정확할 수 있습니다. "라벨 수정" 탭에서 파형을 보며 경계를 고칠 수 있고, 저장하면 ph_num·음표를 다시 계산합니다.
- 음높이(note_seq)는 간단한 자기상관 방식으로 추정합니다. variance 모델 학습 전에 확인하세요.

## OpenUtau 보이스뱅크(ONNX) 렌더

OpenUtau 소스의 DiffSinger 렌더러 입력 규칙을 옮겼습니다. 지원: acoustic + 보코더, 다국어, 다화자, variance(energy/breathiness 등) 예측,
음소 길이 예측(dsdur/), 음높이 예측(dspitch/).
- 가사 → 음소는 보이스뱅크의 `dsdur/dsdict-ko.yaml`(없으면 다른 폴더의 dsdict) 한글 음절 항목을 씁니다. 음운 변동 적용 후 발음으로 찾습니다.
- 길이 예측은 OpenUtau처럼 예측한 길이를 음표 시작 위치에 맞춰 늘이고 줄입니다. 화면에서 끄거나, 보이스뱅크에 모델이 없으면 규칙 방식으로 배분합니다.
- 음높이 예측도 끄거나 모델이 없으면 악보 음높이를 부드럽게 이은 곡선을 씁니다.
- 곡선: 음높이 편차·비브라토는 예측(또는 악보) 음높이에 더하고, 에너지·숨소리·유성음·긴장은 OpenUtau와 같은 방식
  (예측값 + 곡선값×12/100, 긴장은 /20)으로 variance 예측값에 더합니다. 표현력은 음높이 예측 모델에 넣습니다.
- 악보가 0초 근처에서 시작해도 앞 쉼을 0초 이전까지 두고 렌더한 뒤 앞부분을 잘라내서, 자음으로 시작하는 첫 음표도 길이 예측을 씁니다.
- 보이스뱅크에 `dsvocoder/` 가 없으면 설정에서 보코더 폴더(OpenUtau의 Dependencies 안 보코더 폴더)를 지정하세요.

## 곡선 편집

악보 화면 아래 곡선 레인에서 그립니다 (왼쪽 끌기: 그리기, 오른쪽 끌기: 지우기). 그린 구간에만 값이 저장되고 나머지는 기본값입니다.

| 곡선 | 범위 | 쓰이는 곳 |
|---|---|---|
| 음높이 편차 | ±2반음 | DiffSinger(.ds)·ONNX 모두 |
| 비브라토 (음표별: 깊이·속도·시작) | 깊이 0~2반음, 3~10Hz | DiffSinger(.ds)·ONNX 모두 |
| 에너지·숨소리·유성음·긴장 | -100~100 | ONNX 보이스뱅크에서 acoustic이 그 값을 받고 variance 모델이 있을 때 |
| 표현력 | 0~100 | ONNX 보이스뱅크의 음높이 예측 모델이 표현력 입력을 받을 때 |

DiffSinger 체크포인트(.ckpt) 경로: variance 모델을 쓰면 energy·breathiness·voicing·tension 예측도 요청하고
(모델이 예측하도록 학습되지 않은 항목은 DiffSinger가 무시), 예측된 값에 곡선을 OpenUtau 방식으로 더합니다.
적용하지 못한 곡선은 작업 로그에 표시됩니다. variance 모델이 없으면 음높이 편차·비브라토만 반영됩니다.

## 여러 보컬 트랙

악보 화면 위 트랙 칸에서 트랙을 추가하고 "편집"으로 바꿔 가며 음표를 넣습니다. 가창 만들기를 누르면 켜진 트랙을 하나씩 렌더하고
(트랙마다 목소리(RVC) 변환 가능) 반주와 함께 음량·좌우 위치대로 합칩니다.
트랙 칸 아래 "트랙 합성"에서 편집 중인 트랙의 합성 방식·모델(DiffSinger 체크포인트, 보이스뱅크 폴더, 가이드 WAV)을 따로 정할 수 있고,
비워 두면 아래 "가창 만들기"의 공통 설정을 따릅니다.

## 마무리 (믹싱·마스터링)

- 보컬: 저역 정리(80Hz 하이패스), 선명하게(3kHz +3dB), 압축(약: -20dB 3:1 / 강: -24dB 5:1), 리버브(합성 잔향 약 1.6초)
- 결과: ITU-R BS.1770 통합 음량(pyloudnorm)으로 목표 LUFS에 맞춘 뒤 리미터.
  트루 피크는 4배 오버샘플링으로 추정하고, 넘으면 리미터를 다시 맞춥니다 (오버샘플링 필터가 표준 계수와 똑같지는 않아 근사값).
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
  - 이어진 음표끼리만 적용되고 쉼표에서 끊깁니다.
  - 가사를 띄어 써서 넣으면 단어 경계로 표시됩니다. 경계 뒤가 모음이면 받침을 대표음으로 바꾼 뒤 넘깁니다 (맛 없다 → 마덥따, 닭 앞에 → 다가페).
  - 규칙으로 안 되는 곳은 음표별 "발음 직접 지정"을 쓰면 그 발음 그대로 부릅니다 (그 음절과 앞뒤 음절 사이에는 변동을 적용하지 않음).
- DiffSinger 학습에는 노래 녹음별 음소 위치 라벨(`transcriptions.csv`)이 필요합니다. 라벨링은 MakeDiffSinger 등 별도 도구로 해야 하며,
  이 앱은 한국어 사전·설정 파일 생성과 binarize/train 실행만 합니다. 라벨에 쓰는 음소는 이 앱 사전과 같은 이름이어야 합니다.

## 검증한 것 / 안 한 것

검증한 것 (이 저장소의 테스트 — 엔진 36개):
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
- Windows CI(GitHub Actions)에서 엔진 테스트, 엔진 실행 파일, 설치 파일 생성 성공
- Electron 앱을 가상 화면(Xvfb)에서 실행해 엔진 연결, 각 탭 화면, 곡 만들기·악보 가창 버튼 → 결과 재생 목록까지 확인

**안 한 것**:
- 실제 GPU에서 ACE-Step / Demucs / Applio / DiffSinger 모델 실행 (개발 환경에 GPU 없음)
- Windows 실기기 실행, Windows 설치 파일 생성 (Windows CI 설정은 넣었지만 결과는 GitHub Actions에서 확인 필요)
- 실제 OpenUtau 보이스뱅크·실제 MFA로 실행
- 음질, 한국어 발음 품질, 생성 속도
- 각 도구 명령어는 해당 저장소의 코드·문서를 읽고 맞췄지만, 도구 쪽 버전이 바뀌면 인자가 달라질 수 있습니다

테스트 실행: `cd studio/engine && pip install -r requirements.txt -r requirements-dev.txt && python -m unittest discover tests`
