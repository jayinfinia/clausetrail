// Screenshots and a captioned walkthrough of the fictional demo, taken from the running app.
//
//   npm install --no-save playwright && npx playwright install chromium   (once)
//   PYTHON=.venv/bin/python node scripts/record_demo.cjs                  (needs ffmpeg for the video)
//   ... node scripts/record_demo.cjs --screenshots                        (no video)
//
// Starts its own copy of the app with an empty temporary database, so your data is never touched, and with every
// model setting blanked, so nothing is sent or billed. Every screen is what the app rendered. Two things are added
// to the video: a pointer drawn over the page, and a caption bar below it. Waits inside cut() are removed.
const {spawn, spawnSync} = require('node:child_process');
const fs = require('node:fs');
const net = require('node:net');
const os = require('node:os');
const path = require('node:path');
const {chromium} = require('playwright');

const ROOT = path.resolve(__dirname, '..');
const IMAGES = path.join(ROOT, 'docs/img/demo');
const VIDEO = path.join(ROOT, 'docs/demo/walkthrough.mp4');
const FIXTURES = fs.readdirSync(path.join(ROOT, 'demo/fixtures')).filter(name => /^\d\d-.*\.txt$/.test(name)).length;
const WIDTH = 1280, HEIGHT = 720, BAR = 72, SCALE = 1.5;
const QUESTION = 'Can the recipient share the Lark materials with another lab?';
const sleep = ms => new Promise(done => setTimeout(done, ms));

const freePort = () => new Promise((done, fail) => {
  const probe = net.createServer().on('error', fail);
  probe.listen(0, '127.0.0.1', () => { const {port} = probe.address(); probe.close(() => done(port)); });
});

async function startApp(work) {
  const port = await freePort(), url = `http://localhost:${port}`;
  const app = spawn(process.env.PYTHON || 'python3', ['-m', 'uvicorn', 'backend.api.main:app', '--host', '127.0.0.1', '--port', String(port), '--log-level', 'warning'], {
    cwd: ROOT, stdio: ['ignore', 'ignore', 'pipe'],
    env: {...process.env, APP_ORIGIN: url, DATA_DIR: work, DATABASE_URL: `sqlite:///${work}/clausetrail.db`,
      DEMO_MODE: 'true', PRIVATE_LOCAL: '', RUN_WORKER: 'true',
      // Blank, so a model configured in this shell stays off. The .env file is only read by scripts/start.py.
      ANTHROPIC_API_KEY: '', QA_PROVIDER: '', QA_MODEL: '', OLLAMA_MODEL: '', CLAUDE_TAGGING: '', EMBEDDING_MODEL_DIR: ''},
  });
  let errors = '';
  app.stderr.on('data', data => { errors = (errors + data).slice(-3000); });
  app.on('error', error => { errors += error.message; });
  for (let i = 0; i < 240; i++) {
    if (app.exitCode !== null) break;
    try { if ((await fetch(url + '/api/auth')).ok) return {app, url}; } catch { /* not up yet */ }
    await sleep(250);
  }
  app.kill();
  throw new Error(`The app did not start. Set PYTHON to an interpreter with backend/requirements.txt installed.\n${errors}`);
}

// Calls the app's own API with the page's session, for steps that are not shown on screen.
const api = (page, route, body) => page.evaluate(async ([route, body]) => {
  const {csrf} = await (await fetch('/api/auth')).json();
  const reply = await fetch('/api' + route, body === undefined ? {} : {method: 'POST', headers: {'Content-Type': 'application/json', 'X-CSRF-Token': csrf}, body: JSON.stringify(body)});
  if (!reply.ok) throw new Error(`${route}: ${reply.status}`);
  return reply.json();
}, [route, body]);

async function imported(page) {
  for (let i = 0; i < 240; i++) {
    const rows = await api(page, '/agreements');
    if (rows.length === FIXTURES && rows.every(row => row.status === 'needs_review')) return;
    if (rows.some(row => row.status === 'failed')) throw new Error('A fictional example could not be imported');
    await sleep(500);
  }
  throw new Error('The fictional examples were not imported in time');
}

