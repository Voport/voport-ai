// CDP 驱动 Chrome 做触摸双击测试：复现「双击放大后立马缩小回来」
// 用法: node cdp_tap_test.js <fixture路径>
console.log('SCRIPT-START');
const { spawn } = require('child_process');
const fs = require('fs');
const os = require('os');
const path = require('path');

const CHROME = '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome';
const PORT = 9333;
const fixture = path.resolve(process.argv[2] || 'fixture.html');
const t0 = Date.now();
const log = (...a) => console.log(`[${((Date.now() - t0) / 1000).toFixed(2)}s]`, ...a);

function sleep(ms) { return new Promise(r => setTimeout(r, ms)); }

async function main() {
  const profile = fs.mkdtempSync(path.join(os.tmpdir(), 'cdp-prof-'));
  const chrome = spawn(CHROME, [
    '--headless=new', '--remote-debugging-port=' + PORT,
    '--user-data-dir=' + profile, '--no-first-run', '--no-default-browser-check',
    '--disable-gpu', '--no-sandbox', '--disable-dev-shm-usage',
    '--disable-extensions', '--hide-scrollbars',
    '--window-size=500,800', 'about:blank',
  ], { stdio: 'ignore' });
  chrome.on('exit', (c) => log('chrome-exit', c));
  log('chrome spawned');

  let listJson = null;
  for (let i = 0; i < 50; i++) {
    try {
      const res = await fetch(`http://127.0.0.1:${PORT}/json/list`);
      listJson = await res.json();
      if (listJson.length) break;
    } catch (e) {}
    await sleep(100);
  }
  log('devtools list:', JSON.stringify(listJson || []).slice(0, 150));
  if (!listJson || !listJson.length) throw new Error('chrome devtools 未就绪');
  const ws = new WebSocket(listJson[0].webSocketDebuggerUrl);
  ws.onerror = (e) => log('ws-error', e.message || String(e));
  await new Promise((res, rej) => { ws.onopen = res; ws.onerror = rej; });
  log('ws connected');

  let msgId = 0;
  const pending = new Map();
  ws.onmessage = (ev) => {
    const m = JSON.parse(ev.data);
    if (!m.id) log('<< event:', m.method || '?');
    if (m.id && pending.has(m.id)) { pending.get(m.id)(m); pending.delete(m.id); }
  };
  ws.onclose = () => log('<< ws closed');
  const send = (method, params = {}) => new Promise((res, rej) => {
    const id = ++msgId;
    pending.set(id, (m) => {
      if (m.error) rej(new Error(method + ': ' + JSON.stringify(m.error)));
      else res(m);
    });
    ws.send(JSON.stringify({ id, method, params }));
    setTimeout(() => { if (pending.has(id)) { pending.delete(id); rej(new Error(method + ' timeout')); } }, 4000);
  });

  await send('Runtime.enable');
  await send('Page.enable');
  const nav = await send('Page.navigate', { url: 'file://' + fixture });
  if (nav.result && nav.result.errorText) throw new Error('navigate fail: ' + nav.result.errorText);
  await sleep(600);
  log('page loaded');

  const evaluate = async (expr) => {
    const r = await send('Runtime.evaluate', { expression: expr, returnByValue: true });
    if (r.result && r.result.exceptionDetails) throw new Error('eval exception: ' + JSON.stringify(r.result.exceptionDetails.exception));
    return r.result.result.value;
  };

  const tap = async (x, y) => {
    await send('Input.dispatchTouchEvent', { type: 'touchStart', touchPoints: [{ x, y, id: 0 }] });
    await send('Input.dispatchTouchEvent', { type: 'touchEnd', touchPoints: [] });
  };

  await evaluate(`document.getElementById('log').textContent = ''`);

  // 快速双击（间隔 ~110ms，模拟真人快速连点）
  await tap(250, 300);
  await sleep(110);
  await tap(250, 300);
  log('double tap done');

  const sAt150 = await evaluate('window.__zs.scale');
  await sleep(500);
  const sAt650 = await evaluate('window.__zs.scale');
  const evlog = await evaluate(`document.getElementById('log').textContent`);

  log('双击后 150ms scale =', sAt150);
  log('双击后 650ms scale =', sAt650);
  log('--- 页面事件日志 ---\n' + evlog);
  const pass = sAt150 > 1.5 && sAt650 > 1.5;
  log(pass ? 'PASS: 双击放大且保持' : 'FAIL: ' + (sAt150 <= 1.5 ? '没放大' : '放大后又被复位'));
  chrome.kill();
  process.exit(pass ? 0 : 1);
}

main().catch((e) => { console.error('ERROR:', e.message); process.exit(2); });
