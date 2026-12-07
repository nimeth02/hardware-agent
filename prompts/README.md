# Prompts

The instructions each AI worker receives. There is one folder per worker and one `.prompty` file per piece. The files use Microsoft's [Prompty](https://github.com/microsoft/prompty) format and are read with the `prompty` package.

## See every prompt

```
python -m prompts.library
```

This prints the name, version and blanks of every piece, and the code file that sends it.

## Change a prompt

1. Open the file, for example `prompts/rtl/fix.prompty`.
2. Change the text below the second `---` line. The AI receives that text exactly as written, including the blank lines at the top.
3. Raise `version` under `metadata` by 1.
4. Check the file with `python -m pytest tests/test_prompt_library.py`.
5. Restart the server from Git Bash so the workers use the new text.

## The header

```yaml
---
name: rtl/retry                  # the file's path without .prompty
description: Added when ...      # when the piece is sent and what it is for
metadata:
  version: 1                     # raise it by 1 every time the text changes
  used_by: agents/rtl_agent/orchestrator_feedback.py   # the code file that sends it
  notes: ...                     # optional: history, such as why it exists
inputs:                          # the blanks; left out when there are none
- name: ATTEMPT
  kind: string
  description: 'which attempt this is: 2, 3, ...'
  required: true
template:                        # how blanks are filled (keep as it is)
  format:
    kind: jinja2
  parser:
    kind: prompty
---
```

If a `description` or `notes` text contains a colon followed by a space, put it in quotes.

## Get a prompt in code

The code uses one call for every prompt, `get_prompt` from `prompts.library`:

```python
from prompts.library import get_prompt

get_prompt("rtl/fix")                  # a piece without blanks
get_prompt("rtl/retry", ATTEMPT=2)     # a piece with blanks: give every one
```

## Blanks

- A blank is written `{{ATTEMPT}}` in the text, and listed under `inputs` in the header.
- Prompty (with Jinja2) fills it in with the value given to `get_prompt`. `<=` and `&` stay unchanged.
- If a value is missing, or a value is given with no matching blank, the run stops and says which one.
- If the text and the header's `inputs` list different blanks, the run stops and names both lists.

## Add a new piece

1. Make a new `.prompty` file in the worker's folder, with the same header.
2. In the worker's code, call `get_prompt("worker/piece")`, adding the blanks' values if it has any.
3. `tests/test_prompt_library.py` counts the pieces, so raise the number there.

## Old versions

Git keeps every earlier version of each file. To see them, run `git log -p prompts/rtl/fix.prompty`.
