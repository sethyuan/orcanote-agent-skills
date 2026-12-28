# orcanote-agent-skills

虎鲸笔记的自定义 Agents 和 Skills。

## 项目目的

本项目为虎鲸笔记提供自定义 Agents 和 Skills，扩展 AI Agent 的能力，使其能够执行更复杂的任务和操作。

## 自定义 Agents

自定义 Agents 位于 `agents/` 目录中。

- **Orca Note** - 协助管理和查询虎鲸笔记中的笔记。

### 如何使用 Agents

请查阅您的 AI Agent 文档了解如何使用自定义 agents。

## 自定义 Skills

自定义 Skills 位于 `skills/` 目录中。每个 Skill 都是一个独立的功能模块，提供关于如何使用虎鲸笔记的特定知识。

### 包含的 Skills

- **orcanote-date** - 获取虎鲸笔记中块日期的指南。
- **orcanote-markdown** - 创建和编辑虎鲸笔记风格的 Markdown，包括标注、高亮等。
- **orcanote-mermaid** - 使用 Mermaid 语法创建软件图表的综合指南。
- **orcanote-query** - 在虎鲸笔记中查询/搜索数据（块）的指南。
- **orcanote-reminder** - 在虎鲸笔记中创建和管理提醒的指南。
- **orcanote-template** - 在虎鲸笔记中创建可重用模板的指南。
- **orcanote-whiteboard** - 在虎鲸笔记中创建基于 Excalidraw 的白板的指南。
- **web-clip-to-orca-note** - 把网页剪藏进虎鲸笔记的指南：正文图片以 AVIF 存入笔记库，结构化摘要挂在今日日记中带「剪藏」标签的标题块下。

### 如何使用 Skills

1. 查阅您的 AI Agent 文档了解详细信息。
2. 通常将 skills 放入 `skills/` 目录中即可。
