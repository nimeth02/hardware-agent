# agents/utils/lint_utils.py — turn raw xvhdl output into stable, actionable
# lint issues (shared by the RTL and testbench linters).

from __future__ import annotations

import re

# "[C:/Users/.../tmpab12cd/counter4_tb.vhd:30]" -> "[counter4_tb.vhd:30]"
_TEMP_PATH_RE = re.compile(r"\[(?:[A-Za-z]:)?[^\[\]]*?[\\/]([^\\/\[\]]+:\d+)\]")
_LINE_REF_RE = re.compile(r"\[[^\[\]]*?:(\d+)\]")


_QUOTED_RE = re.compile(r"'(\w+)'")
# One bad declaration or one unbalanced line makes xvhdl report a chain of
# errors about the same symbols and the statements around them. Those kinds
# are never the root cause; the first error of the region is.
_FOLLOW_ON_RE = re.compile(
    r"is not a variable|is illegal in an expression|is not a signal"
    r"|syntax error near '(?:begin|end|if|then|else|;|\)|,)'", re.IGNORECASE)
# "'mu_s1' is not declared" is a follow-on only when a broken declaration (a
# kept error that is not itself a missing name) sits in the same region.
# Seven different missing names are seven root errors: timing_recovery
# 16:03 (2026-11-02) showed one, hid six, and two fix rounds changed nothing.
_UNDECLARED_RE = re.compile(r"is not declared", re.IGNORECASE)
# the summary xvhdl prints after any error: never information on its own
_ALWAYS_HIDDEN_RE = re.compile(r"ignored due to previous errors", re.IGNORECASE)
CASCADE_WINDOW = 40          # lines after a kept error within which follow-ons are hidden


def collapse_follow_on_errors(errors: list[tuple[int | None, str]]) -> tuple[list[str], int]:
    """Keep the root compiler errors, hide their follow-ons. `errors` are
    (line number or None, text) in compiler order. An error is a follow-on
    when it comes within CASCADE_WINDOW lines of the previous error (so a
    dense chain counts as one region) and either has a follow-on wording,
    names a symbol quoted in a kept error, or is a missing name after a
    broken declaration in the same region. Returns (kept texts, number
    hidden). Identical texts are kept once."""
    kept: list[str] = []
    seen: set[str] = set()
    symbols: set[str] = set()
    hidden = 0
    previous: int | None = None
    broken_region = False        # a kept error in this region that is not a missing name
    for line, text in errors:
        if text in seen or _ALWAYS_HIDDEN_RE.search(text):
            hidden += 1
            continue
        near = line is not None and previous is not None and 0 <= line - previous <= CASCADE_WINDOW
        previous = line if line is not None else previous
        if not near:
            broken_region = False
        names = set(_QUOTED_RE.findall(text))
        undeclared = bool(_UNDECLARED_RE.search(text))
        follow_on = _FOLLOW_ON_RE.search(text) or (undeclared and broken_region)
        if near and (follow_on or names & symbols):
            hidden += 1
            continue
        kept.append(text)
        seen.add(text)
        symbols |= names
        broken_region = broken_region or not undeclared
    return kept, hidden


# "found '4' definitions of operator "&", cannot determine exact overloaded
# matching definition": TOO MANY operators fit, the opposite of "found '0'
# definitions" (none fits, a missing conversion). It comes from an operator
# with a literal operand written directly inside a type conversion:
#   r0_int := to_integer(unsigned(s_axis_tdata(1) & "0"));
# A conversion accepts any closely related type, so nothing says whether "0"
# is an unsigned, a signed or a std_logic_vector. viterbi_decoder 2026-11-30:
# the same line came back for 7 fix rounds; the bare message gave no fix.
_MANY_DEFINITIONS_RE = re.compile(r"found '(\d+)' definitions of operator \"([^\"]+)\"")
_CONVERSION_RE = re.compile(r"\b(unsigned|signed|std_u?logic_vector)\s*\(", re.IGNORECASE)


def _closing(text: str, start: int) -> int | None:
    """Index of the `)` that closes the `(` just before `start`."""
    depth = 1
    for i in range(start, len(text)):
        depth += {"(": 1, ")": -1}.get(text[i], 0)
        if depth == 0:
            return i
    return None


