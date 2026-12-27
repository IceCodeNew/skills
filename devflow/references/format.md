# devflow 文件格式

描述 `<git 公共目录>/devflow/workflow/` 结构、`save` 校验、加密快照与重建。修改统一走 `edit -- <命令>`；手工改前先停编辑器。

- **结构**：`flow.json`（顺序与任务类型）、`stages/<id>/STAGE.md`、`stages/<id>/plugins/*.md`（按名序加载，覆盖 `STAGE.md`）。`published/` 与 `AGENTS.md` 由 `save` 生成勿手改。快照忽略点文件/软链/特殊文件，工作副本含此类文件时普通 `load` 停止（移出或 `load --force`）。

## flow.json

顶层含必填 `stages` 与可选 `routes`（缺省/空则经全部启用环节）：
- `stages[]`：`id`（`[a-z][a-z0-9-]{0,31}`，对应目录）、非空 `title`、`summary`、布尔 `enabled`/`confirm`、`on_failure`（前置启用环节 `id` 或 `null`）。
- `routes[]`：`id`（界面新建 `type-N`）、非空 `title`、`summary`、`stages`（环节 `id` 列表，按顶层序执行并跳停用环节；回退至跳过环节时重走其间全部启用环节）。

## 插件、校验与快照

- **插件**：文件名仅含 Unicode 字母/数字/`-`/`_`、不以 `-`/`_` 开头、`.md` 结尾且去后缀 ≤48 字符；首行 `# 标题` 为显示名（缺省用文件名）；`{{…}}` 须全部替换。
- **`save` 拒绝条件**（分支与入口不变）：非法 JSON/字段/类型；`id` 非法/重复或 `title` 空；缺 `STAGE.md`；无启用环节；启用环节 `on_failure` 无效或文档/插件含 `{{…}}`；`routes` 含不存在环节、无启用环节或有启用环节未归属任何任务类型。
- **快照与钩子**：`_local/devflow` 每提交仅含 `workflow.tar.age`（age 公钥加密 tar），固定作者 `devflow <devflow@localhost>`、UTC、`devflow snapshot`。本地配置（`git config --local --remove-section devflow` 清除）：`devflow.{identity,recipient,syncDefault,pointer}`。`<git 公共目录>/hooks/pre-push` 拦截分支/对象/密文/标签/后代，原钩子保留为 `pre-push.devflow-chained`。查快照：`git cat-file blob <版本>:workflow.tar.age | age --decrypt --identity <身份文件> | tar -tv`。

## 重建流程

先找原密钥；确需重建前告知旧历史不可解密并确认：1) 备份工作副本、分支与 `devflow.*`；2) 停编辑器，移出 `<git 公共目录>/devflow/`，`git branch -D _local/devflow` 并清除 `devflow` 配置节；3) `init`、恢复工作副本并 `save`；4) 原 `syncDefault=true` 跑 `sync`，原 `pointer` 逐一核对跑 `sync --file`，最后 `status`。
