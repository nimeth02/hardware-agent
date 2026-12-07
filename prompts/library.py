# prompts/library.py — reads the prompt files (prompts/<worker>/<piece>.prompty)
# with Microsoft's Prompty package and fills in their blanks.
#
# Each file is in the Prompty format: a header between two "---" lines, then
# the prompt text exactly as the AI receives it. The header holds:
#   name         the piece's name, e.g. rtl/retry (= its path without .prompty)
#   description  when the piece is sent and what it is for
#   metadata     version (raise it by 1 whenever the text changes),
#                used_by (the code file that sends it), notes (optional history)
#   inputs       the blanks, one entry each (name, kind, description, required);
#                left out when the piece has no blanks
#   template     how blanks are filled: Jinja2, Prompty's usual choice
#
# The workers call one function for every prompt:
#   get_prompt("rtl/fix")                  a piece without blanks
#   get_prompt("rtl/retry", ATTEMPT=2)     a piece with blanks
#
# A blank is written {{ATTEMPT}}. Jinja2 puts the value in as it is, so "<="
# and "&" in VHDL stay unchanged. Single { } in the text (JSON examples) are
# left alone.
#
# One thing is done here instead of by Prompty: Prompty's reader drops the
# blank lines at the top of a text, but 15 pieces start with a blank line that
# separates them from the piece they are added after. So the text is taken
# from the file as written, and Prompty is used for the header and the filling.
#
#   python -m prompts.library      lists every prompt with version and blanks

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

import prompty
from jinja2 import Environment, meta
from prompty.model import Agent

PROMPTS_DIR = Path(__file__).resolve().parent
SUFFIX = ".prompty"


class PromptError(ValueError):
    """A prompt file is missing or broken, or a blank was not filled in."""


def names() -> list[str]:
    """Every prompt piece, e.g. ["implementation/decision", ..., "testbench/system"]."""
    return sorted(p.relative_to(PROMPTS_DIR).with_suffix("").as_posix()
                  for p in PROMPTS_DIR.glob(f"*/*{SUFFIX}"))


def _text_as_written(path: Path) -> str:
    """The prompt text after the header, blank lines at the top kept."""
    raw = path.read_text(encoding="utf-8")
    end = raw.find("\n---\n", 3) if raw.startswith("---\n") else -1
    if end < 0:
        raise PromptError(f"{path}: the file must start with a header between two '---' lines")
    return raw[end + len("\n---\n"):]


def _blanks_in(text: str) -> list[str]:
    return sorted(meta.find_undeclared_variables(Environment().parse(text)))


@lru_cache(maxsize=None)
def load(name: str) -> Agent:
    """The prompt as Prompty reads it, header checked; read once per run.
    agent.instructions is the text exactly as written in the file."""
    path = PROMPTS_DIR / f"{name}{SUFFIX}"
    if not path.is_file():
        raise PromptError(f"no prompt named '{name}' (looked for {path})")
    try:
        agent = prompty.load(path)
    except Exception as e:                 # broken header: say which file
        raise PromptError(f"{path}: Prompty cannot read it: {e}") from e
    agent.instructions = _text_as_written(path)
    info = agent.metadata or {}
    problems = []
    if agent.name != name:
        problems.append(f"the header says name '{agent.name}' but the file is '{name}'")
    if not (agent.description or "").strip():
        problems.append("the header has no description")
    if not isinstance(info.get("version"), int) or info["version"] < 1:
        problems.append("metadata.version must be a whole number from 1 up")
    if not info.get("used_by"):
        problems.append("metadata.used_by is missing")
    declared = sorted(p.name for p in agent.inputs or [])
    found = _blanks_in(agent.instructions)
    if declared != found:
        problems.append(f"the header's inputs {declared} do not match the blanks in the text {found}")
    if problems:
        raise PromptError(f"{path}: " + "; ".join(problems))
    return agent


def blanks(name: str) -> list[str]:
    """The names to fill in for this prompt (its header's inputs)."""
    return sorted(p.name for p in load(name).inputs or [])


def get_prompt(name: str, **values) -> str:
    """The prompt text, with its blanks filled in when it has any.

    Stops with PromptError if a blank is left out or a value has no blank,
    instead of sending the AI a half-filled prompt (Jinja2 alone would leave
    a missing blank empty)."""
    agent = load(name)
    needed = set(blanks(name))
    missing, extra = sorted(needed - values.keys()), sorted(values.keys() - needed)
    if missing or extra:
        raise PromptError(f"prompt '{name}': missing blanks {missing}, unknown values {extra}")
    if not needed:
        return agent.instructions          # nothing to fill: the text as written
    return prompty.render(agent, {k: str(v) for k, v in values.items()})


def _main() -> None:
    rows = []
    for n in names():
        info = load(n).metadata or {}
        used_by = info["used_by"] if isinstance(info["used_by"], str) else ", ".join(info["used_by"])
        rows.append((n, str(info["version"]), ", ".join(blanks(n)) or "-", used_by))
    widths = [max(len(r[i]) for r in rows + [("name", "ver", "blanks", "used by")]) for i in range(3)]
    print(f"{'name':<{widths[0]}}  {'ver':<{widths[1]}}  {'blanks':<{widths[2]}}  used by")
    for r in rows:
        print(f"{r[0]:<{widths[0]}}  {r[1]:<{widths[1]}}  {r[2]:<{widths[2]}}  {r[3]}")
    print(f"\n{len(rows)} prompts in {PROMPTS_DIR}")


if __name__ == "__main__":
    _main()
