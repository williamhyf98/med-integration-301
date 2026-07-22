/**
 * Lightweight reverse proxy (Nginx-equivalent routes) for local/dev
 * when system nginx is unavailable. Default listen: 80.
 *
 * Routes:
 *   /                      → 302 /dialogue/
 *   /dialogue/             → Vite :5173
 *   /med-trauma/           → Vite :5180
 *   /med-mas/              → apps/med-mas/frontend static
 *   /api/dialogue/*        → :8000 (strip prefix)
 *   /api/med-trauma/*      → :8080 (strip prefix)
 *   /api/med-mas/*         → 503 JSON stub
 */
import http from 'node:http';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const REPO_ROOT = path.resolve(__dirname, '../..');
const MED_MAS_ROOT = path.join(REPO_ROOT, 'apps/med-mas/frontend');

const PORT = Number(process.env.GATEWAY_PORT || 80);
const DIALOGUE_FE = process.env.DIALOGUE_FE || '127.0.0.1:5173';
const DIALOGUE_BE = process.env.DIALOGUE_BE || '127.0.0.1:8000';
const TRAUMA_FE = process.env.TRAUMA_FE || '127.0.0.1:5180';
const TRAUMA_BE = process.env.TRAUMA_BE || '127.0.0.1:8080';

const MIME = {
  '.html': 'text/html; charset=utf-8',
  '.js': 'application/javascript; charset=utf-8',
  '.css': 'text/css; charset=utf-8',
  '.json': 'application/json; charset=utf-8',
  '.png': 'image/png',
  '.jpg': 'image/jpeg',
  '.jpeg': 'image/jpeg',
  '.svg': 'image/svg+xml',
  '.ico': 'image/x-icon',
  '.woff': 'font/woff',
  '.woff2': 'font/woff2',
  '.map': 'application/json',
};

function splitHostPort(hp) {
  const [hostname, port] = hp.split(':');
  return { hostname, port: Number(port) };
}

function proxy(req, res, target, rewritePath) {
  const { hostname, port } = splitHostPort(target);
  const headers = { ...req.headers, host: `${hostname}:${port}` };

  const opts = {
    hostname,
    port,
    path: rewritePath,
    method: req.method,
    headers,
  };

  const preq = http.request(opts, (pres) => {
    res.writeHead(pres.statusCode || 502, pres.headers);
    pres.pipe(res);
  });
  preq.on('error', (err) => {
    if (!res.headersSent) {
      res.writeHead(502, { 'Content-Type': 'application/json; charset=utf-8' });
    }
    res.end(JSON.stringify({ ok: false, error: String(err.message || err), target }));
  });
  req.pipe(preq);
}

function safeJoin(root, urlPath) {
  const decoded = decodeURIComponent(urlPath.split('?')[0]);
  const rel = decoded.replace(/^\/+/, '');
  const full = path.normalize(path.join(root, rel));
  if (!full.startsWith(root)) return null;
  return full;
}

function serveStatic(req, res, root, urlPath, fallback = 'index.html') {
  let filePath = safeJoin(root, urlPath === '/' || urlPath === '' ? fallback : urlPath);
  if (!filePath) {
    res.writeHead(403);
    return res.end('Forbidden');
  }
  if (fs.existsSync(filePath) && fs.statSync(filePath).isDirectory()) {
    filePath = path.join(filePath, 'index.html');
  }
  if (!fs.existsSync(filePath)) {
    const fb = path.join(root, fallback);
    if (fs.existsSync(fb)) filePath = fb;
    else {
      res.writeHead(404);
      return res.end('Not Found');
    }
  }
  const ext = path.extname(filePath).toLowerCase();
  res.writeHead(200, { 'Content-Type': MIME[ext] || 'application/octet-stream' });
  fs.createReadStream(filePath).pipe(res);
}

function redirect(res, location, status = 302) {
  res.writeHead(status, { Location: location });
  res.end();
}

function handler(req, res) {
  const host = req.headers.host || `127.0.0.1:${PORT}`;
  const u = new URL(req.url || '/', `http://${host}`);
  const p = u.pathname;

  if (p.startsWith('/api/dialogue/')) {
    const rest = p.slice('/api/dialogue'.length) + u.search;
    return proxy(req, res, DIALOGUE_BE, rest || '/');
  }
  if (p === '/api/dialogue') {
    return proxy(req, res, DIALOGUE_BE, '/' + u.search);
  }
  if (p.startsWith('/api/med-trauma/')) {
    const rest = p.slice('/api/med-trauma'.length) + u.search;
    return proxy(req, res, TRAUMA_BE, rest || '/');
  }
  if (p === '/api/med-trauma') {
    return proxy(req, res, TRAUMA_BE, '/' + u.search);
  }
  if (p.startsWith('/api/med-mas')) {
    res.writeHead(503, { 'Content-Type': 'application/json; charset=utf-8' });
    return res.end(JSON.stringify({ ok: false, error: 'med-mas backend not deployed yet' }));
  }

  // Absolute public assets used by trauma mock/eval data (rewritten under Vite base)
  if (p.startsWith('/war_trauma/') || p.startsWith('/data/')) {
    return proxy(req, res, TRAUMA_FE, `/med-trauma${p}${u.search}`);
  }
  // Dialogue public logos referenced without base in some static spots
  if (p === '/logo.png' || p === '/logo_g9_med.png') {
    return proxy(req, res, DIALOGUE_FE, `/dialogue${p}${u.search}`);
  }

  if (p.startsWith('/dialogue')) {
    return proxy(req, res, DIALOGUE_FE, p + u.search);
  }
  if (p.startsWith('/med-trauma')) {
    return proxy(req, res, TRAUMA_FE, p + u.search);
  }
  if (p.startsWith('/med-mas')) {
    const rel = p.slice('/med-mas'.length) || '/';
    return serveStatic(req, res, MED_MAS_ROOT, rel);
  }

  // Default entry: dialogue assistant
  if (p === '/' || p === '/index.html') {
    return redirect(res, `/dialogue/${u.search || ''}`);
  }
  res.writeHead(404, { 'Content-Type': 'text/plain; charset=utf-8' });
  res.end('Not Found');
}

const server = http.createServer(handler);
server.listen(PORT, '0.0.0.0', () => {
  console.log(`Gateway listening on http://0.0.0.0:${PORT}/`);
  console.log(`  /             → 302 /dialogue/`);
  console.log(`  /dialogue/     → ${DIALOGUE_FE}`);
  console.log(`  /med-trauma/   → ${TRAUMA_FE}`);
  console.log(`  /med-mas/      → static apps/med-mas/frontend`);
  console.log(`  /api/dialogue/ → ${DIALOGUE_BE}`);
  console.log(`  /api/med-trauma/ → ${TRAUMA_BE}`);
});
server.on('error', (err) => {
  if (err && err.code === 'EACCES') {
    console.error(`Cannot bind port ${PORT} (need root/capabilities). Try:`);
    console.error(`  GATEWAY_PORT=3080 bash start-gateway.sh`);
    console.error(`  or: sudo GATEWAY_PORT=80 bash start-gateway.sh`);
  } else if (err && err.code === 'EADDRINUSE') {
    console.error(`Port ${PORT} already in use.`);
  } else {
    console.error(err);
  }
  process.exit(1);
});
