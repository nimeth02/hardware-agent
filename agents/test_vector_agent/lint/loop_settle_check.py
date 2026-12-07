# agents/test_vector_agent/lint/loop_settle_check.py — one check on the golden
# model's own loop values (loop_trace.csv, CLOSED-LOOP TRACE rule): the loop
# error `e` must have shrunk by the second half of the run.
#
# Why it exists: timing_recovery, 2026-11-30 14:53. The RTL of the first
# attempt was, line for line, the file that passed on 2026-11-25. The MATLAB
# model of this run read the wrong samples in two lines of one formula
# (y_mid), so its loop never locked: e was still 2.2 on the last beats (2.24
# at the start) and mu wandered over 50 different values. Every layout and
# shape check passed (200 beats for 800 inputs), the simulation reported 268
# mismatches, the analyst blamed the RTL three times and the correct RTL was
# rewritten twice.
#
# The numbers of every model run kept in runs/test_vectors (22 traces,
# 2026-11-10 .. 11-30): largest |e| of the second half / largest |e| of the
# whole run is 0.01 .. 0.08 on the 17 models that lock and 0.30 .. 1.00 on the
# 5 that do not. The stimulus is clean by rule (no noise, no rate error), so a
# correct loop has nothing left to chase once it has pulled in.
#
# One user, one line: test_vector_validator.validate_test_vectors.
# No trace, no `e` column, too few beats or an error that is 0 everywhere:
# the check is skipped (it never judges what it cannot read).

from __future__ import annotations

import csv
import io

LOOP_TRACE_CSV = "loop_trace.csv"
ERROR_COLUMN = "e"
MIN_BEATS = 32             # a short trace has no "second half" worth judging
LATE_SHARE = 0.2           # second-half peak of |e| at 20 % of the run's peak or more = never settled


def loop_not_settled_issue(trace_csv: str | None) -> dict | None:
    """{code: "loop_not_settled", detail} when the model's loop error is, in
    the second half of the trace, still a fifth or more of its largest value;
    None otherwise."""
    if not isinstance(trace_csv, str) or not trace_csv.strip():
        return None
    errors: list[float] = []
    for row in csv.DictReader(io.StringIO(trace_csv)):
        try:
            errors.append(abs(float((row.get(ERROR_COLUMN) or "").strip())))
        except ValueError:
            return None                                     # no `e` column, or a cell that is not a number
    if len(errors) < MIN_BEATS:
        return None
    peak, late = max(errors), max(errors[len(errors) // 2:])
    if peak == 0 or late != late or late < LATE_SHARE * peak:   # late != late: NaN
        return None
    return {"code": "loop_not_settled",
            "detail": f"{LOOP_TRACE_CSV}: the loop error e is still {late:.3g} in the second half of the "
                      f"{len(errors)} beats (its largest value in the whole run is {peak:.3g}). The stimulus is "
                      f"clean, so a correct loop pulls in during the first beats and e then stays small; an error "
                      f"that never shrinks means the MODEL does not follow the spec, and its expected outputs are "
                      f"wrong on every beat. Do not change the stimulus, the gains or the number of samples. Read "
                      f"each formula of the loop next to the spec's line for it, term by term: which sample every "
                      f"term reads (x[m+2] .. x[m-3] against the history slots), its sign and its weight, in the "
                      f"interpolator for the symbol AND in the one for the mid-point, then the error, the filter "
                      f"and the phase update. Correct the line that differs and run again; e must be small on the "
                      f"last beats of {LOOP_TRACE_CSV}."}
