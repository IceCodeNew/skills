# Go

Applies only to Go code or `go.mod`.

- **Fast skills**: load `modular-go` (`psiace`) and `use-modern-go` (`JetBrains/go-modern-guidelines/tree/main/plugin/skills/use-modern-go`, for every Go change even without the CLI).
- **CLI usage**: run `use-modern-go list` per affected `go.mod` module's Go version when already installed.
- **Missing CLI**: in strictly read-only mode, skip installation and report the skipped check; otherwise obtain approval first, run versioned setup outside the checkout, verify the version, and continue while reporting any blocked check.
