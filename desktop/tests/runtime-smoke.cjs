// Real Electron lifecycle with isolated userData and a mocked HTTPS service.
const { app, session, BrowserWindow, Menu, safeStorage } = require('electron');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const os = require('node:os');
const root = fs.mkdtempSync(path.join(os.tmpdir(), 'ai-manager-electron-test-'));
app.setPath('userData', root);
app.setLoginItemSettings = () => {};
app.getLoginItemSettings = () => ({openAtLogin:true});
let registered = 0;
app.whenReady().then(async () => {
  // Headless Linux has no OS keyring. This fixture-only fallback is never
  // used by the Windows application or its Windows CI validation.
  if (process.platform === 'linux') safeStorage.setUsePlainTextEncryption(true);
  const ses = session.fromPartition('persist:ai-manager');
  await ses.cookies.set({url:'https://nex11.me/ai/',name:'ai_session',value:'test-cookie',path:'/ai',secure:true});
  await ses.protocol.handle('https', async request => {
    const url = new URL(request.url);
    if (url.pathname === '/ai/api/me') return Response.json({username:'yh'});
    if (url.pathname === '/ai/api/desktop/register') {
      const data = await request.json();
      assert.match(data.installation_id, /^[0-9a-f]{32}$/);
      registered++;
      return Response.json({machine_name:'fixture-windows',machine_token:'fixture-secret'});
    }
    return new Response('<html><head><title>AI Manager fixture</title></head><body>Shared management interface</body></html>', {headers:{'Content-Type':'text/html'}});
  });
  require('../main.cjs');
  const deadline = Date.now()+30000;
  while (!fs.existsSync(path.join(root,'machine.encrypted')) && Date.now()<deadline) await new Promise(r=>setTimeout(r,250));
  assert.equal(registered,1,'login automatically registers exactly once');
  const encrypted = fs.readFileSync(path.join(root,'machine.encrypted'));
  assert.equal(encrypted.includes(Buffer.from('fixture-secret')),false);
  assert.equal(JSON.parse(safeStorage.decryptString(encrypted)).machine_name,'fixture-windows');
  Menu.getApplicationMenu().items[0].submenu.items[0].click();
  while (BrowserWindow.getAllWindows().length < 2 && Date.now()<deadline) await new Promise(r=>setTimeout(r,100));
  const settings = BrowserWindow.getAllWindows().find(w=>w.getTitle().includes('本機'));
  assert.ok(settings);
  if (settings.webContents.isLoading()) await new Promise(r=>settings.webContents.once('did-finish-load',r));
  const native = await settings.webContents.executeJavaScript('({node:typeof require, bridge:typeof window.desktop, startup:document.getElementById("startup").checked})');
  assert.equal(native.node,'undefined');
  assert.equal(native.bridge,'object');
  await settings.webContents.executeJavaScript('window.desktop.notes("fixture custom tool")');
  assert.equal(fs.readFileSync(path.join(root,'work','TOOLS.notes.md'),'utf8'),'fixture custom tool');
  await settings.webContents.capturePage().then(image=>fs.writeFileSync(path.join(root,'settings.png'),image.toPNG()));
  console.log('PASS: Electron login registration, encrypted credentials, native settings isolation, notes editing');
  app.quit();
}).catch(error=>{console.error(error); app.exit(1);});
setTimeout(()=>{console.error('Electron smoke timeout');app.exit(1);},40000).unref();
