const { contextBridge, ipcRenderer } = require('electron');
contextBridge.exposeInMainWorld('desktop', {
  read: () => ipcRenderer.invoke('desktop:read'),
  notes: text => ipcRenderer.invoke('desktop:notes', text),
  refresh: () => ipcRenderer.invoke('desktop:refresh'),
  startup: enabled => ipcRenderer.invoke('desktop:startup', enabled),
  folder: () => ipcRenderer.invoke('desktop:folder'),
  docs: url => ipcRenderer.invoke('desktop:docs', url),
  reconnect: () => ipcRenderer.invoke('desktop:reconnect'),
  onStatus: callback => ipcRenderer.on('desktop:status', (_event, value) => callback(value))
});
