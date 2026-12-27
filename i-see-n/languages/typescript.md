# TypeScript and JavaScript

Applies only to `*.ts`, `*.tsx`, `*.js`, `*.jsx`, `package.json`, or Node/frontend code.

- **Cross-boundary serialization and form state**: distinguish `undefined`, `null`, omitted fields, and explicit empty records across RPC/JSON/form boundaries so partial updates or blank inputs do not overwrite stored values. Verify form re-initialization and cache refresh after transient fetch errors or saves, and keep generated client bindings synced with backend schemas.
- **Node services and tests**: isolate child-process environment variables (`PORT`, `NODE_ENV`, proxy, app-specific vars, host Git config) so tests and helpers do not inherit live host state; reuse parsed repo or filesystem lookups within one request instead of spawning repeated subprocesses.
