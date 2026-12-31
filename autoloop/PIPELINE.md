# Cadena de skills dentro del loop

```
agentlog (contexto) → plan-splits (dividir) → commit (cada commit) → split-prs (verificar, abrir PRs) → revisor (agente nuevo) → agentlog (registrar)
```

Si tu agente no carga skills por nombre, cada una está en `<carpeta de skills>/<nombre>/SKILL.md`, al lado de la carpeta de autoloop. Cada skill se sigue como está escrita, salvo en sus pausas interactivas: el usuario no está, así que esas pausas pasan por el inbox ([INBOX.md](INBOX.md)) y el loop sigue.

## 1. agentlog: contexto

Antes de planear una tarea: `agentlog decisions --project <raíz>` y `agentlog decisions "<tema de la tarea>"`. Si la tarea contradice una decisión activa, no la ignores: `Question` con el ID de la decisión.

## 2. plan-splits: dividir

plan-splits es dueño de la división: el backlog de LOOP.md tiene features, y solo esta skill las convierte en PRs. Corré la skill completa, pasos 1 a 5, sobre cada feature antes de escribir código. Solo cambian sus pausas interactivas:

| Paso de plan-splits | En el loop |
|---|---|
| 1–2 | Sin cambios. Si sale un solo PR, igual seguís al paso 3. |
| 3. Write the splits | El plan es `.loop/plans/<slug>.md`, siempre, con su `## PR splits` (una línea si es un solo PR). En LOOP.md, indentá un ítem por PR debajo de la feature: `  - [ ] <slug> 1.2.1 feat: … (needs 1.1)`. |
| 4.1 `--check` | Sin cambios. Ningún PR entra al backlog hasta que `--check` no tenga `FIX:`. |
| 4.2–4.5 página de revisión, ExitPlanMode | **No abras la página ni esperes.** Fila `Review` en el inbox con el árbol (una línea por PR: ID, título, ~líneas) y la ruta del plan, y empezás a construir. Si el usuario comenta, re-planeá lo que todavía no está construido (plan, `--check`, backlog) y contestá en la fila. |
| 5. Build it | Sin cambios, salvo que no reabrís la página: re-preguntás antes de cada PR y volvés a dividir si creció. Si un cambio va más allá de subdividir una pieza que ya se mostró en el inbox, `Question` y seguí con otra tarea. |

Cuando la `Review` del plan se resuelve (confirmada o con cambios), registrala con `agentlog decide --title "Splits: <slug>" --tags pr-splits`.

## 3. commit: cada commit

Sin cambios a la skill. En el loop, además: el commit va en la branch del PR, y los comandos de verificación de LOOP.md pasan antes de cada commit.

## 4. split-prs: abrir los PRs

| Paso de split-prs | En el loop |
|---|---|
| Ramas | `loop/<slug>-<id>-<descripción>`, p. ej. `loop/client-filters-1.1-query-builder`. |
| 2. Plan: "wait for approval" | Si el plan viene de plan-splits y su fila ya está en el inbox, no se repite. Si no, fila `Review` con la tabla y seguí: los PRs salen como draft, así que se puede revertir. |
| Excepción de más de 1000 líneas | Approval (`--type Approval`). Esa tarea queda bloqueada hasta que conteste. Si la aprueba, `agentlog decide --tags pr-size`. |
| 4. Verify | Igual; nada se pushea con un check en rojo. |
| 5. Open the PRs | `gh pr create --draft …`. Después, el [agente revisor](REVIEW.md); solo con su APROBADO, `gh pr ready` en cada PR (del de abajo hacia arriba en un stack) y una fila `Review` por PR suelto o por stack, con los links en orden de merge, las líneas y el resumen del revisor. |
| Cerrar un PR abierto | Approval (`--type Approval`). |
| Mantener el stack | `--force-with-lease` solo sobre branches `loop/*` de ese stack. |

## 5. Revisor: antes de pasarle el PR al usuario

Lanzá un agente nuevo que revise el PR o el stack contra split-prs y el plan, con el brief de [REVIEW.md](REVIEW.md). Lo que no aprueba no llega al inbox: lo arreglás y vuelve a revisar; tras dos rondas de cambios, `Question`.

## 6. agentlog: registrar

Al cerrar la tarea, `agentlog decide` por cada decisión que un agente futuro debería respetar y que no esté ya en git: librerías elegidas, convenciones, alternativas descartadas, alcance recortado. Usá `--supersedes` si reemplaza una anterior.
