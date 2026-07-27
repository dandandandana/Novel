# 24. 主要角色状态管理系统

## 24.1 角色状态库定位

`character-state` 用于保存小说进行过程中，主要角色的动态变化。

区别：

| 类型 | 存储内容 | 是否变化 |
|-|-|-|
| canon设定库 | 角色基础设定、人格核心、能力规则 | 低频变化 |
| history前文库 | 已经发生的剧情文本 | 持续增加 |
| character-state角色状态库 | 当前角色状态 | 高频更新 |
| style文风库 | 表现规则 | 低频变化 |

角色状态库回答：

> 在当前时间点，这个角色是谁？他经历了什么？他现在知道什么？他准备做什么？

---

# 24.2 角色状态更新原则

每次正式生成章节后，必须检查主要角色状态。

只更新：

- 已经发生的变化。
- 正文明确表现出来的变化。
- 会影响后续剧情的变化。

禁止：

- 根据大纲提前修改角色状态。
- 根据推测增加心理变化。
- 根据作者意图修改角色人格。
- 将临时情绪写成永久性变化。

状态必须来自：

> 最终正文

而不是：

- 原始大纲。
- 初稿。
- Agent推测。

---

# 24.3 主要角色状态结构

每名主要角色维护独立状态。

推荐格式：

```yaml
character_state:

  identity:
    story_id:
    timeline_id:
    character_name:
    variant:
    last_updated:

  current_position:
    location:
    faction:
    companions:

  physical_state:
    health:
    injuries:
    fatigue:
    permanent_changes:
    temporary_conditions:

  mental_state:
    current_emotion:
    psychological_condition:
    fears:
    desires:
    unresolved_conflicts:
    recent_impact_events:

  knowledge_state:

    known:
      -
    unknown:
      -
    mistaken_beliefs:
      -
    secrets_hidden_from_character:
      -

  goal_state:

    current_goal:
    short_term_goal:
    long_term_goal:
    obstacles:
    priorities:

  relationship_state:

    character:
      relationship_type:
      trust_level:
      current_attitude:
      unresolved_issues:
      important_events:

  ability_state:

    abilities_available:
      -

    abilities_changed:
      -

    abilities_locked:
      -

    costs_or_limitations:
      -

    newly_acquired:
      -

  inventory:

    current_items:
      -

    lost_items:
      -

    important_items:
      -

  narrative_state:

    unresolved_flags:
      -

    completed_growth:
      -

    ongoing_character_arc:
      -

    future_pressure:
      -

```

---

# 24.4 状态字段说明

## 身体状态

记录：

- 当前伤势。
- 疲劳。
- 中毒。
- 残缺。
- 灵基损伤。
- 能力副作用。
- 长期影响。

例如：

错误：

```yaml
health: injured
```

正确：

```yaml
physical_state:
  injuries:
    - left_arm:
        condition: fracture
        cause: battle_with_x
        recovery: incomplete
```

后续生成时必须考虑：

- 动作限制。
- 战斗限制。
- 情绪影响。
- 是否需要治疗。

---

## 心理状态

不要只记录：

```yaml
emotion: sad
```

需要记录：

- 为什么产生。
- 由什么事件导致。
- 是否暂时。
- 是否影响行为。

例如：

```yaml
mental_state:

 current_emotion:
   - guilt

cause:
   - failed_to_save_companion

behavior_effect:
   - avoids_discussing_event
   - overprotective_tendency
```

---

## 信息状态

这是最重要的字段之一。

角色只能依据自己知道的信息行动。

必须区分：

### 已知

角色明确知道。

例如：

```yaml
known:
 - enemy_identity
 - location_of_artifact
```

### 未知

角色没有接触。

例如：

```yaml
unknown:
 - true_origin_of_enemy
```

### 错误认知

角色相信错误信息。

例如：

```yaml
mistaken_beliefs:
 - believes_companion_is_dead
```

生成正文时：

禁止角色使用：

