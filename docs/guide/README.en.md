# A writer’s guide to Yanxu Story

You can write, organize your notes and export chapters offline. Add a model later if you want help finding a clue, outlining a scene or reviewing a draft. The [detailed guides](README.md) are in Chinese. The Chinese labels below match the controls in the app.

## Start a book

1. Download the [desktop app](https://github.com/SZWzz/yanxu-story/releases) for your computer. Some builds lack a verified developer signature. Check the published SHA-256 value against your download before opening it.
2. Choose a folder for your work. The desktop default is `~/Documents/Yanxu Story`. To reopen an existing workspace, choose the folder containing `.storyide`. Switching folders leaves old files where they are.
3. In the upper left, create a project for the book. Each project has its own chapters, story notes, plans, conversations and exports.
4. Open **Manuscripts (文稿)** and click **＋**. Start a new document or import a Markdown, plain text or Word (`.docx`) file. Check chapter breaks and titles in the preview. You can also keep the manuscript in a single file.
5. Write, preview the layout and check your word count. Wait for the save to finish before quitting. Chapters are ordinary Markdown files that you can also read outside the app.

## Keep track of a long story

- **Story materials (故事资料)** can hold separate notes for what happened, what a character believes and when the reader learns the truth. Record the original passage. If you revise it, check the latest text before reusing an old reference.
- **Graph (图谱)** shows how characters, locations, objects and chapters connect. Filter by viewpoint or search for a name to narrow the view.
- **[Blueprints (蓝图)](blueprints.md)** let you start with a single line. Switch between the document, storyboard and storylines to see the same outline. Ask the assistant for a book or chapter outline, or a full blueprint. Compare its proposal with the current version before adopting it. Your manuscript stays unchanged.
- **Plot (剧情图)** lets you reorder scenes, lock a detail or compare alternate routes. Confirming a route asks the assistant to draft it. Compare the result with the original chapter and apply it separately if you want to keep it.

## Decide what the assistant can change

In **Settings → Model services (设置 → 模型服务)**, choose a model, test the connection and save your settings. For local writing, first start Ollama, LM Studio or `llama.cpp`. The local preset uses `http://127.0.0.1:11434/v1` and `qwen2.5:14b` as defaults. Change them to match the model you installed. The preset requires no API key.

Open **Permissions (授权)** beside the message box.

| Mode | What happens |
| --- | --- |
| Request approval (请求批准) | Check proposed changes before the assistant saves them. |
| Approve for me (帮我批准) | The default lets the assistant save ordinary changes you request to story notes. It still asks before changing prose, deleting material or running commands. |
| Full access (完全访问权限) | The assistant can use available tools directly. It may edit or delete content without asking again. Back up first. |

For a single message, choose **Read only (只读)** to ask for analysis, or **Suggestions only (只给候选)** to save proposals for review without changing the manuscript. **No proposals (不建候选)** only prevents saving proposals. Other changes remain possible under the current mode.

If you lose the connection, check the conversation, latest chapter and saved notes before retrying. The last operation may have completed. If you see a conflict, save a separate copy of your changes before comparing versions.

## Find earlier scenes

In **Settings → Search and tool selection (知识检索与工具选择)**, turn search on and include story materials if needed. Refresh the index and try a phrase from the manuscript. Search by keyword for exact names, or use the mixed option for similar wording and related notes. Search preferences apply across projects. Results come from the open project.

The default search runs locally. For more advanced local search, download the Qwen3 models from settings. These models help find and sort passages. Writing uses the model selected under **Model services**.

External search services can receive search terms, manuscript passages and candidate excerpts. Even when search runs locally, a cloud writing model may receive the excerpts included with your request. Check what you are sending before you submit. Online tools and plugins can also send data to other services.

## Bring in your own methods and tools

- **Settings → Skill library (技能库)** lets you write a reusable set of instructions, upload a ZIP containing `SKILL.md` or search SkillHub. Read the preview before installing. You can edit and uninstall project skills. Built-in skills are read-only. A skill cannot give the assistant extra permissions.
- **Settings → Plugins (插件)** accepts signed `.yxplugin` files. Check the publisher, fingerprint and requested permissions. A plugin may ask to read or modify prose, use the network or read a supported model service’s full API key. Install only software you trust. Windows runs Python plugins in AppContainer. Content-only plugins work without it. You can review permissions and the publisher fingerprint in the installed plugin list.

## Send chapters to a reader

Open **Delivery (交付)**. Choose DOCX for an editor, EPUB for an e-reader, HTML for a browser, TXT for plain text or Markdown for further editing. Select chapters, check the order and resolve any issues. You can include unfinished chapters explicitly. Pending suggestions stay out of the export. Generate and download the file. If you revise later, generate a new file.

## Back up before moving or upgrading

In **Settings → Project and workspace (项目与工作区)**, back up the current project and download the ZIP to a separate drive. To recover an earlier copy, choose a listed backup and restore it as a new project, or import a ZIP from another computer. Check your most recent chapter and notes before removing any older copy.

For a complete copy of all projects, close the app and copy the whole workspace, including the hidden `.storyide` folder. Model keys and sign-in credentials stay in your computer’s user settings and are excluded from project backups and exports.

For a self-hosted setup, see [installation](installation.md), [upgrade and recovery commands](backup-upgrade.md) and [troubleshooting](troubleshooting.md). Keep the default local access unless you have set up authentication, allowed addresses and HTTPS.
