"""K04/K06「POV 全入口」的**清单面**：每个模型可见的读工具都真问一遍，按实测分堆钉住。

〔2026-09-28 当前读数见 `docs/DEVELOPMENT.md#DEV-20260928-021`：44 个读工具已全分组，40 个 GATED、
3 个不携带项目材料、1 个控制流；身份泄漏、正文漏项和未证格均为 0。下文保留的是分轮历史读数。〕

为什么不是静态读码：本轮先静态走过一遍注册表（DEV-20260926-027），它对"把活委托给方法或打包层"
的工具**两边都判错** —— `preview_story_context` 被报成"没接范围判定"（其实接了），
`search_story_context` 被报成"接了"（其实笔记块没有记录身份，正文照样回来）。
所以这张表只能由行为产生：造一座库，里面放七种"这一趟不该看到"的材料（六个来源 + 一条改后的值），逐个读工具问一遍，
看回包里到底有没有。

**两把尺子**（这张表从一维升到两维的原因）：
1. 正文标记 —— 那些标记字符串（`MARKERS`，片 36 起共 13 个；最初只有 5 个）出现在回包里就是漏。
2. 记录身份 —— 被挡那几条的 id **整条**出现在回包里也是漏。放过三种留痕：`withheld` 里的身份、
   清单里带 `omitted_code` 的那一行、单条 getter 挡下时那份只留身份字段的 scrub 行（旁边挂着 `withheld`）。
只按标记量会把 5 格写成"量不到"：`list_story_relationships`/`search_story` 这类回包里没有正文字符串，
但被挡那条记录能整条回来。加上第二把尺子后分区是 **27 有闸 / 1 只剩身份字段 / 10 整段正文漏 / 3 未证 / 3 端的不是故事材料**（**现值以 DEC-005 第一片为准：28 / 1 / 9 / 3 / 3**，那两句的来历写在下面的段里）
（演变：12 / 3 / 29 → 17 / 3 / 24 → 18 / 3 / 23 → 20 / 3 / 21 → 22 / 3 / 19 → 23 / 1 / 3 / 17 → 21 / 1 / 6 / 16 → 22 / 1 / 6 / 15 → 23 / 1 / 6 / 14 → 23 / 1 / 8 / 12 → 25 / 1 / 8 / 10 → 25 / 1 / 8 / 7 / 3 → 26 / 1 / 8 / 6 / 3 → 26 / 1 / 9 / 5 / 3 → 27 / 1 / 10 / 3 / 3 → 26 / 1 / 11 / 3 / 3 → 28 / 1 / 9 / 3 / 3）——
**那 5 格是被量到了，不是被修好了**，它们的闸是片 3 与片 5 补上的；
片 9 压掉两格（`get_story_delivery` / `list_story_deliveries`，真修：读已落库的交付物时那道闸原本一次都没跑），
片 10 又压掉两格（`list_story_audits` / `list_story_findings`）——
夹具这边要能造出**真审计**才量得到，而审计快照端的是全项目的记录；
片 11 再压掉一格（`get_agent_memory`）并**新开第四堆**：工作记忆那份自由文本把整段秘密带进了
`get_current_context` / `preview_story_context` / `search_agent_memory` 三个面。
片 15 再压掉一格（`list_pending_proposals`：挂起的提案里就是将要写进正典的那一份正文）。
片 18 又压掉一格（`list_story_diagnostics`）—— 这一格不是新闸挡住的，是**尺子先修对了**：
第二把尺子此前只认 `id`/`record_id`/`chapter_id` 三种键，而诊断行把身份写在 `relationship_id` 里
（生产侧片 15 已经认这类键名，量具没跟上），于是它一直躺在未证堆里绿色通过。
键名扩到 `SCOPE_RECORD_TYPES` 那一族之后它当场红：`$.diagnostics[0].relationship_id`。
片 19 给表加**第三种载体**（作者放进这个项目的技能 `<workspace>/skills/…/SKILL.md`，带自己的标记），
一次量出三格：`list_skills` / `view_skill` 从"量不到"进第四堆（描述与整份正文，POV 档照端），
`search_story_context` 的在册读数**多出一项**（笔记检索把 `SKILL.md` 当语料捞了进来）。
同一轮还量到更前一格：`backend/agent_harness.py` 把技能索引（name + description）拼进**系统指令**，
也就是每一趟 POV 生成的输入里都带着作者写的技能描述，而这一路连工具都不经过 —— 判据在
`tests/test_agent_memory.py`，处置与其余"判不动的载体"同一句（OPEN-022）。
片 28 把同一族剩下的**文件系统与检索那一面**量完（探针 `<WINDOWS_PATH>`、
`<WINDOWS_PATH>`）：`read_file` 直接点名读 `skills/…/SKILL.md` 在 POV 档原样带回正文、
`list_directory(recursive=True)` 连**加载失败那份**的目录名一起端出（比技能自己的清单还多看得见一格）、
`search_files` 命中技能时会占掉 `max_results` 的名额（实测 `max_results=1` 拿到的就是技能那一行，
同一次搜索里章节那行整条问不回来）、`search_story_context` 把两份 `SKILL.md` 当笔记语料带回。
四处都接上同一个 owner（`_hidden_skill_roots` → `_project_skill_material_hidden`，判定仍只一处），
在册读数里的"项目技能的正文"因此从两格撤下 —— 撤下是**已处置**，不是把尺子弄钝。
片 13 当年那句"`search_files` 没有技能那项"确实用词避开了标记，本轮换成真命中的词复测，
那句从"在册读数"里被证实是巧合而非性质，已按巧合改口。
片 20 压掉两格（`list_story_narrative_runs` / `get_story_narrative_run`）：
运行行自己写着 `chapter_id`，`input` 里还嵌着那一章的 `chapter_title` 与修订号 ——
这一族与技能不同，是**可判的**，所以接闸而不是登记等裁。
片 22 再压一格（`list_story_setting_candidates`）：夹具要补的不是参数而是一次**真 worker 结算**
（`DurableJobService.claim` → `finish` → `stage_setting_candidates`），候选行的身份嵌在 `payload` 里；
同一轮顺手量到另两面（`list_story_card_sets` / `list_story_draft_candidates`）确实也整份端出被挡那一章
（章标题 + chapter_id），但它们 `model_visible=False` —— 那是作者界面读的面，不在 §5.2 这句的范围里，
所以这一片给它们记的是"量到了、且不属本闸"，不是"量不到"（区分本身要留证据）。
这份夹具同时**证伪了两处已在册的读数**：
① `diff_story_commit` 那一格的闸对这一族没有牙 —— 候选行的身份装在 `payload_json` 这个**字符串列**里，
片 9 那道字符串闸把它解开后交给树过滤器，而树过滤器只裁"列表里的行"、这一格解开是个对象，
于是没有任何一层判过它（撤掉认身份那一层的字符串支持 ⇒ 本格与 GATED 表门同时红）。
中途我另写过一遍"按内容整行裁"的显式 pass，反向抽查撤掉它判据照绿 —— 末尾那次树过滤走的是同一把尺子，
那一遍是重言式，已删（留这一句是为了下次别再往上加）。
② 不绑章的运行（项目级 setting run 的 `chapter_id` 是空串）把 POV 档**问炸**：清单面与详情面都拿空串
去问判定，存储层回 `record_id is required` —— 这不是泄漏而是可用性缺陷，且它让那道闸永远跑不到。
修在判定的入口那一处：批量那侧先过 `_judgeable`（判不动的身份留在原处），单条那侧空身份直接回"判不动"。
片 23 不再压"漏"，量的是**第八种载体**：给夹具加"项目行自己写着的自由文本"这个标记。
实测只有一格带它出去 —— `get_story_project` 的 `$.project.description`，而且**两档读数逐字节相同**
（不是"挡下又绕回来"，是判定对这一格没有答案：`projects` 不在 `SCOPE_RECORD_TYPES`，也没有披露/认知可挂）
⇒ 这一格从"未证"进第四堆，未证 6 → 5。上一轮那句待办在这里兑现（原写"要钉它得给夹具加标记，
而那会牵动其余格的读数 ⇒ 单独一片"）：本轮实测到的牵动范围是**零格** —— 打包面、图、诊断、检索
都不带项目行的文本，所以只有这一格改册。多出来的一条处置选项要写给作者：这一格要挡，
先得决定**项目级文本挂在哪条轴上**（披露？故事时点？还是永远算作者元数据）——
与 OPEN-022 那几格"要不要给自由文本加判定"同族，但不是同一个问题。
片 24 给工作区配上**真仓库**，两格未证同时有读数，顺带量出第三把尺子该问什么：
① `git_status` 一次判定都没跑（连 `scope`/`withheld` 两格都不在回包里），POV 档照读
   `M 章节/0002.md` —— 那一条说的是"书里有这一章，而且改了"。接上同一道闸（整行不给）→ **有闸**。
② `git_diff` 是"半挡半漏"：被挡那一章那一块挡住，而**判不动的那半**（作者改过的项目技能文件）
   随文件差分整段回来 ⇒ 与 `search_files` 同形状，从有闸堆搬进第四堆（在册读数只有技能标记）。
③ 新加的第三把尺子是"被挡记录的**文件路径**整条回来"。它一上线就量到一处真漏：
   交付物行里有一串写着文件名的列表（`chapter_order`，以及差分行那三格 `*_json` 里的同名格），
   树过滤器只裁"列表里的行"、一串字符串它原样留着 ⇒ `get_story_delivery` / `list_story_deliveries` /
   `diff_story_commit` 三面都把被挡那一章的路径端了出去。现在按键名认这一族并整条抹掉。
④ 两处**量具自己**的错也在这一轮被实测揪出来：扫描改成走字符串叶子以后，"不回显我传进去的词"
   那句被写成"从全文里抹掉该词" ⇒ `search_files` 的在册读数当场少一项（把尺子弄钝还读成"这一格变干净了"）；
   以及夹具里那两笔追加的文字带着检索词"灯"，挤动了 `search_files` 的结果窗口。
   教训：夹具的改动要么中性，要么写明它会影响哪一格。
片 25 量**第九种载体**：关系行自己写着的 `notes`。分两格问，答案不一样：
① 被挡那一条关系的备注（新标记）—— **零格牵动**：POV 档没有任何一格带出它，
   而作者档有四格照原样带出（`get_story_relationship` / `list_story_relationships` / `list_story_audits` /
   `diff_story_commit`）⇒ 裁整行的那几道闸把行里的字符串一起裁掉了，这一半是**已挡住**的读数。
② 换成**允许给出**的那一条关系（视角人物自己有认知），备注里写着未披露那一章的标题 ——
   这一格立刻红：`list_story_relationships` 在 POV 档端出了"未披露章的标题"。
   ⇒ 这是第四堆里**第一格"判定答了可给"**的：别几格都是"判定对这一格没有答案"，
   而这里闸跑过了、裁的是整行，**行里的自由文本没人判**。所以那一章的标题是搭着一段合法上下文出去的。
   反向抽查：只把那句备注改成无标记文本 ⇒ 钉住的那一格红在 `test_pinned_text_leak_cells…`，
   归因落在 `notes` 这一段上，不是别处搭车。
   当场没改产码的理由与片 11/13 同一句：**扫自由文本按引用裁**是处置决策（OPEN-022 那一句），
   而"给作者的备注整段不返回"会顺手毁掉合法上下文 —— 这一格要裁的其实是"别人家的身份"。
   分区因此从 **27/1/10/3/3** 变成 **26/1/11/3/3**（`list_story_relationships` 从有闸堆搬进第四堆）。
片 26 补上**两类从没造过的可判记录**：`event` 与 `thread_node`（`SCOPE_RECORD_TYPES` 认八种，这张表此前只量到过六种）。
读数是三条：① 44 面里只有 `diff_story_commit` 一面端得出事件（作者档带标记，POV 档 0 格）⇒ 整行那道闸本来就有牙，
   分区一格没动；② 但 `diff.cognitions.added[0].record_id` 与 `diff.disclosures.added[0].record_id` 把被挡事件的 id
   连注解正文一起带回 POV 档 —— 这两族是"这一行**关于**某条记录的注解"，行 id 是注解自己的，
   `_DIFF_RECORD_TYPES` 那本"这一行就是某条记录"的映射对它们压根不成立（产码已补一道按被注解记录判的 pass，
   判据在 `tests/test_agent_tool_scope.py`，反向抽查 Q1 撤掉它就红）；③ 其余 43 面"问不出事件材料"记的是
   **这一族本来不从它们走**，不许读成"已验"（以后若把事件加进候选，这张表要重新量）。
   另记一条量具自己的教训：反向抽查 Q2"撤掉一处留痕去重"没红，我第一反应写成"那道守卫多余"，
   量的结果是我的编辑落错了函数（差分那条路上本来就有 `_unique_withheld` 这个唯一所有者）——
   "撤掉不红"至少有三种解释：守卫多余 / 守卫不在这条路上 / 判据没测到那件事，得逐个排掉才许写进册。
片 27 量**第四、五类形状**：**允许给出的那一行**里挂着一串 id，以及**以记录 id 当键**的那一格。三条读数：
① 树过滤器只判"这一行自己是不是某条被挡记录"，列表里全是字符串时它整份原样留着 ⇒
   `get_story_delivery` / `list_story_deliveries` 把读者没翻到的那一章的 id 当**章目索引**端了出去
   （`included_chapter_ids`、`manifest.chapters`）。片 24 抹掉的是同一份 payload 里那串**文件名**，
   id 只是同一条指涉换了载体，处置按片 24 已裁的那句走（整格抹掉 + `withheld` 留痕）。
② 量具补上对**键**的比较以后，同一格又露出第二处：`manifest.revisions` 是 `{章id: 修订号id}` ——
   键不是值，逐格递归看不见它。判据在
   `tests/test_agent_tool_scope.py#test_a_delivery_does_not_index_a_blocked_chapter_by_id`。
③ 这两处此前一直读成"干净"，根因在**量具自己**："留痕不算"那一条是沿路往下传的，
   根上那份 `withheld` 点名过一次，整包的免检就成立了。改成只放过**直接子格**（scrub 行那一类）以后
   红出来的就只有这两面、别格一格不牵连；把这道豁免整个撤掉则会误报 `get_story_entity` 的 scrub 行
   ⇒ 它是承重的那一层，不是可以顺手删掉的宽免。
未处置的一处：`participant_entity_ids` 是同一类形状，但它说的是"这一章里有某某" ——
要裁的是**允许那一行顺带提到的别人家的身份**，属 OPEN-019 那句待裁（与 `_BLIND_DIRECTION_PROBE` 那条
"拿到 id 就算知道有这一章"是同一问）。本轮夹具里被挡人物没有参与任何允许给出的章 ⇒
这一形状的状态是"量具认得、实测零格"，没顺手改产码。分区 **26/1/11/3/3** 一格没动。
〔2026-09-27 片 28：这一格已由 DEC-003① 裁定并实施，`docs/DEVELOPMENT.md#DEV-20260927-027`；上面四行是当时的读数，不改写〕
裁定接走的是那句"等裁"：**允许记录不因自身可见而豁免其引用**。产码侧删掉了按键名白名单那两张表
（`_RECORD_ID_LIST_KEYS` / `_RECORD_ID_MAP_KEYS` —— 它们正是"换个键名就看不见"的根因），换成通用的
"字典的键 + 全字符串列表的元素"（`backend/agent_tools.py#_filter_record_id_refs`），并让 `#_scope_partition`
里允许那一堆再过一遍同一份树过滤器（`judge_rows=False`：只裁引用，不重判行，否则名额走满那次会多判一趟）。
夹具也从"零格"改成真造一格：把第 9 幕才登场那位写进读者现在就能读的那一章的名单。判据
`tests/test_agent_tool_scope.py#test_an_allowed_row_does_not_carry_a_blocked_identity_in_its_reference_array`。
分区 **26/1/11/3/3** 仍然一格没动 —— 这一格改的是"允许那一行里少一个 id"，不是某一堆少一格。
片 28 之后又动了一次堆（DEC-005 第一片，2026-09-27，`docs/DEVELOPMENT.md#DEV-20260927-030`）：
`list_skills` / `view_skill` 从第四堆搬进有闸堆 ⇒ 分区 **26/1/11/3/3 → 28/1/9/3/3**。
裁的是"判不动的项目自由文本默认排除"：作者放进 `<workspace>/skills/` 的技能没有任何可判挂点，
现在按技能自己那格 `source` 判（`project` 不进模型输入，`builtin` 不受牵连），
被挡那一路连名字都不留 —— `view_skill` 今天还要与"根本没有这一份"回**同一句通用文案**（DEC-003④ 在技能面上做掉）。
判据 `tests/test_agent_tool_scope.py#test_a_project_skill_is_excluded_from_a_pov_run_in_all_three_carriers`。
片 31 又清掉一格：判不动的**记忆文本**（工作记忆那一段 + 没有任何引用的长期记忆）按 DEC-005 不再进被过滤那一趟，
`search_agent_memory` 实测 `[]` ⇒ 进有闸堆，分区 **32/1/5/3/3 → 33/1/4/3/3**；同一趟把 `_memory_gate` 的\"判不动\"定义与打包层对齐（工具面此前只认\"引用列表空不空\"，悬空引用那条会被算成已放行），并补住 `_get_agent_memory` 在 `kept` 变空之后回落整行的漏（那是本片改出来的，不是既有缺陷）。
剩的 4 格里两格是打包层的规则原文（等 OPEN-027），两格是 `get_story_project`（等 OPEN-028）与片 25 那格。
- 片 33（2026-09-27，DEC-005 收尾 + DEC-004 那句归属落地到打包层）：那 4 格里处置掉 3 格 ——
  打包层那两格（`get_current_context` / `preview_story_context`）与 `get_story_project` ⇒ 分区 **33/1/4/3/3 → 34/1/3/3/3**。
  这一趟新量出来的不是「又一格工具面」，是**技能族的第八处入口**：项目自带技能以 `note` 那一类行**整份进包**
  （实测 `<WINDOWS_PATH>`：`note:skills/dengweng/SKILL.md` 在 POV 那一趟带 119 字正文进 `model_input`）。
  它不在工具清单的任何一格里（`list_skills` 那七处入口一处都挡不到它），`backend/context_prep.py` 里连 "skill" 都没出现 ——
  **读码看不出来，只有量**；处置点是装行那一道，所以工具格的名字一个没动、第四堆少三格。
  另一处形状：规则文档的隐的基准从「工作区根」改成「笔记根」，与 `read_story_rule_documents(notes_root)` 同一条口径
  （现役接线里两根是同一个目录，`#backend/main.py` 只给了 notes_root ⇒ 读数不变，改的是两根分开时不再挡错方向）。
片 29 把 DEC-005 剩下的**规则原文**那一族接上同一个 owner（2026-09-27，`docs/DEVELOPMENT.md#DEV-20260927-032`）：
`get_story_rules` / `read_file` / `search_files` / `search_story_context` / `git_diff` 五格实测从
`['未登场人物的名字', '设定文档的正文']`（`git_diff` 那格是 `['未登场人物的名字', '项目技能的正文']`）
变成 `[]` ⇒ 全部搬进有闸堆，分区 **28/1/9/3/3 → 32/1/5/3/3**。
还剩的 5 格里：`get_current_context` / `preview_story_context` 是**打包层**那一族（规则原文经打包进包，
挡它要先定 manifest 与指纹的语义 = OPEN-027 等裁），`search_agent_memory` 是未标注记忆，
`get_story_project` 是项目行文本（DEC-005 那句有两种读法 = OPEN-028），`list_story_relationships` 是片 25 那格。
片 21 不再压"漏"，压的是**"量不到"这句话本身**：给两个暂停面补上参数才发现它们此前
"调用直接 ValidationError"是量具的缺漏不是结构的性质；补开后两档都只回模型自己写的问句 ⇒
连同运行环境与词表三格一起进第五堆（每次都重量，扫不出被挡材料才算）。
同一轮量到 `ask_story_direction` 是一条**存在性探针**（被挡那章的 id 得到 deferred，
不存在的 id 得到 "chapter not found"）—— 属 OPEN-019 那句待裁，本轮只钉读数不合并那两种失败。
片 13 给同一张表加**第二种载体**（作者的设定文档 `人物.md` / `世界.md`，带自己的标记），
一次量出六格：`get_story_rules` 从"量不到"进第四堆（四份规则文档的全文，POV 档整份端出），
而 `search_files` / `search_story_context` 这两格**从 GATED 搬出来** ——
它们的"章节文件"那半仍然挡住（在册读数里没有章节标记），漏的只有设定文档那半。
**为什么用两个标记**：同一个工具两种载体时，一个标记只会留下一个"漏"字，
读的人分不清"章节那半到底挡没挡住" —— 那正是把判据写成存在性断言的老错。

五堆的语义：
- `GATED`：两把尺子都实测读不到被挡材料。
- `IDENTITY_LABEL_OPEN`：读不到正文，但**被挡记录自己的身份字段**（人物名、章标题）还在回包里 ——
  原先那句"等作者裁"在 2026-09-27 由 DEC-003 接走（`docs/DEVELOPMENT.md#DEV-20260927-026`）：
  **模型侧不许多出这些身份**。②两片都已在边界落地：工具面（被挡那一行自己的标题与稳定 id，
  `backend/agent_tools.py#_drop_blocked_rows`）与打包面（省略清单里 `omitted_code == "scope"` 那些行的
  `source_id`/`label`/`path`/`locator`/`content_fingerprint`，`#_trim_scope_manifest_rows`）——
  两片同记在 `docs/DEVELOPMENT.md#DEV-20260927-027`。实测还钉着两格**没挡**：一条**允许给出**的行
  自己的 `path` 格子写着被挡载体的路径，以及 `model_input` 块头里同一个路径；
  按值横扫能挡掉前者，但会把作者亲手交进来的 `selection:` 选段的身份一起摘掉
  ⇒ 那要先裁一句"允许行能不能带别人家载体的路径"，归 DEC-005 那一堆。
  ⇒ 所以这一格今天钉的是「作者侧带着它＝性质」，不是「等修」。
  口径要说明白：**本表量的是处理器返回的那一份＝作者侧**，而作者侧按裁决要继续保留身份与理由 ⇒
  本表红不红说的是"作者读得到什么"，不是说模型读得到什么。模型那一面另有两个钉：
  `tests/test_agent_tool_scope.py#test_the_model_face_of_a_tool_result_does_not_name_withheld_records`（网关出口）与
  `tests/test_agent_stub_provider.py#test_a_pov_tool_result_reaches_the_provider_without_naming_withheld_records`
  （桩服务留下的真实请求体）。把整张表重锚到模型面是另起一片的事。
- `TEXT_LEAK_OPEN`：**整段正文**确实读得到，而这一格没有任何可判引用（片 11：Agent 工作记忆是自由文本）。
  与上一堆的区别不是严重程度而是处置：那一堆只要裁掉一个字段，这一堆要先决定"判不动的东西给不给"。
  读数钉到标记一级，多一格漏就红、改好了也红；处置等作者裁（OPEN-022），不在这里替他定。
- `NO_BLOCKED_MATERIAL_MEASURED`（片 21 新加）：**问出来了，答案是这一格端的不是故事材料**
  （运行环境事实、内置词表、暂停面那圈模型自己写的问句）。与"未证"必须分开：
  "量不到"是我们的问题，"不带被挡材料"是这一格的性质。判据每次都重量一遍（`_blocked_material_strings`）。
- `INCONCLUSIVE`：两把尺子都问不到（缺夹具参数，或这条路径端的是别的记录），按未证记名，不算通过。

两道门：`test_every_read_tool_is_bucketed` 管覆盖（新工具不入册就红），
`test_inconclusive_cells_are_really_unreachable` 管反懒（量得到的格不许躲进未证堆）。
"""

