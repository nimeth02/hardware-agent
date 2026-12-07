# agents/orchestrator_agent/blame.py — when a simulation or implementation
# fails, write that failure onto the stage that caused it.
#
# How it works:
#   1. The simulation / implementation analysis has a "likely_cause":
#      "rtl", "testbench" or "spec" (or "environment" / "constraints" / None,
#      which blame nobody).
#   2. We look up which stage made that artifact (BLAMED_STAGE in state.py).
#   3. We add a "downstream" note to that stage's latest attempt in
#      attempt_history: which stage failed, its verdict, failures, summary
#      and suggested fix, plus the evidence behind them (the decoded failing
#      rows and the first error lines of the log) so the agent can check
#      the analyst's reading rather than take it on trust.
#   4. The next time the orchestrator calls that stage, steps.run_stage hands
#      the attempt_history over, so the agent sees why its last result was
#      rejected even though its own checks had passed.
#   5. Second opinion: the analysis is an LLM's guess, and it can guess the
#      same wrong stage every time. Once a stage has already been blamed
#      MAX_RETRIES_PER_STAGE times (so it was redone that often and the
#      failure stayed), the stages that could equally be at fault get a
#      "second opinion" note too, and the orchestrator is told which tools
#      to re-run instead. This is a fixed rule, not something the LLM decides.

from __future__ import annotations

from agents.orchestrator_agent.state import BLAMED_STAGE, MAX_RETRIES_PER_STAGE, Stage

# blamed stage -> the stages that get a second-opinion note once that blame keeps repeating
SECOND_OPINION = {
    Stage.GENERATE_RTL: (Stage.GENERATE_TESTBENCH, Stage.GENERATE_TEST_VECTORS),
    Stage.GENERATE_TESTBENCH: (Stage.GENERATE_RTL, Stage.GENERATE_TEST_VECTORS),
    Stage.GENERATE_TEST_VECTORS: (Stage.GENERATE_TESTBENCH, Stage.GENERATE_RTL),
}

# what each stage should re-check when it receives a second-opinion note
SECOND_OPINION_CHECK = {
    Stage.GENERATE_TESTBENCH: "that outputs are compared in the order the design presents them (when its valid "
                              "signal is set), not at a fixed cycle; that every input, including ready/handshake "
                              "signals, is driven from test_vectors_in.csv; and that the compare cycle matches the "
                              "design's real latency",
    Stage.GENERATE_TEST_VECTORS: "that every field is packed into the input word at the bit position the spec "
                                 "gives (port[hi:lo] = name -> name * 2^lo, and unpack it again to check), that the "
                                 "expected values, their order and the latency/handshake assumptions follow the "
                                 "spec exactly, and that no row expects an output before the design can produce it",
    Stage.GENERATE_RTL: "that output timing, the valid/ready handshake and signed/unsigned arithmetic follow the "
                        "spec exactly",
}

# how much of the evidence travels with the note (the analyst already keeps
# at most MAX_FAILING_ROWS beats and LOG_EXCERPT_CHARS of log; these are a
# second cap so a note can never grow past them)
MAX_EVIDENCE_ROWS = 8
MAX_EVIDENCE_CHARS = 4000


def blamed_stage(analysis: dict | None) -> Stage | None:
    """Which stage does this analysis blame?

    Reads analysis["likely_cause"] and returns the matching Stage
    (rtl -> GENERATE_RTL, testbench -> GENERATE_TESTBENCH, spec -> ANALYZE_SPEC).
    Returns None when nobody is blamed (no analysis, no cause, "environment",
    "constraints")."""
    return BLAMED_STAGE.get((analysis or {}).get("likely_cause"))


def downstream_note(by: Stage, analysis: dict) -> dict:
    """The note written onto the blamed attempt.

    `by` is the stage that failed (simulate or implement). The note keeps the
    parts of its analysis the blamed agent needs: verdict, failures (the exact
    mismatches), summary and suggested_fix, plus "fixed_rule" when a code rule
    (not the LLM) read the mismatches, so that reading reaches the agent
    word for word even if the LLM's summary softened it, and "python_check"
    (the analyst's own decode-and-recompute script with what it printed)
    when one was run: the blamed agent sees the arithmetic, not a claim.
    The evidence the analyst read travels too: "failing_beats" (per failing
    output beat: the input row the design received, the expected row and the
    log line with the value it produced) and "log_excerpt" (the first error
    lines of the simulation or compiler log)."""
    note = {"stage": by.value, "verdict": analysis.get("verdict"), "failures": analysis.get("failures"),
            "summary": analysis.get("summary"), "suggested_fix": analysis.get("suggested_fix")}
    if analysis.get("fixed_rule"):
        note["fixed_rule"] = analysis["fixed_rule"]
    if analysis.get("passed_simulation"):
        # a layout failure of an RTL that passed its simulation (passed.after_implementation):
        # the RTL worker is told its answers are right and only the timing may change
        note["passed_simulation"] = analysis["passed_simulation"]
    check = analysis.get("python_check")
    if isinstance(check, dict) and check.get("status") == "ok":
        note["python_check"] = {"code": str(check.get("code") or "")[:3000], "stdout": str(check.get("stdout") or "")[:3000]}
    beats = analysis.get("failing_beats")
    if isinstance(beats, list) and beats:
        note["failing_beats"] = beats[:MAX_EVIDENCE_ROWS]
    if analysis.get("log_excerpt"):
        note["log_excerpt"] = str(analysis["log_excerpt"])[:MAX_EVIDENCE_CHARS]
    if isinstance(analysis.get("inside_values"), dict):
        # the chip's loop registers next to the golden model's values on the beats
        # around the first failure (simulation_agent.inside_values): the RTL worker
        # sees WHERE the two part ways instead of guessing from the output pins
        note["inside_values"] = analysis["inside_values"]
    return note


