// Maps Scraper — desktop shell. Starts the Python backend, shows the dashboard in a
// native window, keeps running in the tray when the window is closed, and shuts the
// backend down gracefully (progress saved, Chrome closed) on Quit.
const { app, BrowserWindow, Tray, Menu, Notification, shell, dialog, nativeImage } = require('electron');
const { spawn, execFile } = require('child_process');
const crypto = require('crypto');
const fs = require('fs');
const net = require('net');
const path = require('path');

const BACKGROUND = process.argv.includes('--background');
const TOKEN = crypto.randomBytes(24).toString('hex');
const isWin = process.platform === 'win32';
const isMac = process.platform === 'darwin';

let backend = null;       // child process
let backendExited = false;
let port = 0;
let win = null;
let tray = null;          // module-level: otherwise garbage-collected and the icon vanishes
let quitting = false;     // shutdown started
let readyToExit = false;  // backend is gone, OK to quit
let lastRunning = false;
let statusLabel = 'Starting…';

if (!app.requestSingleInstanceLock()) {
  app.quit();
} else {
  app.on('second-instance', () => showWindow());
  app.whenReady().then(main);
}

// ── helpers ──────────────────────────────────────────────────────
const base = () => `http://127.0.0.1:${port}`;
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

function freePort() {
  return new Promise((resolve, reject) => {
    const s = net.createServer();
    s.listen(0, '127.0.0.1', () => { const p = s.address().port; s.close(() => resolve(p)); });
    s.on('error', reject);
  });
}

function backendPath() {
  const exe = isWin ? 'backend.exe' : 'backend';
  return app.isPackaged
    ? path.join(process.resourcesPath, 'backend', exe)
    : path.join(__dirname, '..', 'dist', 'backend', exe);
}

async function ping() {
  try {
    const r = await fetch(`${base()}/api/ping`, { signal: AbortSignal.timeout(2000) });
    return (await r.json()).app === 'mapsscraper';
  } catch { return false; }
}

// ── backend ──────────────────────────────────────────────────────
async function startBackend() {
  port = await freePort();
  const logFile = path.join(app.getPath('userData'), 'backend.log');
  fs.mkdirSync(path.dirname(logFile), { recursive: true });
  const log = fs.createWriteStream(logFile, { flags: 'a' });
  log.write(`\n--- start ${new Date().toISOString()} port=${port} ---\n`);

  backend = spawn(backendPath(), ['--port', String(port), '--parent-pid', String(process.pid)], {
    env: { ...process.env, MAPSSCRAPER_TOKEN: TOKEN, MAPSSCRAPER_LAUNCHER: process.execPath },
    windowsHide: true,
    stdio: ['ignore', 'pipe', 'pipe'],
  });
  backend.stdout.pipe(log, { end: false });
  backend.stderr.pipe(log, { end: false });
  backend.on('error', (e) => log.write(`spawn error: ${e}\n`));
  backend.on('exit', (code) => {
    backendExited = true;
    log.write(`backend exited code=${code}\n`);
    if (!quitting) {
      dialog.showErrorBox('Maps Scraper stopped unexpectedly',
        `The background service exited (code ${code}).\nLog: ${logFile}`);
      readyToExit = true;
      app.quit();
    }
  });

  for (let i = 0; i < 90 && !backendExited; i++) {   // up to ~45 s (first start can be slow)
    if (await ping()) return true;
    await sleep(500);
  }
  dialog.showErrorBox('Maps Scraper could not start',
    `The background service did not respond.\nLog: ${logFile}`);
  return false;
}

async function shutdownBackend() {
  if (!backend || backendExited) return;
  try {
    await fetch(`${base()}/api/shutdown`, {
      method: 'POST', headers: { 'X-Token': TOKEN }, signal: AbortSignal.timeout(5000),
    });
  } catch { /* fall through to the kill below */ }
  const deadline = Date.now() + 135000;               // backend allows 120 s to checkpoint
  while (!backendExited && Date.now() < deadline) await sleep(300);
  if (!backendExited) forceKill();
}

function forceKill() {
  try {
    if (isWin) execFile('taskkill', ['/PID', String(backend.pid), '/T', '/F']);
    else backend.kill('SIGKILL');
  } catch { /* ignore */ }
}

