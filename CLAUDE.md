# Repository Operating Guide (pstack x Orca Cowork)

This repository uses a `pstack`-aligned multi-agent workflow.

## Mandatory References
- Core principles: `.pstack/principles.md`
- Playbooks: `.pstack/playbooks/` (`bugfix.md`, `feature.md`, `investigation.md`, `prototype.md`)
- Team topology & model roles: `config/orca_team_config.json`
- Gate configuration: `config/pstack.config.json`
- Guardrail configuration: `config/jev_guard.config.json`

## Deterministic Verification Command
Before claiming any code task complete, run:
```bash
python .pstack/scripts/verify_gate.py --markdown
```

## Guardrails
- Never commit directly to `main` or `master`.
- Never commit `.env` or secret tokens.
- Prefer deterministic scripts in `.pstack/scripts/` over verbose prompt rules.
