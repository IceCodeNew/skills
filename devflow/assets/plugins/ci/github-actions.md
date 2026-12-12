# GitHub Actions

用 GitHub CLI（`gh`）跟踪本次推送触发的检查：

1. 有 PR 时，等待 PR 的全部检查结束，包括外部服务的检查：

   ```bash
   gh pr checks <PR 编号> --watch
   ```

2. 没有 PR 时，列出当前提交触发的运行，再等待运行结束。运行失败时，第二条命令以非零状态退出：

   ```bash
   gh run list --commit "$(git rev-parse HEAD)"
   gh run watch <运行 ID> --exit-status
   ```

3. 运行失败时，查看失败步骤的日志：

   ```bash
   gh run view <运行 ID> --log-failed
   ```

4. 判断失败由不稳定的测试或基础设施引起时，只重新运行失败的任务：

   ```bash
   gh run rerun <运行 ID> --failed
   ```

`gh` 提示未登录时，停下来请用户登录，不要改用未认证的接口或其他账号。
