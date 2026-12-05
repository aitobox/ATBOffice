#!/usr/bin/env node
// Copyright (c) 2026 AiToBox
// SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

/**
 * Automated Document Canvas Screenshot Capture for .vibeoffice via Chrome DevTools Protocol (CDP).
 *
 * Reads scripts/office_diff/regions.json as the single source of truth for capture regions,
 * injects local documents (including 100MB+ PPTX and CJK filenames) via CDP DOM.setFileInputFiles
 * so CSP connect-src and CDP payload limits are avoided, and records region/dimensions/dialogs in
 * capture_manifest.json.
 *
 * Zero npm dependencies (uses Node.js built-ins, native fetch, and native WebSocket).
 */

import fs from 'node:fs';
import net from 'node:net';
import os from 'node:os';
import path from 'node:path';
import { spawn } from 'node:child_process';
import { fileURLToPath } from 'node:url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const REGIONS_PATH = path.join(__dirname, 'regions.json');

function findRepoRoot(startDir) {
  let cur = startDir;
  while (cur !== path.dirname(cur)) {
    if (fs.existsSync(path.join(cur, '.git')) || fs.existsSync(path.join(cur, 'pyproject.toml'))) {
      return cur;
    }
    cur = path.dirname(cur);
  }
  return path.resolve(startDir, '../..');
}

const repoRoot = findRepoRoot(__dirname);
const vibeRoot = path.join(repoRoot, '.vibeoffice');
const regionsConfig = JSON.parse(fs.readFileSync(REGIONS_PATH, 'utf8'));

const argv = process.argv.slice(2);
const opt = (name, def) => {
  const i = argv.indexOf(name);
  return i < 0 ? def : argv.splice(i, 2)[1];
};
const flag = (name) => {
  const i = argv.indexOf(name);
  return i >= 0 && !!argv.splice(i, 1);
};

const docsDir = path.resolve(opt('--dir', path.join(repoRoot, 'tests', 'docs', 'big_files')));
const outDir = path.resolve(opt('--out', path.join(repoRoot, 'screenshots', 'big_files', 'vibeoffice')));
const regionName = opt('--region', regionsConfig.default || 'canvas');
const targetModule = opt('--module', null);
const targetFile = opt('--file', null);
const resumeMode = flag('--resume');
const timeoutMs = Number(opt('--timeout', '120000'));
const CDP_URL = process.env.CDP || opt('--cdp', 'http://127.0.0.1:9222');
const APP_PORT = Number(opt('--port', '8760'));
const APP_BASE = `http://127.0.0.1:${APP_PORT}`;

const VIEWPORT_W = 1440;
const VIEWPORT_H = 900;

const SUPPORTED_EXTS = new Map([
  ['.docx', 'word'],
  ['.docm', 'word'],
  ['.xlsx', 'excel'],
  ['.xlsm', 'excel'],
  ['.pptx', 'powerpoint'],
  ['.pptm', 'powerpoint'],
]);

const APP_PAGE_PATH = {
  word: 'quire/',
  excel: 'ledger/',
  powerpoint: 'lectern/',
};

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

function isPortListening(port) {
  return new Promise((resolve) => {
    const sock = net
      .connect(port, '127.0.0.1', () => {
        sock.end();
        resolve(true);
      })
      .on('error', () => resolve(false));
  });
}

async function ensureVibeServer() {
  if (await isPortListening(APP_PORT)) {
    return null;
  }
  const serveScript = path.join(vibeRoot, 'tools', 'serve.py');
  if (!fs.existsSync(serveScript)) {
    throw new Error(`serve.py not found at ${serveScript}`);
  }
  const proc = spawn('python3', [serveScript, String(APP_PORT)], { stdio: 'ignore' });
  for (let i = 0; i < 60; i++) {
    if (await isPortListening(APP_PORT)) return proc;
    await sleep(100);
  }
  try {
    proc.kill('SIGTERM');
  } catch (_) {}
  throw new Error(`Failed to start .vibeoffice serve.py on port ${APP_PORT}`);
}

async function fetchCdpVersion() {
  try {
    const res = await fetch(`${CDP_URL}/json/version`);
    if (!res.ok) return null;
    return await res.json();
  } catch (_) {
    return null;
  }
}

