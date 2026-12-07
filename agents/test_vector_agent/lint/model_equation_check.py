# agents/test_vector_agent/lint/model_equation_check.py — the spec's sample
# formulas, worked out again from the MATLAB golden model's lines.
#
# The spec gives some values as a weighted sum of samples:
#   v1 = -0.5*x[m+2] + 1.5*x[m+1] - 0.5*x[m] - 0.5*x[m-1]
# The RTL is checked against these lines (rtl_equation_check.py). The model
# was not, and it is the model that says what "right" is in the dry run.
#
# Why it exists: timing_recovery, 2026-11-30 14:53. The model's mid-point
# interpolator was written as
#   v2m = 0.5*(xm1 - xm - xm2 + xm3);
#   v1m = -0.5*xm1 + 1.5*xm2 - 0.5*xm2 - 0.5*xm3;
# (xm = xb(6), xm1 = xb(5), xm2 = xb(4), xm3 = xb(3)): the right weights on
# the wrong samples, and one sample twice. The loop never locked, the RTL (the
# file that passed on 11-25) was blamed three times and rewritten twice.
#
# How a line is read: every model value whose name starts with a spec
# formula's name (v1, v1m, v1_mid, v1I ...) is worked out as "how much of each
# stored sample does it hold", following plain variables back to the history
# reads (`xm1 = xb(5)`, `xs(4)`, `x(n+2)`). Unlike the RTL check, WHICH sample
# each weight sits on is compared too: a history list is ordered in time, so
# the weights taken in the order of the list's positions must be the spec's
# weights taken in the order of its x[m+k] (the same formula moved along the
# history is fine: that is what the mid-point one is). A common factor 2**k
# is accepted, as in the RTL check.
#
# No MATLAB run and no AI call: plain arithmetic on the text. A line that
# uses anything else than + - * / numbers, variables and history reads (a
# function call, a complex 1i, two different lists) is not read and never
# reported.
#
# One user, one line: matlab_guard (the script is refused before it runs).

from __future__ import annotations

import ast
import re
from fractions import Fraction

from agents.rtl_agent.lint.rtl_equation_check import _linear_from_ast, _text, spec_formulas

Sample = tuple[str, str, int]           # (list name, index variable or "", offset): xb(5) / x(n+2)

_STATEMENT_RE = re.compile(r"^\s*([A-Za-z_]\w*)\s*=(?!=)\s*(.+?)\s*$")
_READ_RE = re.compile(r"\b([A-Za-z_]\w*)\s*\(\s*(?:(\d+)|([A-Za-z_]\w*)\s*(?:([+-])\s*(\d+))?)\s*\)")
_NAME_RE = re.compile(r"\b[A-Za-z_]\w*\b")
_SPEC_SAMPLE_RE = re.compile(r"\w+\[(?:[A-Za-z_]\w*)?(?:([+-]?)(\d+))?\]")
_NEWEST_LAST_RE = r"\b{name}\s*=\s*\[\s*{name}\s*\(\s*2\s*:"            # xb = [xb(2:8), x(n)]
_NEWEST_FIRST_RE = r"\b{name}\s*=\s*\[[^\]\n]*,\s*{name}\s*\(\s*1\s*:"  # xb = [x(n), xb(1:7)]
MIN_SAMPLES = 2


def _statements(code: str):
    """(line number, target, right-hand side) for every `name = expression;`
    of the script, several on one line included; comments and lines with a
    string are left out."""
    for n, line in enumerate((code or "").splitlines(), 1):
        if "'" in line.split("%")[0] or '"' in line:
            continue
        for part in line.split("%")[0].split(";"):
            m = _STATEMENT_RE.match(part)
            if m:
                yield n, m.group(1), m.group(2)


def _weights(rhs: str, variables: dict[str, dict]) -> dict[Sample, Fraction] | None:
    """The right-hand side as weights of history reads, or None when it is
    not a weighted sum of them."""
    tokens: dict[str, dict] = {}

    def keep(value: dict) -> str:
        tokens[f"T{len(tokens)}_"] = value
        return f" T{len(tokens) - 1}_ "

    def read(m: re.Match) -> str:
        if m.group(1) in variables or m.group(3) in variables:
            return m.group(0)                               # not a history read: a product written f(x)
        offset = int(m.group(2)) if m.group(2) else int((m.group(4) or "+") + (m.group(5) or "0"))
        return keep({(m.group(1), m.group(3) or "", offset): Fraction(1)})

    python = _READ_RE.sub(read, rhs)
    python = _NAME_RE.sub(lambda m: m.group(0) if re.fullmatch(r"T\d+_", m.group(0))
                          else keep(variables[m.group(0)]) if m.group(0) in variables else m.group(0), python)
    if not tokens or not re.fullmatch(r"[\dT_\s.+\-*/()]+", python):
        return None
    try:
        value = _linear_from_ast(ast.parse(python.strip(), mode="eval"), {t: t for t in tokens})
    except (SyntaxError, ValueError, ZeroDivisionError, RecursionError):
        return None
    if not isinstance(value, dict):
        return None
    out: dict[Sample, Fraction] = {}
    for token, weight in value.items():
        for sample, w in tokens[token].items():
            out[sample] = out.get(sample, Fraction(0)) + weight * w
    return {k: v for k, v in out.items() if v}


