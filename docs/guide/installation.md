# 安装与启动

如果你只想开始写作，下载[桌面版](desktop.md)即可。写作、整理故事资料和导出成稿都可以在本机完成，无需注册账号或购买模型服务。

## 第一次打开

1. 从 [GitHub Releases](https://github.com/SZWzz/yanxu-story/releases) 选择适合你的 macOS、Windows 或 Linux 安装包。请核对版本、电脑类型和发布页列出的 SHA-256 校验值。部分系统会提示开发者未经验证，详见[桌面端安装说明](desktop.md)。
2. 选择一个有足够空间存放作品和备份的文件夹。桌面版默认选中 `~/Documents/Yanxu Story`。已有工作区时，直接选原来的文件夹。
3. 在左上角新建项目，打开 **文稿** 写下第一段，或[导入已有稿件](manuscripts.md)。
4. 等保存完成，在 **设置 → 项目与工作区** 点 **立即备份当前项目**。详见[备份与恢复](backup-upgrade.md)。

## 想请 AI 帮忙时

在 **设置 → 模型服务** 选择服务和模型，点 **测试连接**，确认可用后保存设置。

- **使用云端模型**　填写服务商提供的 API 密钥、服务地址和模型名。交给助手阅读的内容可能发往外部服务，费用和可用额度取决于你的账号。
- **使用电脑上的模型**　先启动 Ollama、LM Studio 或 `llama.cpp`，确认本机已有可用模型。选择 **本地模型（OpenAI 兼容）**，按实际情况填写。预设地址为 `http://127.0.0.1:11434/v1`，示例模型为 `qwen2.5:14b`，此预设无需密钥。

第一次试用建议在对话中选 **只读**，请助手找一句已经写过的话。需要改稿时，先了解[助手的权限](agent.md)。想让它找到更多相关片段，可以单独调整[检索设置](retrieval.md)。

## 从源码运行

已经安装桌面版可以跳过本节。以下是 macOS 或 Linux 的命令，需要 Python 3.11+ 和 Node.js 22+。无需另装数据库。

在下载的源码目录中打开终端。以下命令会准备随项目提供的两个安装包、安装依赖、准备离线阅读和打印资源，再启动应用。

```bash
python3 -m venv .venv
.venv/bin/python scripts/build_harness_wheel.py --dest build/harness-wheelhouse
.venv/bin/python scripts/build_plugin_sdk_wheel.py --dest build/harness-wheelhouse
.venv/bin/python -m pip install --find-links build/harness-wheelhouse -e '.[dev]'
npm --prefix frontend ci
.venv/bin/python scripts/vendor_assets.py
npm --prefix frontend run build
.venv/bin/python -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
```

在浏览器打开 <http://127.0.0.1:8000/>。工作区默认在源码目录的 `data` 文件夹里。下次使用时，回到同一目录运行最后一条命令即可。保存稿件后，在终端按 Ctrl + C 停止应用。

## 使用 Docker Compose

已安装 Docker 的用户可以在同一源码目录里运行以下命令。

```bash
docker compose up --build
```

启动后在浏览器输入 `http://127.0.0.1:8765/`。如果改过 `STORYIDE_PORT`，请换成自己设定的端口。作品存放在 Docker 的 `storyide-data` 数据卷里，对应容器里的 `/data`。清理 Docker 数据卷前务必先下载项目备份。

## 在其他设备上访问

默认只允许本机访问。想用手机或另一台电脑打开时，请先设置登录验证、允许访问的地址和 HTTPS，再调整监听地址。具体设置见[故障排查](troubleshooting.md#其他设备无法登录)。不要把免登录的工作区直接开放到网络上。
