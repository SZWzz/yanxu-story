import { createServer } from "node:http";
import { readFile, stat } from "node:fs/promises";
import { resolve, normalize, join, extname } from "node:path";
import { fileURLToPath } from "node:url";

const portIndex = process.argv.indexOf("--port");
const port = portIndex >= 0 ? Number(process.argv[portIndex + 1]) : 4173;
const root = resolve(fileURLToPath(new URL("../frontend/dist", import.meta.url)));
const types = { ".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8", ".json": "application/json; charset=utf-8" };

const server = createServer(async (request, response) => {
  const relative = decodeURIComponent(new URL(request.url, "http://localhost").pathname).replace(/^\/+/, "") || "index.html";
  const file = normalize(join(root, relative));
  if (!file.startsWith(root)) { response.writeHead(404); response.end("Not found"); return; }
  try {
    const info = await stat(file);
    if (!info.isFile()) throw new Error("not a file");
    response.writeHead(200, { "Content-Type": types[extname(file)] || "application/octet-stream", "Content-Length": info.size });
    response.end(await readFile(file));
  } catch {
    response.writeHead(404, { "Content-Type": "text/plain; charset=utf-8" }); response.end("Not found");
  }
});
server.listen(port, "127.0.0.1", () => console.log(`StoryOS static preview: http://127.0.0.1:${port}`));