def _has_at_top_level(text: str, operator: str) -> bool:
    """True when `operator` stands in `text` outside every bracket and quote."""
    depth, quoted = 0, False
    for i, ch in enumerate(text):
        if ch == '"':
            quoted = not quoted
        elif not quoted:
            depth += {"(": 1, ")": -1}.get(ch, 0)
            if depth == 0 and text.startswith(operator, i):
                return True
    return False


def ambiguous_operator_hint(message: str, source_line: str | None) -> str | None:
    """The plain meaning of "found 'N' definitions of operator" for N >= 2, and
    the corrected line when the operator sits directly inside a conversion."""
    m = _MANY_DEFINITIONS_RE.search(message)
    if not m or int(m.group(1)) < 2:
        return None
    operator = m.group(2)
    hint = (f"  [{m.group(1)} versions of `{operator}` fit, so the compiler cannot choose: this is NOT a missing "
            f"conversion. The `{operator}` has an operand whose type is not stated (a literal such as \"0\", or "
            f"a single bit) and it is written directly inside a type conversion, which accepts several types. "
            f"State the type with a QUALIFIED expression, an apostrophe before the bracket: "
            f"`unsigned'(a {operator} \"0\")`, not `unsigned(a {operator} \"0\")`; or assign the `{operator}` "
            f"result to a declared signal or variable first and convert that name.")
    line = (source_line or "").split("--")[0].rstrip()
    for conv in _CONVERSION_RE.finditer(line):
        end = _closing(line, conv.end())
        if end is not None and _has_at_top_level(line[conv.end():end], operator):
            fixed = f"{line[:conv.start()]}{conv.group(1)}'({line[conv.end():]}".strip()
            return hint + f" Corrected line: `{fixed}`]"
    return hint + "]"


# Two more messages whose bare text names no fix (viterbi_decoder 2026-12-01,
# the same three lines "Still open" round after round). Both hints are given
# only when the declaration found in the file proves the cause.
#
#   signal metrics : std_logic_vector(3 downto 0);      -- meant: a table of four 7-bit numbers
#   metrics(0) <= (others => '0');      [VRFC 10-1478] type of aggregate cannot be determined
#   metrics(1) <= to_unsigned(127, 7);  [VRFC 10-3763] type error ... expected type 'std_ulogic'
# `metrics` is ONE vector, so `metrics(k)` is one bit.
_ONE_BIT_TARGET_RE = re.compile(r"expected type 'std_u?logic'|type of aggregate cannot be determined", re.IGNORECASE)
_INDEXED_TARGET_RE = re.compile(r"^\s*(\w+)\s*\(([^()]*)\)\s*(?:<=|:=)")
_VECTOR_DECL = r"\b(?:signal|variable)\s+[^;:]*\b{name}\b[^;:]*:\s*((?:std_u?logic_vector|unsigned|signed)\s*\([^;]*?\))\s*(?::=|;)"
#   m_axis_tlast_i <= (out_count = 31);   [VRFC 10-724] found '0' definitions of operator "="
# A comparison gives true/false (BOOLEAN); a std_logic takes '1' or '0'.
_NO_DEFINITION_RE = re.compile(r"found '0' definitions of operator \"(=|/=|<|<=|>|>=)\"")
_PLAIN_ASSIGN_RE = re.compile(r"^\s*([\w.]+(?:\s*\([^()]*\))?)\s*(<=|:=)\s*(.+?)\s*;\s*$")
_BIT_DECL = r"\b{name}\b[^;:()]*:\s*(?:(?:in|out|inout|buffer)\s+)?std_u?logic\b(?!_)"
_COMPARISON_RE = re.compile(r"(?<![<>/:=])(?:/=|>=|<=|=|<|>)(?![=>])")


