console.log('probe-start');
const { spawn } = require('child_process');
const c = spawn('/Applications/Google Chrome.app/Contents/MacOS/Google Chrome', ['--version'], { stdio: 'pipe' });
c.on('error', (e) => console.log('spawn-error:', e.message));
c.stdout.on('data', d => console.log('chrome-out:', d.toString().trim()));
c.on('exit', (code) => { console.log('chrome-exit', code); });
c.on('close', () => console.log('chrome-close'));
setTimeout(() => { console.log('loop-alive'); }, 300);
