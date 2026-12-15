// MYVOCAL Studio 앱 시험: 설치된(또는 묶은) 앱을 실행해서 화면을 직접 조작하며 기능 전체를 확인합니다.
// 실제 AI 모델 대신 make_fakes.py 가 만든 가짜 도구를 씁니다 (같은 명령줄 인자·입출력 형식).
// 사용: node test/e2e.js --exe <앱 실행 파일> --fakes <fakes.json> --out <결과 폴더>
// 결과: <결과 폴더>/e2e-result.json, 화면 캡처 PNG. 실패가 하나라도 있으면 종료 코드 1.
const { _electron: electron } = require('playwright-core');
const fs = require('fs');
const path = require('path');

const args = {};
for (let i = 2; i < process.argv.length; i += 2) args[process.argv[i].replace(/^--/, '')] = process.argv[i + 1];
if (!args.exe || !args.fakes || !args.out) {
  console.error('사용: node test/e2e.js --exe <앱 실행 파일> --fakes <fakes.json> --out <결과 폴더>');
  process.exit(2);
}
const fk = JSON.parse(fs.readFileSync(args.fakes, 'utf-8'));
fs.mkdirSync(args.out, { recursive: true });

const results = [];
const consoleErrors = [];
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
function check(name, ok, info) {
  results.push({ name, ok: !!ok, info: info === undefined ? '' : info });
  console.log(`${ok ? 'OK  ' : 'FAIL'} ${name}${info === undefined ? '' : ' — ' + (typeof info === 'string' ? info : JSON.stringify(info))}`);
}

async function launch() {
  const env = { ...process.env, PYTHONPATH: fk.pythonpath };
  delete env.MYVOCAL_PYTHON;                    // 설치본에 묶인 엔진 실행 파일을 쓰게
  delete env.ELECTRON_RUN_AS_NODE;
  const app = await electron.launch({
    executablePath: args.exe,
    args: ['--use-fake-device-for-media-stream', '--use-fake-ui-for-media-stream',      // 가짜 마이크
      // CI 가상 머신에서 창이 가려졌다고 판단되면 화면 갱신이 멈추지 않게
      '--disable-features=CalculateNativeWinOcclusion', '--disable-backgrounding-occluded-windows',
      '--disable-renderer-backgrounding', '--disable-background-timer-throttling'],
    env,
    timeout: 120000,
  });
  const page = await app.firstWindow();
  await app.evaluate(({ BrowserWindow }) => { const w = BrowserWindow.getAllWindows()[0]; w.show(); w.focus(); w.moveTop(); });
  page.on('console', (m) => { if (m.type() === 'error' || m.type() === 'warning') consoleErrors.push(`${m.type()}: ${m.text()}`); });
  page.on('pageerror', (e) => consoleErrors.push('pageerror: ' + e.message));
  return { app, page };
}

async function waitFor(page, fn, arg, timeoutMs = 60000) {
  const t0 = Date.now();
  while (Date.now() - t0 < timeoutMs) {
    const v = await page.evaluate(fn, arg).catch(() => null);
    if (v) return v;
    await sleep(500);
  }
  return null;
}

// 버튼을 눌러 새로 생긴 작업이 끝날 때까지 기다림 -> 작업 정보
async function runJob(page, action, timeoutSec = 240) {
  const before = await page.evaluate(() => Object.keys(state.jobs));
  await action();
  return waitFor(page, (b) => {
    const j = Object.values(state.jobs).find((x) => !b.includes(x.id));
    return j && ['done', 'failed', 'cancelled'].includes(j.status) ? j : null;
  }, before, timeoutSec * 1000);
}

const tab = async (page, name) => { await page.click(`#tabs button[data-tab=${name}]`); await sleep(600); };
const shot = async (page, name) => { await page.screenshot({ path: path.join(args.out, name + '.png'), fullPage: false }); };
const setValue = (page, sel, v) => page.evaluate(([s, val]) => {
  const e = document.querySelector(s);
  e.value = val;
  e.dispatchEvent(new Event('input'));
  e.dispatchEvent(new Event('change'));
}, [sel, v]);
const jobDesc = (j) => (j ? `${j.status}${j.error ? ': ' + j.error.slice(0, 300) : ''}` : '시간 초과');

