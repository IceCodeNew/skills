# devflow 文件格式

说明流程工作副本 `<git 公共目录>/devflow/workflow/` 的结构、`save` 校验规则、加密快照与重建步骤。修改工作副本统一通过 `edit -- <命令>` 在写锁内读写；手工编辑前须先停止网页编辑器及其他写入者。

## 目录结构

- `flow.json`：环节顺序与可选任务类型列表。
- `stages/<环节 id>/STAGE.md`：环节说明与完成标准（确认点和回退目标由 `flow.json` 指定）。
- `stages/<环节 id>/plugins/<插件名>.md`：环节插件，数量不限，按文件名顺序加载；`<git 公共目录>/devflow/published/` 与 `AGENTS.md` 由 `save` 生成，勿手工编辑。

快照不包含以 `.` 开头的文件/目录、符号链接及特殊文件；工作副本存在此类内容时普通 `load` 会停止，需先移出需保留的文件，或确认后用 `load --force` 丢弃整个工作副本。

## flow.json

顶层为对象，包含必填的 `stages`（按顺序定义环节）和可选的 `routes`（任务类型；缺省或为空时所有任务经过全部启用环节）。

| 对象 | 必填字段 | 约束与含义 |
| --- | --- | --- |
| `stages[]` | `id`, `title`, `summary`, `enabled`, `confirm`, `on_failure` | `id` 匹配 `[a-z][a-z0-9-]{0,31}` 且对应 `stages/` 目录名；`title` 非空；`enabled`/`confirm` 为布尔值；`on_failure` 为前置已启用环节 `id` 或 `null`（本环节内处理） |
| `routes[]` | `id`, `title`, `summary`, `stages` | `id` 格式同环节（界面新增为 `type-N`）；`title` 非空；`summary` 说明适用请求；`stages` 为经过的环节 `id` 列表，执行顺序以顶层 `stages` 为准，停用环节跳过；若回退到跳过的环节，目标至当前环节间全部启用环节都要重走 |

示例：

```json
{
  "stages": [
    {
      "id": "development",
      "title": "开发",
      "summary": "按确认的方案修改代码，先写测试再写实现。",
      "enabled": true,
      "confirm": false,
      "on_failure": null
    },
    {
      "id": "testing",
      "title": "测试",
      "summary": "在本地运行全部测试、类型检查和 Lint。",
      "enabled": true,
      "confirm": false,
      "on_failure": "development"
    }
  ],
  "routes": [
    {
      "id": "pr-review",
      "title": "评审已有 PR",
      "summary": "评审已提交的 PR 并修复问题，或处理评审意见与合并冲突。",
      "stages": ["development", "testing"]
    }
  ]
}
```

## 插件与待填写标记

- **文件名**：仅含 Unicode 字母/数字（含汉字）、连字符与下划线，不能以 `-` 或 `_` 开头，扩展名为 `.md`，不含扩展名最长 48 个字符。
- **标题与生效规则**：首行 `# 标题` 为显示名（缺省取文件名）；入口按文件名顺序加载，插件与 `STAGE.md` 冲突时以插件为准；跨环节复用时在一处写全，他处引用。
- **待填写标记**：`{{…}}`（如 `{{SSH 主机别名，例如 build-box}}`）须连同花括号一起替换全部出现位置。

## 校验规则

满足以下任一条件时 `save` 拒绝保存，流程分支与入口保持原样：

- `flow.json` 非有效 JSON、缺少字段或类型错误；环节 `id` 非法/重复或 `title` 为空；缺少 `STAGE.md`；无启用环节。
- 已启用环节的 `on_failure` 不在它之前或未启用；已启用环节的说明或插件仍含 `{{…}}`。
- 设置 `routes` 时：任务类型 `id` 非法/重复、`title` 为空、包含不存在环节、无启用环节，或有已启用环节不属于任何任务类型。

## 加密快照

- `_local/devflow` 每次提交仅含 `workflow.tar.age`（age 公钥加密的 tar 包），作者与提交者固定为 `devflow <devflow@localhost>`、UTC 时间、提交信息 `devflow snapshot`。因此即使意外推送，远端仅见分支名、版本数、保存时间和密文长度，看不到流程正文、姓名、邮箱和时区。
- 仓库本地配置（可用 `git config --local --remove-section devflow` 一次清除）：`devflow.identity`（密钥路径）、`devflow.recipient`（导出公钥）、`devflow.syncDefault`（默认同步成功后为 `true`，`status` 据此检查默认文件及新增默认文件）、`devflow.pointer`（`sync --file` 显式路径，仓内记相对路径以支持多工作树各自检查）。
- 默认推送保护钩子位于 `<git 公共目录>/hooks/pre-push`，拒绝推送 `_local/devflow` 及其提交、树、密文、标签和后代提交；已有钩子保留为 `pre-push.devflow-chained` 并在校验通过后链式执行。
- 手动查看快照文件：

```bash
git cat-file blob <版本>:workflow.tar.age | age --decrypt --identity <身份文件> | tar -tv
```

## 重建流程

先尝试找回原密钥。确需重建时，先告知旧历史将不再可用并取得确认：

1. 备份并核对工作副本、分支和仓库内 `devflow.*` 配置。
2. 停止编辑器，移出 `<git 公共目录>/devflow/`，运行 `git branch -D _local/devflow` 和 `git config --local --remove-section devflow`。
3. 运行 `init`，恢复工作副本并执行 `save`。
4. 仅当备份中 `devflow.syncDefault` 为 `true` 时运行默认 `sync`；对原先每条 `devflow.pointer` 逐一核对目标并运行 `sync --file <路径>`，最后运行 `status`。
