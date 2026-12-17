# 外部推送钩子

`core.hooksPath` 指向 Git 公共目录外时，devflow 仅在本机生成 `devflow/pre-push-guard`；在所有工作树及共用裸仓库通过保护检查前，`init` 拒绝创建流程分支。

1. 保留原钩子配置。经用户同意，原样复制 [pre-push-wrapper](../assets/pre-push-wrapper) 为 `pre-push`（保留 LF 与可执行权限）。
2. 若已有 `pre-push`，确认同目录无 `pre-push.original` 后保留原脚本为该名，准备完包装脚本再原子替换 `pre-push`。对 Husky 等依赖 `$0` 的 POSIX 分派器在末尾追加（需 Bash 则换 `bash`）：

```sh
exec sh -c '. "$0.original"' "$0" "$@"
```

   普通可执行钩子追加 `exec "$(dirname "$0")/pre-push.original" "$@"`。外部工具会重写钩子时在其配置中保持相同调用，并确认原钩子仍能拦截非法推送。
3. 重新运行 `init`（已初始化则跑 `guard`）。`status` 静态核对包装脚本前缀、本机保护脚本及执行权限，自定义脚本不通过检查。
4. 逐工作树用临时本地裸仓库和 `git push --dry-run` 验证正常分支放行、流程分支被拒。新增工作树或改钩子后推送前重跑 `status`。
