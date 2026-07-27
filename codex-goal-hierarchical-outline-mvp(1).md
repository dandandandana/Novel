---
name: codex-goal-hierarchical-outline-mvp
description: 在 D:\Novel 现有小说 RAG 工程中，以最小改动实现 series / volume / chapter / scene 四级 Outline 的导入、索引、检索与解析闭环。
mode: goal
workspace: D:\Novel
---

# Goal：分层 Outline 入库与解析 MVP

你现在位于 Windows 工作区：

```text
D:\Novel
```

直接检查、修改并测试现有仓库。不要只输出设计建议，不要在聊天中模拟实现，不要另建一套架构。

本次只实现：

```text
分层 Outline 入库与解析 MVP
```

支持四级持久化大纲：

```text
series → volume → chapter → scene
```

并能够按当前写作坐标检索 Outline Stack，最终编译为唯一的：

```text
resolved_outline_contract
```

---

# 1. 开始前必须遵守的硬约束

## 1.1 工作区边界

所有读取、临时文件和持久化写入必须位于：

```text
D:\Novel
```

禁止：

- 写入 `D:\Novel` 之外的任何位置。
- 使用用户目录、系统临时目录或仓库外缓存保存中间产物。
- 修改其他磁盘或父目录。
- 调用外部 API。
- 将工程文件复制到另一套新项目后实现。

路径判断必须使用规范化后的绝对路径，并正确处理 Windows 路径大小写与符号链接/联接点风险。

任何目标路径在写入前都必须验证：

```text
resolved_target is within resolved D:\Novel
```

校验失败时立即停止，不得尝试降级写入。

## 1.2 本次范围

本次只做 Outline MVP。

不得顺手实现：

- 小说正文生成。
- Generator 模块扩建。
- Audit 模块扩建。
- Judgment 逻辑重写。
- Ruler 逻辑重写。
- 伏笔与知情台账。
- approved-samples。
- feedback 自动晋升。
- 通用章节正式回写。
- 前端或 Web UI。
- 新数据库体系。
- 新测试框架。
- 角色状态自动更新。
- 世界状态自动更新。
- History 正文导入重构。

## 1.3 禁止修改的数据

无论正常执行、失败回滚还是 dry-run，都不得写入：

```text
novel-rag/stories/<story_id>/character-state/
novel-rag/stories/<story_id>/world-state/
novel-rag/stories/<story_id>/history/
```

本次上传的总体大纲与章节细纲只是**输入格式样例和测试夹具依据**，不得自动当作当前正式大纲写入生产故事库。

## 1.4 架构复用

必须复用现有实现：

```text
D:\Novel\novel_rag\
D:\Novel\novel-rag\
D:\Novel\scripts\
D:\Novel\tests\
```

优先扩展现有：

```text
novel_rag/cli.py
novel_rag/config.py
novel_rag/documents.py
novel_rag/index.py
novel_rag/layout.py
novel_rag/scaffold.py
novel_rag/service.py
novel_rag/chunking.py
```

不得在未阅读真实代码前假设：

- CLI 使用 argparse、Typer 或 Click 中的哪一种。
- 当前数据库表结构。
- 文档加载函数签名。
- 索引重建方式。
- 元数据的实际存储形式。
- 现有错误类型。
- 当前测试命令。
- 当前 Python 启动入口。

先读取真实实现，再用最小改动接入。

---

# 2. 先执行仓库勘察

开始编码前，依次读取：

```text
D:\Novel\AGENTS.md                         # 若存在
D:\Novel\novel-rag\ARCHITECTURE.md
D:\Novel\novel-rag\WORKFLOW.md
D:\Novel\skills\workflow.md
D:\Novel\skills\add_rag.md
D:\Novel\skills\update.md

D:\Novel\novel_rag\cli.py
D:\Novel\novel_rag\config.py
D:\Novel\novel_rag\documents.py
D:\Novel\novel_rag\index.py
D:\Novel\novel_rag\layout.py
D:\Novel\novel_rag\scaffold.py
D:\Novel\novel_rag\service.py
D:\Novel\novel_rag\chunking.py

D:\Novel\novel-rag\registry\layout.yaml
D:\Novel\novel-rag\registry\stories.yaml
D:\Novel\novel-rag\shared\registry\module-defaults.yaml
D:\Novel\novel-rag\shared\registry\version-map.yaml
D:\Novel\novel-rag\shared\templates\chapter-outline.yaml
D:\Novel\novel-rag\stories\overturned-world-fujimaru\retrieval-tests.yaml

D:\Novel\scripts\run_retrieval_tests.py
D:\Novel\scripts\verify_multi_story_isolation.py

D:\Novel\tests\test_chunking.py
D:\Novel\tests\test_index.py
D:\Novel\tests\test_scaffold.py
D:\Novel\tests\test_validation.py
```

勘察后先在内部形成以下事实表，不要停下来向用户重复询问：

```yaml
baseline:
  cli_entry:
  cli_framework:
  document_loader:
  metadata_validation:
  index_backend:
  index_schema:
  story_db_resolution:
  shared_db_resolution:
  scaffold_behavior:
  retrieval_test_format:
  unit_test_command:
  existing_outline_template_behavior:
  existing_versioning_behavior:
```

如果仓库真实结构与本 Goal 的示例名称不同，以仓库真实结构为准，但必须满足本 Goal 的能力与验收条件。

先运行现有测试，记录基线：

```text
现有单元测试
现有 retrieval tests
现有多作品隔离测试
```