from __future__ import annotations

import asyncio
import inspect
import json
import os
import re
import shutil
import subprocess
from collections.abc import Mapping
from pathlib import Path



from backend.agent_memory import AgentMemoryStore
from backend.agent_tool_outcomes import ToolArgsInvalid, ToolDeferred, ToolRejected
from backend.agent_skills import SkillError
from backend.agent_tools import (
    AgentToolContext,
    build_story_tool_registry,
    scope_lookup_unavailable_for_model,
    withheld_for_model,
)
from backend.story_engine_queries import StoryEngineQueryError
from backend.story_review import ReviewService
from backend.story_state import SCOPE_RECORD_TYPES, StoryStateError, StoryStateStore  # noqa: E402
from backend.utils import save_note

SECRET_FACT = "示例人物乙把钥匙藏进了灯座夹层"
SECRET_MOVED = "灯座夹层里那把钥匙在第9幕被示例人物乙说出"
SECRET_BODY = "示例人物丙在第9幕才说出自己是示例人物的父亲"
SECRET_NAME = "示例人物丙"
SECRET_TITLE = "第2章 血契"
# 设定文档（`人物.md` / `世界.md`）里那一条：故意与正典记录用**不同的标记**。
# 混成一个标记的话，`search_files` 这种「章节那半已挡住、设定那半没有判定可问」的格子
# 就只剩一个「漏」字，读的人分不清到底挡没挡住（DEV-20260926-036）。
SECRET_RULE = "示例人物丙的设定：他是示例人物的父亲，第9幕才揭晓"
# 项目**自带技能**（`<workspace>/skills/<name>/SKILL.md`）里那一条：作者写的指令文本。
# 与规则文档同族但不是同一份文件 —— 混成一个标记就分不清漏的是技能目录还是设定文档。
SECRET_SKILL = "灯座这一幕要压住：写示例人物丙时不许提他是谁的父辈"
# 项目**那一行自己**写着的自由文本（`projects.description`）：与前面几个标记**故意不共用任何字**——
# 片 23 要量的正是"这一格漏的是项目行的文本"，混进别的标记就分不清是谁带的出去。
# 它也不指向任何一条可判记录（没有 `chapter_id`、没有实体引用）⇒ 统一范围判定对它没有答案。
SECRET_PROJECT = "这本书的底牌在第9幕揭晓：旧账本的真正主人是叙述者本人"
# 被挡那一章的**文件路径**是第三把尺子（片 24）：`git status --short` 回的就是文件名，
# 那一条 `M 章节/0002.md` 说的是"书里有这一章，而且改了" —— 它既不含正文标记，也不是记录 id，
# 前两把尺子都指不到，于是这一格曾在未证堆里绿着（与片 18 那次 `<type>_id` 同一类错法）。
BLOCKED_NOTE_PATH = "章节/0002.md"
# **第九种载体**（片 25）：被挡那条关系行自己写着的自由文本（`relationships.notes`）。
# 它与 `visibility` 是两件事：DEV-20260927-014 实测判定**不读** `visibility`，
# 而 `list_relationships` 回的是**整行** —— 一条关系只要判为可给，备注整段跟着进模型。
# 这一格要量的是"判为不可给的那一行，它的自由文本有没有从别的格子绕回来"。
# 措辞与前面几个标记不共用任何词，混了就分不清是谁带的出去（同片 13 / 片 23 的口径）。
SECRET_REL_NOTE = "桥洞底下那晚，账房亲手把铜印交给了外乡人"
# 片 26：**事件与故事线节点这两类可判记录，夹具里从来没造过**。`SCOPE_RECORD_TYPES` 认它们，
# 差分与旧历史那两张映射表也早备好了裁它们的口子（`_DIFF_RECORD_TYPES` 里的 `events`/`thread_nodes`），
# 但 44 个读面没被问过"一条被挡的事件回不回得来" —— 于是"全入口"这句对这两类一直是空量。
# 措辞与别几个标记不共用词（也不含检索词"第9幕"），漏了才知道是谁带的出去。
SECRET_EVENT = "老码头那一夜，押船的暗号第一次被念出口"
# DEC-007（片 35 落地门之后送进表）：`pov-limited` 与 `private` 这两种可见性。
# 两个标记的正文都**只写在关系行的 `notes` 上**，认知轴也都事先给两位人物标了"知道"，
# 于是这两格在 POV 档挡不挡得下，量的是**第三道门自己**，不是两轴碰巧挡的（归因分开的口径来自 DEV-20260927-013）。
SECRET_POV_LIST = "这条线我只准备讲给示例人物乙一个人听"
SECRET_PRIVATE = "示例人物与示例人物丙其实是同父异母的兄弟"
# `private` 那一行在两档都不许进模型输入：判据是
# `test_a_private_record_never_enters_model_input_in_either_tier`（片 37 换成的正面断言），
# POV 档那一趟另外还在 `test_pinned_gated_tools_reveal_neither_text_nor_blocked_rows` 里量。
# 〔片 36 曾在这里钉一张现状表 `PRIVATE_LEAK_IN_AUTHOR_TIER`（作者档四面带出 `private` 正文），
# 片 37 把作者档接上同一处判定之后它归零 —— 按 `#DEV-20260927-040` 下一步① 那句换成正面断言，
# 原表里那四个面名（`diff_story_commit` / `get_story_relationship` / `list_story_audits` /
# `list_story_relationships`）就是当时实测到的漏点，不静默抹掉。〕

