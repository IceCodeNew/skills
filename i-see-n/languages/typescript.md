Prettier defaults. Validate external data at runtime; TS types vanish.

- RPC/JSON/forms: distinguish absent/undefined/null/{}/blank before encoding to avoid overwrites.
- Check form reinit/cache refresh after fetch errors/saves. Sync generated clients to schemas.
- Node: spawn shell-free. Isolate child PORT/NODE_ENV/proxy/app/Git settings.