若基线已有失败：

1. 记录失败。
2. 判断是否与本任务无关。
3. 不得为了让测试变绿而修改无关业务。
4. 本任务新增测试仍必须独立通过。
5. 最终报告中明确区分“基线既有失败”和“本次引入失败”。

---

# 3. 核心概念与边界

## 3.1 持久化 Outline

以下四级内容属于正式 RAG 文档：

```text
series
volume
chapter
scene
```

职责分别是：

### series

保存全书或主世界线级别的远程约束，例如：

- 故事核心方向。
- 大型篇章顺序。
- 最终结局。
- 长期人物终点。
- 全局必须发生事件。
- 全局禁止结果。
- 长期禁止提前揭露的信息。

### volume

保存某一卷的阶段方向，例如：

- 本卷开场状态。
- 本卷阶段目标。
- 本卷关键节点。
- 本卷人物阶段变化。
- 本卷结尾状态。
- 向下一卷交接的内容。

用户的卷纲写法通常与章节细纲相似：

```text
卷标题：
1. 某节点发生什么。
2. 某节点发生什么。
3. 某节点发生什么。
```

### chapter

保存当前章节必须完成的内容，例如：

- 章节开场状态。
- 有顺序的剧情节点。
- 必须出现的事件或信息。
- 明确要求保留的对白含义。
- 章节结果。
- 章节结束状态。
- 后续钩子。

### scene

保存作者已经明确决定的单场景计划，例如：

- POV。
- 时间与地点。
- 参与人物。
- 进入状态。
- 场景目标与冲突。
- 本场信息增量。
- 必须发生的动作或交流。
- 退出条件。
- 结尾状态或意象。

## 3.2 Runtime 产物

以下内容不是持久化 Outline，默认不得进入正式索引：

```text
generation_plan
S/A/B/C 分级
节点临时篇幅预算
临时情绪曲线
低修辞骨架稿
渲染稿
audit report
revision plan
resolved_outline_contract
```

`resolved_outline_contract` 是当前任务根据 Outline Stack 编译出的运行时合同。

它可以：

- 输出到 stdout。
- 在用户显式指定输出路径时写入当前故事的 runtime 目录。
- 被后续 Ruler/Judgment 读取。

它不得：

- 伪装成 `document_type: outline`。
- 写入 `outline/`。
- 进入默认正式 RAG。
- 覆盖任何 series / volume / chapter / scene 文档。
- 被当作 `generation_plan`。

---

# 4. 目录与命名

在不破坏现有布局规范的前提下，为每部作品支持：

```text
novel-rag/stories/<story_id>/outline/
├── series/
├── volumes/
├── chapters/
└── scenes/
```

推荐规范路径：

```text
outline/series/<outline_id>.yaml
outline/volumes/volume-<VV>.yaml
outline/chapters/volume-<VV>/chapter-<CCC>.yaml
outline/scenes/volume-<VV>/chapter-<CCC>/scene-<SSS>.yaml
```

例如：

```text
outline/series/main.yaml
outline/volumes/volume-04.yaml
outline/chapters/volume-04/chapter-018.yaml
outline/scenes/volume-04/chapter-018/scene-002.yaml
```

要求：

- 数字补零风格应与现有 History 路径一致。
- 如果现有 layout 模块已有统一路径生成器，必须扩展它，禁止在 CLI、service、tests 中重复拼路径。
- `scaffold` 应能创建四级空目录。
- 不得创建根级 `novel-rag/outline/`。
- 每部作品只能写入自己的 `stories/<story_id>/outline/`。
- 查询某作品时不得打开其他作品的数据库。

---

# 5. 四级 Outline 统一元数据

建立统一 Outline 元数据模型。字段名称尽量遵循现有 `documents.py` 和模板风格。

至少支持：

```yaml
metadata:
  story_id: overturned-world-fujimaru
  timeline_id: main
  document_type: outline
  outline_level: series | volume | chapter | scene

  outline_id:
  title:
  arc:

  volume:
  chapter:
  scene:

  version:
  status: active | draft | deprecated | archived
  supersedes:

  source_file:
  source_span:
  source_hash:

  created_at:
  updated_at:
```

坐标规则：

```text
series:
  volume/chapter/scene 必须为空或不存在

volume:
  volume 必填
  chapter/scene 必须为空或不存在

chapter:
  volume、chapter 必填
  scene 必须为空或不存在

scene:
  volume、chapter、scene 必填
```

通用规则：

- `story_id` 必须存在于当前注册表。
- `timeline_id` 必须属于当前作品。
- `document_type` 必须为 `outline`。
- `outline_level` 必须为四个允许值之一。
- 正式检索默认只读取 `active` 或当前架构规定的正式状态。
- `deprecated`、`archived`、`draft` 默认不得进入 Outline Stack。
- 不允许同一作品、世界线、层级、坐标出现多个无法判定优先级的 active 文档。
- 元数据缺失时，CLI 参数可以补齐。
- 元数据与 CLI 显式参数冲突时必须报错，不能静默选一边。
- 不允许仅凭正文内容猜测 `story_id` 或 `timeline_id`。

---

# 6. 统一持久化内容结构

四级 Outline 使用同一顶层结构，允许不同层级只填写适用字段：

