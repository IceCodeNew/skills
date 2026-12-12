#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.12"
# dependencies = ["pytest>=8", "playwright>=1.48"]
# ///
"""Intent tests for code-review-page/scripts/render_zh.py.

Requires REVIEW_WALKTHROUGH_DIR (an installed review-walkthrough skill) and
CHROME_PATH (a Chromium or Chrome executable).
"""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from playwright.sync_api import Page, sync_playwright

RENDER_ZH = Path(__file__).resolve().parent.parent / "code-review-page" / "scripts" / "render_zh.py"
WALKTHROUGH_DIR = Path(os.environ["REVIEW_WALKTHROUGH_DIR"])
CHROME_PATH = os.environ["CHROME_PATH"]

BASE_SOURCE = """\
class Limiter:
    def __init__(self, limit):
        self.limit = limit
        self.count = 0

    def allow(self):
        self.count += 1
        return self.count <= self.limit
"""

HEAD_SOURCE = """\
import time


class Limiter:
    def __init__(self, rate, burst):
        self.rate = rate
        self.tokens = burst
        self.burst = burst
        self.stamp = time.monotonic()

    def allow(self):
        now = time.monotonic()
        self.tokens = min(self.burst, self.tokens + (now - self.stamp) * self.rate)
        self.stamp = now
        self.tokens -= 1
        return self.tokens >= 0
"""

FINDING_TITLE = "Rejected requests still consume a token"
FINDING_BODY = "A rejected request still decrements the token count, so sustained overload drives it below zero without bound."


def git(repo: Path, *args: str) -> str:
    result = subprocess.run(
        ["git", "-C", str(repo), *args], check=True, capture_output=True, text=True
    )
    return result.stdout


def run_render_zh(walkthrough_dir: Path, data: dict, patch: Path, out: Path):
    data_path = out.with_suffix(".json")
    data_path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return subprocess.run(
        [
            sys.executable,
            str(RENDER_ZH),
            "--walkthrough-dir",
            str(walkthrough_dir),
            "--input",
            str(data_path),
            "--diff",
            str(patch),
            "--output",
            str(out),
        ],
        capture_output=True,
        text=True,
    )


@pytest.fixture(scope="module")
def change(tmp_path_factory) -> dict:
    root = tmp_path_factory.mktemp("change")
    repo = root / "repo"
    repo.mkdir()
    git(repo, "init", "-q", "-b", "main")
    git(repo, "config", "user.email", "test@example.com")
    git(repo, "config", "user.name", "Test")
    (repo / "limiter.py").write_text(BASE_SOURCE)
    git(repo, "add", ".")
    git(repo, "commit", "-q", "-m", "base")
    base = git(repo, "rev-parse", "HEAD").strip()
    (repo / "limiter.py").write_text(HEAD_SOURCE)
    git(repo, "commit", "-q", "-am", "token bucket")
    head = git(repo, "rev-parse", "HEAD").strip()
    patch = root / "captured.patch"
    patch.write_text(
        git(
            repo,
            "diff",
            "--no-ext-diff",
            "--no-textconv",
            "--no-color",
            "--src-prefix=a/",
            "--dst-prefix=b/",
            base,
            head,
            "--",
        )
    )
    deduct_line = HEAD_SOURCE.splitlines().index("        self.tokens -= 1") + 1
    data = {
        "title": "限流器改用令牌桶",
        "steps": [
            {
                "sha": "step-1",
                "message": "用令牌桶替换固定计数",
                "files": ["limiter.py"],
                "diff": patch.read_text(),
            }
        ],
        "explanations": ["<p><code>allow</code> 按流逝时间补充令牌，再扣减一个。</p>"],
        "reviews": [
            [
                {
                    "severity": "high",
                    "title": FINDING_TITLE,
                    "body": f"<p>{FINDING_BODY}</p>",
                    "file": "limiter.py",
                    "line": deduct_line,
                    "side": "RIGHT",
                }
            ]
        ],
        "pr_meta": {"owner": "example", "repo": "demo", "pr_number": 7, "head_sha": head},
    }
    return {"root": root, "patch": patch, "data": data, "deduct_line": deduct_line}


