# Ejemplos de filas del inbox

Un ejemplo bueno por tipo, y los errores más comunes reescritos. Antes de cada `inbox add`, comparalo con estos. El contenido de las filas va en inglés, como en estos ejemplos.

## Decision: el usuario elige entre caminos reales

```bash
inbox add <repo> --type Decision --title "How do we split long texts before synthesizing?" \
  --context 'With texts over ~2000 characters, say is slow and cannot be interrupted midway. By sentence: natural breaks, ~40 more lines. Fixed length: trivial, but cuts words in half. No splitting: zero work, the problem stays.' \
  --option "By sentence (period, question or exclamation mark)" --option "Fixed length (500 characters)" --option "Don't split for now" \
  --recommend "By sentence (period, question or exclamation mark)" --task "core 4"
```

Por qué está bien: hay tres caminos con costos distintos, el contexto dice el costo de cada uno, y la recomendación es una de las opciones.

## Approval: una Decision sobre una acción fuera de tu autonomía

```bash
inbox add <repo> --type Approval --title "Merge the core 1–2 stack into main" \
  --context 'Both draft PRs are green (243 lines total). On approval: I mark them ready, squash-merge bottom-up, and rebase core 3–5 onto main.' \
  --link https://github.com/org/repo/pull/1 --link https://github.com/org/repo/pull/2 --task core
```

Por qué está bien: dice exactamente qué vas a ejecutar si aprueba, y la acción ya está preparada.

## Question: falta un dato que solo tiene el usuario

```bash
inbox add <repo> --type Question --title "Which Spanish voice should be the default?" \
  --context 'Without --voice it uses the system voice (English) today. There are 12 Spanish voices installed, including Paulina (es_MX), Mónica (es_ES) and Eddy (es_ES and es_MX). Listen to them with `tts-dummy --list-voices --lang es`.' \
  --option "Paulina (es_MX)" --option "Mónica (es_ES)" --task "core 2"
```

Por qué está bien: es una preferencia del usuario, no algo que el agente pueda deducir; las opciones aceleran la respuesta, pero puede escribir otra.

## Review: algo que ya hiciste o asumiste

```bash
inbox add <repo> --type Review --title "Chose Python 3.12 + uv + pytest as the stack" \
  --context 'No runtime dependencies; pytest is the only dev one. 2 PRs are already built on top. To change it: tell me which and I rewrite the scaffold (core 1 is 113 lines).' \
  --task setup
```

Por qué está bien: no pide permiso para algo ya hecho. Cuenta qué hiciste, por qué y cuánto cuesta revertirlo, y el trabajo sigue.

## Errores comunes

**Una Decision que solo pide aceptar tu recomendación.** Si no hay otro camino que de verdad considerarías, no es una decisión del usuario.

```bash
# Mal: una sola opción, o solo --recommend
inbox add <repo> --type Decision --title "Stack: Python + uv + pytest" --recommend "Python + uv + pytest"
# Bien: es una Review de lo que ya elegiste (ver el ejemplo de Review)
```

**Opciones de relleno para que parezca una decisión.** "Hacerlo bien" vs. "hacerlo mal" no son dos caminos.

```bash
# Mal
--option "Write tests" --option "Skip tests"
# Bien: si nadie elegiría la otra, hacelo y, si vale la pena contarlo, dejá una Review
```

**Una Question que se responde leyendo el repo.** Si la respuesta está en el código, en el README, en agentlog o en `--help`, buscala vos.

```bash
# Mal
inbox add <repo> --type Question --title "Which Python version does the project use?"
# Bien: leé .python-version y pyproject.toml
```

**Contexto que obliga a abrir otra cosa para entender.**

```bash
# Mal
--context "See the PR"
# Bien: qué cambia, cuántas líneas tiene, qué querés que mire, y el link con --link
```