def _spec_by_offset(wanted: dict[str, Fraction]) -> list[Fraction] | None:
    """The spec formula's weights in the order of its samples in time
    (x[m-1], x[m], x[m+1], x[m+2]); None when a sample is not x[m+k] or the
    samples are not next to each other."""
    by_offset: dict[int, Fraction] = {}
    for sample, weight in wanted.items():
        m = _SPEC_SAMPLE_RE.fullmatch(sample)
        if not m:
            return None
        by_offset[int((m.group(1) or "+") + (m.group(2) or "0"))] = weight
    offsets = sorted(by_offset)
    if len(offsets) != len(wanted) or offsets != list(range(offsets[0], offsets[0] + len(offsets))):
        return None
    return [by_offset[o] for o in offsets]


def _same_up_to_power_of_two(spec: list[Fraction], model: list[Fraction]) -> bool:
    ratios = {b / a for a, b in zip(spec, model)}
    if len(ratios) != 1:
        return False
    r = ratios.pop()
    n = r.numerator * r.denominator
    return r > 0 and (r.numerator == 1 or r.denominator == 1) and n & (n - 1) == 0


def _shown(sample: Sample) -> str:
    name, var, offset = sample
    return f"{name}({var}{'+' if offset > 0 else '-' if offset < 0 else ''}{abs(offset) or ''})" if var else f"{name}({offset})"


def model_formula_issues(spec_lines: list[str], code: str) -> list[str]:
    """One sentence for every model value named after a spec formula that
    does not hold the formula's weights on the formula's samples."""
    formulas = {name: (text, _spec_by_offset(wanted)) for name, (text, wanted) in spec_formulas(spec_lines).items()}
    formulas = {name: v for name, v in formulas.items() if v[1]}
    if not formulas:
        return []
    variables: dict[str, dict] = {}
    found, reported = [], set()
    for line, target, rhs in _statements(code):
        value = _weights(rhs, variables)
        if value is None:
            variables.pop(target, None)                     # written with something this check does not read
            continue
        variables[target] = value
        name = next((f for f in formulas if re.fullmatch(rf"{re.escape(f)}(_?[a-z]\w*)?", target, re.IGNORECASE)), None)
        lists = {(s[0], s[1]) for s in value}
        if not name or len(lists) != 1 or len(value) < MIN_SAMPLES or (name, target.lower()) in reported:
            continue
        text, wanted = formulas[name]
        (list_name, index_var), = lists
        ordered = sorted(value.items(), key=lambda kv: kv[0][2])
        positions = [s[2] for s, _ in ordered]
        in_time = [w for _, w in ordered]
        # a fixed history `xb(k)`: newest last unless the script shifts it the other way
        orders = [in_time]
        if not index_var:
            newest_last = re.search(_NEWEST_LAST_RE.format(name=re.escape(list_name)), code)
            newest_first = re.search(_NEWEST_FIRST_RE.format(name=re.escape(list_name)), code)
            orders = [in_time[::-1]] if newest_first and not newest_last else \
                [in_time] if newest_last else [in_time, in_time[::-1]]
        side_by_side = positions == list(range(positions[0], positions[0] + len(positions)))
        if len(value) == len(wanted) and side_by_side and any(_same_up_to_power_of_two(wanted, o) for o in orders):
            continue
        reported.add((name, target.lower()))
        have = " ".join(f"{'-' if w < 0 else '+'} {_text(abs(w))}*{_shown(s)}" for s, w in ordered).removeprefix("+ ")
        want = ", ".join(_text(w) for w in wanted)
        found.append(f"line {line}: `{target} = {' '.join(rhs.split())}` is not the spec's formula. Worked out from "
                     f"this line and the lines that feed it, {target} = {have}. The spec says `{text}`: "
                     f"{len(wanted)} samples next to each other in time with the weights {want}, taken from the "
                     f"oldest sample to the newest. The same formula may be moved along the history (the mid-point "
                     f"value uses it two samples earlier), but every term keeps its place: write the spec's line "
                     f"with each x[m+k] replaced by the history read for that sample, one term per sample, never "
                     f"one sample twice")
    return found


def model_formula_reject(spec: dict | None, code: str) -> str | None:
    """Why the script is rejected: its values named after a spec formula do
    not compute that formula; None when they do, or nothing could be read."""
    lines: list[str] = []
    for key in ("behavior", "constraints", "assumptions", "description"):
        value = (spec or {}).get(key)
        lines += [item for item in (value if isinstance(value, list) else [value]) if isinstance(item, str) and item]
    found = model_formula_issues(lines, code or "")
    if not found:
        return None
    return ("the model does not compute the spec's formula, so its expected outputs would be wrong on every beat "
            "while the RTL may be right (timing_recovery 2026-11-30: the mid-point interpolator read the wrong "
            "samples, the loop never locked and a correct RTL was blamed three times): " + "; ".join(found[:4]))
