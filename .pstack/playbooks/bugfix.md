# Playbook: Bug Fix

1. Restate the symptom, expected behavior, and minimal fix boundary (`@Poteto_Lead`).
2. Run read-only `/how` (call chain) and `/why` (`git log`) to locate root cause with `file:line` (`@Probe_Verifier`).
3. Run Throughput Checkpoint; lock coupled fix to `@Core_Builder` on branch `fix/TASK-XXX`.
4. Commit 1: Write a minimal unit/integration test that reproduces the failure (`@Core_Builder`).
5. Commit 2: Implement the smallest safe fix with proper exception handling and PEP 8 (`@Core_Builder`).
6. Execute `python .pstack/scripts/verify_gate.py --markdown` and real runtime reproduction (`@Core_Builder`).
7. Independently re-run `verify_gate.py` plus edge-case checks and `/unslop` scan (`@Probe_Verifier`).
8. Read raw `git diff` + tool logs, verify AC, and open Ready PR for human merge (`@Poteto_Lead`).
