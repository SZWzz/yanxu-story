'use strict';

/**
 * A stand-in for `backend.main:app`, used by the sidecar lifecycle tests.
 *
 * It speaks the same `/health` contract and, like the real sidecar, can be slow
 * to become ready, crash on start, ignore SIGTERM, or spawn a helper process that
 * must not survive the parent.
 */

const http = require('node:http');
const { spawn } = require('node:child_process');

const port = Number(process.env.PORT);
const mode = process.argv[2] || 'healthy';
const readyDelayMs = Number(process.argv[3] || 0);

function write(line) {
  process.stdout.write(`${line}\n`);
}

if (mode === 'crash') {
  process.stderr.write('fake sidecar: deliberate crash before listen\n');
  process.exit(9);
}

if (mode === 'port-conflict') {
  process.stderr.write('error: [Errno 48] address already in use\n');
  process.exit(1);
}

let grandchild = null;
if (mode === 'with-child') {
  grandchild = spawn(process.execPath, ['-e', 'setInterval(() => {}, 1000);'], {
    stdio: 'ignore',
  });
  write(`grandchild ${grandchild.pid}`);
}

const ignoresSigterm = mode === 'ignore-sigterm';
if (ignoresSigterm) {
  process.on('SIGTERM', () => write('ignoring SIGTERM'));
}

const server = http.createServer((request, response) => {
  if (request.url === '/health') {
    response.setHeader('content-type', 'application/json');
    if (mode === 'degraded') {
      response.end(JSON.stringify({ status: 'degraded', ready: false, ui: { built: true } }));
      return;
    }
    if (mode === 'no-ui') {
      response.end(JSON.stringify({ status: 'healthy', ready: true, ui: { built: false } }));
      return;
    }
    response.end(JSON.stringify({ status: 'healthy', ready: true, ui: { built: true } }));
    return;
  }
  response.end('ok');
});

function shutdown() {
  server.close(() => {
    if (grandchild) {
      try {
        grandchild.kill('SIGTERM');
      } catch {
        /* already gone */
      }
    }
    process.exit(0);
  });
}

server.on('error', (error) => {
  process.stderr.write(`fake sidecar listen failed: ${error.code}\n`);
  process.exit(1);
});

if (!ignoresSigterm) {
  process.on('SIGTERM', shutdown);
  process.on('SIGINT', shutdown);
}

setTimeout(() => {
  server.listen(port, '127.0.0.1', () => write(`listening ${port}`));
}, readyDelayMs);
