from __future__ import annotations

import secrets
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, quote, urlencode, urlsplit

from . import guard, ops, store, templates, workflow
from .gitrepo import DevflowError, Repo
from .page import PageInput, render_page

MAX_BODY = 1024 * 1024
STALE_PAGE = (
    "页面打开之后，流程已在别处被修改，例如在聊天中让 agent 修改。"
    "本次提交没有生效，页面已显示最新内容，请重新操作。"
)
# The page must stay usable with JavaScript disabled, so the policy forbids scripts outright.
SECURITY_HEADERS = {
    "Content-Security-Policy": (
        "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; "
        "base-uri 'none'; frame-ancestors 'none'"
    ),
    "Referrer-Policy": "no-referrer",
    "X-Content-Type-Options": "nosniff",
    "Cache-Control": "no-store",
}


class EditorServer(HTTPServer):
    def __init__(self, repo: Repo, port: int):
        super().__init__(("127.0.0.1", port), Handler)
        self.repo = repo
        # The secret path keeps other local users and cross-site form posts out.
        self.prefix = f"/{secrets.token_urlsafe(16)}/"
        bound = self.server_address[1]
        # Checking Host defeats DNS rebinding, which would otherwise reach 127.0.0.1 from a web page.
        self.allowed_hosts = {f"127.0.0.1:{bound}", f"localhost:{bound}"}
        # Browsers send Origin on form posts; a foreign one means another site submitted the form.
        self.allowed_origins = {f"http://{host}" for host in self.allowed_hosts}

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.server_address[1]}{self.prefix}"


