# Instructions

- Following Playwright test failed.
- Explain why, be concise, respect Playwright best practices.
- Provide a snippet of code with the fix, if possible.

# Test info

- Name: perf-budget.spec.ts >> T20 性能门禁（§10.3） >> 1000 个 MD 的树：展开文稿与输入反馈的 P95
- Location: browser-tests/perf-budget.spec.ts:120:3

# Error details

```
TimeoutError: locator.click: Timeout 10000ms exceeded.
Call log:
  - waiting for getByRole('treeitem', { name: /章节-0005/ })

```

# Test source

```ts
  182 |             '[role="treeitem"][data-path]',
  183 |           );
  184 |           if (row?.dataset.path === targetPath) startedAt = performance.now();
  185 |         };
  186 |         const observer = new MutationObserver(() => {
  187 |           if (startedAt && editor.textContent?.includes(targetHeading)) finish();
  188 |         });
  189 |         const timeout = window.setTimeout(
  190 |           () => finish(new Error(`文稿 ${targetPath} 未在 10 秒内显示`)),
  191 |           10_000,
  192 |         );
  193 |         observer.observe(editor, { childList: true, characterData: true, subtree: true });
  194 |         document.addEventListener('pointerdown', onPointerDown, true);
  195 |       }), { targetPath: path, targetHeading: heading });
  196 |       await page.locator(`[role="treeitem"][data-path=${JSON.stringify(path)}]`).click();
  197 |       openSamples.push(await openMeasurement);
  198 |       await expect(page.getByRole('textbox', { name: '文档正文' })).toContainText(heading);
  199 |       await page.getByRole('button', { name: '收起文稿工作区' }).click();
  200 |     }
  201 | 
  202 |     // 输入反馈按 §10.3 的固定数据集测：十万中文字符的那一篇，而不是几十行的小文件。
  203 |     const bigName = '十万字草稿';
  204 |     const bigContent = `# ${bigName}\n\n${'夜' .repeat(100_000)}`;
  205 |     const seeded = await api.post(`/api/notes/${encodeURIComponent(`${bigName}.md`)}?project_id=${project}`, {
  206 |       data: { content: bigContent, if_absent: true, operation_id: 'perf-big-doc' },
  207 |     });
  208 |     expect(seeded.status()).toBe(200);
  209 | 
  210 |     // 上一段每次取样都把工作区收起过，这里重新展开再刷新列表。
  211 |     await openManuscriptTree(page);
  212 |     await page.getByRole('button', { name: '刷新' }).click();
  213 |     await expect(page.getByRole('treeitem', { name: new RegExp(bigName) })).toBeVisible();
  214 | 
  215 |     // 热态展开：大文档与小文档来回切，每次切换算一次"展开文稿"的耗时。
  216 |     const bigOpenSamples: number[] = [];
  217 |     const small = page.getByRole('treeitem', { name: /章节-0005/ });
  218 |     const big = page.getByRole('treeitem', { name: new RegExp(bigName) });
  219 |     const editorLocator = page.getByRole('textbox', { name: '文档正文' });
  220 |     for (let round = 0; round < 3; round += 1) {
  221 |       await revealManuscriptTree(page);
  222 |       await small.click();
  223 |       await expect(editorLocator).toContainText('章节 5');
  224 |       await revealManuscriptTree(page);
  225 |       const start0 = Date.now();
  226 |       await big.click();
  227 |       await expect(editorLocator).toContainText(bigName);
  228 |       bigOpenSamples.push(Date.now() - start0);
  229 |     }
  230 | 
  231 |     const editor = editorLocator;
  232 |     await expect(editor).toBeVisible();
  233 |     await editor.click();
  234 |     // 输入反馈必须量在**页内**：keydown 落地到编辑器 DOM 真被改动的差值。走 CDP 的
  235 |     // "按键→下一次 rAF" 量出来的是注入往返 + 一帧的量化（这台机器上实测 ~45-50ms），
  236 |     // 那个数字既不是作者手感也分不清文档大小，只能当链路开销报出来。
  237 |     const installFeedbackProbe = () =>
  238 |       page.evaluate(() => {
  239 |         const content = document.querySelector('.cm-content');
  240 |         if (!content) throw new Error('编辑器还没挂载');
  241 |         const host = (content as HTMLElement).closest('.cm-editor') ?? content;
  242 |         const marks: number[] = [];
  243 |         (window as unknown as { __feedbackMarks: number[] }).__feedbackMarks = marks;
  244 |         let pending = 0;
  245 |         host.addEventListener(
  246 |           'keydown',
  247 |           () => {
  248 |             pending = performance.now();
  249 |           },
  250 |           true,
  251 |         );
  252 |         new MutationObserver(() => {
  253 |           if (pending) {
  254 |             marks.push(performance.now() - pending);
  255 |             pending = 0;
  256 |           }
  257 |         }).observe(content, { childList: true, characterData: true, subtree: true });
  258 |       });
  259 |     const readFeedback = () =>
  260 |       page.evaluate(
  261 |         () => [...((window as unknown as { __feedbackMarks: number[] }).__feedbackMarks ?? [])],
  262 |       );
  263 | 
  264 |     const measureInPage = async (): Promise<number[]> => {
  265 |       await installFeedbackProbe();
  266 |       for (let warm = 0; warm < 6; warm += 1) {
  267 |         await page.keyboard.press('a');
  268 |         await page.evaluate(() => new Promise<number>((resolve) => requestAnimationFrame(() => resolve(0))));
  269 |       }
  270 |       const baseline = (await readFeedback()).length;
  271 |       for (let index = 0; index < KEYSTROKES; index += 1) {
  272 |         await page.keyboard.press('a');
  273 |         await page.evaluate(() => new Promise<number>((resolve) => requestAnimationFrame(() => resolve(0))));
  274 |       }
  275 |       return (await readFeedback()).slice(baseline);
  276 |     };
  277 | 
  278 |     const bigDocFeedback = await measureInPage();
  279 |     expect(await editor.innerText()).toContain('aaaa');
  280 | 
  281 |     // 对照：同一链路、同一套等待，只把十万字换成几十行；差值才是文档尺寸的代价。
