const $ = id => document.getElementById(id);
const showStatus = value => { $('status').textContent = value.status + (value.machine ? ' · ' + value.machine : '') + (value.job ? ' · ' + value.job : ''); };
async function load() { const data = await window.desktop.read(); showStatus(data.status); $('tools').textContent = data.tools; $('startup').checked = data.startup; if (document.activeElement !== $('notes')) $('notes').value = data.notes; }
function action(fn) { return async () => { try { await fn(); $('feedback').textContent = '已完成'; } catch (e) { $('feedback').textContent = e.message; } }; }
$('refresh').onclick = action(async () => { await window.desktop.refresh(); $('feedback').textContent = '正在重新檢查'; });
$('folder').onclick = action(() => window.desktop.folder());
$('reconnect').onclick = action(() => window.desktop.reconnect());
$('save').onclick = action(() => window.desktop.notes($('notes').value));
$('startup').onchange = action(() => window.desktop.startup($('startup').checked));
for (const button of document.querySelectorAll('[data-url]')) button.onclick = action(() => window.desktop.docs(button.dataset.url));
window.desktop.onStatus(showStatus); load(); setInterval(load, 10000);
