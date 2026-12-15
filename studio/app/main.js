// MYVOCAL Studio — Electron 메인 프로세스
// 파이썬 엔진(studio/engine/main.py)을 자식 프로세스로 실행하고 표준입출력(JSON 한 줄)으로 통신합니다.
const { app, BrowserWindow, ipcMain, dialog, shell, session } = require('electron');
const { spawn } = require('child_process');
const fs = require('fs');
const path = require('path');
const readline = require('readline');

const DATA_DIR = () => path.join(app.getPath('userData'), 'data');
const LAUNCHER = () => path.join(app.getPath('userData'), 'launcher.json');

function engineDir() {
  // 개발 실행: ../engine, 설치본: resources/engine
  const packaged = path.join(process.resourcesPath || '', 'engine');
  if (app.isPackaged && fs.existsSync(path.join(packaged, 'main.py'))) return packaged;
  return path.join(__dirname, '..', 'engine');
}

// 설치본에 같이 묶인 엔진 실행 파일 (PyInstaller). 있으면 파이썬 설치 없이 바로 사용.
function bundledEngine() {
  if (!app.isPackaged) return '';
  const exe = path.join(process.resourcesPath, 'engine-bin', process.platform === 'win32' ? 'myvocal-engine.exe' : 'myvocal-engine');
  return fs.existsSync(exe) ? exe : '';
}

function readLauncher() {
  try { return JSON.parse(fs.readFileSync(LAUNCHER(), 'utf-8')); } catch { return {}; }
}

function enginePython() {
  return process.env.MYVOCAL_PYTHON || readLauncher().python || (process.platform === 'win32' ? 'python' : 'python3');
}

// 엔진 실행 방법: 사용자가 python을 직접 지정했으면 그것, 아니면 묶인 실행 파일, 없으면 기본 python
function engineCommand() {
  const custom = process.env.MYVOCAL_PYTHON || readLauncher().python;
  const bundled = bundledEngine();
  if (!custom && bundled) return { cmd: bundled, args: ['--data-dir', DATA_DIR()], label: bundled };
  const py = enginePython();
  return { cmd: py, args: [path.join(engineDir(), 'main.py'), '--data-dir', DATA_DIR()], label: py };
}

let win = null;
let engine = null;
let nextId = 1;
const pending = new Map();
let engineState = { running: false, error: '', python: '' };

function send(channel, payload) {
  if (win && !win.isDestroyed()) win.webContents.send(channel, payload);
}

function startEngine() {
  stopEngine();
  const { cmd, args, label } = engineCommand();
  const py = label;
  engineState = { running: false, error: '', python: py };
  let proc;
  try {
    proc = spawn(cmd, args, {
      env: { ...process.env, PYTHONIOENCODING: 'utf-8', PYTHONUNBUFFERED: '1' },
      windowsHide: true,
    });
  } catch (err) {
    engineState.error = String(err);
    send('engine-state', engineState);
    return;
  }
  engine = proc;
  const rl = readline.createInterface({ input: proc.stdout });
  rl.on('line', (line) => {
    let msg;
    try { msg = JSON.parse(line); } catch { return; }
    if (msg.event === 'ready') {
      engineState.running = true;
      send('engine-state', engineState);
    } else if (msg.event) {
      send('engine-event', msg);
    } else if (pending.has(msg.id)) {
      const { resolve, reject } = pending.get(msg.id);
      pending.delete(msg.id);
      if ('error' in msg) reject(new Error(msg.error)); else resolve(msg.result);
    }
  });
  let errTail = '';
  proc.stderr.on('data', (d) => {
    errTail = (errTail + d.toString('utf-8')).slice(-4000);
    send('engine-stderr', d.toString('utf-8'));
  });
  proc.on('error', (err) => {
    engineState = { running: false, error: `파이썬 엔진을 실행할 수 없습니다 (${py}): ${err.message}`, python: py };
    send('engine-state', engineState);
  });
  proc.on('exit', (code) => {
    if (engine === proc) engine = null;
    for (const { reject } of pending.values()) reject(new Error('엔진이 종료되었습니다'));
    pending.clear();
    if (engineState.running || !engineState.error) {
      engineState = { running: false, error: `엔진 종료 (코드 ${code})\n${errTail.slice(-1500)}`, python: py };
      send('engine-state', engineState);
    }
  });
}