```yaml
outline:
  summary:
  opening_state:

  goals:
    -

  must_happen:
    -

  should_happen:
    -

  may_happen:
    -

  must_not_happen:
    -

  required_events:
    -

  required_order:
    -

  required_dialogue:
    -

  required_images:
    -

  required_reveals:
    -

  forbidden_reveals:
    -

  character_changes:
    -

  relationship_changes:
    -

  required_result:
  ending_state:

  future_hooks:
    -

  nodes:
    - node_id:
      order:
      title:
      content:
      constraint_kind:
      required_result:
      tags:
        -
      source_span:

  overrides:
    -
```

每一个结构化约束或节点应具有稳定标识。可使用：

```text
显式 node_id
```

没有显式 ID 时，可根据以下内容生成稳定 ID：

```text
document stable key
+ field name
+ normalized content
+ node order
```

稳定 ID 必须满足：

- 相同文档重复导入时不变化。
- 换行和无意义空白变化不应导致全量 ID 漂移。
- 不能只使用列表下标作为永久 ID。
- 不能依赖 Python 进程随机 hash。

允许在持久化文档中保存原始文本：

```yaml
source:
  raw_text:
```

但索引与解析不得只依赖 raw_text。

---

# 7. 输入格式与解析策略

必须同时支持：

```text
.yaml / .yml
.md
.txt
```

## 7.1 结构化 YAML

YAML 可以直接表达完整 metadata 与 outline。

允许单文件多文档：

```yaml
---
metadata:
  outline_level: series
...
---
metadata:
  outline_level: volume
...
```

每个 YAML document 独立校验、独立导入。

## 7.2 Markdown / TXT 单层文件

允许用户继续使用自然语言大纲，不要求用户以后手写完整 YAML。

CLI 必须接受显式坐标参数，例如等价能力：

```text
--story-id
--timeline-id
--level
--volume
--chapter
--scene
--title
--outline-id
```

具体 CLI 语法应服从现有 CLI 框架。

解析自然语言时遵循：

### 总体大纲样式

```text
一句总体说明

大纲：
全局背景或主冲突

开幕：
开幕阶段发生什么

特异点F：
该大型篇章发生什么

伦敦篇：
该大型篇章发生什么

第一特异点：
该大型篇章发生什么

个人结局：
藤丸立香：……
言峰士郎：……
```

对于 `series`：

- 文件开头未归属标题的自然段可进入 `summary`。
- `大纲：` 后的内容可进入全局 summary 或主冲突节点。
- 一级中文标题形成有序大型节点。
- 标题下连续段落保持为该节点的 content。
- `个人结局：` 等结局段落必须保留为节点或 ending-state 类内容。
- 不得自动把普通描述升级成 `must_happen`、`must_not_happen` 或 `forbidden_reveals`。
- 没有显式标记时，默认作为普通 `nodes` 或 `should_happen`，不得擅自强化约束。

### 卷纲、章节细纲样式

```text
战后修正期：
1. 立香等人回到迦勒底并报告情况。
2. 奥尔加玛丽总结第一次交手。
3. 众人研究未来文明遗物。
4. 收到卡莲的信。
```

对于 `volume` 或 `chapter`：

- 顶部标题作为 title。
- 连续编号项解析为有序 `nodes`。
- 编号顺序进入 `order`。
- 每一整条内容保持完整，不得因逗号、冒号或括号拆成大量伪节点。
- 括号内补充属于该节点 content，不应丢弃。
- 编号中包含的关系变化、揭示或结局内容只按原文保存。
- 除非用户使用显式标签，不得自动判定其属于 hard constraint。

### 场景细纲样式

允许自然语言编号节点，也允许半结构化标题：

```text
场景二：
POV：藤丸立香
地点：迦勒底管制室
参与者：立香、士郎、奥尔加玛丽

1. 立香报告情况。
2. 奥尔加玛丽给出判断。
3. 士郎发现卡莲的信。
退出条件：众人决定休整。
```

解析器应识别明确字段；无法确认的内容保留在 nodes/raw_text，不得猜测。

## 7.3 单文件多层 Markdown / TXT

一个源文件可以包含多个层级，但必须具有明确边界，禁止靠模型猜测。

支持一种清晰的块标记格式；推荐：

```text
:::outline
level: series
outline_id: main
title: 全书总纲
:::
正文……
:::end-outline

:::outline
level: volume
volume: 4
title: 第四卷卷纲
:::
正文……
:::end-outline

:::outline
level: chapter
volume: 4
chapter: 18
title: 战后修正期
:::
正文……
:::end-outline
```

也可根据现有解析器风格采用等价的 front matter，但必须满足：

- 每块明确声明 level。
- 每块独立声明或继承文件级 story/timeline。
- 坐标完整。
- 块间解析失败不会把内容串到相邻文档。
- 任一块失败时，默认整个导入事务不落盘。
- 提供显式的部分导入选项之前，不得默认部分成功。

## 7.4 显式约束标签

为不改变用户自然写法，可选支持以下简洁标签：

```text
[必须发生] 内容
[建议发生] 内容
[可选] 内容
[禁止发生] 内容
[必须揭示] 内容
[禁止揭示] 内容
[必须结果] 内容
[结束状态] 内容
```

没有标签时：

```text
自然语言节点 ≠ 自动硬约束
```

解析器必须保守，不得根据剧情语气自动推断约束等级。

---

# 8. 幂等导入

每个输入文档建立：

```text
document_key
source_hash
```

推荐 `document_key` 组成：

```text
story_id
timeline_id
outline_level
volume
chapter
scene
outline_id
```

要求：

## 8.1 首次导入