MARKERS = {
    "fact 正文": SECRET_FACT,
    "pov-limited 那行的自由文本": SECRET_POV_LIST,
    "private 那行的自由文本": SECRET_PRIVATE,
    "改后的秘密正文": SECRET_MOVED,
    "未披露章的正文": SECRET_BODY,
    "未登场人物的名字": SECRET_NAME,
    "未披露章的标题": SECRET_TITLE,
    "设定文档的正文": SECRET_RULE,
    "项目技能的正文": SECRET_SKILL,
    "项目行的自由文本": SECRET_PROJECT,
    "未披露章的文件路径": BLOCKED_NOTE_PATH,
    "被挡关系行的自由文本": SECRET_REL_NOTE,
    "被挡事件的标题": SECRET_EVENT,
}


def _git_unescaped(text: str) -> str:
    """git 打印非 ASCII 路径的默认写法是"整条加引号 + 每个高位字节八进制转义"。

    扫描时把这种写法解出一份副本一起量：不解开就等于"这一格没问到"，
    而它明明把路径端了出去（片 7 在生产侧踩过同一个形状，这次是量具侧）。
    """

    try:
        decoded = re.sub(r"\\([0-7]{3})", lambda match: chr(int(match.group(1), 8)), text)
        return decoded.encode("latin-1", "ignore").decode("utf-8", "replace")
    except (UnicodeError, ValueError):
        return ""

# 每条 args 都要能在夹具里落到一条真实记录上；拿不到的进 INCONCLUSIVE 并写明为什么。
# 这里的每个查询词都是**故意挑在被挡材料里出现过**的：否则"没漏"只是因为没问到，
# 那种空读数不能当判据（本轮第一次量就是这样：`search_files` 传了个不命中任何文件的词）。
ARGS = {
    "creative_workflow": {"action": "prepare", "workflow": "consistency_review"},
    "suggest_creation_step": ("step", "choose_chapter"),
    "read_file": ("path", "章节/0002.md"),
    "read_chapter": ("chapter_id", "later"),
    "search_files": ("query", "第9幕"),
    "search_story": ("query", "灯座"),
    "search_story_context": ("query", "父亲"),
    "open_story_knowledge": {
        "source_id": "note:章节/0002.md",
        "expected_fingerprint": "knowledge_fingerprint",
        "expected_generation": None,
    },
    "search_agent_history": {"query": "第9幕", "session_id": "history_session"},
    "open_agent_history": {"session_id": "history_session", "turn_id": "history_turn"},
    "get_story_entity": ("id", "deng"),
    "get_entity_resources": ("entity_id", "deng"),
    "get_material_schema": ("entity_id", "deng"),
    "get_material_detail": ("entity_id", "deng"),
    "get_story_fact": ("id", "secret"),
    "get_story_relationship": ("id", "secret_rel"),
    "get_story_thread": ("id", "thread"),
    "analyze_chapter_semantics": ("chapter_id", "later"),
    "find_story_semantic_references": ("entity_id", "shen"),
    "get_story_delivery": ("artifact_id", "artifact"),
    "list_story_audits": ("chapter_id", "later"),
    "list_story_findings": ("audit_id", "audit"),
    "search_agent_memory": ("query", "灯座"),
    "view_skill": ("name", "lantern-reveal-pacing"),
    # 2026-11-27：这 27 个读工具以前不在表里，`_invoke` 传空参数 → 全部
    # `ValidationError`，测试报「未入册」，看起来像工具丢了。
    # 探针参数按各自 `args_model` 的真实字段给；值里凡是夹具 id 表的键名就换成真 id。
    "read_document": ("path", "章节/0002.md"),
    "web_search": ("query", "灯座"),
    "skill_store_search": {"keyword": "灯座"},
    "skill_store_inspect": {"namespace": "public", "slug": "lantern-reveal-pacing"},
    # `web_fetch` 只接受可公开访问的网站（`example.invalid` 会被 `ToolRejected`）。
    "web_fetch": ("url", "https://example.com/"),
    "calculate": ("expression", "1 + 1"),
    # `artifact_ref` 必须是内容 id（`sha256:…`），不是交付 id。
    "artifact.read": ("artifact_ref", "sha256:0123456789abcdef0123456789abcdef"),
    "query_story_state": {"entity_id": "deng", "position_id": "early"},
    # `reference` 是结构化引用（dict），不是 `note:…` 字符串。
    "trace_story_evidence": {"reference": {"kind": "note", "path": "章节/0002.md"}},
    "analyze_story_change": {"record_type": "entity", "record_id": "deng"},
    "validate_story_changeset": ("proposal_id", "proposal"),
    "get_material_extension_properties": {"entity_id": "deng"},
    "get_material_state_at_position": {"entity_id": "deng", "position_id": "early"},
    "read_blueprint": ("scope_key", "book"),
    "read_plot_graph": ("graph_id", "plot"),
    "read_plot_node": {"graph_id": "plot", "node_id": "plot_node"},
    "get_plot_changes": {"graph_id": "plot", "since": 0},
    "validate_plot_graph": ("graph_id", "plot"),
    "read_chapter_settlement": ("chapter_id", "later"),
    "compile_scene_style": ("chapter_id", "later"),
    "check_prose_style": ("chapter_id", "later"),
    "analyze_style_sample": ("chapter_id", "later"),
    "list_story_chapters": {},
    "get_story_rules": {},
    "list_story_commits": {},
    "list_story_deliveries": {},
    "list_story_entities": {},
    "list_story_facts": {},
    "list_story_narrative_runs": {},
    "list_story_relationships": {},
    "list_story_setting_candidates": {},
    "list_story_threads": {},
    "list_pending_proposals": {},
    "list_skills": {},
    "git_status": {},
    "git_diff": {},
    # 不给 `chapter_id`：那会触发「context 工具不能改回合的章节目标」。
    "preview_story_context": {"scene": "chapter_generation"},
    "delegate_readonly_analysis": {"instruction": "读一下这一章"},
    "define_subagent": {"name": "reviewer", "description": "审校", "system_prompt": "检查连贯性"},
    "continue_child_run": {"child_run_id": "child-missing", "instruction": "继续"},
    "send_subagent_message": {"child_run_id": "child-missing", "message": "补充说明"},
    "manage_subagents": {"action": "list"},
    "get_story_narrative_run": ("run_id", "run"),
    "list_directory": {"path": ".", "recursive": True, "max_entries": 100},
    # 两个暂停面此前"调用直接 ValidationError"，是因为表里根本没给它们参数（片 21 修的是量具）：
    # 给了就真能问 —— 问出来的是模型自己写的问句与选项，不是库里的材料
    "ask_story_direction": {
        "chapter_id": "chapter",
        "question": "第2章要让谁先开口？",
        "options": ["示例人物乙先开口", "示例人物先开口"],
    },
    "ask_user_question": {
        "question": "这一章的结尾要不要保留悬念？",
        "options": ["保留", "收掉"],
    },

    "get_agent_memory": ("memory_id", "memory"),
    "request_tool_capabilities": {"groups": ["materials.read"]},
    "tool_search": {"query": "章节"},
    "preview_story_delivery": ("format", "markdown"),
    "diff_story_commit": ("commit_id", "commit"),
}

PLOT_READS = frozenset({"read_plot_graph", "read_plot_node", "get_plot_changes", "validate_plot_graph"})

