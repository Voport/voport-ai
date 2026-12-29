console.log('SCRIPT-START');
const { spawn } = require('child_process');
const fs = require('fs');
const os = require('os');
const path = require('path');
const CHROME = '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome';
const PORT = 9335;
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
  const tap = async (x, y) => {
    await send('Input.dispatchTouchEvent', { type: 'touchStart', touchPoints: [{ x, y, id: 0 }] });
    await send('Input.dispatchTouchEvent', { type: 'touchEnd', touchPoints: [] });
  };
  const scale = () => evaluate('window.__zs.scale');

  // 场景1：双击放大 → 保持 → 等待1秒 → 再双击 → 3.96 → 再双击 → 复位 1
  await evaluate(`document.getElementById('log').textContent = ''`);
  await tap(250, 300); await sleep(110); await tap(250, 300);
  const s1 = await scale();
  await sleep(1000);
  await tap(250, 300); await sleep(110); await tap(250, 300);
  const s2 = await scale();
  await sleep(1000);
  await tap(250, 300); await sleep(110); await tap(250, 300);
  const s3 = await scale();
  log(`双击1→${s1}，1s后双击2→${s2}，1s后双击3→${s3}`);
  const pass = s1 > 2 && s2 > 3.5 && s3 <= 1.001;
  log(pass ? 'PASS: 双击逐级放大→高倍率双击复位，符合预期' : 'FAIL: 多级双击行为异常');
  chrome.kill(); process.exit(pass ? 0 : 1);
}
main().catch(e => { console.error('ERROR:', e.message); process.exit(2); });
