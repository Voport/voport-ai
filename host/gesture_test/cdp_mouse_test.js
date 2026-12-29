console.log('SCRIPT-START');
const { spawn } = require('child_process');
const fs = require('fs');
const os = require('os');
const path = require('path');
const CHROME = '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome';
const PORT = 9334;
const fixture = path.resolve(process.argv[2] || 'fixture.html');
const t0 = Date.now();
const log = (...a) => console.log(`[${((Date.now() - t0) / 1000).toFixed(2)}s]`, ...a);
const sleep = (ms) => new Promise(r => setTimeout(r, ms));

async function main() {
  const profile = fs.mkdtempSync(path.join(os.tmpdir(), 'cdp-prof-'));
  const chrome = spawn(CHROME, ['--headless=new', '--remote-debugging-port=' + PORT, '--user-data-dir=' + profile,
    '--no-first-run', '--no-default-browser-check', '--disable-gpu', '--no-sandbox', '--disable-dev-shm-usage',
    '--disable-extensions', '--hide-scrollbars', '--window-size=500,800', 'about:blank'], { stdio: 'ignore' });
  let listJson = null;
  for (let i = 0; i < 50; i++) {
    try { const res = await fetch(`http://127.0.0.1:${PORT}/json/list`); listJson = await res.json(); if (listJson.length) break; } catch (e) {}
    await sleep(100);
  }
  const ws = new WebSocket(listJson[0].webSocketDebuggerUrl);
  await new Promise((res, rej) => { ws.onopen = res; ws.onerror = rej; });
  let msgId = 0; const pending = new Map();
  ws.onmessage = (ev) => { const m = JSON.parse(ev.data); if (m.id && pending.has(m.id)) { pending.get(m.id)(m); pending.delete(m.id); } };
  const send = (method, params = {}) => new Promise((res) => { const id = ++msgId; pending.set(id, res); ws.send(JSON.stringify({ id, method, params })); });
  await send('Runtime.enable'); await send('Page.enable');
  await send('Page.navigate', { url: 'file://' + fixture });
  await sleep(600);
  const evaluate = async (expr) => { const r = await send('Runtime.evaluate', { expression: expr, returnByValue: true }); return r.result.result.value; };
  await evaluate(`document.getElementById('log').textContent = ''`);
  // 桌面鼠标双击：clickCount=2 一次性派发
  await send('Input.dispatchMouseEvent', { type: 'mousePressed', x: 250, y: 300, button: 'left', clickCount: 2 });
  await send('Input.dispatchMouseEvent', { type: 'mouseReleased', x: 250, y: 300, button: 'left', clickCount: 2 });
  log('mouse dblclick done');
  const s1 = await evaluate('window.__zs.scale');
  await sleep(400);
  const s2 = await evaluate('window.__zs.scale');
  log('dblclick 后 scale =', s1, '→ 400ms 后 =', s2);
  log('页面日志:\n' + await evaluate(`document.getElementById('log').textContent`));
  const pass = s1 > 1.5 && s2 > 1.5;
  log(pass ? 'PASS: 桌面鼠标双击放大正常' : 'FAIL: 桌面鼠标双击失效');
  chrome.kill(); process.exit(pass ? 0 : 1);
}
main().catch(e => { console.error('ERROR:', e.message); process.exit(2); });