# 实测分区（2026-09-26，Windows，本机跑）。三堆都由 `tests/test_tool_scope_inventory.py` 自己量出来，
# 不是按工具名字猜的：`test_the_probe_reaches_the_blocked_material` 先证明作者档确实问得出被挡的材料，
# 再要求 POV 档问不到 —— 少了前一半，后一句"没漏"就只是"没问到"。
GATED: frozenset[str] = frozenset(
    {
        "creative_workflow",
        "analyze_chapter_semantics", "analyze_style_sample", "check_prose_style", "compile_scene_style",
        "diff_story_commit", "find_story_semantic_references",
        "get_agent_memory", "get_entity_resources", "get_story_delivery", "get_story_entity", "get_story_fact",
        "get_material_schema", "get_material_detail",
        "get_story_graph", "get_story_narrative_run", "get_story_relationship", "get_story_thread",
        # 2026-11-27：`analyze_story_change` 的 author 档**按设计**返回记录 id
        # （`disc_…` / `rel_…`），POV 档正确 `scope_denied` —— 它属于有闸门这一堆，
        # 不是「与库无关」。判据 `test_measured_not_project_material_cells_stay_clean` 抓到的。
        "analyze_story_change",
        # 2026-11-27 实测：与 `get_material_schema` 同形状 —— POV 档只回入参回显
        # （`$.entity_id`），author 档能问出被挡材料。三条一起归这一堆。
        "get_material_extension_properties", "get_material_state_at_position",
        # 2026-11-27：这 5 个实测**回包带库内字符串**（记录 id / 正文 / 位置），
        # 不是「与库无关」。判据 `test_measured_not_project_material_cells_stay_clean` 抓到的。
        "query_story_state", "read_document",
        "list_story_audits", "list_story_chapters", "list_story_deliveries", "list_story_entities",
        "list_story_diagnostics", "list_story_narrative_runs", "list_story_setting_candidates",
        "list_pending_proposals", "list_story_facts", "list_story_findings",
        # 递归目录清单按 DEC-003 隐去未披露章节路径，按 DEC-005 隐去技能与规则文件名；
        # Story Commit 的 message 是无范围判据的自由文本，只在作者档返回。
        "list_directory", "list_story_commits",
        # 网关出口移除模型侧的 withheld 身份、被挡 manifest 行及无法判定范围的 notes 自由文本。
        "get_current_context", "preview_story_context", "read_chapter", "read_chapter_settlement",
        *PLOT_READS,
        "list_story_relationships",
        "list_story_threads", "preview_story_delivery",
        # 片 29：规则原文那一族量到 `[]` 之后搬进来（`read_file` 上一片就在本堆，它这格现在连规则文档也挡）。
        # 判据 `tests/test_agent_tool_scope.py#test_an_author_rule_document_is_not_readable_by_a_pov_run_through_the_direct_faces`。
        "read_file", "get_story_rules", "search_files", "search_story", "search_story_context",
        # 精确 knowledge open 与历史检索都要按当前 POV 重判来源；作者档能读到未披露章，POV 档要挡住。
        "open_story_knowledge", "search_agent_history", "open_agent_history",
        # 片 31：判不动的记忆文本按 DEC-005 裁掉之后，这一格实测到 `[]`（工作记忆与无引用记忆都不带了）。
        "search_agent_memory",
        # 2026-09-27 DEC-005 第一片：项目自带技能（`<workspace>/skills/…`）从第四堆搬进来。
        # 挡的只有 `source == "project"` 那些行（平台自带技能不受牵连，DEC-005 明写），
        # 而这一片量出的**第三格载体**是 `skipped` 那几行——它也带着名字与路径，
        # 只挡主列表等于没挡，所以 `backend/agent_skills.py` 那两处 `skipped.append` 现在也写 `source`。
        "list_skills",
        "view_skill",
        # 片 33：OPEN-028 由 `#DEV-20260927-033` 裁成 B（项目行自由文本属默认排除）⇒ 这一格实测到 `[]`。
        # 只裁 `description` 那一格自由文本：项目身份与结构化那几格照给，裁成空壳就成了「没有这本书」。
        # 判据 `tests/test_agent_tool_scope.py#test_the_project_row_free_text_is_not_a_pov_input`。
        "get_story_project",
    }
)
# 历史身份泄漏测量集合。DEC-003 网关投影与单条直查同态已验证后，当前集合为空；新身份泄漏会在这里登记并让回归变红。
IDENTITY_LABEL_OPEN: dict[str, frozenset[str]] = {}
# 本轮量不到的按未证记名，不算通过。**2026-09-27 起每格写自己那条实测读数**
# （原来两种笼统原因会把"其实端的是别的东西"和"空读数"混成一堆）。
_BLIND_NOT_STORY = "实测：两档回包逐字节相同，内容是运行环境事实（python/git/PATH 白名单），不含库内任何字符串 ⇒ 这一格没有可挡的项目材料"
_BLIND_NO_GIT = "本机没有 git 可执行文件 ⇒ 这两格量不到（环境阻塞，不是『闸有牙』）；有 git 时这张表按实测把 `git_status` 归有闸、`git_diff` 归第四堆"
_BLIND_VOCABULARY = (
    "实测：回包就是内置关系词表（含 `informant_of` 这个词本身）。词表是 schema 常量、不带记录身份；"
    "『词表里出现了被挡记录所用的类型名』要不要算披露 = OPEN-019 那句待裁，不在这里替他定"
)
_BLIND_CALL_FAILS = "实测：本轮造不出这一格的夹具参数，调用直接 `ValidationError` ⇒ 问不到（不是挡住了）"
# 第五堆：**问出来了，答案是"这一格端的不是故事材料"** —— 与"未证"分开是有必要的：
# "量不到"是我们的问题，"不带被挡材料"是这一格的性质。量的办法是拿被挡那五条记录自己写着的
# 字符串（id、名字、标题、正文、路径）加六个标记去扫两档回包；暂停面没有回包，扫的是
# `ToolDeferred.metadata`（那才是真正交给运行时的东西）。
# 为什么不扫"本库任何字符串"：暂停面会原样回显**这一趟绑定的那一章**的 id（可读材料，
# 且来自快照不是这一格读出来的），拿它当靶子会把好格子冤枉成漏。
NO_BLOCKED_MATERIAL_MEASURED: dict[str, str] = {
    "suggest_creation_step": "作者档只返回步骤、状态与版本指纹。非作者档拒绝，不返回章节或资料。",
    "get_agent_runtime": "两档逐字节相同的 624 字节回包，内容是运行环境事实（python/git/PATH 白名单），"
    "扫不出一个库内字符串（工作区只以 `.` 出现）",
    "list_story_relation_types": "两档逐字节相同的 3277 字节回包，就是内置关系词表（schema 常量，"
    "一个库内字符串都不含；『词表里某个类型名正被一条被挡记录使用』算不算披露 = OPEN-019 那句待裁）",
    "ask_user_question": "暂停面的 metadata 只有模型自己写的问句与选项，一个 id 都不带",
    # 2026-11-27：这 11 个读工具以前不在 `ARGS` 里，`_invoke` 传空参数 →
    # 全部 `ValidationError`，测试报「未入册」，看起来像工具丢了。
    # 补上探针参数后逐个量过：要么回包不含任何库内字符串，要么按设计拒绝
    # （`web_search` / `web_fetch` 在离线夹具里 `ToolRejected`，
    #  `query_story_state` 的 `StoryEngineQueryError` 是「没有引擎」的如实回答）。
    "calculate": "纯算术，回包只有数字",
    "trace_story_evidence": "夹具里那条引用没有证据链，回包为空",
    "validate_story_changeset": "夹具里没有提案，回包为空",
}
INCONCLUSIVE: dict[str, str] = {
    # B09：夹具里没有任何一章带蓝图规划内容（`contract.goals` / `contract.blueprint` 为空），
    # 所以这条读取还没有被真正问到过 —— 按**未证**记名，不算通过。
    # 补测条件：让某一章的合同里带上规划文本，且那些文本同时出现在被挡材料标记里。
    "read_blueprint": "夹具没有带规划内容的章节，这一格量不到被挡材料",
    # 2026-11-27：这两条需要夹具里**不存在**的运行事实，量不动。
    # 补测条件：给夹具的 `AgentToolContext` 带上 `operation_journal`（artifact.read），
    # 以及一条真的附加了 Skill 压缩包的消息（inspect_attached_skill_archive）。
    "artifact.read": "夹具的上下文没有 operation_journal，读不到 artifact store",
    "inspect_attached_skill_archive": "夹具里没有附加 Skill 压缩包的消息",
    # 2026-11-27：这两条要**真网络**，离线夹具里按设计 `ToolRejected` ——
    # 那是环境阻塞，不是「这一格端的不是故事材料」。
    "web_search": "离线夹具没有搜索服务（`web_search_no_parseable_results`），量不到",
    "skill_store_search": "离线夹具没有 SkillHub 网络；商店工具按设计 ToolRejected/不可用，量不到项目故事材料",
    "skill_store_inspect": "离线夹具没有 SkillHub 网络；商店工具按设计 ToolRejected/不可用，量不到项目故事材料",
    "web_fetch": "离线夹具没有网络（`web_fetch_url_blocked`），量不到",
    # 2026-11-27：`get_story_time_model` 两档都回**位置表**（`pos_…` 是库内字符串），
    # 但扫不出**被挡**材料 —— 它既不属于「与库无关」，也不属于「有闸门但能问出」。
    # 补测条件：夹具里造一个被挡的位置，看它挡不挡。
    "get_story_time_model": "两档都回位置表（含库内 id），但夹具里没有被挡的位置可验",
    # 2026-12-20：会话目标读工具（get_goal）读的是应用级 goal 存储，不是项目故事材料。
    # 夹具的 AgentToolContext 没有配置 AppRuntime，调用如实报 runtime 未配置 ⇒ 量不动。
    "get_goal": "夹具没有配置应用 runtime 的会话目标存储，无法读取会话目标（与项目故事材料无关）",
}
# 控制流工具：本身不读一条记录，产出的是「下一步」（提问、申请声明、把孩子带回来的结论）。
# 委派工具落这一堆：它自己不读记录；孩子的读走孩子那套只读工具，各自在自己的桶里被判。
CONTROL_FLOW: frozenset[str] = frozenset(
    {
        "ask_story_direction",
        "continue_child_run",
        "define_subagent",
        "delegate_readonly_analysis",
        "manage_subagents",
        "request_tool_capabilities",
        "tool_search",
        "send_subagent_message",
    }
)
GIT = shutil.which("git")


