# devflow 文件格式

本文说明流程目录中各个文件的格式、`save` 的校验规则和加密快照的结构。直接编辑流程目录时以本文为准。

## 目录结构

流程目录是 `<git 公共目录>/devflow/workflow/`，其中：

- `flow.json`：环节列表。
- `stages/<环节 id>/STAGE.md`：环节说明。
- `stages/<环节 id>/plugins/<插件名>.md`：环节插件，数量不限，可以没有。

以 `.` 开头的文件和目录不会被读取，也不会被保存。

## flow.json

顶层是一个对象，只有 `stages` 一个字段。`stages` 是环节列表，列表顺序就是环节的先后顺序。每个环节包含以下字段，缺一不可：

| 字段 | 类型 | 含义 |
| --- | --- | --- |
| `id` | 字符串 | 环节标识，以小写字母开头，只含小写字母、数字和连字符，最长 32 个字符。同时是 `stages/` 下的目录名 |
| `title` | 字符串 | 环节名称，显示在界面和入口文件中 |
| `summary` | 字符串 | 一句话简介 |
| `enabled` | 布尔值 | 是否启用。停用的环节不出现在入口文件和流程预览中 |
| `confirm` | 布尔值 | 完成后是否等待用户确认，再进入下一个环节 |
| `on_failure` | 字符串或 `null` | 未通过时回到的环节 id。`null` 表示在本环节内处理 |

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
  ]
}
```

## STAGE.md

环节说明是写给 agent 的 Markdown 文件。模板中的说明都按以下结构编写，新增环节时沿用：

- `## 目标`：这个环节要达到的结果。
- `## 做法`：编号步骤。
- `## 完成标准`：进入下一个环节之前必须满足的条件。
- `## 未通过的情形`：什么情况算未通过。回到哪个环节由 `flow.json` 中的 `on_failure` 决定，说明中不重复写。

## 插件

- 文件名由 Unicode 字母和数字（包括汉字）、连字符和下划线组成，不能以连字符或下划线开头，扩展名为 `.md`，不含扩展名最长 48 个字符。
- 第一行 `# 标题` 是插件名称，显示在入口文件和界面中。没有这一行时，用文件名作为名称。
- 入口文件按文件名顺序列出插件，会话按这个顺序阅读。
- 插件补充或修改所在环节的说明；两者冲突时，以插件为准。
- 插件只对所在的环节生效。同一种做法用于多个环节时，在每个环节各放一份。

## 待填写标记

`{{` 和 `}}` 之间的文字是待填写的内容，例如 `{{SSH 主机别名，例如 build-box}}`。填写时连同两侧的花括号一起替换。同一项内容出现在多处时，每一处都要替换。

## 校验规则

`save` 在以下情况下拒绝保存，入口文件和流程分支都保持原样：

- `flow.json` 不是有效的 JSON，或者缺少字段、字段类型不对。
- 环节 id 不符合格式，或者有重复。
- 环节名称为空。
- 环节缺少 `STAGE.md`。
- 没有任何启用的环节。
- 已启用环节的 `on_failure` 指向的环节不在它之前，或者没有启用。
- 已启用环节的说明或插件中还有待填写标记。

## 加密快照

流程分支 `_local/devflow` 上的每个提交只包含一个文件 `workflow.tar.age`：流程目录打成的 tar 包，用 age 公钥加密。提交的作者和提交者固定为 `devflow <devflow@localhost>`，提交时间使用 UTC，提交信息固定为 `devflow snapshot`。所以分支意外推送时，远端能看到分支名、版本数、各版本的保存时间和密文长度，看不到流程内容、用户的姓名、邮箱和所在时区。

仓库的 git 配置中保存以下设置，`git config --local --remove-section devflow` 一次删除全部：

- `devflow.identity`：age 身份文件的路径。
- `devflow.recipient`：由身份文件导出的 age 公钥。
- `devflow.pointer`：`sync` 写入过指引块的说明文件，可以有多个。`status` 检查这些文件中的指引块。

手动查看某个版本中的文件：

```bash
git cat-file blob <版本>:workflow.tar.age | age --decrypt --identity <身份文件> | tar -tv
```

未设置 core.hooksPath 时，推送保护钩子位于 `<git 公共目录>/hooks/pre-push`。它拒绝推送流程分支，也拒绝以其他名称推送流程分支上的提交。安装时如果已有 pre-push 钩子，原钩子改名为 `pre-push.devflow-chained`，并在检查通过后照常运行。
