# Playbook: Read-Only Investigation

1. Define the exact technical question and decision it will unblock (`@Poteto_Lead`).
2. Trace execution flow (`/how`) and cite exact `file:line` references (`@Probe_Verifier`).
3. Check `git log` / `git blame` (`/why`) for design context and prior constraints (`@Probe_Verifier`).
4. Run non-destructive reproduction or diagnostic commands if needed (`@Probe_Verifier`).
5. Synthesize evidence-backed findings, unknowns, and 1-2 actionable options (`@Poteto_Lead`).
6. Close without opening a PR unless user approves follow-up `bugfix` or `feature` playbook.
