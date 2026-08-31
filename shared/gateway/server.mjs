/**
 * Lightweight reverse proxy (Nginx-equivalent routes) for local/dev
 * when system nginx is unavailable. Default listen: 80.
 *
 * Routes:
 *   /                      → 302 /dialogue/
 *   /dialogue/             → Vite (DIALOGUE_FE, default :5140)
 *   /med-trauma/           → Vite (TRAUMA_FE, default :5141)
 *   /med-mas/              → Vite (MED_MAS_FE, default :5142)
 *   /api/dialogue/*        → DIALOGUE_BE (default :8110)
 *   /api/med-trauma/*      → TRAUMA_BE (default :8111)
 *   /api/med-mas/*         → MED_MAS_BE (default :8112)
 */
import http from 'node:http';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const REPO_ROOT = path.resolve(__dirname, '../..');

const PORT = Number(process.env.GATEWAY_PORT || 80);
const DIALOGUE_FE = process.env.DIALOGUE_FE || '127.0.0.1:5140';
const DIALOGUE_BE = process.env.DIALOGUE_BE || '127.0.0.1:8110';
const TRAUMA_FE = process.env.TRAUMA_FE || '127.0.0.1:5141';
const TRAUMA_BE = process.env.TRAUMA_BE || '127.0.0.1:8111';
const MED_MAS_FE = process.env.MED_MAS_FE || '127.0.0.1:5142';
const MED_MAS_BE = process.env.MED_MAS_BE || '127.0.0.1:8112';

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

function redirect(res, location, status = 302) {
  res.writeHead(status, { Location: location });
  res.end();
}

/** /api/med-mas/diagnosis/... → /api/diagnosis/... ；/api/med-mas/healthz → /healthz */
function rewriteMedMasApi(pathname, search) {
  const rest = pathname.slice('/api/med-mas'.length) || '/';
  if (rest === '/healthz' || rest.startsWith('/healthz/')) {
    return `/healthz${search}`;
  }
  return `/api${rest}${search}`;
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
  if (p.startsWith('/api/med-mas/') || p === '/api/med-mas') {
    return proxy(req, res, MED_MAS_BE, rewriteMedMasApi(p, u.search));
  }

  // Absolute public assets used by trauma mock/eval data (rewritten under Vite base)
  if (p.startsWith('/war_trauma/') || p.startsWith('/data/')) {
    return proxy(req, res, TRAUMA_FE, `/med-trauma${p}${u.search}`);
  }
  // Dialogue public logos referenced without base in some static spots
  if (p === '/logo.png' || p === '/logo_g9_med.png' || p === '/logo_g9.png') {
    return proxy(req, res, DIALOGUE_FE, `/dialogue${p}${u.search}`);
  }

  if (p.startsWith('/dialogue')) {
    return proxy(req, res, DIALOGUE_FE, p + u.search);
  }
  if (p.startsWith('/med-trauma')) {
    return proxy(req, res, TRAUMA_FE, p + u.search);
  }
  if (p.startsWith('/med-mas')) {
    return proxy(req, res, MED_MAS_FE, p + u.search);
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
  console.log(`  /med-mas/      → ${MED_MAS_FE}`);
  console.log(`  /api/dialogue/ → ${DIALOGUE_BE}`);
  console.log(`  /api/med-trauma/ → ${TRAUMA_BE}`);
  console.log(`  /api/med-mas/  → ${MED_MAS_BE}`);
});
server.on('error', (err) => {
  if (err && err.code === 'EACCES') {
    console.error(`Cannot bind port ${PORT} (need root/capabilities). Try:`);
    console.error(`  GATEWAY_PORT=4080 bash start-gateway.sh`);
    console.error(`  or: sudo GATEWAY_PORT=80 bash start-gateway.sh`);
  } else if (err && err.code === 'EADDRINUSE') {
    console.error(`Port ${PORT} already in use. Set GATEWAY_PORT in .env or:`);
    console.error(`  GATEWAY_PORT=<free-port> bash start-gateway.sh`);
  } else {
    console.error(err);
  }
  process.exit(1);
});