```yaml
unknown
```

里的信息。

允许角色依据：

```yaml
mistaken_beliefs
```

做出错误行动。

---

# 24.5 关系状态管理

人物关系不能只依靠前文检索。

需要维护动态关系。

格式：

```yaml
relationship_state:

character:
  name: xxx

relationship:
  type:
    - ally
    - enemy
    - family
    - lover
    - mentor

trust:
  value:
  trend:

attitude:
  current_view:

history:
  important_events:
    -

conflicts:
  -

expectations:
  -

```

例如：

两个角色从：

```yaml
stranger
```

变成：

```yaml
ally
trust: medium
```

再到：

```yaml
dependent
trust: high
unresolved_conflict: true
```

不能因为关系变近，就删除原本的矛盾。

---

# 24.6 状态读取规则

生成正文前：

必须读取：

## 主视角角色

读取完整状态。

包括：

- 当前目标。
- 当前情绪。
- 当前信息。
- 当前能力。
- 当前关系。

---

## 主要配角

读取：

- 当前目标。
- 对主角态度。
- 已知信息。
- 当前行动。

---

## 普通角色

只需要读取：

- 身份。
- 当前任务。
- 与当前剧情相关的信息。

---

# 24.7 状态更新触发条件

以下情况必须更新角色状态：

## 身份变化

例如：

- 获得新身份。
- 暴露真实身份。
- 加入阵营。
- 离开组织。

---

## 能力变化

例如：

- 学会新能力。
- 能力升级。
- 能力损坏。
- 获得限制。

---

## 信息变化

例如：

- 知道秘密。
- 解开误会。
- 获得关键情报。
- 被欺骗。

---

## 关系变化

例如：

- 信任增加。
- 信任下降。
- 冲突产生。
- 和解。
- 感情转变。

---

## 心理变化

例如：

- 价值观变化。
- 创伤形成。
- 目标改变。
- 认知改变。

---

## 身体变化

例如：

- 受伤。
- 治疗。
- 残疾。
- 获得身体强化。

---

# 24.8 状态变化记录

不要直接覆盖旧状态。

保存变化记录。

格式：

```yaml
state_change_log:

chapter:
scene:

character:

changes:

- category:
    relationship

  before:
    trust: medium

  after:
    trust: high

  reason:
    saved_character_life

```

作用：

- 可以追溯角色成长。
- 可以检查AI是否突然改变人物。
- 可以恢复旧版本状态。
- 可以分析人物弧线。

---

# 24.9 状态冲突处理

如果角色状态和正文冲突：

优先级：

1. 用户当前修改。
2. 最新正式正文。
3. 最新状态更新记录。
4. 旧状态。
5. Agent推测。

如果发现：

正文：

> 角色已经知道秘密。

状态：

> unknown。

则：

更新状态。

不要强行让正文符合旧状态。

---

# 24.10 角色状态审计

每次生成章节后，检查：

## 连续性

- 角色是否忘记经历。
- 角色是否忘记获得能力。
- 角色是否忘记承诺。
- 角色是否恢复不存在的状态。

## 人格

- 是否符合成长方向。
- 是否保留核心人格。
- 是否因为剧情需要突然改变。

## 信息

- 是否使用未知信息。
- 是否泄露隐藏秘密。
- 是否错误理解事件。

## 关系

- 是否符合当前亲疏。
- 是否符合最近事件影响。
- 是否跳过必要过程。

---

# 24.11 状态库写入规则

章节完成后：

正文 → history库

角色变化 → character-state库

世界变化 → world-state库

新设定 → canon库（需要确认）

文风变化 → style库（需要确认）

不要把所有内容塞入同一个库。

---

# 24.12 核心原则

角色状态库必须遵守：

> 设定决定角色的可能性，前文决定角色的经历，状态决定角色现在的选择。

长篇小说生成中：

角色状态优先于角色初始设定。

因为角色不是静态模板，而是被经历不断改变的存在。