function findChromeBinary() {
  const candidates = [
    process.env.CHROME_BIN,
    '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',
    '/Applications/Chromium.app/Contents/MacOS/Chromium',
    '/Applications/Brave Browser.app/Contents/MacOS/Brave Browser',
    '/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge',
  ].filter(Boolean);
  for (const bin of candidates) {
    if (fs.existsSync(bin)) return bin;
  }
  return null;
}

async function ensureChromeCdp() {
  const existing = await fetchCdpVersion();
  if (existing) {
    return { proc: null, userDataDir: null, version: existing };
  }

  const cdpUrlObj = new URL(CDP_URL);
  const cdpPort = Number(cdpUrlObj.port || 9222);
  const chromeBin = findChromeBinary();
  if (!chromeBin) {
    throw new Error(`Cannot connect to Chrome CDP at ${CDP_URL} and no local Chrome binary found.`);
  }

  const userDataDir = fs.mkdtempSync(path.join(os.tmpdir(), 'vibeoffice-cdp-'));
  const proc = spawn(
    chromeBin,
    [
      '--headless=new',
      '--disable-gpu',
      '--no-first-run',
      '--no-default-browser-check',
      '--disable-background-networking',
      '--disable-sync',
      '--metrics-recording-only',
      `--remote-debugging-port=${cdpPort}`,
      `--user-data-dir=${userDataDir}`,
      'about:blank',
    ],
    { stdio: 'ignore' },
  );

  for (let i = 0; i < 150; i++) {
    const version = await fetchCdpVersion();
    if (version) {
      return { proc, userDataDir, version };
    }
    await sleep(100);
  }

  try {
    proc.kill('SIGTERM');
  } catch (_) {}
  try {
    fs.rmSync(userDataDir, { recursive: true, force: true });
  } catch (_) {}
  throw new Error(`Chrome failed to expose CDP at ${CDP_URL} within 15s`);
}

function discoverTargets() {
  if (targetFile) {
    const resolved = path.resolve(targetFile);
    const ext = path.extname(resolved).toLowerCase();
    const app = targetModule || SUPPORTED_EXTS.get(ext) || 'word';
    return [{ file: path.basename(resolved), path: resolved, app }];
  }

  const modules = targetModule ? [targetModule] : ['word', 'excel', 'powerpoint'];
  const targets = [];

  for (const mod of modules) {
    const modDir = path.join(docsDir, mod);
    if (!fs.existsSync(modDir)) continue;
    const entries = fs.readdirSync(modDir, { withFileTypes: true });
    entries.sort((a, b) => a.name.localeCompare(b.name, 'en'));
    for (const entry of entries) {
      if (!entry.isFile()) continue;
      if (entry.name.startsWith('.') || entry.name.startsWith('~$')) continue;
      const ext = path.extname(entry.name).toLowerCase();
      if (!SUPPORTED_EXTS.has(ext)) continue;
      targets.push({
        file: entry.name,
        path: path.join(modDir, entry.name),
        app: mod,
      });
    }
  }
  return targets;
}

class CdpSession {
  constructor(wsUrl, defaultTimeoutMs) {
    this.wsUrl = wsUrl;
    this.defaultTimeoutMs = defaultTimeoutMs;
    this.ws = null;
    this.seq = 0;
    this.pending = new Map();
  }

  async connect() {
    this.ws = new WebSocket(this.wsUrl);
    await new Promise((resolve, reject) => {
      this.ws.onopen = resolve;
      this.ws.onerror = reject;
    });
    this.ws.onmessage = (e) => {
      const msg = JSON.parse(e.data);
      if (msg.id && this.pending.has(msg.id)) {
        this.pending.get(msg.id).resolve(msg);
        this.pending.delete(msg.id);
      }
    };
    this.ws.onclose = () => {
      for (const p of this.pending.values()) {
        p.reject(new Error('WebSocket closed'));
      }
      this.pending.clear();
    };
  }

