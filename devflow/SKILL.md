---
name: devflow
description: "Sets up and edits the private development workflow of the current git repository: stages from requirements to CI monitoring, where each failure returns, per-stage plugin files, an age-encrypted local branch that is never pushed, and a no-JavaScript flowchart editor. Use when the user wants every new agent session in a repository to follow one process without explaining it again, or asks to change its stages or plugins. Not for planning a single task or configuring CI pipelines."
when_to_use: "开发流程, 项目开发流程, 初始化开发流程, 修改开发流程, 调整开发流程, 开发规范, 每次都要讲一遍怎么开发, 跨会话共享流程, 新会话自动遵循流程, 流程图, 低代码, 图形界面调整流程, 环节, 环节插件, 需求澄清, 方案设计, 流水线监控, 失败回到哪个环节, 远程编译机, 加密分支, 不推送的分支, 同步到 AGENTS.md, devflow, development workflow, dev process, project workflow, workflow editor, workflow template, stage plugins, failure loop, share a process across sessions, encrypted local branch, never-pushed branch, sync AGENTS.md"
dispatch_intent: "Initialize or change a repository's private development workflow, its stage plugins and failure loops, preview it as a flowchart, and point agent instruction files at it"
---

# devflow：项目私有开发流程

为当前 git 仓库建立跨工作树共享的私有开发流程，使后续每个会话自动按同一套环节和插件执行。流程历史以 age 加密存于不推送的本地分支 `_local/devflow`，并提供无 JavaScript 的网页编辑器。

- 编辑 `flow.json`、插件命名/校验规则、加密快照结构或重建流程前，阅读 [references/format.md](references/format.md)。
- 遇到 `core.hooksPath` 指向 `.git` 之外的外部推送钩子时，按 [references/hooks.md](references/hooks.md) 接入并验证。

## 存放位置

`<git 公共目录>` 为 `git rev-parse --path-format=absolute --git-common-dir` 的输出；同一仓库的所有工作树共用该目录，因此各工作树读到同一份流程。

| 位置 | 内容 | 加密 | 推送 |
| --- | --- | --- | --- |
| 本地分支 `_local/devflow` | 流程历史快照（age 加密 tar 包） | 是 | 否（pre-push 拦截） |
| `<git 公共目录>/devflow/workflow/` | 流程工作副本（`flow.json`、`STAGE.md` 与插件） | 否 | 否（位于 `.git` 内） |
| `<git 公共目录>/devflow/published/` 与 `AGENTS.md` | `save` 生成的发布副本与入口文件，勿手工修改 | 否 | 否 |
| age 身份文件（默认 `~/.config/devflow/age-identity.txt`） | 解密私钥，本机多仓库可共用 | 否 | 否（须在仓库外） |
| 根 `AGENTS.md` 及已有 `CLAUDE.md`/`.claude/CLAUDE.md` 指引块 | 指向入口文件的固定文字，不含流程正文 | 否 | 是（随项目提交） |

## 完成标准与汇报

- **完成标准**：`status` 显示分支、工作副本、入口文件、指引块与推送保护均正常（外部钩子按 [references/hooks.md](references/hooks.md) 验证），无待修正问题，且启用环节、确认点、回退路径与插件符合用户要求。
- **初始化汇报**：启用环节表（含确认点与回退目标）、任务类型表、停用环节中未被承担的职责、新增插件与所在环节、未提及但沿用模板启用的环节（询问是否停用）、指引块写入的文件与工作树、密钥文件位置（提醒备份且勿入库，丢失后无法恢复历史快照），以及仍在运行的编辑界面地址。
- **后续修改汇报**：仅汇报本次改动、更新后的环节表与任务类型表、停用环节未转移的职责，以及运行中的界面地址。
- **沟通术语**：用户可能没有技术背景，面向用户统一称“环节”“插件”“未通过时回到哪里”“完成后等你确认”“密钥文件”，除非追问不提 tar、age、refs 等实现细节。

## 命令

