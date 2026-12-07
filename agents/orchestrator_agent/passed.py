# agents/orchestrator_agent/passed.py — what has PASSED a simulation in this
# run, and the rules built on it.
#
# Run 7f20d7b7 (2026-12-03 13:23, CFO estimator): the first RTL passed the
# simulation with 0 mismatches. The layout step then failed on speed, the RTL
# helper was told "too slow", rewrote sums that were right and broke them, and
# its next call made it worse. The manager AI then re-made the testbench and
# the test vectors, which had both just passed. The run ended with a broken
# RTL in the project folder although a correct one had existed for 18 minutes.
#
# Two small records in the notebook (state.py):
#   written  what write_project last put in the project folder:
#            {"rtl_id": fingerprint of that RTL, "attempts": {helper: calls made}}
#   passed   the set that last PASSED a simulation:
#            {"rtl": the RTL dict that passed (kept whole, so it can be put back),
#             "attempts": {helper: calls made}} for the spec, RTL, testbench and
#            test-vector helpers at that moment
# A helper whose call count is still the same has not been re-run since, so
# its artifact is the one written / the one that passed. A simulation result
# is only read as "this RTL" when the folder holds what the notebook holds
# (folder_is_current): the simulation runs on the folder, not on the notebook.
#
# The rules that read them:
#   1. A FAILED simulation of a changed RTL, with the spec, testbench and
#      test vectors unchanged since the pass (after_simulation): the change
#      broke the RTL. The RTL helper is blamed by code, whatever the analyst
#      guessed, and told so with the lines it changed; the passing RTL is put
#      back as the current RTL and written into the project folder, so the
#      next call revises a design that works. No second opinion is asked.
#      restore_at_end is the same safety net when the run ends.
#   2. A FAILED layout step that blames an RTL which passed its simulation
#      (after_implementation): the RTL helper is told its answers are right
#      and only the timing may change.
#   3. A testbench / test vectors that passed are not re-made (proven, used
#      by guard.already_passed).

from __future__ import annotations

import difflib
import hashlib

from agents.orchestrator_agent import project_writer
from agents.orchestrator_agent.state import Stage

# every helper whose artifact a simulation reads
MADE_BY = (Stage.ANALYZE_SPEC, Stage.GENERATE_RTL, Stage.GENERATE_TESTBENCH, Stage.GENERATE_TEST_VECTORS)
# the same without the RTL: what must be unchanged for a failure to be the RTL's
OTHER_INPUTS = (Stage.ANALYZE_SPEC, Stage.GENERATE_TESTBENCH, Stage.GENERATE_TEST_VECTORS)
DIFF_MAX_CHARS = 3000                 # most of the changed lines shown to the RTL helper
NOT_THE_RTL = ("environment",)        # a simulation that could not run says nothing about the RTL

PASSED_SIMULATION = (
    "This exact RTL PASSED the simulation before the layout step: every answer it gives is right. The failure is "
    "speed only. Keep every formula, constant, width, rounding step, sign and the order of the outputs exactly as "
    "they are in previous_code. Change only WHEN things happen: spread the slow step(s) named in \"fixed_rule\" over "
    "more clock ticks. The same testbench and test vectors are run on your new RTL and must still pass.")

RESTORED = (
    "The RTL just simulated FAILED, and the RTL before it had PASSED with the same testbench and test vectors. So "
    "the fault is in what generate_rtl changed. The RTL that passed has been put back: it is the current RTL again "
    "and the project folder holds it (the failed RTL is kept under history/). Next: call generate_rtl; it is handed "
    "the passing RTL, this failure and the lines it changed. Do NOT call generate_testbench or generate_test_vectors: "
    "they passed a simulation and answer BLOCKED. If generate_rtl answers RETRY_LIMIT, stop with NEEDS_REVIEW and "
    "report: the RTL in the project folder passes the simulation, timing is not met, and the slow steps the layout "
    "step named.")

RESTORED_WARNING = ("An RTL that had passed the simulation was replaced by one that failed it; the passing RTL was "
                    "put back (state and project folder). The failed RTL is kept under history/.")
END_WARNING = ("The run ended holding an RTL that had not passed a simulation; the last RTL that passed was put "
               "back (state and project folder).")


def verdict_of(result: dict | None) -> str | None:
    result = result or {}
    return result.get("verdict") or (result.get("analysis") or {}).get("verdict")


