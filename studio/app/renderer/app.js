// MYVOCAL Studio 화면 동작
'use strict';
/* global PianoRoll, VoiceRecorder, bytesToBase64 */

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
    throw err;
  }
}

// ---------------- 탭 ----------------
document.querySelectorAll('#tabs button').forEach((b) => b.addEventListener('click', () => {
  document.querySelectorAll('#tabs button').forEach((x) => x.classList.toggle('active', x === b));
  document.querySelectorAll('.tab').forEach((t) => t.classList.toggle('active', t.id === 'tab-' + b.dataset.tab));
  if (b.dataset.tab === 'voice') refreshVoiceTab();
  if (b.dataset.tab === 'score') {
    refreshDiffSinger();
    roll.resize();
    if (!state.scrolled) { $('pianoroll-wrap').scrollTop = (84 - 76) * 16; state.scrolled = true; } // C5 근처부터 보이게
  }
}));

// 파일/폴더 선택 버튼 (data-pick="입력칸 id")
document.querySelectorAll('[data-pick]').forEach((b) => b.addEventListener('click', async () => {
  const p = b.dataset.dir ? await api.openFolder() : await api.openFile(b.dataset.filter === 'audio' ? AUDIO_FILTER : []);
  if (p) $(b.dataset.pick).value = p;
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
  await refreshVoices();
  await refreshJobs();
}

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
}

const KIND = { song: '곡 만들기', sing: '악보 가창', separate: '보컬 분리', convert: '목소리 변환', mix: '믹스',
  voice_train: 'RVC 학습', diffsinger_train: 'DiffSinger 학습' };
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
      el('div', { class: 'muted' }, j.step || ''),
      el('div', { class: 'bar' }, (() => { const d = el('div'); d.style.width = `${Math.round(j.progress * 100)}%`; return d; })()),
      j.error ? el('div', { class: 'err' }, j.error) : null,
      (j.status === 'running' || j.status === 'queued')
        ? el('button', { onclick: () => call('jobs.cancel', { id: j.id }) }, '취소') : null,
      j.result && j.result.folder ? el('button', { onclick: () => api.openPath(j.result.folder) }, '폴더 열기') : null));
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

function watchJob(job, target, labels) {
  const box = $(target);
  const status = el('div', { class: 'item' }, '작업 등록됨…');
  box.prepend(status);
  state.watchers[job.id] = (j) => {
    status.textContent = `${STATUS[j.status]} · ${j.step || ''} (${Math.round(j.progress * 100)}%)`;
    if (j.status === 'failed') status.append(el('div', { class: 'err' }, j.error || ''));
    if (j.status === 'done') {
      status.remove();
      const group = el('div', { class: 'item' }, el('div', { class: 'title' }, new Date().toLocaleString()));
      const shown = new Set();
      for (const [key, label] of labels) {
        const p = j.result[key];
        if (p && !shown.has(p)) { shown.add(p); group.append(audioItem(label, p)); }
      }
      box.prepend(group);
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
$('song-run').addEventListener('click', async () => {
  const caption = $('song-caption').value.trim();
  const lyrics = $('song-lyrics').value;
  const instrumental = $('song-instrumental').checked;
  if (!caption) return toast('스타일 설명을 입력하세요', true);
  if (!instrumental && !lyrics.trim()) return toast('가사를 입력하거나 "반주만"을 선택하세요', true);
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
  };
  const job = await call('song.create', params);
  watchJob(job, 'song-results', [['final', '결과'], ['song', 'AI 원곡'], ['accompaniment', '반주'],
    ['vocals', 'AI 보컬'], ['my_vocals', '내 목소리 보컬']]);
});

// ---------------- B. 악보 ----------------
const roll = new PianoRoll($('pianoroll'), () => updateScoreInfo());
roll.load({ bpm: 100, notes: [
  { start: 0, length: 1, pitch: 60, lyric: '도' }, { start: 1, length: 1, pitch: 62, lyric: '레' },
  { start: 2, length: 1, pitch: 64, lyric: '미' }, { start: 3, length: 1, pitch: 65, lyric: '파' },
] });

function updateScoreInfo() {
  const n = roll.notes.length;
  const end = roll.notes.reduce((m, x) => Math.max(m, x.start + x.length), 0);
  const bad = roll.overlaps().size;
  $('score-info').textContent = `음표 ${n}개 · ${(end * 60 / roll.bpm).toFixed(1)}초` + (bad ? ` · 겹친 음표 ${bad}개(빨간색)` : '');
}

$('score-bpm').addEventListener('change', () => { roll.bpm = Number($('score-bpm').value) || 100; updateScoreInfo(); });
$('score-snap').addEventListener('change', () => { roll.snap = Number($('score-snap').value); roll.draw(); });
$('score-play').addEventListener('click', () => roll.play());
$('score-stop').addEventListener('click', () => roll.stop());
$('score-new').addEventListener('click', () => { roll.load({ bpm: roll.bpm, notes: [] }); });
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
    $('score-bpm').value = roll.bpm;
  } catch (err) { toast('악보 파일을 읽을 수 없습니다: ' + err.message, true); }
});
$('score-save').addEventListener('click', async () => {
  const p = await api.saveFile('score.myvocal.json', [{ name: 'MYVOCAL 악보', extensions: ['json'] }]);
  if (p) { await api.writeText(p, JSON.stringify(roll.toScore(), null, 1)); toast('저장: ' + p); }
});
$('score-midi').addEventListener('click', async () => {
  const p = await api.saveFile('score.mid', [{ name: 'MIDI', extensions: ['mid'] }]);
  if (p) { await call('score.export_midi', { score: roll.toScore(), path: p }); toast('MIDI 저장: ' + p); }
});
$('score-ds').addEventListener('click', async () => {
  const p = await api.saveFile('score.ds', [{ name: 'DiffSinger', extensions: ['ds'] }]);
  if (p) { const r = await call('score.export_ds', { score: roll.toScore(), path: p }); toast(`.ds 저장 (구간 ${r.segments}개): ${p}`); }
});
$('score-acc-clear').addEventListener('click', () => { $('score-acc').value = ''; });