// Approves every proposed value as it stands, through the same endpoint as the button on the review page.
async function approve(page, prefixes) {
  for (const row of await api(page, '/agreements')) {
    if (!prefixes.some(prefix => row.filename.startsWith(prefix))) continue;
    const record = await api(page, '/agreements/' + row.id);
    const fields = Object.fromEntries(Object.entries(record.proposals).filter(([, p]) => p.value !== null).map(([name, p]) => [name, {value: p.value, evidence: p.evidence}]));
    await api(page, `/agreements/${row.id}/review`, {revision: record.revision, executed: true, fields});
  }
}

const openPage = async (page, name) => { await page.locator('.nav a', {hasText: name}).click(); await page.locator('h1').waitFor(); };
const expiry = page => page.locator('.field', {has: page.locator('#f-expiration_date')});
const reload = async page => { await page.reload(); await page.locator('.nav').waitFor(); };

async function screenshots(browser, url) {
  fs.mkdirSync(IMAGES, {recursive: true});
  const page = await browser.newPage({viewport: {width: 1280, height: 860}, deviceScaleFactor: 2, colorScheme: 'light', reducedMotion: 'reduce'});
  const shot = async name => { await page.mouse.move(0, 0); await page.screenshot({path: path.join(IMAGES, name + '.png')}); console.log('docs/img/demo/' + name + '.png'); };
  await page.goto(url);
  await page.getByRole('button', {name: /Alex Morgan/}).click();
  await page.locator('.nav').waitFor();
  await api(page, '/demo/seed', {});
  await imported(page);
  await approve(page, ['01', '03', '08', '11']);
  await reload(page);

  await openPage(page, 'Review queue');
  await page.locator('.item', {hasText: '13-mta-consent.txt'}).click();
  await expiry(page).getByRole('button', {name: 'Show'}).click();
  await page.locator('.block.on').waitFor();
  await page.locator('#f-expiration_date').evaluate(input => input.scrollIntoView({block: 'center'}));
  await shot('review');

  await openPage(page, 'Ask agreements');
  await page.getByRole('button', {name: 'Ask', exact: true}).click();
  await page.locator('.claims').waitFor();
  await shot('register-answer');

  await page.getByLabel('Search in').selectOption({label: 'Lark Fictional Biosciences · MTA'});
  await page.getByLabel('Question').fill(QUESTION);
  await page.getByRole('button', {name: 'Ask', exact: true}).click();
  const transfer = page.locator('.cite', {hasText: '3. Transfer.'});
  await transfer.waitFor();
  await transfer.scrollIntoViewIfNeeded();
  await transfer.getByRole('button').click();
  await page.getByRole('dialog').waitFor();
  await shot('source');
  await page.getByRole('button', {name: 'Close'}).click();

  await openPage(page, 'Home');
  await page.evaluate(() => scrollTo(0, 0));
  await shot('overview');
  await page.close();
}

// Chrome sends a frame whenever the page repaints. Frame times are kept, minus the waits inside cut().
class Recorder {
  constructor(page, work) { this.page = page; this.work = work; this.frames = []; this.captions = []; this.removed = 0; this.paused = false; }
  now() { return Date.now() / 1000 - this.removed; }
  async start() {
    this.cdp = await this.page.context().newCDPSession(this.page);
    this.cdp.on('Page.screencastFrame', ({data, sessionId}) => {
      this.cdp.send('Page.screencastFrameAck', {sessionId}).catch(() => {});
      this.last = data;
      if (!this.paused) this.keep(data);
    });
    await this.cdp.send('Page.startScreencast', {format: 'jpeg', quality: 95, maxWidth: WIDTH * SCALE, maxHeight: HEIGHT * SCALE});
    while (!this.last) await sleep(20);
  }
  keep(data) {
    const file = path.join(this.work, `frame${String(this.frames.length).padStart(5, '0')}.jpg`);
    fs.writeFileSync(file, Buffer.from(data, 'base64'));
    this.frames.push({file, at: this.now()});
  }
  say(text) { this.captions.push({text, at: this.now()}); console.log('  ' + text); }
  async cut(wait) {
    const from = Date.now() / 1000;
    this.paused = true;
    await wait();
    await sleep(400);
    this.removed += Date.now() / 1000 - from;
    this.paused = false;
    this.keep(this.last);
  }
  async stop() { this.end = this.now(); await this.cdp.send('Page.stopScreencast'); }
}

