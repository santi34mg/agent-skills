# agent-skills

Skills comunes para Claude Code, Codex y otros agentes:

- `autoloop`: loop de trabajo autónomo con inbox web local.
- `agentlog`: historial local de sesiones y decisiones (`agentlog/scripts/agentlog.py`).
- `plan-splits`: planificar features en PRs chicos y revisarlos en una página local.
- `split-prs`: partir trabajo terminado en PRs de ≤1000 líneas.
- `commit`: guía para commits.

## Instalación

Requiere `python3` con SQLite y FTS5 (el de macOS y la mayoría de Linux lo traen).

```sh
git clone https://github.com/santi34mg/agent-skills.git
cd agent-skills
./install.sh              # o ./install.sh --backfill para cargar el historial existente
```

`install.sh` es idempotente:

1. Enlaza cada skill en `~/.claude/skills/` (y en `~/.agents/skills/` si existe). No pisa carpetas reales.
2. Enlaza `~/.claude/agentlog/agentlog.py` al script del repo.
3. Corre `agentlog init`:
   - crea la base SQLite en `~/.claude/agentlog/agentlog.db` con permisos `600` (otra ruta con `AGENTLOG_DB`);
   - agrega el hook `agentlog.py hook` en `~/.claude/settings.json` para `UserPromptSubmit`, `Stop`, `SubagentStop`, `PreCompact` y `SessionEnd`, sin duplicarlo y guardando una copia en `settings.json.bak`. Con `--no-hooks` solo crea la base.
4. Con `--backfill`, ingiere los transcripts de Claude Code (`~/.claude/projects`) y Codex (`~/.codex/sessions`) que ya existen.

Codex no tiene hooks: agentlog lee sus sesiones antes de cada consulta, o con `agentlog sync`.

La base y el estado de autoloop (`~/.claude/autoloop`) son locales y no van al repo.