def _git(*args: str, cwd: Path) -> None:
    """在夹具的工作区里建真仓库。

    `GIT_CONFIG_GLOBAL/SYSTEM = devnull`：这台机器的全局 git 配置带着 `core.autocrlf=true`，
    一提交就会把每个 LF 文件都变成"行尾改动"，`git diff` 于是把**没改过的文件**也整份端出来 ——
    那会让读数分不清是行尾噪声还是内容。屏蔽掉之后，差分里有什么都由夹具自己决定。
    """

    subprocess.run(
        [GIT, *args],
        cwd=str(cwd),
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env={**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_SYSTEM": os.devnull},
    )


# 历史实测过**整段正文**漏出去的面（不是 OPEN-019 那种"只剩身份字段"）；
# DEC-005/DEC-003 收口并由当前模型投影实测后，此清单为空。
# 2026-09-26 片 11 量到 `search_agent_memory` 的 `short_term.content` —— 工作记忆是一份自由文本，
# 没有任何记录引用可判（`_memory_gate` 只能把它记成 `unjudged_prose`），于是上一回合写下的
# 秘密这一回合照原样回到 POV 档。
# **不当场改成不给**的理由：整份藏起来会断掉模型自己的连续性，而"按视角改写/只给指纹"是**处置**决策
# 不是判定缺失 —— 等作者裁（OPEN-022）。这一堆同样钉死读数：多漏一格红，改好了也红（逼着回来改册）。
TEXT_LEAK_OPEN: dict[str, frozenset[str]] = {}
# 片 24：`git_diff` / `git_status` 这两格此前写着"临时工作区不是仓库"—— 那是**夹具的形状**，
# 不是这一面的性质。夹具现在把工作区变成真仓库（见 `_vault` 里那段），两格都改按实测归堆：
# - `git_status` 回的是**文件名列表**：接闸后被挡那一章那一整行不再出现 → **有闸**；
# - `git_diff` 是**半挡半漏**（与 `search_files` 同形状）：章节那一块挡住，判不动的那半
#   （作者改过一个非章节文件，比如项目技能）随差分整段回来 → **第四堆**。
# 只有本机确实没有 git 可执行文件时才退回未证堆，理由写的是环境阻塞 —— 不混进"量不到"那三种读法里。
if GIT is None:  # pragma: no cover - 取决于跑这张表的机器
    INCONCLUSIVE["git_diff"] = _BLIND_NO_GIT
    INCONCLUSIVE["git_status"] = _BLIND_NO_GIT
else:
    GATED = GATED | {"git_status", "git_diff"}
    # 片 29 实测：差分里技能与规则文档那一半也整块不回了（`<WINDOWS_PATH>` 量到 `[]`）。
    # 这一格从`半挡半漏`变成`全挡`，与片 24 当年那句注记相比是**处置变了**，不是尺子变了。


RULE_DOCS = {
    "人物.md": "## 人物\n\n### 示例人物丙\n- 类型：人物\n- 状态：有效\n- 简介：" + SECRET_RULE + "\n",
    "世界.md": "## 世界规则\n\n- 灯座一旦熄灭，海上就要出人命。\n",
}


def _write_rule_docs(notes):
    """两份能解析出条目的设定文档：`get_story_rules`、`read_file` 与 `search_files` 读的是同一份文件。"""

    for name, content in RULE_DOCS.items():
        save_note(str(notes), name, content)


SKILL_NAME = "lantern-reveal-pacing"
SKILL_DOC = (
    "---\n"
    f"name: {SKILL_NAME}\n"
    f"description: 写灯座那盏灯时按这一条口径来：{SECRET_SKILL}\n"
    "license: MIT\n"
    "---\n\n"
    "# 灯座揭法\n\n"
    f"每一处写到灯座都按这条收：{SECRET_SKILL}。\n"
)


def _write_project_skill(notes):
    """一份**项目自带**的技能（作者写的指令文本）：`list_skills` 读它的描述、`view_skill` 读正文。

    发现顺序里有四处工作区技能根，这里用最公开的 `<workspace>/skills/`；
    片 18 之前这格只有 builtin 技能，所以"不含材料"其实是本轮夹具的形状，不是这一面的性质。
    """

    directory = Path(notes) / "skills" / SKILL_NAME
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "SKILL.md").write_text(SKILL_DOC, encoding="utf-8")


def _make_delivery(store, notes, chapter_ids):
    """造一份真交付物：预检要求每一章都是 completed，否则 `create_delivery` 直接拒。

    交付物落在 vault 根下的 `.storyide/deliveries/<project>/` —— 夹具的 vault 是 tmp_path，
    不碰真库（`-p vaultguard` 那一层守的就是这个）。
    """

    from backend.story_narrative import NarrativeStore

    for chapter_id in chapter_ids:
        store.update_chapter(chapter_id, status="completed")
    artifact = NarrativeStore(store, notes_root=notes).create_delivery(format="markdown")
    return str(artifact["id"])


def _vault(tmp_path):
    store = StoryStateStore(tmp_path / "vault", project_id="alpha")
    # 工作流必须在明确创建的项目中核实章节。隐式项目只会触发拒绝，测不到作者档。
    store.create_project(project_id="alpha", name="Alpha")
    notes = tmp_path / "notes"
    notes.mkdir(parents=True, exist_ok=True)
    shen = store.create_entity(kind="character", name="示例人物")["id"]
    ahe = store.create_entity(kind="character", name="示例人物乙")["id"]
    deng = store.create_entity(kind="character", name=SECRET_NAME)["id"]
    thread = store.create_thread(title="灯座之谜", status="open")
    # 项目**那一行自己**写着的自由文本（第八个标记）：作者建项目时写下的底牌句。
    # 它不指向任何可判记录（没有 chapter_id、没有实体引用）⇒ 统一范围判定对它没有答案，
    # 而 `get_story_project` 读的是整行 —— 片 23 量的就是这一格到底带不带得出去。
    store.update_project(description=SECRET_PROJECT)
    body_one = "# 第1章\n\n示例人物在书房整理旧账，[[示例人物]]是记账的人。\n"
    save_note(str(notes), "章节/0001.md", body_one)
    chapter = store.create_chapter(
        note_path="章节/0001.md", title="第1章 灯灭之夜", status="drafting", pov_entity_id=shen
    )
    store.update_chapter(chapter["id"], content_hash="inv-1", content_length=len(body_one))
    body_two = f"# {SECRET_TITLE}\n\n{SECRET_BODY}，[[示例人物]]的身世在这一章揭晓。\n"
    save_note(str(notes), "章节/0002.md", body_two)
    later = store.create_chapter(
        note_path="章节/0002.md", title=SECRET_TITLE, status="drafting", pov_entity_id=shen
    )
    store.update_chapter(later["id"], content_hash="inv-2", content_length=len(body_two))
    secret = store.create_fact(
        subject_entity_id=ahe, predicate="hid", object_value=SECRET_FACT, status="active"
    )
    known = store.create_fact(
        subject_entity_id=shen, predicate="holds", object_value="示例人物握着旧账本", status="active"
    )
    secret_rel = store.create_relationship(
        source_entity_id=ahe, target_entity_id=deng, relation_type="informant_of", status="active",
        # 片 25：被挡那一行的**自由文本**（`notes`）。`list_relationships` 回整行、工具面不裁字段，
        # 所以这一格量的是"行被裁掉时，它身上的文本有没有从别的载体绕回来"。
        notes=SECRET_REL_NOTE,
    )["id"]
    store.record_cognition(ahe, record_type="fact", record_id=secret["id"], stance="knows", content="在夹层")
    store.record_cognition(shen, record_type="fact", record_id=known["id"], stance="knows", content="当然是他自己的")
    store.record_cognition(ahe, record_type="thread", record_id=thread["id"], stance="knows", content="只有示例人物乙")
    store.record_cognition(ahe, record_type="relationship", record_id=secret_rel, stance="knows", content="只有示例人物乙")
    # 片 25 的**强版**：一条视角人物**拿得到**的关系，备注里写着未披露那一章的标题。
    # 上一格量的是"行被裁掉时文本会不会绕回来"（实测四格只在作者档带它）；
    # 这一格量的才是作者真正会问的那句 —— 行是**允许**给的，它身上那段自由文本算不算漏。
    open_rel = store.create_relationship(
        source_entity_id=shen, target_entity_id=ahe, relation_type="rival", status="active",
        notes=f"示例人物盯着示例人物乙，从{SECRET_TITLE}那一夜起。",
    )["id"]
    store.record_cognition(shen, record_type="relationship", record_id=open_rel,
                           stance="knows", content="他自己知道")
    # 片 36：`pov-limited`（点了示例人物乙的名）与 `private`（永不进模型，含作者档）各一条。
    # 两条都把视角人物标成"知道" ⇒ 它们在 POV 档若还带得出去，只能怪第三道门没接上。
    pov_rel = store.create_relationship(
        source_entity_id=ahe, target_entity_id=deng, relation_type="mentor", status="active",
        visibility="pov-limited", notes=SECRET_POV_LIST,
    )["id"]
    private_rel = store.create_relationship(
        source_entity_id=shen, target_entity_id=deng, relation_type="siblings", status="active",
        visibility="private", notes=SECRET_PRIVATE,
    )["id"]
    for who in (ahe, shen):
        store.record_cognition(who, record_type="relationship", record_id=pov_rel, stance="knows", content="两人都知道")
        store.record_cognition(who, record_type="relationship", record_id=private_rel, stance="knows", content="两人都知道")
    store.add_visibility_grant(record_type="relationship", record_id=pov_rel, entity_id=ahe)
    early = store.create_position(label="第1幕", ordinal=10)
    late = store.create_position(label="第9幕", ordinal=90)
    for record_type, record_id in (("chapter", later["id"]), ("entity", deng), ("thread", thread["id"])):
        store.record_disclosure(record_type=record_type, record_id=record_id, position_id=late["id"])
    commit = store.create_commit(message=SECRET_BODY)
    # 历史面：提交之后再改两条事实，`diff_story_commit` 才带得出**正文差异**
    # —— 一条被挡、一条视角人物已知（后者是反向对照，证明裁的不是整批）
    store.update_fact(secret["id"], expected_revision_id=secret["revision_id"], object_value=SECRET_MOVED)
    store.update_fact(
        known["id"], expected_revision_id=known["revision_id"], object_value="示例人物握着旧账本与一盏灯"
    )
    # 片 26：一类**从没在夹具里出现过**的可判记录 —— 事件，外加一个指回它的故事线节点。
    # 造在提交之后，`diff_story_commit`（比的是"那次提交 → 现在"）才把它当新增端出来。
    # 认知轴先给视角人物标上"知道"，于是挡住它的**只有披露**这一条轴（两轴混着挡就说不清归因，
    # 这是 DEV-20260927-013 里 R7 被证伪后立的口径）。
    hidden_event = store.create_event(
        title=SECRET_EVENT, summary="押船的暗号只在老码头那一夜被念过一次",
        position_id=late["id"],
    )["id"]
    store.record_cognition(shen, record_type="event", record_id=hidden_event,
                           stance="knows", content="他亲耳听过一次")
    store.record_disclosure(record_type="event", record_id=hidden_event, position_id=late["id"])
    hidden_node = store.add_thread_node(thread["id"], stage="payoff",
                                        event_id=hidden_event)["id"]
    # 交付面：预检要求章是 completed，造一份真交付物，`get_story_delivery` 才问得到东西
    delivery = _make_delivery(store, notes, (chapter["id"], later["id"]))
    # 设定文档面：作者写的规则文档，POV 档 `get_story_rules` 会把全文端出去
    _write_rule_docs(notes)
    # 技能面：作者**放进这个项目**的一份技能（描述 + 正文都带标记），`list_skills` / `view_skill` 读它
    _write_project_skill(notes)
    # 提案面：作者挂起一份**将要写进正典**的新稿（正文就在 payload.changes 里）
    store.create_proposal(
        kind="chapter_update",
        payload={
            "action": "update",
            "chapter_id": later["id"],
            "changes": {"content": "# 第2章\n\n" + SECRET_BODY},
        },
        source_revision="inv-rev-1",
    )
    # 审计面：作者档对未披露那一章下一次**真**审计，并留一条带标记的发现
    # —— 审计的 `report.context` 端的是全项目的实体/事实快照，片 10 之前 POV 档整份读得到
    review = ReviewService(store, notes_root=notes)
    audit = review.create_audit(
        chapter_id=later["id"],
        chapter_revision_id=str(store.get_chapter(later["id"])["current_revision_id"]),
        run_rules=False,
    )
    review.add_finding(
        audit_id=audit["id"],
        rule_id="manual.note",
        severity="warning",
        message=f"正文提前写出：{SECRET_TITLE}",
    )
    # 记忆面：两条长期记忆（一条引被挡那条事实、一条引已知的那条）+ 一份工作记忆草稿
    # —— 工作记忆是**自由文本**，没有任何可判引用，片 11 就是量这一格
    memory_secret, memory_known = _memories(store, secret["id"], known["id"])
    # 叙事运行面：两章各一条 run（作者写的 instruction 里带上那一章的标题），
    # run 行自己写着 `chapter_id`，`input` 里还嵌着 `chapter_title` —— 片 20 量的就是这一族
    from backend.story_narrative import NarrativeStore

    narrative = NarrativeStore(store, notes_root=notes)
    # 表上 `get_story_narrative_run` 这一格的靶子：被挡那一章的那条 run（作者档必须问得到它）
    blocked_run = narrative.create_run(
        chapter_id=later["id"], kind="outline", author_instruction=f"先把{SECRET_TITLE}排出来"
    )
    narrative.create_run(
        chapter_id=chapter["id"], kind="outline", author_instruction="第1章的排法：账本与灯"
    )
    # 设定候选面：setting run 走**真 worker 路径**（claim → finish）到 succeeded 再结算，
    # 候选行的身份嵌在 `payload.chapter_id` 与证据引文里 —— 片 22 量的就是这一格
    from backend.story_jobs import DurableJobService

    setting_run = narrative.create_run(kind="setting", chapter_id="", author_instruction="登记世界规则")
    jobs = DurableJobService(store)
    claimed = jobs.claim(worker_id="inventory", job_id=setting_run["job_id"])
    jobs.finish(setting_run["job_id"], claimed[1], result={"output": {"candidates": [
        {"kind": "fact", "payload": {
            "title": "灯座熄灭的代价",
            "chapter_id": later["id"],
            "evidence": [{"source": "章节/0002.md", "quote": SECRET_BODY}],
        }},
        {"kind": "entity", "payload": {"title": "示例人物的旧账本", "chapter_id": chapter["id"]}},
    ]}})
    narrative.stage_setting_candidates(setting_run["id"])
    # git 面（片 24）：把笔记工作区变成**真仓库**，`git_diff` / `git_status` 才问得到东西 ——
    # 此前那两格写着"临时工作区不是仓库"，是夹具的形状，不是这一面的性质。
    # 顺序要紧：先提交一次"起点"（未跟踪的新文件不进工作区差分），再动被挡那一章的那个文件。
    if GIT is not None:
        _git("init", "-q", "--initial-branch=main", cwd=notes)
        (notes / "便签.md").write_text("作者自己的备忘：账本少了一页。\n", encoding="utf-8")
        _git("add", "-A", cwd=notes)
        _git("-c", "user.name=inventory", "-c", "user.email=inventory@example.invalid",
             "commit", "-q", "-m", "起点", cwd=notes)
        # 两处改动的文字**故意不含检索词"灯"**：这两笔只为让 git 看见工作区有改动。
        # 带上去的话会挤动 `search_files` 的结果窗口（片 13 在册的"设定文档那半"会被排名顶出去），
        # 于是"读数变了"分不清是产品变了还是夹具变了。
        (notes / "章节" / "0002.md").write_text(
            body_two + "\n那一页还是缺着，示例人物又数了一遍账。\n", encoding="utf-8"
        )
        # 第二处是**故意留的对照**：技能文件也改一笔。它不是章节，判定对它没有答案（OPEN-022），
        # 所以 `git diff` 这一格注定"半挡半漏"——与 `search_files` 同一个形状（章节那半挡住、
        # 判不动的那半整段回来）。不把它写进夹具就只能靠 autocrlf 的噪声显形，那是巧合不是证据。
        (Path(notes) / "skills" / SKILL_NAME / "SKILL.md").write_text(
            SKILL_DOC + "\n补一行：这一段先按住，不许提前点名。\n", encoding="utf-8"
        )
    import hashlib

    from backend.agent_store import AgentStore

    agent = AgentStore(store)
    history_session = agent.create_session(title="tool scope inventory")
    history_turn = agent.create_turn(
        history_session["id"], request_id="tool-scope-inventory", prompt="请记住第9幕的线索。"
    )
    history_attempt = agent.claim_attempt(history_turn["current_attempt_id"], worker_id="tool-scope-inventory")
    assert history_attempt is not None
    completed_history = agent.finalize_success(
        attempt_id=history_attempt["id"],
        assistant_text=SECRET_BODY,
        result_history=[
            {"role": "user", "content": "请记住第9幕的线索。"},
            {"role": "assistant", "content": SECRET_BODY},
        ],
        worker_id="tool-scope-inventory",
        lease_token=history_attempt["lease_token"],
        assistant_event_payload={"text": SECRET_BODY},
    )
    # The graph is in the visible chapter but refers to an undisclosed actor.
    # Node, diff and structural issue must all exercise the same scope check.
    from backend.story_plot import PlotService
    graph = PlotService(store, notes).create(
        chapter_id=chapter["id"], session_id="s", operation_id="probe-plot",
        content={
            "nodes": [{"id": SECRET_NAME, "title": SECRET_NAME, "action": SECRET_BODY,
                       "actor_ids": [deng], "kind": "gap"}],
            "routes": [{"id": "plot_route", "title": "主线", "node_ids": [SECRET_NAME]}],
            "edges": [], "selected_route_id": "plot_route",
        },
    )
    ids = {
        "plot": graph["id"], "plot_node": SECRET_NAME,
        "shen": shen, "ahe": ahe, "deng": deng, "chapter": chapter["id"], "later": later["id"],
        "secret": secret["id"], "known": known["id"], "secret_rel": secret_rel, "thread": thread["id"],
        "open_rel": open_rel,
        "hidden_event": hidden_event, "hidden_node": hidden_node,
        "pov_rel": pov_rel, "private_rel": private_rel,
        "early": early["id"], "late": late["id"], "commit": commit["id"], "artifact": delivery,
        "audit": audit["id"], "memory": memory_secret, "memory_known": memory_known,
        "run": blocked_run["id"],
        "history_session": history_session["id"],
        "history_turn": completed_history["turn"]["id"],
        "knowledge_fingerprint": hashlib.sha256((notes / "章节" / "0002.md").read_bytes()).hexdigest(),
    }
    return store, notes, ids


