# pstack Core Principles (Orca Multi-Agent Edition)

> Rule: Whenever a principle changes a technical or workflow choice, explicitly
> cite its name and explain what it changed in your group update.

1. **The Factory Comes After the Loop**:
   Never scale automation over a broken verification loop. Establish a fast,
   deterministic local check first (`verify_gate.py`), then delegate.
2. **Laziness Protocol (Minimal Diff)**:
   Write the smallest change that completely satisfies the goal and AC. Refuse
   drive-by refactors, speculative hooks, and unrequested abstractions.
3. **Prove It Works (Real Surface Only)**:
   "Looks right" and "probably passes" are invalid. Every claim of completion
   must attach real execution output (before failing, after passing).
4. **Single Owner for Coupled Code**:
   Never split interdependent modules across multiple writing agents. Fan out
   only truly independent tasks (read-only research, independent verification,
   isolated prototypes).
5. **Fail-First TDD**:
   Reproduce first. Commit a failing test before writing the implementation
   commit so the test itself is proven capable of catching the failure.
6. **Verbatim Playbook & Explicit Skips**:
   Copy the chosen playbook steps verbatim into the Todo List. Skipped steps
   stay visible as `skip: <reason>` to prevent silent shortcuts.
7. **Cross-Vendor Review**:
   Code authored by one model family (e.g., Gemini) must be reviewed against
   raw `git diff` and tool logs by a different model family (e.g., Claude).
8. **Deterministic Gates Over Chat Rules**:
   Keep `soul.md` thin. Any error that happens twice gets promoted into
   `.pstack/scripts/verify_gate.py` or a unit test, not another prompt paragraph.
9. **Evidence-Only Interrogation (`/interrogate`)**:
   Reviewers may only block on verifiable defects (failing tests, broken AC,
   PEP 8/safety violations, concrete edge cases)—never vague style opinions.
10. **Anti-Slop (`/unslop`)**:
    Strip boilerplate explanations, obvious comments, dead imports, and AI
    filler from diffs, docstrings, and PR descriptions before human review.
