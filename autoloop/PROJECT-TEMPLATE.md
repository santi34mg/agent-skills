# Plantilla de `.loop/LOOP.md`

Copiá esto a `<repo>/.loop/LOOP.md` y completalo en el setup. Es el contrato del loop para este proyecto: el usuario puede editarlo en cualquier momento y manda sobre los defaults de SKILL.md.

```markdown
# Loop: <proyecto>

## Dirección
<Las palabras del usuario, tal cual. Debajo, 2–4 bullets con tu interpretación concreta.>

## Hecho cuando
<Criterio para cerrar el loop. Si el usuario no dio uno, proponé uno y apartalo como Review.>

## Backlog
<!-- [ ] pendiente · [~] en curso · [b:Q3] bloqueada por la fila Q3 del inbox · [x] hecha (con link a PR/commit) -->
<!-- Arriba van features, como las pidió el usuario. Sus PRs los agrega plan-splits, indentados, al planear la feature. -->
- [ ] <feature, en palabras del usuario>
- [~] <feature> → plan: .loop/plans/<slug>.md
  - [x] <slug> 1.1 refactor: … (needs -) → PR #12
  - [ ] <slug> 1.2 feat: … (needs 1.1)
- [ ] <feature> (derivada)

## Verificación
<Comandos que tienen que pasar antes de cada commit, p. ej. `npm test && npm run lint`.>

## Git
- Branch base: `main`
- Branches: `loop/<slug>-<id>-<descripción>` (una por PR de plan-splits); PRs draft vía split-prs
- Planes de splits: `.loop/plans/<slug>.md`

## Autonomía
<Vacío = defaults de la skill. Acá van los cambios de este proyecto, p. ej.:
- Sí: correr migraciones contra la base local
- No: tocar `infra/` ni nada de facturación
- Perfil de Databricks permitido: `<perfil-dev>`; nunca prod>

## Notas
<Lo que aprendiste del proyecto y conviene recordar entre vueltas.>
```

## `.loop/state.json`

```json
{
  "iteration": 0,
  "wait_running": false,
  "next": "now"
}
```

`next` solo se usa en modo runner ([RUNTIME.md](RUNTIME.md)): `now`, `wait` o `done`, lo escribe el agente al final de cada vuelta. `.loop/agent.json` (qué agente lanza el runner) y `.loop/runner.log` los escribe el runner.

## `.loop/journal.md`

Una línea por acción, la más nueva al final: `2026-12-29 14:05 · vuelta 3 · <qué hiciste> · <link>`. Al retomar leé solo las últimas ~30 líneas.
