# agents/rtl_agent/lint/rtl_frame_part.py — a design that works in phases
# (receive a frame, work on it, send the results) must use the tested FRAME
# PART of skills/RTL/tables_and_phases.md unchanged.
#
# 2026-12-02, CFO estimator run 9d43d11a: the RTL added an idle phase that
# took the first sample of every frame without storing it; each frame then
# used one sample of the next, the 5th answer never came, and the analyst
# could only report "expected 405 got 230". The same receive / work / send
# handling, copied unchanged with only the maths written per design, gave 0
# mismatches in xsim for that CFO estimator and for the Viterbi decoder of
# run c0118708, also with random input pauses and m_axis_tready stalls.
#
# The two blocks are read from the rules file itself, so the file the RTL
# worker reads and the copy checked here can never differ. Lines are
# compared without comments, spaces or letter case.
#
# Reported:
#   frame_part_missing  the RTL declares its own phase type (an enumeration)
#                       but not the frame part, or only one of its blocks
#   frame_part_changed  a line of a copied block differs from the rules file
#   frame_part_wiring   a wiring line above the blocks is missing or wrong
#                       (restart button, out_ready, the three output ports)

from __future__ import annotations

import re
from functools import lru_cache

from agents.rtl_agent.lint.rtl_widths import strip_comments
from services.config import REPO_ROOT

RULES_FILE = REPO_ROOT / "skills" / "RTL" / "tables_and_phases.md"
RULES_NAME = "tables_and_phases.md"
BLOCKS = ("declarations", "control")

# `type state_t is (S_IDLE, S_RECV, ...)`: an enumeration, not `is array (` or `is range`
_ENUM_TYPE_RE = re.compile(r"^\s*type\s+(\w+)\s+is\s*\(\s*[A-Za-z]\w*\s*[,)]", re.IGNORECASE | re.MULTILINE)
_STREAM_PORTS_RE = re.compile(r"\bs_axis_tvalid\b.*?\bm_axis_tvalid\b|\bm_axis_tvalid\b.*?\bs_axis_tvalid\b",
                              re.IGNORECASE | re.DOTALL)


def _norm(line: str) -> str:
    """One line as compared: no comment, single spaces, lower case."""
    return " ".join(line.split("--", 1)[0].split()).lower()


def marked_blocks(text: str, part: str, names: tuple[str, ...]) -> dict[str, list[tuple[int, str]]]:
    """{block name: [(line number, normalised line), ...]} for the first copy
    of each block `-- ===== <part>: <name> ... =====` ... `-- ===== <part> END`
    in `text`. A block with no END marker runs to the end."""
    begin_re = re.compile(rf"--\s*=+\s*{re.escape(part)}:\s*({'|'.join(names)})\b", re.IGNORECASE)
    end_re = re.compile(rf"--\s*=+\s*{re.escape(part)} END\b", re.IGNORECASE)
    found: dict[str, list[tuple[int, str]]] = {}
    current: str | None = None
    for n, line in enumerate(text.splitlines(), start=1):
        if current is None:
            m = begin_re.search(line)
            if m and m.group(1).lower() not in found:
                current = m.group(1).lower()
                found[current] = []
        elif end_re.search(line):
            current = None
        elif _norm(line):
            found[current].append((n, _norm(line)))
    return found


def block_differences(copied: dict[str, list[tuple[int, str]]], template: dict[str, list[str]], part: str,
                      rules_name: str, names: tuple[str, ...], codes: tuple[str, str], hint: str) -> list[dict]:
    """The first difference of each block between the RTL's copy and the
    rules file: a missing block, a changed line, a cut block, an added line.
    `codes` = (missing code, changed code); `hint` ends a changed-line detail."""
    missing_code, changed_code = codes
    issues: list[dict] = []
    for block in names:
        if block not in copied:
            issues.append({"code": missing_code,
                           "detail": f"the block \"{part}: {block}\" of {rules_name} is not in the RTL; "
                                     f"copy it unchanged, marker lines included."})
            continue
        rows, want = copied[block], template[block]
        for k, expected in enumerate(want):
            if k >= len(rows):
                after = rows[-1][0] if rows else "the marker"
                issues.append({"code": changed_code,
                               "detail": f"block \"{part}: {block}\" ends after line {after}, but the "
                                         f"tested copy goes on with `{expected}`. Copy the block of "
                                         f"{rules_name} unchanged."})
                break
            n, got = rows[k]
            if got != expected:
                issues.append({"code": changed_code,
                               "detail": f"line {n}: `{got}` is not the tested {part.lower()}, which has "
                                         f"`{expected}` here (block \"{part}: {block}\"). Copy the block "
                                         f"of {rules_name} unchanged: {hint}"})
                break
        else:
            if len(rows) > len(want):
                n, extra = rows[len(want)]
                issues.append({"code": changed_code,
                               "detail": f"line {n}: `{extra}` was added inside block \"{part}: "
                                         f"{block}\", which ends one line earlier in the tested copy. Move "
                                         f"it out of the block."})
    return issues


