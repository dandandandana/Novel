# Novel RAG

这是一个“共享生成系统 + 多小说物理隔离”的长篇小说 RAG。规则、Judgment、Generator、Audit、文风审计和模板放在共享层；人物、前文、大纲、角色状态、世界状态与反馈按小说分别存放、分别建索引。

## 当前结构

```text
novel-rag/
├── registry/                         # 全局小说目录与布局版本
├── shared/                           # 所有小说可继承的系统层
│   ├── rules/ judgment/ generator/
│   ├── audit/ style-audit/ templates/
│   └── registry/                     # 共享模块默认值与版本表
├── stories/<story_id>/               # 某一部小说的独立资料层
│   ├── canon/ history/ outline/
│   ├── character-state/ world-state/ feedback/
│   ├── registry/                     # 本小说世界线、角色、版本与模块映射
│   ├── system-overrides/             # 必要时覆盖共享系统模块
│   └── retrieval-tests.yaml
└── index/
    ├── shared.db
    └── stories/<story_id>.db
```

完整边界与恢复说明见 [多小说隔离架构](novel-rag/ARCHITECTURE.md)。

## 快速开始

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
novel-rag validate
novel-rag index
python scripts\run_retrieval_tests.py
```

## 新建一部小说

```powershell
novel-rag create-story second-novel --title "第二部小说"
novel-rag validate --story second-novel
novel-rag index
```

新小说会得到独立目录、注册表、检索测试和系统覆盖目录，并默认继承 `shared/registry/module-defaults.yaml`。内容资料必须写入 `stories/second-novel/`，不能写到根目录或另一部小说下。

## 查询

```powershell
novel-rag search "上一章结束时发生了什么" `
  --story overturned-world-fujimaru --timeline main --type history

novel-rag search "native_chinese_dialogue_style" `
  --story overturned-world-fujimaru --timeline main --type style_audit

novel-rag search "只查本小说资料" `
  --story overturned-world-fujimaru --timeline main --no-shared
```

查询必须指定 `story_id` 和 `timeline_id`。默认组合“该小说独立索引 + 共享系统索引”，不会搜索其他小说；`--no-shared` 可关闭共享系统注入。默认状态仅为 `active/canon`。

## 写入与回写

- 全局规则、判断、生成、审计、文风模块：写入 `novel-rag/shared/`。
- 人物、设定、前文、大纲与状态：写入 `novel-rag/stories/<story_id>/`。
- 仅某部小说需要的系统规则：写入该小说的 `system-overrides/`。
- 章节正文只有在用户确认后才能进入 `history` 并推动 current 状态。

具体顺序见 [章节确认工作流](novel-rag/WORKFLOW.md) 与 [add_rag 工作流](skills/add_rag.md)。

## 验证

```powershell
pytest -q
novel-rag validate
novel-rag index
python scripts\run_retrieval_tests.py
```

隔离版校验会拒绝旧版根目录资料、未注册小说目录、物理目录与 `metadata.story_id` 不一致、共享层混入人物/剧情资料，以及版本表跨小说引用。