- 校验通过。
- 创建目标目录。
- 原子写入规范化 YAML。
- 更新当前作品索引。
- 不触碰 shared.db 和其他 story db，除非现有架构明确要求共享模板索引更新。

## 8.2 重复导入同一内容

当：

```text
document_key 相同
source_hash 相同
```

必须：

- 返回 `unchanged` 或等价状态。
- 不重复创建文件。
- 不增加重复索引记录。
- 不改变目标文件 mtime，除非现有写入框架无法避免且有明确测试说明。
- 不生成新版本。

## 8.3 同 key 内容变化

当：

```text
document_key 相同
source_hash 不同
```

默认不得静默覆盖。

必须采用与现有版本体系一致的显式更新方式，例如：

```text
--replace
--supersedes
--new-version
```

具体名字服从现有 CLI 风格，但必须做到：

- 无显式更新意图时失败。
- 旧版本可追溯。
- 不允许无痕覆盖。
- 更新索引后只召回当前 active 版本。
- 失败时文件与索引一起回滚，不能一边成功一边失败。

## 8.4 原子性

导入流程：

```text
parse
→ normalize
→ validate all
→ build write plan
→ dry-run 或事务写入
→ index
→ verify exact retrieval
```

任何正式写入前，所有输入块必须先通过校验。

---

# 9. Dry-run

所有会改变持久化文件或索引的 Outline 导入能力必须支持 dry-run。

dry-run 必须输出：

```yaml
dry_run:
  source_files:
  parsed_documents:
  target_files:
  create:
  unchanged:
  replace:
  index_actions:
  warnings:
  conflicts:
```

dry-run 禁止：

- 创建目录。
- 创建临时持久化文件。
- 修改索引。
- 修改 registry。
- 修改 mtime。
- 写 runtime。
- 写 state/history。
- 产生仓库外缓存。

新增自动化测试必须证明 dry-run 无写入。

---

# 10. Validate

提供独立 validate 能力，至少检查：

- 文件格式。
- YAML 多文档。
- TXT/Markdown 块边界。
- 统一 metadata。
- level 与坐标对应关系。
- story/timeline 注册关系。
- document_key 唯一性。
- 同坐标 active 文档冲突。
- override 格式。
- override target 是否存在。
- 禁止字段类型。
- 路径是否越界。
- source_hash 可稳定重现。
- runtime 与 persistent 类型是否混淆。

validate 默认只读，不得自动修复。

输出应提供机器可读结果，并返回可靠退出码：

```text
0 = valid
非 0 = invalid 或执行错误
```

---

# 11. 索引与切块

## 11.1 索引隔离

遵守现有隔离架构：

```text
index/shared.db
index/stories/<story_id>.db
```

Outline 文档只进入当前故事索引。

禁止：

- 为查询当前故事打开其他故事数据库。
- 将 story-specific Outline 写进 shared.db。
- 因未命中而无条件回退到其他故事。
- 仅按角色名或标题跨故事召回。

## 11.2 元数据过滤

索引必须能精确过滤：

```text
story_id
timeline_id
document_type=outline
outline_level
volume
chapter
scene
status
outline_id
```

Outline Stack 首选精确元数据查询，不得依赖向量相似度猜测当前卷章。

## 11.3 切块策略

复用现有 chunking 框架，增加 Outline 适配：

- 文档级 summary 可形成一个父块。
- 每个 node 可形成独立块。
- hard/forbidden 等列表项可形成可追踪约束块。
- 每块保留 document_key、node_id 和完整坐标。
- 不得将一条编号节点机械拆成多个失去语义的短块。
- 不得把多个层级文档拼成一个索引文档。
- raw_text 可以作为辅助内容，但结构化字段必须可检索。

---

# 12. Outline Stack 检索

提供 service 层与 CLI 层能力，根据：

```text
story_id
timeline_id
volume
chapter
scene
```

获取当前有效的 Outline Stack。

规则：

```text
series
→ 当前 volume
→ 当前 chapter
→ 当前 scene
```

示例：

```yaml
outline_stack:
  identity:
    story_id: overturned-world-fujimaru
    timeline_id: main
    volume: 4
    chapter: 18
    scene: 2

  sources:
    - outline_level: series
      document_key:
      path:
      version:

    - outline_level: volume
      document_key:
      path:
      version:

    - outline_level: chapter
      document_key:
      path:
      version:

    - outline_level: scene
      document_key:
      path:
      version:

  missing_levels:
    -
```

检索要求：

- 顺序固定为粗到细。
- series、volume、chapter、scene 每级最多一个当前有效文档；多于一个时报硬冲突。
- 缺少低层大纲可以返回部分 Stack，不得从其他卷章猜测补齐。
- 缺少 series 可以警告，但不应自动使用别的 timeline。
- 请求 scene 时可以包含上级三层。
- 请求 chapter 时不得召回其他 chapter 的 scene。
- 默认排除 draft/deprecated/archived。
- 返回真实来源路径与版本。
- 检索结果必须可稳定复现。

---

# 13. resolved_outline_contract

将 Outline Stack 编译为唯一运行时合同。

建议结构：

```yaml
resolved_outline_contract:
  identity:
    story_id:
    timeline_id:
    volume:
    chapter:
    scene:

  stack:
    -

  inherited_goals:
    -

  must_happen:
    -

  must_preserve:
    -

  should_happen:
    -

  may_happen:
    -

  must_not_happen:
    -

  required_events:
    -

  required_order:
    -

  required_dialogue:
    -

  required_images:
    -

  required_reveals:
    -

  forbidden_reveals:
    -

  character_changes:
    -

  relationship_changes:
    -

  required_result:

  opening_state:
  ending_state:

  future_hooks:
    -

  unresolved_nonblocking:
    -

  conflicts:
    -

  override_log:
    -
```

