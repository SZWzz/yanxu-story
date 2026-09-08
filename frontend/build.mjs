import { copyFile, mkdir, rm } from "node:fs/promises";
import { join } from "node:path";

const root = new URL(".", import.meta.url);
const dist = new URL("./dist/", root);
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
  "manifest.json",
  "sw.js",
];

await rm(dist, { recursive: true, force: true });
await mkdir(dist, { recursive: true });
for (const file of files) {
  await copyFile(new URL(file, root), new URL(file, dist));
}

console.log(`StoryIDE frontend built from the current note shell: ${join("dist", "index.html")}`);