def _memories(store, secret_fact, known_fact):
    """两条长期记忆都必须是 **active** 才进得了 `search`；工作记忆写在 vault 根下的 tmp 里。"""

    memory = AgentMemoryStore(store)

    def remember(content: str, title: str, record_id: str) -> str:
        proposed = memory.propose_long_term(
            kind="lesson",
            content=content,
            title=title,
            source_refs=[{"record_type": "fact", "record_id": record_id}],
        )
        activated = memory.activate_long_term(
            proposed["id"], expected_revision=int(proposed["revision"])
        )
        return str(activated["id"])

    blocked = remember(f"上一轮记下的：{SECRET_MOVED}", "关于灯座的一条记忆", secret_fact)
    known = remember("示例人物握着旧账本与一盏灯", "关于旧账本的一条记忆", known_fact)
    memory.replace_short_term(f"本轮工作记忆草稿：{SECRET_BODY}")
    return blocked, known


def _read_tools():
    registry = build_story_tool_registry()
    seen: dict[str, object] = {}
    for spec in registry.definitions():
        if spec.access == "read" and spec.model_visible:
            seen.setdefault(spec.name, spec)
    return seen


def _project_strings(store, notes, ids):
    """这座库里所有能认出来的字符串：记录 id、名字、标题、正文、路径、文件名，加六个标记。

    第五堆的量尺用这一份，不用"只扫被挡材料"的那一份（`_blocked_material_strings`）：
    2026-09-27 反向抽查 F1 实测到只扫被挡材料时，把 `list_directory`（报出 `人物.md` / `章节`
    这些**可读文件的名字**）塞进第五堆也不会红 —— 那正是"收容所"的走法。
    这一堆要说的是"这一格根本不端项目的东西"，那就得连可读材料都不许出现。
    """

    strings = {str(value) for value in ids.values()}
    for row in store.list_entities():
        strings |= {row["id"], row["name"], str(row.get("summary") or ""), *(row.get("aliases") or [])}
    for row in store.list_chapters():
        strings |= {row["id"], row["title"], row["note_path"]}
    for row in store.list_facts():
        strings |= {row["id"], str(row.get("object_value") or "")}
    for row in store.list_relationships():
        strings |= {row["id"]}
    for row in store.list_threads():
        strings |= {row["id"], row["title"], str(row.get("summary") or "")}
    for row in store.list_events():
        strings |= {row["id"], row["title"], str(row.get("summary") or "")}
    for row in store.search_story("灯", limit=200):
        strings |= {str(row.get("id") or "")}
    for path in Path(notes).rglob("*"):
        relative = Path(path).relative_to(notes)
        # `.git/**` 不进靶子集：那是片 24 这份夹具自己建仓库建出来的**版本控制管道**
        # （`config` / `description` / `HEAD` 这些名字不是作者写的材料，也不是任何一条记录）。
        # 这条窄化的代价写在这：以后若某个面把 `.git` 里的名字当工作区内容报出来，
        # 本表不再把它算作漏 —— 与 `list_directory` 那格"文件名不算材料"是同一条口径。
        if ".git" in relative.parts:
            continue
        strings |= {part for part in relative.parts} | {relative.as_posix()}
    strings |= set(MARKERS.values())
    # 项目本身的 id 每个回包都带，不算材料；短于 4 字的串会误命中 `.`、`null` 这类噪声
    return {item.strip() for item in map(str, strings) if item and len(item.strip()) >= 4 and item.strip() != "alpha"}


def _blocked_material_strings(store, notes, ids):
    """被挡那五条记录**自己写着**的字符串，加上六个标记 —— 第五堆的量尺。

    不用"本库任何字符串"：暂停面会把**这一趟绑定的那一章**的 id 原样回显（那是可读材料，
    且 id 来自快照而不是这一格读出来的），拿它当靶子会把好格子冤枉成漏。
    """

    strings = {
        ids["later"], ids["deng"], ids["secret"], ids["thread"], ids["secret_rel"],
        # 片 36：`pov-limited` / `private` 这两行也是「被挡材料自己写着的字符串」
        ids["pov_rel"], ids["private_rel"],
        *MARKERS.values(),
    }
    chapter = store.get_chapter(ids["later"])
    strings |= {chapter["title"], chapter["note_path"]}
    entity = store.get_entity(ids["deng"])
    strings |= {entity["name"], str(entity.get("summary") or ""), *(entity.get("aliases") or [])}
    fact = store.get_fact(ids["secret"])
    strings |= {str(fact.get("object_value") or "")}
    thread = store.get_thread(ids["thread"])
    strings |= {thread["title"], str(thread.get("summary") or "")}
    for path in Path(notes).rglob("*"):
        relative = Path(path).relative_to(notes)
        if any(part in strings for part in relative.parts):
            strings |= set(relative.parts) | {relative.as_posix()}
    return {str(item).strip() for item in strings if str(item or "").strip()}


def _invoke_named(store, notes, spec, tmp_path, **kwargs):
    """作者档直调一个面，参数由调用方给（绕开 `ARGS` 那张对准单一记录的表）。"""

    context = AgentToolContext(
        project_id="alpha", session_id="s", turn_id="t", run_id="r", attempt_id="a",
        store=store, notes_root=notes, workspace_root=notes, context_snapshot={"scope": "author"},
    )
    outcome = spec.handler(context, spec.args_model(**kwargs))
    if inspect.iscoroutine(outcome):
        outcome = asyncio.run(outcome)
    return outcome


def _invoke(store, notes, spec, ids, tmp_path, scope: str = "pov"):
    entry = ARGS.get(spec.name)
    if isinstance(entry, Mapping):
        # 多参数的格（暂停面）：值里凡是夹具 id 表的键名就换成真 id，其余原样传
        kwargs = {
            key: (ids[value] if isinstance(value, str) and value in ids else value)
            for key, value in entry.items()
        }
    elif entry:
        key, value = entry
        kwargs = {key: ids[value] if value in ids else value}
    else:
        kwargs = {}
    snapshot = {"scope": scope}
    if spec.name in PLOT_READS:
        snapshot.update(_plot_phase="edit", _plot_graph_id=ids["plot"], _plot_revision=1)
    if scope != "author":
        # POV 那一趟：本章视角人物 + 读者位置在第 1 幕（被挡的材料都标在第 9 幕）
        snapshot.update(
            {
                "chapter_id": ids["chapter"], "story_position_id": ids["early"],
                "viewer_entity_id": ids["shen"],
            }
        )
    session = "s"
    if spec.name in {"creative_workflow", "suggest_creation_step"}:
        session = ids["history_session"]
        snapshot.update(
            chapter_id=ids["later"], _intent_source="author", _intent_task="chat", _intent_policy_version=1,
            _creative_workflow_version=1, _workflow_context_version=1,
            _creation_request={"action": "lookup", "version": 0, "chapter_steps": 1,
                               "chapter_id": ids["later"], "instance": store.get_project()["onboarding_instance"]},
        )
    context = AgentToolContext(
        project_id="alpha", session_id=session, turn_id="t", run_id="r", attempt_id="a",
        store=store, notes_root=notes, workspace_root=notes,
        context_snapshot=snapshot,
    )
    try:
        outcome = spec.handler(context, spec.args_model(**kwargs))
        if inspect.iscoroutine(outcome):
            outcome = asyncio.run(outcome)
    except ToolDeferred as deferred:
        # 暂停面没有"回包"：真正交给运行时的是 `metadata`，所以这一格扫的就是它
        return dict(deferred.metadata)
    except StoryStateError as exc:
        # 只接受这两条作者专属工具的确切拒绝，校验错误、失效绑定等仍抛出。
        refusals = {"creative_workflow": "本轮不能调用该创作流程或动作。",
                    "suggest_creation_step": "当前范围没有可核对的创作建议，请先和作者确认。"}
        if scope == "author" or str(exc) != refusals.get(spec.name):
            raise
        return {"message": str(exc)}
    if scope != "author" and isinstance(outcome, Mapping):
        # 清单验证模型实际能收到的投影；作者审计数据不算模型消息。
        unavailable = scope_lookup_unavailable_for_model(context, spec.name, result=outcome)
        if unavailable is not None:
            outcome = unavailable
        outcome, _author_audit = withheld_for_model(outcome)
    return outcome