在项目仓库内运行 `python3 <本技能目录>/scripts/devflow.py <命令>`（仅用 Python 标准库，需 Python ≥3.10、git ≥2.31 与 `age`）：

| 命令 | 作用 |
| --- | --- |
| `init [--identity <路径>]` | 检查所有工作树推送保护后用模板初始化并加密提交；密钥须位于仓库外 |
| `status` | 检查分支、工作副本、入口文件、指引块、推送保护与待修正问题 |
| `serve [--port <端口>]` | 在 `127.0.0.1` 启动带随机令牌的编辑界面，运行至停止 |
| `edit -- <命令>` | 在仓库写锁内以工作副本为工作目录执行命令，成功后自动校验并保存 |
| `save` / `guard` | 校验并更新入口（有变则加密提交新快照） / 重装推送保护钩子 |
| `add-plugin --stage <id> --template <目录/文件.md>` | 复制 `assets/plugins/` 下的模板到指定环节，沿用原文件名 |
| `load [--rev <版本>] [--force]` | 恢复指定历史版本到工作副本并保存为新版本 |
| `sync [--file <路径>]` | 幂等写入固定指引块至根 `AGENTS.md` 及已有 `CLAUDE.md`/`.claude/CLAUDE.md`（或指定路径） |

## 初始化

1. 运行 `status`；若流程分支已存在，转到“修改流程”。
2. 运行 `init`：指定已有密钥时传 `--identity <路径>`（脚本自行展开，勿临时改写 `HOME`）；缺 `age` 时在授权范围内安装并验证 `age` 与 `age-keygen`。若因外部钩子失败，按 [references/hooks.md](references/hooks.md) 处理后重试（新增工作树或改钩子后推送前重跑 `status`）。
3. 扫描仓库已有规则（`AGENTS.md`、`CONTRIBUTING`、README、CI、Makefile、package.json），将仍需用户决定的问题一次列出并附候选答案（不重复问用户已说明的项）：停用的任务类型和环节、确认点、合并规则（是否自动合并及方式）、评审技能与外部评审工具。
4. 按回答修改流程（以当前 `flow.json` 和 `STAGE.md` 为准）：项目需要性能基准或发布产物时启用「性能与产物验证」并加入适用任务类型；明确不需要的环节停用，未提及的保留原状态，模板外的新增环节并加入任务类型。用户希望自行在网页调整时按“编辑界面”启动 `serve`。
5. 按“同步指引块”运行 `sync`，再跑 `status` 并按完成标准汇报。

## 修改流程

1. 先运行 `status`；若存在未保存修改、入口不一致或待修正问题，先向用户说明并确认处理方式。
2. 通过 `edit -- <命令>`（如 `edit -- python3 -I -`）在写锁内读最新文件再修改，完成写入后退出；不要嵌套调用 `devflow.py`，也不要从插件正文提取命令执行。格式与校验规则见 [references/format.md](references/format.md)。
3. 校验未通过时检查工作副本并修正后重存，保存成功后按要求汇报。

| 需求 | 修改做法 |
| --- | --- |
| 停用环节 | 先读其 `STAGE.md` 与插件，找出未由其他启用环节承担的职责再设 `enabled: false`（文件保留以便重启用），汇报并建议转移目标 |
| 调整回退目标 | 将 `on_failure` 设为前置已启用环节 id 或 `null`（本环节内处理，如评审小修不回开发重跑全套测试）；核对目标环节能复现退回失败，否则建议补充插件 |
| 设确认点 / 改通用做法 / 加环节 / 改路由 | 改 `confirm: true` / 改 `stages/<id>/STAGE.md` / 更新 `flow.json` 并建 `STAGE.md` / 更新 `routes` |
| 补充项目特有做法 / 回退版本 | 用 `add-plugin` 或在 `stages/<id>/plugins/` 维护插件 / `git log _local/devflow` 后运行 `load --rev <版本>` |

### 项目做法与个人规则

流程只记录本项目需要补充且仓库未写明的做法（如评审技能、合并规则、远程编译机），避免重复配置导致多处漂移：

