const { app, BrowserWindow, WebContentsView, Menu, Tray, nativeImage, session, safeStorage, ipcMain, shell } = require('electron');
if (require('electron-squirrel-startup')) app.quit();
const fs = require('node:fs');
const path = require('node:path');
const crypto = require('node:crypto');
const os = require('node:os');
const { spawn } = require('node:child_process');
const { ORIGIN, APP_URL, allowedNavigation, allowedExternal, DOCS } = require('./policy.cjs');

let window, view, settings, tray, worker, stopping = false, registering = false;
let status = { status: '請登入 AI Manager，登入後會自動連接本機' };
let root, credentialsPath, identityPath, desktopSession;
let failures = 0, reconnecting = false;
const single = app.requestSingleInstanceLock();
if (!single) app.quit();
app.on('second-instance', () => { window?.show(); window?.focus(); });

function identity() {
  if (fs.existsSync(identityPath)) return fs.readFileSync(identityPath, 'utf8').trim();
  const id = crypto.randomBytes(16).toString('hex');
  fs.writeFileSync(identityPath, id, { mode: 0o600 });
  return id;
}
function encryptedWrite(data) {
  if (!safeStorage.isEncryptionAvailable()) throw Error('Windows 加密儲存無法使用');
  const tmp = credentialsPath + '.tmp';
  fs.writeFileSync(tmp, safeStorage.encryptString(JSON.stringify(data)), { mode: 0o600 });
  fs.renameSync(tmp, credentialsPath);
}
function stored() {
  try { return JSON.parse(safeStorage.decryptString(fs.readFileSync(credentialsPath))); }
  catch { return null; }
}
function setStatus(next) {
  status = next;
  settings?.webContents.send('desktop:status', next);
}
function startWorker(credentials) {
  if (worker || stopping || reconnecting) return;
  const executable = path.join(process.resourcesPath, 'ai-manager-worker.exe');
  if (!app.isPackaged) {
    setStatus({ status: '開發模式：請先以 PyInstaller 建置 worker；正式安裝包內已包含', machine: credentials.machine_name });
    return;
  }
  worker = spawn(executable, [], { windowsHide: true, stdio: ['pipe', 'pipe', 'pipe'] });
  worker.stdin.end(JSON.stringify({ ...credentials, url: ORIGIN, root: path.join(root, 'work') }) + '\n');
  let buffer = '';
  worker.stdout.on('data', chunk => {
    buffer += chunk.toString();
    const lines = buffer.split('\n'); buffer = lines.pop();
    for (const line of lines) {
      try { setStatus(JSON.parse(line)); failures = 0; } catch {}
    }
  });
  // No credentials or raw process diagnostics are sent to renderer/logs.
  worker.stderr.on('data', () => {});
  worker.on('error', () => setStatus({ status: '本機執行程序無法啟動；請重新安裝或檢查防毒隔離紀錄' }));
  worker.on('exit', () => {
    worker = null;
    if (!stopping && !reconnecting && failures++ < 3) setTimeout(() => startWorker(credentials), 5000);
  });
}
async function registerAfterLogin() {
  if (registering || stored()) return;
  registering = true;
  try {
    const me = await desktopSession.fetch(ORIGIN + '/ai/api/me', { credentials: 'include' });
    if (!me.ok) return;
    const response = await desktopSession.fetch(ORIGIN + '/ai/api/desktop/register', {
      method: 'POST', credentials: 'include', headers: { 'Content-Type': 'application/json', Origin: ORIGIN },
      body: JSON.stringify({ installation_id: identity(), label: os.hostname().replace(/[^A-Za-z0-9_-]/g, '_').slice(0, 45) || 'windows' })
    });
    if (!response.ok) { setStatus({ status: '電腦註冊失敗或授權已撤銷，請在管理頁檢查機器設定' }); return; }
    const credentials = await response.json();
    encryptedWrite(credentials);
    startWorker(credentials);
  } catch {
    setStatus({ status: '等待伺服器連線' });
  } finally { registering = false; }
}
function openSettings() {
  if (settings) { settings.show(); settings.focus(); return; }
  settings = new BrowserWindow({ width: 780, height: 760, title: 'AI Manager · 本機設定',
    webPreferences: { preload: path.join(__dirname, 'settings-preload.cjs'), contextIsolation: true, nodeIntegration: false, sandbox: true } });
  settings.loadFile(path.join(__dirname, 'settings.html'));
  settings.webContents.setWindowOpenHandler(() => ({ action: 'deny' }));
  settings.webContents.on('will-navigate', event => event.preventDefault());
  settings.on('closed', () => { settings = null; });
}
function guard(event) {
  if (!settings || event.sender !== settings.webContents || event.senderFrame !== settings.webContents.mainFrame) throw Error('Invalid settings caller');
}
ipcMain.handle('desktop:read', event => {
  guard(event);
  const work = path.join(root, 'work');
  return { status, tools: fs.existsSync(path.join(work, 'TOOLS.md')) ? fs.readFileSync(path.join(work, 'TOOLS.md'), 'utf8') : '工具清單尚未產生',
    notes: fs.existsSync(path.join(work, 'TOOLS.notes.md')) ? fs.readFileSync(path.join(work, 'TOOLS.notes.md'), 'utf8') : '',
    startup: app.getLoginItemSettings().openAtLogin, root: work };
});
ipcMain.handle('desktop:notes', (event, notes) => {
  guard(event);
  if (typeof notes !== 'string' || notes.length > 60000) throw Error('Notes too long');
  const work = path.join(root, 'work'); fs.mkdirSync(work, { recursive: true });
  fs.writeFileSync(path.join(work, 'TOOLS.notes.md'), notes, 'utf8');
  fs.writeFileSync(path.join(work, 'refresh-tools'), Date.now().toString());
});
ipcMain.handle('desktop:refresh', event => {
  guard(event);
  const work = path.join(root, 'work'); fs.mkdirSync(work, { recursive: true });
  fs.writeFileSync(path.join(work, 'refresh-tools'), Date.now().toString());
});
ipcMain.handle('desktop:startup', (event, enabled) => { guard(event); app.setLoginItemSettings({ openAtLogin: !!enabled }); });
ipcMain.handle('desktop:folder', event => { guard(event); return shell.openPath(path.join(root, 'work')); });
ipcMain.handle('desktop:docs', (event, url) => { guard(event); if (DOCS.has(url)) return shell.openExternal(url); throw Error('Invalid documentation link'); });
ipcMain.handle('desktop:reconnect', async event => {
  guard(event);
  reconnecting = true;
  try {
    if (worker) {
      const current = worker;
      await new Promise(resolve => {
        current.once('exit', resolve);
        if (process.platform === 'win32') spawn('taskkill', ['/PID', String(current.pid), '/T', '/F'], { windowsHide: true });
        else current.kill();
      });
    }
    fs.rmSync(credentialsPath, { force: true });
  } finally { reconnecting = false; }
  return registerAfterLogin();
});
app.whenReady().then(() => {
  root = app.getPath('userData'); fs.mkdirSync(root, { recursive: true });
  credentialsPath = path.join(root, 'machine.encrypted'); identityPath = path.join(root, 'installation-id');
  desktopSession = session.fromPartition('persist:ai-manager');
  window = new BrowserWindow({ width: 1440, height: 1000, minWidth: 900, minHeight: 650, title: 'AI Manager',
    webPreferences: { contextIsolation: true, nodeIntegration: false, sandbox: true } });
  view = new WebContentsView({ webPreferences: { session: desktopSession, contextIsolation: true, nodeIntegration: false, sandbox: true } });
  window.contentView.addChildView(view);
  const resize = () => { const [width, height] = window.getContentSize(); view.setBounds({ x: 0, y: 0, width, height }); };
  resize(); window.on('resize', resize);
  view.webContents.on('will-navigate', (event, url) => { if (!allowedNavigation(url)) event.preventDefault(); });
  view.webContents.on('will-redirect', (event, url) => { if (!allowedNavigation(url)) event.preventDefault(); });
  view.webContents.setWindowOpenHandler(({ url }) => { if (allowedExternal(url)) shell.openExternal(url); return { action: 'deny' }; });
  desktopSession.setPermissionRequestHandler((contents, permission, callback) => callback(contents === view.webContents && allowedNavigation(contents.getURL()) && permission === 'clipboard-sanitized-write'));
  desktopSession.on('will-download', (event, item, contents) => {
    if (contents !== view.webContents || !allowedNavigation(item.getURL())) event.preventDefault();
  });
  view.webContents.on('did-finish-load', registerAfterLogin);
  view.webContents.loadURL(APP_URL);
  window.on('close', event => { if (!stopping) { event.preventDefault(); window.hide(); } });
  const icon = nativeImage.createFromPath(path.join(__dirname, 'tray.png'));
  tray = new Tray(icon); tray.setToolTip('AI Manager');
  tray.setContextMenu(Menu.buildFromTemplate([
    { label: '開啟 AI Manager', click: () => window.show() }, { label: '本機設定與工具', click: openSettings },
    { label: '退出', click: () => app.quit() }
  ])); tray.on('double-click', () => window.show());
  Menu.setApplicationMenu(Menu.buildFromTemplate([
    { label: 'AI Manager', submenu: [{ label: '本機設定與工具', click: openSettings }, { label: '重新載入', click: () => view.webContents.reload() }, { type: 'separator' }, { role: 'quit', label: '退出' }] },
    { label: '編輯', submenu: [{ role: 'undo' }, { role: 'redo' }, { role: 'cut' }, { role: 'copy' }, { role: 'paste' }, { role: 'selectAll' }] }
  ]));
  if (!fs.existsSync(path.join(root, 'startup-configured'))) {
    app.setLoginItemSettings({ openAtLogin: true });
    fs.writeFileSync(path.join(root, 'startup-configured'), '1');
  }
  const credentials = stored(); if (credentials) startWorker(credentials);
  setInterval(registerAfterLogin, 5000).unref();
});
app.on('before-quit', () => {
  stopping = true;
  if (worker?.pid) {
    if (process.platform === 'win32') spawn('taskkill', ['/PID', String(worker.pid), '/T', '/F'], { windowsHide: true });
    else worker.kill();
  }
});
app.on('window-all-closed', () => { if (stopping) app.quit(); });
