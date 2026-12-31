#!/usr/bin/env python3
"""Runner del autoloop para cualquier agente de línea de comandos.

Hace de reloj: corre al agente una vuelta por vez (un proceso nuevo cada vuelta, el estado vive en
<repo>/.loop/), lee qué pidió el agente para después y espera respuestas del inbox sin gastar tokens.

  runner.py start <repo> [--agent codex|claude|cmd] [--cmd "<comando>"] [--max-turns N] [--direction "<texto>"]
  runner.py review <repo> --brief-file <archivo>    lanza un agente revisor nuevo e imprime su respuesta
  runner.py show <repo>                             config y estado

Agentes:
  codex   codex exec, sandbox workspace-write con red (para git push y gh)
  claude  claude -p --permission-mode auto
  cmd     cualquier comando (--cmd). El prompt llega por stdin, salvo que el comando use {prompt}
          o {prompt_file}. {repo} se reemplaza por la raíz del repo.

El agente, en cada vuelta, deja en .loop/state.json "next": "now" (seguir ya), "wait" (todo bloqueado:
el runner espera al inbox) o "done" (cerrar). La config del agente queda en .loop/agent.json, así
`review` y los reinicios usan el mismo.
"""
import argparse
import json
import os
import shlex
import subprocess
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path

SKILL_DIR = Path(__file__).resolve().parent.parent
SKILLS_ROOT = SKILL_DIR.parent
INBOX = SKILL_DIR / "scripts" / "inbox.py"
AGENTLOG = Path.home() / ".claude" / "agentlog" / "agentlog.py"
AUTOLOOP_HOME = Path.home() / ".claude" / "autoloop"

PRESETS = {
    # El sandbox de Codex solo deja escribir en el repo: se suman el registro del inbox y la base de agentlog.
    "codex": ["codex", "exec", "--cd", "{repo}", "--sandbox", "workspace-write",
              "--add-dir", str(AUTOLOOP_HOME), "--add-dir", str(AGENTLOG.parent),
              "-c", "sandbox_workspace_write.network_access=true", "-"],
    "claude": ["claude", "-p", "--permission-mode", "auto", "--add-dir", str(AUTOLOOP_HOME), str(AGENTLOG.parent)],
}

REVIEW_CODEX = ["codex", "exec", "--cd", "{repo}", "--sandbox", "workspace-write", "--add-dir", str(AGENTLOG.parent), "-"]

TURN_PROMPT = """Estás corriendo UNA vuelta del autoloop en {repo}, lanzado por el runner: no hay nadie mirando esta sesión.

1. Leé {skill}/SKILL.md y seguilo. Los archivos que nombra están en {skill}/. Las otras skills que usa
   (agentlog, plan-splits, commit, split-prs) están en {skills}/<nombre>/SKILL.md: leelas cuando la cadena
   llegue a ellas. Donde una skill dice ${{CLAUDE_SKILL_DIR}}, es la carpeta de ese SKILL.md.
2. Estás en modo runner (ver {skill}/RUNTIME.md): hacé los pasos 1 a 5 de una vuelta y, en el paso 6,
   no programes ni esperes nada. Escribí en {repo}/.loop/state.json el campo "next":
   "now" si quedan tareas desbloqueadas, "wait" si todo espera al usuario, "done" si la dirección está
   cumplida o leíste un STOP. Después terminá.
{extra}"""

REVIEW_PROMPT = """Sos un agente revisor nuevo, lanzado por el runner del autoloop. Seguí este brief al pie de la letra.
Las skills que nombra están en {skills}/<nombre>/SKILL.md.

{brief}"""


def stamp():
    return datetime.now().astimezone().isoformat(timespec="seconds")


def loop_dir(repo, create=False):
    d = Path(repo).expanduser().resolve() / ".loop"
    if create:
        d.mkdir(exist_ok=True)
    if not d.is_dir():
        raise SystemExit(f"No hay .loop/ en {repo}: arrancá el loop una vez (setup) o creá la carpeta.")
    return d


def read_json(path, default):
    try:
        return json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return default


def write_json(path, data):
    tmp = Path(path).with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1))
    os.replace(tmp, path)


def agent_config(repo, agent=None, cmd=None):
    f = loop_dir(repo) / "agent.json"
    conf = read_json(f, {})
    if agent or cmd:
        agent = agent or ("cmd" if cmd else "codex")
        if agent == "cmd" and not cmd:
            raise SystemExit("--agent cmd necesita --cmd.")
        conf = {"agent": agent, "cmd": shlex.split(cmd) if cmd else PRESETS[agent]}
        write_json(f, conf)
    if not conf:
        raise SystemExit("Falta el agente: pasá --agent codex|claude o --cmd la primera vez.")
    return conf


