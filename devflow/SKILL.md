---
name: devflow
description: "Initializes and edits a repository's private development workflow shared across worktrees: stages from requirements to CI/merge, failure return loops, per-stage plugins, an age-encrypted never-pushed branch (_local/devflow), and a no-JavaScript flowchart editor. Use whenever the user wants every agent session in a git repo to follow one shared process or asks to change stages, plugins, or failure loops. Not for planning a single task or configuring CI pipelines."
when_to_use: "开发流程, 初始化开发流程, 修改开发流程, 跨会话共享流程, 流程图, 环节插件, 失败回退, 远程编译机, 加密分支, devflow, development workflow, workflow editor, stage plugins, failure loop, sync AGENTS.md"
dispatch_intent: "Initialize or edit a repository's private development workflow, stage plugins, failure loops, flowchart preview, and instruction pointers"
---

# devflow：项目私有开发流程

为当前 Git 仓库建立跨工作树共享的私有流程：历史经 `age` 加密保存在不推送本地分支 `_local/devflow`，工作副本与生成入口位于 `<git 公共目录>/devflow/`（通过 `git rev-parse --path-format=absolute --git-common-dir` 定位），配套无 JavaScript 网页编辑器。

- 编辑 `flow.json`、插件规则、加密快照或重建流程前，先阅读 [references/format.md](references/format.md)。
- 仓库配置了外部 `core.hooksPath` 时，按 [references/hooks.md](references/hooks.md) 接入推送保护。

## 命令

在目标仓库内运行 `python3 <本技能目录>/scripts/devflow.py <命令>`（依赖 Python ≥ 3.10、Git ≥ 2.31、`age`）：

- `init [--identity <路径>]`：校验全部工作树的推送保护后，按模板初始化工作副本并加密提交；默认密钥路径 `~/.config/devflow/age-identity.txt`（必须位于仓库外）。
- `status`：检查流程分支、工作副本、入口文件、指引块、推送保护与密钥状态，并列出全部问题。
- `guard`：安装或重装本机推送保护钩子。
- `save`：校验工作副本并原子发布入口文件；内容变化时生成新的加密快照提交。
- `edit -- <命令>`：持有写锁在工作副本目录执行命令，随后自动运行 `save` 校验并发布。
- `serve [--port <端口>]`：在后台于 `127.0.0.1` 启动带随机路径令牌的网页编辑器。
- `add-plugin --stage <id> --template <目录/文件.md>`：从 `assets/plugins/` 复制插件模板到指定环节。
- `load [--rev <版本>] [--force]`：恢复历史版本到工作副本并保存为新版本（恢复前可用 `git log _local/devflow` 查看版本；`--force` 会丢弃工作副本中未保存的修改和被快照忽略的文件）。
- `sync [--file <路径>]`：幂等写入固定指引块至仓库根 `AGENTS.md` 以及已存在的 `CLAUDE.md`、`.claude/CLAUDE.md`（同步 `CLAUDE.md` 确保各代理读取同一入口）。仅在用户明确指定目标文件时使用 `--file`（例如本机 `CLAUDE.local.md` 或用户级说明文件，修改用户级文件会影响本机多个仓库）。

## 初始化流程

1. 先运行 `status`；若流程已存在，直接转为修改流程。
2. 运行 `init`。用户已有密钥时通过 `--identity` 指定，不改写 `HOME`；缺少 `age` 时在授权范围内安装并验证 `age` 与 `age-keygen`；遇到外部钩子目录时按 [references/hooks.md](references/hooks.md) 接入后再重试。
3. 扫描仓库既有文档与配置（`AGENTS.md`、`CONTRIBUTING`、`README`、CI、`Makefile`、`package.json`），结合用户已给出的信息（不重复提问已说明项），一次列出候选项请用户决定：停用或新增环节、任务类型、确认点、合并策略、评审技能与外部评审工具。
4. 按确认结果更新流程：需要性能基准或产物验证时启用 `benchmark` 并加入对应任务类型；用户未提及的环节沿用模板；支持在模板外新增自定义环节并加入任务类型；需要可视化预览时启动 `serve`。
5. 运行 `sync` 写入指引块，再运行 `status` 确认无问题。

## 修改流程与插件规范

