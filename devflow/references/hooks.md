# 外部推送钩子

`core.hooksPath` 指向 `.git` 外时，devflow 仅生成本机 `devflow/pre-push-guard`，待全工作树与裸仓保护通过后 `init` 才建分支。

1. 保留 `core.hooksPath`；经用户同意原样复制 [pre-push-wrapper](../assets/pre-push-wrapper) 为 `pre-push`（保留 LF 与可执行权限；任意自定义脚本不能通过这项静态检查）。
2. 已有钩子时确认 `pre-push.original` 未占用，改名保留权限后再原子替换 `pre-push`。依赖 `$0` 的 POSIX 分派器（如 Husky）末尾追加（Bash 换 `bash`）：

```sh
exec sh -c '. "$0.original"' "$0" "$@"
```

   不依赖 `$0` 的钩子追加 `exec "$(dirname "$0")/pre-push.original" "$@"`；会自动重建钩子的工具须同步维护，验证时确认原钩子仍能拒绝不合规的普通推送。
3. 重跑 `init`（已初始化跑 `guard`）；`status` 静态验包装前缀、保护脚本与权限，再用临时裸仓 + `git push --dry-run` 逐工作树验证普通分支放行、流程分支被拒；新增工作树或改钩子后推送前复跑 `status`。
