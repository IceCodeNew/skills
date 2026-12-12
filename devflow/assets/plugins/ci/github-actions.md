# GitHub Actions

用 GitHub CLI（`gh`）跟踪本次推送触发的流水线：

1. 列出当前提交触发的运行：

   ```bash
   gh run list --commit "$(git rev-parse HEAD)"
   ```

2. 等待运行结束。运行失败时，该命令以非零状态退出：

   ```bash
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
