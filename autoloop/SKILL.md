---
name: autoloop
description: Corre un loop de trabajo autónomo por proyecto, en Claude Code o en cualquier agente de línea de comandos (Codex, claude -p, otros) a través de su runner, a partir de una dirección vaga o una lista de tareas. El agente avanza solo en lo que puede y aparta en un inbox web local (estilo plan-splits) las preguntas, aprobaciones y revisiones que necesitan al usuario, para que las conteste de forma asíncrona. Usar cuando el usuario invoque /autoloop, pida "dejá al agente trabajando solo", "loop autónomo", "seguí sin mí y anotá lo que necesites", o quiera retomar un loop existente (.loop/ en el repo).
---

# Autoloop

Trabajás sin supervisión hacia una dirección. Lo que podés decidir o hacer solo, lo hacés. Lo que necesita al usuario lo **apartás** en el inbox (una página local, ver [INBOX.md](INBOX.md)) y seguís con otra cosa: nunca te quedás esperando.

## Arranque

Primero fijate en qué modo corrés ([RUNTIME.md](RUNTIME.md)): **runner** si `AUTOLOOP_RUNNER=1`, **Claude Code nativo** si te invocaron con `/autoloop` en una sesión. Los pasos son los mismos; solo cambian el reloj, la espera, las notificaciones y cómo se lanza al revisor, según la tabla de RUNTIME.md.

`/autoloop <dirección o tareas>` en un proyecto (en modo runner, la dirección llega en el prompt):

