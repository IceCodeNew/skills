---
name: devflow
description: "Initializes and edits a repository's private development workflow shared across worktrees: stages from requirements to CI/merge, failure return loops, per-stage plugins, an age-encrypted never-pushed branch (_local/devflow), and a no-JavaScript flowchart editor. Use whenever the user wants every agent session in a git repo to follow one shared process or asks to change stages, plugins, or failure loops. Not for planning a single task or configuring CI pipelines."
when_to_use: "开发流程, 初始化开发流程, 修改开发流程, 跨会话共享流程, 流程图, 环节插件, 失败回退, 远程编译机, 加密分支, devflow, development workflow, workflow editor, stage plugins, failure loop, sync AGENTS.md"
dispatch_intent: "Initialize or edit a repository's private development workflow, stage plugins, failure loops, flowchart preview, and instruction pointers"
---

# devflow：项目私有开发流程

为当前 git 仓库建立跨工作树共享的私有流程：历史经 age 加密存于不推送本地分支 `_local/devflow`，工作副本与生成入口在 `<git 公共目录>/devflow/`（`git rev-parse --path-format=absolute --git-common-dir`），配无 JS 网页编辑器。

- 编辑 `flow.json`、插件规则、快照或重建前先读 [references/format.md](references/format.md)；外部 `core.hooksPath` 按 [references/hooks.md](references/hooks.md) 接入。

## 命令

仓库内运行 `python3 <本技能目录>/scripts/devflow.py <命令>`（Python ≥3.10、git ≥2.31、`age`）：
- `init [--identity <路径>]`：验全工作树推送保护后按模板初始化并加密提交（默认 `~/.config/devflow/age-identity.txt`，须仓外）。
- `status` / `guard` / `save`：检状态与问题 / 重装推送保护 / 校验并发布入口（有变则加密提交）。
- `edit -- <命令>` / `serve [--port <端口>]`：持写锁在工作副本执行命令并自动校验保存 / 在 `127.0.0.1` 启带随机令牌网页编辑器。
- `add-plugin --stage <id> --template <目录/文件.md>` / `load [--rev <版本>] [--force]` / `sync [--file <路径>]`：复制 `assets/plugins/` 模板 / 恢复历史版本（先 `git log _local/devflow` 查版本）/ 幂等写固定指引块至根 `AGENTS.md` 及已有 `CLAUDE.md`/`.claude/CLAUDE.md`（仅用户明确指定时用 `--file`，如本机 `CLAUDE.local.md` 或用户级文件，后者会影响本机多仓）。

## 初始化与修改

- **初始化**：跑 `status`（已存在转修改）→ 跑 `init`（已有密钥传 `--identity` 勿改 `HOME`；缺 `age` 在授权内安装并验 `age`/`age-keygen`；外部钩子按 `references/hooks.md` 接入重试）→ 扫仓（`AGENTS.md`、`CONTRIBUTING`、`README`、CI、`Makefile`、`package.json`）后不重复问已说明项，一次列候选项请用户定（停用/新增环节、任务类型、确认点、合并策略、评审技能与外部工具）→ 更新流程（需基准/产物启 `benchmark` 并入任务类型；未提沿用模板；支持模板外新增环节；要界面启 `serve`）→ 跑 `sync` 与 `status`。
- **修改**：先 `status`（未保存/漂移先确认）→ 用 `edit -- <命令>` 持锁读写，勿嵌套调 `devflow.py` 或执行插件正文命令。停用前核对职责转移设 `enabled: false`（保留文件以便重启用），汇报并建议转移目标；`on_failure` 须指前置启用环节或 `null` 且可复现失败；`confirm: true` 设确认点。
- **范围与插件**：只记本仓补充做法，跨仓个人规则留用户级文件（如 `~/.claude/CLAUDE.md`，修改时保留其中原有无关规则），既有规范/技能仅引路径名参。不编造主机名、路径或命令；局部适用在开头注明条件；配置后沿入口逐个确认相关环节可读到所需指令。插件放 `stages/<id>/plugins/*.md`（覆盖 `STAGE.md`，共享写一处他处引用），须替全 `{{…}}`（防未填模板生效，缺项问用户）。远程构建确认远端目录专用且清清单外文件，同有编译测试（除非限定仅开发使用）填 `development/remote-build.md` 并于测试环节引用（确认同主机、同目录及各自命令）；评审/合并用 `common/skills.md`、`review/external-reviewer.md`、`merge/policy.md`（写明顺序与合并条件，沿用默认设置明确写出不臆测参数）。

## 界面、同步、安全与汇报

- **界面与同步**：`serve` 令牌等同写权限仅交用户，手工改或切任务即停；其他会话保存后旧页面提交会被拒须刷新；跨机仅走同端口 SSH 转发（`serve --port 8765` + `ssh -L 127.0.0.1:8765:127.0.0.1:8765 <主机>`，异端口会因 Host 不匹配被拒），勿暴露 `127.0.0.1` 外。`sync` 块不含流程正文故改流程无需重跑，同时同步 `CLAUDE.md` 保证各代理入口一致；默认目标软链出仓即停，按项目约定提交后其他工作树才会生效（未初始化机器上入口不存在，指引块静默跳过）。
- **安全与汇报**：不推 `_local/devflow`，不用 `--no-verify`/`git send-pack` 绕过本地推送保护；不把工作副本/入口/密钥入库，不手改 `published/` 与生成 `AGENTS.md`。`status` 无问题即完成；面向用户用“环节”“插件”“未通过时回到哪里”“完成后等你确认”“密钥文件”，除非追问不提 `tar`/`age`/`refs` 实现细节。初始化报启用环节与任务类型表（含确认点与回退目标）、未转移职责、新增插件、沿用模板环节（询问是否停用）、指引块与工作树同步情况、密钥路径（提醒备份勿入库，丢失无法恢复历史快照）及运行中界面地址；后续仅报本次变更、更新后的环节与任务类型表、停用未转移职责及运行中界面地址。故障：未保存/漂移用 `save` 或 `load --force`；新会话未遵循流程先跑 `status` 查指引块与入口一致性并确认合入该工作树分支；丢密钥见 [references/format.md#重建流程](references/format.md#重建流程)；跨机 `init` 后拷工作副本并 `save`。