每个列表项不能只是字符串。至少规范化为：

```yaml
- constraint_id:
  kind:
  content:
  scope:
  strength:
  source_trace:
    - document_key:
      outline_level:
      path:
      version:
      field:
      node_id:
      source_span:
      relation: introduced | inherited | refined | overridden
```

顶层 `stack` 也必须保留所有来源文件信息。

---

# 14. 合并、继承与覆盖规则

## 14.1 默认继承

上层约束向下继承。

例如：

```text
series forbidden_reveals
```

在 volume/chapter/scene 未重复书写时仍然有效。

以下字段默认累积并去重：

```text
must_happen
must_preserve
must_not_happen
required_events
required_dialogue
required_images
required_reveals
forbidden_reveals
character_changes
relationship_changes
future_hooks
```

去重必须基于稳定 ID 或规范化内容，不得仅比较对象地址。

## 14.2 禁止项

以下内容绝不能因下层缺省而消失：

```text
forbidden_reveals
must_not_happen
```

下层未提及的含义是：

```text
继续继承
```

而不是：

```text
解除限制
```

## 14.3 细化

下层可以对上层普通目标进行细化。

例如：

```text
series:
  立香最终成长为合格御主

volume:
  本卷让立香能够独立指挥战斗

chapter:
  本章让立香第一次主动给出完整战术命令
```

三条应同时保留，并通过 source_trace 表明层级关系，而不是把 series 文本覆盖掉。

## 14.4 标量字段

以下字段可能在不同层级同时出现：

```text
summary
opening_state
required_result
ending_state
```

处理原则：

- 更细层描述当前更小范围的状态，不自动覆盖上层远程结果。
- 若内容可以同时成立，分别保留层级语义。
- 若内容互斥，必须产生冲突，除非存在有效显式 override。
- 不允许用“scene ending_state”覆盖“series final ending”。

可以在 resolved contract 中规范化为按层级保存：

```yaml
ending_state:
  series:
  volume:
  chapter:
  scene:
```

若现有下游要求单值，再提供 `effective_current_scope`，但不得丢失上级来源。

## 14.5 required_order

不同层级的顺序约束作用域不同：

- series 只约束大型篇章顺序。
- volume 约束本卷节点。
- chapter 约束本章节点。
- scene 约束本场节点。

不得将四层 required_order 粗暴拼成一个全局平面列表。

resolved contract 应保留 scope。

---

# 15. 显式 Override

下层只有在明确声明 override 时才能替换或移除上层约束。

统一格式可根据现有 YAML 风格调整，但必须包含：

```yaml
overrides:
  - override_id:
    target:
      document_key:
      constraint_id:
    operation: replace | remove | narrow
    replacement:
    reason:
    override_strength: normal | hard
```

规则：

- target 必须唯一命中。
- target 缺失时报错。
- target 多重命中时报错。
- `reason` 必填。
- 普通 override 不得移除 hard constraint。
- 移除或替换 `must_not_happen`、`forbidden_reveals`、`must_happen` 等硬约束时，必须显式声明 `override_strength: hard`。
- hard override 必须完整记录进 `override_log`。
- 不允许通过空数组、空字符串或下层缺省实现隐式删除。
- override 只影响指定 constraint，不得误删同字段其他来源。
- 被覆盖内容仍保留 source_trace，relation 标记为 `overridden`。

---

# 16. 硬冲突

至少识别以下硬冲突：

1. 同一坐标存在多个当前 active Outline。
2. 同一事件同时被解析为 `must_happen` 与 `must_not_happen`。
3. `required_result` 在同一作用域互斥。
4. 下层内容直接否定上层硬约束，但没有显式 override。
5. override target 不存在或不唯一。
6. scene 坐标与其 chapter/volume 元数据不一致。
7. timeline 不匹配。
8. 文档路径与 metadata 坐标不一致。
9. `forbidden_reveals` 被隐式删除。
10. 多层文件中两个块生成相同 document_key。
11. active 与 deprecated 版本关系无法判定。
12. resolved contract 需要从其他故事或其他世界线补资料才能成立。

冲突输出示例：

```yaml
conflicts:
  - conflict_id:
    severity: hard
    type:
    message:
    left_source:
    right_source:
    suggested_action:
```

存在 hard conflict 时：

- resolve 返回非零退出码。
- 不输出“成功”的 resolved contract。
- 不修改持久化 Outline。
- 不修改索引。
- 可以输出独立 conflict report。
- 不得静默选择更细层或更新版本。

---

# 17. CLI 能力

通过现有 `novel_rag.cli` 接入，不另建独立 CLI。

需要提供等价能力：

```text
outline import
outline validate
outline stack
outline resolve
```

如当前 CLI 不支持嵌套子命令，可以采用符合现有风格的平面命令，但最终文档必须记录真实调用方式。

## 17.1 Import

能力示例：

```text
outline import <source>
  --story-id ...
  --timeline-id ...
  --level series|volume|chapter|scene
  --volume ...
  --chapter ...
  --scene ...
  --outline-id ...
  --dry-run
  --replace / --new-version
```

支持：

