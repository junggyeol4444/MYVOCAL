// MYVOCAL Studio 화면 동작
'use strict';
/* global PianoRoll, CurveLane, CURVE_DEFS, LabelEditor, VoiceRecorder, bytesToBase64 */

const api = window.myvocal;
const $ = (id) => document.getElementById(id);
const AUDIO_FILTER = [{ name: '오디오', extensions: ['wav', 'flac', 'mp3', 'ogg'] }];
const state = { voices: [], jobs: {}, watchers: {} };

function fileUrl(p) {
  // C:\a b\x.wav -> file:///C:/a%20b/x.wav ,  /home/x.wav -> file:///home/x.wav
  let norm = p.replace(/\\/g, '/');
  if (!norm.startsWith('/')) norm = '/' + norm;
  const encoded = norm.split('/').map(encodeURIComponent).join('/').replace(/^\/([A-Za-z])%3A/, '/$1:');
  return 'file://' + encoded;
}

function el(tag, attrs, ...kids) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (k === 'class') e.className = v;
    else if (k.startsWith('on')) e.addEventListener(k.slice(2), v);
    else e.setAttribute(k, v);
  }
  for (const k of kids) if (k != null) e.append(k);
  return e;
}

function toast(msg, isErr) {
  const log = $('log');
  log.textContent += (isErr ? '[오류] ' : '') + msg + '\n';
  log.scrollTop = log.scrollHeight;
  if (isErr) alertBox(msg);
}

function alertBox(msg) {
  // Electron에서 window.alert 대신 간단한 상단 알림
  const box = el('div', { class: 'err panel' }, msg);
  Object.assign(box.style, { position: 'fixed', right: '16px', bottom: '16px', maxWidth: '520px', zIndex: 99 });
  box.addEventListener('click', () => box.remove());
  document.body.append(box);
  setTimeout(() => box.remove(), 9000);
}