- 跨项目个人规则（回复语言、通用注释与测试要求）属于用户级文件（如 `~/.claude/CLAUDE.md`，修改时保留其中原有无关规则），不写入单仓流程，以免各仓库各存一份难以同步。
- 仓库内已写明的约定只引用文件路径与章节；现有技能已定义的流程只写调用时机与项目参数。

## 环节插件

插件存于 `stages/<id>/plugins/*.md`，冲突时覆盖 `STAGE.md`。局部适用时在开头注明条件；跨环节共享的做法只在一处写全，其余环节引用。从 `assets/plugins/`（`common/` 或对应环节目录）选模板或直接编写；模板中所有 `{{…}}` 占位符须全部替换（否则 `save` 拒绝保存，防止会话按未填写模板工作），缺失信息向用户询问，不要编造主机名、路径或命令。配置后沿入口文件逐个确认相关环节都能读到所需指令：

- **远程构建**：确认远端目录专用于编译，并提醒同步会删除清单外文件（含旧产物）。用户同时给出编译和测试命令时，除非限定仅开发使用，否则在开发环节填写 `development/remote-build.md`，并在独立测试环节引用之，确认同主机、同目录及各自命令。
- **评审与自动合并**：按职责使用 `common/skills.md`、`review/external-reviewer.md` 与 `merge/policy.md` 写明顺序和合并条件；沿用工具默认设置时明确写出，不臆测参数。

## 编辑界面与同步

- **编辑界面**：后台启动 `serve`，令牌等同写权限，仅交给用户本人。界面与 `edit` 共用写锁，其他会话保存后旧页面提交会被拒绝，须刷新；手工改文件前先停 `serve`，用户调完或切换任务后立即停止使令牌失效。跨机访问须用两端同端口 SSH 转发（如 `serve --port 8765` 配 `ssh -L 127.0.0.1:8765:127.0.0.1:8765 <主机>`），否则会因 Host 不匹配被拒。
- **同步指引块**：`sync` 更新根 `AGENTS.md` 及已有 `CLAUDE.md`/`.claude/CLAUDE.md`（因为项目有 `CLAUDE.md` 时 Claude Code 默认不读 `AGENTS.md`）。指引块不含流程内容，修改流程无需重跑；按项目约定提交后其他工作树才会生效（未初始化 devflow 的机器上入口不存在，指引块静默跳过）。默认目标经符号链接指向工作树外时停止，仅在用户明确指定时用 `--file`（如本机 `CLAUDE.local.md` 或用户级说明文件，后者可能影响本机多个仓库）。

## 安全边界

- **保护私有分支**：不推送 `_local/devflow`，也不用 `git push --no-verify` 或 `git send-pack` 绕过钩子——两者都会跳过 pre-push 校验，而 age 加密仅作推送保护失效时的第二道防线。
- **不泄漏私有配置**：不把流程工作副本、入口文件或密钥内容复制进仓库被跟踪文件，也不直接编辑生成的入口文件（统一用 `edit` 修改以保持加密历史与入口同步）。
- **限制编辑界面暴露**：不通过反向代理或 `0.0.0.0` 转发把 `serve` 暴露到 `127.0.0.1` 之外，远程使用须走上述 SSH 端口转发。

## 常见问题

| 现象 | 处理 |
| --- | --- |
| `core.hooksPath` 指向 `.git` 外导致钩子未装 | 保留原目录与命令，按 [references/hooks.md](references/hooks.md) 接入并验证 |
| `load` 报有未保存改动 / 入口不一致 | 跑 `status` 确认：保留改动或修入口漂移跑 `save`，确认丢弃改动时用 `load --force` |
| 密钥用错或丢失需重建 | 工作副本仍为明文但历史快照不可解密，按 [references/format.md#重建流程](references/format.md#重建流程) 备份后重建 |
| 跨机器复用流程 | 新机运行 `init`，复制工作副本文件过去再跑 `save` |
| 新会话未遵循流程 | 跑 `status` 检查指引块与入口一致性，并确认含指引块的提交已合入该工作树分支 |