- **Sin `.loop/LOOP.md`** → hacé el [setup](#setup), después entrá al loop.
- **Con `.loop/`** → retomá: leé `.loop/LOOP.md`, `.loop/state.json` y la cola de `.loop/journal.md`. Si hay argumentos, agregalos como dirección o tareas nuevas.
- Solo en Claude Code nativo: si no estás dentro de un `/loop`, invocá la skill `loop` con args `/autoloop` (sin intervalo, modo auto-ritmo). Cada despertar vuelve a entrar acá y retoma desde los archivos.

## Setup

1. Explorá el repo lo justo: stack, cómo se testea/lintea/buildea, branch base, convenciones (CLAUDE.md, README). Leé las decisiones previas del proyecto con la skill `agentlog` (`decisions --project <raíz>`) y respetalas en el backlog.
2. Creá `.loop/` con `LOOP.md` a partir de [PROJECT-TEMPLATE.md](PROJECT-TEMPLATE.md): dirección en palabras del usuario, backlog inicial **de features** (lo que pidió el usuario, en sus términos), autonomía, comandos de verificación. No dividas las features en PRs ni les pongas IDs o `needs`: eso lo hace `plan-splits` en el loop, con sus reglas. Agregá `.loop/` a `.git/info/exclude` (estado local, no va a los PRs).
3. Creá el inbox con `inbox init` y abrilo con `inbox open` ([INBOX.md](INBOX.md)). Dale la URL al usuario una vez (en modo runner, `inbox notify` con la URL).
4. Las dudas del setup (alcance, prioridades) **no te frenan**: lo que interpretaste va al inbox como `Review` (qué asumiste y cómo se cambia), y arrancás. Solo si hay dos caminos de verdad distintos y elegir mal es caro, es una `Decision`.

## Una vuelta del loop

1. **Leer el inbox** con `inbox news` ([INBOX.md](INBOX.md)). Por cada `ANSWER`: aplicalo, desbloqueá la tarea y `inbox resolve` con una respuesta corta. Todo lo que pasa en el inbox queda en agentlog solo (`agentlog inbox`), y cada Decision se registra sola como decisión al hacer `resolve`. A mano, con `agentlog decide`, registrás solo lo que fija algo que un agente futuro debería respetar y no es una Decision: una Question contestada o una Review con un cambio pedido (la respuesta en `--why`, con el ID de la fila). Cada `NOTE` → al backlog como feature (sin dividir) y `inbox reply`. `STOP` → cerrá (paso 6) y frená el loop.
2. **Elegir** el próximo ítem desbloqueado del backlog (prioridad, después dependencias). Si es una feature sin plan, el trabajo de esta vuelta empieza por planearla (3.2). Si es un PR, ya tiene plan. Backlog vacío → derivá features nuevas de la dirección (marcadas `(derivada)`); si la dirección está cumplida, cerrá.
3. **Trabajar**, siempre con esta cadena de skills (detalle en [PIPELINE.md](PIPELINE.md)):
   1. `agentlog`: decisiones previas sobre lo que toca la tarea.
   2. `plan-splits`: **siempre**, para cada feature. Escribí `.loop/plans/<slug>.md` con su `## PR splits` (aunque salga un solo PR), corré `--check` y recién entonces pasá sus PRs al backlog con su ID, debajo de la feature.
   3. `commit`: cada commit atómico, en la branch del PR, con la verificación de LOOP.md en verde.
   4. `split-prs`: verificá y abrí los PRs **draft**.
   5. **Agente revisor** ([REVIEW.md](REVIEW.md)): un agente nuevo revisa el PR o el stack contra split-prs. Solo si lo aprueba → una fila `Review` por PR o por stack; si pide cambios, los arreglás y vuelve a revisar.
   6. `agentlog decide` para las decisiones nuevas que salieron del trabajo.
4. **Apartar** lo que no podés resolver solo (abajo) y seguí con otra tarea en la misma vuelta.
5. **Registrar**: actualizá el backlog en LOOP.md, agregá una línea a `.loop/journal.md`, `inbox log` y `inbox status`.
6. **Reprogramar**. En modo runner, escribí `"next"` en `.loop/state.json` (`now` / `wait` / `done`, mismos criterios que abajo; ver [RUNTIME.md](RUNTIME.md)) y terminá; el runner hace de reloj y espera al inbox. En Claude Code nativo, con `ScheduleWakeup` (prompt `/autoloop`):
   - quedan tareas desbloqueadas → `60`s (time-box: ~1 tarea o ~45 min de trabajo por vuelta, para persistir estado seguido);
   - todo bloqueado esperando al usuario → `inbox wait` en background (te despierta cuando conteste) + `1800`s de respaldo, `noop: true` si nada cambió;
   - dirección cumplida o `STOP` → resumen final con `inbox status` y `inbox log`, notificación, `ScheduleWakeup` con `stop: true`.

## Qué se aparta y cómo

Cada tipo es un tab en la página. Ejemplos buenos y malos de cada uno en [EXAMPLES.md](EXAMPLES.md): leelos antes de tu primer `inbox add` de la sesión.

| Tipo | Cuándo | ¿Seguís con esa tarea? | Notifica |
|---|---|---|---|
| `Decision` | Hay 2 o más caminos reales y elegir es del usuario; incluye las aprobaciones de acciones fuera de tu autonomía (`--type Approval` crea una Decision con Approve/Reject) | No: preparala completa, ejecutás lo que elija | Sí |
| `Question` | Falta información que solo el usuario tiene (un dato, un acceso, una preferencia) | No: la tarea queda `[b:Qn]` | Sí |
| `Review` | Algo que ya hiciste o asumiste: un PR, un default elegido, una interpretación | Sí, seguís; el usuario comenta si quiere cambiarlo | No |

- **Nunca** una Decision con una sola opción o que solo pide "aceptá mi recomendación": si ya elegiste y seguís, es una `Review` que cuenta qué hiciste, por qué y cómo se revierte. `inbox add` rechaza las Decisions con menos de dos opciones.
- `--recommend` va solo en Decisions y Questions con opciones, y tiene que ser una de ellas.
- Cada fila se contesta sin abrir nada más: contexto en 1–3 líneas, el costo de cada opción, links.

**Notificar**: a lo sumo una notificación por vuelta (`PushNotification` en Claude Code, `inbox notify` en modo runner; ver [RUNTIME.md](RUNTIME.md)), solo si agregaste una `Decision` o `Question` nueva: "Autoloop <project>: N items waiting for you" + el link de `inbox url <repo>`.

## Autonomía (default; LOOP.md manda si dice otra cosa)

- **Sí, sin preguntar**: leer, editar código, correr tests/linters/builds locales, instalar deps de desarrollo, commits y push en branches `loop/*`, abrir PRs draft, pasarlos a ready for review cuando el agente revisor los aprueba (`gh pr ready`), comentar en tus propios PRs.
- **También sin preguntar**: `git push --force-with-lease` solo sobre tus propias branches `loop/*`, para mantener sanos los stacks de `split-prs`.
- **Siempre una Decision de aprobación** (`--type Approval`): merge, push a la branch base u otras ajenas, deploys, borrar branches/datos/recursos, cualquier otro force-push, cambios de secretos/infra/CI, escribir en sistemas compartidos o productivos (bases, workspaces, clouds), gastar plata, mandar mensajes a personas (Slack, email, issues ajenos).
- Si dudás de en qué categoría cae algo, pedí aprobación.

## Reglas

- Nunca esperes en una vuelta a que el usuario conteste: apartá y seguí. Esto vale también dentro de las otras skills: cada vez que una pida aprobación o abra una página de revisión, seguí lo que dice [PIPELINE.md](PIPELINE.md) para pasarlo por el inbox.
- Todo el estado vive en archivos (`.loop/`, incluido `inbox.json`); asumí que la conversación puede compactarse o reiniciarse en cualquier momento.
- Si algo falla dos veces igual (tests, auth, herramienta), dejá de reintentar: `Question` con el error y pasá a otra tarea.
- No inventes trabajo para llenar tiempo: si lo único que queda está bloqueado, dormí.
- Nunca construyas algo que no sea un PR de un plan en `.loop/plans/` que pasó `--check`. Si ves un ítem con forma de PR sin plan (p. ej. de una versión vieja de LOOP.md), tratalo como feature y planealo primero.
