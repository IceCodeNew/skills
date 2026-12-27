# Go

Applies only to Go code or `go.mod`.

- **Fast skills**: `modular-go` (`psiace`); `use-modern-go` (every Go change, even without CLI; `JetBrains/go-modern-guidelines/tree/main/plugin/skills/use-modern-go`).
- **Tooling**: run `use-modern-go` (`list` per affected `go.mod` module's Go version) when installed. In strictly read-only mode, skip CLI installation or setup and report the skipped check; otherwise, if the CLI is missing, do not install without approval, and after approval run versioned setup outside the checkout, verify the version, diagnose failures, and report blocked checks while continuing.
