# devflow 文件格式

通过 `edit -- <命令>` 在写锁内读写工作副本 `<git 公共目录>/devflow/workflow/`（手工修改前停止网页编辑器及其他写入者）。

## 目录与快照边界

- `flow.json`：环节与任务类型定义；`stages/<id>/STAGE.md`：环节说明与通过条件；`stages/<id>/plugins/<插件名>.md`：环节插件，按文件名顺序加载。
- `<git 公共目录>/devflow/published/` 与 `AGENTS.md` 由 `save` 生成，勿手工编辑。
- 快照忽略点文件/目录、符号链接与特殊文件；工作副本含此类文件时普通 `load` 拒绝执行，需先移出或用 `load --force` 丢弃工作副本。

## flow.json

顶层为对象，含必填 `stages` 列表和可选 `routes` 列表（无 `routes` 或为空时所有任务经过全部启用环节）。

- **环节字段（全必填）**：`id`（`[a-z][a-z0-9-]{0,31}`，对应 `stages/` 目录名）、`title`（非空）、`summary`（简介）、`enabled`（bool）、`confirm`（bool，完成后等待确认）、`on_failure`（前置已启用环节 `id` 或 `null`）。
- **任务类型字段（全必填）**：`id`（同环节格式，界面新增为 `type-N`）、`title`（非空）、`summary`（适用请求）、`stages`（经过的环节 `id` 列表；顺序以顶层 `stages` 为准，停用环节跳过；若回退至跳过的环节，目标至当前环节间全部启用环节均需重走）。

## 插件与占位符

- 文件名仅含 Unicode 字母/数字/连字符/下划线，不以 `-`/`_` 开头，不含 `.md` 最长 48 字符。
- 首行 `# 标题` 为显示名，缺省取文件名；与 `STAGE.md` 冲突时以插件为准；跨环节复用时在一处写全，他处引用。
- `{{…}}` 为待填写标记，替换时连同花括号替换全部出现位置。

## save 校验规则

满足任一条件即拒绝保存，分支与入口保持原样：

- `flow.json` 非法 JSON、缺字段或类型错误；环节 `id` 非法/重复或 `title` 为空；缺少 `STAGE.md`；无启用环节。
- 启用环节的 `on_failure` 不在自身之前或未启用；启用环节的说明或插件含 `{{…}}`。
- 存在 `routes` 时：任务类型 `id` 非法/重复、`title` 为空、引用不存在环节、无启用环节，或有已启用环节不属于任何任务类型。

## 加密快照与配置

- 分支 `_local/devflow` 每次提交仅含 `workflow.tar.age`（age 公钥加密 tar），作者固定 `devflow <devflow@localhost>`、UTC 时间、提交信息 `devflow snapshot`。
- 本地 git 配置项（`git config --local --remove-section devflow` 可全删）：`devflow.identity`（密钥路径）、`devflow.recipient`（公钥）、`devflow.syncDefault`（默认同步标记）、`devflow.pointer`（`sync --file` 路径，仓内记相对路径）。
- 手动查看版本：`git cat-file blob <版本>:workflow.tar.age | age --decrypt --identity <身份文件> | tar -tv`。
- 默认推送钩子位于 `<git 公共目录>/hooks/pre-push`，拦截 `_local/devflow` 及任何携带其对象/祖先的推送；原有钩子链为 `pre-push.devflow-chained`。

## 重建流程

先找回原密钥。确需重建时，说明旧历史将不可用并获确认后：备份并核对工作副本、分支和 `devflow.*` 配置 → 停止编辑器 → 移出 `<git 公共目录>/devflow/` → 运行 `git branch -D _local/devflow` 与 `git config --local --remove-section devflow` → 运行 `init`、恢复工作副本并 `save` → 仅当原 `devflow.syncDefault=true` 时跑默认 `sync`，对原每条 `devflow.pointer` 分别核对并 `sync --file <路径>` → 运行 `status`。
