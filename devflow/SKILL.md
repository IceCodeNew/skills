---
name: devflow
description: "Sets up and edits the private development workflow of the current git repository: stages from requirements to CI monitoring, where each failure returns, per-stage plugin files, an age-encrypted local branch that is never pushed, and a no-JavaScript flowchart editor. Use when the user wants every new agent session in a repository to follow one process without explaining it again, or asks to change its stages or plugins. Not for planning a single task or configuring CI pipelines."
when_to_use: "开发流程, 项目开发流程, 初始化开发流程, 修改开发流程, 调整开发流程, 开发规范, 每次都要讲一遍怎么开发, 跨会话共享流程, 新会话自动遵循流程, 流程图, 低代码, 图形界面调整流程, 环节, 环节插件, 需求澄清, 方案设计, 流水线监控, 失败回到哪个环节, 远程编译机, 加密分支, 不推送的分支, 同步到 AGENTS.md, devflow, development workflow, dev process, project workflow, workflow editor, workflow template, stage plugins, failure loop, share a process across sessions, encrypted local branch, never-pushed branch, sync AGENTS.md"
dispatch_intent: "Initialize or change a repository's private development workflow, its stage plugins and failure loops, preview it as a flowchart, and point agent instruction files at it"
---

# devflow：项目私有开发流程

devflow 为当前 git 仓库建立一套开发流程，让以后的每个会话都按它工作，用户不必在每个会话里重新交代。流程由环节组成，每个环节有一份说明文件和任意多个插件文件。流程加密保存在一个不会被推送的本地分支上；用户在一个只用 HTML 和 CSS 的网页上预览和调整流程。

## 目标与完成标准

- 结果：当前仓库有一套符合用户要求的开发流程，新会话在该仓库的任何工作树中开始任务前都会读取它。
- 完成标准：
  - `status` 显示流程分支存在、工作副本与分支一致、入口文件与流程目录一致、指引块已写入、推送保护已安装、没有待修正的问题。
  - 启用的环节、每个环节的确认点和回退目标、各环节的插件与用户的要求一致。

初始化之后，汇报以下内容：

- 用表格列出启用的环节，以及每个环节完成后是否等待用户确认、未通过时回到哪里。
- 停用的环节，以及其中没有被其他启用环节承担的职责。
- 添加的插件，以及插件所在的环节。
- 用户没有提到、按模板保留启用的环节，并询问是否停用。
- 指引块写进了哪个文件。
- 密钥文件的位置。提醒用户备份这个文件，不要放进任何仓库；丢失后，流程的历史版本无法恢复。
- 编辑界面仍在运行时，界面的地址。

之后每次修改流程，只汇报本次的改动、修改后的环节表格、停用环节时没有被承担的职责，以及仍在运行的编辑界面的地址。

用户可能没有技术背景。向用户描述时使用“环节”“插件”“未通过时回到哪里”“完成后等你确认”这类说法，把 age 身份文件称为“密钥文件”；除非用户问起，不提 tar、age、refs 等实现细节。

## 存放位置

`<git 公共目录>` 指 `git rev-parse --path-format=absolute --git-common-dir` 的输出。同一仓库的所有工作树共用这个目录，所以任何工作树中的会话读到的都是同一份流程。

| 位置 | 内容 | 加密 | 推送 |
| --- | --- | --- | --- |
| 本地分支 `_local/devflow` | 流程目录的历史版本。每个版本是一个用 age 加密的 tar 包 | 是 | 否。pre-push 钩子拒绝推送 |
| `<git 公共目录>/devflow/workflow/` | 流程目录（工作副本）：`flow.json`、各环节的 `STAGE.md` 和插件 | 否 | 否。位于 `.git` 内，不属于任何提交 |
| `<git 公共目录>/devflow/AGENTS.md` | 入口文件：由 `save` 根据流程目录生成，供会话读取，其中写有修改流程的命令 | 否 | 否 |
| age 身份文件，默认 `~/.config/devflow/age-identity.txt` | 解密用的私钥。同一台机器上的所有仓库可以共用一个 | 否 | 否。不要放进任何仓库 |
| agent 说明文件中的指引块 | 让会话读取入口文件的固定文字，不含流程内容 | 否 | 取决于文件所在位置 |

## 命令

脚本是本技能目录下的 `scripts/devflow.py`，只使用 Python 标准库，需要 Python 3.10 及以上版本、git 2.31 及以上版本和 age。版本不满足或缺少 age 时，脚本报错并说明原因。在项目仓库内运行：

```bash
python3 <本技能目录>/scripts/devflow.py <命令>
```

