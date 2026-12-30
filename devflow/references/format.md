# devflow 文件格式

说明 `<git 公共目录>/devflow/workflow/` 的目录结构、`save` 校验规则、加密快照格式与重建步骤。修改工作副本统一使用 `edit -- <命令>`；手工修改前先停止网页编辑器及其他写入者。

## 目录结构

- `flow.json`：定义环节顺序与可选的任务类型列表。
- `stages/<环节 id>/STAGE.md`：环节说明与完成标准。
- `stages/<环节 id>/plugins/<插件名>.md`：环节插件，按文件名顺序加载，与 `STAGE.md` 冲突时以插件为准。
- `<git 公共目录>/devflow/published/` 与 `AGENTS.md` 由 `save` 生成，不要手工修改。
- 快照忽略点文件、符号链接与特殊文件；工作副本中存在此类文件时，普通 `load` 会停止，需先移出保留文件，或确认后运行 `load --force` 丢弃整个工作副本。

## flow.json

顶层为 JSON 对象，包含必填数组 `stages` 和可选数组 `routes`（缺省或为空时，任务经过全部启用环节）：

- `stages[]`：
  - `id`：匹配 `[a-z][a-z0-9-]{0,31}`，对应 `stages/` 下的子目录名。
  - `title`（非空字符串）、`summary`（字符串）、`enabled`（布尔）、`confirm`（布尔）。
  - `on_failure`：前置已启用环节的 `id`，或 `null`（表示在本环节内处理，不回退）。
  - `admission`（可选）：进入本环节前的条件门。它只描述规则，不保存任何任务实例状态、证据、确认人、时间或结果。
    - `mode`：`always`、`never` 或 `when`。未配置 `admission` 与旧流程相同，按旧流程允许进入；`always` 始终允许，`never` 始终拒绝。
    - `requires`：证据键的 JSON 字符串数组；`evidence`：每个键的 JSON 期望值。两者的键集合必须完全一致；`when` 至少需要一个键。键可以包含逗号、空格和 Unicode 字符。
    - `on_unknown`（可选，默认 `block`）：证据缺少 `requires` 中的键时为 `block` 或 `report`。两种模式都不会让检查命令成功，区别只体现在判定原因；未知结果不能当作通过。
- `routes[]`：
  - `id`：格式同环节 `id`（网页界面新建时为 `type-N`）。
  - `title`（非空字符串）、`summary`（适用请求说明）。
  - `stages`：经过的环节 `id` 列表，按顶层 `stages` 顺序执行并跳过停用环节；若失败回退到当前任务类型跳过的环节，目标至当前环节之间的全部启用环节都要重走。

```json
{
  "stages": [
    {
      "id": "development",
      "title": "开发",
      "summary": "按确认方案修改代码。",
      "enabled": true,
      "confirm": false,
      "on_failure": null
    },
    {
      "id": "testing",
      "title": "测试",
      "summary": "在本地运行测试与 Lint。",
      "enabled": true,
      "confirm": false,
      "on_failure": "development"
    }
  ],
  "routes": [
    {
      "id": "pr-review",
      "title": "评审已有 PR",
      "summary": "评审已提交的 PR 并修复问题。",
      "stages": ["development", "testing"]
    }
  ]
}
```

## 插件与校验规则

- **插件文件**：文件名仅含 Unicode 字母、数字、`-` 与 `_`，不以 `-` 或 `_` 开头，扩展名为 `.md`，不含扩展名最多 48 个字符。首行 `# 标题` 为显示名（缺省取文件名）。所有 `{{…}}` 占位符须连同花括号一起替换。

## 条件门检查

`gate` 是读取模式命令，证据不会写回 `flow.json`、`published/` 或加密快照：

```bash
python3 <技能目录>/scripts/devflow.py gate \
  --stage testing --evidence '{"reviewed":true}' \
  --fingerprint <入口文件中的 workflow fingerprint> --json
```

`--evidence` 可以是 JSON 对象、JSON 文件路径或 `-`（从标准输入读取）。`--fingerprint` 必须与当前工作副本的固定内容 fingerprint 完全一致；不一致时拒绝判定，要求回到本地验证。输出 JSON 固定包含 `status`（`allowed`、`denied`、`unknown` 或 `config-error`）、`allowed`、`stage`、`workflow_fingerprint` 和 `reasons`。只有 `status=allowed` 返回 0；拒绝或未知返回 1，配置错误返回 2。网页编辑器以 JSON 数组显示 `requires`；旧表单提交的简单逗号分隔文本也兼容，但 JSON 数组会原样保留键中的逗号、空格和 Unicode 字符。

验收证据绑定该 fingerprint。发布后候选 fingerprint、代码树内容或公开交付内容变化时，必须回到本地验证、完整评审和最终验收，不能只重新等待 CI。devflow 当前只能强制 workflow fingerprint，不能替没有任务状态存储的引擎自动回退或记录代码树/公开交付内容变化。
- **`save` 拒绝条件**（校验失败时流程分支与入口保持原样）：
  - `flow.json` 不是合法 JSON，或缺少必填字段、字段类型不符；`admission` 的模式、键集合或未知结果策略不符合上述格式。
  - 环节 `id` 格式无效、重复，或 `title` 为空；环节缺少 `STAGE.md`；没有任何已启用环节。
  - 已启用环节的 `on_failure` 不在其之前或目标未启用；已启用环节的说明文件或插件仍含 `{{…}}`。
  - 配置了 `routes` 时，任务类型 `id` 格式无效、重复或 `title` 为空，包含不存在的环节，没有已启用环节，或存在已启用环节未归属任何任务类型。

## 加密快照与本地配置

- `_local/devflow` 每次提交仅含 `workflow.tar.age`（`age` 公钥加密的 tar 包），固定作者为 `devflow <devflow@localhost>`、UTC 时间、提交信息 `devflow snapshot`。即使意外推送，远端也仅能看到分支名、版本数、保存时间和密文长度，不暴露流程正文、个人身份或时区。
- 仓库本地配置（可用 `git config --local --remove-section devflow` 一次清除）：
  - `devflow.identity`：密钥文件路径。
  - `devflow.recipient`：导出公钥。
  - `devflow.syncDefault`：默认同步成功后为 `true`，供 `status` 检查默认说明文件。
  - `devflow.pointer`：`sync --file` 显式写入的路径，仓内文件记录相对路径以支持多工作树各自检查。
- 推送保护钩子位于 `<git 公共目录>/hooks/pre-push`，拦截 `_local/devflow` 及其提交、树、密文、标签与后代提交；原有钩子保留为 `pre-push.devflow-chained` 并在通过后链式执行。
- 查看历史快照内容：

```bash
git cat-file blob <版本>:workflow.tar.age | age --decrypt --identity <身份文件> | tar -tv
```

## 重建流程

先尝试找回原密钥。确需重建时，先告知用户旧历史将无法解密并取得确认：

1. 备份并核对工作副本、分支与 `devflow.*` 本地配置。
2. 停止网页编辑器，移出 `<git 公共目录>/devflow/`，运行 `git branch -D _local/devflow` 与 `git config --local --remove-section devflow`。
3. 运行 `init`，恢复工作副本并执行 `save`。
4. 若备份中 `devflow.syncDefault` 为 `true`，运行默认 `sync`；对每条原 `devflow.pointer` 逐一核对目标并运行 `sync --file <路径>`，最后运行 `status`。