> 282 |     await small.click();
      |                 ^ TimeoutError: locator.click: Timeout 10000ms exceeded.
  283 |     await editor.waitFor({ state: 'visible' });
  284 |     await editor.click();
  285 |     const smallDocFeedback = await measureInPage();
  286 | 
  287 |     // 链路本身的花费，照旧报出来，免得读的人把口径当成手感。
  288 |     const roundTripStart = Date.now();
  289 |     await page.evaluate(() => new Promise<number>((resolve) => requestAnimationFrame(() => resolve(0))));
  290 |     const harnessFrameMs = Date.now() - roundTripStart;
  291 | 
  292 |     const openP95 = percentile(openSamples);
  293 |     const keyP95 = percentile(bigDocFeedback);
  294 |     const controlP95 = percentile(smallDocFeedback);
  295 |     const environment = {
  296 |       browser: browserName,
  297 |       node: process.version,
  298 |       platform: `${process.platform} ${process.arch}`,
  299 |       cpu: `${cpus()[0]?.model ?? 'unknown'} ×${cpus().length}`,
  300 |       ramGB: Math.round(totalmem() / 1024 ** 3),
  301 |       bundle: 'frontend/dist（生产构建，未压缩源码不进这条链路）',
  302 |       documents: DOCS,
  303 |       bigDocChars: 100_000,
  304 |       bigOpenSamples,
  305 |       bigOpenP95Ms: percentile(bigOpenSamples),
  306 |       treeLoadMs,
  307 |       openSamples,
  308 |       openP95Ms: openP95,
  309 |       keyFeedbackP95Ms: keyP95,
  310 |       keyFeedbackSamples: bigDocFeedback,
  311 |       keyFeedback口径: '页内：keydown → 编辑器 DOM 被改动',
  312 |       controlSmallDocP95Ms: controlP95,
  313 |       controlSmallDocSamples: smallDocFeedback,
  314 |       harnessWaitOneFrameMs: harnessFrameMs,
  315 |       cores: cpus().length,
  316 |       minCoresForVerdict: BUDGET_JUDGING_MIN_CORES,
  317 |       budgetVerdict: cpus().length >= BUDGET_JUDGING_MIN_CORES ? 'judged' : 'withheld',
  318 |     };
  319 |     console.log(`[perf] ${JSON.stringify(environment)}`);
  320 | 
  321 |     if (environment.budgetVerdict === 'withheld') {
  322 |       test.info().annotations.push({
  323 |         type: 'warning',
  324 |         description: `预算判定不作：${cpus().length} 核 < ${BUDGET_JUDGING_MIN_CORES}（作者 2026-09-25 口径，见 perf §3.16）。`
  325 |           + `读数已完整记录在上面的 [perf] 行里，且仍按「坏到看得出来」那一档硬判。`,
  326 |       });
  327 |       expect(openP95, `条件不符仍应有界：展开文稿 P95 ${openP95}ms 超过 ${DOC_OPEN_CEILING_MS}ms`).toBeLessThanOrEqual(
  328 |         DOC_OPEN_CEILING_MS,
  329 |       );
  330 |       expect(keyP95, `条件不符仍应有界：输入反馈 P95 ${keyP95}ms 超过 ${INPUT_FEEDBACK_CEILING_MS}ms`).toBeLessThanOrEqual(
  331 |         INPUT_FEEDBACK_CEILING_MS,
  332 |       );
  333 |     } else {
  334 |       expect(openP95, `展开文稿 P95 ${openP95}ms 超过 ${DOC_OPEN_BUDGET_MS}ms`).toBeLessThanOrEqual(
  335 |         DOC_OPEN_BUDGET_MS,
  336 |       );
  337 |       expect(keyP95, `十万字文档输入反馈 P95 ${keyP95}ms 超过 ${INPUT_FEEDBACK_BUDGET_MS}ms`).toBeLessThanOrEqual(
  338 |         INPUT_FEEDBACK_BUDGET_MS,
  339 |       );
  340 |     }
  341 |     // 这一臂在两种情况下都判：它证明的是量具有没有真在量，不随机器核数漂。
  342 |     expect(controlP95, `对照臂（小文档输入反馈）P95 ${controlP95}ms 超过 ${CONTROL_FEEDBACK_BUDGET_MS}ms`).toBeLessThanOrEqual(
  343 |       CONTROL_FEEDBACK_BUDGET_MS,
  344 |     );
  345 |   });
  346 | 
  347 |   test('1000 条历史消息的会话：打开、渲染与滚到最新', async ({ page }) => {
  348 |     test.setTimeout(300_000);
  349 | 
  350 |     // 走真实存储调用造历史（claim → finalize），不是往表里塞假行。
  351 |     const seedStart = Date.now();
  352 |     const seeded = spawnSync(
  353 |       backendPython(repoRoot),
  354 |       [join(repoRoot, 'tests/seed_agent_history.py'), vault, project, '--turns', String(MESSAGES)],
  355 |       { cwd: repoRoot, encoding: 'utf-8', env: { ...process.env, PYDANTIC_AI_NO_BANNER: '1' } },
  356 |     );
  357 |     expect(seeded.status, seeded.stderr).toBe(0);
  358 |     const seedMs = Date.now() - seedStart;
  359 |     const sessionId = seeded.stdout.trim().split('\n').at(-1) ?? '';
  360 |     expect(sessionId).toMatch(/^agent_session_/);
  361 | 
  362 |     await page.setViewportSize({ width: 1600, height: 900 });
  363 |     await page.goto(`${ORIGIN}/`);
  364 |     const railEntry = page.locator('aside[aria-label="项目与创作任务"]').getByRole('button', { name: /十万分之一千条/ });
  365 |     await expect(railEntry).toBeVisible();
  366 | 
  367 |     const items = page.locator('ol[aria-label="任务记录"] li[data-turn]');
  368 |     const openStart = Date.now();
  369 |     await railEntry.click();
  370 |     await expect(items.first()).toBeVisible();
  371 |     const firstPaintMs = Date.now() - openStart;
  372 | 
  373 |     // 首屏不是要测的东西，"翻到最新一条"才是：日志重放追上最新消息才算打开完成。
  374 |     const newest = page.locator('ol[aria-label="任务记录"] li[data-turn]', {
  375 |       hasText: `第 ${MESSAGES - 1} 条回答`,
  376 |     });
  377 |     await newest.waitFor({ state: 'visible', timeout: 180_000 });
  378 |     const newestVisibleMs = Date.now() - openStart;
  379 |     // 「看见最新一条」不等于「这一页渲染完了」：行数与游标都停住才算打开完成。
  380 |     // 原来这里立刻读 count/游标，于是同一条门禁 8 次里红 3–4 次（红法是「一行都没渲染」
  381 |     // 或「只重放了 946/1199/1979 条事件」）—— 那是量具在跟浏览器抢跑，不是产品形状变了。
  382 |     await expect(items, '打开会话后消息行没渲染齐').toHaveCount(MESSAGES, { timeout: 120_000 });
```