// Mouse movement, typing and scrolling at a speed a person can follow.
class Hand {
  constructor(page) { this.page = page; this.x = WIDTH / 2; this.y = HEIGHT / 2; }
  async to(target) {
    await target.waitFor();
    const box = await target.boundingBox();
    if (box.y < 60 || box.y + box.height > HEIGHT - 60) await this.scrollTo(target);
    const at = await target.boundingBox(), x = at.x + Math.min(at.width / 2, 160), y = at.y + at.height / 2;
    const steps = 24, fromX = this.x, fromY = this.y;
    for (let i = 1; i <= steps; i++) {
      const t = i / steps, ease = t * t * (3 - 2 * t);
      await this.page.mouse.move(fromX + (x - fromX) * ease, fromY + (y - fromY) * ease);
      await sleep(16);
    }
    this.x = x; this.y = y;
  }
  async click(target) { await this.to(target); await sleep(250); await this.page.mouse.down(); await sleep(90); await this.page.mouse.up(); }
  async type(target, text) { await this.click(target); await target.fill(''); await target.pressSequentially(text, {delay: 32}); }
  async scrollTo(target) {
    await target.evaluate(element => element.scrollIntoView({block: 'center', behavior: 'smooth'}));
    for (let before = NaN, y; ; before = y) { y = (await target.boundingBox()).y; if (y === before) break; await sleep(120); }
  }
}

function pointer() {
  addEventListener('DOMContentLoaded', () => {
    const dot = document.createElement('div');
    dot.style.cssText = 'position:fixed;left:0;top:0;width:22px;height:22px;margin:-11px;border-radius:50%;border:2px solid #fff;background:rgba(29,92,107,.55);box-shadow:0 1px 5px rgba(0,0,0,.4);z-index:99999;pointer-events:none;transform:translate(-50px,-50px)';
    document.body.append(dot);
    let at = 'translate(-50px,-50px)';
    addEventListener('mousemove', e => { at = `translate(${e.clientX}px,${e.clientY}px)`; dot.style.transform = at; }, true);
    addEventListener('mousedown', () => { dot.style.transform = at + ' scale(.65)'; }, true);
    addEventListener('mouseup', () => { dot.style.transform = at; }, true);
  });
}

