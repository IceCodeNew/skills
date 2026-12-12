# GitHub 上的评审来源

用 GitHub CLI（`gh`）读取 PR 的全部评审来源。在仓库目录中运行，`gh api` 会把 `{owner}` 和 `{repo}` 替换为当前仓库：

1. 评审正文、讨论区评论和检查状态：

   ```bash
   gh pr view <PR 编号> --comments
   gh pr checks <PR 编号>
   ```

2. 行内评论，以及每次评审的正文和状态：

   ```bash
   gh api --paginate repos/{owner}/{repo}/pulls/<PR 编号>/comments
   gh api --paginate repos/{owner}/{repo}/pulls/<PR 编号>/reviews
   ```

3. 代码扫描的告警，例如 GitHub Advanced Security：

   ```bash
   gh api --paginate "repos/{owner}/{repo}/code-scanning/alerts?ref=refs/pull/<PR 编号>/merge&state=open"
   ```

4. 检查中的注解：先列出 PR 最新提交的检查，再读取有注解的检查：

   ```bash
   gh api --paginate "repos/{owner}/{repo}/commits/$(gh pr view <PR 编号> --json headRefOid --jq .headRefOid)/check-runs" --jq '.check_runs[] | "\(.id) \(.name) \(.conclusion) \(.output.annotations_count)"'
   gh api --paginate repos/{owner}/{repo}/check-runs/<检查 ID>/annotations
   ```

仓库没有开启代码扫描时，第 3 步的命令返回 404，跳过即可。
