# Dónde corre el loop

El autoloop no depende de un agente en particular: todo el estado vive en `.loop/` y el inbox es una CLI. Lo que cambia según el agente es quién hace de reloj, cómo se espera al usuario, cómo se avisa y cómo se lanza al revisor.

## Cuál es tu modo

- **Runner**: la variable de entorno `AUTOLOOP_RUNNER=1` está definida. Te lanzó `scripts/runner.py` para **una sola vuelta**. Sirve para Codex, para Claude Code sin sesión abierta (`claude -p`) o para cualquier CLI.
- **Claude Code nativo**: corrés en una sesión de Claude Code y te invocaron con `/autoloop`.

| Capacidad | Claude Code nativo | Runner (cualquier agente) |
|---|---|---|
| Reloj entre vueltas | skill `loop` + `ScheduleWakeup` | El runner. Vos escribís `"next"` en `.loop/state.json` y terminás |
| Esperar al usuario | `inbox wait` con `run_in_background` + `ScheduleWakeup` de respaldo | El runner corre `inbox wait`; vos no esperás nada |
| Notificar | `PushNotification` (cargala con ToolSearch) | `inbox notify <repo> "<texto>"` |
| Revisor de PRs ([REVIEW.md](REVIEW.md)) | herramienta `Agent`, `general-purpose`, no `fork` | `runner.py review <repo> --brief-file <archivo>`: lanza un agente nuevo y espera su veredicto |
| Otras skills | por nombre (herramienta `Skill`) | leé `<carpeta de skills>/<nombre>/SKILL.md`; `${CLAUDE_SKILL_DIR}` es la carpeta de ese SKILL.md |
| Historial en agentlog | hooks de Claude Code | `agentlog sync` lee las sesiones de Codex; el runner lo corre después de cada vuelta y agentlog lo corre antes de cada consulta. Otros agentes: solo `decide`/`decisions` |

## `next` en modo runner (paso 6)

Al final de la vuelta escribí en `.loop/state.json`, sin borrar los otros campos:

- `"next": "now"`: quedan tareas desbloqueadas; el runner lanza otra vuelta enseguida.
- `"next": "wait"`: todo espera al usuario; el runner espera al inbox (hasta 30 min) y te vuelve a lanzar.
- `"next": "done"`: la dirección se cumplió o leíste un `STOP`; el runner termina.

Si no escribís `next` o el agente falla, el runner reintenta una vez. Si falla dos veces seguidas, lo anota en la bitácora del inbox, avisa y espera.

## Arrancar con el runner

```bash
python3 <carpeta de autoloop>/scripts/runner.py start <repo> --agent codex --direction "<dirección o tareas>"
python3 <carpeta de autoloop>/scripts/runner.py start <repo>                     # retomar: usa .loop/agent.json
python3 <carpeta de autoloop>/scripts/runner.py start <repo> --cmd "mi-agente --yes"   # cualquier CLI; el prompt va por stdin
```

Presets: `codex` (`codex exec`, sandbox `workspace-write` con red, más permiso de escritura en `~/.claude/autoloop` y `~/.claude/agentlog`) y `claude` (`claude -p --permission-mode auto`). La salida de cada vuelta queda en `.loop/runner.log`. Correlo en una terminal aparte o con `nohup`, porque cada vuelta puede tardar varios minutos.