async function walkthrough(browser, url, work) {
  const page = await browser.newPage({viewport: {width: WIDTH, height: HEIGHT}, deviceScaleFactor: SCALE, colorScheme: 'light'});
  await page.addInitScript(pointer);
  await page.goto(url);
  await page.getByRole('button', {name: /Alex Morgan/}).waitFor();
  const film = new Recorder(page, work), hand = new Hand(page);
  await film.start();

  film.say('Clausetrail reads agreements and ties each value it reads to its source passage. Everything here is fictional.');
  await sleep(4000);
  await hand.click(page.getByRole('button', {name: /Alex Morgan/}));
  await page.locator('.nav').waitFor();
  await hand.click(page.locator('.nav a', {hasText: 'Add agreements'}));
  film.say(`Import ${FIXTURES} example agreements. Each one is split into passages by a background worker.`);
  await sleep(1200);
  await hand.click(page.getByRole('button', {name: 'Load fictional examples'}));
  await page.locator('.banner.ok').waitFor();
  await sleep(1500);
  await film.cut(async () => { await imported(page); await page.locator('.nav a', {hasText: 'Review queue'}).getByText(String(FIXTURES)).waitFor(); });

  film.say('Import finished (wait cut). Values read from a file are only proposals until a reviewer checks them.');
  await hand.click(page.locator('.nav a', {hasText: 'Review queue'}));
  await sleep(2600);
  await hand.click(page.locator('.item', {hasText: '13-mta-consent.txt'}));
  await expiry(page).waitFor();
  film.say('Each proposed value points to its source. "Show" jumps to the exact line for the expiration date.');
  await sleep(1200);
  await hand.click(expiry(page).getByRole('button', {name: 'Show'}));
  await sleep(3800);

  film.say('The reviewer confirms the agreement is executed and approves. Only now do its dates count.');
  await hand.click(page.locator('.confirm input'));
  await hand.click(page.getByRole('button', {name: 'Approve reviewed facts'}));
  await page.getByText('Reviewed facts saved').waitFor();
  await sleep(2600);

  await hand.click(page.locator('.nav a', {hasText: 'Review queue'}));
  film.say('Back in the queue, one agreement has a date that can be read two ways.');
  await sleep(1200);
  await hand.click(page.locator('.item', {hasText: '04-cda-ambiguous.txt'}));
  await expiry(page).waitFor();
  film.say('This file says "03/04/27". That could be March or April, so the field stays empty instead of guessing.');
  await hand.to(expiry(page).locator('.hint.bad').last());
  await sleep(4200);

  await film.cut(async () => { await approve(page, ['01', '03', '08', '11']); });
  await hand.click(page.locator('.nav a', {hasText: 'Ask agreements'}));
  film.say('Date questions use the approved register, not a model. (Four more agreements were approved off camera.)');
  await sleep(1500);
  await hand.click(page.getByRole('button', {name: 'Ask', exact: true}));
  await page.locator('.claims').waitFor();
  await hand.scrollTo(page.locator('.claims'));
  await sleep(5000);

  film.say('Now a question about wording, asked of one agreement.');
  await hand.scrollTo(page.getByLabel('Search in'));
  await page.getByLabel('Search in').selectOption({label: 'Lark Fictional Biosciences · MTA'});
  await hand.type(page.getByLabel('Question'), QUESTION);
  await hand.click(page.getByRole('button', {name: 'Ask', exact: true}));
  const transfer = page.locator('.cite', {hasText: '3. Transfer.'});
  await transfer.waitFor();
  film.say('No AI model is connected in this recording, so the app lists source passages and writes no answer.');
  await hand.scrollTo(transfer);
  await sleep(3000);
  await hand.click(transfer.getByRole('button'));
  await page.getByRole('dialog').waitFor();
  film.say('A citation opens the passage in its source file: sharing needs the provider\'s prior written consent.');
  await sleep(4800);
  await hand.click(page.getByRole('button', {name: 'Close'}));

  film.say('Ask about a party that is in none of the agreements, and it says so.');
  await hand.scrollTo(page.getByLabel('Search in'));
  await page.getByLabel('Search in').selectOption('');
  await hand.type(page.getByLabel('Question'), 'What does the Zenith agreement say about publication?');
  await hand.click(page.getByRole('button', {name: 'Ask', exact: true}));
  const refusal = page.getByText('None of the selected agreements mention');
  await refusal.waitFor();
  await hand.scrollTo(refusal);
  await sleep(3800);

  film.say('Access is enforced by the server. Alex can open the restricted Grove agreement.');
  await hand.click(page.locator('.nav a', {hasText: 'Agreements'}).first());
  await hand.type(page.getByLabel('Search agreements'), 'Grove');
  await page.locator('tbody', {hasText: 'Grove Private Demo Lab'}).waitFor();
  await sleep(2400);
  await hand.to(page.getByLabel('Switch demo identity'));
  await page.getByLabel('Switch demo identity').selectOption({label: 'Sam Rivera · viewer'});
  await page.locator('.nav a', {hasText: 'Agreements'}).first().getByText(String(FIXTURES - 1)).waitFor();
  film.say('Sam is a viewer without access to that collection. The same search finds nothing.');
  await hand.type(page.getByLabel('Search agreements'), 'Grove');
  await page.getByText('No agreements match').waitFor();
  await sleep(3200);

  await page.getByLabel('Switch demo identity').selectOption({label: 'Alex Morgan · reviewer'});
  await page.locator('.nav a', {hasText: 'Agreements'}).first().getByText(String(FIXTURES)).waitFor();
  await hand.click(page.locator('.nav a', {hasText: 'Edit log'}));
  film.say('Every import, approval and edit is logged with who made it and when.');
  await sleep(4500);
  await film.stop();
  await page.close();

  const bars = await browser.newPage({viewport: {width: WIDTH, height: BAR}, deviceScaleFactor: SCALE});
  for (const [i, caption] of film.captions.entries()) {
    await bars.setContent('<body style="margin:0;height:100vh;display:flex;align-items:center;justify-content:center;background:#15222a;color:#fff;font:500 20px system-ui,sans-serif;text-align:center"><p style="margin:0 24px"></p></body>');
    await bars.locator('p').evaluate((p, text) => { p.textContent = text; }, caption.text);
    caption.file = path.join(work, `caption${i}.png`);
    await bars.screenshot({path: caption.file});
  }
  await bars.close();
  encode(film, work);
}

