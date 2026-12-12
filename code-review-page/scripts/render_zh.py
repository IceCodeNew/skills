#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Render a review-walkthrough page with Chinese interface labels."""

import argparse
import importlib.util
import json
import sys
from pathlib import Path

# Whole interface strings only, each with the markup or quotes around it so it
# cannot match code or review content. Text assembled from variables (step and
# line labels, severity, the review summary label) and the exported comment
# format stay as upstream writes them.
UI_TEXT = (
    ('<html lang="en">', '<html lang="zh-CN">'),
    (">Step</button>", ">步骤</button>"),
    ('Comments <span class="comment-badge"', '评论 <span class="comment-badge"'),
    (">Explanation</button>", ">说明</button>"),
    (">Review</button>", ">评审意见</button>"),
    (">Previous</button>", ">上一步</button>"),
    (">Next</button>", ">下一步</button>"),
    ("'Next \\u2192'", "'下一步 \\u2192'"),
    ("'Done'", "'完成'"),
    ("</kbd> to navigate<", "</kbd> 切换步骤<"),
    ("No explanation available.", "暂无说明。"),
    ("No review comments for this step.", "本步骤没有评审意见。"),
    (">Add as comment</button>", ">添加为评论</button>"),
    ("'Add as comment'", "'添加为评论'"),
    ("'Added'", "'已添加'"),
    ('title="Add review comment"', 'title="添加评审评论"'),
    ('title="Edit comment"', 'title="编辑评论"'),
    ('title="Remove comment"', 'title="删除评论"'),
    (">Cancel</button>", ">取消</button>"),
    (">Save</button>", ">保存</button>"),
    ('placeholder="Leave a review comment..."', 'placeholder="填写评审评论"'),
    ("Add Comment</button>", "添加评论</button>"),
    ("'Comment added'", "'已添加评论'"),
    ("'Review converted to comment'", "'已将评审意见转为评论'"),
    ("'No comments yet. Click the <strong>+</strong> icon '", "'暂无评论。点击 diff 行旁的 <strong>+</strong> '"),
    ("'on any diff line to add a review comment.</p>'", "'添加评审评论。</p>'"),
    ('placeholder="Overall review comment..."', 'placeholder="填写对本次变更的总体评价"'),
    (">Review action</label>", ">评审结论</label>"),
    (">Comment</option>", ">仅评论</option>"),
    (">Approve</option>", ">批准</option>"),
    (">Request Changes</option>", ">要求修改</option>"),
    ("Copy gh command to clipboard", "复制 gh 命令"),
    ("'Could not copy. Select and copy the command manually.'", "'复制失败，请手动选中并复制命令。'"),
    ("'Copied to clipboard — paste in your terminal'", "'已复制，请粘贴到终端执行。'"),
)


def load_renderer(walkthrough_dir):
    path = walkthrough_dir / "scripts" / "render_walkthrough.py"
    if not path.is_file():
        raise ValueError(f"{path} not found; pass the review-walkthrough skill directory")
    spec = importlib.util.spec_from_file_location("render_walkthrough", path)
    renderer = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(renderer)
    return renderer


def translate(template):
    missing = []
    for source, target in UI_TEXT:
        if source in template:
            template = template.replace(source, target)
        else:
            missing.append(source)
    return template, missing


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--walkthrough-dir", required=True, type=Path, help="review-walkthrough skill directory")
    parser.add_argument("--input", required=True, type=Path, help="Walkthrough JSON")
    parser.add_argument("--diff", required=True, type=Path, help="Complete captured Git patch")
    parser.add_argument("--output", required=True, type=Path, help="Standalone HTML output")
    args = parser.parse_args()
    try:
        renderer = load_renderer(args.walkthrough_dir)
        if args.output.resolve() in (args.input.resolve(), args.diff.resolve(), renderer.TEMPLATE):
            raise ValueError("Choose an output path different from the input, patch, and template")
        template, missing = translate(renderer.read_text(renderer.TEMPLATE))
        data = json.loads(renderer.read_text(args.input))
        page = renderer.render(data, renderer.read_text(args.diff), template=template)
        args.output.write_text(page, encoding="utf-8")
    except (OSError, UnicodeError, ValueError) as exc:
        parser.exit(1, f"Cannot render walkthrough: {exc}\n")
    for source in missing:
        print(f"Left in English, not found in the template: {source!r}", file=sys.stderr)
    print(args.output.resolve())


if __name__ == "__main__":
    main()
