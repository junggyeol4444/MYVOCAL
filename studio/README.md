# MYVOCAL Studio (Electron + 파이썬 엔진)

내 목소리로 노래하는 데스크탑 앱입니다. 기능은 두 가지입니다.

- **A. 곡 만들기 (Suno 방식)**: 스타일 설명 + 가사 → ACE-Step 1.5가 반주와 보컬이 있는 곡을 생성 → Demucs로 보컬/반주 분리 → RVC(Applio)로 보컬을 내 목소리로 변환 → 반주와 다시 합치기
- **B. 악보 가창 (보컬로이드 방식)**: 피아노롤에 음표 + 한글 가사 입력 →
  1. DiffSinger 모델로 가창 합성 (직접 학습한 모델이나 가지고 있는 체크포인트), 또는
  2. OpenUtau 같은 다른 프로그램에서 렌더한 가이드 보컬 WAV 사용
  → (선택) RVC로 내 목소리로 변환 → (선택) 반주와 합치기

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
    korean_g2p.py    한글 → 음소 변환, DiffSinger 한국어 사전 생성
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
6. **앱 실행**
   ```
   cd studio\app
   npm install
   npm start
   ```
   처음 실행 시 설정 탭에서 엔진용 python 경로를 넣고 "적용 후 재시작" → 도구 경로 입력 → "저장" → "도구 확인".
   설치 파일 만들기: `npm run dist`

## 사용 순서

1. **내 목소리** 탭에서 녹음 (데이터셋 폴더에 WAV로 저장됨)
2. 같은 탭에서 **RVC 학습** → 끝나면 목소리 모델 목록에 나옴
3. **곡 만들기** 탭: 스타일/가사 입력 → 목소리 모델 선택 → 곡 만들기
4. **악보 가창** 탭: 피아노롤에 음표 입력 → 가사 넣기 → 가창 만들기
5. 진행 상황과 로그는 **작업** 탭, 결과 파일은 각 탭과 "폴더 열기"

## 한국어 관련

- ACE-Step 1.5는 가사 언어 코드에 `ko`가 있습니다 (코드의 `VALID_LANGUAGES`에서 확인). 실제 한국어 발음 품질은 직접 들어봐야 압니다.
- DiffSinger 저장소에는 한국어 사전이 없습니다. 이 앱의 `korean_g2p.py`가 한글 음절 11,172자 전체에 대한 사전을 만듭니다.
  - 초성 / 모음(이중모음 포함 하나로) / 받침 대표음 7개(K N T L M P NG) 방식
  - **연음·경음화·비음화 같은 음운 변동은 처리하지 않습니다.** 소리 나는 대로 적으면 됩니다 (예: 먹어 → 머거)
- DiffSinger 학습에는 노래 녹음별 음소 위치 라벨(`transcriptions.csv`)이 필요합니다. 라벨링은 MakeDiffSinger 등 별도 도구로 해야 하며,
  이 앱은 한국어 사전·설정 파일 생성과 binarize/train 실행만 합니다. 라벨에 쓰는 음소는 이 앱 사전과 같은 이름이어야 합니다.

## 검증한 것 / 안 한 것

검증한 것 (이 저장소의 테스트):
- `studio/engine/tests/` — 실제 AI 모델 대신 **가짜 도구**(같은 명령줄 인자를 받는 스크립트)로 전체 흐름 연결 확인:
  녹음 저장 → RVC 학습 → 곡 생성 → 분리 → 변환 → 믹스 / 악보 → .ds → variance → acoustic → 믹스 / 설정 생성 → 학습, 작업 취소, 통신
- 한글 음소 변환, .ds 형식(음소 수·길이 합계·ph_num), MIDI 파일, 믹스
- Electron 앱을 가상 화면(Xvfb)에서 실행해 엔진 연결, 각 탭 화면, 곡 만들기·악보 가창 버튼 → 결과 재생 목록까지 확인

**안 한 것**:
- 실제 GPU에서 ACE-Step / Demucs / Applio / DiffSinger 모델 실행 (개발 환경에 GPU 없음)
- Windows 실기기 실행, 설치 파일(`npm run dist`) 생성
- 음질, 한국어 발음 품질, 생성 속도
- 각 도구 명령어는 해당 저장소의 코드·문서를 읽고 맞췄지만, 도구 쪽 버전이 바뀌면 인자가 달라질 수 있습니다

테스트 실행: `cd studio/engine && python -m unittest discover tests`
