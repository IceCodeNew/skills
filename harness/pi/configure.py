import json
from pathlib import Path

from bridge import POLICY, replace


def configure(directory, python, uninstall):
    entry = directory / "extensions/pi-safety.ts"
    source = Path(__file__).with_name("pi-safety.ts").resolve()
    content = (
        f"import {{ safetyHooks }} from {json.dumps(str(source))};\n"
        f"export const hooks = safetyHooks({json.dumps(str(python))}, {json.dumps(str(POLICY))});\n"
        "export default hooks.register;\n"
    )
    if entry.exists() and entry.read_text() != content:
        raise SystemExit(f"Refusing to replace an unrelated extension at {entry}")
    if uninstall:
        entry.unlink(missing_ok=True)
    else:
        replace(entry, content)
