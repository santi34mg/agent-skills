# agent-skills

Skills comunes para Claude Code, Codex y otros agentes:

- `autoloop`: loop de trabajo autónomo con inbox web local.
- `agentlog`: historial local de sesiones y decisiones (`agentlog/scripts/agentlog.py`).
- `plan-splits`: planificar features en PRs chicos y revisarlos en una página local.
- `split-prs`: partir trabajo terminado en PRs de ≤1000 líneas.
- `commit`: guía para commits.

## Instalación

```sh
for s in autoloop agentlog plan-splits commit split-prs; do
  ln -s "$PWD/$s" ~/.claude/skills/$s
done
mkdir -p ~/.claude/agentlog
ln -s "$PWD/agentlog/scripts/agentlog.py" ~/.claude/agentlog/agentlog.py
```

La base (`~/.claude/agentlog/agentlog.db`) y el estado de autoloop (`~/.claude/autoloop`) quedan fuera del repo.