- 单文件。
- 多文件。
- 单文件多层。
- dry-run。
- 幂等 no-op。
- 机器可读输出。
- 明确退出码。

## 17.2 Validate

支持：

- 只校验源文件。
- 校验已经入库的某一 Outline。
- 校验某作品全部 active Outline。
- 不写入。

## 17.3 Stack

支持按坐标输出 Outline Stack：

```text
story_id
timeline_id
volume
chapter
scene
```

## 17.4 Resolve

支持：

- 从 Stack 编译 resolved_outline_contract。
- 默认 stdout。
- 可选写入当前故事的 runtime。
- dry-run/resolve 不修改正式 Outline。
- hard conflict 返回非零退出码。

---

# 18. Service 层能力

不要把所有逻辑塞入 CLI。

根据现有代码风格提供等价的可测试函数：

```text
parse_outline_source(...)
normalize_outline_document(...)
validate_outline_document(...)
plan_outline_import(...)
import_outline_documents(...)
get_outline_stack(...)
resolve_outline_contract(...)
```

职责分离：

- parser 不写磁盘。
- validator 不写磁盘。
- resolver 不写正式 RAG。
- index 查询不负责做语义覆盖。
- CLI 只负责参数、调用和输出。
- 路径生成集中在 layout。
- 文档类型与验证集中在 documents/validation 现有位置。
- 写入与索引更新使用现有 service/transaction 模式。

---

# 19. 现有 chapter-outline 模板兼容

当前存在：

```text
novel-rag/shared/templates/chapter-outline.yaml
```

先检查其真实字段。

处理要求：

- 不得无痕删除。
- 能兼容则扩展为统一 Outline 模板体系。
- 需要替代时，保留迁移说明或 deprecated 版本。
- 新增四级模板时，避免复制四份完全独立、未来必然漂移的 schema。
- 可以采用“公共 schema + 四个示例模板”，但必须符合现有模板加载能力。
- 旧模板对应的现有调用不能被无关破坏。

建议交付：

```text
shared/templates/outline-series.yaml
shared/templates/outline-volume.yaml
shared/templates/outline-chapter.yaml
shared/templates/outline-scene.yaml
```

最终文件名可按现有命名规范调整。

---

# 20. 测试夹具：用户真实写法

在：

```text
D:\Novel\tests\fixtures\outline\
```

或现有测试夹具目录中，建立不会进入生产索引的测试样本。

## 20.1 series 自然语言样本

测试样本应覆盖以下真实特征：

```text
该同人大概是一个普通人遭遇世界毁灭之后成长求生的王道故事

大纲：
根源的【故尊复现】神琦灰为了成为根源，在神琦灰本人自杀了之后，【故尊复现】先杀了埋葬机关第一席获得了因与果的能力，然后通过跨世界击杀杀生院，再依照欺骗世界成功让世界认为她觉悟，最后依靠是故尊复现出的神琦灰获得了善，至此，只差一道极致的恶就可以成为根源本身。

开幕：
主角藤丸立香被吉尔茜收入迦勒底，迦勒底爆炸进入特异点F。

特异点F：
冬木特异点是该世界线的第五次圣杯战争，目的包括立香第一次与言峰士郎接触，并埋下神琦灰和吉尔茜的伏笔。

伦敦篇：
伦敦战斗，Ruler言峰士郎被召唤，立香成长并获得英杰之帜。

第一特异点：
日本特异点表面是中世纪，实际上是多次毁灭后的未来文明废墟。

第二特异点：
引出人理审判终庭、卡莲、原版神琦灰和纳鲁巴列克。

第三特异点：
最终与故尊复现正面冲突，世界毁灭后由藤丸立香与原版神琦灰重塑世界。

个人结局：
藤丸立香：创造新世界，在新世界正常生活，和言峰士郎在一起。
言峰士郎：寻找到了足够让自己赎罪的答案。
原版神琦灰：见证人类可以超越未来。
```

断言：

- 开头句进入 summary。
- `大纲 / 开幕 / 特异点F / 伦敦篇 / 第一特异点 / 第二特异点 / 第三特异点 / 个人结局` 被保留为有序段落或节点。
- `个人结局` 下的人物行不会被错误解析为新的 outline level。
- 不会因为出现“必须”等叙事词之外的强烈剧情描述，自动生成 hard constraint。
- 原始中文、括号和专有名词不丢失。

## 20.2 chapter 自然语言样本

```text
战后修正期：
1.立香等人被传送回迦勒底，报告了情况。
2.奥尔加玛丽总结为第一次和神琦灰交手，称她深不可测。
3.休整期慢慢休整，奥尔加玛丽和爱尔奎特、雅典娜等人研究未来文明的东西，发现能够操纵时空的悖论引擎。
4.奥尔加玛丽表示收到了一封署名卡莲·奥尔黛西雅的人的信。
5.原版神琦灰正面给立香下战书，表示自己的御主纳鲁巴列克才是合格的御主。
6.士郎疑惑为什么Alterego言峰士郎和Alterego阿尔托莉雅不能直接进行灵子转移。
7.神琦灰解释自己把这项技术给故尊复现锁死，同时解释故尊复现为什么会存在。
8.立香和大家休整接近两个月，期间立香和士郎互诉心意并确定关系。
9.立香在临行前一周进行英灵召唤，召唤第一特异点的千子村正（女）。
10.千子村正看出立香和士郎确定关系，调侃后去训练，准备进发下一个特异点。
```

断言：

