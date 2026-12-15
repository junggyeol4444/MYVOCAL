// 화면(renderer)에 노출하는 기능만 골라서 연결 (Node 기능 직접 노출 안 함)
const { contextBridge, ipcRenderer } = require('electron');

contextBridge.exposeInMainWorld('myvocal', {
  call: (method, params) => ipcRenderer.invoke('engine:call', method, params),
  engineState: () => ipcRenderer.invoke('engine:state'),
  restartEngine: () => ipcRenderer.invoke('engine:restart'),
  launcher: () => ipcRenderer.invoke('launcher:get'),
  setEnginePython: (py) => ipcRenderer.invoke('launcher:setPython', py),
  openFile: (filters) => ipcRenderer.invoke('dialog:open', { filters }),
  openFiles: (filters) => ipcRenderer.invoke('dialog:openMany', { filters }),
  openFolder: () => ipcRenderer.invoke('dialog:open', { directory: true }),
  saveFile: (defaultPath, filters) => ipcRenderer.invoke('dialog:save', { defaultPath, filters }),
  readText: (p) => ipcRenderer.invoke('fs:readText', p),
  writeText: (p, text) => ipcRenderer.invoke('fs:writeText', p, text),
  openPath: (p) => ipcRenderer.invoke('shell:openPath', p),
  trash: (p) => ipcRenderer.invoke('fs:trash', p),
  showItem: (p) => ipcRenderer.invoke('shell:showItem', p),
  onEvent: (cb) => ipcRenderer.on('engine-event', (_e, msg) => cb(msg)),
  onState: (cb) => ipcRenderer.on('engine-state', (_e, st) => cb(st)),
  onStderr: (cb) => ipcRenderer.on('engine-stderr', (_e, text) => cb(text)),
});