  send(method, params = {}, timeout = this.defaultTimeoutMs) {
    return new Promise((resolve, reject) => {
      const id = ++this.seq;
      const timer = setTimeout(() => {
        this.pending.delete(id);
        reject(new Error(`${method} timed out after ${Math.round(timeout / 1000)}s`));
      }, timeout);
      this.pending.set(id, {
        resolve: (msg) => {
          clearTimeout(timer);
          if (msg.error) reject(new Error(`${method}: ${msg.error.message}`));
          else resolve(msg);
        },
        reject: (err) => {
          clearTimeout(timer);
          reject(err);
        },
      });
      this.ws.send(JSON.stringify({ id, method, params }));
    });
  }

  async evaluate(expression, timeout = this.defaultTimeoutMs) {
    const res = await this.send(
      'Runtime.evaluate',
      {
        expression,
        awaitPromise: true,
        returnByValue: true,
        userGesture: true,
      },
      timeout,
    );
    if (res.result?.exceptionDetails) {
      const desc =
        res.result.exceptionDetails.exception?.description ??
        res.result.exceptionDetails.text;
      throw new Error(`evaluate failed: ${desc}`);
    }
    return res.result?.result?.value;
  }

  close() {
    if (this.ws) {
      try {
        this.ws.close();
      } catch (_) {}
    }
  }
}

