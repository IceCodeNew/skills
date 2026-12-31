# 外部推送钩子

当 `core.hooksPath` 指向仓库 Git 公共目录之外时，`devflow` 仅生成本机 `devflow/pre-push-guard`，待所有工作树与裸仓的推送保护校验通过后，`init` 才会创建 `_local/devflow`。

1. 保留原有的 `core.hooksPath`。若外部钩子目录已存在 `pre-push`，先确认 `pre-push.original` 未被占用，将其改名为 `pre-push.original` 并保留权限。
2. 经用户同意后，原样复制 [pre-push-wrapper](../assets/pre-push-wrapper) 为外部钩子目录下的 `pre-push`（原子替换并保持 LF 换行与可执行权限；任意自定义脚本都不能通过这项静态检查）。若存在 `pre-push.original`，按钩子类型在末尾追加转发：
   - 依赖 `$0` 的 POSIX 分派器（如 Husky，Bash 换用 `bash`）：

     ```sh
     exec sh -c '. "$0.original"' "$0" "$@"
     ```

   - 不依赖 `$0` 的普通钩子：`exec "$(dirname "$0")/pre-push.original" "$@"`。
   - 若项目工具会自动重建钩子，须同步维护包装逻辑，并在验证时确认原钩子仍能拒绝不合规的普通推送。
3. 重新运行 `init`（已初始化的仓库运行 `guard`），再运行 `status` 静态验证包装前缀、保护脚本与权限。
4. 用临时裸仓配合 `git push --dry-run` 逐工作树验证普通分支放行、流程分支被拒；后续新增工作树或修改钩子后，推送前复跑 `status`。

## 多工作树相对 `core.hooksPath`（如 Husky v9 `.husky/_`）

当 `core.hooksPath` 为相对路径（例如 `.husky/_`）时，每个工作树都有独立的钩子目录，`status` 会一次列出所有尚未接入保护的 `pre-push` 路径：

- 逐个工作树将原 `pre-push` 改名为 `pre-push.original` 并用 [pre-push-wrapper](../assets/pre-push-wrapper) 包装；Husky 等依赖 `$0` 的分派器在末尾追加 `exec sh -c '. "$0.original"' "$0" "$@"`。
- 保留目录内原有的忽略文件（如 `.husky/_/.gitignore` 中的 `*`），确保包装与 `.original` 文件不污染工作区 `git status`。
- 新建工作树或重装依赖（如 `npm install`、`pnpm install` 重新生成 `.husky/_`）后，运行 `status` 确认全部工作树仍受保护。
