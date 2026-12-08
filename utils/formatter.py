#!/usr/bin/env python3
"""Align inline comments after Ruff: python utils/align_comments.py .

Use --ruff to format first while preserving existing blank lines before
standalone comments. Blank groups without comments follow Ruff's layout.
Accept files or directories; use Ruff's file discovery and exclusions.
Align consecutive inline comments with the same indentation in Python
files and notebook code cells. Add four spaces before every inline comment,
including isolated comments, independently of alignment padding.
"""

import argparse
import io
import json
import subprocess
import tokenize
from pathlib import Path


def comments(source: str):
    """Yield Python comments outside interpolated strings."""
    string_depth = 0
    for item in tokenize.generate_tokens(io.StringIO(source).readline):
        kind = tokenize.tok_name[item.type]
        if kind in {"FSTRING_START", "TSTRING_START"}:
            string_depth += 1
        elif kind in {"FSTRING_END", "TSTRING_END"}:
            string_depth -= 1
        elif item.type == tokenize.COMMENT and not string_depth:
            yield item


def restore_blank_lines(before: str, after: str) -> str:
    """Restore missing blank lines before matching standalone comments."""

    def spacing(source):
        lines = io.StringIO(source).readlines()
        result = []
        for item in comments(source):
            row, column = item.start
            start = row - 1
            if not item.line[:column].strip():
                while start > 0 and not lines[start - 1].strip():
                    start -= 1
            result.append((item, row - 1 - start))
        return result

    old, new = spacing(before), spacing(after)
    # Do not guess which section owns a gap if comments were changed or reordered.
    if [item.string[1:].strip() for item, _ in old] != [
        item.string[1:].strip() for item, _ in new
    ]:
        return after

    lines = io.StringIO(after).readlines()
    newline = "\r\n" if "\r\n" in after else "\n"
    for (_, count), (item, current) in reversed(list(zip(old, new))):
        row, column = item.start
        if count > current and not item.line[:column].strip():
            lines[row - 1 : row - 1] = [newline] * (count - current)
    return "".join(lines)


def align_comments(source: str, gap: str = "    ", before: str | None = None) -> str:
    if before is not None:
        source = restore_blank_lines(before, source)
    lines = io.StringIO(source).readlines()
    groups = []
    previous = None

    for item in comments(source):
        row, column = item.start
        code = lines[row - 1][:column].rstrip(" \t")
        if not code.strip():
            continue
        indent = len(code) - len(code.lstrip(" \t"))
        if previous != (row - 1, indent):
            groups.append([])
        groups[-1].append((row - 1, column, code))
        previous = (row, indent)

    for group in groups:
        width = max(len(code) for _, _, code in group)
        for row, column, code in group:
            lines[row] = code.ljust(width) + gap + lines[row][column:]
    return "".join(lines)


def align_notebook(source: str, gap: str = "    ", before: str | None = None) -> str:
    notebook = json.loads(source)
    previous_cells = json.loads(before)["cells"] if before is not None else None
    changed = False
    for index, cell in enumerate(notebook["cells"]):
        if cell["cell_type"] != "code":
            continue
        original = "".join(cell["source"])
        if original.lstrip().startswith("%%"):
            continue
        previous = (
            "".join(previous_cells[index]["source"])
            if previous_cells is not None
            else None
        )
        aligned = align_comments(original, gap, previous)
        if aligned != original:
            cell["source"] = (
                aligned
                if isinstance(cell["source"], str)
                else aligned.splitlines(keepends=True)
            )
            changed = True
    if not changed:
        return source
    return json.dumps(notebook, ensure_ascii=False, indent=1) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("paths", nargs="+", help="files or directories")
    parser.add_argument(
        "--ruff",
        action="store_true",
        help="run Ruff first, preserving blank lines before standalone comments",
    )
    parser.add_argument(
        "--gap",
        type=int,
        default=4,
        help="spaces before comments (default: 4)",
    )
    args = parser.parse_args()
    if args.gap < 2:
        parser.error("--gap must be at least 2")
    gap = " " * args.gap

    try:
        paths = [str(Path(path).resolve(strict=True)) for path in args.paths]
        result = subprocess.run(
            ["ruff", "check", "--show-files", *paths],
            capture_output=True,
            encoding="utf-8",
            check=True,
        )
        files = [
            Path(filename)
            for filename in result.stdout.splitlines()
            if Path(filename).suffix in {".py", ".pyi", ".ipynb"}
        ]
        snapshots = {path: path.read_bytes() for path in files} if args.ruff else {}
        if args.ruff:
            subprocess.run(["ruff", "format", *paths], check=True)

        for path in files:
            original = path.read_bytes()
            encoding, _ = tokenize.detect_encoding(io.BytesIO(original).readline)
            source = original.decode(encoding)
            align = align_notebook if path.suffix == ".ipynb" else align_comments
            before = snapshots[path].decode(encoding) if args.ruff else None
            updated = align(source, gap, before).encode(encoding)
            if updated != original:
                path.write_bytes(updated)
                print(f"Aligned: {path}")
    except subprocess.CalledProcessError as exc:
        parser.exit(2, f"align_comments: {exc.stderr or str(exc)}\n")
    except (
        OSError,
        UnicodeError,
        SyntaxError,
        tokenize.TokenError,
        ValueError,
    ) as exc:
        parser.exit(2, f"align_comments: {exc}\n")


if __name__ == "__main__":
    main()
