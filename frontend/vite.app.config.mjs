import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";
import { closeSync, existsSync, openSync, readFileSync, readdirSync, readSync, statSync } from "node:fs";
import { join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const root = fileURLToPath(new URL(".", import.meta.url));

function assertFontsPresent(fail) {
  const dir = resolve(root, "public", "fonts");
  const cssPath = resolve(root, "src", "design", "fonts.css");
  const setupHint = "该产物不进 git，请先运行：\n  npm --prefix frontend run fonts:setup";

  if (!existsSync(cssPath)) {
    fail(`缺少思源黑体分包契约：frontend/src/design/fonts.css 不存在。\n${setupHint}`);
    return;
  }

  // 需求从进版本库的契约里派生，而不是硬编码一份分片清单——清单会漂移，契约不会。
  const expected = [
    ...readFileSync(cssPath, "utf8").matchAll(/url\("\/fonts\/([^"]+\.woff2)"\)/g),
  ].map((match) => match[1]);
  if (expected.length === 0) {
    fail(`思源黑体契约 frontend/src/design/fonts.css 未引用任何 .woff2 分片。\n${setupHint}`);
    return;
  }

  const present = new Set(
    existsSync(dir) ? readdirSync(dir).filter((name) => name.endsWith(".woff2")) : [],
  );
  // 逐个核对，而不是只看「目录里有没有 .woff2」：那样只要有一个分片在就通过，
  // 而契约引用的分片缺任何一个，对应的 unicode-range 都会静默回落到系统字体，
  // 正是本守卫要防的那种无声降级（计算样式测试也看不出来）。
  const missing = expected.filter((name) => !present.has(name));
  if (missing.length > 0) {
    fail(
      `缺少思源黑体分包产物：frontend/public/fonts/ 中缺 ${missing.length} / ${expected.length} 个分片，` +
        `例如 ${missing[0]}。\n${setupHint}`,
    );
    return;
  }

  // 存在性之外还须核对大小：0 字节或被截断的分片照样出现在目录列表里，
  // 对浏览器却等同于缺失——对应的 unicode-range 会静默回落到系统字体。
  // 只查存在性会放行这种半损坏状态，正是本守卫要防的无声降级。
  const empty = expected.filter((name) => statSync(join(dir, name)).size === 0);
  if (empty.length > 0) {
    fail(
      `思源黑体分包产物已损坏：frontend/public/fonts/ 中有 ${empty.length} / ${expected.length} 个分片为 0 字节，` +
        `例如 ${empty[0]}。\n${setupHint}`,
    );
    return;
  }

  // 非空还不够：**被截断但非空**的分片同样会让浏览器当作不可用而静默回落到系统字体，
  // 而只查体积会放行它。woff2 的头 12 字节足够判定：signature("wOF2") + flavor + **总长度**。
  // 只查 4 字节签名不够——「保留文件头、尾部被截断」的分片签名仍然合法，实测 200 字节的
  // 前缀照样通过；声明长度与实际文件大小对不上才是截断的直接证据，两者一并校验。
  // 只读文件头，不把整份载荷读进内存。
  const badHeader = expected.filter((name) => {
    const path = join(dir, name);
    const fd = openSync(path, "r");
    try {
      const header = Buffer.alloc(12);
      if (readSync(fd, header, 0, 12, 0) < 12) return true;
      return (
        header.toString("latin1", 0, 4) !== "wOF2" || header.readUInt32BE(8) !== statSync(path).size
      );
    } finally {
      closeSync(fd);
    }
  });
  if (badHeader.length > 0) {
    fail(
      `思源黑体分包产物已损坏：frontend/public/fonts/ 中有 ${badHeader.length} / ${expected.length} 个分片` +
        `不是有效的 woff2（wOF2 签名或声明长度与实际大小不符，通常意味着文件被截断），` +
        `例如 ${badHeader[0]}。\n${setupHint}`,
    );
  }
}

// 开发服务器把根路径重定向到新版宿主页面，
// 否则会命中遗留的 frontend/index.html（旧版冻结页面）。
const redirectRootToApp = {
  name: "storyide-redirect-root-to-app",
  configureServer(server) {
    server.middlewares.use((req, res, next) => {
      // 先去查询串再比较，否则 /?foo=1 会绕过重定向、仍然命中冻结的旧版页面。
      const pathname = (req.url ?? "").split("?")[0];
      if (pathname === "/" || pathname === "/index.html") {
        res.writeHead(302, { Location: "/app.html" });
        res.end();
        return;
      }
      next();
    });
  },
};

// Vite 的默认 appType: "spa" 会把任何**无扩展名**路径重写成 /index.html；而本项目的 root
// 是 frontend/，那个 index.html 正是**冻结的旧版宿主**。于是 next 端口上的一个深链接
// （/some/deep/chapter-path）会加载旧版应用：对 oracle 来说就是 legacy-vs-legacy，
// 两条 trace 相同、diff 为空——正是设计 §9.2 点名的「空对空假通过」。
//
// 所以这里把「导航请求」改写到新版宿主 app.html，且保留原 URL（不重定向）：
// 深链接是工作区的进入方式，路径本身要留给应用读取。
// 只改导航请求——模块/资源请求（/@vite/client、/src/main.tsx）的 Accept 不含 text/html，
// 若被一并改写，浏览器会拿 HTML 当脚本解析，整页崩掉。
const appHtmlDeepLink = {
  name: "storyide-deep-link-to-app-html",
  configureServer(server) {
    server.middlewares.use((req, _res, next) => {
      const pathname = (req.url ?? "").split("?")[0];
      const acceptsHtml = (req.headers.accept ?? "").includes("text/html");
      // /api 走代理、/assets 与任何带扩展名的路径都是真实资源，一律不放行到本改写。
      const isBackendOrAsset = /^\/(api|assets)(\/|$)/.test(pathname);
      const hasExtension = /\.[^/]+$/.test(pathname);
      if (!acceptsHtml || isBackendOrAsset || hasExtension) {
        next();
        return;
      }
      req.url = "/app.html";
      next();
    });
  },
};

// app.html 里的 <link rel="manifest" href="/manifest.json"> 不能被 Vite 改写。
//
// manifest 是后端路由而非前端静态资源：backend/main.py:658 的 @app.get("/manifest.json")
// 会读取构建产物里的 manifest.json，用 _render_app_name_json 替换其中的 __APP_NAME__，
// 再以 application/manifest+json 返回。而 frontend/manifest.json 就位于 Vite 项目根下
// （位置由冻结的 legacy 构建 frontend/build.mjs 决定，不能移动，也不能复制出第二份真源），
// 于是 Vite 会把它当成可解析的项目内资源：复制一份到 /assets/manifest-<hash>.json
// 并把 href 改写成该哈希路径。
//
// 后果是链接绕过了后端渲染（安装后的 PWA 名字会是字面量 __APP_NAME__），
// 而且后端拥有的 /manifest.json 根本不会被请求。注意 /static/* 不受影响——
// 本仓库没有 frontend/static/ 目录，Vite 解析不到文件就会原样保留 URL。
//
// 因此在产物生成阶段做两件事：把 href 还原成根路径 URL、删除那份多余的哈希副本。
// 用插件级 enforce: "post"（而非 transformIndexHtml）是刻意的：Rollup 的 generateBundle
// 按插件顺序串行执行，post 插件的钩子必定晚于 vite:build-html——后者正是在自己的
// generateBundle 内完成哈希替换并写出 app.html 的，此处操作能稳定作用在最终 HTML 上。
const keepManifestAsBackendRoute = {
  name: "storyide-keep-manifest-as-backend-route",
  enforce: "post",
  generateBundle(_options, bundle) {
    // 现有验证全是**负向**断言（grep 到 0 处哈希副本、href 不是哈希路径），而一个静默
    // no-op 同样满足它们。这里显式记账，插件整个空转时用 this.warn 让它可见：
    // 入口改名、assetsDir 改动或标记漂移都会走到这个分支，而不会静默回归。
    let sawAppHtml = false;
    let changedAnything = false;
    for (const [fileName, output] of Object.entries(bundle)) {
      if (output.type !== "asset") {
        continue;
      }
      // Vite 为 manifest.json 产出的副本，删掉，避免被误当作可直接使用的 manifest。
      if (/^assets\/manifest-[\w-]+\.json$/.test(fileName)) {
        delete bundle[fileName];
        changedAnything = true;
        continue;
      }
      if (fileName === "app.html") {
        sawAppHtml = true;
        // 只改 rel="manifest" 那个 link，且不改动标签内其它属性。
        const source = String(output.source);
        const rewritten = source.replace(
          /<link\b[^>]*\brel="manifest"[^>]*>/g,
          (tag) => tag.replace(/\bhref="[^"]*"/, 'href="/manifest.json"'),
        );
        if (rewritten !== source) {
          changedAnything = true;
        }
        output.source = rewritten;
      }
    }
    if (!sawAppHtml) {
      this.warn("产物中没有 app.html：manifest 归属守卫未生效（入口是否被改名？）。");
    } else if (!changedAnything) {
      this.warn(
        "manifest 归属守卫未改写任何内容：Vite 已不再复制 manifest.json，或匹配规则已漂移——" +
          "两种情况下这个插件都已成为 no-op，需要重新确认 /manifest.json 的归属。",
      );
    }
  },
};

// 分包产物不进 git（约 30MB），因此缺失是预期会发生的状态。
// 但绝不能静默：dev 与 build 都必须报错，否则会产出无字体的站点，
// 而依赖计算样式的下一个测试会在缺失时给出假结果。
const requireCjkFonts = {
  name: "storyide-require-cjk-fonts",
  buildStart() {
    assertFontsPresent(this.error.bind(this));
  },
  configureServer() {
    assertFontsPresent((message) => {
      throw new Error(message);
    });
  },
};

// 新版应用独立于 vite.config.mjs（旧版 lib 构建），二者并存至切换阶段。
export default defineConfig({
  root,
  plugins: [
    react(),
    tailwindcss(),
    redirectRootToApp,
    appHtmlDeepLink,
    keepManifestAsBackendRoute,
    requireCjkFonts,
  ],
  resolve: {
    alias: { "@app": resolve(root, "src") },
  },
  server: {
    port: 5174,
    strictPort: true,
    // 显式绑定 IPv4 回环。本机 node v22 下 Vite 默认只监听 [::1]，
    // 而 Playwright 的 baseURL 与 uvicorn 后端都用 127.0.0.1，不显式绑定会连不上。
    host: "127.0.0.1",
    // 把 API 转发到承载旧版的同一个 FastAPI 后端，使两版可同时运行。
    proxy: {
      "/api": {
        target: process.env.STORYIDE_API_URL || "http://127.0.0.1:4173",
        changeOrigin: true,
      },
    },
  },
  build: {
    // 必须落在 legacy 构建的 frontend/dist/ 之外，否则旧版 build 的 rm -rf 会清掉新版产物。
    outDir: resolve(root, "dist-app"),
    emptyOutDir: true,
    rollupOptions: {
      input: resolve(root, "app.html"),
    },
  },
});
