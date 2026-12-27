# Go

Applies only to Go code or `go.mod`.

- **Fast skills**: `modular-go` (`psiace`); `use-modern-go` (every Go change, even without CLI; `JetBrains/go-modern-guidelines/tree/main/plugin/skills/use-modern-go`).
- **Tooling**: run `use-modern-go` per affected `go.mod` module (resolve each module's Go version, run `list`). If missing or strictly read-only, do not install without approval; after approval, run versioned setup outside checkout, verify version, diagnose failures, and report blocked checks while continuing.
