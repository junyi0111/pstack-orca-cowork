# Playbook: Feature Implementation

1. Define `TASK-ID`, scope boundary, non-goals, and measurable AC (`@Poteto_Lead`).
2. Run read-only `/how` on existing interfaces to align with repo conventions (`@Probe_Verifier`).
3. Run Throughput Checkpoint; design minimal interface & error-handling contract (`@Poteto_Lead`).
4. Create isolated worktree/branch `feat/TASK-XXX` (`@Core_Builder`).
5. Commit 1: Add failing unit tests covering happy path and error edge cases (`@Core_Builder`).
6. Commit 2: Implement modular, low-coupling, PEP 8 compliant solution in sub-steps (`@Core_Builder`).
7. Run `python .pstack/scripts/verify_gate.py --markdown` and verify on real execution surface (`@Core_Builder`).
8. Independently run verification, edge-case probe, and `/unslop` check (`@Probe_Verifier`).
9. Perform cross-vendor `git diff` review, cite applied principles, and open Ready PR (`@Poteto_Lead`).
