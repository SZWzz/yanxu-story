import { copyFile, mkdir } from "node:fs/promises";

await mkdir("dist", { recursive: true });
await copyFile("index.html", "dist/index.html");
await copyFile("app.js", "dist/app.js");
await copyFile("styles.css", "dist/styles.css");