@pytest.fixture(scope="module")
def page_url(change) -> str:
    out = change["root"] / "walkthrough.html"
    result = run_render_zh(WALKTHROUGH_DIR, change["data"], change["patch"], out)
    assert result.returncode == 0, result.stderr
    return out.as_uri()


@pytest.fixture()
def page(page_url):
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=CHROME_PATH)
        page = browser.new_page()
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.on("console", lambda m: m.type == "error" and errors.append(m.text))
        page.goto(page_url)
        yield page
        browser.close()
        assert errors == []


def test_step_view_is_labelled_in_chinese(page: Page):
    page.click("#tabReview")
    labels = {
        "#topTabStep": "步骤",
        "#tabExplain": "说明",
        "#tabReview": "评审意见",
        "#prevBtn": "上一步",
        "#nextBtn": "完成",
        ".kbd-hint": "← → 切换步骤",
        ".btn-convert-comment": "添加为评论",
    }
    assert {selector: page.inner_text(selector).strip() for selector in labels} == labels


def test_line_comment_form_is_labelled_in_chinese(page: Page):
    line = page.locator('.diff-line[data-file="limiter.py"][data-new-line="2"]')
    line.hover()
    line.locator(".line-add-btn").click()
    form = page.locator(".inline-comment-form")
    assert (
        form.locator("textarea").get_attribute("placeholder"),
        form.locator(".btn-cancel").inner_text().strip(),
        form.locator(".btn-add-comment").inner_text().strip(),
    ) == ("填写评审评论", "取消", "添加评论")


def test_finding_exports_as_english_review_comment(page: Page, change):
    page.click("#tabReview")
    page.click(".btn-convert-comment")
    toast = page.inner_text("#toast").strip()
    page.click("#topTabComments")
    page.fill("#reviewBody", "Fix the deduction order before merging.")
    command = page.inner_text("#ghCommandBox")
    payload = json.loads(command.split("printf '%s\\n' '", 1)[1].split("' | gh api", 1)[0])
    assert (toast, page.inner_text("#btnCopyCommand").strip()) == ("已将评审意见转为评论", "复制 gh 命令")
    assert payload["body"] == "Fix the deduction order before merging."
    assert payload["comments"][0]["line"] == change["deduct_line"]
    comment = payload["comments"][0]["body"]
    assert comment.startswith(f"**{FINDING_TITLE}** (HIGH)\n\n")
    assert "so sustained overload drives it below zero without bound" in comment


def test_invalid_anchor_is_rejected(change):
    data = json.loads(json.dumps(change["data"]))
    data["reviews"][0][0]["line"] = 999
    out = change["root"] / "bad-anchor.html"
    result = run_render_zh(WALKTHROUGH_DIR, data, change["patch"], out)
    assert result.returncode != 0
    assert "limiter.py:999" in result.stderr
    assert not out.exists()


def test_string_missing_from_upstream_template_is_skipped_and_reported(change, tmp_path):
    upstream = tmp_path / "review-walkthrough"
    shutil.copytree(WALKTHROUGH_DIR, upstream)
    template = upstream / "template.html"
    template.write_text(
        template.read_text(encoding="utf-8").replace(">Previous</button>", ">Back</button>"),
        encoding="utf-8",
    )
    out = tmp_path / "walkthrough.html"
    result = run_render_zh(upstream, change["data"], change["patch"], out)
    assert result.returncode == 0, result.stderr
    assert ">Previous</button>" in result.stderr
    page = out.read_text(encoding="utf-8")
    assert ">Back</button>" in page
    assert ">下一步</button>" in page


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q", *sys.argv[1:]]))