| 命令 | 作用 |
| --- | --- |
| `init [--identity <身份文件>]` | 用完整模板初始化流程，加密提交到本地分支，并安装推送保护。身份文件默认是 `~/.config/devflow/age-identity.txt`，存在时沿用，不存在时新建 |
| `status` | 显示流程分支、工作副本、入口文件、指引块、推送保护和待修正的问题 |
| `serve [--port <端口>]` | 在 127.0.0.1 上启动编辑界面，输出带随机令牌的地址，一直运行到被停止 |
| `save` | 校验流程目录，重新生成入口文件；内容有变化时加密提交新版本 |
| `add-plugin --stage <环节 id> --template <模板>` | 把插件模板复制到该环节的插件目录，文件名沿用模板的文件名 |
| `load [--rev <版本>] [--force]` | 把流程分支上的某个版本恢复到流程目录，并作为新版本保存 |
| `guard` | 重新安装推送保护钩子 |
| `sync --file <说明文件>` | 在 agent 说明文件中写入指引块，并记录该文件供 `status` 检查。重复运行不会重复写入 |

## 初始化

1. 运行 `status`。流程分支已存在时，转到“修改流程”。
2. 运行 `init`。用户指定了已有的 age 身份文件时，用 `--identity <路径>` 传入；路径由脚本展开，不要在命令中临时改写 `HOME`。缺少 age 时 `init` 报错；请用户安装 age（例如 `brew install age` 或 `sudo apt install age`）后再运行。
3. 推送保护没有装上时，`init` 仍会加密保存流程，但以非零状态退出并说明原因。这时按“常见问题”处理，处理完之前不算初始化完成。
4. 调整模板：
   - 用户在请求中已经描述了想要的流程时，按“修改流程”修改文件，不必启动界面。
   - 用户没有描述流程，或者要求在界面上调整时，按“编辑界面”启动 `serve`，请用户停用用不着的环节、设置每个环节未通过时回到哪里，并添加插件。
5. 按“同步到 agent 说明文件”写入指引块。
6. 运行 `status`，按“目标与完成标准”汇报。

完整模板包含七个环节：需求澄清、方案设计、开发、测试、代码评审、推送与流水线监控、交付。测试、代码评审、推送与流水线监控未通过时回到开发；方案设计未通过时回到需求澄清；需求澄清和方案设计完成后等待用户确认。开发环节负责提交改动；推送与流水线监控环节在推送前检查待推送的提交中有没有密钥和个人信息。

用户描述的流程与模板不同时，把描述中的每个阶段对应到模板环节：

- 用户明确说不需要的环节，停用。
- 用户没有提到的环节，保留启用，在汇报中列出并询问是否停用。
- 模板中没有的阶段，新增环节。

## 修改流程

1. 运行 `status`。报告未保存的修改、入口文件不一致或待修正的问题时，先告诉用户，确认如何处理后再继续。
2. 按下表修改流程目录中的文件。文件格式和校验规则见 [references/format.md](references/format.md)。
3. 运行 `save`。`save` 报告问题时，入口文件和流程分支都保持原样；逐条修正后再运行 `save`。
4. 按“目标与完成标准”汇报本次修改。

| 用户的要求 | 修改 |
| --- | --- |
| 去掉某个环节 | 先阅读该环节的说明文件和插件，找出其他启用环节没有承担的职责，再把该环节的 `enabled` 改为 `false`。汇报时列出这些职责，并建议移到哪个环节。说明和插件保留，之后可以重新启用 |
| 某个环节未通过时回到哪里 | 把 `on_failure` 设为排在它前面、已启用的环节 id；设为 `null` 表示在本环节内处理。然后阅读目标环节的说明文件和插件，确认它能处理退回的失败，例如从流水线退回“测试”时，测试环节要能复现流水线中的失败。不能处理时，建议为目标环节添加插件 |
| 某个环节完成后等用户确认 | 把 `confirm` 改为 `true` |
| 改变某个环节的通用做法 | 编辑 `stages/<id>/STAGE.md` |
| 补充本项目特有的做法 | 用 `add-plugin` 从模板添加插件后填写，或者在 `stages/<id>/plugins/` 下直接新增、修改、删除插件，见“环节插件” |
| 增加模板中没有的环节 | 在 `flow.json` 的相应位置加入新环节，并创建 `stages/<id>/STAGE.md` |
| 某类任务只经过部分环节 | 在 `flow.json` 的 `routes` 中增加或修改任务类型，列出这类任务经过的环节 |
| 回到之前的版本 | 用 `git log _local/devflow` 找到版本，运行 `load --rev <版本>` |

## 环节插件

插件是一个 Markdown 文件，补充或修改某个环节的做法，例如在远程编译机上编译，或者在本环节调用指定的技能。会话进入一个环节时，读取该环节的全部插件；插件与环节说明冲突时，以插件为准，入口文件中写有这条规则。插件文件的第一行 `# 标题` 是插件名称。

插件只对所在的环节生效。同一种做法用于多个环节时，在每个环节各放一份，修改时同步修改每一份。例如远程编译机通常同时用于“开发”和“测试”；只放在“开发”时，“测试”环节仍在本机运行测试。

`assets/plugins/` 中有以下插件模板。`add-plugin` 和界面的“从模板添加插件”都可以把任意模板放进任意环节；界面中，建议放入本环节的模板排在前面。

