# StoryOS Lite

> 仓库（私有）：https://github.com/SZWzz/storyos-lite

本地 Markdown/JSON 项目为事实源的小说写作原型：抽卡式生成 + 正典管理 + 连续性审查。
实施计划见 `2026-09-03_151001-storyos-lite-technical-path.md`。

## 快速开始

```bash
git clone git@github.com:SZWzz/storyos-lite.git
cd storyos-lite
python3 server.py --project ./my-novel --port 8765   # 项目目录不存在会自动创建
# 浏览器打开 http://127.0.0.1:8765
```

未配置 `STORYOS_API_KEY` 时界面显示「演示模式」（抽卡/审查为模板结果）。
配置真实模型（任意 OpenAI 兼容接口）：

```bash
export STORYOS_BASE_URL="https://api.moonshot.cn/v1"   # 或 openai/deepseek/ollama
export STORYOS_API_KEY="sk-..."
export STORYOS_MODEL="kimi-k2-0905-preview"
```

## 测试

```bash
python3 -m pytest tests/ -q
```

## 相对原计划的 5 个增强决策（已确认采纳）

1. **中文检索**：V0.1 第一版用「按字 bigram 倒排索引」实现（零依赖），不引入 jieba；
   实际写作验证不够用时再安装 jieba，再不够才上 Meilisearch。
2. **写安全**：所有文件写操作走 临时文件 + 原子 rename（`os.replace`），
   并由进程内写锁串行化；服务端使用 ThreadingHTTPServer。
3. **快照格式**：每次提交 = `snapshots/snap-NNN/` 整目录拷贝 + `manifest.json`
   （含各文件 SHA-256、契约哈希、审查结果）。
4. **LLM JSON 校验**：AI 返回先经 schema 校验；失败重试 1 次，再失败则把原始文本
   作为「未通过校验」的草稿候选展示，绝不静默入库。
5. **章节序号不可变**：`valid_from`/`valid_to` 依赖章节序号，序号在提交后不可变；
   新章节只递增分配（`project.json` 的 `next_chapter_no`），不插号、不复用。

## 进度

- [x] Slice 1：项目与章节编辑（测试 / project_store / server / 三栏界面骨架）
- [x] Slice 2：正典事实与关系图（entities/relations、按章节过滤、focus 2 跳、bigram 检索、SVG 图谱）
- [x] Slice 3：候选卡（契约哈希 + 快照绑定、四态流转、局部采用不动正典、LLM 校验失败降级）
- [x] Slice 4：连续性审查（事实冲突/知识越界/死亡角色/别名/POV + 四级豁免）
- [x] Slice 5：正典提交与回滚（整目录快照 + manifest、proposed→canon、回滚保快照、zip 导出）
- [x] Slice 6：可解释智能关系图谱（章节触达/关系变化/证据洞察/安全候选提取）

## 验收

`scripts/acceptance.py` 对运行中的服务演练计划 §10 的 3 章测试项目
（第 3 章故意写入伤势冲突 + 知识越界），覆盖 13 项验收标准。
当前结果：**16/16 通过**（演示模式，包含 Slice 6 图谱统计、洞察和候选提取）。注意脚本会创建数据，只对全新项目目录运行一次。

```bash
python3 server.py --project ./demo-novel --port 8767 &
python3 scripts/acceptance.py http://127.0.0.1:8767
```

`demo-novel/` 即验收演练留下的 3 章示例项目，可直接打开体验完整闭环。
