# 剧情图参数和示例

## 单线剧情先交场景

调用 `stage_plot_graph`。一次只提交本批新增的 `scenes`。下列 ID、姓名和版本只作示范，实际调用取自当前任务、可见资料和上一批回执。

首批可带 `chapter_id`。若作者已选定未采用的本章蓝图提案，首批还需传回它的 `blueprint_draft_id`。

```json
{
  "chapter_id": "chapter_example",
  "scenes": [
    {"title": "退掉船票", "actors": ["小禾"], "goal": "找到母亲", "action": "小禾想留下找母亲，赶在开船前退了票。", "outcome": "退票簿上留下了小禾的签名。"},
    {"title": "城门落锁", "action": "追兵在退票簿上认出小禾的名字，赶去封了城门。", "outcome": "小禾被困在城里。", "reason": "签名让追兵知道小禾还在城里。"}
  ]
}
```

核对回执中的 `graph_id`、`revision`、`scene_count`。若当前路线已有两场，下一批从第三场开始。回执里的 `revision` 填进 `expected_revision`。后续不要传章名、章节 ID、蓝图 ID 或已保存的场景。

```json
{
  "graph_id": "plot_example",
  "expected_revision": 1,
  "scenes": [
    {"title": "母亲的笔迹", "action": "小禾挨家打听住客，在客栈的登记簿上认出母亲的笔迹。", "outcome": "小禾查到了母亲的房号。", "link": "echo", "from_scene": 1, "reason": "追兵靠签名找小禾，小禾也靠签名找母亲。"}
  ]
}
```

每批 1 至 4 个对象。程序分配节点、路线及连线 ID，保留已保存的场景。

| 场景字段 | 填写方法 |
| --- | --- |
| `title` | 必填，简短场景标题 |
| `action` | 用一两句短句告诉作者，谁因为什么做了什么选择 |
| `outcome` | 用一个能单独读懂的短句说清局面怎么变了，尽量在 20 字内，不重复行动 |
| `goal`、`obstacle`、`location`、`time_anchor`、`emotion`、`knowledge_delta`、`subtext`、`notes` | 可选文字，按剧情需要补充 |
| `actors`、`thread` | 可选，分别为准确姓名数组、线索标题。先用 `search_story_context` 核对。不要猜 ID、用近似名或将路人绑定到现有人物 |
| `source_beat_id` | 可选，只填已从本章蓝图核实的节拍 ID |
| `reason` | 可选，写明前一场如何引出本场。第一场没有前场，不填。省略时只追加顺序 |
| `link` | 有 `reason` 时可填。默认因果 `cause`，另有呼应 `echo`、对照 `contrast` |
| `from_scene` | 有 `reason` 时可填。指向选用路线上已经出现的场景，按整条路线从 1 计数，包含之前批次。省略时从紧邻前场连入 |

## 分支与修改建议用完整对象

多路线或复杂连线可用 `stage_plot_graph` 的 `content` 提交整图。局部建议用 `propose_plot_patch` 并传 `graph_id`、`expected_revision`、`reason` 和完整 `content`。重读当前版本，保留原 ID、锁、目标外的顺序与连线。下例展示首次提交的完整格式。

```json
{
  "chapter_id": "chapter_example",
  "content": {
    "nodes": [
      {"id": "n1", "title": "退掉船票", "action": "小禾想留下找母亲，赶在开船前退了票。", "outcome": "退票簿上留下了小禾的签名。"},
      {"id": "n2", "title": "城门落锁", "action": "追兵在退票簿上认出小禾的名字，赶去封了城门。", "outcome": "小禾被困在城里。"},
      {"id": "n3", "title": "船夫报信", "action": "船夫看到小禾的退票记录，追出来告诉她，母亲就在刚刚离岸的船上。", "outcome": "小禾错过了和母亲同船的机会。"}
    ],
    "edges": [
      {"id": "e1", "from": "n1", "to": "n2", "kind": "cause", "reason": "签名让追兵知道小禾还在城里。", "route_id": "r1"},
      {"id": "e2", "from": "n1", "to": "n3", "kind": "cause", "reason": "船夫发现小禾临时退了票，怕她和母亲错过。", "route_id": "r2"}
    ],
    "routes": [
      {"id": "r1", "title": "被困城中", "node_ids": ["n1", "n2"]},
      {"id": "r2", "title": "母女错过", "node_ids": ["n1", "n3"]}
    ],
    "selected_route_id": "r1"
  }
}
```

- `content` 是对象，只含上面四项。不要序列化成字符串、添加 `schema_version` 或同时传 `scenes`。
- `nodes` 最多 64 个。每个节点须有唯一 `id` 和 `title`。可补场景文字字段，人物 `actor_ids`、线索 `thread_id` 和节拍 `source_beat_id` 必须来自可见资料。姓名、线索标题和连线描述属于增量写法。新节点不传锁、作者标记、坐标或权限。
- `edges` 最多 160 条。六个字段均必填。两端属于同一路线且不同，`kind` 只用 `cause`、`echo` 或 `contrast`。
- `routes` 最多 8 条。只传 `id`、`title`、`node_ids`。顺序由节点 ID 数组决定。备注放在相关节点的 `notes`。选用路线 ID 必须存在。
- 图内容最多 192 KiB。被拒时按返回的字段位置更正，先区分格式、引用和大小错误。版本冲突时重读和比较。结果未知时核对保存状态，不盲目补发。只有有效回执才能证明该批已保存。
