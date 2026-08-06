import fs from 'node:fs';
import http from 'node:http';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const STATIC_ROOT = path.join(ROOT, 'static');
const PORT = Number(process.env.GATEWAY_PORT || 3080);
const DIALOGUE_BE = process.env.DIALOGUE_BE || '127.0.0.1:8010';
const TRAUMA_BE = process.env.TRAUMA_BE || '127.0.0.1:8011';
const MIME = {
  '.css': 'text/css; charset=utf-8', '.gif': 'image/gif',
  '.html': 'text/html; charset=utf-8', '.ico': 'image/x-icon',
  '.jpeg': 'image/jpeg', '.jpg': 'image/jpeg',
  '.js': 'text/javascript; charset=utf-8', '.json': 'application/json; charset=utf-8',
  '.png': 'image/png', '.svg': 'image/svg+xml', '.txt': 'text/plain; charset=utf-8',
  '.webp': 'image/webp', '.woff': 'font/woff', '.woff2': 'font/woff2',
};

function proxy(req, res, target, targetPath) {
  const [hostname, portText] = target.split(':');
  const upstream = http.request({
    hostname, port: Number(portText), path: targetPath, method: req.method,
    headers: { ...req.headers, host: target }, timeout: 900_000,
  }, (upstreamRes) => {
    res.writeHead(upstreamRes.statusCode || 502, upstreamRes.headers);
    upstreamRes.pipe(res);
  });
  upstream.on('timeout', () => upstream.destroy(new Error('upstream timeout')));
  upstream.on('error', (error) => {
    if (!res.headersSent) res.writeHead(502, { 'Content-Type': 'application/json; charset=utf-8' });
    res.end(JSON.stringify({ ok: false, error: error.message }));
  });
  req.pipe(upstream);
}

function safeFile(root, relativePath) {
  const resolved = path.resolve(root, `.${relativePath}`);
  return resolved === root || resolved.startsWith(`${root}${path.sep}`) ? resolved : null;
}

function serveFile(req, res, filePath, cache = true) {
  let stat;
  try { stat = fs.statSync(filePath); } catch { return false; }
  if (!stat.isFile()) return false;
  const ext = path.extname(filePath).toLowerCase();
  res.writeHead(200, {
    'Content-Type': MIME[ext] || 'application/octet-stream',
    'Content-Length': stat.size,
    'Cache-Control': cache && !filePath.endsWith('index.html')
      ? 'public, max-age=31536000, immutable' : 'no-cache',
  });
  if (req.method === 'HEAD') res.end();
  else fs.createReadStream(filePath).pipe(res);
  return true;
}

function notFound(res) {
  res.writeHead(404, { 'Content-Type': 'text/plain; charset=utf-8' });
  res.end('Not Found');
}

function serveApp(req, res, app, pathname) {
  const root = path.join(STATIC_ROOT, app);
  const relative = pathname.slice(`/${app}`.length) || '/';
  const requested = safeFile(root, relative.endsWith('/') ? `${relative}index.html` : relative);
  if (requested && serveFile(req, res, requested)) return;
  if (!serveFile(req, res, path.join(root, 'index.html'), false)) notFound(res);
}

http.createServer((req, res) => {
  const url = new URL(req.url || '/', `http://${req.headers.host || 'localhost'}`);
  const { pathname, search } = url;
  if (pathname === '/') {
    res.writeHead(302, { Location: '/dialogue/' });
    return res.end();
  }
  if (pathname === '/api/dialogue' || pathname.startsWith('/api/dialogue/')) {
    return proxy(req, res, DIALOGUE_BE, `${pathname.slice('/api/dialogue'.length) || '/'}${search}`);
  }
  if (pathname === '/api/med-trauma' || pathname.startsWith('/api/med-trauma/')) {
    return proxy(req, res, TRAUMA_BE, `${pathname.slice('/api/med-trauma'.length) || '/'}${search}`);
  }
  if (pathname.startsWith('/war_trauma/') || pathname.startsWith('/data/')) {
    const file = safeFile(path.join(STATIC_ROOT, 'med-trauma'), pathname);
    if (!file || !serveFile(req, res, file)) notFound(res);
    return;
  }
  if (['/logo.png', '/logo_g9_med.png', '/logo_g9.png'].includes(pathname)) {
    const dialogueLogo = safeFile(path.join(STATIC_ROOT, 'dialogue'), pathname);
    if (dialogueLogo && serveFile(req, res, dialogueLogo)) return;
    const traumaLogo = safeFile(path.join(STATIC_ROOT, 'med-trauma'), pathname);
    if (!traumaLogo || !serveFile(req, res, traumaLogo)) notFound(res);
    return;
  }
  if (pathname === '/dialogue' || pathname.startsWith('/dialogue/')) return serveApp(req, res, 'dialogue', pathname);
  if (pathname === '/med-trauma' || pathname.startsWith('/med-trauma/')) return serveApp(req, res, 'med-trauma', pathname);
  return notFound(res);
}).listen(PORT, '0.0.0.0', () => {
  console.log(`Offline gateway listening on http://0.0.0.0:${PORT}`);
});
