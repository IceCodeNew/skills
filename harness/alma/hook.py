import json
import os
from http.client import HTTPConnection
from pathlib import Path
from urllib.parse import quote


def lookup(path):
    connection = HTTPConnection(
        "127.0.0.1", int(os.getenv("ALMA_PORT", "23001")), timeout=2
    )
    try:
        connection.request("GET", "/api/" + path)
        response = connection.getresponse()
        if response.status != 200:
            raise ValueError("Alma could not resolve the current workspace")
        return json.load(response)
    finally:
        connection.close()


def workspace(context):
    thread = context.get("threadId")
    if not thread:
        return context.get("cwd") or Path.cwd()
    # The single-thread endpoint also returns the full conversation.
    threads = lookup("threads")
    current = next((item for item in threads if item["id"] == thread), None)
    if current is None:
        current = lookup("threads/" + quote(thread, safe=""))
    return lookup("workspaces/" + quote(current["workspaceId"], safe=""))["path"]


def handle(event, evaluate):
    call = event["input"]
    tool, args = call["tool"], call["args"]
    cwd = workspace(call.get("context") or {})
    if event["hook"] == "tool.willExecute":
        evaluate("pre_tool", tool, args, cwd)
        return {"decision": "allow"}
    message = evaluate("post_edit", tool, args, cwd)
    if not message:
        return {}
    result = call["result"]
    if isinstance(result, dict):
        result = {**result, "postEditDiagnostic": message}
    elif isinstance(result, str):
        result += "\n" + message
    else:
        return {}
    return {"updatedInput": {"result": result}}
