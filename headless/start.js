// Starts Playwright's headless Chrome and passes the connector's link to it.
// Chrome only listens inside this container (9222), so port 9223 is relayed to it. If Chrome stops, this stops too
// and Docker starts both again.
const { spawn } = require('child_process'), net = require('net'), fs = require('fs');
const root = '/ms-playwright/';
const dir = fs.readdirSync(root).filter(d => d.startsWith('chromium_headless_shell-')).sort().pop();
const chrome = spawn(root + dir + '/chrome-headless-shell-linux64/chrome-headless-shell',
  ['--remote-debugging-port=9222', '--user-data-dir=/tmp/profile', '--disable-dev-shm-usage', '--disable-gpu',
   '--no-first-run', '--disable-background-networking', '--mute-audio', 'about:blank'], { stdio: 'inherit' });
chrome.on('exit', c => process.exit(c || 1));
for (const s of ['SIGTERM', 'SIGINT']) process.on(s, () => { chrome.kill('SIGTERM'); setTimeout(() => process.exit(0), 3000); });
net.createServer(a => {
  const b = net.connect(9222, '127.0.0.1');
  a.pipe(b).pipe(a);
  for (const [x, y] of [[a, b], [b, a]]) { x.on('error', () => y.destroy()); x.on('close', () => y.destroy()); }
}).listen(9223, '0.0.0.0');
