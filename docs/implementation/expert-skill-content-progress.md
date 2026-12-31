# 八位创作专家的审读方法

2026-12-31 · [选材与适配依据](expert-skill-references.md)

## 目录检查

先运行 `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_expert_skill_content.py --tb=line`，八项均因内置目录缺少对应技能而失败。测试使用临时空作品库，未访问受保护库。

每个技能都要能只凭已提供的材料工作。用空工具部署验证目录、独立启停和正文按需读取，并比对兼容工具清单与专家实际权限。工具声明不授权执行。

## 八种方法

所有方法均依据调研中核对的上游资料用中文改编，配本项目新写的小例子。说明、判断方法、易误判之处和例子都在入口内，阅读方法无需额外请求。按项目解析器去掉文件头与首尾空白，每份正文含链接共 501 至 528 个字符。

| 方法 | 区分判断的例子 |
| --- | --- |
| [故事架构师](../../skills/expert-structure/SKILL.md) | 三次夜宵中，一把椅子的距离足以让关系往前走 |
| [人物心理专家](../../skills/expert-character/SKILL.md) | 已经原谅和愿意同住可以有不同的时间 |
| [剧情推演专家](../../skills/expert-plot/SKILL.md) | 船工拒渡是否改变开庭结果，还取决于其他路线和谁得知延期 |
| [连贯性审校](../../skills/expert-continuity/SKILL.md) | 人能进屋，未必用过那把钥匙 |
| [伏笔与悬念专家](../../skills/expert-suspense/SKILL.md) | 钟表匠看钟有习惯与探听两种解释 |
| [文学编辑](../../skills/expert-style/SKILL.md) | 重复一个词可能让读者听见辩解时的犹疑 |
| [读者体验专家](../../skills/expert-reader/SKILL.md) | 门里传来收音机的声音，只凭已读文字说出期待的变化 |
| [世界观顾问](../../skills/expert-world/SKILL.md) | 同一条限水规定，凭门牌和当面认人有不同的后果 |

## 验证

1. 复跑上面的命令，8 项全部通过。对八个目录逐一运行项目 Python 加 skill-creator 的 `scripts/quick_validate.py`，均通过。
2. `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_expert_skill_content.py tests/test_agent_skills.py tests/test_agent_tool_skills.py --tb=short`，41 项全部通过，作品库防护未发现受保护库访问。
3. 这里核对的是技能内容和目录读取。专属提示词注入、许可随包交付、会话及自定义助手的联调由主任务另行验证。未调用真实供应商。
