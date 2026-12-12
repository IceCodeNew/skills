# 提交与 PR 约定

- 提交身份：作者和提交者的邮箱使用 `{{邮箱，例如 12345+name@users.noreply.github.com}}`。推送因邮箱隐私限制被拒时，改写本次任务的提交的作者和提交者邮箱后重新推送，不要自行编造邮箱。
- 改写已经推送的提交后，用 `git push --force-with-lease` 推送，不用 `--force`。
- PR 标题：{{例如 英文祈使句，说明这次改动做了什么}}
- PR 描述：{{例如 英文，包含 Summary 和 Test plan 两节，Test plan 列出实际运行的命令和结果}}
- PR 状态：{{例如 创建非草稿 PR}}
