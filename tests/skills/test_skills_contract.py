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


def _slugify_heading(heading: str) -> str:
    slug = heading.strip().lower()
    slug = re.sub(r"[^\w\s\u4e00-\u9fff-]", "", slug)
    return re.sub(r"\s+", "-", slug)


def _heading_anchors(path: Path) -> set[str]:
    anchors: set[str] = set()
    in_fence = False
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip().startswith("```"):
            in_fence = not in_fence
            continue
        if not in_fence and (match := re.match(r"^#{1,6}\s+(.+?)\s*$", line)):
            anchors.add(_slugify_heading(match[1]))
    return anchors


class FrontmatterValidatorTest(unittest.TestCase):
    def _write_skill(self, root: Path, dirname: str, content: str) -> Path:
        skill = root / dirname / "SKILL.md"
        skill.parent.mkdir(parents=True, exist_ok=True)
        skill.write_text(content, encoding="utf-8")
        return skill

    def test_valid_skill_passes(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = self._write_skill(
                Path(tmp),
                "demo-skill",
                "---\n"
                "name: demo-skill\n"
                'description: "Validates repository layouts and links. Use when checking skill hygiene. Not for runtime linting."\n'
                'when_to_use: "demo, 校验技能"\n'
                'dispatch_intent: "Validate skill layout"\n'
                "---\n\n# Demo\n",
            )
            self.assertEqual(frontmatter.find_problems(path), [])

    def test_rejects_missing_delimiters_and_invalid_yaml(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            cases = [
                ("no-open", "# No frontmatter\n", "opens the frontmatter"),
                ("no-close", "---\nname: no-close\n", "no closing ---"),
                ("bad-yaml", "---\nname: [unterminated\n---\n", "expected"),
                ("not-mapping", "---\n- just-a-list\n---\n", "YAML mapping"),
            ]
            for name, content, expected in cases:
                with self.subTest(case=name):
                    problems = frontmatter.find_problems(self._write_skill(base, name, content))
                    self.assertTrue(any(expected in problem for problem in problems), problems)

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
                body = (
                    "---\n"
                    f"name: {fields['name']!r}\n"
                    f"description: {fields['description']!r}\n"
                    f"when_to_use: {fields['when_to_use']!r}\n"
                    f"dispatch_intent: {fields['dispatch_intent']!r}\n"
                    "---\n"
                )
                with self.subTest(case=idx, expected=expected):
                    problems = frontmatter.find_problems(self._write_skill(base, "sample", body))
                    self.assertTrue(any(expected in problem for problem in problems), problems)


class RepositorySkillsContractTest(unittest.TestCase):
    def test_all_repo_skills_pass_frontmatter(self):
        skills = sorted(ROOT.glob("*/SKILL.md"))
        self.assertGreaterEqual(len(skills), 7)
        for skill in skills:
            with self.subTest(skill=skill.relative_to(ROOT)):
                self.assertEqual(frontmatter.find_problems(skill), [])

    def test_all_relative_markdown_links_and_anchors_resolve(self):
        for md_file in sorted(ROOT.rglob("*.md")):
            text = md_file.read_text(encoding="utf-8")
            for match in MARKDOWN_LINK.finditer(text):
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


if __name__ == "__main__":
    unittest.main()
