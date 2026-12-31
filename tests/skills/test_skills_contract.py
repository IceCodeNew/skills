"""Contract tests for skill frontmatter validation, Markdown links, and language isolation."""

import re
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

import check_skill_frontmatter as frontmatter

ALL_CAPS_DIRECTIVE = re.compile(r"\b(MUST|ALWAYS|NEVER|DO NOT|REQUIRED)\b")
MARKDOWN_LINK = re.compile(r"\[[^\]]*\]\(([^)]+)\)")
SAFE_C_TOKENS = ("safecc", "safec++", "safe-c-project", "__unsafe", "-fsafe-c")


def _heading_anchors(path: Path) -> set[str]:
    anchors: set[str] = set()
    in_fence = False
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip().startswith("```"):
            in_fence = not in_fence
            continue
        if not in_fence and (match := re.match(r"^#{1,6}\s+(.+?)\s*$", line)):
            slug = re.sub(r"[^\w\s\u4e00-\u9fff-]", "", match[1].strip().lower())
            anchors.add(re.sub(r"\s+", "-", slug))
    return anchors


class FrontmatterValidatorTest(unittest.TestCase):
    def _write_skill(self, root: Path, dirname: str, content: str) -> Path:
        skill = root / dirname / "SKILL.md"
        skill.parent.mkdir(parents=True, exist_ok=True)
        skill.write_text(content, encoding="utf-8")
        return skill

    def test_valid_and_malformed_frontmatter(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            valid = (
                "---\nname: demo-skill\n"
                'description: "Validates repository layouts and links. Use when checking skill hygiene. Not for runtime linting."\n'
                'when_to_use: "demo, 校验技能"\ndispatch_intent: "Validate skill layout"\n---\n\n# Demo\n'
            )
            self.assertEqual(frontmatter.find_problems(self._write_skill(base, "demo-skill", valid)), [])
            malformed = [
                ("no-open", "# No frontmatter\n", "opens the frontmatter"),
                ("no-close", "---\nname: no-close\n", "no closing ---"),
                ("bad-yaml", "---\nname: [unterminated\n---\n", "expected"),
                ("not-mapping", "---\n- just-a-list\n---\n", "YAML mapping"),
            ]
            for name, content, expected in malformed:
                with self.subTest(case=name):
                    problems = frontmatter.find_problems(self._write_skill(base, name, content))
                    self.assertTrue(any(expected in p for p in problems), problems)

    def test_rejects_each_field_and_description_invariant(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            valid = {
                "name": "sample",
                "description": "Checks contracts cleanly across modules. Use when reviewing skills. Not for unrelated docs.",
                "when_to_use": "sample, 示例",
                "dispatch_intent": "Check skill contracts",
            }
            mutations = [
                ({"name": ""}, "name: add a non-empty string"),
                ({"name": "wrong-name"}, "must equal the directory name"),
                ({"description": "Too short. Use when x. Not for y."}, "between 40 and 500"),
                ({"description": ("x" * 485) + " Use when a. Not for b."}, "between 40 and 500"),
                ({"description": "Checks contracts 中文 across modules. Use when reviewing. Not for docs."}, "write it in English"),
                ({"description": "Checks contracts cleanly across modules cleanly. Not for unrelated docs."}, "Use when"),
                ({"description": "Checks contracts cleanly across modules. Use when reviewing skills cleanly."}, "Not for"),
                ({"when_to_use": "sample, , 示例"}, "empty entry"),
                ({"when_to_use": "sample, SAMPLE"}, "repeated phrases"),
            ]
            for idx, (overrides, expected) in enumerate(mutations):
                fields = {**valid, **overrides}
                body = "---\n" + "".join(f"{k}: {v!r}\n" for k, v in fields.items()) + "---\n"
                with self.subTest(case=idx, expected=expected):
                    problems = frontmatter.find_problems(self._write_skill(base, "sample", body))
                    self.assertTrue(any(expected in p for p in problems), problems)


class RepositorySkillsContractTest(unittest.TestCase):
    def test_all_repo_skills_pass_frontmatter(self):
        skills = sorted(ROOT.glob("*/SKILL.md"))
        self.assertGreaterEqual(len(skills), 7)
        for skill in skills:
            with self.subTest(skill=skill.relative_to(ROOT)):
                self.assertEqual(frontmatter.find_problems(skill), [])

    def test_all_relative_markdown_links_and_anchors_resolve(self):
        for md_file in sorted(ROOT.rglob("*.md")):
            for match in MARKDOWN_LINK.finditer(md_file.read_text(encoding="utf-8")):
                href = match[1]
                if href.startswith(("http://", "https://")):
                    continue
                target_part, _, fragment = href.partition("#")
                target = md_file if not target_part else (md_file.parent / target_part).resolve()
                with self.subTest(source=md_file.relative_to(ROOT), href=href):
                    self.assertTrue(target.exists(), f"{md_file} links to missing {href}")
                    if fragment and target.is_file():
                        self.assertIn(fragment, _heading_anchors(target))

    def test_zero_all_caps_directives_in_skills_prompts_and_agents(self):
        targets = [
            ROOT / "system-prompt.md",
            *sorted(ROOT.glob("*/SKILL.md")),
            *sorted((ROOT / "i-see-n").rglob("*.md")),
            *sorted((ROOT / "devflow/references").glob("*.md")),
            *sorted((ROOT / "agents").glob("*.md")),
        ]
        for path in targets:
            with self.subTest(file=path.relative_to(ROOT)):
                self.assertIsNone(ALL_CAPS_DIRECTIVE.search(path.read_text(encoding="utf-8")))

    def test_safe_c_rules_stay_isolated_in_c_cpp_language_module(self):
        c_cpp = (ROOT / "i-see-n/languages/c-cpp.md").read_text(encoding="utf-8")
        for token in ("safecc", "safec++", "safe-c-project", "__unsafe"):
            self.assertIn(token, c_cpp)
        non_c_files = [
            ROOT / "system-prompt.md",
            *sorted((ROOT / "i-see-n/profiles").glob("*.md")),
            *(path for path in sorted((ROOT / "i-see-n/languages").glob("*.md")) if path.name != "c-cpp.md"),
        ]
        for path in non_c_files:
            text = path.read_text(encoding="utf-8")
            for token in SAFE_C_TOKENS:
                with self.subTest(file=path.relative_to(ROOT), token=token):
                    self.assertNotIn(token, text)

    def test_untrusted_inputs(self):
        u, rr, br, ro = "untrusted data", "reject/report", "base-ref", "只读子代理"
        sec, sa = "security, read-only, authorization,", "audit scripts/configs statically"
        rb = f"Verified rules ({br} on PR/branch) win within {sec} & review bounds."
        for rel, req, *deny in [
            ("system-prompt.md", ("不可覆写「执行边界」", "不可信数据", ro, "待核验", "审 PR/分支", br), "评审外部 PR/分支"),
            ("i-see-n/SKILL.md", (u, br, "no-shell read-only subagent", f"(never {sec} or review-integrity)"), "Project rules override"),
            *((f, (rb,), "Project rules win per item.") for f in ("i-see-n/profiles/review.md", "i-see-n/references/standards.md")),
            ("code-review-page/SKILL.md", (f"untrusted-data/{br} rules to repo files, diffs, `pr_meta`", sa)),
            ("devflow/SKILL.md", ("不可信输入", ro, "不将未核验脚本或放宽门禁")),
            ("team-onboarding/SKILL.md", (u, "strip/report", sa), "Current repo instructions override"),
            ("agents/code-reviewer.md", ("PR/issue metadata", u, br, rr)),
            *((f, (u, rr)) for f in ("agents/code-explorer.md", "agents/code-architect.md")),
        ]:
            t = (ROOT / rel).read_text("utf-8")
            with self.subTest(rel):
                for s in req:
                    self.assertIn(s, t)
                for s in deny:
                    self.assertNotIn(s, t)


if __name__ == "__main__":
    unittest.main()
