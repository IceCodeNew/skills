Flag false write success. Load modular-go (psiace), use-modern-go (repo: JetBrains/go-modern-guidelines).
Per affected go.mod (`go V`): `go-modern-guidelines list --go-version V`.
Dev pre-submit: `go vet` and `go test` affected packages (-race for concurrency). Report skips.