def calls_made(state) -> dict[str, int]:
    """{helper: how many times it has run} for the helpers a simulation depends on."""
    stages = state.get("stages") or {}
    return {s.value: int((stages.get(s.value) or {}).get("attempts") or 0) for s in MADE_BY}


def _code(rtl: dict | None) -> str:
    return str((rtl or {}).get("code") or "").strip()


def fingerprint(rtl: dict | None) -> str | None:
    """A short id of one RTL's text, None when there is none."""
    code = _code(rtl)
    return hashlib.sha1(code.encode("utf-8")).hexdigest()[:16] if code else None


def _same_calls(now: dict, then: dict | None, stages: tuple[Stage, ...]) -> bool:
    return all(now[s.value] == (then or {}).get(s.value) for s in stages)


def written_set(state, rtl: dict | None = None) -> dict:
    """What write_project just put in the folder: the notebook's RTL (or `rtl`) and the other artifacts as they are now."""
    return {"rtl_id": fingerprint(rtl if rtl is not None else state.get("rtl")), "attempts": calls_made(state)}


def folder_is_current(state) -> bool:
    """True when the project folder holds the notebook's RTL, testbench, test vectors and spec:
    nothing was re-made after the last write_project."""
    written = state.get("written")
    return bool(written) and written.get("rtl_id") is not None \
        and written.get("rtl_id") == fingerprint(state.get("rtl")) \
        and _same_calls(calls_made(state), written.get("attempts"), OTHER_INPUTS)


def passing_set(state) -> dict:
    """What is kept when a simulation passes (see the top of this file)."""
    return {"rtl": state.get("rtl"), "attempts": calls_made(state)}


def inputs_unchanged(state) -> bool:
    """True when the spec, the testbench and the test vectors are still the ones of the passing set."""
    passed = state.get("passed")
    return bool(passed) and _same_calls(calls_made(state), passed.get("attempts"), OTHER_INPUTS)


def is_passing_rtl(state) -> bool:
    """True when the current RTL is the one that passed, with the same spec, testbench and test vectors."""
    return inputs_unchanged(state) and fingerprint(state.get("rtl")) is not None \
        and fingerprint(state.get("rtl")) == fingerprint(state["passed"].get("rtl"))


def proven(state, stage: Stage) -> bool:
    """True when `stage`'s artifact (testbench or test vectors) was made, passed a simulation,
    and neither it nor the spec has been re-made since."""
    passed = state.get("passed")
    if not passed:
        return False
    then = passed.get("attempts") or {}
    return (then.get(stage.value) or 0) >= 1 and _same_calls(calls_made(state), then, (stage, Stage.ANALYZE_SPEC))


def lost_passing_rtl(state, result: dict) -> dict | None:
    """The passing set when this simulation result is a regression: it did not
    pass, an RTL passed before, the folder held the notebook's RTL, the spec /
    testbench / test vectors are the ones that passed, and only the RTL
    differs. None otherwise."""
    analysis = result.get("analysis")
    if not isinstance(analysis, dict) or verdict_of(result) not in ("fail", "error"):
        return None
    if analysis.get("likely_cause") in NOT_THE_RTL or not inputs_unchanged(state) or not folder_is_current(state):
        return None
    passed = state["passed"]
    if fingerprint(passed.get("rtl")) is None or fingerprint(state.get("rtl")) == fingerprint(passed.get("rtl")):
        return None
    return passed


def changed_lines(passing_code: str, failed_code: str, limit: int = DIFF_MAX_CHARS) -> str:
    """The lines that differ, '-' = the RTL that passed, '+' = the RTL that failed, cut at `limit` characters."""
    diff = difflib.unified_diff(passing_code.splitlines(), failed_code.splitlines(), "passed", "failed", lineterm="", n=1)
    text = "\n".join(line for line in diff if not line.startswith(("---", "+++")))
    return text if len(text) <= limit else text[:limit].rstrip() + "\n[... cut]"