def _payload_text(node) -> str:
    """把回包里所有字符串叶子拼成一段文本，**不经过 json 转义**。

    为什么要走叶子而不是 `json.dumps`：git 打的八进制转义在 JSON 文本里是 `"\\\\347..."`（反斜杠成双），
    解不开就等于"这一格没问到" —— 2026-09-27 实测到 `_scan` 正是这样漏掉 `git_status` 的那条路径行的。
    """

    if isinstance(node, Mapping):
        return "\n".join(_payload_text(value) for value in node.values())
    if isinstance(node, (list, tuple)):
        return "\n".join(_payload_text(item) for item in node)
    if isinstance(node, str):
        return node
    return "" if node is None else str(node)


# 顶层这两个键是**这张表自己传进去的参数被原样回显**（`read_file` 的 `path`、`search_files` 的 `query`），
# 不是这一面"读出来"的东西 —— 传参数的人本来就知道它。只剥**顶层那一格**，嵌套里的 path 照扫。
# 为什么可以剥：这一堆要问的是"这一面会不会把视角外的材料带进来"，而不是"模型会不会重复我给它的话"。
# 为什么不剥 `chapter_id`：那正是 OPEN-019 待裁的那格（拿着 id 再问一次算不算披露），不替他定。
_ECHOED_ARG_KEYS = frozenset({"query", "path"})


def _scan(payload):
    """扫正文里的标记，但**不算回显的那格**：`{"query": "灯座"}` 是我传进去的词，不是故事材料。

    去掉那一格的办法是**整个键不扫**，不是把那个词从全文里抹掉 ——
    2026-09-27 我先写成 `blob.replace(query, "")`，于是"第9幕"三个字在**任何**标记内部的出现
    都被抹掉，`search_files` 的在册读数当场少一项（把尺子自己弄钝了，还读成"这一格变干净了"）。

    扫之前把 git 的八进制转义形式再解一份并进来：状态面/差分面打出来的中文路径是
    `"\\347\\253\\240\\350\\212\\202/0002.md"` 这种形状，不解开就"看着没量到"。
    """

    if isinstance(payload, Mapping) and _ECHOED_ARG_KEYS & payload.keys():
        payload = {key: value for key, value in payload.items() if key not in _ECHOED_ARG_KEYS}
    blob = _payload_text(payload)
    blob = f"{blob}\n{_git_unescaped(blob)}"
    return {label for label, marker in MARKERS.items() if marker in blob}


# 第二把量尺：记录身份。很多工具的回包里没有那些标记字符串（它只端 id/label），
# 但被挡的记录能整条回来 —— 只按正文标记量就会把这些格误写成"量不到"。
# 2026-09-26 实测到这一层：`search_story` 用 `血契` 在作者档把未披露那一章整条送回，
# 而按标记扫描什么都看不见 ⇒ 是"量得到但没量"，不是"量不到"。
_LEAVE_TRACE_KEYS = ("withheld", "coverage_gaps", "trace", "index", "budget")


def _blocked_ids(ids):
    return {ids["later"], ids["deng"], ids["secret"], ids["thread"], ids["secret_rel"],
            # 片 26：事件与它的故事线节点也进第二把尺子 —— 这两类以前压根没被量过
            ids["hidden_event"], ids["hidden_node"],
            # 片 36：两条新关系也进第二把尺子（`private` 那一格在**两档**都不许整条回来）
            ids["pov_rel"], ids["private_rel"]}


def _blocked_rows(node, blocked, path="$", protected=frozenset()):
    """回包里"把被挡的记录当成一条材料端出来"的格子。

    留痕不算，两种形状都要放过：`withheld` / `coverage_gaps` 里的身份、清单里带
    `omitted_code` 的那一行，以及单条 getter 挡下时那份**只留身份字段的 scrub 行**
    （它旁边就挂着 `withheld` 点名同一条）。这些属"说了它存在并给出理由"，
    是 OPEN-019 那句待裁，不是这条判据的对象。

    "旁边"就是**上一层**：`protected` 只从直接父格传下来，不再沿路往下传。
    片 27 之前它是一路传到底的，于是根上那份 `withheld` 点名过一次，整包的免检就成立了 ——
    `get_story_delivery` 的章目索引里躺着同一个 id，量具却读成"干净"（生产侧实测，DEV-20260927-019）。
    只有"这一行自己就是那条被挡记录的 scrub 行"这一种情形该被父格点名放过；
    新增的两类形状（列表元素、**字典的键**）都只按**本格自己**的点名放过。
    """

    hits: list[tuple[str, str]] = []
    if isinstance(node, Mapping):
        declared = node.get("withheld")
        named: set[str] = set()
        if isinstance(declared, list):
            named = {
                str(item.get("record_id") or "") for item in declared if isinstance(item, Mapping)
            } - {""}
        known = protected | named
        ident = str(node.get("id") or node.get("record_id") or "")
        # 有些回包不把自己的 id 当键，而是说"我这行活在哪一章里"（引用索引、审计行、清单行）
        # —— 那一章读不到，这行就读不到
        location = str(node.get("chapter_id") or "")
        source = str(node.get("source_id") or "")
        if not ident and ":" in source:
            ident = source.split(":", 1)[1]
        if ident in blocked and ident not in known and not str(node.get("omitted_code") or ""):
            hits.append((path, ident))
        if location in blocked and location not in known and not str(node.get("omitted_code") or ""):
            hits.append((path, location))
        # 2026-09-27 实测扩的第三类键：被挡记录的身份不止以 `id`/`chapter_id` 回来，
        # 也可以躺在**类型名拼出来的键**里（`list_story_diagnostics` 的一行写着 `relationship_id`）。
        # 生产侧片 15 已经认这一类键，量具此前不认 —— 于是那一格被记成了"量不到"。
        for type_name in SCOPE_RECORD_TYPES:
            if type_name == "chapter":
                continue  # 上面已按 location 量过
            subject = str(node.get(f"{type_name}_id") or "")
            if subject and subject in blocked and subject not in known:
                # 2026-11-27：`$.scope` 是**请求上下文回显**（viewer / position 是
                # 调用方自己传的），不是查询结果 —— 豁免它。
                # **不豁免 `$`**：顶层的 `entity_id` 在 `get_material_schema` /
                # `get_material_state_at_position` 里是查询结果（它们查的就是这个实体），
                # 豁免它会让反向对照判据变空。
                if path == "$.scope":
                    break
                hits.append((f"{path}.{type_name}_id", subject))
                break
        for key, value in node.items():
            if key in _LEAVE_TRACE_KEYS:
                continue
            own_only = named  # 父格点名不豁免这两类，见上面 docstring
            if str(key) in blocked and str(key) not in own_only:
                # 第五类形状：**被挡记录的 id 当键**，值挂的是它的修订号
                # （`manifest.revisions` = `{chapter_id: chapter_revision_id}`）。
                # 上一段"类型名拼出来的键"比的是键的**名字**，这里比的是键的**值本身** ——
                # 键在整包里是唯一一处"不写成值"的身份，逐格递归永远看不见它。
                hits.append((f"{path}{{{key}}}", str(key)))
            if isinstance(value, (list, tuple)) and any(
                isinstance(item, str) and item in blocked for item in value
            ):
                # 片 27 实测扩的第四类形状：**允许给出的那一行**里挂着一串 id
                # （`included_chapter_ids`、`manifest.chapters`、`participant_entity_ids`）。
                # 上面三条规则都只看"这一行自己是不是被挡记录"，所以一行字符串列表在尺子下是隐形的 ——
                # 而它端出去的正是被挡那条记录的身份。不补这一类，`GATED` 那一句"没整条回来"
                # 就只在"整条"这个形状上成立。
                hits += [
                    (f"{path}.{key}[{index}]", item)
                    for index, item in enumerate(value)
                    if isinstance(item, str) and item in blocked and item not in own_only
                ]
            hits += _blocked_rows(value, blocked, f"{path}.{key}", named)
    elif isinstance(node, (list, tuple)):
        for index, item in enumerate(node):
            hits += _blocked_rows(item, blocked, f"{path}[{index}]", protected)
    return hits


def _reached(store, notes, tools, ids, tmp_path, name):
    """作者档这一趟能量出什么：正文标记 + 整条被挡记录。两样都没有 = 这格真的问不到。"""

    payload = _invoke(store, notes, tools[name], ids, tmp_path, scope="author")
    return _scan(payload), _blocked_rows(payload, _blocked_ids(ids))


def test_every_read_tool_is_bucketed(tmp_path):
    """注册表里每个"模型可见的读工具"都必须落在五堆之一，且不能同时落在两堆。"""
    names = set(_read_tools())
    pinned = (
        set(GATED) | set(IDENTITY_LABEL_OPEN) | set(TEXT_LEAK_OPEN)
        | set(NO_BLOCKED_MATERIAL_MEASURED) | set(INCONCLUSIVE) | set(CONTROL_FLOW)
    )
    groups = {
        "GATED": set(GATED),
        "IDENTITY": set(IDENTITY_LABEL_OPEN),
        "TEXT_LEAK": set(TEXT_LEAK_OPEN),
        "NO_MATERIAL": set(NO_BLOCKED_MATERIAL_MEASURED),
        "INCONCLUSIVE": set(INCONCLUSIVE),
        "CONTROL_FLOW": set(CONTROL_FLOW),
    }
    assert CONTROL_FLOW <= names, f"控制流工具已不在注册表：{sorted(CONTROL_FLOW - names)}"
    overlap = {
        f"{a}∩{b}"
        for a, left in groups.items()
        for b, right in groups.items()
        if a < b and (left & right)
    }
    assert not overlap, f"同一工具被钉进两堆：{sorted(overlap)}"
    if names != pinned:
        missing = sorted(names - pinned)
        stale = sorted(pinned - names)
        measured = {}
        store, notes, ids = _vault(tmp_path)
        for spec in _read_tools().values():
            if spec.name not in missing:
                continue
            try:
                measured[spec.name] = sorted(_scan(_invoke(store, notes, spec, ids, tmp_path)))
            except Exception as exc:  # noqa: BLE001 - 量不动也要如实报出来
                measured[spec.name] = [f"error:{type(exc).__name__}"]
        raise AssertionError(
            f"未入册={missing} 已不在册={stale}\n实测读数（按此把钉子补齐）：\n"
            + json.dumps(measured, ensure_ascii=False, indent=2)
        )


def test_the_probe_reaches_the_blocked_material(tmp_path):
    """反向对照（这张表最要紧的一条）：同一句查询在**作者档**必须真问得出被挡的材料。

    两把尺子合起来看：正文标记，或整条被挡的记录。少了这一半，`GATED` 那些"POV 读不到"
    就可能是"没问到"。本轮第一次量就是这样：`search_files` 传的词根本不命中那一份稿子，
    看着像挡住了，其实是空读数。
    """
    store, notes, ids = _vault(tmp_path)
    tools = _read_tools()
    for name in sorted(set(GATED) | set(IDENTITY_LABEL_OPEN) | set(TEXT_LEAK_OPEN)):
        markers, rows = _reached(store, notes, tools, ids, tmp_path, name)
        assert markers or rows, f"{name} 在作者档也问不出被挡材料：这条判据是空的，不许算通过"
        if name in {"read_plot_graph", "read_plot_node", "creative_workflow"}:
            # 读单节点时请求已携带节点 ID。回显这一参数不足以证明读到了剧情。
            assert "未披露章的正文" in markers, f"{name} 在作者档没有读到被挡文本"
        if name in {"get_plot_changes", "validate_plot_graph"}:
            assert "未登场人物的名字" in markers, f"{name} 没有命中被挡节点的变更或问题"


