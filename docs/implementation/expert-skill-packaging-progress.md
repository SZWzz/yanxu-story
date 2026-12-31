# 专家技能分发验证

2026-12-31，使用仓库的 Python 3.12.11。安装包与探针报告保存在临时目录，既有历史报告不变。

## 失败复现

`PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_expert_skill_packaging.py` 得到 4 个预期失败。安装探针仍按 12 个技能校验，构建临时树缺少项目 `LICENSE`，报告没有专家文档读取摘要，最终镜像没有复制技能目录。真实库访问守卫未报告访问。

## 实现与验收

- `scripts/skill_package_install_proof.py` 把 8 份专家方法加入预期清单。临时源码树携带项目许可，排除本地插件配置、已安装插件和数据。探针清除宿主的资源路径覆盖，核对模块与资源根确实来自临时安装目标。
- `Dockerfile` 最终阶段将技能复制到 `/app/skills`。`.dockerignore` 排除技能测试、缓存和 macOS 目录元数据，保留隐藏的路由文件。专项测试将后端和技能放在临时 `app/` 中，移除资源路径覆盖，由子进程实际读取。
- 同一专项命令复跑通过 4 项，真实库访问守卫干净。`docker compose config --quiet` 和 `git diff --check -- Dockerfile .dockerignore scripts/skill_package_install_proof.py` 通过。
- 以 `out=$(mktemp -d)` 创建临时目录，运行 `STORYIDE_RESOURCE_ROOT="$out/empty" .venv/bin/python scripts/skill_package_install_proof.py --evidence "$out/wheel-final.json"`。真实 wheel 安装到仓库外后，7 项校验全过。运行时从内置来源发现并加载 20 项，跳过 0 项。8 份正文、8 份 LICENSE、8 份来源说明、3 份 NOTICE 和 4 份独立上游许可的读取内容共 31 份，与源码逐字节相符。安装前后技能目录各有 123 个文件，清单摘要均为 `6bed3519d5793d7aa3ac7ebf73a1c4b7b648f1558e7146afcbb1c1adbaa99c79`。

## 验证限制

- `docker build --check .` 返回 `ERROR: failed to connect to the docker API at unix:///var/run/docker.sock; check if the path is correct and if the daemon is running: dial unix /var/run/docker.sock: connect: no such file or directory`。已核对 Dockerfile 和临时布局，在此环境未构建或启动容器。
- `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_expert_skill_packaging.py tests/test_expert_skill_notices.py tests/test_story_skill_consolidation.py tests/test_release_paths.py tests/test_delivery.py` 通过 58 项，1 项失败，真实库访问守卫干净。`tests/test_release_paths.py#test_dockerfile_only_copies_files_a_clean_checkout_has` 发现当时 106 个镜像输入文件未受 Git 跟踪，包括 45 个专家技能文件、1 份许可证汇总、9 个后端文件与 51 个前端文件。此检查反映干净检出风险，未更改 Git 暂存区。