let current = null;     // 예외 때 상태를 남기려고
async function diagnose() {
  if (!current) return;
  const { app, page } = current;
  const info = {};
  try {
    info.window = await app.evaluate(({ BrowserWindow }) => {
      const w = BrowserWindow.getAllWindows()[0];
      return w ? { visible: w.isVisible(), minimized: w.isMinimized(), focused: w.isFocused(), bounds: w.getBounds() } : null;
    });
  } catch (e) { info.windowError = String(e); }
  try {
    info.page = await page.evaluate(async () => {
      const b = document.querySelector('#tabs button[data-tab=settings]');
      const r1 = b ? b.getBoundingClientRect().toJSON() : null;
      const frame = await Promise.race([new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(() => r(true)))),
        new Promise((r) => setTimeout(() => r(false), 3000))]);
      const r2 = b ? b.getBoundingClientRect().toJSON() : null;
      return { visibility: document.visibilityState, inner: [innerWidth, innerHeight], header: document.querySelector('header').getBoundingClientRect().height,
        rafRuns: frame, rect1: r1, rect2: r2 };
    });
  } catch (e) { info.pageError = String(e); }
  try { await page.screenshot({ path: path.join(args.out, '99-error.png'), timeout: 10000 }); } catch (e) { info.shotError = String(e).slice(0, 200); }
  check('예외 때 창 상태 기록', true, info);
}