class Handler(BaseHTTPRequestHandler):
    server: EditorServer
    server_version = "devflow"
    timeout = 10

    def log_message(self, format: str, *args: object) -> None:
        pass

    def _send(self, status: HTTPStatus, body: str, headers: dict[str, str] | None = None) -> None:
        data = body.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        for name, value in {**SECURITY_HEADERS, **(headers or {})}.items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(data)

    def _route(self) -> tuple[str, dict[str, str]] | None:
        if self.headers.get("Host", "") not in self.server.allowed_hosts:
            self._send(HTTPStatus.FORBIDDEN, "forbidden")
            return None
        parts = urlsplit(self.path)
        if not parts.path.startswith(self.server.prefix):
            self._send(HTTPStatus.NOT_FOUND, "not found")
            return None
        query = {key: values[0] for key, values in parse_qs(parts.query).items()}
        return parts.path[len(self.server.prefix):], query

    def do_GET(self) -> None:
        routed = self._route()
        if routed is None:
            return
        action, query = routed
        if action != "":
            self._send(HTTPStatus.NOT_FOUND, "not found")
            return
        self._send(HTTPStatus.OK, render_page(self._page_input(query)))

    def do_POST(self) -> None:
        routed = self._route()
        if routed is None:
            return
        action, _ = routed
        origin = self.headers.get("Origin")
        if origin is not None and origin not in self.server.allowed_origins:
            self._send(HTTPStatus.FORBIDDEN, "forbidden")
            return
        declared = self.headers.get("Content-Length") or "0"
        if not (declared.isascii() and declared.isdigit()):
            self._send(HTTPStatus.BAD_REQUEST, "bad request")
            return
        digits = declared.lstrip("0") or "0"
        length = int(digits) if len(digits) <= len(str(MAX_BODY)) else MAX_BODY + 1
        if length > MAX_BODY:
            self._send(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, "too large")
            return
        body = self.rfile.read(length)
        if len(body) != length:
            self._send(HTTPStatus.BAD_REQUEST, "incomplete request")
            return
        raw = body.decode("utf-8", errors="replace")
        fields = parse_qs(raw, keep_blank_values=True)
        form = {key: values[0] for key, values in fields.items()}
        handler = {
            "stage": self._post_stage,
            "doc": self._post_doc,
            "plugin": self._post_plugin,
            "route": lambda form: self._post_route(form, fields.get("stages", [])),
        }.get(action)
        if handler is None:
            self._send(HTTPStatus.NOT_FOUND, "not found")
            return
        stage_id = form.get("stage", "")
        try:
            with self.server.repo.edit():
                if form.get("revision") != store.fingerprint(self.server.repo.workflow_dir):
                    raise DevflowError(STALE_PAGE)
                handler(form)
                params = {"msg": ops.save(self.server.repo).status.value}
        except DevflowError as error:
            params = {"error": str(error)}
        if action in ("doc", "plugin"):
            params = {"stage": stage_id, **params}
        # Errors and validation problems render at the top of the page; an anchor would scroll them out of view.
        if "error" in params or params.get("msg") == ops.SaveStatus.INVALID:
            anchor = ""
        elif action == "stage":
            anchor = "#stage-" + quote(stage_id)
        elif action == "route":
            anchor = "#routes"
        else:
            anchor = "#edit"
        location = f"{self.server.prefix}?{urlencode(params)}{anchor}"
        self._send(HTTPStatus.SEE_OTHER, "", {"Location": location})

    def _post_stage(self, form: dict[str, str]) -> None:
        workflow.update_stage(
            self.server.repo.workflow_dir,
            form.get("stage", ""),
            title=form.get("title", ""),
            summary=form.get("summary", ""),
            is_enabled="enabled" in form,
            confirm="confirm" in form,
            on_failure=form.get("on_failure") or None,
        )

    def _post_doc(self, form: dict[str, str]) -> None:
        workflow.write_stage_doc(self.server.repo.workflow_dir, form.get("stage", ""), form.get("body", ""))

    def _post_plugin(self, form: dict[str, str]) -> None:
        directory = self.server.repo.workflow_dir
        stage_id = form.get("stage", "")
        operation = form.get("op")
        if operation == "template":
            templates.add_plugin_from_template(directory, stage_id, form.get("template", ""))
        elif operation == "create":
            workflow.create_plugin(directory, stage_id, form.get("name", ""), form.get("body", ""))
        elif operation == "update":
            workflow.update_plugin(directory, stage_id, form.get("name", ""), form.get("body", ""))
        elif operation == "delete":
            workflow.delete_plugin(directory, stage_id, form.get("name", ""))
        else:
            raise DevflowError(f"未知的插件操作：{operation}")

    def _post_route(self, form: dict[str, str], stage_ids: list[str]) -> None:
        directory = self.server.repo.workflow_dir
        operation = form.get("op")
        title, summary = form.get("title", ""), form.get("summary", "")
        if operation == "update":
            workflow.update_route(directory, form.get("route", ""), title, summary, stage_ids)
        elif operation == "create":
            workflow.create_route(directory, title, summary, stage_ids)
        elif operation == "delete":
            workflow.delete_route(directory, form.get("route", ""))
        else:
            raise DevflowError(f"未知的任务类型操作：{operation}")

    def _page_input(self, query: dict[str, str]) -> PageInput:
        repo = self.server.repo
        try:
            flow = workflow.load_flow(repo.workflow_dir)
        except DevflowError:
            flow = workflow.Flow(stages=[], routes=[])
        return PageInput(
            repo_top=repo.top,
            workflow_dir=repo.workflow_dir,
            flow=flow,
            problems=workflow.problems(repo.workflow_dir),
            history=store.history(repo),
            revision=store.fingerprint(repo.workflow_dir),
            guard=guard.state(repo),
            query=query,
        )


def serve(repo: Repo, port: int) -> None:
    if not repo.workflow_dir.is_dir():
        raise DevflowError(f"工作副本 {repo.workflow_dir} 不存在。先运行 init 或 load。")
    store.read_keys(repo)
    server = EditorServer(repo, port)
    print(f"devflow 界面：{server.url}", flush=True)
    print("按 Ctrl+C 停止。", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