// Only ever hand http(s) links to the OS — never file:, custom-protocol or other schemes.
function openSafe(url) {
  try {
    const u = new URL(url);
    if (u.protocol === 'https:' || u.protocol === 'http:') shell.openExternal(u.toString());
  } catch { /* ignore malformed URLs */ }
}

// ── window ───────────────────────────────────────────────────────
function createWindow() {
  win = new BrowserWindow({
    width: 1400, height: 900, show: false, title: 'Maps Scraper',
    backgroundColor: '#0f1117',
    icon: path.join(__dirname, 'assets', 'icon.png'),
    webPreferences: { contextIsolation: true, nodeIntegration: false, sandbox: true },
  });
  if (!isMac) win.setMenuBarVisibility(false);
  win.loadURL(base());

  const origin = new URL(base()).origin;
  win.webContents.setWindowOpenHandler(({ url }) => { openSafe(url); return { action: 'deny' }; });
  win.webContents.on('will-navigate', (e, url) => {
    let other = true;
    try { other = new URL(url).origin !== origin; } catch { /* malformed: block */ }
    if (other) { e.preventDefault(); openSafe(url); }
  });

  // Closing the window hides it — scraping continues in the tray.
  win.on('close', (e) => {
    if (quitting) return;
    e.preventDefault();
    win.hide();
    if (isMac) app.dock.hide();
  });
}

function showWindow() {
  if (!win) return;
  if (isMac) app.dock.show();
  win.show();
  win.focus();
}

// ── tray ─────────────────────────────────────────────────────────
function createTray() {
  const img = isMac
    ? nativeImage.createFromPath(path.join(__dirname, 'assets', 'trayTemplate.png'))
    : nativeImage.createFromPath(path.join(__dirname, 'assets', 'tray.png'));
  if (isMac) img.setTemplateImage(true);
  tray = new Tray(img);
  tray.on('click', showWindow);
  updateTray();
}

function updateTray() {
  if (!tray) return;
  tray.setToolTip(`Maps Scraper — ${statusLabel}`);
  tray.setContextMenu(Menu.buildFromTemplate([
    { label: statusLabel, enabled: false },
    { type: 'separator' },
    { label: 'Open Dashboard', click: showWindow },
    { label: 'Quit (stops scraping)', click: () => app.quit() },
  ]));
}

async function pollStatus() {
  if (quitting) return;
  try {
    const r = await fetch(`${base()}/api/status`, { signal: AbortSignal.timeout(3000) });
    const d = await r.json();
    const running = !!d.runner.running;
    statusLabel = quitting ? 'Stopping…'
      : running ? (d.queue.in_progress ? `Running: ${d.queue.in_progress}` : 'Running') : 'Idle';
    if (lastRunning && !running && Notification.isSupported()) {
      new Notification({
        title: 'Maps Scraper',
        body: d.runner.error ? `Scrape failed: ${d.runner.error}` : 'Scrape finished or stopped. Open the dashboard for results.',
      }).show();
    }
    lastRunning = running;
    updateTray();
  } catch { /* backend busy */ }
}

// ── lifecycle ────────────────────────────────────────────────────
async function main() {
  if (!(await startBackend())) { readyToExit = true; forceKillSafe(); app.quit(); return; }
  createWindow();
  createTray();
  if (!isWin && !isMac) Menu.setApplicationMenu(null);
  if (isWin) Menu.setApplicationMenu(null);
  if (BACKGROUND) { if (isMac) app.dock.hide(); }
  else win.once('ready-to-show', () => win.show());
  setInterval(pollStatus, 4000);
  app.on('activate', showWindow);   // macOS dock click
}

function forceKillSafe() { if (backend && !backendExited) forceKill(); }

// Keep running with no visible window (tray app).
app.on('window-all-closed', () => {});

// Every quit path (tray Quit, Cmd+Q, dock Quit, OS shutdown) goes through here.
app.on('before-quit', (e) => {
  if (readyToExit) return;
  e.preventDefault();
  if (quitting) return;
  quitting = true;
  statusLabel = 'Stopping…';
  updateTray();
  if (win) win.hide();
  shutdownBackend().finally(() => { readyToExit = true; app.quit(); });
});
