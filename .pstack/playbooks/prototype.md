# Playbook: Throwaway Prototype (Spike)

1. Define the single hypothesis to validate and strict time/scope box (`@Poteto_Lead`).
2. Isolate all experimental code strictly inside `sandbox/TASK-XXX/` (`@Probe_Verifier`).
3. Build the smallest runnable spike to test the hypothesis on a real surface (`@Probe_Verifier`).
4. Record concrete benchmark/behavior metrics, failure modes, and trade-offs (`@Probe_Verifier`).
5. Review findings; decide Go / No-Go with user (`@Poteto_Lead`).
6. Delete `sandbox/TASK-XXX/` and start a clean `feature` playbook if Go; never merge spike code.