async function call(method, params) {
  try {
    return await api.call(method, params);
  } catch (err) {
    toast(String(err.message || err).replace(/^Error invoking remote method '[^']+': (Error: )?/, ''), true);
    if (err && typeof err === 'object') err.shown = true;
    throw err;
  }
}
// 엔진 오류는 call() 에서 이미 알림으로 보여 줬으므로, 버튼 처리 중 잡히지 않은 같은 오류는 콘솔에 다시 남기지 않음
window.addEventListener('unhandledrejection', (e) => { if (e.reason && e.reason.shown) e.preventDefault(); });

// ---------------- 탭 ----------------
document.querySelectorAll('#tabs button').forEach((b) => b.addEventListener('click', () => {
  document.querySelectorAll('#tabs button').forEach((x) => x.classList.toggle('active', x === b));
  document.querySelectorAll('.tab').forEach((t) => t.classList.toggle('active', t.id === 'tab-' + b.dataset.tab));
  if (b.dataset.tab === 'voice') refreshVoiceTab();
  if (b.dataset.tab === 'cover') refreshDiffSinger();
  if (b.dataset.tab === 'mv' && !document.querySelector('.mv-pose')) loadPoses();
  if (b.dataset.tab === 'score') {
    refreshDiffSinger();
    roll.resize();
    if (!state.scrolled) { $('pianoroll-wrap').scrollTop = (84 - 76) * 16; state.scrolled = true; } // C5 근처부터 보이게
  }
}));

// 파일/폴더 선택 버튼 (data-pick="입력칸 id")
document.querySelectorAll('[data-pick]').forEach((b) => b.addEventListener('click', async () => {
  const p = b.dataset.dir ? await api.openFolder() : await api.openFile(b.dataset.filter === 'audio' ? AUDIO_FILTER : []);
  if (p) { $(b.dataset.pick).value = p; $(b.dataset.pick).dispatchEvent(new Event('change')); }
}));

// ---------------- 엔진 상태 ----------------
function showEngine(st) {
  const box = $('engine-status');
  if (st.running) {
    box.textContent = '엔진 연결됨';
    box.className = 'ok';
    afterEngineReady();
  } else if (st.error) {
    box.textContent = '엔진 오류 — 설정 탭에서 엔진 python을 지정하세요\n' + st.error.slice(0, 300);
    box.className = 'bad';
  } else {
    box.textContent = '엔진 시작 중…';
    box.className = '';
  }
}
api.onState(showEngine);
api.onStderr((t) => { const log = $('log'); log.textContent += t; });
api.engineState().then(showEngine);

let readyDone = false;
async function afterEngineReady() {
  if (readyDone) return;
  readyDone = true;
  await loadSettings();
  await checkMorph();
  await refreshVoices();
  await refreshLoras();
  await refreshJobs();
  await loadPoses();
}

// 형태소 분석기(Kiwi)가 엔진에 없으면 체크를 끄고 이유를 보여줌
async function checkMorph() {
  let st = null;
  try { st = await call('korean.morph_status'); } catch { return; }
  const box = $('score-morph');
  if (!st.available) {
    box.checked = false;
    box.disabled = true;
    $('score-morph-label').title = '형태소 분석기(kiwipiepy)를 쓸 수 없습니다: ' + (st.error || '설치되지 않음');
  }
}

// ---------------- 믹싱·마스터링 옵션 ----------------
function fxParams(pre) {
  const eq = $(`${pre}-eq`).value, comp = $(`${pre}-comp`).value, reverb = Number($(`${pre}-reverb`).value) / 100;
  const lufs = $(`${pre}-lufs`).value;
  return {
    vocal_fx: (eq === 'off' && comp === 'off' && reverb === 0) ? null : { eq, comp, reverb },
    master: { lufs: lufs === '' ? null : Number(lufs), ceiling_db: Number($(`${pre}-ceiling`).value) },
  };
}
for (const pre of ['song', 'score', 'cover']) {
  $(`${pre}-reverb`).addEventListener('input', () => { $(`${pre}-reverb-v`).textContent = `${$(`${pre}-reverb`).value}%`; });
}

// ---------------- 곡 스타일 (LoRA) ----------------
async function refreshLoras() {
  const list = await call('lora.list');
  for (const id of ['song-lora', 'cover-lora']) {
    const sel = $(id);
    const cur = sel.value;
    [...sel.options].slice(1).forEach((o) => o.remove());
    list.forEach((l) => sel.append(el('option', { value: l.path }, l.type === 'lokr' ? `${l.name} (LoKr)` : l.name)));
    if ([...sel.options].some((o) => o.value === cur)) sel.value = cur;
  }
}
$('lora-adapter').addEventListener('change', () => {
  const lokr = $('lora-adapter').value === 'lokr';
  $('lokr-box').hidden = !lokr;
  $('lora-rank-box').hidden = lokr;
});
$('lora-train').addEventListener('click', async () => {
  const p = { name: $('lora-name').value.trim(), folder: $('lora-folder').value, caption: $('lora-caption').value.trim(),
    epochs: Number($('lora-epochs').value), rank: Number($('lora-rank').value), optimizer: $('lora-opt').value,
    offload_encoder: $('lora-offload').checked, adapter: $('lora-adapter').value,
    lokr_dim: Number($('lokr-dim').value), lokr_alpha: Number($('lokr-alpha').value) };
  if (!p.folder) return toast('곡 폴더를 선택하세요', true);
  const job = await call('lora.train', p);
  state.watchers[job.id] = (j) => { if (j.status === 'done') { refreshLoras(); toast('곡 스타일 학습 완료: ' + j.result.path); } };
  toast('곡 스타일 학습을 시작했습니다. 진행은 작업 탭에서 볼 수 있습니다.');
});

// ---------------- 작업 ----------------
api.onEvent((msg) => {
  if (msg.event === 'log') {
    const log = $('log');
    log.textContent += msg.text + '\n';
    if (log.textContent.length > 400000) log.textContent = log.textContent.slice(-300000);
    log.scrollTop = log.scrollHeight;
  } else if (msg.event === 'job') {
    state.jobs[msg.job.id] = msg.job;
    renderJobs();
    const w = state.watchers[msg.job.id];
    if (w) w(msg.job);
  }
});

async function refreshJobs() {
  const list = await call('jobs.list');
  list.forEach((j) => { state.jobs[j.id] = j; });
  renderJobs();
  // 지난 결과를 각 탭에 다시 표시 (오래된 것부터 넣어서 최신이 위로)
  for (const j of list) {
    if (j.status !== 'done' || !j.result) continue;
    if (j.kind === 'song') $('song-results').prepend(resultGroup(j, SONG_LABELS));
    if (j.kind === 'sing') $('score-results').prepend(resultGroup(j, SING_LABELS));
    if (j.kind === 'cover') $('cover-results').prepend(resultGroup(j, COVER_LABELS));
    if (j.kind === 'mv_video') $('mv-results').prepend(resultGroup(j, MV_LABELS));
  }
}

const KIND = { song: '곡 만들기', sing: '악보 가창', separate: '보컬 분리', convert: '목소리 변환', mix: '믹스',
  voice_train: 'RVC 학습', diffsinger_train: 'DiffSinger 학습', autolabel: '자동 라벨링', lora_train: '곡 스타일 학습',
  cover: '커버', cover_extract: '커버 멜로디 추출',
  mv_analyze: '그림 분석', mv_stylize: '사진 → 그림', mv_draw: '여러 자세 그림', mv_lyrics: '가사 시간', mv_video: '뮤비 영상' };
const SONG_LABELS = [['final', '결과'], ['song', 'AI 원곡'], ['accompaniment', '반주'], ['vocals', 'AI 보컬'], ['my_vocals', '내 목소리 보컬']];
const SING_LABELS = [['final', '결과'], ['vocal', '합성 보컬'], ['my_vocals', '내 목소리 보컬']];
const MV_LABELS = [];
const STATUS = { queued: '대기', running: '진행 중', done: '완료', failed: '실패', cancelled: '취소됨' };

function renderJobs() {
  const box = $('jobs');
  box.innerHTML = '';
  const jobs = Object.values(state.jobs).sort((a, b) => b.created - a.created);
  let active = 0;
  for (const j of jobs) {
    if (j.status === 'running' || j.status === 'queued') active++;
    box.append(el('div', { class: 'item' },
      el('div', { class: 'title' }, `${KIND[j.kind] || j.kind} `, el('span', { class: 'status-' + j.status }, STATUS[j.status] || j.status)),
      el('div', { class: 'muted' }, (j.step || '') + (j.status === 'running' ? ` (${Math.round(j.progress * 100)}%)` : '')),
      el('div', { class: 'bar' }, (() => { const d = el('div'); d.style.width = `${Math.round(j.progress * 100)}%`; return d; })()),
      j.error ? el('div', { class: 'err' }, j.error) : null,
      (j.status === 'running' || j.status === 'queued')
        ? el('button', { onclick: () => call('jobs.cancel', { id: j.id }) }, '취소') : null,
      j.result && j.result.folder ? el('button', { onclick: () => api.openPath(j.result.folder) }, '폴더 열기') : null,
      (j.status !== 'running' && j.status !== 'queued')
        ? el('button', { onclick: async () => { await call('jobs.forget', { id: j.id }); delete state.jobs[j.id]; renderJobs(); } }, '기록 지우기') : null));
  }
  $('job-badge').textContent = active ? String(active) : '';
}

function audioItem(title, path) {
  return el('div', { class: 'item' },
    el('div', { class: 'title' }, title),
    el('div', { class: 'muted' }, path),
    el('audio', { controls: '', src: fileUrl(path) }),
    el('button', { onclick: () => api.showItem(path) }, '폴더에서 보기'));
}

function resultGroup(j, labels) {
  const when = new Date((j.created || Date.now() / 1000) * 1000).toLocaleString();
  const what = j.params && (j.params.caption || j.params.engine) ? ` · ${j.params.caption || j.params.engine}` : '';
  const group = el('div', { class: 'item' }, el('div', { class: 'title' }, when + what));
  const shown = new Set();
  for (const [key, label] of labels) {
    const p = j.result[key];
    if (p && typeof p === 'string' && !shown.has(p)) { shown.add(p); group.append(audioItem(label, p)); }
  }
  if (Array.isArray(j.result.tracks) && j.result.tracks.length > 1) {
    for (const t of j.result.tracks) if (t.out && !shown.has(t.out)) { shown.add(t.out); group.append(audioItem(`트랙: ${t.name}`, t.out)); }
  }
  if (j.result.video) group.append(el('div', { class: 'item' }, el('div', { class: 'title' }, '뮤비 영상'),
    el('div', { class: 'muted' }, j.result.video), el('video', { controls: '', src: fileUrl(j.result.video) }),
    el('button', { onclick: () => api.showItem(j.result.video) }, '폴더에서 보기')));
  if (j.result.final && ['song', 'cover', 'sing'].includes(j.kind)) {
    group.append(el('button', { onclick: () => sendToMv(j), title: '이 노래로 뮤비 만들기' }, '뮤비 만들기로 보내기'));
  }
  if (typeof j.result.loudness === 'number') {
    const tp = typeof j.result.true_peak === 'number' ? ` · 트루 피크 ${j.result.true_peak.toFixed(2)} dBTP` : '';
    group.append(el('div', { class: 'muted' }, `결과 음량 ${j.result.loudness} LUFS${tp}`));
  }
  return group;
}

function watchJob(job, target, labels) {
  const box = $(target);
  const status = el('div', { class: 'item' }, '작업 등록됨…');
  box.prepend(status);
  state.watchers[job.id] = (j) => {
    status.textContent = `${STATUS[j.status]} · ${j.step || ''} (${Math.round(j.progress * 100)}%)`;
    if (j.status === 'failed') status.append(el('div', { class: 'err' }, j.error || ''));
    if (j.status === 'done') {
      status.remove();
      box.prepend(resultGroup(j, labels));
      delete state.watchers[job.id];
    }
  };
}

$('log-clear').addEventListener('click', () => { $('log').textContent = ''; });

// ---------------- 목소리 모델 목록 ----------------
async function refreshVoices() {
  state.voices = await call('voices.list');
  document.querySelectorAll('.voice-select').forEach((sel) => {
    const cur = sel.value;
    [...sel.options].slice(1).forEach((o) => o.remove());
    state.voices.forEach((v, i) => sel.append(el('option', { value: String(i) }, v.name + (v.index ? '' : ' (인덱스 없음)'))));
    if ([...sel.options].some((o) => o.value === cur)) sel.value = cur;
  });
  renderTracks();
  const box = $('voices');
  box.innerHTML = '';
  if (!state.voices.length) box.append(el('div', { class: 'muted' }, '아직 없습니다. 녹음 후 학습하거나 설정에서 Applio 경로를 확인하세요.'));
  state.voices.forEach((v) => box.append(el('div', { class: 'item' },
    el('div', { class: 'title' }, v.name), el('div', { class: 'muted' }, v.pth), el('div', { class: 'muted' }, v.index || '인덱스 없음'))));
}

function selectedVoice(id) {
  const v = $(id).value;
  return v === '' ? null : state.voices[Number(v)];
}

// ---------------- A. 곡 만들기 ----------------
function updateSongTask() {
  const task = $('song-task').value;
  $('song-src-box').hidden = task === 'text2music';
  $('song-cover-box').hidden = task !== 'cover';
  $('song-repaint-box').hidden = task !== 'repaint';
  $('song-duration').disabled = task !== 'text2music';
}
$('song-task').addEventListener('change', updateSongTask);
updateSongTask();

$('song-run').addEventListener('click', async () => {
  const caption = $('song-caption').value.trim();
  const lyrics = $('song-lyrics').value;
  const instrumental = $('song-instrumental').checked;
  const task = $('song-task').value;
  if (!caption) return toast('스타일 설명을 입력하세요', true);
  if (task === 'text2music' && !instrumental && !lyrics.trim()) return toast('가사를 입력하거나 "반주만"을 선택하세요', true);
  if (task !== 'text2music' && !$('song-src').value) return toast('원본 오디오를 선택하세요', true);
  const voice = instrumental ? null : selectedVoice('song-voice');
  const params = {
    caption, lyrics, instrumental,
    vocal_language: $('song-lang').value,
    duration: Number($('song-duration').value) || 60,
    bpm: $('song-bpm').value ? Number($('song-bpm').value) : null,
    keyscale: $('song-key').value.trim(),
    seed: Number($('song-seed').value),
    voice, pitch: Number($('song-pitch').value), index_rate: Number($('song-index').value),
    accomp_db: Number($('song-accdb').value), vocal_db: Number($('song-voxdb').value),
    task, src_audio: $('song-src').value, cover_strength: Number($('song-cover-strength').value),
    repaint_start: Number($('song-repaint-start').value), repaint_end: Number($('song-repaint-end').value),
    lora: $('song-lora').value, lora_scale: Number($('song-lora-scale').value),
    ...fxParams('song'),
  };
  const job = await call('song.create', params);
  watchJob(job, 'song-results', SONG_LABELS);
});

// ---------------- 커버 ----------------
const COVER_LABELS = [['final', '결과'], ['my_vocals', '내 목소리 보컬'], ['vocal', '합성 보컬'], ['song', 'AI 커버'],
  ['vocals', '분리한 보컬'], ['accompaniment', '반주']];
const coverMethod = () => document.querySelector('input[name=cover-method]:checked').value;
const coverEngine = () => document.querySelector('input[name=cover-engine]:checked').value;
function updateCoverMethod() {
  $('cover-resing-box').hidden = coverMethod() !== 'resing';
  $('cover-ace-box').hidden = coverMethod() !== 'acestep';
  $('cover-ds-box').hidden = coverEngine() !== 'diffsinger';
  $('cover-onnx-box').hidden = coverEngine() !== 'onnx';
}
document.querySelectorAll('input[name=cover-method], input[name=cover-engine]').forEach((r) => r.addEventListener('change', updateCoverMethod));
updateCoverMethod();

function coverResingParams() {
  return {
    lyrics: $('cover-lyrics').value, bpm: Number($('cover-bpm').value) || 120, f0_method: $('cover-f0').value,
    transpose: Number($('cover-transpose').value),
  };
}

$('cover-extract').addEventListener('click', async () => {
  if (!$('cover-src').value) return toast('원곡 파일을 선택하세요', true);
  const job = await call('cover.extract', { input: $('cover-src').value, ...coverResingParams() });
  toast('멜로디 추출을 시작했습니다. 끝나면 악보 가창 탭에 열립니다 (실행취소로 되돌릴 수 있음).');
  state.watchers[job.id] = (j) => {
    if (j.status === 'failed') toast('멜로디 추출 실패: ' + (j.error || ''), true);
    if (j.status !== 'done') return;
    delete state.watchers[job.id];
    roll.load(j.result.score, true);
    renderTempos();
    $('score-acc').value = j.result.accompaniment || '';
    $('score-offset').value = '0';
    document.querySelector('#tabs button[data-tab=score]').click();
    toast(`멜로디 악보: 음표 ${j.result.notes}개 · 반주를 원곡 반주로 넣었습니다` +
      (j.result.warnings.length ? '\n· ' + j.result.warnings.join('\n· ') : ''));
  };
});

$('cover-run').addEventListener('click', async () => {
  const method = coverMethod();
  if (!$('cover-src').value) return toast('원곡 파일을 선택하세요', true);
  const params = {
    input: $('cover-src').value, method,
    voice: selectedVoice('cover-voice'), pitch: Number($('cover-pitch').value), index_rate: Number($('cover-index').value),
    accomp_db: Number($('cover-accdb').value), vocal_db: Number($('cover-voxdb').value),
    ...fxParams('cover'),
  };
  if (method === 'resing') {
    const engine = coverEngine();
    Object.assign(params, coverResingParams(), {
      engine, acoustic_exp: $('cover-acoustic').value, variance_exp: $('cover-variance').value,
      key_shift: Number($('cover-key').value), voicebank: $('cover-voicebank').value, speaker: $('cover-speaker').value.trim(),
    });
    if (engine === 'diffsinger' && !params.acoustic_exp) return toast('DiffSinger acoustic 모델이 없습니다. 설정에서 DiffSinger 폴더를 지정하세요', true);
    if (engine === 'onnx' && !params.voicebank) return toast('OpenUtau 보이스뱅크 폴더를 선택하세요', true);
  } else {
    const caption = $('cover-caption').value.trim();
    if (!caption) return toast('스타일 설명을 입력하세요', true);
    Object.assign(params, {
      caption, lyrics: $('cover-ace-lyrics').value, cover_strength: Number($('cover-strength').value),
      vocal_language: $('cover-lang').value, seed: Number($('cover-seed').value),
      lora: $('cover-lora').value, lora_scale: Number($('cover-lora-scale').value),
      keep_accompaniment: $('cover-keep-acc').checked,
    });
  }
  const job = await call('cover.create', params);
  watchJob(job, 'cover-results', COVER_LABELS);
});

// ---------------- 뮤비 ----------------
const IMAGE_FILTER = [{ name: '그림', extensions: ['png', 'jpg', 'jpeg', 'webp', 'bmp'] }];
const MV = { photos: [], images: [], lines: [], tags: '' };

function renderGallery() {
  const box = $('mv-gallery');
  box.innerHTML = '';
  if (!MV.images.length) box.append(el('div', { class: 'muted' }, '아직 없습니다. 위에서 그림을 만들거나 파일을 추가하세요.'));
  MV.images.forEach((it, i) => {
    const use = el('input', { type: 'checkbox' });
    use.checked = it.use;
    use.addEventListener('change', () => { it.use = use.checked; renderGallery(); });
    const move = (d) => () => {
      const j = i + d;
      if (j < 0 || j >= MV.images.length) return;
      [MV.images[i], MV.images[j]] = [MV.images[j], MV.images[i]];
      renderGallery();
    };
    box.append(el('div', { class: 'thumb' + (it.use ? '' : ' off'), title: it.path },
      el('img', { src: fileUrl(it.path), alt: '' }),
      el('div', { class: 'row' }, el('label', {}, use, ` ${i + 1}`),
        el('button', { onclick: move(-1), title: '앞으로' }, '◀'), el('button', { onclick: move(1), title: '뒤로' }, '▶'),
        el('button', { onclick: () => { MV.ref = it.path; $('mv-ref').value = it.path; }, title: '이 그림으로 여러 자세 그리기' }, '참조'),
        el('button', { onclick: () => { MV.images.splice(i, 1); renderGallery(); }, title: '목록에서 빼기 (파일은 그대로)' }, '×'))));
  });
}
function addImages(paths) {
  for (const p of paths) if (!MV.images.some((x) => x.path === p)) MV.images.push({ path: p, use: true });
  renderGallery();
}
renderGallery();

async function loadPoses() {
  let list = [];
  try { list = await call('mv.poses_list'); } catch { return; }
  const box = $('mv-poses');
  box.innerHTML = '';
  list.forEach((p, i) => {
    const cb = el('input', { type: 'checkbox', value: p.key, class: 'mv-pose' });
    cb.checked = i < 6;
    box.append(el('label', {}, cb, ' ' + p.name));
  });
}

$('mv-photos-pick').addEventListener('click', async () => {
  const ps = await api.openFiles(IMAGE_FILTER);
  if (!ps.length) return;
  MV.photos = ps;
  $('mv-photos-info').textContent = `사진 ${ps.length}장`;
});
$('mv-ref-pick').addEventListener('click', async () => {
  const p = await api.openFile(IMAGE_FILTER);
  if (p) $('mv-ref').value = p;
});
$('mv-add-images').addEventListener('click', async () => addImages(await api.openFiles(IMAGE_FILTER)));
$('mv-clear-images').addEventListener('click', () => { MV.images = []; renderGallery(); });

function watchImages(job, label, onDone) {
  watchJob(job, 'mv-results', []);
  const prev = state.watchers[job.id];
  state.watchers[job.id] = (j) => {
    if (prev) prev(j);
    if (j.status === 'done' && j.result) {
      if (j.result.images) addImages(j.result.images);
      if (onDone) onDone(j.result);
      toast(`${label}: ${(j.result.images || []).length}장`);
    }
  };
}

$('mv-stylize').addEventListener('click', async () => {
  if (!MV.photos.length) return toast('사진을 고르세요', true);
  const job = await call('mv.stylize', { images: MV.photos, style: $('mv-style').value.trim(),
    strength: Number($('mv-strength').value), seed: Number($('mv-seed').value) });
  watchImages(job, '사진 → 그림', (r) => { if (!$('mv-ref').value && r.images.length) $('mv-ref').value = r.images[0]; });
});

$('mv-analyze').addEventListener('click', async () => {
  if (!$('mv-ref').value) return toast('캐릭터 그림을 고르세요', true);
  const job = await call('mv.analyze', { image: $('mv-ref').value });
  state.watchers[job.id] = (j) => {
    if (j.status === 'failed') toast('그림 분석 실패: ' + (j.error || ''), true);
    if (j.status !== 'done') return;
    delete state.watchers[job.id];
    $('mv-tags').textContent = '분석 태그: ' + (j.result.prompt || '(없음)');
  };
});

$('mv-draw').addEventListener('click', async () => {
  if (!$('mv-ref').value) return toast('캐릭터 그림을 고르세요', true);
  const keys = [...document.querySelectorAll('.mv-pose:checked')].map((c) => c.value);
  if (!keys.length) return toast('자세를 하나 이상 고르세요', true);
  const poses = keys.map((key, i) => ({ key, place: [0.5, 0.35, 0.65][i % 3] }));
  if ($('mv-closeup').checked) keys.forEach((key) => poses.push({ key, closeup: true, place: 0.5 }));
  const job = await call('mv.draw', { reference: $('mv-ref').value, poses, analyze: $('mv-use-tags').checked,
    style: $('mv-style').value.trim(), scene: $('mv-scene').value.trim(), prompt: $('mv-prompt').value.trim(),
    ip_scale: Number($('mv-ip').value), size: $('mv-size').value, seed: Number($('mv-seed').value) });
  watchImages(job, '여러 자세 그림', (r) => { if (r.tags) $('mv-tags').textContent = '분석 태그: ' + r.tags; });
});

// 가사 줄 (시작·끝 초를 직접 고칠 수 있음)
function renderLines() {
  const box = $('mv-lines');
  box.innerHTML = '';
  MV.lines.forEach((ln) => {
    const num = (k) => {
      const inp = el('input', { type: 'number', step: '0.1', min: '0' });
      inp.value = String(ln[k]);
      inp.addEventListener('change', () => { ln[k] = Number(inp.value); });
      return inp;
    };
    const txt = el('input', { type: 'text' });
    txt.value = ln.text;
    txt.addEventListener('change', () => { ln.text = txt.value; });
    box.append(el('div', { class: 'line' }, num('start'), num('end'), txt));
  });
}
$('mv-timing-run').addEventListener('click', async () => {
  const timing = $('mv-timing').value;
  if (timing !== 'lrc' && !$('mv-audio').value) return toast('노래 파일을 고르세요', true);
  if (!$('mv-lyrics').value.trim()) return toast('가사를 넣으세요', true);
  const job = await call('mv.lyrics_timing', { audio: $('mv-audio').value, timing, lyrics: $('mv-lyrics').value,
    lrc: $('mv-lyrics').value, f0_method: $('mv-f0').value });
  state.watchers[job.id] = (j) => {
    if (j.status === 'failed') toast('가사 시간 맞추기 실패: ' + (j.error || ''), true);
    if (j.status !== 'done') return;
    delete state.watchers[job.id];
    MV.lines = j.result.lines;
    renderLines();
    toast(`가사 ${MV.lines.length}줄 시간을 맞췄습니다. 표에서 초를 고칠 수 있습니다.`);
  };
});
$('mv-lines-lrc').addEventListener('click', async () => {
  if (!MV.lines.length) return toast('먼저 가사 시간을 맞추세요', true);
  const p = await api.saveFile('lyrics.lrc', [{ name: 'LRC', extensions: ['lrc'] }]);
  if (!p) return;
  const t2 = (t) => `${String(Math.floor(t / 60)).padStart(2, '0')}:${(t % 60).toFixed(2).padStart(5, '0')}`;
  await api.writeText(p, MV.lines.map((l) => `[${t2(Math.max(0, l.start))}]${l.text}`).join('\n') + '\n');
  toast('LRC 저장: ' + p);
});

$('mv-run').addEventListener('click', async () => {
  if (!$('mv-audio').value) return toast('노래 파일을 고르세요', true);
  const images = MV.images.filter((x) => x.use).map((x) => x.path);
  if (!images.length) return toast('영상에 넣을 그림을 한 장 이상 고르세요', true);
  if ($('mv-lyrics').value.trim() && !MV.lines.length) toast('가사 시간을 맞추지 않아서 가사 없이 만듭니다. "가사 시간 맞추기"를 먼저 누르세요.');
  const job = await call('mv.video', {
    audio: $('mv-audio').value, images, lines: MV.lines, title: $('mv-title').value.trim(), artist: $('mv-artist').value.trim(),
    position: $('mv-position').value, font_scale: Number($('mv-font-scale').value), color: $('mv-color').value,
    outline: $('mv-outline').value, font: $('mv-font').value.trim(), wave: $('mv-wave').checked, wave_color: $('mv-wave-color').value,
    size: $('mv-vsize').value, per_image: $('mv-per').value ? Number($('mv-per').value) : null, crf: Number($('mv-quality').value),
  });
  watchJob(job, 'mv-results', MV_LABELS);
});

// 곡 만들기·커버·악보 가창 결과에서 뮤비 탭으로 넘기기
function sendToMv(j) {
  $('mv-audio').value = j.result.final;
  const lyr = (j.params && (j.params.lyrics || '')) || '';
  if (lyr.trim()) { $('mv-lyrics').value = lyr; MV.lines = []; renderLines(); }
  document.querySelector('#tabs button[data-tab=mv]').click();
  toast('뮤비 탭에 노래' + (lyr.trim() ? '와 가사를' : '를') + ' 넣었습니다');
}

// ---------------- B. 악보 ----------------
let lane = null;
const roll = new PianoRoll($('pianoroll'), () => { updateScoreInfo(); if (lane) lane.resize(); $('pron-view').hidden = true; },
  () => updateNotePanel());
lane = new CurveLane($('curve-lane'), roll, () => roll.draw());
for (const [k, d] of Object.entries(CURVE_DEFS)) $('curve-name').append(el('option', { value: k }, d.label));
$('curve-name').addEventListener('change', () => {
  lane.name = $('curve-name').value;
  $('curve-range-box').hidden = lane.name !== 'pitch';
  lane.draw();
});
$('curve-range').addEventListener('change', () => lane.setPitchRange(Number($('curve-range').value)));
$('curve-clear').addEventListener('click', () => lane.clear());
let rollScrollTop = 0;
$('pianoroll-wrap').addEventListener('scroll', () => {
  $('curve-wrap').scrollLeft = $('pianoroll-wrap').scrollLeft;
  if ($('pianoroll-wrap').scrollTop !== rollScrollTop) { rollScrollTop = $('pianoroll-wrap').scrollTop; roll.draw(); }  // 마디 줄 고정
});
roll.load({ bpm: 100, notes: [
  { start: 0, length: 1, pitch: 60, lyric: '도' }, { start: 1, length: 1, pitch: 62, lyric: '레' },
  { start: 2, length: 1, pitch: 64, lyric: '미' }, { start: 3, length: 1, pitch: 65, lyric: '파' },
] });
renderTempos();

// 선택한 음표 하나의 가사 / 발음 직접 지정 / 단어 시작
function updateNotePanel() {
  const sel = [...roll.selected];
  const one = sel.length === 1 ? sel[0] : null;
  for (const id of ['note-lyric', 'note-pron', 'note-ws']) $(id).disabled = !one;
  $('note-panel-info').textContent = one ? '선택한 음표:' : (sel.length ? `음표 ${sel.length}개 선택됨` : '선택한 음표 없음');
  $('note-lyric').value = one ? one.lyric : '';
  $('note-pron').value = one && one.pron ? one.pron : '';
  $('note-ws').checked = !!(one && one.ws);
  if (one && one.lyric === '-') $('note-pron').disabled = true;
  if (one && one.vib) {
    $('vib-depth').value = one.vib.depth; $('vib-rate').value = one.vib.rate; $('vib-start').value = Math.round(one.vib.start * 100);
  } else if (one) { $('vib-depth').value = 0; }
}
$('vib-apply').addEventListener('click', () => {
  const vib = { depth: Number($('vib-depth').value), rate: Number($('vib-rate').value), start: Number($('vib-start').value) / 100 };
  if (!(vib.depth >= 0 && vib.depth <= 2 && vib.rate >= 3 && vib.rate <= 10 && vib.start >= 0 && vib.start <= 0.95)) {
    return toast('비브라토 값 범위: 깊이 0~2, 속도 3~10Hz, 시작 0~95%', true);
  }
  const n = roll.setVibrato(vib);
  toast(n ? `음표 ${n}개에 비브라토 ${vib.depth > 0 ? '적용' : '끄기'}` : '먼저 음표를 선택하세요', !n);
});

// ---------------- 트랙 (여러 보컬) ----------------
state.tracks = [{ name: '메인', mute: false, solo: false, gain_db: 0, pan: 0, voice: '', pitch: 0, st: null }];
state.active = 0;

function pronOptions() {
  return { korean_rules: $('score-rules').checked, korean_morph: $('score-morph').checked };
}

function trackScore(i) {
  const t = state.tracks[i];
  if (i === state.active) return { ...roll.toScore(), ...pronOptions() };
  const tmp = { bpm: roll.bpm, notes: (t.st ? t.st.notes : []).map((n) => PianoRoll.note(n)) };
  if (roll.tempos.length) tmp.tempos = roll.tempos.map(([b, v]) => [b, v]);
  const curves = t.st && t.st.curves ? Object.fromEntries(Object.entries(t.st.curves).filter(([, v]) => v && v.length)) : {};
  if (Object.keys(curves).length) tmp.curves = curves;
  return { ...tmp, ...pronOptions() };
}

function updateGhosts() {
  roll.ghosts = state.tracks.flatMap((t, i) => (i === state.active || !t.st ? [] : t.st.notes));
  roll.draw();
}

function switchTrack(i) {
  if (i === state.active) return;
  state.tracks[state.active].st = roll.exportState();
  state.active = i;
  const st = state.tracks[i].st || { notes: [], curves: {} };
  roll.importState(st);
  updateGhosts();
  renderTracks();
}

function renderTracks() {
  updateTrackSettings();
  const box = $('track-list');
  box.innerHTML = '';
  state.tracks.forEach((t, i) => {
    const voiceSel = el('select', { title: '이 트랙을 내 목소리(RVC)로 변환' }, el('option', { value: '' }, '목소리 변환 없음'));
    state.voices.forEach((v) => voiceSel.append(el('option', { value: v.name }, v.name)));
    voiceSel.value = state.voices.some((v) => v.name === t.voice) ? t.voice : '';
    const name = el('input', { type: 'text', value: t.name, title: '트랙 이름' });
    const num = (key, attrs) => {
      const inp = el('input', { type: 'number', value: String(t[key]), ...attrs });
      inp.addEventListener('change', () => { t[key] = Number(inp.value); });
      return inp;
    };
    const chk = (key, label) => {
      const c = el('input', { type: 'checkbox' });
      c.checked = !!t[key];
      c.addEventListener('change', () => { t[key] = c.checked; });
      return el('label', {}, c, label);
    };
    name.addEventListener('change', () => { t.name = name.value.trim() || `트랙 ${i + 1}`; });
    voiceSel.addEventListener('change', () => { t.voice = voiceSel.value; });
    const chip = el('div', { class: 'track' + (i === state.active ? ' active' : '') },
      el('button', { onclick: () => switchTrack(i), title: '이 트랙 편집' }, i === state.active ? '편집 중' : '편집'),
      name, chk('mute', '음소거'), chk('solo', '솔로'),
      el('label', {}, '음량', num('gain_db', { step: '0.5', title: 'dB' })),
      el('label', {}, '좌우', num('pan', { step: '0.1', min: '-1', max: '1', title: '-1 왼쪽 ~ 1 오른쪽' })),
      voiceSel, el('label', {}, '음높이', num('pitch', { step: '1', min: '-24', max: '24', title: 'RVC 변환 시 반음' })),
      state.tracks.length > 1 ? el('button', { onclick: () => removeTrack(i), title: '트랙 삭제' }, '×') : null);
    box.append(chip);
  });
}

// 편집 중인 트랙의 합성 방식·모델 (비우면 공통 설정)
const TS_FIELDS = { engine: 'ts-engine', acoustic_exp: 'ts-acoustic', variance_exp: 'ts-variance', voicebank: 'ts-voicebank',
  speaker: 'ts-speaker', guide_wav: 'ts-guide-wav' };

function updateTrackSettings() {
  const t = state.tracks[state.active];
  if (!t) return;
  for (const [id, first] of [['ts-acoustic', '공통 설정'], ['ts-variance', '공통 설정']]) {
    const sel = $(id);
    sel.innerHTML = '';
    sel.append(el('option', { value: '' }, first));
    if (id === 'ts-variance') sel.append(el('option', { value: '-' }, '사용 안 함'));
    (state.dsExps || []).forEach((x) => sel.append(el('option', { value: x }, x)));
  }
  for (const [key, id] of Object.entries(TS_FIELDS)) {
    const v = t[key] || '';
    const input = $(id);
    if (input.tagName === 'SELECT' && v && ![...input.options].some((o) => o.value === v)) input.append(el('option', { value: v }, v));
    input.value = v;
  }
  const eng = t.engine || '';
  $('ts-diffsinger').hidden = eng !== 'diffsinger';
  $('ts-onnx').hidden = eng !== 'onnx';
  $('ts-guide').hidden = eng !== 'guide';
  $('track-settings-title').textContent = `"${t.name}" 트랙 합성:`;
}
for (const [key, id] of Object.entries(TS_FIELDS)) {
  const handler = () => { state.tracks[state.active][key] = $(id).value.trim(); if (key === 'engine') updateTrackSettings(); };
  $(id).addEventListener('change', handler);
}

function addTrack() {
  state.tracks.push({ name: `트랙 ${state.tracks.length + 1}`, mute: false, solo: false, gain_db: -3, pan: 0, voice: '', pitch: 0,
    st: { notes: [], curves: {} } });
  switchTrack(state.tracks.length - 1);
}

function removeTrack(i) {
  if (state.tracks.length < 2 || !window.confirm(`"${state.tracks[i].name}" 트랙을 삭제할까요?`)) return;
  if (i === state.active) {
    state.tracks.splice(i, 1);
    state.active = Math.max(0, i - 1);
    roll.importState(state.tracks[state.active].st || { notes: [], curves: {} });
  } else {
    state.tracks.splice(i, 1);
    if (i < state.active) state.active -= 1;
  }
  updateGhosts();
  renderTracks();
}
$('track-add').addEventListener('click', addTrack);
renderTracks();

function tracksForRender() {
  const anySolo = state.tracks.some((t) => t.solo);
  return state.tracks.map((t, i) => {
    const v = state.voices.find((x) => x.name === t.voice) || null;
    const o = { name: t.name, score: trackScore(i), voice: v, pitch: t.pitch, gain_db: t.gain_db,
      pan: state.tracks.length > 1 ? t.pan : null, mute: t.mute || (anySolo && !t.solo) };
    for (const key of Object.keys(TS_FIELDS)) if (t[key]) o[key] = t[key];
    if (o.variance_exp === '-') { o.variance_exp = ''; o.no_variance = true; }
    return o;
  });
}
$('note-lyric').addEventListener('change', () => { roll.updateSelected({ lyric: $('note-lyric').value.trim() }); updateNotePanel(); });
$('note-pron').addEventListener('change', () => {
  const v = $('note-pron').value.trim();
  if (v && !/^[\uac00-\ud7a3]$/.test(v)) { toast('발음은 한글 한 글자로 넣으세요', true); updateNotePanel(); return; }
  roll.updateSelected({ pron: v });
});
$('note-ws').addEventListener('change', () => roll.updateSelected({ ws: $('note-ws').checked }));

function updateScoreInfo() {
  const n = roll.notes.length;
  const end = roll.notes.reduce((m, x) => Math.max(m, x.start + x.length), 0);
  const bad = roll.overlaps().size;
  $('score-info').textContent = `음표 ${n}개 · ${roll.beatToSec(end).toFixed(1)}초` + (bad ? ` · 겹친 음표 ${bad}개(빨간색)` : '');
}

// 템포 변화 (모든 트랙 공통): 칩 클릭 = 커서를 그 위치로 + BPM 칸에 값, × = 빼기
function barLabel(beat) {
  const bar = Math.floor(beat / 4) + 1, inBar = +(beat - (bar - 1) * 4 + 1).toFixed(3);
  return `${bar}마디 ${inBar}박`;
}
function renderTempos() {
  const box = $('tempo-list');
  box.innerHTML = '';
  $('score-bpm').value = roll.bpm;
  if (!roll.tempos.length) box.append(el('span', { class: 'muted' }, '없음'));
  for (const [b, bpm] of roll.tempos) {
    const chip = el('span', { class: 'tempo-chip', title: `${b}박` }, `${barLabel(b)} → ${+bpm.toFixed(3)} BPM`,
      el('button', { title: '이 템포 변화 빼기', onclick: (e) => { e.stopPropagation(); roll.removeTempo(b); renderTempos(); updateScoreInfo(); } }, '×'));
    chip.addEventListener('click', () => { roll.cursorBeat = b; $('tempo-bpm').value = bpm; roll.draw(); });
    box.append(chip);
  }
}
$('tempo-add').addEventListener('click', () => {
  const bpm = Number($('tempo-bpm').value);
  if (!(bpm >= 20 && bpm <= 300)) return toast('템포는 20~300 BPM 이어야 합니다', true);
  roll.setTempo(roll.cursorBeat, bpm);
  renderTempos();
  updateScoreInfo();
  toast(roll.cursorBeat > 0 ? `${barLabel(roll.cursorBeat)}부터 ${bpm} BPM` : `처음 템포 ${bpm} BPM`);
});

$('score-bpm').addEventListener('change', () => {
  const v = Number($('score-bpm').value);
  if (!(v >= 20 && v <= 300)) { toast('BPM은 20~300 이어야 합니다', true); $('score-bpm').value = roll.bpm; return; }
  roll.bpm = v;
  roll.draw();
  renderTempos();
  updateScoreInfo();
});
$('score-snap').addEventListener('change', () => { roll.snap = Number($('score-snap').value); roll.draw(); });
$('score-play').addEventListener('click', () => roll.play());
$('pitch-draw').addEventListener('click', () => {
  roll.mode = roll.mode === 'pitch' ? 'notes' : 'pitch';
  $('pitch-draw').classList.toggle('on', roll.mode === 'pitch');
  $('pianoroll').style.cursor = roll.mode === 'pitch' ? 'crosshair' : 'default';
  toast(roll.mode === 'pitch' ? '음높이 그리기 모드: 음표 위를 끌어서 그리고, 오른쪽 끌기로 지웁니다' : '음표 편집 모드');
});
$('score-undo').addEventListener('click', () => { if (!roll.undo()) toast('되돌릴 작업이 없습니다'); });
$('score-redo').addEventListener('click', () => { if (!roll.redo()) toast('다시 실행할 작업이 없습니다'); });
const scoreData = () => ({ ...roll.toScore(), ...pronOptions() });
$('score-stop').addEventListener('click', () => roll.stop());
$('score-new').addEventListener('click', () => { roll.load({ bpm: roll.bpm, tempos: roll.tempos, notes: [] }, true); });

// 발음 보기: 엔진이 렌더 때와 같은 방식으로 계산한 발음
$('score-pron').addEventListener('click', async () => {
  const sc = scoreData();
  if (!sc.notes.length) return toast('음표가 없습니다', true);
  const r = await call('score.pronounce', { score: sc });
  let lyr = '', said = '';
  sc.notes.forEach((n, i) => {
    if (n.lyric === '-') return;
    const sep = n.ws && lyr ? ' ' : '';
    lyr += sep + n.lyric;
    said += sep + (r.said[i] || n.lyric);
  });
  const box = $('pron-view');
  box.hidden = false;
  const morph = !sc.korean_rules ? '음운 변동 꺼짐' : !sc.korean_morph ? '형태소 분석 규칙 꺼짐'
    : r.morph.available ? `형태소 분석 사용 (Kiwi ${r.morph.version || ''})` : '형태소 분석기 없음 — 일반 규칙만';
  box.textContent = `가사: ${lyr}\n발음: ${said}\n(${morph} · 다르게 부르려면 음표의 "발음 직접 지정")`;
});
$('score-apply-lyrics').addEventListener('click', () => {
  const r = roll.setLyrics($('score-lyrics').value);
  toast(`가사 ${r.applied}글자 적용 (음표 ${r.notes}개, 입력 ${r.chars}글자)`);
});
$('score-open').addEventListener('click', async () => {
  const p = await api.openFile([{ name: 'MYVOCAL 악보', extensions: ['myvocal.json', 'json'] }]);
  if (!p) return;
  try {
    const s = JSON.parse(await api.readText(p));
    roll.load(s);
    renderTempos();
    if ('korean_rules' in s) $('score-rules').checked = !!s.korean_rules;
    if ('korean_morph' in s) $('score-morph').checked = !!s.korean_morph;
  } catch (err) { toast('악보 파일을 읽을 수 없습니다: ' + err.message, true); }
});
$('score-save').addEventListener('click', async () => {
  const p = await api.saveFile('score.myvocal.json', [{ name: 'MYVOCAL 악보', extensions: ['json'] }]);
  if (p) { await api.writeText(p, JSON.stringify(scoreData(), null, 1)); toast('저장: ' + p); }
});
$('score-midi').addEventListener('click', async () => {
  const p = await api.saveFile('score.mid', [{ name: 'MIDI', extensions: ['mid'] }]);
  if (p) { await call('score.export_midi', { score: roll.toScore(), path: p }); toast('MIDI 저장: ' + p); }
});
$('score-ds').addEventListener('click', async () => {
  const p = await api.saveFile('score.ds', [{ name: 'DiffSinger', extensions: ['ds'] }]);
  if (p) { const r = await call('score.export_ds', { score: scoreData(), path: p }); toast(`.ds 저장 (구간 ${r.segments}개): ${p}`); }
});
$('score-acc-clear').addEventListener('click', () => { $('score-acc').value = ''; });

// MIDI·USTX 가져오기 (트랙이 여러 개면 고를 수 있게)
let importPath = '';
let importedHarmony = [];   // 직전 가져오기로 만든 화음 트랙 (다른 트랙을 다시 고르면 바꿔 넣음)
async function importScore(track) {
  const r = await call('score.import', { path: importPath, track });
  roll.load(r.score, true);
  renderTempos();
  // 직전 가져오기가 만든 화음 트랙 중 손대지 않은 것만 정리 후, 이번 화음 층을 새 트랙으로
  const keep = state.tracks[state.active];
  const sig = (st) => JSON.stringify({ n: (st ? st.notes : []).map((n) => PianoRoll.note(n)), c: (st && st.curves) || {} });
  const untouched = (t) => t.importSig === sig(t.st);
  state.tracks = state.tracks.filter((t) => t === keep || !importedHarmony.includes(t) || !untouched(t));
  state.active = state.tracks.indexOf(keep);
  importedHarmony = [];
  if ($('score-harmony').checked && r.harmony && r.harmony.length) {
    const names = new Set(state.tracks.map((t) => t.name));
    const unique = (base) => { let nm = base, k = 2; while (names.has(nm)) nm = `${base} (${k++})`; names.add(nm); return nm; };
    r.harmony.forEach((notes, k) => {
      const st = { notes: notes.map((n) => PianoRoll.note(n)), curves: {} };
      const t = { name: unique(`${keep.name} 화음 ${k + 1}`), mute: false, solo: false, gain_db: -3, pan: 0, voice: keep.voice || '',
        pitch: keep.pitch || 0, st };
      t.importSig = sig(st);
      for (const key of Object.keys(TS_FIELDS)) if (keep[key]) t[key] = keep[key];
      state.tracks.splice(state.active + 1 + k, 0, t);
      importedHarmony.push(t);
    });
  }
  updateGhosts();
  renderTracks();
  const withNotes = r.tracks.filter((t) => t.notes);
  $('score-track-box').hidden = withNotes.length < 2;
  const sel = $('score-track');
  sel.innerHTML = '';
  withNotes.forEach((t) => sel.append(el('option', { value: String(t.index) }, `${t.name} (음표 ${t.notes}, 가사 ${t.lyrics})`)));
  sel.value = String(r.track);
  const tempoInfo = r.score.tempos && r.score.tempos.length ? ` (템포 변화 ${r.score.tempos.length}번)` : '';
  const harmInfo = importedHarmony.length ? `, 화음 트랙 ${importedHarmony.length}개 추가` : '';
  toast(`가져오기: 음표 ${r.score.notes.length}개, ${r.score.bpm} BPM${tempoInfo}${harmInfo}` + (r.warnings.length ? '\n· ' + r.warnings.join('\n· ') : ''));
}
$('score-import').addEventListener('click', async () => {
  const p = await api.openFile([{ name: 'MIDI / OpenUtau', extensions: ['mid', 'midi', 'ustx'] }]);
  if (!p) return;
  importPath = p;
  await importScore(null);
});
$('score-track').addEventListener('change', () => importScore(Number($('score-track').value)));

async function refreshDiffSinger() {
  let exps = [];
  try { exps = await call('diffsinger.list'); } catch { return; }
  state.dsExps = exps;
  updateTrackSettings();
  for (const id of ['score-acoustic', 'score-variance', 'cover-acoustic', 'cover-variance']) {
    const sel = $(id);
    const cur = sel.value;
    const keep = id.endsWith('-variance') ? 1 : 0;
    [...sel.options].slice(keep).forEach((o) => o.remove());
    exps.forEach((x) => sel.append(el('option', { value: x }, x)));
    if ([...sel.options].some((o) => o.value === cur)) sel.value = cur;
  }
}

$('score-run').addEventListener('click', async () => {
  const engine = document.querySelector('input[name=score-engine]:checked').value;
  const params = {
    engine, tracks: tracksForRender(), ...fxParams('score'),
    voicebank: $('score-voicebank').value, speaker: $('score-speaker').value.trim(), steps: Number($('score-steps').value),
    use_dur: $('score-use-dur').checked, use_pitch: $('score-use-pitch').checked,
    vocal_offset: Number($('score-offset').value), accomp_db: Number($('score-accdb').value),
    acoustic_exp: $('score-acoustic').value, variance_exp: $('score-variance').value,
    key_shift: Number($('score-key').value), guide_wav: $('score-guide').value,
    accompaniment: $('score-acc').value || null,
  };
  if (engine === 'diffsinger' && !params.acoustic_exp) return toast('DiffSinger acoustic 모델이 없습니다. 설정에서 DiffSinger 폴더를 지정하세요', true);
  if (engine === 'guide' && !params.guide_wav) return toast('가이드 WAV를 선택하세요', true);
  if (engine === 'onnx' && !params.voicebank) return toast('OpenUtau 보이스뱅크 폴더를 선택하세요', true);
  const job = await call('score.render', params);
  watchJob(job, 'score-results', SING_LABELS);
});

// ---------------- 내 목소리 ----------------
let recorder = null;
$('rec-start').addEventListener('click', async () => {
  const meter = $('rec-meter').getContext('2d');
  recorder = new VoiceRecorder((peak, secs) => {
    meter.clearRect(0, 0, 400, 24);
    meter.fillStyle = peak > 0.95 ? '#e0474c' : '#3fb27f';
    meter.fillRect(0, 0, Math.min(1, peak) * 400, 24);
    $('rec-time').textContent = secs.toFixed(1) + '초' + (peak > 0.95 ? ' (소리가 너무 큽니다)' : '');
  });
  try { await recorder.start(); } catch (err) { recorder = null; return toast('마이크를 열 수 없습니다: ' + err.message, true); }
  $('rec-start').disabled = true;
  $('rec-stop').disabled = false;
});
$('rec-stop').addEventListener('click', async () => {
  if (!recorder) return;
  const wav = await recorder.stop();
  recorder = null;
  $('rec-start').disabled = false;
  $('rec-stop').disabled = true;
  const r = await call('recording.save', { dataset: $('rec-dataset').value.trim(), wav_base64: bytesToBase64(wav) });
  toast(`녹음 저장 (${r.seconds.toFixed(1)}초): ${r.path}`);
  refreshVoiceTab();
});

async function refreshVoiceTab() {
  const list = await call('datasets.list');
  const box = $('datasets');
  box.innerHTML = '';
  if (!list.length) box.append(el('div', { class: 'muted' }, '녹음한 데이터셋이 없습니다.'));
  list.forEach((d) => box.append(el('div', { class: 'item' },
    el('div', { class: 'title' }, `${d.name} — ${d.files}개, ${(d.seconds / 60).toFixed(1)}분`),
    el('button', { onclick: () => showDatasetFiles(d.path) }, '파일 보기'),
    el('button', { onclick: () => { $('rvc-dataset').value = d.path; $('rvc-name').value = d.name; } }, '이 데이터로 RVC 학습'),
    el('button', { onclick: () => { $('label-dataset').value = d.path; } }, '자동 라벨링에 사용'),
    el('button', { onclick: () => api.openPath(d.path) }, '폴더 열기'))));
  refreshVoices();
}

async function showDatasetFiles(folder) {
  state.filesFolder = folder;
  const files = await call('dataset.files', { path: folder });
  const box = $('dataset-files');
  box.innerHTML = '';
  $('files-title').hidden = false;
  $('files-hint').hidden = false;
  $('files-title').textContent = `녹음 파일 — ${folder}`;
  if (!files.length) box.append(el('div', { class: 'muted' }, 'WAV 파일이 없습니다.'));
  for (const f of files) {
    const lyrics = el('textarea', { rows: '2', placeholder: '이 녹음에서 부른/읽은 가사 (한글)' });
    lyrics.value = f.lyrics.trim();
    box.append(el('div', { class: 'item' },
      el('div', { class: 'title' }, `${f.name} (${f.seconds.toFixed(1)}초)`),
      el('audio', { controls: '', src: fileUrl(f.path), preload: 'none' }),
      lyrics,
      el('div', { class: 'row' },
        el('button', { onclick: async () => { await call('dataset.set_lyrics', { path: f.path, lyrics: lyrics.value }); toast('가사 저장: ' + f.name); } }, '가사 저장'),
        el('button', { onclick: async () => { if (await api.trash(f.path)) { toast('휴지통으로 이동: ' + f.name); showDatasetFiles(folder); refreshVoiceTab(); } } }, '휴지통으로'))));
  }
}

$('label-run').addEventListener('click', async () => {
  const dataset = $('label-dataset').value;
  if (!dataset) return toast('자동 라벨링할 녹음 폴더를 선택하세요', true);
  const job = await call('diffsinger.autolabel', { dataset, korean_rules: $('label-rules').checked });
  toast('자동 라벨링을 시작했습니다. 진행은 작업 탭에서 볼 수 있습니다.');
  state.watchers[job.id] = (j) => {
    if (j.status === 'done') {
      $('ds-raw').value = j.result.raw_dir;
      $('lab-raw').value = j.result.raw_dir;
      toast(`자동 라벨링 완료: ${j.result.items}개 → ${j.result.raw_dir}` + (j.result.failed.length ? ` (실패 ${j.result.failed.length}개)` : ''));
    }
  };
});

$('rvc-train').addEventListener('click', async () => {
  const p = { name: $('rvc-name').value.trim(), dataset: $('rvc-dataset').value, sample_rate: $('rvc-sr').value,
    epochs: Number($('rvc-epochs').value), batch_size: Number($('rvc-batch').value) };
  if (!p.dataset) return toast('데이터 폴더를 선택하세요', true);
  const job = await call('voice.train', p);
  state.watchers[job.id] = (j) => { if (j.status === 'done') { refreshVoices(); toast('RVC 학습 완료: ' + j.result.pth); } };
  toast('RVC 학습을 시작했습니다. 진행은 작업 탭에서 볼 수 있습니다.');
});

$('ds-config').addEventListener('click', async () => {
  const r = await call('diffsinger.make_config', { raw_dir: $('ds-raw').value, kind: $('ds-kind').value });
  $('ds-config-out').textContent = `설정: ${r.config}\n사전: ${r.dictionary}`;
  $('ds-config-out').dataset.config = r.config;
});
$('ds-train').addEventListener('click', async () => {
  const config = $('ds-config-out').dataset.config;
  if (!config) return toast('먼저 설정 파일을 만드세요', true);
  await call('diffsinger.train', { config, exp_name: $('ds-exp').value.trim() });
  toast('DiffSinger 학습을 시작했습니다. 진행은 작업 탭에서 볼 수 있습니다.');
});

// ---------------- 설정 ----------------
const FIELDS = [
  ['acestep', 'ACE-Step 1.5 (곡 생성)', [['python', 'python 경로', 'file'], ['root', 'ACE-Step-1.5 폴더', 'dir'],
    ['dit_model', 'DiT 모델'], ['lm_model', 'LM 모델 (비우면 사용 안 함)'], ['lm_backend', 'LM 방식 (pt 또는 vllm)'],
    ['offload_to_cpu', 'CPU로 내려서 VRAM 절약', 'bool']]],
  ['demucs', 'Demucs (보컬 분리)', [['python', 'python 경로', 'file'], ['model', '모델 이름'], ['repo', '로컬 가중치 폴더 (선택)', 'dir']]],
  ['applio', 'Applio (RVC 목소리 학습·변환)', [['python', 'python 경로', 'file'], ['root', 'Applio 폴더', 'dir'],
    ['logs_dir', 'logs 폴더 (선택)', 'dir']]],
  ['diffsinger', 'DiffSinger (악보 가창)', [['python', 'python 경로', 'file'], ['root', 'DiffSinger 폴더', 'dir']]],
  ['onnx', 'OpenUtau 보이스뱅크 렌더 (onnxruntime)', [['python', 'python 경로 (onnxruntime, numpy, pyyaml, soundfile)', 'file'],
    ['vocoder', '보코더 폴더 (보이스뱅크에 dsvocoder/ 가 없을 때)', 'dir'], ['device', '장치 (cuda / dml / cpu)']]],
  ['mfa', 'Montreal Forced Aligner (자동 라벨링)', [['command', 'mfa 실행 파일 (conda 환경의 Scripts\\mfa.exe 등)', 'file']]],
  ['imagegen', '뮤비 그림 (SDXL · diffusers)', [['python', 'python 경로 (torch, diffusers, transformers, onnxruntime)', 'file'],
    ['checkpoint', 'SDXL 그림 모델 (.safetensors, 애니·일러스트 모델)', 'file'],
    ['config', 'SDXL 설정 폴더 (선택, 한 파일 모델용)', 'dir'],
    ['controlnet', 'ControlNet Union (폴더 또는 Hugging Face 이름)', 'dir'], ['ip_adapter', 'IP-Adapter (폴더 또는 h94/IP-Adapter)', 'dir'],
    ['vae', 'VAE (선택, 폴더 또는 이름)', 'dir'], ['tagger', '그림 분석 태거 (폴더 또는 이름)', 'dir'],
    ['device', '장치 (cuda / cpu)'], ['offload', '모델 나눠 올리기 (12GB 이하 권장)', 'bool']]],
  ['ffmpeg', 'ffmpeg (뮤비 영상)', [['command', 'ffmpeg 실행 파일 (ffmpeg.exe)', 'file']]],
];

function buildSettingsForm() {
  const form = $('settings-form');
  form.innerHTML = '';
  for (const [tool, title, fields] of FIELDS) {
    form.append(el('h2', {}, title));
    for (const [key, label, kind] of fields) {
      const id = `set-${tool}-${key}`;
      if (kind === 'bool') {
        form.append(el('label', {}, el('input', { type: 'checkbox', id }), ' ' + label));
      } else {
        const row = el('span', { class: 'row' }, el('input', { type: 'text', id }));
        if (kind) {
          row.append(el('button', { onclick: async () => {
            const p = kind === 'dir' ? await api.openFolder() : await api.openFile([]);
            if (p) $(id).value = p;
          } }, '찾기'));
        }
        form.append(el('label', {}, label, row));
      }
    }
  }
}
buildSettingsForm();

async function loadSettings() {
  const s = await call('settings.get');
  for (const [tool, , fields] of FIELDS) {
    for (const [key, , kind] of fields) {
      const input = $(`set-${tool}-${key}`);
      if (kind === 'bool') input.checked = !!s[tool][key]; else input.value = s[tool][key] || '';
    }
  }
  $('set-gpu').value = s.gpu;
  const l = await api.launcher();
  $('launch-python').value = l.python;
  $('launch-info').textContent = (l.bundled ? `설치본 엔진: ${l.bundled} (위 칸을 비우면 이것을 사용)\n` : '')
    + `실행 중: ${l.running}\n엔진 폴더: ${l.engineDir}\n데이터 폴더: ${l.dataDir}`;
}

$('settings-save').addEventListener('click', async () => {
  const s = { gpu: $('set-gpu').value.trim() || '0' };
  for (const [tool, , fields] of FIELDS) {
    s[tool] = {};
    for (const [key, , kind] of fields) {
      const input = $(`set-${tool}-${key}`);
      s[tool][key] = kind === 'bool' ? input.checked : input.value.trim();
    }
  }
  await call('settings.save', s);
  toast('설정을 저장했습니다');
  await checkTools();
  refreshVoices();
});
$('settings-check').addEventListener('click', checkTools);
$('launch-apply').addEventListener('click', async () => {
  readyDone = false;
  await api.setEnginePython($('launch-python').value.trim());
});

async function checkTools() {
  const rep = await call('tools.check');
  const box = $('tools-report');
  box.innerHTML = '';
  const names = { acestep: 'ACE-Step', demucs: 'Demucs', applio: 'Applio(RVC)', diffsinger: 'DiffSinger',
    onnx: 'OpenUtau 보이스뱅크(ONNX)', mfa: 'MFA 자동 라벨링', imagegen: '뮤비 그림(SDXL)', ffmpeg: 'ffmpeg' };
  for (const [tool, r] of Object.entries(rep)) {
    box.append(el('div', { class: 'item' },
      el('div', { class: 'title ' + (r.ok ? 'okc' : 'err') }, `${names[tool]}: ${r.ok ? '준비됨' : '확인 필요'}`),
      ...r.problems.map((p) => el('div', { class: 'muted' }, '· ' + p))));
  }
}

// ---------------- 프로젝트 파일 (곡 만들기 + 악보 + 가창 설정) ----------------
const PROJECT_FIELDS = {
  song: ['song-task', 'song-src', 'song-cover-strength', 'song-repaint-start', 'song-repaint-end', 'song-caption', 'song-lyrics',
    'song-lang', 'song-duration', 'song-bpm', 'song-key', 'song-seed', 'song-pitch', 'song-index', 'song-accdb', 'song-voxdb'],
  sing: ['score-acoustic', 'score-variance', 'score-key', 'score-voicebank', 'score-speaker', 'score-steps', 'score-guide',
    'score-acc', 'score-offset', 'score-accdb', 'score-snap'],
  fx: ['song-eq', 'song-comp', 'song-reverb', 'song-lufs', 'song-ceiling', 'score-eq', 'score-comp', 'score-reverb',
    'score-lufs', 'score-ceiling', 'song-lora-scale'],
};
const CHECKS = ['song-instrumental', 'score-rules', 'score-morph', 'score-harmony', 'score-use-dur', 'score-use-pitch'];

function collectProject() {
  const values = {};
  for (const ids of Object.values(PROJECT_FIELDS)) for (const id of ids) values[id] = $(id).value;
  for (const id of CHECKS) values[id] = $(id).checked;
  const voiceName = (id) => { const v = selectedVoice(id); return v ? v.name : ''; };
  const tracks = state.tracks.map((t, i) => ({ name: t.name, mute: t.mute, solo: t.solo, gain_db: t.gain_db, pan: t.pan,
    voice: t.voice, pitch: t.pitch, score: trackScore(i),
    ...Object.fromEntries(Object.keys(TS_FIELDS).filter((k) => t[k]).map((k) => [k, t[k]])) }));
  return {
    format: 'myvocal-project', version: 2, saved: new Date().toISOString(),
    values, voices: { song: voiceName('song-voice') }, lora: $('song-lora').selectedOptions[0] ? $('song-lora').selectedOptions[0].textContent : '',
    engine: document.querySelector('input[name=score-engine]:checked').value,
    bpm: roll.bpm, tempos: roll.tempos.map(([b, v]) => [b, v]), tracks, active: state.active,
  };
}

function applyProject(pj) {
  if (!pj || pj.format !== 'myvocal-project') throw new Error('MYVOCAL 프로젝트 파일이 아닙니다');
  for (const [id, v] of Object.entries(pj.values || {})) {
    const input = $(id);
    if (!input) continue;
    if (CHECKS.includes(id)) input.checked = !!v;
    else if (input.tagName === 'SELECT' && ![...input.options].some((o) => o.value === String(v))) {
      if (v) input.append(el('option', { value: String(v) }, String(v)));
      input.value = String(v);
    } else input.value = v;
  }
  const pick = (selId, name) => {
    const i = state.voices.findIndex((v) => v.name === name);
    $(selId).value = i >= 0 ? String(i) : '';
    if (name && i < 0) toast(`목소리 모델 "${name}" 을(를) 찾지 못해 "사용 안 함"으로 두었습니다`);
  };
  pick('song-voice', pj.voices && pj.voices.song);
  const loraOpt = [...$('song-lora').options].find((o) => o.textContent === pj.lora);
  $('song-lora').value = loraOpt ? loraOpt.value : '';
  for (const pre of ['song', 'score']) $(`${pre}-reverb-v`).textContent = `${$(`${pre}-reverb`).value}%`;
  const radio = document.querySelector(`input[name=score-engine][value="${pj.engine}"]`);
  if (radio) radio.checked = true;
  roll.snap = Number($('score-snap').value) || 0.5;
  // 버전 1(트랙 하나) / 2(여러 트랙)
  const tracks = pj.tracks || [{ name: '메인', score: pj.score || { bpm: 100, notes: [] },
    voice: pj.voices && pj.voices.score ? pj.voices.score : '', pitch: Number((pj.values || {})['score-pitch'] || 0) }];
  state.tracks = tracks.map((t, i) => ({ name: t.name || `트랙 ${i + 1}`, mute: !!t.mute, solo: !!t.solo,
    gain_db: Number(t.gain_db || 0), pan: Number(t.pan || 0), voice: t.voice || '', pitch: Number(t.pitch || 0),
    ...Object.fromEntries(Object.keys(TS_FIELDS).filter((k) => t[k]).map((k) => [k, String(t[k])])),
    st: { notes: (t.score.notes || []).map((n) => PianoRoll.note(n)), curves: t.score.curves || {} } }));
  state.active = Math.min(Number(pj.active || 0), state.tracks.length - 1);
  roll.bpm = Number(pj.bpm || (tracks[0].score && tracks[0].score.bpm) || 100);
  const tempos = pj.tempos || (tracks[0].score && tracks[0].score.tempos) || [];
  roll.tempos = tempos.map(([b, v]) => [Number(b), Number(v)]);
  roll.importState(state.tracks[state.active].st);
  if (tracks[0].score && 'korean_rules' in tracks[0].score) $('score-rules').checked = !!tracks[0].score.korean_rules;
  if (tracks[0].score && 'korean_morph' in tracks[0].score) $('score-morph').checked = !!tracks[0].score.korean_morph;
  importedHarmony = [];
  renderTempos();
  updateGhosts();
  renderTracks();
  updateSongTask();
}

$('project-save').addEventListener('click', async () => {
  const p = await api.saveFile('my_song.myvocal', [{ name: 'MYVOCAL 프로젝트', extensions: ['myvocal'] }]);
  if (!p) return;
  await api.writeText(p, JSON.stringify(collectProject(), null, 1));
  toast('프로젝트 저장: ' + p);
});
$('project-open').addEventListener('click', async () => {
  const p = await api.openFile([{ name: 'MYVOCAL 프로젝트', extensions: ['myvocal'] }]);
  if (!p) return;
  try { applyProject(JSON.parse(await api.readText(p))); toast('프로젝트 열기: ' + p); }
  catch (err) { toast('프로젝트를 열 수 없습니다: ' + err.message, true); }
});

// ---------------- 라벨 확인·수정 ----------------
const labEd = new LabelEditor($('lab-canvas'), $('lab-audio'), () => updateLabPanel());
labEd.draw();
let labNames = [];

function updateLabPanel() {
  const p = labEd.phones[labEd.selected];
  $('lab-phone').disabled = !p;
  $('lab-split').disabled = !p;
  $('lab-merge').disabled = !p;
  $('lab-phone').value = p ? p.ph : '';
  const d = labEd.data;
  $('lab-info').textContent = d ? `${d.name} · ${d.seconds.toFixed(2)}초 · 음소 ${labEd.phones.length}개` +
    (p ? ` · 선택: ${p.ph} ${p.start.toFixed(3)}~${p.end.toFixed(3)}초` : '') + (labEd.dirty ? ' · 저장 안 됨' : '') : '';
}

function confirmLeave() {
  return !labEd.dirty || window.confirm('저장하지 않은 수정이 있습니다. 버리고 넘어갈까요?');
}

async function labOpen(name) {
  const raw = $('lab-raw').value;
  const d = await call('labels.get', { raw_dir: raw, name, columns: 2400 });
  $('lab-audio').src = fileUrl(d.wav);
  const dl = $('lab-phones');
  dl.innerHTML = '';
  d.phoneme_set.forEach((ph) => dl.append(el('option', { value: ph })));
  labEd.load(d);
  $('lab-file').value = name;
}

$('lab-load').addEventListener('click', async () => {
  if (!$('lab-raw').value) return toast('라벨 폴더를 선택하세요', true);
  if (!confirmLeave()) return;
  const list = await call('labels.list', { raw_dir: $('lab-raw').value });
  labNames = list.map((x) => x.name);
  const sel = $('lab-file');
  sel.innerHTML = '';
  list.forEach((x) => sel.append(el('option', { value: x.name }, `${x.name} (${x.seconds.toFixed(1)}초)`)));
  if (labNames.length) await labOpen(labNames[0]);
});
$('lab-file').addEventListener('change', async () => {
  if (!confirmLeave()) { $('lab-file').value = labEd.data.name; return; }
  await labOpen($('lab-file').value);
});
for (const [id, step] of [['lab-prev', -1], ['lab-next', 1]]) {
  $(id).addEventListener('click', async () => {
    if (!labEd.data || !confirmLeave()) return;
    const i = labNames.indexOf(labEd.data.name) + step;
    if (i >= 0 && i < labNames.length) await labOpen(labNames[i]);
  });
}
$('lab-zoom').addEventListener('input', () => labEd.setZoom(Number($('lab-zoom').value)));
$('lab-phone').addEventListener('change', () => {
  const v = $('lab-phone').value.trim();
  if (labEd.data && !labEd.data.phoneme_set.includes(v)) { toast(`"${v}" 는 사전에 없는 음소입니다`, true); updateLabPanel(); return; }
  labEd.rename(v);
});
$('lab-split').addEventListener('click', () => labEd.split());
$('lab-merge').addEventListener('click', () => labEd.merge());
$('lab-play-all').addEventListener('click', () => labEd.playAll());
$('lab-revert').addEventListener('click', async () => { if (labEd.data && confirmLeave()) await labOpen(labEd.data.name); });
$('lab-save').addEventListener('click', async () => {
  if (!labEd.data) return;
  const lab = labEd.toLabel();
  const r = await call('labels.save', { raw_dir: $('lab-raw').value, name: labEd.data.name, ...lab });
  await labOpen(labEd.data.name);
  toast(`라벨 저장: ${r.name} (단어 ${r.ph_num.split(' ').length}개, 음표 ${r.note_seq})`);
});
