#!/usr/bin/env python3
"""Inbox local del autoloop: una página en localhost donde el usuario contesta lo que el agente apartó.

  inbox.py init <repo> [--name N]        registra el proyecto y crea <repo>/.loop/inbox.json
  inbox.py add <repo> --type T --title X [--context X] [--option X]... [--recommend X] [--link URL]... [--task SLUG] [--needs ID]...
  inbox.py needs <repo> <ID> [<ID que necesita>...]   fija de qué filas depende (sin IDs: ninguna)
  inbox.py news <repo>                   respuestas, notas y STOP nuevos; los marca como leídos
  inbox.py wait <repo> [--timeout S] [--peek]   espera novedades, las imprime y sale (--peek: sin marcarlas)
  inbox.py notify <repo> <texto>         notificación del sistema con el link a la página
  inbox.py reply <repo> <ID> <texto> [--reopen]   contestar sin resolver; --reopen le pide otra respuesta
  inbox.py resolve <repo> <ID> [--reply X]
  inbox.py status <repo> <texto>         línea de estado que ve el usuario
  inbox.py log <repo> <texto> [--link URL]
  inbox.py open [<repo>]                 arranca el servidor si hace falta y abre la página
  inbox.py url [<repo>]                  URL de la página (para notificaciones)
  inbox.py stop                          apaga el servidor

Un solo servidor sirve todos los proyectos registrados. Los datos viven en cada
<repo>/.loop/inbox.json; el servidor y la CLI escriben con lock, así que el agente
no necesita el servidor prendido para trabajar.
"""
import argparse
import fcntl
import importlib.util
import json
import os
import secrets
import shutil
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from contextlib import contextmanager
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HOME = Path.home() / ".claude" / "autoloop"
REGISTRY = HOME / "projects.json"
SERVER = HOME / "server.json"
TYPES = ["Decision", "Question", "Review"]
APPROVAL = ["Approve", "Reject"]  # una Approval es una Decision con estas opciones
# Nombres en español de versiones anteriores: se aceptan en --type y se migran al leer inbox.json.
LEGACY_TYPES = {"Decisión": "Decision", "Pregunta": "Question", "Revisión": "Review", "Aprobación": "Approval", "Nota": "Note"}
LEGACY_WORDS = {"Aprobar": "Approve", "Rechazar": "Reject", "Visto": "Seen"}
LOG_KEEP = 50


def now():
    return datetime.now().astimezone().isoformat(timespec="seconds")