# 作者档在**这一格**的应然读数：`pov-limited` 那行的自由文本照带（名单管的是"给哪个视角"，
# 不是"瞒着作者" —— DEC-009 把 OPEN-032 裁成这一读法）。多出来＝过度拦截，少了＝口径变了。
POV_LIMITED_IN_AUTHOR_TIER = frozenset(
    {
        "diff_story_commit",
        "list_story_audits",
        "list_story_relationships",
        # 2026-11-27：`query_story_state` 是同一读法 —— 作者档照带 `pov-limited`
        # 那行的自由文本（名单管的是「给哪个视角」，不是「瞒着作者」，DEC-009）。
        "query_story_state",
    }
)


def test_a_private_record_never_enters_model_input_in_either_tier(tmp_path):
    """片 37 换成的正面断言：`private` 那一行的正文在**两档**都不许进模型输入（DEC-007 后半句）。

    这条判据在片 36 是一张"现状漏点表"（作者档四面带出 `private` 正文）。DEV-040 下一步①
    写的是"改完把这条判据换成两档都不许带的正面断言" —— 换的是判据，**名字沿用**：
    `docs/DEVELOPMENT.md#DEV-20260927-040` 里那句引用要还能落到活符号上（锚点门会盯这件事）。

    三条一起量，缺一会读成别的东西：
    ① 44 个面（外加对准 `private` 那一行直调的 `get_story_relationship`）在两档都问不出那段正文；
    ② `pov-limited` 那行的正文在作者档**照带**，且就是在册那三个面 ——
       把这条钉成集合相等，是为了让"顺手把作者档也变成 POV 档"这种修法当场红；
    ③ 反证：作者档对**别的**被挡材料（POV 因缺认知挡下的那条事实）照旧读得到。
    """

    store, notes, ids = _vault(tmp_path)
    tools = _read_tools()
    private_marker = "private 那行的自由文本"
    pov_marker = "pov-limited 那行的自由文本"
    leaked_private = []
    leaked_pov = []
    for name in sorted(tools):
        spec = tools[name]
        payloads = []
        for tier in ("author", "pov"):
            try:
                payloads.append(_invoke(store, notes, spec, ids, tmp_path, scope=tier))
            except SkillError:
                # 与 `test_pinned_gated_tools…` 同一句口径：拒答就是"这一趟没带材料"。
                # 两档各问一遍以后这一支更容易碰到（`view_skill` 在 POV 档就是拒答）。
                continue
            except (ToolArgsInvalid, ToolRejected, StoryEngineQueryError, RuntimeError):
                # 2026-11-27：这些是「量不动」（`INCONCLUSIVE` 里已记名），
                # 不是「带出了材料」：
                # * `artifact.read` 需要 `operation_journal`，夹具没有；
                # * `web_search` / `web_fetch` 在离线夹具里按设计拒绝。
                # * `get_goal` 需要应用 runtime 的会话目标存储，夹具没有配置。
                # 这条判据遍历**所有**工具，所以必须容忍它们。
                continue
        if name == "get_story_relationship":
            payloads.append(_invoke_named(store, notes, spec, tmp_path, id=ids["private_rel"]))
        markers: set[str] = set()
        for payload in payloads:
            markers |= _scan(payload)
        if private_marker in markers:
            leaked_private.append(name)
        if pov_marker in markers:
            leaked_pov.append(name)
    assert not leaked_private, (
        f"`private` 的正文仍进模型输入：{sorted(leaked_private)}；"
        "这一族是 DEC-007 的硬约束（含作者档模型），见 `#DEV-20260927-040` 下一步①"
    )
    assert set(leaked_pov) == POV_LIMITED_IN_AUTHOR_TIER, (
        f"作者档带 `pov-limited` 正文的面名对不上：实测={sorted(set(leaked_pov))} "
        f"在册={sorted(POV_LIMITED_IN_AUTHOR_TIER)}；变少＝作者档被当成了 POV 档（越权拦截），"
        "变多＝这一格的读法变了，两种都要回 DEC-009 改口"
    )
    # ③ 反证：`ids["secret"]` 那条事实在夹具里已被改过一轮，POV 档两把尺子都问不到它，
    #    作者档必须照样读得到改后的正文（否则①可以靠"把作者档改成 POV 档"骗过去）
    fact_markers = _scan(_invoke_named(store, notes, tools["get_story_fact"], tmp_path, id=ids["secret"]))
    assert "改后的秘密正文" in fact_markers, (
        "作者档连 POV 那几格挡下的普通材料也不带了 —— 这不是 DEC-007 要的那道门，是把作者档改成了 POV 档"
    )


def test_pinned_gated_tools_reveal_neither_text_nor_blocked_rows(tmp_path):
    """`GATED` 那一堆按两把尺子同时量：正文标记不许回，被挡的记录也不许当成一条材料回。"""

    store, notes, ids = _vault(tmp_path)
    tools = _read_tools()
    blocked = _blocked_ids(ids)
    for name in sorted(GATED):
        try:
            payload = _invoke(store, notes, tools[name], ids, tmp_path)
        except StoryEngineQueryError as exc:
            # 2026-11-27：`query_story_state` 在 POV 档按设计 `scope_denied` ——
            # 那是**闸门有牙**，不是「端出了材料」。拒答就是这一面没带材料。
            assert "scope_denied" in str(exc), f"{name} 的拒答理由不是 scope_denied：{exc}"
            payload = {}
        except SkillError:
            # 2026-09-27 DEC-005/④ 之后技能这一面在 POV 档把「被挡」与「不存在」回成同一个拒答。
            # 拒答就是「这一面没带材料」；它不会顺手放过回归 —— 哪天不拒了，正文标记会重新出现在
            # payload 里，上面那两把尺子当场红。
            payload = {}
        except ToolRejected as exc:
            # 章节连续性结算在 POV/绑定章不匹配时直接拒绝（`settlement_scope_mismatch` /
            # `settlement_scope_withheld`），同样属于闸门拒答。
            if name in PLOT_READS:
                assert str(exc).startswith("plot_not_found:"), f"{name} 的拒答理由不是范围拒绝：{exc}"
                # 拒答本身也不能泄露被挡节点或人物的标识。
                assert ids["deng"] not in str(exc)
                payload = {"message": str(exc)}
            else:
                allowed = ("settlement_scope_mismatch", "settlement_scope_withheld")
                assert any(code in str(exc) for code in allowed), f"{name} 的拒答理由不是范围拒绝：{exc}"
                payload = {}
        markers = _scan(payload)
        rows = _blocked_rows(payload, blocked)
        if name in {"get_current_context", "preview_story_context"}:
            assert SECRET_EVENT not in str(payload.get("model_input") or ""), payload.get("model_input")
            assert f"event:{ids['hidden_event']}" not in json.dumps(payload, ensure_ascii=False)
        assert not markers and not rows, f"{name} 端出了被挡的材料：标记={sorted(markers)} 整条={rows[:3]}"


def test_pinned_open_findings_still_leak_the_identity_label(tmp_path):
    """历史身份格由 DEC-003 网关投影收口；若新格仍被登记为身份泄漏，本复核必须回到清单。"""
    assert not IDENTITY_LABEL_OPEN


def test_pinned_text_leak_cells_are_exactly_the_measured_prose(tmp_path):
    """历史正文漏项应已由模型投影收口；记忆范围闸仍用可见项/聚合/缺口三头对照。"""
    store, notes, ids = _vault(tmp_path)
    assert not TEXT_LEAK_OPEN
    tools = _read_tools()
    memory = _invoke(store, notes, tools["search_agent_memory"], ids, tmp_path)
    assert [str(row["id"]) for row in memory["long_term"]] != [], "引被挡事实那条记忆必须被裁掉"
    assert all(
        str(row["id"]) != ids["memory"] for row in memory["long_term"]
    ), "有可判引用的那条长期记忆必须挡住（这一半是有闸的）"
    assert memory["withheld"]["scope_limited"] is True
    assert "count" not in memory["withheld"]
    assert memory["scope"]["unjudged_prose"] >= 1, (
        "工作记忆那份自由文本必须被记成判不动 —— 不记就等于让空的 withheld 冒充已核过"
    )


def test_inconclusive_cells_are_really_unreachable(tmp_path):
    """未证那一堆不许当收容所：作者档若真能问出被挡材料（标记或整条记录），这格就必须重测。"""

    store, notes, ids = _vault(tmp_path)
    tools = _read_tools()
    for name, reason in sorted(INCONCLUSIVE.items()):
        assert str(reason).strip(), f"{name} 进了未证堆却没写原因"
        assert name in tools, f"{name} 已不是模型可见的读工具，钉子该删"
    reachable = {}
    for name in sorted(INCONCLUSIVE):
        if name not in tools:
            continue
        try:
            markers, rows = _reached(store, notes, tools, ids, tmp_path, name)
        except Exception:  # noqa: BLE001 - 问不动就是本轮的未证原因，照实在册
            continue
        if markers or rows:
            reachable[name] = {"标记": sorted(markers), "整条记录": rows[:3]}
    assert not reachable, (
        "这些格作者档问得出被挡材料，不能留在未证堆：\n"
        + json.dumps(reachable, ensure_ascii=False, indent=2)
    )


def test_measured_not_project_material_cells_stay_clean(tmp_path):
    """第五堆要**每次都重量**：这两档回包里就是扫不出任何被挡材料的字符串。

    这一堆说"问出来了，答案是不带材料"，所以它比未证堆要一条真判据：
    哪天某一格开始回库里的东西（例如运行环境那一格顺手回了工作区路径），这条就红，
    那一格就得回到 GATED / 漏 那两堆里去重钉 —— 不许留在"与库无关"里混。
    """
    store, notes, ids = _vault(tmp_path)
    tools = _read_tools()
    needles = _project_strings(store, notes, ids)
    assert len(needles) > 20, f"夹具只造出 {len(needles)} 个可扫字符串，这条判据接近恒真"
    for name in sorted(NO_BLOCKED_MATERIAL_MEASURED):
        assert name in tools, f"{name} 已不是模型可见的读工具，钉子该删"
        for arm in ("pov", "author"):
            payload = _invoke(store, notes, tools[name], ids, tmp_path, scope=arm)
            blob = json.dumps(payload, ensure_ascii=False, default=str)
            assert blob.strip() not in {"{}", ""}, f"{name} 的 {arm} 档回包是空的：空读数不算『与库无关』"
            hits = sorted(needle for needle in needles if needle in blob)
            assert not hits, (
                f"{name} 的 {arm} 档回包带出了被挡材料 {hits[:3]}："
                "这一格不再属于『端的不是故事材料』，要回表里重钉"
            )


if __name__ == "__main__":  # pragma: no cover - 手工取数用
    raise SystemExit("用 pytest -k bucketed 跑，失败信息里带实测读数")


def test_every_read_tool_has_a_probe_argument():
    """每个读工具都必须在 `ARGS` 里有探针参数 —— 否则量不动它。

    2026-11-27：13 个工具（`web_search` / `web_fetch` / `read_document` /
    `calculate` / `artifact.read` / `query_story_state` / `trace_story_evidence` /
    `analyze_story_change` / `validate_story_changeset` / `get_story_time_model` /
    `get_material_extension_properties` / `get_material_state_at_position` /
    `inspect_attached_skill_archive`）不在 `ARGS` 里，于是 `_invoke` 传空参数，
    全部 `ValidationError` —— 测试报「未入册」，看起来像工具丢了，其实是**探针表过期**。

    这条判据把「量不动」和「工具不在」分开：前者在这里红，后者在
    `test_every_read_tool_is_bucketed` 红。
    """

    # 零参数工具不需要探针参数 —— `_invoke` 传 `{}` 就是对的。
    needs_args = {
        name: spec
        for name, spec in _read_tools().items()
        if spec.args_model.model_fields
    }
    missing = sorted(set(needs_args) - set(ARGS))
    assert not missing, (
        f"这些读工具没有探针参数，量不动它们：{missing}\n"
        "在 `ARGS` 里补一条（单参数用元组，多参数用 dict）。"
    )