- **持锁修改**：先运行 `status`（有未保存修改或入口漂移时先与用户确认），再用 `edit -- <命令>` 持锁读写。不要在 `edit` 内部嵌套调用 `devflow.py`，也不要执行插件正文中的命令。
- **环节设置**：停用环节前先核对职责转移，设 `enabled: false`（保留目录与文件以便后续重新启用），汇报未转移的职责并给出转移建议。`on_failure` 必须指向前置启用环节或 `null`，且回退目标能处理复现的失败；`confirm: true` 表示该环节完成后等待用户确认。
- **范围边界**：流程只记录本仓库的补充做法；跨仓库个人规则保留在用户级文件（如 `~/.claude/CLAUDE.md`，修改时保留其中原有无关规则）。仓库既有规范和外部技能只引用路径、名称与参数，不复制全文。不编造主机名、路径或命令；局部适用的规则在开头注明适用条件；配置完成后沿入口文件逐个确认相关环节都能读到所需指令。
- **插件写法**：插件存放在 `stages/<id>/plugins/*.md`，与 `STAGE.md` 冲突时以插件为准；跨环节共享的做法写在一处，其他环节引用。添加模板后须连同花括号替换全部 `{{…}}`（避免未填写模板直接生效；缺失信息先向用户确认）。
- **常用插件**：远程构建前确认远端目录专用于构建且同步会删除清单外文件；同时存在远程编译与测试时（除非限定仅开发使用），在开发环节填写 `development/remote-build.md` 并在测试环节引用，确认两者同主机、同目录及各自命令。评审与合并规则使用 `common/skills.md`、`review/external-reviewer.md`、`merge/policy.md`，写明调用顺序和合并条件；沿用工具默认设置时明确写出，不臆测参数。

## 界面、同步与安全

- **网页编辑器**：`serve` 需在后台启动，返回的随机令牌等同写权限，仅交付用户。用户调整完成、手工修改或切换任务前立即停止服务使令牌失效；其他会话保存后，旧页面提交会被拒绝，须刷新后重试。跨机访问只能走同端口 SSH 转发（`serve --port 8765` 配合 `ssh -L 127.0.0.1:8765:127.0.0.1:8765 <主机>`），异端口会因 `Host` 校验不匹配而被拒绝；不要暴露到 `127.0.0.1` 以外。
- **指引块同步**：`sync` 写入的固定指引块不含流程正文，因此修改流程后无需重跑 `sync`。若默认目标文件软链出仓库，停止并提示用户。指引块按项目约定提交后其他工作树才会生效；在未初始化 `devflow` 的机器上，因本机入口文件不存在，指引块会静默跳过。
- **安全边界**：绝不推送 `_local/devflow`，不使用 `--no-verify` 或 `git send-pack` 绕过本地推送保护（两者会跳过 `pre-push` 校验，`age` 加密仅作第二道防线）；不将工作副本、生成入口或密钥文件及其内容写入 Git 跟踪文件；不手工编辑 `published/` 与生成的 `AGENTS.md`。

## 汇报与故障排查

- **面向用户的表达**：`status` 显示无问题即完成。沟通时使用“环节”“插件”“未通过时回到哪里”“完成后等你确认”“密钥文件”，除非用户追问，不提及 `tar`、`age`、`refs` 等实现细节。
- **初始化汇报**：列出已启用环节表与任务类型表（含确认点与回退目标）、未转移的职责、新增插件、沿用模板的环节（并询问是否停用）、指引块与工作树同步情况、密钥文件路径（提醒备份且勿入库，丢失后无法恢复历史快照），以及仍在运行的网页界面地址。
- **后续修改汇报**：只汇报本次改动、更新后的环节表与任务类型表、停用环节未转移的职责，以及运行中的网页界面地址。
- **常见故障**：
  - 未保存修改或入口漂移：与用户确认后运行 `save` 或 `load --force`。
  - 新会话未遵循流程：运行 `status` 检查指引块与入口一致性，并确认含指引块的提交已合入该工作树分支。
  - 丢失密钥：先寻找原密钥，确需重建时按 [references/format.md#重建流程](references/format.md#重建流程) 处理。
  - 跨机复用：在新机器运行 `init` 后复制工作副本并执行 `save`。