def read_json(path, default):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def write_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(value, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.chmod(0o600)
    tmp.replace(path)


def repo_path(repo):
    return Path(repo).expanduser().resolve()


def inbox_file(repo):
    return repo_path(repo) / ".loop" / "inbox.json"


def empty(name):
    return {"name": name, "status": "", "status_at": None, "agent_seen_at": None, "next_q": 1, "next_n": 1,
            "items": [], "notes": [], "log": [], "stop": None}


_agentlog = None


def agentlog():
    """El módulo agentlog (~/.claude/agentlog/agentlog.py), o None si no está instalado."""
    global _agentlog
    if _agentlog is None:
        path = Path.home() / ".claude" / "agentlog" / "agentlog.py"
        _agentlog = False
        if path.exists():
            spec = importlib.util.spec_from_file_location("agentlog", path)
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            _agentlog = mod
    return _agentlog or None


def record(repo, item, actor, action, choice=None, text=None):
    """Deja cada interacción con el inbox en agentlog. Nunca rompe el inbox si agentlog falla."""
    try:
        mod = agentlog()
        if mod:
            mod.log_inbox(str(repo_path(repo)), item.get("id"), item.get("type", "Note"), item.get("title"),
                          actor, action, choice, text)
    except Exception as e:
        print(f"agentlog: {e}", file=sys.stderr)


def record_decision(repo, item, reply):
    """Una Decisión resuelta queda como decisión en agentlog: elegido, motivo y alternativas."""
    try:
        mod, a = agentlog(), item.get("answer") or {}
        if not (mod and a.get("choice")):
            return None
        others = [o for o in item["options"] if o != a["choice"]]
        why = f'Chosen by the user in the inbox ({item["id"]}).' + (f' Comment: {a["text"]}' if a.get("text") else "")
        if reply:
            why += f" Agent: {reply}"
        return mod.record_decision(str(repo_path(repo)), item["title"], a["choice"], why,
                                   "; ".join(others) or None, ",".join(filter(None, ["inbox", item.get("task")])))
    except Exception as e:
        print(f"agentlog: {e}", file=sys.stderr)


def normalize(data):
    """Migra filas de versiones anteriores: tipos y palabras en español → inglés; Approval → Decision;
    Decision sin opciones reales → Review."""
    word = lambda w: LEGACY_WORDS.get(w, w)
    for i in data.get("items", []):
        i["type"] = LEGACY_TYPES.get(i["type"], i["type"])
        i["options"] = [word(o) for o in i["options"]]
        i["recommend"] = word(i.get("recommend") or "")
        for a in [i.get("answer")] + [t.get("answer") for t in i.get("history", [])]:
            if a and a.get("choice"):
                a["choice"] = word(a["choice"])
        if i["type"] == "Approval":
            i["type"], i["options"] = "Decision", i["options"] or list(APPROVAL)
        elif i["type"] == "Decision" and len(i["options"]) < 2:
            if i.get("recommend"):
                i["context"] = (i["context"] + "\n" if i["context"] else "") + f'Chose: {i["recommend"]}'
            i.update(type="Review", options=[], recommend="")
        i.setdefault("needs", [])
    return data


def validate_new(kind, options, recommend):
    if kind == "Decision" and len(options) < 2:
        raise SystemExit("A Decision needs at least two real options (--option). If you already chose and moved on, "
                         "it is a Review: say in --context what you did and how to undo it.")
    if kind == "Review" and (options or recommend):
        raise SystemExit("A Review takes no options or recommendation: say in --context what you did, "
                         "why, and how to undo it.")
    if recommend and recommend not in options:
        raise SystemExit("--recommend must be one of the --option values.")


@contextmanager
def locked(repo):
    """Lee, deja modificar y guarda inbox.json bajo un lock compartido por la CLI y el servidor."""
    f = inbox_file(repo)
    if not f.exists():
        raise SystemExit(f"No inbox in {repo}: run `inbox.py init {repo}` first.")
    with open(f.with_suffix(".lock"), "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        data = normalize(read_json(f, None) or empty(repo_path(repo).name))
        yield data
        write_json(f, data)


def find(data, iid):
    return next((x for x in data["items"] + data["notes"] if x["id"] == iid), None)


def parse_ids(values):
    return [x.strip().upper() for v in values for x in v.split(",") if x.strip()]


def check_needs(data, iid, needs):
    ids = {i["id"] for i in data["items"]}
    missing = [n for n in needs if n not in ids]
    if missing:
        raise SystemExit(f"Not found: {', '.join(missing)}")
    if iid in needs:
        raise SystemExit(f"{iid} cannot depend on itself.")
    graph = {i["id"]: i.get("needs", []) for i in data["items"]}
    graph[iid] = needs

    def reaches(start, target, seen=()):
        return any(n == target or (n not in seen and reaches(n, target, (*seen, n))) for n in graph.get(start, []))

    if any(reaches(n, iid) for n in needs):
        raise SystemExit(f"That creates a dependency cycle with {iid}.")


def projects():
    return {p: v for p, v in read_json(REGISTRY, {}).items() if Path(p, ".loop", "inbox.json").exists()}


# --- Novedades para el agente --------------------------------------------------------

def collect_news(data):
    items = [i for i in data["items"] if i["state"] == "answered" and not i["seen"]]
    notes = [n for n in data["notes"] if not n["seen"]]
    stop = data["stop"] if data["stop"] and not data["stop"]["seen"] else None
    return items, notes, stop


def take_news(repo):
    with locked(repo) as data:
        items, notes, stop = collect_news(data)
        for x in items + notes:
            x["seen"] = True
        if stop:
            stop["seen"] = True
        data["agent_seen_at"] = now()
        return items, notes, stop


def print_news(items, notes, stop):
    if not (items or notes or stop):
        print("NOTHING NEW")
        return
    for i in items:
        a = i["answer"]
        head = f'ANSWER {i["id"]} ({i["type"]}) "{i["title"]}"'
        if a.get("choice"):
            head += f': {a["choice"]}'
        print(head)
        if a.get("text"):
            print(a["text"])
        print()
    for n in notes:
        print(f'NOTE {n["id"]} (new task or change of direction):\n{n["text"]}\n')
    if stop:
        print("STOP: the user asked to stop the loop.")


# --- Servidor ------------------------------------------------------------------------

def serve():
    old = read_json(SERVER, {})
    token = old.get("token") or secrets.token_urlsafe(24)
    page_file = Path(__file__).with_name("inbox.html")  # se relee en cada pedido
    last = {"request": time.monotonic()}

    def state():
        out = []
        for path, meta in projects().items():
            data = read_json(inbox_file(path), None)
            if data:
                normalize(data)
                out.append({"path": path, **data, "name": data.get("name") or meta.get("name")})
        out.sort(key=lambda p: (-sum(i["state"] == "pending" for i in p["items"]), p["name"].lower()))
        return {"projects": out, "types": TYPES}

    def post(action, body):
        path = body.get("project")
        if path not in projects():
            return "That project is not registered."
        with locked(path) as data:
            error, event = apply(data, action, body)
        if event:
            record(path, *event)
        return error

    def apply(data, action, body):
        """Aplica una acción del usuario. Devuelve (error, evento para agentlog)."""
        if True:
            if action == "answer":
                item = next((i for i in data["items"] if i["id"] == body.get("id")), None)
                if not item:
                    return "That item no longer exists.", None
                if item["state"] == "resolved":
                    return "The agent already resolved this item.", None
                choice, text = str(body.get("choice") or "").strip(), str(body.get("text") or "").strip()
                if item["type"] == "Decision" and choice not in item["options"]:
                    return "Pick one of the options.", None
                if item["type"] == "Question" and not (choice or text):
                    return "Pick an option or write an answer.", None
                if item["type"] == "Review" and not text:
                    choice = "Seen"
                item.update(state="answered", seen=False, answer={"choice": choice, "text": text, "at": now()})
                return None, (item, "user", "answer", choice, text)
            elif action == "note":
                text = str(body.get("text") or "").strip()
                if not text:
                    return "The note is empty.", None
                note = {"id": f'N{data["next_n"]}', "text": text, "at": now(), "seen": False, "reply": None}
                data["notes"].append(note)
                data["next_n"] += 1
                return None, ({"id": note["id"], "type": "Note", "title": None}, "user", "note", None, text)
            elif action == "stop":
                data["stop"] = {"at": now(), "seen": False}
                return None, ({"id": "STOP", "type": None, "title": None}, "user", "stop")
            elif action == "unstop":
                if data["stop"] and data["stop"]["seen"]:
                    return "The agent already read the STOP.", None
                data["stop"] = None
                return None, ({"id": "STOP", "type": None, "title": None}, "user", "unstop")
            return "Unknown action.", None

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def send(self, value, status=200, kind="application/json"):
            body = value if isinstance(value, bytes) else json.dumps(value, ensure_ascii=False).encode()
            self.send_response(status)
            self.send_header("Content-Type", kind + "; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Content-Security-Policy", "default-src 'none'; style-src 'unsafe-inline'; "
                             "script-src 'unsafe-inline'; connect-src 'self'; frame-ancestors 'none'")
            self.end_headers()
            self.wfile.write(body)

        def action(self):
            # Las respuestas dirigen al agente: el token frena pedidos a ciegas de otros sitios
            # y el chequeo de Host frena DNS rebinding.
            _, given, *rest = self.path.split("?")[0].split("/", 2) + [""]
            if self.headers.get("Host", "") != f"127.0.0.1:{self.server.server_port}" or \
                    not secrets.compare_digest(given.encode(), token.encode()):
                self.send({"error": "Forbidden"}, 403)
                return None
            last["request"] = time.monotonic()
            return rest[0]

        def do_GET(self):
            action = self.action()
            if action == "":
                self.send(page_file.read_bytes(), kind="text/html")
            elif action == "state":
                self.send(state())
            elif action == "ping":
                self.send({"ok": True})
            elif action is not None:
                self.send({"error": "Not found"}, 404)

        def do_POST(self):
            action = self.action()
            if action is None:
                return
            try:
                size = int(self.headers.get("Content-Length", 0))
                body = json.loads(self.rfile.read(size)) if 0 < size <= 100_000 else {}
                if not isinstance(body, dict):
                    raise ValueError
            except ValueError:
                return self.send({"error": "Invalid request"}, 400)
            if action == "shutdown":
                self.send({})
                threading.Thread(target=self.server.shutdown).start()
                return
            try:
                error = post(action, body)
            except SystemExit as e:
                error = str(e)
            self.send({"error": error} if error else {}, 409 if error else 200)

    # Mantener puerto y token entre reinicios, así una pestaña abierta se reconecta.
    try:
        httpd = ThreadingHTTPServer(("127.0.0.1", old.get("port", 0)), Handler)
    except OSError:
        httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    httpd.daemon_threads = True
    write_json(SERVER, {"port": httpd.server_port, "token": token, "pid": os.getpid()})

    def stop_when_idle():  # un día sin nadie mirando la página ni agentes usándola
        while time.monotonic() - last["request"] < 24 * 3600:
            time.sleep(60)
        httpd.shutdown()

    threading.Thread(target=stop_when_idle, daemon=True).start()
    httpd.serve_forever()


def base_url():
    info = read_json(SERVER, None)
    return f'http://127.0.0.1:{info["port"]}/{info["token"]}/' if info else None


def call(action, body=None, timeout=3):
    base = base_url()
    if not base:
        return None
    req = urllib.request.Request(base + action, None if body is None else json.dumps(body).encode())
    try:
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req, timeout=timeout) as r:
            return json.load(r)
    except (OSError, ValueError, urllib.error.HTTPError):
        return None


def start():
    if call("ping"):
        return
    subprocess.Popen([sys.executable, __file__, "serve"], start_new_session=True,
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(50):
        time.sleep(0.1)
        if call("ping"):
            return
    raise SystemExit("The inbox server did not start.")


def page_url(repo=None):
    start()
    url = base_url()
    if repo:
        url += "#" + urllib.parse.quote(str(repo_path(repo)), safe="")
    return url


def notify(text, url):
    """Notificación local del sistema; sirve para cualquier agente. Además imprime el link."""
    if sys.platform == "darwin":
        script = f'display notification {json.dumps(url)} with title {json.dumps(text)}'
        subprocess.run(["osascript", "-e", script], capture_output=True)
    elif shutil.which("notify-send"):
        subprocess.run(["notify-send", text, url], capture_output=True)
    print(url)


# --- Comandos ------------------------------------------------------------------------

def main():
    p = argparse.ArgumentParser(prog="inbox.py", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    sp = sub.add_parser("init"); sp.add_argument("repo"); sp.add_argument("--name")
    sp = sub.add_parser("add"); sp.add_argument("repo")
    sp.add_argument("--type", required=True, type=lambda t: LEGACY_TYPES.get(t, t), choices=TYPES + ["Approval"]); sp.add_argument("--title", required=True)
    sp.add_argument("--context", default=""); sp.add_argument("--option", action="append", default=[])
    sp.add_argument("--recommend", default=""); sp.add_argument("--link", action="append", default=[])
    sp.add_argument("--task", default=""); sp.add_argument("--needs", action="append", default=[])
    sp = sub.add_parser("needs"); sp.add_argument("repo"); sp.add_argument("id"); sp.add_argument("on", nargs="*")
    sp = sub.add_parser("news"); sp.add_argument("repo")
    sp = sub.add_parser("wait"); sp.add_argument("repo"); sp.add_argument("--timeout", type=int, default=3600)
    sp.add_argument("--peek", action="store_true", help="salir cuando haya novedades sin marcarlas como leídas")
    sp = sub.add_parser("notify"); sp.add_argument("repo"); sp.add_argument("text")
    sp = sub.add_parser("reply"); sp.add_argument("repo"); sp.add_argument("id"); sp.add_argument("text"); sp.add_argument("--reopen", action="store_true")
    sp = sub.add_parser("resolve"); sp.add_argument("repo"); sp.add_argument("id"); sp.add_argument("--reply")
    sp = sub.add_parser("status"); sp.add_argument("repo"); sp.add_argument("text")
    sp = sub.add_parser("log"); sp.add_argument("repo"); sp.add_argument("text"); sp.add_argument("--link", default="")
    sp = sub.add_parser("open"); sp.add_argument("repo", nargs="?")
    sp = sub.add_parser("url"); sp.add_argument("repo", nargs="?")
    sub.add_parser("stop"); sub.add_parser("serve")
    a = p.parse_args()

    if a.cmd == "init":
        root = repo_path(a.repo)
        f = inbox_file(root)
        if not f.exists():
            write_json(f, empty(a.name or root.name))
        reg = read_json(REGISTRY, {})
        reg[str(root)] = {"name": a.name or reg.get(str(root), {}).get("name") or root.name}
        write_json(REGISTRY, reg)
        print(page_url(root))
    elif a.cmd == "add":
        with locked(a.repo) as data:
            kind, options = a.type, a.option
            if kind == "Approval":
                kind, options = "Decision", options or list(APPROVAL)
            validate_new(kind, options, a.recommend)
            iid = f'Q{data["next_q"]}'
            needs = parse_ids(a.needs)
            check_needs(data, iid, needs)
            data["next_q"] += 1
            data["items"].append({"id": iid, "type": kind, "title": a.title, "context": a.context,
                                  "options": options, "recommend": a.recommend, "links": a.link, "task": a.task,
                                  "needs": needs, "created": now(), "state": "pending", "answer": None, "seen": False, "reply": None})
            new = data["items"][-1]
        record(a.repo, new, "agent", "add", None, a.context or None)
        start()
        print(iid)
    elif a.cmd == "needs":
        with locked(a.repo) as data:
            item = next((i for i in data["items"] if i["id"] == a.id.upper()), None)
            if not item:
                raise SystemExit(f"{a.id} not found.")
            needs = parse_ids(a.on)
            check_needs(data, item["id"], needs)
            item["needs"] = needs
    elif a.cmd == "news":
        print_news(*take_news(a.repo))
    elif a.cmd == "wait":
        f, end = inbox_file(a.repo), time.monotonic() + a.timeout
        while time.monotonic() < end:
            if any(collect_news(read_json(f, empty("")))):
                break
            time.sleep(2)
        if a.peek:
            items, notes, stop = collect_news(read_json(f, empty("")))
            print("NEWS" if (items or notes or stop) else "NOTHING NEW")
        else:
            print_news(*take_news(a.repo))
    elif a.cmd == "notify":
        notify(a.text, page_url(a.repo))
    elif a.cmd in ("reply", "resolve"):
        decided = None
        with locked(a.repo) as data:
            x = find(data, a.id)
            if not x:
                raise SystemExit(f"{a.id} not found.")
            text = a.text if a.cmd == "reply" else a.reply
            if text:
                x["reply"] = text
            if a.cmd == "reply" and a.reopen and "state" in x:
                if x["answer"]:
                    x.setdefault("history", []).append({"answer": x["answer"], "reply": text})
                x.update(state="pending", answer=None, seen=False, reply=None)
            if a.cmd == "resolve" and "state" in x:
                x.update(state="resolved", resolved_at=now(), seen=True)
                if x["type"] == "Decision":
                    decided = dict(x)
            item = {"id": x["id"], "type": x.get("type", "Note"), "title": x.get("title")}
        action = "resolve" if a.cmd == "resolve" else ("reopen" if a.reopen else "reply")
        record(a.repo, item, "agent", action, None, text)
        if decided:
            did = record_decision(a.repo, decided, text)
            if did:
                print(f"decision #{did} recorded in agentlog")
    elif a.cmd == "status":
        with locked(a.repo) as data:
            data.update(status=a.text, status_at=now(), agent_seen_at=now())
    elif a.cmd == "log":
        with locked(a.repo) as data:
            data["log"] = [{"at": now(), "text": a.text, "link": a.link}] + data["log"][:LOG_KEEP - 1]
    elif a.cmd == "open":
        url = page_url(a.repo)
        webbrowser.open(url)
        print(url)
    elif a.cmd == "url":
        print(page_url(a.repo))
    elif a.cmd == "stop":
        print("Stopped." if call("shutdown", {}) is not None else "Was not running.")
    elif a.cmd == "serve":
        serve()


if __name__ == "__main__":
    main()
