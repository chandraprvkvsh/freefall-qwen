"""Notes v2: v1 plus a planning/verification line in every app (replaces the popup line where the 5-line cap is hit).

Selected with `live run --notes-set v2`. Written after the first live campaign, whose dominant failure was the model skipping a step
(saving a document it never typed into, claiming done without doing the step). Instruction-level only: no code reads the model's output.
"""

from .playbook import NOTES as V1, DONE

PLAN = "Several steps? On turn 1 write them with note, then do ONE step per turn. After typing text, check it is on screen before saving, sending or closing."

NOTES: dict[str, list[str]] = {}
for app, lines in V1.items():
    kept = [ln for ln in lines if not ln.startswith("If a popup")]  # drop POPUP first
    if len(kept) >= 5:
        kept = kept[:4]
    NOTES[app] = [*kept, PLAN][:5]

NOTES["TextEdit"] = [
    "New document: Cmd+N, then Shift+Cmd+T (Make Plain Text). FIRST type the document text and check it is in the document.",
    "Only then save: Cmd+S, Cmd+A in the name field, type the FULL path (folder/name.txt), Enter. Look to confirm the title shows the name.",
    DONE,
    PLAN,
]