async function firstRun() {
  const { app, page } = await launch();
  current = { app, page };
  const st0 = await page.evaluate(() => ({ visibility: document.visibilityState, inner: [innerWidth, innerHeight] }));
  check('창 열림', st0.visibility === 'visible', st0);
  const userData = await app.evaluate(({ app: a }) => a.getPath('userData'));
  const fresh = !fs.existsSync(path.join(userData, 'data', 'settings.json'));
  check('설치 후 첫 실행 (설정 파일 없는 상태)', fresh, userData);
  const status = await waitFor(page, () => {
    const t = document.getElementById('engine-status').textContent;
    return t.includes('엔진 연결됨') ? t : null;
  }, null, 120000);
  check('묶인 엔진 실행·연결', !!status, status || await page.textContent('#engine-status'));
  const launchInfo = await page.evaluate(() => api.launcher());
  check('설치본 엔진 실행 파일 사용', !!launchInfo.bundled && launchInfo.running === launchInfo.bundled, launchInfo);

  // 설정: 처음엔 도구가 모두 "확인 필요" -> 경로 넣고 저장 -> 모두 "준비됨"
  await tab(page, 'settings');
  await page.click('#settings-check');
  await sleep(1500);
  const before = await page.$$eval('#tools-report .title', (els) => els.map((e) => e.textContent));
  // 뮤비 그림 도구는 기본값(ControlNet·IP-Adapter 이름)이 있어도 python·그림 모델이 비어 있으면 "확인 필요"
  check('첫 실행 도구 확인: 아직 설정 안 됨', before.length === 8 && before.every((t) => t.includes('확인 필요')), before);
  const py = fk.python;
  const fill = { 'acestep-python': py, 'acestep-root': fk.acestep_root, 'demucs-python': py, 'applio-python': py,
    'applio-root': fk.applio_root, 'diffsinger-python': py, 'diffsinger-root': fk.diffsinger_root, 'onnx-python': py,
    'onnx-device': 'cpu', 'mfa-command': fk.mfa, 'imagegen-python': py, 'imagegen-checkpoint': fk.checkpoint,
    'imagegen-tagger': fk.tagger, 'imagegen-device': 'cpu', 'ffmpeg-command': fk.ffmpeg };
  for (const [k, v] of Object.entries(fill)) await page.fill(`#set-${k}`, v);
  await page.click('#settings-save');
  await sleep(2500);
  const after = await page.$$eval('#tools-report .title', (els) => els.map((e) => e.textContent));
  check('설정 저장 후 도구 8개 모두 준비됨', after.length === 8 && after.every((t) => t.includes('준비됨')), after);
  await shot(page, '01-settings');

  // ---------------- 내 목소리 ----------------
  await tab(page, 'voice');
  await page.fill('#rec-dataset', 'mic');
  await page.click('#rec-start');
  await sleep(2500);
  const recStarted = await page.evaluate(() => $('rec-start').disabled);
  await page.click('#rec-stop');
  const rec = await waitFor(page, () => {
    const t = document.getElementById('datasets').textContent;
    return t.includes('mic') ? t : null;
  }, null, 20000);
  check('가짜 마이크로 녹음 → 데이터셋 저장', recStarted && !!rec, rec || '녹음 실패');

  await page.fill('#rvc-name', 'e2evoice');
  await setValue(page, '#rvc-dataset', fk.rec);
  await setValue(page, '#rvc-epochs', '2');
  let j = await runJob(page, () => page.click('#rvc-train'));
  check('RVC 목소리 학습 (Applio)', j && j.status === 'done', jobDesc(j));
  const voices = await waitFor(page, () => (state.voices.length ? state.voices.map((v) => v.name) : null), null, 15000);
  check('학습한 목소리가 목록에 나옴', voices && voices.includes('e2evoice'), voices);

  await setValue(page, '#label-dataset', fk.rec);
  j = await runJob(page, () => page.click('#label-run'));
  check('자동 라벨링 (MFA)', j && j.status === 'done' && j.result.items === 3, jobDesc(j));
  const raw = await page.inputValue('#ds-raw');
  check('라벨 폴더가 DiffSinger 학습 칸에 들어감', !!raw, raw);
  await page.click('#ds-config');
  const cfg = await waitFor(page, () => document.getElementById('ds-config-out').dataset.config || null, null, 15000);
  check('DiffSinger 설정·사전 만들기', !!cfg, cfg);
  await page.fill('#ds-exp', 'e2eds');
  j = await runJob(page, () => page.click('#ds-train'));
  check('DiffSinger 학습', j && j.status === 'done', jobDesc(j));
  await shot(page, '02-voice');

  // ---------------- 라벨 수정 ----------------
  await tab(page, 'labels');
  await setValue(page, '#lab-raw', raw);
  await page.click('#lab-load');
  const ph = await waitFor(page, () => (labEd.data ? labEd.data.ph_seq.join(' ') : null), null, 20000);
  check('라벨 불러오기 (신고 가다 → 형태소 규칙으로 신꼬가다)', ph && ph.includes('kk'), ph);
  const f0 = await page.evaluate(() => (labEd.data ? [labEd.data.f0_offset, labEd.data.f0.filter((v) => v > 0).length, labEd.data.f0.length] : null));
  check('YIN 음높이 곡선', f0 && f0[0] === 0 && f0[1] > f0[2] * 0.8, f0);
  await page.click('#lab-next');
  const ph2 = await waitFor(page, (prev) => (labEd.data && labEd.data.ph_seq.join(' ') !== prev ? labEd.data.ph_seq.join(' ') : null), ph, 20000);
  check('다음 라벨 (없어 → 업써)', ph2 && ph2.includes('ss'), ph2);
  await page.click('#lab-save');
  await sleep(1500);
  await shot(page, '03-labels');

  // ---------------- 곡 만들기 ----------------
  await tab(page, 'song');
  await page.fill('#song-caption', 'korean ballad, piano');
  await page.fill('#song-lyrics', '[verse]\n신고 가다');
  await page.fill('#song-duration', '20');
  const vIdx = await page.evaluate(() => String(state.voices.findIndex((v) => v.name === 'e2evoice')));
  await setValue(page, '#song-voice', vIdx);
  j = await runJob(page, () => page.click('#song-run'));
  check('곡 만들기: 생성 → 보컬 분리 → 내 목소리 변환 → 믹스', j && j.status === 'done' && j.result && j.result.final, jobDesc(j));
  await setValue(page, '#song-task', 'cover');
  await setValue(page, '#song-src', fk.src);
  j = await runJob(page, () => page.click('#song-run'));
  check('곡 만들기: 커버', j && j.status === 'done', jobDesc(j));
  await setValue(page, '#song-task', 'text2music');

  await page.fill('#lora-name', 'e2estyle');
  await setValue(page, '#lora-folder', fk.songs);
  await page.fill('#lora-epochs', '2');
  j = await runJob(page, () => page.click('#lora-train'));
  check('곡 스타일 학습 (LoRA)', j && j.status === 'done', jobDesc(j));
  const lora = await waitFor(page, () => [...document.querySelectorAll('#song-lora option')].map((o) => o.value).find((v) => v.includes('e2estyle')) || null, null, 15000);
  check('학습한 스타일이 목록에 나옴', !!lora, lora);
  if (lora) {
    await setValue(page, '#song-lora', lora);
    j = await runJob(page, () => page.click('#song-run'));
    check('곡 만들기: 학습한 스타일 사용', j && j.status === 'done', jobDesc(j));
  }
  const songResults = await page.$$eval('#song-results > .item', (els) => els.length).catch(() => 0);
  await shot(page, '04-song');

  // ---------------- 악보 가창 ----------------
  await tab(page, 'score');
  await page.fill('#score-lyrics', '신고 가다');
  await page.click('#score-apply-lyrics');
  await page.click('#score-pron');
  const pron = await waitFor(page, () => (!document.getElementById('pron-view').hidden ? document.getElementById('pron-view').textContent : null), null, 20000);
  check('발음 보기: 형태소 분석기(Kiwi)로 신꼬 가다', pron && pron.includes('신꼬') && pron.includes('Kiwi'), pron);
  await page.evaluate(() => { roll.cursorBeat = 2; });
  await page.fill('#tempo-bpm', '80');
  await page.click('#tempo-add');
  check('템포 변화 넣기', JSON.stringify(await page.evaluate(() => roll.tempos)) === '[[2,80]]', await page.evaluate(() => roll.tempos));
  // 곡선 칸에 성별 곡선 그리기 (마우스로)
  await setValue(page, '#curve-name', 'gender');
  await page.locator('#curve-lane').scrollIntoViewIfNeeded();
  const box = await page.locator('#curve-lane').boundingBox();
  await page.mouse.move(box.x + 60, box.y + 40);
  await page.mouse.down();
  await page.mouse.move(box.x + 300, box.y + 50, { steps: 8 });
  await page.mouse.up();
  check('곡선 칸에 마우스로 그리기', await page.evaluate(() => (roll.curves.gender || []).length > 2), await page.evaluate(() => (roll.curves.gender || []).length));
  // 트랙: 메인(DiffSinger) 음표를 키보드로 복사해 새 트랙(OpenUtau 보이스뱅크)·(가이드 WAV)에 붙여넣기
  await page.evaluate(() => refreshDiffSinger());
  await sleep(800);
  await page.click('input[name=score-engine][value=diffsinger]');
  await setValue(page, '#score-acoustic', 'myexp');
  await page.focus('#pianoroll');
  await page.keyboard.press('Control+A');
  await page.keyboard.press('Control+C');
  await page.click('#track-add');
  // 빈 트랙이 있으면 렌더 전에 오류 알림 (콘솔 오류 없이)
  await page.click('#score-run');
  const alert = await waitFor(page, () => [...document.querySelectorAll('body > .err.panel')].map((x) => x.textContent).join(' | ') || null, null, 15000);
  check('빈 트랙으로 렌더 → 오류 알림', alert && alert.includes('음표는'), alert);
  await page.evaluate(() => document.querySelectorAll('body > .err.panel').forEach((x) => x.remove()));
  const pasteAtZero = async () => {
    await page.evaluate(() => document.getElementById('pianoroll-wrap').scrollIntoView({ block: 'start' }));
    await sleep(200);
    const wr = await page.locator('#pianoroll-wrap').boundingBox();
    await page.mouse.click(wr.x + 46 + 3, wr.y + 8);          // 위쪽 마디 줄 맨 앞 클릭 = 커서 0박
    await page.focus('#pianoroll');
    await page.keyboard.press('Control+V');
    return page.evaluate(() => roll.sorted().map((n) => `${n.start}:${n.lyric}`).join(' '));
  };
  const pasted = await pasteAtZero();
  check('키보드 복사·붙여넣기로 새 트랙에 음표', pasted === '0:신 1:고 2:가 3:다', pasted);
  await setValue(page, '#ts-engine', 'onnx');
  await setValue(page, '#ts-voicebank', fk.voicebank);
  await page.click('#track-add');
  await pasteAtZero();
  await setValue(page, '#ts-engine', 'guide');
  await setValue(page, '#ts-guide-wav', fk.guide);
  await page.evaluate(() => switchTrack(0));
  await setValue(page, '#score-acc', fk.acc);
  j = await runJob(page, () => page.click('#score-run'));
  check('악보 가창: 트랙 3개(DiffSinger·보이스뱅크·가이드) 렌더 + 반주 믹스', j && j.status === 'done' && j.result && j.result.tracks && j.result.tracks.length === 3, jobDesc(j));
  const outDir = j && j.result ? j.result.folder : '';
  // MIDI 내보내기 (저장 창 대신 엔진 호출) 후 가져오기 왕복
  const midPath = path.join(args.out, 'e2e-score.mid');
  await page.evaluate((p) => call('score.export_midi', { score: scoreData(), path: p }), midPath);
  check('MIDI 내보내기', fs.existsSync(midPath));
  // 화음 MIDI 가져오기 -> 화음 트랙
  const nTracks = await page.evaluate(() => state.tracks.length);
  await page.evaluate((p) => { importPath = p; return importScore(null); }, fk.chord_mid);
  await sleep(800);
  const tracksAfter = await page.evaluate(() => state.tracks.map((t) => t.name));
  check('화음 MIDI 가져오기 → 화음 트랙 2개 추가', tracksAfter.length === nTracks + 2, tracksAfter);
  // 프로젝트 저장·열기 (저장 창 대신 같은 함수)
  const projPath = path.join(args.out, 'e2e.myvocal');
  await page.evaluate((p) => api.writeText(p, JSON.stringify(collectProject(), null, 1)), projPath);
  await page.evaluate(async (p) => applyProject(JSON.parse(await api.readText(p))), projPath);
  await sleep(500);
  const reopened = await page.evaluate(() => state.tracks.length);
  check('프로젝트 저장 → 열기', fs.existsSync(projPath) && reopened === tracksAfter.length, { tracks: reopened });
  await page.evaluate(() => { roll.play(); });
  await sleep(800);
  await page.evaluate(() => roll.stop());
  await shot(page, '05-score');

  // ---------------- 커버 ----------------
  await tab(page, 'cover');
  await setValue(page, '#cover-src', fk.src);
  await page.fill('#cover-lyrics', '라라');
  const coverAcoustic = await waitFor(page, () => document.querySelector('#cover-acoustic').options.length > 0, null, 15000);
  check('커버: DiffSinger 모델 목록', !!coverAcoustic);
  await setValue(page, '#cover-voice', vIdx);
  j = await runJob(page, () => page.click('#cover-run'));
  check('커버: 다시 부르기 (분리 → RMVPE 멜로디 → DiffSinger → 내 목소리 → 원곡 반주)',
    j && j.status === 'done' && j.result && j.result.final && j.result.score.notes.length > 0, jobDesc(j));
  j = await runJob(page, () => page.click('#cover-extract'));
  const extracted = await waitFor(page, () => (document.querySelector('#tab-score').classList.contains('active')
    && roll.notes.length > 0 && document.querySelector('#score-acc').value) ? roll.notes.map((n) => n.lyric).join('') : null, null, 15000);
  check('커버: 멜로디만 뽑아서 악보 가창 탭에 열기 (반주 칸 채움)', j && j.status === 'done' && extracted === '라라', extracted || jobDesc(j));
  await tab(page, 'cover');
  await page.click('input[name=cover-method][value=acestep]');
  await page.fill('#cover-caption', 'acoustic ballad');
  await page.check('#cover-keep-acc');
  if (lora) await setValue(page, '#cover-lora', lora);
  j = await runJob(page, () => page.click('#cover-run'));
  check('커버: AI 커버 (내 스타일 LoRA + 내 목소리 + 원곡 반주)', j && j.status === 'done' && j.result && j.result.original, jobDesc(j));
  await shot(page, '06-cover');

  // ---------------- 뮤비 ----------------
  // 커버 결과의 "뮤비 만들기로 보내기" -> 노래·가사가 뮤비 탭에 들어감
  await tab(page, 'cover');
  await page.click('#cover-results .item button:has-text("뮤비 만들기로 보내기")');
  await sleep(800);
  const sent = await page.evaluate(() => ({ audio: $('mv-audio').value, tab: document.querySelector('#tab-mv').classList.contains('active') }));
  check('뮤비: 커버 결과를 뮤비 탭으로 보내기', sent.tab && sent.audio.endsWith('.wav'), sent);
  const nPoses = await waitFor(page, () => document.querySelectorAll('.mv-pose').length, null, 15000);
  check('뮤비: 자세 목록', nPoses >= 8, nPoses);
  await page.evaluate((p) => { MV.photos = [p]; }, fk.photo);
  j = await runJob(page, () => page.click('#mv-stylize'));
  const refSet = await page.evaluate(() => $('mv-ref').value);
  check('뮤비: 사람 사진 → 그림', j && j.status === 'done' && j.result.images.length === 1 && refSet === j.result.images[0], jobDesc(j));
  await page.check('#mv-closeup');
  j = await runJob(page, () => page.click('#mv-draw'));
  check('뮤비: 그림 분석 → 여러 자세 그림 (자세 6 + 상반신 6)', j && j.status === 'done' && j.result.images.length === 12
    && (j.result.tags || '').includes('long hair'), jobDesc(j));
  const thumbs = await waitFor(page, () => {
    const imgs = [...document.querySelectorAll('#mv-gallery img')];
    return imgs.length === 13 && imgs.every((i) => i.complete && i.naturalWidth > 0) ? imgs.length : null;
  }, null, 15000);
  check('뮤비: 만든 그림이 목록에 보임 (미리보기 그림 불러짐)', thumbs === 13, thumbs);
  await setValue(page, '#mv-audio', fk.acc);          // 6초 노래 (장면 여러 개 시험)
  await page.fill('#mv-lyrics', '[verse]\n첫 줄 가사\n둘째 줄');
  await setValue(page, '#mv-f0', 'yin');
  j = await runJob(page, () => page.click('#mv-timing-run'));
  const nLines = await waitFor(page, () => document.querySelectorAll('#mv-lines .line').length || null, null, 10000);
  check('뮤비: 가사 시간 자동 맞추기 → 줄 표', j && j.status === 'done' && nLines === 2, jobDesc(j));
  await page.fill('#mv-title', '시험 노래');
  await page.fill('#mv-per', '2');
  j = await runJob(page, () => page.click('#mv-run'), 600);
  check('뮤비: 영상 만들기 (그림 13장 + 가사 + 파형)', j && j.status === 'done' && j.result.video && j.result.scenes >= 2, jobDesc(j));
  const vid = await waitFor(page, () => {
    const v = document.querySelector('#mv-results video');
    return v && v.readyState >= 1 ? { w: v.videoWidth, h: v.videoHeight, d: v.duration } : null;
  }, null, 20000);
  check('뮤비: 결과 영상 재생 준비 (1920×1080)', vid && vid.w === 1920 && vid.h === 1080, vid);
  await shot(page, '07-mv');

  // ---------------- 작업 ----------------
  await tab(page, 'jobs');
  const jobs = await page.evaluate(() => Object.values(state.jobs).map((x) => `${x.kind}:${x.status}`));
  check('작업 목록: 실패한 작업 없음', jobs.length >= 8 && jobs.every((x) => x.endsWith(':done')), jobs);
  await shot(page, '08-jobs');
  await app.close();
  return { userData, jobs: jobs.length, songResults, outDir };
}