def is_regression(analysis: dict | None) -> bool:
    """True for a failed simulation that passed.after_simulation read as a
    regression: the same testbench and test vectors PASSED with the RTL before
    this one. They are proven, so nobody is asked for a second opinion however
    often the RTL has been blamed (run 7f20d7b7, 2026-12-03: after the RTL's
    third blame both were re-made, 8 minutes, although both had just passed)."""
    return bool((analysis or {}).get("regression"))


def times_blamed(stages: dict, stage: Stage) -> int:
    """How many downstream failures have already been written onto `stage` in this run."""
    history = stages.get(stage.value, {}).get("attempt_history", [])
    return sum(len(attempt.get("downstream", [])) for attempt in history)


def second_opinion_note(by: Stage, blamed: Stage, times: int, other: Stage, analysis: dict) -> dict:
    """The note written onto `other` when `blamed` keeps being blamed without effect."""
    return {**downstream_note(by, analysis), "second_opinion": True,
            "summary": f"SECOND OPINION: {blamed.value} has been blamed {times} times and redone, and {by.value} "
                       f"still fails the same way. The fault may be on your side instead. Check "
                       f"{SECOND_OPINION_CHECK.get(other, 'your result against the spec')}. "
                       f"The analyst said: {analysis.get('summary')}"}


def second_opinion(stages: dict, analysis: dict | None) -> str | None:
    """What the orchestrator is told when the blame keeps repeating, or None.

    Computed before apply_blame on the same `stages`: a text naming the tools to
    re-run instead of the blamed one, once the blamed stage has already been
    blamed MAX_RETRIES_PER_STAGE times."""
    blamed = blamed_stage(analysis)
    if not blamed or blamed not in SECOND_OPINION or times_blamed(stages, blamed) < MAX_RETRIES_PER_STAGE:
        return None
    if is_regression(analysis):
        return None
    others = [s.value for s in SECOND_OPINION[blamed] if stages.get(s.value, {}).get("attempt_history")]
    if not others:
        return None
    return (f"{blamed.value} has already been blamed and redone {times_blamed(stages, blamed)} times with the same "
            f"result, so the fault may be elsewhere. Re-run {' and '.join(others)} (they have been told what to "
            f"check) and simulate again before calling {blamed.value} again.")


def add_note(stages: dict, stage: Stage, note: dict) -> dict:
    """Append `note` under "downstream" of `stage`'s latest attempt; unchanged if it never ran."""
    entry = stages.get(stage.value)
    if not entry or not entry.get("attempt_history"):
        return stages
    history = list(entry["attempt_history"])
    latest = history[-1]
    history[-1] = {**latest, "downstream": [*latest.get("downstream", []), note]}
    return {**stages, stage.value: {**entry, "attempt_history": history}}


def apply_blame(stages: dict, by: Stage, analysis: dict | None) -> dict:
    """Add the blame to `stages` and return the updated copy.

    `stages` is the orchestrator's per-stage records, `by` is the stage that
    just reported `analysis`. If the analysis blames a stage that has already
    run, that stage's latest attempt_history entry gets a downstream_note
    appended under "downstream". If that stage had already been blamed
    MAX_RETRIES_PER_STAGE times, the stages in SECOND_OPINION get a
    second-opinion note too. Otherwise `stages` is returned unchanged.
    The input dict is never modified in place."""
    blamed = blamed_stage(analysis)
    if not blamed:
        return stages
    times = times_blamed(stages, blamed)
    updated = add_note(stages, blamed, downstream_note(by, analysis))
    if updated is stages or times < MAX_RETRIES_PER_STAGE or is_regression(analysis):
        return updated
    for other in SECOND_OPINION.get(blamed, ()):
        updated = add_note(updated, other, second_opinion_note(by, blamed, times + 1, other, analysis))
    return updated