def run_agent(conf, repo, prompt, log, timeout):
    """Corre el agente con el prompt. Devuelve (código de salida, salida)."""
    repo = str(Path(repo).expanduser().resolve())
    with tempfile.NamedTemporaryFile("w", suffix=".md", delete=False) as pf:
        pf.write(prompt)
    uses_arg = any("{prompt" in a for a in conf["cmd"])
    argv = [a.replace("{repo}", repo).replace("{prompt_file}", pf.name).replace("{prompt}", prompt) for a in conf["cmd"]]
    env = dict(os.environ, AUTOLOOP_RUNNER="1", AUTOLOOP_SKILL_DIR=str(SKILL_DIR), AUTOLOOP_REPO=repo)
    try:
        r = subprocess.run(argv, cwd=repo, env=env, input=None if uses_arg else prompt,
                           capture_output=True, text=True, timeout=timeout)
        code, out = r.returncode, r.stdout + (("\n[stderr]\n" + r.stderr) if r.stderr.strip() else "")
    except subprocess.TimeoutExpired as e:
        code, out = 124, f"[timeout tras {timeout}s]\n{e.stdout or ''}"
    except FileNotFoundError:
        code, out = 127, f"[no se encontró el comando {argv[0]}]"
    finally:
        os.unlink(pf.name)
    with open(log, "a") as f:
        f.write(f"\n===== {stamp()} · {' '.join(conf['cmd'][:2])} · salida {code}\n{out}\n")
    return code, out


def inbox(*args, timeout=None):
    return subprocess.run([sys.executable, str(INBOX), *args], capture_output=True, text=True, timeout=timeout)


def sync_agentlog():
    if AGENTLOG.exists():
        subprocess.run([sys.executable, str(AGENTLOG), "sync"], capture_output=True)


def cmd_start(a):
    repo = str(Path(a.repo).expanduser().resolve())
    if not (Path(repo) / ".git").exists():
        raise SystemExit(f"{repo} no es la raíz de un repo git.")
    d = loop_dir(repo, create=True)
    if not (d / "LOOP.md").exists() and not a.direction:
        raise SystemExit("Loop nuevo: pasá --direction con lo que querés que haga.")
    conf = agent_config(repo, a.agent, a.cmd)
    log, state_f = d / "runner.log", d / "state.json"
    print(f"autoloop runner · {repo} · {conf['agent']} · log en {log}", flush=True)
    failures, extra = 0, (f"\nDirección o tareas del usuario (argumentos de /autoloop): {a.direction}\n" if a.direction else "")
    for turn in range(1, a.max_turns + 1):
        state = read_json(state_f, {})
        state.pop("next", None)
        write_json(state_f, state)
        prompt = TURN_PROMPT.format(repo=repo, skill=SKILL_DIR, skills=SKILLS_ROOT, extra=extra)
        extra = ""
        print(f"{stamp()} · vuelta {turn}", flush=True)
        code, _ = run_agent(conf, repo, prompt, log, a.turn_timeout)
        sync_agentlog()
        nxt = read_json(state_f, {}).get("next")
        if code != 0 or nxt not in ("now", "wait", "done"):
            failures += 1
            print(f"  el agente salió con {code} y next={nxt!r} ({failures} seguidas)", flush=True)
            if failures >= 2:
                inbox("log", repo, f"Runner: the agent failed twice in a row (exit {code}). See .loop/runner.log")
                inbox("notify", repo, "Autoloop: the agent failed twice in a row, check .loop/runner.log")
                nxt = "wait"
            else:
                continue
        else:
            failures = 0
        print(f"  next={nxt}", flush=True)
        if nxt == "done":
            return
        if nxt == "wait":
            print(f"  esperando al inbox (hasta {a.wait}s)", flush=True)
            try:
                inbox("wait", repo, "--peek", "--timeout", str(a.wait), timeout=a.wait + 60)
            except subprocess.TimeoutExpired:
                pass
        else:
            time.sleep(a.pause)
    print(f"Llegué a --max-turns {a.max_turns}.")


def cmd_review(a):
    conf = dict(agent_config(a.repo))
    if conf["agent"] == "codex":  # el revisor no necesita red: solo lee y corre tests en un worktree
        conf["cmd"] = REVIEW_CODEX
    brief = Path(a.brief_file).read_text()
    code, out = run_agent(conf, a.repo, REVIEW_PROMPT.format(skills=SKILLS_ROOT, brief=brief),
                          loop_dir(a.repo) / "runner.log", a.timeout)
    sync_agentlog()
    print(out)
    sys.exit(code)


def cmd_show(a):
    d = loop_dir(a.repo)
    print(json.dumps({"agent": read_json(d / "agent.json", None), "state": read_json(d / "state.json", None)},
                     ensure_ascii=False, indent=1))


def main():
    p = argparse.ArgumentParser(prog="runner.py", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd_name", required=True)
    sp = sub.add_parser("start"); sp.add_argument("repo")
    sp.add_argument("--agent", choices=["codex", "claude", "cmd"]); sp.add_argument("--cmd")
    sp.add_argument("--max-turns", type=int, default=200); sp.add_argument("--direction", help="dirección o tareas, como los argumentos de /autoloop")
    sp.add_argument("--turn-timeout", type=int, default=90 * 60, help="segundos por vuelta")
    sp.add_argument("--wait", type=int, default=1800, help="segundos máximos esperando al inbox")
    sp.add_argument("--pause", type=int, default=5, help="segundos entre vueltas con next=now")
    sp.set_defaults(fn=cmd_start)
    sp = sub.add_parser("review"); sp.add_argument("repo"); sp.add_argument("--brief-file", required=True)
    sp.add_argument("--timeout", type=int, default=45 * 60); sp.set_defaults(fn=cmd_review)
    sp = sub.add_parser("show"); sp.add_argument("repo"); sp.set_defaults(fn=cmd_show)
    a = p.parse_args()
    a.fn(a)


if __name__ == "__main__":
    main()