def _blocks(text: str) -> dict[str, list[tuple[int, str]]]:
    return marked_blocks(text, "FRAME PART", BLOCKS)


@lru_cache(maxsize=1)
def _template_from_rules() -> dict[str, list[str]]:
    blocks = _blocks(RULES_FILE.read_text(encoding="utf-8"))
    return {name: [line for _, line in rows] for name, rows in blocks.items()}


def _port_declared(code: str, name: str) -> bool:
    return re.search(rf"\b{name}\s*:\s*(in|out)\b", code, re.IGNORECASE) is not None


def _has_line(code_lines: list[str], wanted: str) -> bool:
    return _norm(wanted) in code_lines


def _wiring_issues(spec: dict, code: str) -> list[dict]:
    lines = [_norm(ln) for ln in code.splitlines()]
    wanted: list[tuple[str, str]] = []          # (line that must be there, why)
    reset = spec.get("reset") if isinstance(spec.get("reset"), dict) else {}
    name, active = reset.get("name"), str(reset.get("active", "")).lower()
    if name and active in ("low", "high"):
        line = f"reset_i <= not {name};" if active == "low" else f"reset_i <= {name};"
        wanted.append((line, f"the restart button `{name}` is active {active}"))
    elif not any(ln.startswith("reset_i <=") for ln in lines):
        wanted.append(("reset_i <= not rst_n;", "reset_i must follow the restart button"))
    if _port_declared(code, "m_axis_tready"):
        wanted.append(("out_ready <= m_axis_tready;", "the entity has m_axis_tready"))
    else:
        wanted.append(("out_ready <= '1';", "the entity has no m_axis_tready"))
    wanted.append(("s_axis_tready <= s_tready_i;", "the port must show the frame part's ready"))
    wanted.append(("m_axis_tvalid <= m_tvalid_i;", "the port must show the frame part's valid"))
    if _port_declared(code, "m_axis_tlast"):
        wanted.append(("m_axis_tlast <= m_tlast_i;", "the entity has m_axis_tlast"))
    missing = [(line, why) for line, why in wanted if not _has_line(lines, line)]
    if not missing:
        return []
    listed = "; ".join(f"`{line}` ({why})" for line, why in missing)
    return [{"code": "frame_part_wiring",
             "detail": f"wiring of the frame part to the ports: missing {listed}. These lines go right "
                       f"above block 2 (\"FRAME PART: control\"), as in {RULES_NAME}; write each one once "
                       f"and nowhere else."}]


def frame_part_issues(spec: dict, code: str, template: dict[str, list[str]] | None = None) -> list[dict]:
    """Findings for a phased design that does not carry the tested frame part
    unchanged. [] for streaming designs (no phase type, no frame part)."""
    template = template or _template_from_rules()
    if not all(template.get(b) for b in BLOCKS):
        return []                                       # rules file without the part: nothing to compare
    if not _STREAM_PORTS_RE.search(code):
        return []
    copied = _blocks(code)
    plain = strip_comments(code)
    enum = _ENUM_TYPE_RE.search(plain)
    if not copied and not enum:
        return []                                       # a streaming design: not this file's kind
    issues: list[dict] = []
    if not copied:
        line = plain[:enum.start(1)].count("\n") + 1
        issues.append({
            "code": "frame_part_missing",
            "detail": f"line {line}: `type {enum.group(1)}` makes this a design that works in phases (receive "
                      f"a frame, work, send). Such a design uses the tested FRAME PART of {RULES_NAME}: copy "
                      f"its two blocks unchanged (marker lines included), delete this phase type and the "
                      f"counters and s_axis_tready / m_axis_tvalid / m_axis_tlast lines of your own, and write "
                      f"only p_math (inputs on `phase = S_RECV and take = '1'`, number in_cnt; work on "
                      f"`phase = S_WORK`, tick work_cnt) and the m_axis_tdata line (output out_cnt)."})
        return issues
    issues += block_differences(copied, template, "FRAME PART", RULES_NAME, BLOCKS,
                                ("frame_part_missing", "frame_part_changed"),
                                "change the maths in p_math, never the frame part.")
    issues += _wiring_issues(spec, code)
    return issues
