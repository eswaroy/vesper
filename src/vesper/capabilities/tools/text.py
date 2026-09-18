"""Comparing and merging text files: ``text.diff_and_merge``.

Two modes, one capability, because the request is the same one ("what changed
between these, and can you put them together") and the second mode is the first
with a third file:

- **two files** → a unified diff, the format every editor, review tool and patch
  program already reads.
- **two files and their common ancestor** → a three-way merge, taking each side's
  changes where they do not overlap and marking the places where they do.

The merge is line-based diff3 over :mod:`difflib`: find the lines where *both*
sides still agree with the base, and resolve each region between those anchors.
Where one side changed a region and the other did not, the change wins; where both
changed it the same way, it is taken once; where both changed it differently, the
region becomes a conflict block. **Conflicts are marked, never guessed** — a merge
tool that silently picks a side loses work, and nothing downstream can tell.
"""

from difflib import SequenceMatcher, unified_diff
from pathlib import Path

from vesper.capabilities.errors import CapabilityError, PreconditionError

CONFLICT_START = "<<<<<<<"
CONFLICT_BASE = "|||||||"
CONFLICT_SPLIT = "======="
CONFLICT_END = ">>>>>>>"


def diff_and_merge(left_path: str, right_path: str, base_path: str = "") -> dict:
    left, right = Path(left_path), Path(right_path)
    left_lines = _read(left)
    right_lines = _read(right)

    if base_path:
        base = Path(base_path)
        merged, conflicts = _merge3(_read(base), left_lines, right_lines, left.name, right.name)
        output = Path(f"{left.stem}.merged{left.suffix}")
        text = "".join(merged)
        added = removed = None
    else:
        lines = list(
            unified_diff(
                left_lines, right_lines, fromfile=left.name, tofile=right.name, lineterm="\n"
            )
        )
        merged, conflicts = lines, 0
        output = Path(f"{left.stem}-vs-{right.stem}.diff")
        text = "".join(_terminated(line) for line in lines)
        added = sum(1 for line in lines[2:] if line.startswith("+"))
        removed = sum(1 for line in lines[2:] if line.startswith("-"))

    try:
        output.write_text(text, encoding="utf-8", newline="")
    except OSError as error:
        raise CapabilityError(f"could not write {output.name}: {error}") from None

    return {
        "artifact": output.name,
        "mode": "merge" if base_path else "diff",
        "conflicts": conflicts,
        "added_lines": added if added is not None else 0,
        "removed_lines": removed if removed is not None else 0,
        "identical": left_lines == right_lines,
    }


# ------------------------------------------------------------------ the merge
def _merge3(
    base: list[str], left: list[str], right: list[str], left_name: str, right_name: str
) -> tuple[list[str], int]:
    """diff3: resolve each region between the lines both sides left untouched."""
    left_of = _line_map(base, left)
    right_of = _line_map(base, right)

    anchors: list[tuple[int, int, int]] = []
    next_left = next_right = 0
    for index in range(len(base)):
        in_left, in_right = left_of.get(index), right_of.get(index)
        if (
            in_left is not None
            and in_right is not None
            and in_left >= next_left
            and in_right >= next_right
        ):
            anchors.append((index, in_left, in_right))
            next_left, next_right = in_left + 1, in_right + 1

    merged: list[str] = []
    conflicts = 0
    at_base = at_left = at_right = 0
    for index, in_left, in_right in [*anchors, (len(base), len(left), len(right))]:
        region, conflicted = _resolve(
            base[at_base:index],
            left[at_left:in_left],
            right[at_right:in_right],
            left_name,
            right_name,
        )
        merged.extend(region)
        conflicts += conflicted
        if index < len(base):
            merged.append(base[index])
        at_base, at_left, at_right = index + 1, in_left + 1, in_right + 1
    return merged, conflicts


def _resolve(
    base: list[str], left: list[str], right: list[str], left_name: str, right_name: str
) -> tuple[list[str], int]:
    if left == right:  # both sides agree, including "neither touched it"
        return left, 0
    if base == left:  # only the right side changed here
        return right, 0
    if base == right:
        return left, 0
    block = [
        _terminated(f"{CONFLICT_START} {left_name}"),
        *_all_terminated(left),
        _terminated(f"{CONFLICT_BASE} base"),
        *_all_terminated(base),
        _terminated(CONFLICT_SPLIT),
        *_all_terminated(right),
        _terminated(f"{CONFLICT_END} {right_name}"),
    ]
    return block, 1


def _line_map(base: list[str], other: list[str]) -> dict[int, int]:
    """Base line number → the line of ``other`` it is unchanged in."""
    mapping: dict[int, int] = {}
    for block in SequenceMatcher(None, base, other, autojunk=False).get_matching_blocks():
        for offset in range(block.size):
            mapping[block.a + offset] = block.b + offset
    return mapping


# ------------------------------------------------------------------ helpers
def _read(path: Path) -> list[str]:
    try:
        return path.read_text(encoding="utf-8").splitlines(keepends=True)
    except UnicodeDecodeError:
        raise PreconditionError(
            f"{path.name} is not UTF-8 text; this compares text files, not binaries"
        ) from None
    except OSError as error:
        raise PreconditionError(f"could not read {path.name}: {error}") from None


def _terminated(line: str) -> str:
    return line if line.endswith("\n") else line + "\n"


def _all_terminated(lines: list[str]) -> list[str]:
    """A conflict block's markers must start on their own line, whatever the last line did."""
    if not lines:
        return []
    return [*lines[:-1], _terminated(lines[-1])]
