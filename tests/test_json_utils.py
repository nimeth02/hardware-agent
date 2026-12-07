# tests/test_json_utils.py — extract_json reads the answer wherever it is in the reply

import json

import pytest

from agents.rtl_agent.rtl_generator import parse_rtl_response
from agents.utils.json_utils import extract_json

ANSWER = {"entity_name": "viterbi_decoder",
          "code": "library ieee;\nentity viterbi_decoder is\nend entity;\narchitecture rtl of viterbi_decoder is\n"
                  "begin\nend architecture rtl;",
          "notes": ["metrics is now a list of 4 values {0..3}"]}


def test_plain_object():
    assert extract_json(json.dumps(ANSWER)) == ANSWER


def test_fenced_object():
    assert extract_json("```json\n" + json.dumps(ANSWER, indent=2) + "\n```") == ANSWER


def test_prose_around_the_object():
    assert extract_json("Here is the design:\n" + json.dumps(ANSWER) + "\nDone.") == ANSWER


def test_prose_with_a_brace_before_the_object():
    """Run 6948bf08: the explanation held a "{", so first-"{"-to-last-"}" was not JSON."""
    reply = ("I'll analyze the errors.\n\n1. `metrics` is one value, so `metrics(0)` is a bit {not a number}.\n\n"
             "```json\n" + json.dumps(ANSWER, indent=2) + "\n```")
    assert extract_json(reply) == ANSWER


def test_longest_object_wins_over_a_small_one_in_the_prose():
    reply = 'The checker said {"code": "compile_error"} twice.\n\n' + json.dumps(ANSWER) + "\n\nThat fixes it. }"
    assert extract_json(reply) == ANSWER


def test_no_object_still_raises():
    with pytest.raises(json.JSONDecodeError):
        extract_json("No, I can't produce that design {as specified}.")


def test_cut_off_object_still_raises():
    with pytest.raises(json.JSONDecodeError):
        extract_json(json.dumps(ANSWER)[:-40])


def test_rtl_reply_with_explanation_first_keeps_its_code():
    reply = "Root causes {three of them}:\n\n```json\n" + json.dumps(ANSWER, indent=2) + "\n```"
    assert parse_rtl_response({"entity_name": "viterbi_decoder"}, reply, "stop")["code"] == ANSWER["code"]