async function secondRun(first) {
  const { app, page } = await launch();
  current = { app, page };
  const status = await waitFor(page, () => (document.getElementById('engine-status').textContent.includes('엔진 연결됨') ? 1 : null), null, 120000);
  check('다시 실행: 엔진 연결', !!status);
  await sleep(1500);
  const root = await page.inputValue('#set-acestep-root');
  check('다시 실행: 설정 유지', root === fk.acestep_root, root);
  const jobs = await page.evaluate(() => Object.keys(state.jobs).length);
  check('다시 실행: 작업 기록 복원', jobs === first.jobs, { before: first.jobs, after: jobs });
  await tab(page, 'song');
  const songResults = await page.$$eval('#song-results > .item', (els) => els.length).catch(() => 0);
  check('다시 실행: 곡 결과 목록 복원', songResults === first.songResults && songResults > 0, { before: first.songResults, after: songResults });
  await shot(page, '09-restart');
  await app.close();
}

(async () => {
  let first = null;
  try {
    first = await firstRun();
    await secondRun(first);
  } catch (err) {
    check('시험 진행 중 예외', false, String(err && err.stack || err).slice(0, 1500));
    await diagnose();
  }
  check('화면 오류·콘솔 오류 없음', consoleErrors.length === 0, consoleErrors.slice(0, 20));
  const failed = results.filter((r) => !r.ok);
  fs.writeFileSync(path.join(args.out, 'e2e-result.json'), JSON.stringify({ results, consoleErrors, failed: failed.length }, null, 1));
  console.log(`\n결과: ${results.length - failed.length}/${results.length} 통과`);
  process.exit(failed.length ? 1 : 0);
})();
