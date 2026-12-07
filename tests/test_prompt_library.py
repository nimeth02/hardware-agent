# tests/test_prompt_library.py — checks the prompt files (prompts/<worker>/<piece>.prompty,
# Prompty format) and get_prompt, the one call that reads them and fills in
# their blanks (prompts/library.py).

from pathlib import Path

import prompty
import pytest

from prompts import library
from prompts.library import PromptError, blanks, get_prompt, load, names

REPO_ROOT = Path(__file__).resolve().parents[1]
HEADER = """---
name: w/p
description: a test piece
metadata:
  version: 1
  used_by: x.py
{inputs}template:
  format:
    kind: jinja2
  parser:
    kind: prompty
---
"""
ONE_INPUT = "inputs:\n- name: X\n  kind: string\n  description: a blank\n  required: true\n"


def _used_by(name: str) -> list[str]:
    used_by = load(name).metadata["used_by"]
    return used_by if isinstance(used_by, list) else [used_by]


def test_every_piece_loads_with_a_full_header():
    # load() checks name, description, metadata.version, metadata.used_by and
    # that the header's inputs are exactly the blanks in the text
    assert len(names()) == 32
    for name in names():
        agent = load(name)
        assert agent.instructions.strip(), name
        for path in _used_by(name):
            assert (REPO_ROOT / path).is_file(), f"{name}: used_by {path} does not exist"


def test_every_file_opens_with_prompty_itself():
    for name in names():
        agent = prompty.load(library.PROMPTS_DIR / f"{name}.prompty")
        assert agent.template.format.kind == "jinja2" and agent.template.parser.kind == "prompty", name


def test_every_piece_is_sent_by_its_used_by_file():
    for name in names():
        for path in _used_by(name):
            assert f'"{name}"' in (REPO_ROOT / path).read_text(encoding="utf-8"), f"{name} is not in {path}"


def test_a_piece_without_blanks_comes_back_as_written():
    raw = (library.PROMPTS_DIR / "rtl/fix.prompty").read_text(encoding="utf-8")
    assert raw.endswith(get_prompt("rtl/fix"))
    assert get_prompt("rtl/fix").startswith("\n\n")       # the blank lines that separate it are kept


def test_filling_keeps_vhdl_symbols_and_brackets_unchanged():
    value = 'a <= b & "c" {"x": 1} {{ Z }}'
    out = get_prompt("rtl/retry", ATTEMPT=value)
    assert value in out                                    # put in as it is, not filled again
    assert "&lt;" not in out and "&amp;" not in out and "{{ATTEMPT}}" not in out
    assert out.startswith("\n\n")


def test_filling_matches_the_old_replace():
    raw = load("testbench/streaming_hint").instructions
    old_style = raw.replace("{{PAYLOAD}}", "{PAYLOAD}").replace("{{WIRES}}", "{WIRES}")
    expected = old_style.replace("{PAYLOAD}", "exp_tdata").replace("{WIRES}", "- line one\n- line two")
    assert get_prompt("testbench/streaming_hint", PAYLOAD="exp_tdata", WIRES="- line one\n- line two") == expected


def test_missing_or_unknown_blank_stops_the_run():
    with pytest.raises(PromptError, match=r"missing blanks \['ATTEMPT'\]"):
        get_prompt("rtl/retry")
    with pytest.raises(PromptError, match=r"unknown values \['ATEMPT'\]"):
        get_prompt("rtl/retry", ATTEMPT=2, ATEMPT=2)
    with pytest.raises(PromptError, match=r"unknown values \['ATTEMPT'\]"):
        get_prompt("rtl/fix", ATTEMPT=2)
    with pytest.raises(PromptError, match="no prompt named"):
        get_prompt("rtl/does_not_exist")


def _write_prompt(tmp_path, monkeypatch, content: str) -> None:
    (tmp_path / "w").mkdir()
    (tmp_path / "w" / "p.prompty").write_bytes(content.encode("utf-8"))
    monkeypatch.setattr(library, "PROMPTS_DIR", tmp_path)
    library.load.cache_clear()


@pytest.fixture(autouse=True)
def _fresh_cache():
    yield
    library.load.cache_clear()


def test_a_blank_missing_from_the_header_is_refused(tmp_path, monkeypatch):
    _write_prompt(tmp_path, monkeypatch, HEADER.format(inputs="") + "hello {{X}}")
    with pytest.raises(PromptError, match=r"inputs \[\] do not match the blanks in the text \['X'\]"):
        get_prompt("w/p", X=1)


def test_a_header_input_missing_from_the_text_is_refused(tmp_path, monkeypatch):
    _write_prompt(tmp_path, monkeypatch, HEADER.format(inputs=ONE_INPUT) + "hello")
    with pytest.raises(PromptError, match=r"inputs \['X'\] do not match the blanks in the text \[\]"):
        get_prompt("w/p", X=1)


def test_a_header_without_a_version_is_refused(tmp_path, monkeypatch):
    _write_prompt(tmp_path, monkeypatch, HEADER.format(inputs="").replace("  version: 1\n", "") + "hello")
    with pytest.raises(PromptError, match="metadata.version"):
        get_prompt("w/p")


def test_windows_line_endings_are_read_as_plain_newlines(tmp_path, monkeypatch):
    _write_prompt(tmp_path, monkeypatch, (HEADER.format(inputs=ONE_INPUT) + "\nline {{X}}\nline 2").replace("\n", "\r\n"))
    assert get_prompt("w/p", X=1) == "\nline 1\nline 2"