- 标题为 `战后修正期`。
- 正确得到 10 个有序节点。
- `10.` 不会被拆成 `1.` 与 `0.`。
- 长节点保持完整。
- 括号内容不丢失。
- 关系确认、情报揭示等内容不被擅自移动到正式状态库。
- 该样本仅作为 outline fixture，不写入生产故事。

## 20.3 volume 样本

卷纲按与章节细纲相同的编号格式建立测试，但 level 为 volume，只有 volume 坐标，不得要求 chapter。

## 20.4 scene 样本

包含 POV、地点、参与者、编号节点和退出条件。

## 20.5 多层文件样本

一个文件包含 series、volume、chapter、scene 四个显式块，验证：

- 四块独立解析。
- 四个 document_key 不冲突。
- 任意一块非法时整批不写入。
- dry-run 不写入。
- 正式导入后四层可以组成 Stack。

---

# 21. 单元测试

继续使用现有 `tests/` 与现有测试框架。

允许新增：

```text
tests/test_outline_schema.py
tests/test_outline_parser.py
tests/test_outline_import.py
tests/test_outline_resolver.py
```

同时按需要扩展：

```text
tests/test_validation.py
tests/test_index.py
tests/test_scaffold.py
tests/test_chunking.py
```

必须覆盖：

## 21.1 Schema

- 四级合法 metadata。
- 四级非法坐标组合。
- 未注册 story。
- timeline 不属于 story。
- runtime contract 不能作为 outline 导入。
- active/deprecated 过滤。

## 21.2 Parser

- YAML 单文档。
- YAML 多文档。
- series 自然语言。
- volume 编号节点。
- chapter 编号节点。
- scene 半结构化字段。
- Markdown/TXT 多层显式块。
- 中文全角标点。
- `1.` 到 `10.` 顺序。
- 括号与长段落保留。
- 无显式 level 且无法从 CLI 得知时失败。
- 不擅自生成 hard constraint。

## 21.3 Import

- 首次导入。
- 同内容重复导入 no-op。
- 不同内容同 key 默认失败。
- 显式 replace/version 更新。
- 原子失败回滚。
- dry-run 零写入。
- 目标路径越界被拒绝。
- 单文件多层全有或全无。
- 不修改 history/state。
- 只更新当前 story index。

## 21.4 Stack

- 只存在 series。
- series + volume。
- series + volume + chapter。
- 完整四层。
- 缺 scene 返回部分 Stack。
- 同层两个 active 报硬冲突。
- 不召回其他 chapter。
- 不召回其他 timeline。
- 不打开其他 story db。

## 21.5 Resolver

- 上层约束继承。
- 下层普通细化。
- `forbidden_reveals` 取并集。
- `must_not_happen` 取并集。
- 下层缺省不删除禁止项。
- 有效普通 override。
- 有效 hard override。
- override target 缺失。
- must 与 must_not 冲突。
- required_result 同作用域冲突。
- source_trace 完整。
- resolved contract 与 generation_plan 类型明确不同。
- resolved contract 不进入正式索引。

---

# 22. Retrieval Tests

复用：

```text
novel-rag/stories/<story_id>/retrieval-tests.yaml
scripts/run_retrieval_tests.py
```

不要另造 retrieval test runner。

新增或扩展测试案例，至少验证：

1. 按 `story_id + timeline_id + document_type=outline + outline_level=series` 精确找到总纲。
2. 按 volume 精确找到卷纲。
3. 按 volume + chapter 精确找到章节细纲。
4. 按 volume + chapter + scene 精确找到场景细纲。
5. 当前章节查询不会召回其他章节细纲。
6. 当前 timeline 查询不会召回其他 timeline。
7. 当前 story 查询不会召回其他 story。
8. deprecated outline 默认不召回。
9. 自然语言节点可通过内容召回，同时元数据保持正确。
10. Outline Stack 顺序稳定。

若现有 retrieval-tests.yaml 不适合表达 exact stack，扩展其 schema 时必须向后兼容现有案例。

---

# 23. 多作品隔离

复用或扩展：

```text
scripts/verify_multi_story_isolation.py
```

至少建立两个临时 story fixture，验证：

- 两部作品可以拥有相同 title、volume、chapter、scene。
- 查询 A 不返回 B。
- A 的 Outline 只进入 A 的 story db。
- 删除或重建 A 的索引不影响 B。
- shared.db 不包含 story-specific Outline 正文。
- 查询失败时不跨作品 fallback。

测试产生的临时数据仍必须位于 `D:\Novel` 下的测试临时目录。

---

# 24. 文档更新

完成后更新：

```text
novel-rag/ARCHITECTURE.md
novel-rag/WORKFLOW.md
```

内容包括：

- 四级 Outline 的职责。
- 持久化 Outline 与 runtime generation_plan 的边界。
- 目录结构。
- metadata。
- 自然语言解析规则。
- 单文件多层格式。
- 幂等与版本更新规则。
- Outline Stack。
- resolve 与 source_trace。
- override 和 conflict。
- 实际 CLI 命令。
- dry-run 示例。
- 测试命令。

如 skills 文档必须同步，只做与 Outline MVP 直接相关的最小更新，不重写整个 skill。

---

# 25. 推荐实施顺序

严格按以下阶段推进，每阶段完成后运行相关测试。

## 阶段 A：基线与设计落点

- 阅读真实实现。
- 运行基线测试。
- 确认 CLI、索引、layout、validation 的扩展点。
- 不写新架构。

