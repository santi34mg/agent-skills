# Agente revisor antes de pasar un PR al usuario

Cuando un PR suelto o un stack está abierto como draft y verificado (split-prs pasos 4 y 5), **no** va directo al inbox: primero lo revisa un agente nuevo. Solo lo que ese agente aprueba llega al usuario como `Review`.

## Lanzar al revisor

Un agente nuevo, que lea el código sin tus conclusiones. Uno por PR suelto o por stack:

- **Claude Code nativo**: herramienta `Agent`, `subagent_type: general-purpose`, **no** `fork`.
- **Modo runner**: escribí el brief en un archivo temporal y corré `python3 "$AUTOLOOP_SKILL_DIR/scripts/runner.py" review <repo> --brief-file <archivo>`. Lanza el mismo agente del loop en una sesión nueva, espera y te imprime su respuesta.

Pasale este brief completo, con los datos del caso:

```text
Sos el revisor de un PR (o un stack de PRs) que armó otro agente en un loop autónomo.
Antes de que lo vea un humano, decidís si está listo. No modifiques nada: no edites,
no commitees, no pushees, no comentes en GitHub. Solo leé y reportá.

Repo: <raíz>
Base: <branch base>
PRs, en orden de merge (de abajo hacia arriba):
  1. #<n> <título> · branch <branch> · base <base de ese PR>
  2. …
Branch original (referencia, sin tocar): <branch o sha>
Plan de splits aprobado: <ruta a .loop/plans/<slug>.md>, PRs <IDs>
Verificación del proyecto: <comandos de LOOP.md>

1. Leé la skill split-prs (~/.claude/skills/split-prs/SKILL.md) y las reglas de
   mensajes de la skill commit (~/.claude/skills/commit/SKILL.md). Son el estándar.
2. Leé el plan. Es la autoridad sobre cómo se dividió: marcá desvíos respecto del
   plan, no re-propongas otra división si el código lo sigue.
3. Chequeá cada PR contra split-prs:
   - ≤ 1000 líneas contra su propia base
     (git diff --numstat <base>...<branch> | awk '{n += $1 + $2} END {print n + 0}')
   - hace una sola cosa; el título se describe en una línea sin "y"/"and"
   - compila y pasa la verificación con solo los PRs de abajo mergeados
     (hacé checkout de cada branch en un worktree temporal y corré la verificación)
   - trae sus propios tests y docs
   - stack solo donde un PR necesita al de abajo; si no lo necesita, tendría que
     salir de la base
   - nada perdido ni agregado: git diff <original> <top> vacío (o el merge de todos
     los tops, si son varios)
   - título según la skill commit; cuerpo con qué cambió, por qué y cómo se probó
     (o el template del repo); en un stack, el mapa al final con todos los números
   - drafts, branches loop/*
4. Revisá el código de cada diff: bugs, casos borde, tests que no prueban lo que dicen,
   código muerto o a medio hacer, cosas que no corresponden a este PR.

Respondé exactamente en este formato:
VEREDICTO: APROBADO | CAMBIOS
HALLAZGOS:
- [bloqueante|menor] #<PR> <archivo:línea si aplica> — <qué está mal> → <qué haría>
(ninguno, si no hay)
RESUMEN: <1–2 líneas para el humano: qué hace el stack y qué miraste>

APROBADO solo si no hay hallazgos bloqueantes. Todo lo de split-prs que falle es
bloqueante; un hallazgo de estilo o de gusto es menor.
```

## Con el veredicto

- **APROBADO** → fila `Review` en el inbox (una por PR suelto o por stack), como dice [PIPELINE.md](PIPELINE.md), con `Agent review: passed` y su `RESUMEN`, traducido al inglés, en el `--context`. Si hubo hallazgos menores, arreglá los baratos antes y nombrá los que dejaste. Después de arreglarlos y verificar, pasá cada PR de draft a ready for review con `gh pr ready <n>`, del de abajo hacia arriba en un stack.
- **CAMBIOS** → arreglá los bloqueantes vos (commits con la skill `commit`; si cambia un PR de abajo, "Keeping a stack healthy" de split-prs y `--force-with-lease` sobre las `loop/*` del stack), volvé a verificar (split-prs paso 4) y lanzá un revisor **nuevo** con el mismo brief. Sin fila en el inbox mientras tanto.
- **Dos rondas de CAMBIOS seguidas** sobre el mismo PR, o un hallazgo que no podés arreglar sin salirte del plan → `Question` con los hallazgos que quedan y las opciones reales (p. ej. re-planear la feature / dejarlo así y que lo mires vos). La tarea queda `[b:Qn]`; seguí con otra.
- Si el revisor propone dividir distinto de lo que dice el plan y el código sigue el plan, no es bloqueante: mencionalo en la `Review`.

Cada ronda va al journal: `vuelta N · revisión de <slug> <IDs>: APROBADO|CAMBIOS (k bloqueantes)`.
