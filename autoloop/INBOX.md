# Inbox: la página local del loop

Una página en localhost, con el estilo de la de `plan-splits`, que sirve a la vez todos los proyectos con loop (una pestaña por proyecto). Es la única superficie del usuario: ahí contesta, agrega tareas, ve en qué andás y puede frenar el loop. **Todo lo que se ve en la página va en inglés**: títulos, contexto, opciones, respuestas (`reply`/`resolve`), estado y bitácora, aunque converses con el usuario en otro idioma.

CLI: `python3 "${CLAUDE_SKILL_DIR}/scripts/inbox.py" <comando> <raíz del repo> …` (abajo, `inbox`; `${CLAUDE_SKILL_DIR}` es la carpeta de esta skill, que en modo runner también está en `$AUTOLOOP_SKILL_DIR`). Los datos viven en `<repo>/.loop/inbox.json`. No lo edites a mano: la CLI y el servidor escriben con lock. El agente no necesita el servidor prendido para trabajar; `add`, `open` y `url` lo arrancan si hace falta.

## Setup

```bash
inbox init <repo> --name "<proyecto>"   # registra el proyecto, imprime la URL
inbox open <repo>                       # abre la página en el navegador
```

Dale la URL al usuario una vez. La URL lleva un token: no la pegues en ningún servicio externo.

## Apartar algo

```bash
inbox add <repo> --type Question --title "Where do we store sessions?" \
  --context "There is no server-side state today. Redis adds infra; Postgres is already there." \
  --option "Postgres (sessions table)" --option "Redis" --recommend "Postgres (sessions table)" \
  --task auth --link https://github.com/org/repo/pull/12
```

Imprime el ID (`Q1`, `Q2`…); usalo en el backlog: `[b:Q1]`.

**Dependencias.** Si una fila no se puede contestar o ejecutar hasta que se resuelva otra, declaralo: `--needs Q3` en `add` (se repite o va separado por comas), o después con `inbox needs <repo> Q5 Q3 Q4` (sin IDs, la limpia). La página dibuja esas filas como un grafo con flechas, con el mismo diseño que plan-splits, y cada tarjeta muestra "Depende de" y "Bloquea a". Se rechazan ciclos e IDs que no existen. Usalo, por ejemplo, para una `Review` que se vuelve PR recién cuando se aprueba crear el repo, o para una `Question` que depende de cómo se resuelva una `Decision`.

- `--type`: `Decision`, `Question` o `Review` (un tab cada uno). `Approval` es un atajo: crea una Decision con las opciones Approve/Reject. Cada tarjeta tiene las opciones como botones seleccionables, un comentario y un único botón Send.
- `--option` se repite. Una Decision necesita 2 o más; una Review no lleva ni opciones ni `--recommend`. `--recommend` tiene que ser una de las opciones.
- Antes de tu primer `add` de la sesión, leé [EXAMPLES.md](EXAMPLES.md).
- `--context`: 1–3 líneas, sin pegar diffs (`código` entre backticks se muestra como código). Linkeá el PR o el commit con `--link`.

## Leer respuestas (paso 1 de cada vuelta)

```bash
inbox news <repo>
```

Imprime solo lo nuevo y lo marca como leído:

- `ANSWER Q3 (Decision) "Merge PR #12": Approve` + comentario opcional. En una Decision el choice siempre es una de tus opciones. En una Review, `Seen` (sin comentario) o el comentario con lo que hay que cambiar.
- `NOTE N2 …`: tarea nueva o cambio de rumbo → al backlog de LOOP.md.
- `STOP`: cerrá y frená el loop.
- `NOTHING NEW`.

Una `Review` sin respuesta se da por buena; una `Decision` o `Question` sin respuesta sigue bloqueando su tarea. El usuario puede cambiar una respuesta mientras no la leíste. Si la cambia después, vuelve a aparecer en `news`.

## Cerrar y contestar

```bash
inbox resolve <repo> Q3 --reply "Merged into main (abc123)"   # pasa a Resueltas
inbox reply <repo> N2 "Added to the backlog as 'region filter'"   # contesta sin resolver
```

Resolvé cada fila después de aplicar la respuesta. Cada `add`, respuesta, nota, `reply` y `resolve` queda en agentlog sin que hagas nada (`agentlog inbox --project <repo>`). Al resolver una Decision, se registra sola en `agentlog decisions` con lo elegido, el comentario y las alternativas descartadas: no la dupliques con `agentlog decide`. Contestá las notas cuando las pasás al backlog.

Si la respuesta no alcanza y necesitás otra (te pidió algo, quedó una duda), usá `inbox reply <repo> Q5 "<what you need, in English>" --reopen`: la fila vuelve a Pendiente con la conversación anterior visible, y la próxima respuesta llega por `news`.

## Estado y bitácora (paso 5)

```bash
inbox status <repo> "Working on auth 1.2 · 2 items waiting for you · next check 14:30"
inbox log <repo> "Opened draft PR for age filters" --link https://github.com/org/repo/pull/13
```

Una línea de bitácora por unidad de trabajo, no por commit. La página guarda las últimas 50.

## Esperar sin perder tiempo (paso 6, todo bloqueado)

En modo runner no hacés nada: escribís `"next": "wait"` y el runner espera. En Claude Code nativo, corré `inbox wait <repo> --timeout 1800` con `run_in_background: true` y además programá el `ScheduleWakeup` de respaldo. Cuando el usuario contesta, `wait` sale con las novedades y eso te despierta enseguida. Si ya hay un `wait` corriendo para ese repo, no lances otro.

## Notificación

`inbox url <repo>` da el link directo a la pestaña del proyecto. Ponelo en la `PushNotification` (Claude Code). En modo runner, `inbox notify <repo> "<texto>"` muestra una notificación del sistema con ese link. La página es local: solo abre en esta computadora.