验收：

```text
已掌握真实入口和数据流
```

## 阶段 B：Schema、模板与 Layout

- 统一 metadata。
- 坐标验证。
- 四级目录。
- scaffold。
- 模板兼容。

验收：

```text
四级文档可以被纯函数验证并得到唯一目标路径
```

## 阶段 C：Parser 与 Normalize

- YAML。
- TXT/Markdown。
- 编号节点。
- 多层块。
- 稳定 ID 与 hash。

验收：

```text
用户两类真实写法能稳定转成规范文档
```

## 阶段 D：Import、Dry-run 与幂等

- write plan。
- path guard。
- 原子写入。
- no-op。
- 显式版本更新。
- rollback。

验收：

```text
dry-run 无写入；重复导入无重复；失败无半成品
```

## 阶段 E：Index 与 Stack

- Outline chunking。
- 元数据过滤。
- 当前 story DB。
- Stack 精确检索。

验收：

```text
按坐标稳定得到 series → volume → chapter → scene
```

## 阶段 F：Resolver

- 继承。
- 细化。
- override。
- source_trace。
- hard conflict。

验收：

```text
唯一 resolved_outline_contract，且禁止项不因缺省丢失
```

## 阶段 G：CLI、Retrieval Tests 与文档

- 接入现有 CLI。
- 扩展现有 retrieval runner。
- 多作品隔离。
- 文档与真实命令。

验收：

```text
从 CLI 完成 validate → dry-run import → import → stack → resolve
```

---

# 26. 最终验收场景

必须实际运行，不得只写测试代码。

## 场景 1：四个独立文件

分别导入：

```text
series
volume
chapter
scene
```

验证 Stack 与 resolve。

## 场景 2：单文件多层

一次导入四层，验证事务原子性。

## 场景 3：幂等

同一输入连续导入两次：

```text
第一次 created
第二次 unchanged
```

索引记录数不增加。

## 场景 4：Dry-run

记录相关目录和 DB 的哈希/mtime，执行 dry-run，确认零变化。

## 场景 5：禁止项继承

series 写入一个 `forbidden_reveals`，chapter 和 scene 均不填写该字段。

resolve 后该禁止项仍存在，source_trace 指向 series。

## 场景 6：显式 Override

chapter 明确 override volume 的普通节点，resolve 成功并生成 override_log。

## 场景 7：隐式硬冲突

scene 否定 series 的 must_not_happen，但没有 hard override。

resolve 失败，返回 hard conflict。

## 场景 8：跨世界线隔离

相同坐标在 main 与 alternate timeline 各有大纲，main 查询只得到 main。

## 场景 9：跨作品隔离

两部作品有完全相同的标题与坐标，查询不串库。

## 场景 10：状态库保护

运行所有 import/resolve 流程前后比较：

```text
character-state
world-state
history
```

确认无文件新增、删除或修改。

---

# 27. 必须运行的测试

使用仓库真实命令。至少完成：

```text
完整 unit tests
Outline 新增测试
现有 retrieval tests
新增 Outline retrieval tests
multi-story isolation
dry-run no-write 验证
状态与 History 零修改验证
```

不要只运行单个 happy-path。

若仓库使用 pytest，通常会包含等价命令：

```text
python -m pytest
```

但必须先确认实际环境，不要盲目假设。

---

# 28. 完成定义

只有全部满足才算完成：

- [ ] series / volume / chapter / scene 四级统一 metadata。
- [ ] 四级模板或等价模板体系。
- [ ] 四级独立导入。
- [ ] 单文件多层导入。
- [ ] TXT/Markdown 用户自然写法可解析。
- [ ] YAML 单文档与多文档可解析。
- [ ] dry-run 零写入。
- [ ] 相同输入幂等 no-op。
- [ ] 内容变化不会静默覆盖。
- [ ] 目标路径严格限制在 `D:\Novel`。
- [ ] 当前故事独立索引。
- [ ] 精确 Outline Stack。
- [ ] 唯一 resolved_outline_contract。
- [ ] 每条约束具有 source_trace。
- [ ] 上层约束可继承。
- [ ] 下层可细化。
- [ ] 显式 override 可追踪。
- [ ] hard conflict 会阻止成功 resolve。
- [ ] forbidden_reveals 不因下层缺省消失。
- [ ] must_not_happen 不因下层缺省消失。
- [ ] scene outline 与 generation_plan 明确隔离。
- [ ] 不修改 character-state。
- [ ] 不修改 world-state。
- [ ] 不修改 history。
- [ ] 复用当前 CLI。
- [ ] 复用当前索引。
- [ ] 复用当前 tests 与 retrieval runner。
- [ ] 多作品与多世界线隔离测试通过。
- [ ] ARCHITECTURE 与 WORKFLOW 已更新。
- [ ] 最终报告包含真实命令和真实测试结果。

---

# 29. 最终回复格式

完成仓库修改后，只输出以下内容，不要重新写一遍设计文档：

```markdown
## 完成摘要

## 修改文件
- path：作用

## 实际 CLI
```text
真实命令
```

## 测试结果
- 命令：
- 结果：

## 验收场景
- 场景 1：
- 场景 2：
...

## 未解决问题
- 无
```

如果存在未完成项，明确写：

```text
未完成
```

并说明：

- 卡在哪个真实文件或行为。
- 哪项测试未通过。
- 是否产生持久化修改。
- 如何安全回滚。

不得把“代码已写但未运行测试”描述为完成。
