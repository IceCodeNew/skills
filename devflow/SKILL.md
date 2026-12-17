---
name: devflow
description: "Sets up and edits a repository's private development workflow: stages, failure loops, per-stage plugins, an age-encrypted never-pushed local branch, and a no-JS flowchart editor. Use when every agent session in a repo should follow one shared process or when changing its stages/plugins. Not for single-task planning or CI configuration."
when_to_use: "开发流程, 项目开发流程, 初始化开发流程, 修改开发流程, 调整开发流程, 开发规范, 每次都要讲一遍怎么开发, 跨会话共享流程, 新会话自动遵循流程, 流程图, 低代码, 图形界面调整流程, 环节, 环节插件, 需求澄清, 方案设计, 流水线监控, 失败回到哪个环节, 远程编译机, 加密分支, 不推送的分支, 同步到 AGENTS.md, devflow, development workflow, dev process, project workflow, workflow editor, workflow template, stage plugins, failure loop, share a process across sessions, encrypted local branch, never-pushed branch, sync AGENTS.md"
dispatch_intent: "Initialize or change a repository's private development workflow, its stage plugins and failure loops, preview it as a flowchart, and point agent instruction files at it"
---

# devflow：项目私有开发流程

为当前 git 仓库建立跨工作树共享的私有开发流程：历史快照以 age 加密存于不推送的本地分支 `_local/devflow`，通过无 JS 网页预览和编辑。目录结构与校验见 [references/format.md](references/format.md)。

## 完成标准与汇报

- 完成标准：`status` 显示分支、工作副本、入口文件、指引块和推送保护均正常（外部钩子按 [references/hooks.md](references/hooks.md) 验证），无待修正问题且配置符合要求。
- 初始化后汇报：启用环节表（含确认点、回退目标）、任务类型表、停用环节未转移的职责、新增插件及环节、未提及但沿用模板启用的环节（问是否停用）、指引块写入文件与工作树、密钥文件位置（提醒备份且勿入库）、运行中的界面地址。后续修改只报本次改动、更新后的两张表、停用未转移职责与运行中界面地址。
- 对非技术用户使用“环节”“插件”“密钥文件”，除非追问不提 tar/age/refs。

## 命令

运行 `python3 <本技能目录>/scripts/devflow.py <命令>`（需 Python ≥3.10、git ≥2.31、age）：

| 命令 | 作用 |
| --- | --- |
| `init [--identity <文件>]` | 检查推送保护后用模板初始化并加密提交；密钥须在仓外，默认 `~/.config/devflow/age-identity.txt` |
| `status` | 检查分支、工作副本、入口文件、指引块、推送保护与问题 |
| `serve [--port <端口>]` | 在 `127.0.0.1` 启动带随机令牌的编辑界面，运行至停止 |
| `edit -- <命令>` | 在仓库写锁内以工作副本为 cwd 执行命令，成功后自动校验保存 |
| `save` / `guard` | 校验并更新入口（有变则提交新快照） / 重装推送保护钩子 |
| `add-plugin --stage <id> --template <目录/文件.md>` | 复制插件模板到指定环节 |
| `load [--rev <版本>] [--force]` | 恢复指定快照到工作副本并保存为新版本 |
| `sync [--file <文件>]` | 幂等写入固定指引块至根 `AGENTS.md` 及已有 `CLAUDE.md`/`.claude/CLAUDE.md`（或 `--file`） |

## 工作流：初始化与修改

1. **初始化**：先跑 `status`（已有分支则转修改）→ 跑 `init`（自定义密钥传 `--identity`，勿改 `HOME`；缺 age 在授权内安装验证；外部钩子按 [references/hooks.md](references/hooks.md) 处理）→ 扫描仓库 `AGENTS.md`/`CONTRIBUTING`/README/CI/Makefile/package.json，将剩余决策一次列出并附选项（停用环节与任务类型、确认点、合并规则、评审技能与外部工具）→ 按回答调整（需要性能基准/产物验证则启用并加入任务类型；不要的停用、未提的保留、模板外的新增；用户自调则启 `serve`）→ 跑 `sync`（按项目约定提交指引块）与 `status` 后汇报。
2. **修改流程**：先跑 `status`（有未保存改动/漂移/问题先确认处理）→ 用 `edit -- <命令>`（如 `edit -- python3 -I -`）在写锁内读改写工作副本（勿嵌套调用 devflow 或执行插件正文）→ 校验失败先修再存，成功后汇报。
   - **停用环节**：先查其说明和插件未被承担的职责再设 `enabled: false`（文件保留）。
   - **回退目标**：`on_failure` 设为前置已启用环节 id 或 `null`（本环节内处理，如评审小修不回开发）；确认目标环节能复现退回原因，不能则建议加插件。
   - **职责边界**：跨项目个人规则留用户级配置（如 `~/.claude/CLAUDE.md`，保留原有无关规则）；仓库已有规则只引用不复制；仅本项目专有且未入库的要求写入插件。

## 插件、界面与同步

- **插件**：置于 `stages/<id>/plugins/*.md`，首行 `# 标题` 为显示名，冲突时覆盖 `STAGE.md`；局部适用在开头注明，跨环节共享一处写全、他处引用。模板位于 `assets/plugins/`，必须替换全部 `{{…}}`（否则 `save` 拒绝），缺失信息向用户确认，禁止编造。
  - **远程构建**：确认远端目录专用于编译并提醒同步会删清单外文件；开发环节填 `development/remote-build.md`，测试环节引用之，核对同主机、同目录及各自命令。
  - **评审与合并**：分用 `common/skills.md`、`review/external-reviewer.md`、`merge/policy.md` 写明顺序与合并条件，默认设置写明采用默认值。
- **界面**：后台启 `serve`，令牌仅交用户本人；与 `edit` 共用写锁，旧页提交会被拒；手工改前先停 `serve`，结束或切任务时停掉。远程访问须两端同端口 SSH 转发（如 `ssh -L 127.0.0.1:8765:127.0.0.1:8765 <主机>`）。
- **同步**：指引块不含流程内容，改流程无需重跑；默认目标经符号链接指向工作树外则停止，仅在用户明确指定时用 `--file`（如 `CLAUDE.local.md` 或用户级文件）；随项目提交后才对其他工作树生效。

## 硬性规则与排障

- 禁止推送 `_local/devflow`，禁止 `--no-verify` 或 `git send-pack` 绕过钩子；禁止把流程目录、入口或密钥写入被跟踪文件；禁止直接改入口文件；禁止将 `serve` 暴露到 `127.0.0.1` 外。
- 外部 `core.hooksPath` 见 [references/hooks.md](references/hooks.md)；`load` 未保存改动按需 `save` 或 `--force`；入口漂移跑 `save`；重建或丢密钥（工作副本仍明文）见 [references/format.md#重建流程](references/format.md#重建流程)；跨机迁移在新机 `init` 后复制工作副本并 `save`。