async function refreshDiffSinger() {
  let exps = [];
  try { exps = await call('diffsinger.list'); } catch { return; }
  for (const id of ['score-acoustic', 'score-variance']) {
    const sel = $(id);
    const cur = sel.value;
    const keep = id === 'score-variance' ? 1 : 0;
    [...sel.options].slice(keep).forEach((o) => o.remove());
    exps.forEach((x) => sel.append(el('option', { value: x }, x)));
    if ([...sel.options].some((o) => o.value === cur)) sel.value = cur;
  }
}

$('score-run').addEventListener('click', async () => {
  const engine = document.querySelector('input[name=score-engine]:checked').value;
  const params = {
    engine, score: roll.toScore(),
    acoustic_exp: $('score-acoustic').value, variance_exp: $('score-variance').value,
    key_shift: Number($('score-key').value), guide_wav: $('score-guide').value,
    voice: selectedVoice('score-voice'), pitch: Number($('score-pitch').value),
    accompaniment: $('score-acc').value || null,
  };
  if (engine === 'diffsinger' && !params.acoustic_exp) return toast('DiffSinger acoustic 모델이 없습니다. 설정에서 DiffSinger 폴더를 지정하세요', true);
  if (engine === 'guide' && !params.guide_wav) return toast('가이드 WAV를 선택하세요', true);
  const job = await call('score.render', params);
  watchJob(job, 'score-results', [['final', '결과'], ['vocal', '합성 보컬'], ['my_vocals', '내 목소리 보컬']]);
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
    el('button', { onclick: () => { $('rvc-dataset').value = d.path; $('rvc-name').value = d.name; } }, '이 데이터로 학습'),
    el('button', { onclick: () => api.openPath(d.path) }, '폴더 열기'))));
  refreshVoices();
}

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
  $('launch-info').textContent = `엔진 폴더: ${l.engineDir}\n데이터 폴더: ${l.dataDir}`;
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
  const names = { acestep: 'ACE-Step', demucs: 'Demucs', applio: 'Applio(RVC)', diffsinger: 'DiffSinger' };
  for (const [tool, r] of Object.entries(rep)) {
    box.append(el('div', { class: 'item' },
      el('div', { class: 'title ' + (r.ok ? 'okc' : 'err') }, `${names[tool]}: ${r.ok ? '준비됨' : '확인 필요'}`),
      ...r.problems.map((p) => el('div', { class: 'muted' }, '· ' + p))));
  }
}