// ffmpeg's concat format: each image with how long it stays. The last one is listed twice so its duration counts.
function timeline(items, start, end, file) {
  const lines = items.map((item, i) => {
    const from = i ? item.at : start, to = i + 1 < items.length ? items[i + 1].at : end;
    return `file '${item.file}'\nduration ${Math.max(to - from, 0.001).toFixed(3)}`;
  });
  fs.writeFileSync(file, lines.join('\n') + `\nfile '${items.at(-1).file}'\n`);
}

function encode(film, work) {
  const start = film.captions[0].at, frames = film.frames.filter((frame, i, all) => i + 1 === all.length || all[i + 1].at > start);
  timeline(frames, start, film.end, path.join(work, 'frames.txt'));
  timeline(film.captions, start, film.end, path.join(work, 'captions.txt'));
  fs.mkdirSync(path.dirname(VIDEO), {recursive: true});
  const even = value => Math.round(value / 2) * 2;
  const size = height => `fps=30,scale=${even(WIDTH * SCALE)}:${even(height * SCALE)},setsar=1,format=yuv420p`;
  const run = spawnSync('ffmpeg', ['-y', '-loglevel', 'error', '-f', 'concat', '-safe', '0', '-i', path.join(work, 'frames.txt'), '-f', 'concat', '-safe', '0', '-i', path.join(work, 'captions.txt'),
    '-filter_complex', `[0:v]${size(HEIGHT)}[app];[1:v]${size(BAR)}[bar];[app][bar]vstack[out]`, '-map', '[out]', '-t', (film.end - start).toFixed(2),
    '-c:v', 'libx264', '-crf', '24', '-preset', 'slow', '-movflags', '+faststart', VIDEO], {stdio: ['ignore', 'inherit', 'inherit']});
  if (run.error || run.status !== 0) throw new Error('ffmpeg failed' + (run.error ? ': ' + run.error.message : ''));
  console.log(`docs/demo/walkthrough.mp4 ${(film.end - start).toFixed(0)} s, ${(fs.statSync(VIDEO).size / 1e6).toFixed(1)} MB`);
}

async function main() {
  const only = process.argv.includes('--screenshots') ? [screenshots] : process.argv.includes('--video') ? [walkthrough] : [screenshots, walkthrough];
  const browser = await chromium.launch();
  try {
    for (const job of only) {
      const work = fs.mkdtempSync(path.join(os.tmpdir(), 'clausetrail-demo-'));
      const {app, url} = await startApp(work);
      try { await job(browser, url, work); } finally {
        const gone = new Promise(done => app.once('exit', done));
        app.kill();
        await gone;
        fs.rmSync(work, {recursive: true, force: true, maxRetries: 3, retryDelay: 200});
      }
    }
  } finally { await browser.close(); }
}

main().catch(error => { console.error(error.message); process.exit(1); });