def regression_rule(state, passed: dict, analyst_rule: str | None = None) -> str:
    """The code-made note for the RTL helper after a regression."""
    lines = [
        f"REGRESSION, found by code (not a guess): the RTL of your attempt {calls_made(state)[Stage.GENERATE_RTL.value]} "
        "FAILED this simulation, and the RTL that was current before it PASSED it with the very same testbench and "
        "test vectors. So the testbench and the test vectors are right, and what you changed broke the answers. Do not "
        "look for the fault anywhere else.",
        "\"previous_code\" is now the RTL that PASSED, not your failed one. Make your change again on it, in the "
        "smallest possible way:",
        "- change WHEN things happen, never WHAT is computed: every formula, constant, width, rounding step and sign "
        "stays as it is in previous_code;",
        "- when you move an operation to a later clock tick, every value it reads must still belong to the same input "
        "sample. A register that is overwritten on each input (a product, a pair of samples) cannot be read once per "
        "frame afterwards: use it on the tick right after it was written, with a '1' flag that says it holds a real value;",
        "- every register you add needs a reset value;",
        "- count the clock ticks you added and add them to every later tick number (work_cnt comparisons, WORK_TICKS, "
        "valid flags).",
        "The lines you changed in the failed attempt ('-' = the RTL that passed, '+' = your failed RTL):",
        changed_lines(_code(passed.get("rtl")), _code(state.get("rtl"))),
    ]
    if analyst_rule:
        lines.append(f"The simulation's own code-made reading of this failure: {analyst_rule}")
    return "\n".join(lines)


def put_back_in_folder(state, passed: dict) -> str | None:
    """Write the passing RTL (with the unchanged spec, testbench and test vectors) into the
    project folder again. None when written, else why not (the run goes on either way)."""
    try:
        project_writer.write_project(state["requirement_id"], state["spec"], passed["rtl"], state["testbench"],
                                     state.get("test_vectors"))
    except Exception as e:  # file server down, or an artifact missing: the notebook is still restored
        return f"the project folder could not be rewritten ({e}); call write_project"
    return None


def after_simulation(state, result: dict) -> tuple[dict, dict]:
    """(the result as it is recorded, extra notebook changes) for one simulation."""
    if verdict_of(result) == "pass":
        return result, ({"passed": passing_set(state)} if folder_is_current(state) else {})
    passed = lost_passing_rtl(state, result)
    if passed is None:
        return result, {}
    analysis = result["analysis"]
    problem = put_back_in_folder(state, passed)
    recorded = {**result,
                "analysis": {**analysis, "likely_cause": "rtl", "regression": True,
                             "fixed_rule": regression_rule(state, passed, analysis.get("fixed_rule"))},
                "restored_passing_rtl": RESTORED + (f" Note: {problem}." if problem else ""),
                "warnings": [*(result.get("warnings") or []), RESTORED_WARNING]}
    extra = {"rtl": passed["rtl"]}
    if not problem:
        extra["written"] = written_set(state, passed["rtl"])
    return recorded, extra


def after_implementation(state, result: dict) -> dict:
    """The layout result as it is recorded: when it fails and blames an RTL that
    passed its simulation, the note for the RTL helper says so."""
    analysis = result.get("analysis")
    if not isinstance(analysis, dict) or verdict_of(result) in (None, "pass"):
        return result
    if analysis.get("likely_cause") != "rtl" or not is_passing_rtl(state):
        return result
    return {**result, "analysis": {**analysis, "passed_simulation": PASSED_SIMULATION}}


def after_step(state, stage: Stage, result: dict) -> tuple[dict, dict]:
    """Called by steps.record for every helper answer: (result as recorded, extra notebook changes)."""
    if stage is Stage.WRITE_PROJECT:
        return result, ({"written": written_set(state)} if result.get("status") == "COMPLETE" else {})
    if stage is Stage.SIMULATE:
        return after_simulation(state, result)
    if stage is Stage.IMPLEMENT:
        return after_implementation(state, result), {}
    return result, {}


def restore_at_end(state: dict) -> dict:
    """The final notebook. When the run ends holding an RTL that is not the one
    that passed (a later call left it unfinished, or it was never simulated),
    the passing RTL is put back, in the notebook and in the project folder."""
    passed = state.get("passed")
    if not passed or not inputs_unchanged(state) or fingerprint(passed.get("rtl")) is None:
        return state
    if fingerprint(state.get("rtl")) == fingerprint(passed.get("rtl")):
        return state
    problem = put_back_in_folder(state, passed)
    warning = END_WARNING + (f" Note: {problem}." if problem else "")
    return {**state, "rtl": passed["rtl"], "warnings": [*(state.get("warnings") or []), warning]}
