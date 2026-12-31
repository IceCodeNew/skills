# devflow 文件格式

说明 `<git 公共目录>/devflow/workflow/` 的目录结构、`save` 校验规则、加密快照格式与重建步骤。修改工作副本统一使用 `edit -- <命令>`；手工修改前先停止网页编辑器及其他写入者。

## 目录结构

- `flow.json`：定义环节顺序与可选的任务类型列表。
- `plugins/<插件名>.md`：可选的通用插件，按文件名顺序加载，对所有环节生效；与具体环节的 `STAGE.md` 或插件冲突时以具体环节为准。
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
  - `admission`（可选）：只读条件门，含 `mode`（`always`、`never`、`when` 或 `any`）和 `evidence`。`always`/`never` 时 `evidence` 为空对象 `{}`；`when` 时为非空单行键 JSON 对象（全部键匹配才放行）；`any` 时为包含 1 到 32 个非空条件组对象的非空 JSON 列表（满足任一条件组即放行）。条件组中的值默认为严格字面量相等，也可用谓词对象 `{"$": {<运算符>: <操作数>, ...}}`：支持 `==`、`!=`（任意有限 JSON 值）、`>`、`>=`、`<`、`<=`（有限数值，严格拒绝布尔值与 `NaN`/`Inf`）、`eq_field`、`ne_field`（引用同一证据对象的另一单行键名，用于 SHA 新鲜度等字段间比对）。单个条件组内不匹配（`denied`）优先于缺键（`unknown`）；未配置时允许进入。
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
- **`save` 拒绝条件**（校验失败时流程分支与入口保持原样）：
  - `flow.json` 不是合法 JSON，或缺少必填字段、字段类型不符、`admission` 不合法。
  - 环节 `id` 格式无效、重复，或 `title` 为空；环节缺少 `STAGE.md`；没有任何已启用环节。
  - 已启用环节的 `on_failure` 不在其之前或目标未启用；通用插件或已启用环节的说明文件、插件仍含 `{{…}}`。
  - 配置了 `routes` 时，任务类型 `id` 格式无效、重复或 `title` 为空，包含不存在的环节，没有已启用环节，或存在已启用环节未归属任何任务类型。

## 条件门检查

`gate` 只读校验 `--evidence`（JSON 对象）或 `--evidence-file`（文件路径或 `-`）与 `--fingerprint`（当前工作副本 64 位小写 SHA-256），不写回流程：
`python3 <技能目录>/scripts/devflow.py gate --stage <id> --evidence '{"reviewed":true}' --fingerprint <sha256> [--json]`
状态：`allowed`（0）、`denied` / `unknown`（1，缺键或版本不匹配均拒绝）或 `config-error`（2）。`--json` 输出 `status`、`allowed`、`stage`、`workflow_fingerprint`、`reasons`。

动态谓词示例（数值阈值与字段间新鲜度绑定，可写在 `when` 对象或 `any` 列表中）：

```json
{
  "mode": "when",
  "evidence": {
    "tests_run": {"$": {">": 0}},
    "reviewed_head_sha": {"$": {"eq_field": "head_sha", "!=": ""}}
  }
}
```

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