async function captureDocument(target) {
  const startedAt = Date.now();
  const pagePath = APP_PAGE_PATH[target.app];
  if (!pagePath) {
    return {
      file: target.file,
      app: target.app,
      region: regionName,
      status: 'error',
      screenshot_path: null,
      width: 0,
      height: 0,
      elapsed_ms: Date.now() - startedAt,
      dialogs: [],
      error: `Unsupported app: ${target.app}`,
    };
  }

  if (!fs.existsSync(target.path)) {
    return {
      file: target.file,
      app: target.app,
      region: regionName,
      status: 'missing_file',
      screenshot_path: null,
      width: 0,
      height: 0,
      elapsed_ms: Date.now() - startedAt,
      dialogs: [],
      error: `File not found: ${target.path}`,
    };
  }

  const regionSpec = regionsConfig.regions?.[target.app]?.[regionName];
  if (!regionSpec) {
    throw new Error(`Unknown region '${regionName}' for app '${target.app}'`);
  }

  const tabRes = await fetch(`${CDP_URL}/json/new?about:blank`, { method: 'PUT' });
  const tab = await tabRes.json();
  const session = new CdpSession(tab.webSocketDebuggerUrl, timeoutMs);

  try {
    await session.connect();
    for (const domain of ['Page', 'Runtime', 'DOM']) {
      await session.send(`${domain}.enable`);
    }
    await session.send('Emulation.setDeviceMetricsOverride', {
      width: VIEWPORT_W,
      height: VIEWPORT_H,
      deviceScaleFactor: 1,
      mobile: false,
    });

    await session.send('Page.navigate', { url: `${APP_BASE}/${pagePath}?lang=en` });

    // Wait for document ready and app.openFile availability
    await session.evaluate(
      `new Promise((resolve, reject) => {
        const deadline = Date.now() + 30000;
        const tick = () => {
          const app = window.A || (window.L && window.L.app);
          if (document.readyState === 'complete' && app && typeof app.openFile === 'function') {
            return resolve(true);
          }
          if (Date.now() > deadline) return reject(new Error('Timed out waiting for app.openFile'));
          setTimeout(tick, 100);
        };
        tick();
      })`,
      35000,
    );

    // Intercept modal dialogs in page memory without modifying .vibeoffice source
    await session.evaluate(`(() => {
      window.__capturedDialogs = [];
      const ui = window.L && window.L.ui;
      if (ui) {
        ui.msg = async (text, o) => {
          window.__capturedDialogs.push({ kind: 'msg', icon: o && o.icon || 'info', text: String(text || '') });
          return 0;
        };
        ui.password = async (name, wrong) => {
          window.__capturedDialogs.push({ kind: 'password', name: String(name || ''), wrong: !!wrong });
          return null;
        };
        ui.prompt = async (label, value, title) => {
          window.__capturedDialogs.push({ kind: 'prompt', label: String(label || ''), title: String(title || '') });
          return null;
        };
      }
      const inp = document.createElement('input');
      inp.type = 'file';
      inp.id = '__cdp_file_input';
      inp.style.display = 'none';
      document.body.appendChild(inp);
      return true;
    })()`);

    // Bind local file directly onto <input type="file"> via CDP (bypasses CSP and base64 overhead)
    const doc = await session.send('DOM.getDocument', { depth: 1 });
    const queried = await session.send('DOM.querySelector', {
      nodeId: doc.result.root.nodeId,
      selector: '#__cdp_file_input',
    });
    if (!queried.result?.nodeId) {
      throw new Error('Failed to locate #__cdp_file_input');
    }
    await session.send('DOM.setFileInputFiles', {
      nodeId: queried.result.nodeId,
      files: [target.path],
    });

    await session.evaluate(
      `(async () => {
        const inp = document.getElementById('__cdp_file_input');
        const f = inp && inp.files && inp.files[0];
        if (!f) throw new Error('DOM.setFileInputFiles did not attach file');
        const app = window.A || (window.L && window.L.app);
        await app.openFile(f);
        return true;
      })()`,
      timeoutMs,
    );

    // Wait for busy overlay to clear, fonts/images to settle, and layout/paint frames
    await session.evaluate(
      `(async () => {
        const deadline = Date.now() + ${Math.min(timeoutMs, 30000)};
        while (Date.now() < deadline) {
          const busy = document.querySelector('.busy');
          if (!busy || busy.hidden || getComputedStyle(busy).display === 'none') break;
          await new Promise((r) => setTimeout(r, 100));
        }
        if (document.fonts && document.fonts.ready) {
          await Promise.race([document.fonts.ready, new Promise((r) => setTimeout(r, 3000))]);
        }
        const imgs = Array.from(document.querySelectorAll('img'));
        if (imgs.length) {
          await Promise.race([
            Promise.allSettled(imgs.map((img) => (img.complete ? Promise.resolve() : img.decode().catch(() => {})))),
            new Promise((r) => setTimeout(r, 5000)),
          ]);
        }
        for (let i = 0; i < 3; i++) {
          await new Promise((r) => requestAnimationFrame(r));
        }
        await new Promise((r) => setTimeout(r, 600));
        return true;
      })()`,
      timeoutMs,
    );

    const dialogs = (await session.evaluate(`window.__capturedDialogs || []`)) || [];

    // Compute exact clip rect per regions.json
    const clipRect = await session.evaluate(`(() => {
      const el = document.querySelector(${JSON.stringify(regionSpec.selector)});
      if (!el) throw new Error('Region selector not found: ' + ${JSON.stringify(regionSpec.selector)});
      const rect = el.getBoundingClientRect();
      if (${JSON.stringify(regionSpec.box)} === 'client') {
        return {
          x: Math.max(0, Math.round(rect.left + el.clientLeft)),
          y: Math.max(0, Math.round(rect.top + el.clientTop)),
          width: Math.max(1, Math.round(el.clientWidth)),
          height: Math.max(1, Math.round(el.clientHeight)),
          scale: 1,
        };
      }
      return {
        x: Math.max(0, Math.round(rect.left)),
        y: Math.max(0, Math.round(rect.top)),
        width: Math.max(1, Math.round(rect.width)),
        height: Math.max(1, Math.round(rect.height)),
        scale: 1,
      };
    })()`);

    const shot = await session.send('Page.captureScreenshot', {
      format: 'png',
      clip: clipRect,
    });

    const shotData = shot.result?.data ?? shot.data;
    if (!shotData) {
      throw new Error('Page.captureScreenshot returned empty data');
    }

    const moduleDir = path.join(outDir, target.app);
    fs.mkdirSync(moduleDir, { recursive: true });
    const outPng = path.join(moduleDir, `${target.file}.png`);
    fs.writeFileSync(outPng, Buffer.from(shotData, 'base64'));

    return {
      file: target.file,
      app: target.app,
      region: regionName,
      status: 'captured',
      screenshot_path: outPng,
      width: clipRect.width,
      height: clipRect.height,
      elapsed_ms: Date.now() - startedAt,
      dialogs,
      error: null,
    };
  } catch (err) {
    return {
      file: target.file,
      app: target.app,
      region: regionName,
      status: 'error',
      screenshot_path: null,
      width: 0,
      height: 0,
      elapsed_ms: Date.now() - startedAt,
      dialogs: [],
      error: err && err.message ? err.message : String(err),
    };
  } finally {
    session.close();
    await fetch(`${CDP_URL}/json/close/${tab.id}`).catch(() => {});
  }
}

