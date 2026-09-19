import { copyFile, mkdir, rm } from "node:fs/promises";
import { join } from "node:path";

const root = new URL(".", import.meta.url);
const dist = new URL("./dist/", root);
const agentBundle = new URL("./.agent-build/agent-react.js", root);
const agentRuntime = new URL("./agent-react.js", root);
const files = [
  "index.html",
  "app.js",
  "editor-markdown-continue.js",
  "story-entity-picker.js",
  "story-language-runtime.js",
  "story-language-service.js",
  "editor-document.js",
  "host-adapter.js",
  "favicon.svg",
  "logo.svg",
  "wordmark.svg",
  "wordmark-reversed.svg",
  "favicon-16.png",
  "favicon-32.png",
  "apple-touch-icon.png",
  "icon-192.png",
  "icon-512.png",
  "manifest.json",
  "sw.js",
  "agent-react.js",
];

await rm(dist, { recursive: true, force: true });
await mkdir(dist, { recursive: true });
await copyFile(agentBundle, agentRuntime);
for (const file of files) {
  await copyFile(new URL(file, root), new URL(file, dist));
}

console.log(`StoryIDE frontend built from the current note shell: ${join("dist", "index.html")}`);