| 模板 | 建议放入的环节 | 内容 |
| --- | --- | --- |
| `common/skills.md` | 任意环节 | 本环节要调用的技能及调用时机 |
| `common/commands.md` | 任意环节 | 项目的构建、测试和 Lint 命令 |
| `design/design-doc.md` | 方案设计 | 设计文档的存放位置和结构 |
| `development/remote-build.md` | 开发、测试 | 用 SSH 和 rsync 在远程机器上编译和测试 |
| `testing/services.md` | 测试 | 测试所需服务的启动和停止命令 |
| `review/checklist.md` | 代码评审 | 项目特有的评审检查项 |
| `ci/github-actions.md` | 推送与流水线监控 | 用 `gh` 跟踪 GitHub Actions 的运行 |

模板中的 `{{…}}` 是待填写的内容，同一项内容可能出现在多处，每一处都要替换。说明或插件中还有 `{{…}}` 时，`save` 拒绝保存，避免会话按未填写的模板工作。把用户给出的信息填进对应位置；缺少的信息向用户询问，不要编造主机名、路径或命令。

添加远程编译机插件前，向用户确认远程目录专用于编译：每次同步都会删除该目录中本机没有、也没有被 `.gitignore` 忽略的文件。

## 编辑界面

- 在后台启动 `serve`，从输出中读取地址交给用户。地址中的令牌等同于编辑权限，只交给用户本人。
- 界面每次打开都读取流程目录的最新内容，所以 `serve` 运行期间也可以直接修改文件并运行 `save`。用户在这次修改之前打开的页面上提交时，界面拒绝这次提交并显示最新内容，已保存的修改不会被覆盖。
- 用户说调整完毕后，停止 `serve`，运行 `status` 并汇报。用户转去其他任务时，也停止本会话启动的 `serve`；进程停止后，地址中的令牌随之失效。
- 用户需要从另一台机器打开界面时，使用 SSH 端口转发，并让两端使用同一端口：例如以 `--port 8765` 启动 `serve`，在用户的机器上运行 `ssh -L 8765:127.0.0.1:8765 <主机>`。端口不同时，界面会因为 Host 不匹配而拒绝访问。

## 同步到 agent 说明文件

`sync --file <说明文件>` 写入一段固定的指引块。指引块要求会话在开始任务前检查 `<git 公共目录>/devflow/AGENTS.md`，存在时读取并按它工作。指引块不含流程内容，所以修改流程后不需要再次运行 `sync`。

默认写入当前 agent 的用户级说明文件：Claude Code 是 `~/.claude/CLAUDE.md`，Codex 是 `~/.codex/AGENTS.md`。用户级文件不属于任何仓库，并且对本机所有项目的所有工作树生效；在没有 devflow 的仓库中，指引块不起作用。每个仓库初始化时都运行一次 `sync`：文件中已有指引块时不会重复写入，`status` 也会开始检查这个文件。

用户明确要求写进项目的 `AGENTS.md` 或 `CLAUDE.md` 时，才写入项目文件。写入前告知用户：该文件会随项目提交和推送，团队成员会看到这段指引，但看不到流程内容。

## 硬性规则

- 不推送 `_local/devflow`，也不用 `git push --no-verify` 或 `git send-pack` 绕过推送保护：这两种方式不运行 pre-push 钩子。age 加密是推送保护失效时的第二道防线，不能代替推送保护。
- 不把流程目录、入口文件或身份文件中的内容复制进仓库中被跟踪的文件。
- 不直接修改入口文件。修改流程目录，然后运行 `save`。
- 不通过反向代理或监听 0.0.0.0 的转发把编辑界面开放到 127.0.0.1 以外。需要远程访问时，按“编辑界面”使用 SSH 端口转发。

## 常见问题

| 现象 | 处理 |
| --- | --- |
| 推送保护未安装，原因是 core.hooksPath 指向 `.git` 以外的目录 | 项目用 husky 等工具管理钩子，或者用户设置了全局钩子目录。请用户选择：在该钩子目录的 pre-push 钩子开头调用 `<git 公共目录>/devflow/pre-push-guard "$@"`；或者取消 core.hooksPath 后运行 `guard`。在此之前，流程内容仍然加密，意外推送时远端只能看到分支名、版本数、保存时间和密文 |
| `load` 提示有未保存的修改 | 运行 `status` 查看。修改需要保留时运行 `save`；用户确认可以丢弃时加 `--force` |
| `status` 报告入口文件与流程目录不一致 | 入口文件被手动修改过，或者本技能的目录移动过，入口文件中修改流程的命令随之失效。运行 `save` 重新生成 |
| 需要重新初始化，例如身份文件用错了 | 先备份流程目录中需要保留的文件，然后运行 `git branch -D _local/devflow`、`git config --local --remove-section devflow`，并删除 `<git 公共目录>/devflow/`。再运行 `init`，把备份的文件复制回流程目录，运行 `save` |
| 身份文件丢失 | 流程分支上的版本无法再解密，但流程目录仍是明文。按“需要重新初始化”处理 |
| 在另一台机器上使用同一套流程 | 流程分支只在本机。在另一台机器上运行 `init`，把本机流程目录中的文件复制过去，再运行 `save` |
| 会话没有按流程工作 | 运行 `status`，确认指引块写在该 agent 实际加载的说明文件中，并且入口文件与流程目录一致 |