function loadExistingManifest(manifestPath) {
  if (!fs.existsSync(manifestPath)) return new Map();
  try {
    const list = JSON.parse(fs.readFileSync(manifestPath, 'utf8'));
    const map = new Map();
    if (Array.isArray(list)) {
      for (const item of list) {
        if (item && item.app && item.file) {
          map.set(`${item.app}/${item.file}`, item);
        }
      }
    }
    return map;
  } catch (_) {
    return new Map();
  }
}

function saveManifest(manifestPath, manifestMap) {
  fs.mkdirSync(path.dirname(manifestPath), { recursive: true });
  const ordered = Array.from(manifestMap.values()).sort((a, b) =>
    `${a.app}/${a.file}`.localeCompare(`${b.app}/${b.file}`, 'en'),
  );
  fs.writeFileSync(manifestPath, JSON.stringify(ordered, null, 2), 'utf8');
}

async function main() {
  console.log('=== .vibeoffice Document Canvas Capture Tool ===');
  const targets = discoverTargets();
  console.log(`Targets: ${targets.length} | Region: ${regionName} | Output: ${outDir}`);

  if (targets.length === 0) {
    console.error(`No supported Office documents found under ${docsDir}`);
    process.exit(1);
  }

  fs.mkdirSync(outDir, { recursive: true });
  const manifestPath = path.join(outDir, 'capture_manifest.json');
  const manifestMap = loadExistingManifest(manifestPath);

  let serverProc = null;
  let chromeHandle = { proc: null, userDataDir: null };

  try {
    serverProc = await ensureVibeServer();
    console.log(`.vibeoffice server listening at ${APP_BASE}`);

    chromeHandle = await ensureChromeCdp();
    console.log(`Connected to Chrome CDP: ${chromeHandle.version.Browser}`);

    let capturedCount = 0;
    let skippedCount = 0;
    let errorCount = 0;

    for (let i = 0; i < targets.length; i++) {
      const target = targets[i];
      const key = `${target.app}/${target.file}`;
      const existing = manifestMap.get(key);
      const outPng = path.join(outDir, target.app, `${target.file}.png`);

      if (
        resumeMode &&
        existing &&
        existing.status === 'captured' &&
        existing.region === regionName &&
        fs.existsSync(outPng) &&
        fs.statSync(outPng).size > 0
      ) {
        skippedCount++;
        console.log(`[${i + 1}/${targets.length}] [SKIP] ${key} (${existing.width}x${existing.height})`);
        continue;
      }

      const sizeMb = (fs.statSync(target.path).size / (1024 * 1024)).toFixed(2);
      console.log(`[${i + 1}/${targets.length}] Capturing ${key} (${sizeMb} MB)...`);
      const res = await captureDocument(target);
      manifestMap.set(key, res);
      saveManifest(manifestPath, manifestMap);

      if (res.status === 'captured') {
        capturedCount++;
        const dlgNote = res.dialogs.length ? ` dialogs=${res.dialogs.length}` : '';
        console.log(
          `   -> ${res.status} ${res.width}x${res.height} (${res.elapsed_ms}ms${dlgNote})`,
        );
      } else {
        errorCount++;
        console.log(`   -> ${res.status} (${res.elapsed_ms}ms): ${res.error}`);
      }
    }

    console.log(
      `Done. captured=${capturedCount}, skipped=${skippedCount}, errors=${errorCount}. Manifest: ${manifestPath}`,
    );
    if (errorCount > 0) process.exitCode = 1;
  } finally {
    if (chromeHandle.proc) {
      try {
        chromeHandle.proc.kill('SIGTERM');
      } catch (_) {}
      await sleep(300);
    }
    if (chromeHandle.userDataDir) {
      try {
        fs.rmSync(chromeHandle.userDataDir, { recursive: true, force: true });
      } catch (_) {}
    }
    if (serverProc) {
      try {
        serverProc.kill('SIGTERM');
      } catch (_) {}
    }
  }
}

main().catch((err) => {
  console.error('Fatal error:', err);
  process.exit(1);
});
