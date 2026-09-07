import { copyFile, mkdir } from "node:fs/promises";

await mkdir("dist", { recursive: true });
await copyFile("index.html", "dist/index.html");
await copyFile("app.js", "dist/app.js");
await copyFile("narrative-director.js", "dist/narrative-director.js");
await copyFile("workspace-ui.js", "dist/workspace-ui.js");
await copyFile("editor-session.js", "dist/editor-session.js");
await copyFile("editor-document.js", "dist/editor-document.js");
await copyFile("story-language-service.js", "dist/story-language-service.js");
await copyFile("director-workspace.js", "dist/director-workspace.js");
await copyFile("entity-picker.js", "dist/entity-picker.js");
await copyFile("src-tauri/icons/icon.png", "dist/icon.png");
await copyFile("styles.css", "dist/styles.css");
