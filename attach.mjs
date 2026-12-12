import {createRequire} from 'node:module';
import {join} from 'node:path';
const require = createRequire(join(process.env.APPDATA, 'npm/node_modules/@deepseek-ai/dsh/package.json'));
const pty = require('node-pty');
const [exe, job, text] = process.argv.slice(2);
const term = pty.spawn(exe, ['attach', job], {cols:140, rows:40, cwd:process.cwd()});
let pasted = false, submitted = false, screen = '';
function finish(code) {
  term.kill();
  process.exit(code);
}
setTimeout(() => finish(1), 30000);
term.onExit(() => process.exit(submitted ? 0 : 1));
term.onData(data => {
  screen = (screen + data.replace(/\x1b\[[0-9;?]*[A-Za-z]/g, '')).slice(-8000);
  if (!pasted && /❯/.test(screen)) {
    pasted = true;
    screen = '';
    term.write('\x1b[200~' + text.replace(/[\x00-\x09\x0b-\x1f\x7f]/g, '') + '\x1b[201~');
  } else if (pasted && !submitted && (/Pasted text #\d+/.test(screen) || screen.includes('[AgentBus'))) {
    submitted = true;
    setTimeout(() => term.write('\r'), 350);
    setTimeout(() => finish(0), 3000);
  }
});