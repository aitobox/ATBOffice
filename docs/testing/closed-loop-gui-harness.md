# Closed-loop GUI regression harness

`tests/gui/closed_loop.py` drives a real Quire, Ledger or Lectern window through the
five-step loop every core feature must pass:

1. **Interaction** — call the same window method, controller or mouse/keyboard event a person would trigger.
2. **Rendering / model** — assert the model (and, where useful, the painted scene) changed.
3. **Undo / redo** — the edit must be exactly the expected number of undo steps.
4. **Dirty flag** — every edit, undo and redo leaves the window modified; saving clears it.
5. **OOXML save & reopen** — save to `.docx` / `.xlsx` / `.pptx`, reopen in a fresh window and assert nothing was lost.

## Adding a case

```python
from tests.gui.closed_loop import ClosedLoop

def test_closed_loop_ledger_bold(qtbot, tmp_path):
    loop = ClosedLoop(LedgerWindow, tmp_path, qtbot)
    try:
        loop.edit(do_bold, is_bold)              # steps 1, 2, 4 (+1 undo step)
        loop.undo_redo(not_bold, is_bold)        # steps 3, 4
        loop.save_and_reopen(is_bold)            # step 5
    finally:
        loop.close()
```

- `edit(action, check, steps=1)` runs `action(window)`, flushes pending edits, runs
  `check(window)` and asserts the undo history moved by `steps` and the window is modified.
- `undo_redo(before, after, steps=1)` undoes and redoes, checking the state each way.
- `save_and_reopen(check)` saves into `tmp_path`, asserts the clean state, opens the file
  in a new window and runs `check` on it.

Dialogs and file pickers are stubbed with `monkeypatch` (see `tests/conftest.py`); product
code never gets test-only branches. Seed cases live in `tests/gui/test_closed_loop_seed.py`;
name new tests `test_closed_loop_*` so `pytest tests/gui -k closed_loop` selects them.