def one_bit_target_hint(message: str, source_line: str | None, source: str) -> str | None:
    """A several-bit value is given to `name(k)` while `name` is declared as
    one vector: say so, and show the array type a table of numbers needs."""
    target = _INDEXED_TARGET_RE.match((source_line or "").split("--")[0])
    if not target or not _ONE_BIT_TARGET_RE.search(message):
        return None
    name = target.group(1)
    decl = re.search(_VECTOR_DECL.format(name=re.escape(name)), source, re.IGNORECASE)
    if not decl:
        return None
    declared = " ".join(decl.group(1).split())
    return (f"  [`{name}` is declared as ONE vector, `{declared}`, so `{name}({target.group(2).strip()})` is ONE "
            f"bit and a value several bits wide cannot be given to it. If `{name}` is meant to hold several "
            f"numbers (a table), declare an array type in the architecture's declarations and give the signal "
            f"that type: `type {name}_t is array (0 to N-1) of unsigned(W-1 downto 0);` then "
            f"`signal {name} : {name}_t;` (N numbers of W bits each). `{name}(k)` is then one whole W-bit "
            f"number and this line compiles as it is. If one bit really is meant, give it '0' or '1'.]")


def comparison_to_bit_hint(message: str, source_line: str | None, source: str) -> str | None:
    """`flag <= (count = 31);` with a std_logic `flag`: a comparison is
    true/false, not '1'/'0'. Both legal ways to write it are given."""
    line = (source_line or "").split("--")[0]
    assign = _PLAIN_ASSIGN_RE.match(line)
    if not assign or not _NO_DEFINITION_RE.search(message) or re.search(r"\b(?:when|if|then)\b", line, re.IGNORECASE):
        return None
    target, arrow, cond = assign.groups()
    name = re.match(r"[\w.]+", target).group(0)
    if not re.search(_BIT_DECL.format(name=re.escape(name)), source, re.IGNORECASE) or not _COMPARISON_RE.search(cond):
        return None
    if cond.startswith("(") and _closing(cond, 1) == len(cond) - 1:
        cond = cond[1:-1].strip()
    return (f"  [a comparison gives true/false (BOOLEAN) and `{name}` is a std_logic, which takes '1' or '0': VHDL "
            f"does not turn one into the other by itself. Corrected, INSIDE a process: "
            f"`if {cond} then {target} {arrow} '1'; else {target} {arrow} '0'; end if;`"
            + (f" Corrected, OUTSIDE a process: `{target} <= '1' when {cond} else '0';`" if arrow == "<=" else "")
            + "]")


def compiler_hint(message: str, source_line: str | None, source: str) -> str | None:
    """The plain meaning (and, where it can be worked out, the corrected line)
    for the compiler messages that name no fix; None for every other message."""
    return (ambiguous_operator_hint(message, source_line)
            or one_bit_target_hint(message, source_line, source)
            or comparison_to_bit_hint(message, source_line, source))


def compiler_errors(output: str, source: str, returncode: int, label: str | None = None) -> list[dict]:
    """ERROR lines from a compiler run as {"code": "compile_error", "detail"}.

    The temp-directory path is stripped so identical errors produce identical
    details (the agents' stall detection fingerprints them), the quoted source
    line is appended so the fixing LLM sees exactly what to change, and
    follow-on errors are hidden so it fixes the root causes first.
    """
    lines = source.splitlines()
    errors: list[tuple[int | None, str]] = []
    hints: dict[str, str] = {}
    for raw in output.splitlines():
        text = raw.strip()
        if not text.startswith("ERROR"):
            continue
        text = _TEMP_PATH_RE.sub(r"[\1]", text)
        m = _LINE_REF_RE.search(text)
        n = int(m.group(1)) if m else None
        quoted = lines[n - 1] if n is not None and 0 < n <= len(lines) else None
        hint = compiler_hint(text, quoted, source)
        if quoted is not None:
            text += f"  >> line {n}: {quoted.strip()}"
        if hint:
            hints[text] = hint
        errors.append((n, text))
    # the hint is added AFTER the follow-ons are sorted out: its own quoted
    # words ('0', '1') must not make a later root error look like a follow-on
    kept, hidden = collapse_follow_on_errors(errors)
    kept = [text + hints.get(text, "") for text in kept]
    if hidden:
        kept.append(f"{hidden} follow-on error(s) hidden: they come from the error(s) above "
                    f"(a bad declaration or an unbalanced statement breaks everything after it). "
                    f"Fix those first; the code is compiled again afterwards.")
    if returncode != 0 and not kept:
        kept.append(f"Compiler exited with code {returncode}.")
    prefix = f"{label}: " if label else ""
    return [{"code": "compile_error", "detail": prefix + e} for e in kept]
