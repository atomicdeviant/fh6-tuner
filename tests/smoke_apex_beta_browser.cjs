'use strict';

const assert = require('node:assert/strict');
const {spawn} = require('node:child_process');
const dgram = require('node:dgram');
const fs = require('node:fs/promises');
const path = require('node:path');
const {setTimeout: delay} = require('node:timers/promises');

const [exe, url, udpPort, workspace] = process.argv.slice(2);
const userData = path.join(workspace, 'Chromium smoke profile');
const downloads = path.join(workspace, 'Browser downloads');
const browser = spawn(exe, ['--headless=new', '--disable-gpu', '--no-first-run',
  '--disable-background-networking', '--remote-debugging-port=0',
  `--user-data-dir=${userData}`, 'about:blank'], {windowsHide:true, stdio:'ignore'});
let socket;
const requests = [];

async function until(check, description, seconds = 12) {
  const end = Date.now() + seconds * 1000;
  while (Date.now() < end) {
    const result = await check();
    if (result) return result;
    await delay(100);
  }
  throw new Error(`Timed out: ${description}`);
}

async function main() {
  const portFile = path.join(userData, 'DevToolsActivePort');
  const port = (await until(() => fs.readFile(portFile, 'utf8').catch(() => null), 'Chromium startup')).split('\n')[0];
  const targets = await (await fetch(`http://127.0.0.1:${port}/json/list`)).json();
  socket = new WebSocket(targets.find(target => target.type === 'page').webSocketDebuggerUrl);
  const pending = new Map();
  let sequence = 0;
  socket.onmessage = event => {
    const message = JSON.parse(event.data);
    if (message.method === 'Network.requestWillBeSent') requests.push(message.params.request.url);
    if (!pending.has(message.id)) return;
    const {resolve, reject} = pending.get(message.id);
    pending.delete(message.id);
    if (message.error) reject(new Error(message.error.message));
    else resolve(message.result);
  };
  await new Promise((resolve, reject) => {
    socket.onopen = resolve;
    socket.onerror = reject;
  });
  function send(method, params = {}) {
    return new Promise((resolve, reject) => {
      const id = ++sequence;
      pending.set(id, {resolve, reject});
      socket.send(JSON.stringify({id, method, params}));
    });
  }
  async function js(code) {
    const outcome = await send('Runtime.evaluate', {
      expression: `(async()=>{const $=id=>document.getElementById(id);return (${code});})()`,
      returnByValue:true, awaitPromise:true
    });
    if (outcome.exceptionDetails) throw new Error(outcome.exceptionDetails.exception.description);
    return outcome.result.value;
  }
  const dom = (code, description) => until(() => js(code).catch(() => false), description);
  await send('Page.enable');
  await send('Network.enable');
  await fs.mkdir(downloads);
  await send('Browser.setDownloadBehavior', {behavior:'allow', downloadPath:downloads});
  await send('Page.navigate', {url});
  await dom("$('connection').dataset.state==='waiting'", 'first waiting state');
  assert(await js("!$('connection-details').hidden && $('connection-toggle').ariaExpanded==='true'"));
  assert(await js(`$('udp-port').textContent==='${udpPort}' && getComputedStyle($('nav-cars')).display==='none'`));
  await js("$('close-connection-setup').click()");
  await send('Page.reload');
  await dom("$('connection').dataset.state==='waiting'", 'waiting after reload');
  assert(await js("$('connection-details').hidden"));
  await js("$('connection-toggle').click(), $('dash-demo').click()");
  await dom("$('connection').dataset.state==='demo' && $('connection-result').textContent.includes('unverified')", 'demo state');
  assert(await js("!$('connection-details').hidden"));
  const packet = Buffer.alloc(323);
  packet.writeInt32LE(1, 0);
  packet.writeUInt32LE(1, 4);
  packet.writeFloatLE(7500, 8);
  packet.writeFloatLE(3800, 16);
  [1368, 1, 470, 1, 6].forEach((value, index) => packet.writeInt32LE(value, 212 + index * 4));
  packet.writeFloatLE(21, 256);
  packet[319] = 3;
  const sender = dgram.createSocket('udp4');
  try { await new Promise((resolve, reject) => sender.send(packet, Number(udpPort), '127.0.0.1', error => error ? reject(error) : resolve())); }
  finally { sender.close(); }
  await dom("$('connection').dataset.state==='live' && $('car-name').textContent.includes('BMW') && $('dashboard').dataset.source==='live'", 'fresh BMW packet supersedes demo');
  await dom("$('connection').dataset.state==='stale'", 'stale receiver');
  await dom("$('manual-saved').options.length>1", 'saved manual profile');
  await js("$('manual-saved').selectedIndex=1, $('manual-saved').dispatchEvent(new Event('change'))");
  assert(await js("$('manual-style').value==='road' && $('manual-generate').disabled"));
  await js("$('manual-confirm').click(), $('manual-generate').click()");
  await dom("!$('manual-output').hidden && $('manual-pages').innerText.includes('psi')", 'Road sheet in browser');
  assert(await js("$('manual-notes').innerText.includes('Locked or unconfirmed')"));
  // Capture the copied text inside the page without touching the system clipboard.
  await js("Object.defineProperty(navigator,'clipboard',{value:{writeText:async text=>{window.copiedSheet=text;}}}), $('manual-copy').click()");
  await dom("window.copiedSheet?.includes('LOCKED OR UNCONFIRMED')", 'text sent to the clipboard handler');
  await js("$('manual-download').click()");
  const textFile = await until(async () => (await fs.readdir(downloads)).find(file => file.endsWith('.txt')), 'manual text download');
  assert.equal(await fs.readFile(path.join(downloads, textFile), 'utf8'), await js('window.copiedSheet'));
  await send('Page.navigate', {url:url + '/studio'});
  await dom("$('studio-status')?.textContent.startsWith('Ready.')", 'offline Studio editor');
  assert(await js("$('launch-panel').hidden && getComputedStyle($('launch-panel')).display==='none'"));
  await js("$('add').click(), $('save').click()");
  await dom("$('studio-status').textContent.includes('Saved') && !$('export').disabled", 'edited and saved local Studio project');
  await js("$('export').click()");
  const jsonFile = await until(async () => (await fs.readdir(downloads)).find(file => file.endsWith('.json')), 'offline Studio geometry export');
  assert(JSON.parse(await fs.readFile(path.join(downloads, jsonFile), 'utf8')));
  assert(!requests.some(request => /\/api\/(macro|drive-tune|garage|studio\/launch)(\/|$)/.test(request)));
  console.log('PASS: headless Drive setup, waiting/demo/live/stale, manual export and offline Studio edit/save/geometry export.');
}

main().catch(error => {
  console.error(error);
  process.exitCode = 1;
}).finally(() => {
  socket?.close();
  browser.kill();
});
