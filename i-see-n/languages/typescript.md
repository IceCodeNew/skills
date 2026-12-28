# TypeScript and JavaScript

Applies only to `*.ts`, `*.tsx`, `*.js`, `*.jsx`, `package.json`, or Node/frontend code.

- **Boundary serialization**: distinguish `undefined`, `null`, omitted fields, and explicit empty records across RPC, JSON, and form boundaries so partial updates or blank inputs do not overwrite stored values.
- **Client state sync**: verify form re-initialization and cache refresh after transient fetch errors or saves, and keep generated client bindings synced with backend schemas.
- **Process isolation**: isolate child-process environment variables (`PORT`, `NODE_ENV`, proxy, app-specific vars, host Git config) so tests and helpers do not inherit live host state.