function stopEngine() {
  if (!engine) return;
  const proc = engine;
  engine = null;
  try { proc.stdin.write(JSON.stringify({ id: 0, method: 'shutdown' }) + '\n'); } catch { /* 이미 종료 */ }
  setTimeout(() => { if (proc.exitCode === null) proc.kill(); }, 3000);
}

function callEngine(method, params) {
  return new Promise((resolve, reject) => {
    if (!engine || !engineState.running) return reject(new Error('엔진이 실행 중이 아닙니다. 설정에서 엔진 파이썬을 확인하세요.'));
    const id = nextId++;
    pending.set(id, { resolve, reject });
    engine.stdin.write(JSON.stringify({ id, method, params: params || {} }) + '\n');
  });
}

function createWindow() {
  win = new BrowserWindow({
    width: 1360,
    height: 900,
    title: 'MYVOCAL Studio',
    webPreferences: {
      preload: path.join(__dirname, 'preload.js'),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
    },
  });
  win.removeMenu();
  win.loadFile(path.join(__dirname, 'renderer', 'index.html'));
  win.webContents.on('did-finish-load', () => send('engine-state', engineState));
  // 외부 링크는 기본 브라우저로
  win.webContents.setWindowOpenHandler(({ url }) => { shell.openExternal(url); return { action: 'deny' }; });
}

app.whenReady().then(() => {
  // 녹음(마이크)만 허용
  session.defaultSession.setPermissionRequestHandler((wc, permission, cb) => cb(permission === 'media'));
  session.defaultSession.setPermissionCheckHandler((wc, permission) => permission === 'media');

  ipcMain.handle('engine:call', (_e, method, params) => callEngine(method, params));
  ipcMain.handle('engine:state', () => engineState);
  ipcMain.handle('engine:restart', () => { startEngine(); return true; });
  ipcMain.handle('launcher:get', () => ({
    python: readLauncher().python || '', bundled: bundledEngine(), running: engineState.python,
    engineDir: engineDir(), dataDir: DATA_DIR(),
  }));
  ipcMain.handle('launcher:setPython', (_e, py) => {
    const cur = readLauncher();
    cur.python = py;
    fs.mkdirSync(path.dirname(LAUNCHER()), { recursive: true });
    fs.writeFileSync(LAUNCHER(), JSON.stringify(cur, null, 2), 'utf-8');
    startEngine();
    return true;
  });
  ipcMain.handle('dialog:open', async (_e, opts) => {
    const r = await dialog.showOpenDialog(win, {
      properties: [opts && opts.directory ? 'openDirectory' : 'openFile'],
      filters: (opts && opts.filters) || [],
    });
    return r.canceled ? '' : r.filePaths[0];
  });
  ipcMain.handle('dialog:openMany', async (_e, opts) => {
    const r = await dialog.showOpenDialog(win, {
      properties: ['openFile', 'multiSelections'],
      filters: (opts && opts.filters) || [],
    });
    return r.canceled ? [] : r.filePaths;
  });
  ipcMain.handle('dialog:save', async (_e, opts) => {
    const r = await dialog.showSaveDialog(win, {
      defaultPath: (opts && opts.defaultPath) || '',
      filters: (opts && opts.filters) || [],
    });
    return r.canceled ? '' : r.filePath;
  });
  ipcMain.handle('fs:readText', (_e, p) => fs.readFileSync(p, 'utf-8'));
  ipcMain.handle('fs:writeText', (_e, p, text) => { fs.writeFileSync(p, text, 'utf-8'); return true; });
  ipcMain.handle('shell:openPath', (_e, p) => shell.openPath(p));
  // 녹음 파일 삭제: 확인 후 휴지통으로 이동 (복구 가능)
  ipcMain.handle('fs:trash', async (_e, p) => {
    const r = await dialog.showMessageBox(win, {
      type: 'warning', buttons: ['휴지통으로 이동', '취소'], defaultId: 1, cancelId: 1,
      message: '이 파일을 휴지통으로 옮길까요?', detail: p,
    });
    if (r.response !== 0) return false;
    await shell.trashItem(p);
    for (const ext of ['.lab', '.txt']) {
      const side = p.replace(/\.wav$/i, ext);
      if (side !== p && fs.existsSync(side)) await shell.trashItem(side);
    }
    return true;
  });
  ipcMain.handle('shell:showItem', (_e, p) => { shell.showItemInFolder(p); return true; });

  createWindow();
  startEngine();
});

app.on('window-all-closed', () => {
  stopEngine();
  app.quit();
});
