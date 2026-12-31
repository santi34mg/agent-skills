#!/usr/bin/env python3
"""agentlog: guarda en SQLite todos los mensajes y acciones de los agentes (Claude Code y Codex)
y un registro explícito de decisiones, consultable por agentes futuros.

Claude Code: hook (lee el evento JSON por stdin)   agentlog.py hook
Codex: se sincroniza solo antes de cada consulta    agentlog.py sync (a mano o desde el runner)
CLI:                                                agentlog.py --help
"""
import argparse
import glob
import re
import shutil
import json
import os
import sqlite3
import sys
import time
from datetime import datetime, timezone

DB_PATH = os.environ.get("AGENTLOG_DB", os.path.expanduser("~/.claude/agentlog/agentlog.db"))
ERR_LOG = os.path.expanduser("~/.claude/agentlog/errors.log")
CODEX_SESSIONS = os.path.expanduser(os.path.join(os.environ.get("CODEX_HOME", "~/.codex"), "sessions"))
MAX_CONTENT = 20_000  # caracteres por bloque; el resto se recorta

SCHEMA = """
PRAGMA journal_mode=WAL;
CREATE TABLE IF NOT EXISTS sessions (
  session_id TEXT PRIMARY KEY, cwd TEXT, git_branch TEXT,
  first_ts TEXT, last_ts TEXT, title TEXT);
CREATE TABLE IF NOT EXISTS ingest_state (path TEXT PRIMARY KEY, offset INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS events (
  id INTEGER PRIMARY KEY, uid TEXT UNIQUE, session_id TEXT, agent_id TEXT,
  parent_uuid TEXT, ts TEXT, cwd TEXT, git_branch TEXT, is_sidechain INTEGER,
  role TEXT, kind TEXT, tool_name TEXT, tool_use_id TEXT, is_error INTEGER,
  content TEXT, size INTEGER);
CREATE INDEX IF NOT EXISTS events_session ON events(session_id, ts);
CREATE INDEX IF NOT EXISTS events_cwd ON events(cwd, ts);
CREATE VIRTUAL TABLE IF NOT EXISTS events_fts USING fts5(
  content, tool_name, content='events', content_rowid='id');
CREATE TRIGGER IF NOT EXISTS events_ai AFTER INSERT ON events BEGIN
  INSERT INTO events_fts(rowid, content, tool_name) VALUES (new.id, new.content, new.tool_name);
END;
CREATE TABLE IF NOT EXISTS inbox_events (
  id INTEGER PRIMARY KEY, ts TEXT, project TEXT, item_id TEXT, item_type TEXT, title TEXT,
  actor TEXT, action TEXT, choice TEXT, text TEXT);
CREATE INDEX IF NOT EXISTS inbox_project ON inbox_events(project, ts);
CREATE VIRTUAL TABLE IF NOT EXISTS inbox_fts USING fts5(
  title, choice, text, content='inbox_events', content_rowid='id');
CREATE TRIGGER IF NOT EXISTS inbox_ai AFTER INSERT ON inbox_events BEGIN
  INSERT INTO inbox_fts(rowid, title, choice, text) VALUES (new.id, new.title, new.choice, new.text);
END;
CREATE TABLE IF NOT EXISTS decisions (
  id INTEGER PRIMARY KEY, ts TEXT, session_id TEXT, project TEXT,
  title TEXT NOT NULL, decision TEXT NOT NULL, rationale TEXT, alternatives TEXT,
  tags TEXT, status TEXT DEFAULT 'active', superseded_by INTEGER);
CREATE INDEX IF NOT EXISTS decisions_project ON decisions(project, ts);
CREATE VIRTUAL TABLE IF NOT EXISTS decisions_fts USING fts5(
  title, decision, rationale, alternatives, tags, content='decisions', content_rowid='id');
CREATE TRIGGER IF NOT EXISTS decisions_ai AFTER INSERT ON decisions BEGIN
  INSERT INTO decisions_fts(rowid, title, decision, rationale, alternatives, tags)
  VALUES (new.id, new.title, new.decision, new.rationale, new.alternatives, new.tags);
END;
"""


def connect(readonly=False):
    if readonly:
        con = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True, timeout=10)
    else:
        os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
        new = not os.path.exists(DB_PATH)
        con = sqlite3.connect(DB_PATH, timeout=10)
        if new:
            os.chmod(DB_PATH, 0o600)
        con.executescript(SCHEMA)
        cols = {r[1] for r in con.execute("PRAGMA table_info(sessions)")}
        if "source" not in cols:  # de qué agente viene la sesión: claude | codex
            con.execute("ALTER TABLE sessions ADD COLUMN source TEXT")
    con.row_factory = sqlite3.Row
    return con


def clip(s):
    if s is None:
        return None, 0
    if not isinstance(s, str):
        s = json.dumps(s, ensure_ascii=False)
    n = len(s)
    if n > MAX_CONTENT:
        s = s[:MAX_CONTENT] + f"\n…[recortado, {n} caracteres en total]"
    return s, n


def tool_result_text(c):
    if isinstance(c, list):
        parts = []
        for b in c:
            if isinstance(b, dict):
                parts.append(b.get("text") if b.get("type") == "text" else f"[{b.get('type')}]")
        return "\n".join(p for p in parts if p)
    return c


def rows_from_line(d):
    """Convierte una línea del transcript en filas de events."""
    t = d.get("type")
    if t not in ("user", "assistant"):
        return []
    msg = d.get("message") or {}
    content = msg.get("content")
    base = dict(
        session_id=d.get("sessionId"), agent_id=d.get("agentId"), parent_uuid=d.get("parentUuid"),
        ts=d.get("timestamp"), cwd=d.get("cwd"), git_branch=d.get("gitBranch"),
        is_sidechain=1 if d.get("isSidechain") else 0, role=t)
    uuid = d.get("uuid") or f"{d.get('sessionId')}:{d.get('timestamp')}"
    out = []
    if isinstance(content, str):
        kind = "meta" if d.get("isMeta") else ("prompt" if t == "user" else "text")
        out.append(dict(base, uid=uuid, kind=kind, content=content))
        return out
    for i, b in enumerate(content or []):
        if not isinstance(b, dict):
            continue
        bt = b.get("type")
        row = dict(base, uid=f"{uuid}:{i}")
        if bt == "text":
            row.update(kind="prompt" if t == "user" and not d.get("isMeta") else ("meta" if t == "user" else "text"),
                       content=b.get("text"))
        elif bt == "tool_use":
            row.update(kind="tool_use", tool_name=b.get("name"), tool_use_id=b.get("id"),
                       content=json.dumps(b.get("input"), ensure_ascii=False))
        elif bt == "tool_result":
            row.update(kind="tool_result", tool_use_id=b.get("tool_use_id"),
                       is_error=1 if b.get("is_error") else 0, content=tool_result_text(b.get("content")))
        elif bt == "thinking" and b.get("thinking"):
            row.update(kind="thinking", content=b.get("thinking"))
        else:
            continue
        out.append(row)
    return out


COLS = ["uid", "session_id", "agent_id", "parent_uuid", "ts", "cwd", "git_branch", "is_sidechain",
        "role", "kind", "tool_name", "tool_use_id", "is_error", "content", "size"]


def ingest(con, path):
    """Ingiere incrementalmente un transcript .jsonl desde el último offset guardado."""
    if not path or not os.path.exists(path):
        return 0
    r = con.execute("SELECT offset FROM ingest_state WHERE path=?", (path,)).fetchone()
    offset = r["offset"] if r else 0
    size = os.path.getsize(path)
    if size < offset:  # el archivo fue reescrito
        offset = 0
    n = 0
    tool_names = {}
    with open(path, "rb") as f:
        f.seek(offset)
        while True:
            line = f.readline()
            if not line or not line.endswith(b"\n"):
                break  # línea incompleta: se lee la próxima vez
            offset += len(line)
            try:
                d = json.loads(line)
            except ValueError:
                continue
            if d.get("type") == "ai-title" and d.get("sessionId"):
                con.execute("UPDATE sessions SET title=? WHERE session_id=?",
                            (d.get("aiTitle") or d.get("title"), d["sessionId"]))
            for row in rows_from_line(d):
                if row.get("kind") == "tool_use":
                    tool_names[row["tool_use_id"]] = row["tool_name"]
                elif row.get("kind") == "tool_result" and not row.get("tool_name"):
                    row["tool_name"] = tool_names.get(row["tool_use_id"]) or lookup_tool(con, row["tool_use_id"])
                row["content"], row["size"] = clip(row.get("content"))
                cur = con.execute(
                    f"INSERT OR IGNORE INTO events ({','.join(COLS)}) VALUES ({','.join('?' * len(COLS))})",
                    [row.get(c) for c in COLS])
                n += cur.rowcount
                sid = row.get("session_id")
                if sid and not row.get("agent_id"):
                    con.execute(
                        """INSERT INTO sessions(session_id, cwd, git_branch, first_ts, last_ts) VALUES (?,?,?,?,?)
                           ON CONFLICT(session_id) DO UPDATE SET last_ts=excluded.last_ts,
                           git_branch=COALESCE(excluded.git_branch, git_branch)""",
                        (sid, row.get("cwd"), row.get("git_branch"), row.get("ts"), row.get("ts")))
    con.execute("INSERT INTO ingest_state(path, offset) VALUES (?,?) ON CONFLICT(path) DO UPDATE SET offset=excluded.offset",
                (path, offset))
    con.commit()
    return n


# --- Codex ---------------------------------------------------------------------------
# Sesiones en ~/.codex/sessions/AAAA/MM/DD/rollout-<fecha>-<uuid>.jsonl, una línea por registro:
# {"timestamp", "ordinal", "type", "payload"}. Se guardan en las mismas tablas, con source='codex'.

def codex_text(content):
    if isinstance(content, str):
        return content
    return "\n".join(b.get("text", "") for b in content or [] if isinstance(b, dict) and b.get("text"))


def codex_rows(d, sid, cwd):
    """Convierte un registro de Codex en filas de events (puede no dar ninguna)."""
    p = d.get("payload") or {}
    if d.get("type") != "response_item":
        return []
    base = dict(session_id=sid, ts=d.get("timestamp"), cwd=cwd, is_sidechain=0,
                uid=f"codex:{sid}:{d.get('ordinal')}")
    t = p.get("type")
    if t == "message":
        role = p.get("role")
        if role == "developer":  # instrucciones del sistema: no aportan al historial
            return []
        text = codex_text(p.get("content"))
        if role == "user":
            # Codex inyecta contexto (<environment_context>, AGENTS.md…) como mensajes de usuario
            kind = "meta" if text.lstrip().startswith("<") or text.startswith("# AGENTS.md") else "prompt"
            return [dict(base, role="user", kind=kind, content=text)]
        return [dict(base, role="assistant", kind="text", content=text)]
    if t in ("function_call", "custom_tool_call", "local_shell_call"):
        return [dict(base, role="assistant", kind="tool_use", tool_name=p.get("name") or t,
                     tool_use_id=p.get("call_id"), content=p.get("arguments") or p.get("input") or p.get("action"))]
    if t in ("function_call_output", "custom_tool_call_output", "local_shell_call_output"):
        out = p.get("output")
        return [dict(base, role="user", kind="tool_result", tool_use_id=p.get("call_id"),
                     content=codex_text(out) if isinstance(out, list) else out)]
    if t == "reasoning":
        text = "\n".join(x.get("text", "") for x in p.get("summary") or [] if isinstance(x, dict))
        return [dict(base, role="assistant", kind="thinking", content=text)] if text else []
    return []


def ingest_codex(con, path):
    """Como ingest(), para un rollout de Codex. Incremental por offset."""
    m = re.search(r"([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})\.jsonl$", path)
    if not m or not os.path.exists(path):
        return 0
    sid = m.group(1)
    r = con.execute("SELECT offset FROM ingest_state WHERE path=?", (path,)).fetchone()
    offset = r["offset"] if r else 0
    if os.path.getsize(path) < offset:
        offset = 0
    if offset == os.path.getsize(path):
        return 0
    s = con.execute("SELECT cwd FROM sessions WHERE session_id=?", (sid,)).fetchone()
    cwd, n, tool_names, first_ts, last_ts = (s["cwd"] if s else None), 0, {}, None, None
    with open(path, "rb") as f:
        f.seek(offset)
        while True:
            line = f.readline()
            if not line or not line.endswith(b"\n"):
                break
            offset += len(line)
            try:
                d = json.loads(line)
            except ValueError:
                continue
            p = d.get("payload") if isinstance(d.get("payload"), dict) else {}
            if d.get("type") in ("session_meta", "turn_context") and p.get("cwd"):
                cwd = p["cwd"]
            for row in codex_rows(d, sid, cwd):
                if row["kind"] == "tool_use":
                    tool_names[row["tool_use_id"]] = row["tool_name"]
                elif row["kind"] == "tool_result":
                    row["tool_name"] = tool_names.get(row["tool_use_id"]) or lookup_tool(con, row["tool_use_id"])
                row["content"], row["size"] = clip(row.get("content"))
                cur = con.execute(
                    f"INSERT OR IGNORE INTO events ({','.join(COLS)}) VALUES ({','.join('?' * len(COLS))})",
                    [row.get(c) for c in COLS])
                n += cur.rowcount
                first_ts, last_ts = first_ts or row["ts"], row["ts"]
    if last_ts:
        con.execute("""INSERT INTO sessions(session_id, cwd, first_ts, last_ts, source) VALUES (?,?,?,?, 'codex')
                       ON CONFLICT(session_id) DO UPDATE SET last_ts=excluded.last_ts, cwd=COALESCE(excluded.cwd, cwd)""",
                    (sid, cwd, first_ts, last_ts))
        title = con.execute("SELECT content FROM events WHERE session_id=? AND kind='prompt' ORDER BY ts, id LIMIT 1",
                            (sid,)).fetchone()
        if title:
            con.execute("UPDATE sessions SET title=COALESCE(title, ?) WHERE session_id=?",
                        (title["content"].strip().splitlines()[0][:80], sid))
    con.execute("INSERT INTO ingest_state(path, offset) VALUES (?,?) ON CONFLICT(path) DO UPDATE SET offset=excluded.offset",
                (path, offset))
    con.commit()
    return n


def sync_codex(con):
    """Ingiere lo nuevo de todas las sesiones de Codex. Barato: saltea los archivos sin cambios."""
    known = {r["path"]: r["offset"] for r in con.execute("SELECT path, offset FROM ingest_state")}
    paths = glob.glob(os.path.join(CODEX_SESSIONS, "**", "*.jsonl"), recursive=True)
    return sum(ingest_codex(con, p) for p in sorted(paths, key=os.path.getmtime)
               if known.get(p) != os.path.getsize(p)), len(paths)


def cmd_sync(_args):
    con = connect()
    n, files = sync_codex(con)
    print(f"codex: {files} sesiones, {n} eventos nuevos")


def lookup_tool(con, tool_use_id):
    r = con.execute("SELECT tool_name FROM events WHERE tool_use_id=? AND kind='tool_use'", (tool_use_id,)).fetchone()
    return r["tool_name"] if r else None


def log_error(e):
    os.makedirs(os.path.dirname(ERR_LOG), exist_ok=True)
    with open(ERR_LOG, "a") as f:
        f.write(f"{datetime.now().isoformat()} {type(e).__name__}: {e}\n")


# Al final de un turno, Claude Code escribe la respuesta en el transcript justo después de correr el hook:
# para estos eventos se relee en segundo plano unos segundos más tarde.
LATE_EVENTS = {"Stop", "SubagentStop", "SessionEnd", "PreCompact"}


def log_inbox(project, item_id, item_type, title, actor, action, choice=None, text=None):
    """Registra una interacción con el inbox de autoloop (actor: user | agent). Lo llama inbox.py."""
    con = connect()
    con.execute("INSERT INTO inbox_events(ts, project, item_id, item_type, title, actor, action, choice, text) "
                "VALUES (?,?,?,?,?,?,?,?,?)",
                (datetime.now(timezone.utc).isoformat(timespec="seconds"), project, item_id, item_type, title,
                 actor, action, choice, text))
    con.commit()
    con.close()


def record_decision(project, title, decision, rationale=None, alternatives=None, tags=None, session=None):
    con = connect()
    cur = con.execute(
        "INSERT INTO decisions(ts, session_id, project, title, decision, rationale, alternatives, tags) VALUES (?,?,?,?,?,?,?,?)",
        (datetime.now(timezone.utc).isoformat(timespec="seconds"), session, project, title, decision,
         rationale, alternatives, tags))
    con.commit()
    con.close()
    return cur.lastrowid


def cmd_inbox(args):
    con = connect(readonly=True)
    where, params = project_filter(args, "i.project")
    if args.query:
        sql = f"""SELECT i.* FROM inbox_fts JOIN inbox_events i ON i.id=inbox_fts.rowid
                  WHERE inbox_fts MATCH ? {where} ORDER BY i.ts DESC LIMIT ?"""
        params = [fts_query(args.query)] + params
    else:
        sql = f"SELECT i.* FROM inbox_events i WHERE 1=1 {where} ORDER BY i.ts DESC LIMIT ?"
    rows = con.execute(sql, params + [args.limit]).fetchall()
    if args.format == "json":
        return print_rows(rows, "json")
    for r in rows:
        who = "usuario" if r["actor"] == "user" else "agente"
        line = f"{r['ts'][:16]} · {r['project']} · {r['item_id']} ({r['item_type'] or '-'}) {r['title'] or ''}"
        print(line + f"\n  {who} {r['action']}" + (f": {r['choice']}" if r["choice"] else ""))
        if r["text"]:
            print("  " + r["text"].replace("\n", "\n  "))
        print()


HOOK_EVENTS = ["UserPromptSubmit", "Stop", "SubagentStop", "PreCompact", "SessionEnd"]
HOOK_COMMAND = 'python3 "$HOME/.claude/agentlog/agentlog.py" hook'


def cmd_init(args):
    """Crea la base (si falta) y agrega los hooks de Claude Code a settings.json sin duplicarlos."""
    connect().close()
    print(f"base: {DB_PATH}")
    if args.no_hooks:
        return
    path = os.path.expanduser(args.settings)
    settings = {}
    if os.path.exists(path):
        with open(path) as f:
            settings = json.load(f)
    hooks = settings.setdefault("hooks", {})
    added = []
    for ev in HOOK_EVENTS:
        groups = hooks.setdefault(ev, [])
        if any("agentlog.py" in h.get("command", "") and " hook" in h.get("command", "")
               for g in groups for h in g.get("hooks", [])):
            continue
        groups.append({"hooks": [{"type": "command", "command": HOOK_COMMAND, "timeout": 30}]})
        added.append(ev)
    if added:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        if os.path.exists(path):
            shutil.copy2(path, path + ".bak")
        with open(path, "w") as f:
            json.dump(settings, f, indent=2, ensure_ascii=False)
            f.write("\n")
        print(f"hooks agregados en {path}: {', '.join(added)}")
    else:
        print(f"hooks ya instalados en {path}")


def cmd_hook(_args):
    try:
        ev = json.load(sys.stdin)
        paths = [ev.get(k) for k in ("transcript_path", "agent_transcript_path") if ev.get(k)]
        con = connect()
        for p in paths:
            ingest(con, p)
        con.close()
        if paths and ev.get("hook_event_name") in LATE_EVENTS:
            import subprocess
            subprocess.Popen([sys.executable, os.path.abspath(__file__), "ingest-later", *paths],
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                             start_new_session=True)
    except Exception as e:  # un hook nunca debe romper la sesión
        log_error(e)
    return 0


def cmd_ingest_later(args):
    try:
        for delay in (2, 8):
            time.sleep(delay)
            con = connect()
            for p in args.paths:
                ingest(con, p)
            con.close()
    except Exception as e:
        log_error(e)
    return 0


def cmd_backfill(args):
    con = connect()
    paths = sorted(glob.glob(os.path.expanduser("~/.claude/projects/**/*.jsonl"), recursive=True),
                   key=os.path.getmtime)
    total = 0
    for p in paths:
        total += ingest(con, p)
    print(f"claude: {len(paths)} transcripts, {total} eventos nuevos")
    n, files = sync_codex(con)
    print(f"codex: {files} sesiones, {n} eventos nuevos")


def project_filter(args, col):
    if getattr(args, "project", None):
        return f" AND {col} LIKE ?", [os.path.abspath(os.path.expanduser(args.project)) + "%"]
    return "", []


def fts_query(q):
    # Cada palabra como término entre comillas: evita errores de sintaxis FTS con guiones, puntos, etc.
    return " ".join('"' + w.replace('"', '""') + '"' for w in q.split())


def print_rows(rows, fmt):
    rows = [dict(r) for r in rows]
    if fmt == "json":
        print(json.dumps(rows, ensure_ascii=False, indent=1))
        return
    for r in rows:
        print(" · ".join(f"{k}={v}" for k, v in r.items() if k != "content" and v not in (None, "")))
        if r.get("content"):
            c = r["content"]
            print("   " + (c[:500] + "…" if len(c) > 500 else c).replace("\n", "\n   "))
        print()


def cmd_search(args):
    con = connect(readonly=True)
    where, params = project_filter(args, "e.cwd")
    if args.kind:
        where += " AND e.kind=?"
        params.append(args.kind)
    rows = con.execute(
        f"""SELECT e.ts, e.session_id, e.cwd, e.kind, e.tool_name,
                   snippet(events_fts, 0, '[', ']', '…', 30) AS content
            FROM events_fts JOIN events e ON e.id = events_fts.rowid
            WHERE events_fts MATCH ? {where} ORDER BY e.ts DESC LIMIT ?""",
        [fts_query(args.query)] + params + [args.limit]).fetchall()
    print_rows(rows, args.format)


def cmd_decide(args):
    con = connect()
    project = os.path.abspath(os.path.expanduser(args.project or os.getcwd()))
    ts = datetime.now(timezone.utc).isoformat(timespec="seconds")
    cur = con.execute(
        "INSERT INTO decisions(ts, session_id, project, title, decision, rationale, alternatives, tags) VALUES (?,?,?,?,?,?,?,?)",
        (ts, args.session or os.environ.get("AGENTLOG_SESSION") or os.environ.get("CLAUDE_SESSION_ID"), project, args.title, args.decision,
         args.why, args.alternatives, args.tags))
    if args.supersedes:
        con.execute("UPDATE decisions SET status='superseded', superseded_by=? WHERE id=?",
                    (cur.lastrowid, args.supersedes))
    con.commit()
    print(f"decisión #{cur.lastrowid} guardada")


def cmd_decisions(args):
    con = connect(readonly=True)
    where, params = project_filter(args, "d.project")
    if not args.all:
        where += " AND d.status='active'"
    if args.query:
        sql = f"""SELECT d.* FROM decisions_fts JOIN decisions d ON d.id=decisions_fts.rowid
                  WHERE decisions_fts MATCH ? {where} ORDER BY d.ts DESC LIMIT ?"""
        params = [fts_query(args.query)] + params
    else:
        sql = f"SELECT d.* FROM decisions d WHERE 1=1 {where} ORDER BY d.ts DESC LIMIT ?"
    rows = con.execute(sql, params + [args.limit]).fetchall()
    if args.format == "json":
        print_rows(rows, "json")
        return
    for r in rows:
        print(f"#{r['id']} [{r['status']}] {r['ts'][:10]} · {r['project']}")
        print(f"  {r['title']}\n  Decisión: {r['decision']}")
        for k, label in (("rationale", "Por qué"), ("alternatives", "Alternativas"), ("tags", "Tags")):
            if r[k]:
                print(f"  {label}: {r[k]}")
        if r["superseded_by"]:
            print(f"  Reemplazada por #{r['superseded_by']}")
        print()


def cmd_sessions(args):
    con = connect(readonly=True)
    where, params = project_filter(args, "cwd")
    rows = con.execute(
        f"""SELECT session_id, COALESCE(source, 'claude') AS source, last_ts, cwd, git_branch, title,
                   (SELECT COUNT(*) FROM events e WHERE e.session_id=s.session_id) AS events
            FROM sessions s WHERE 1=1 {where} ORDER BY last_ts DESC LIMIT ?""",
        params + [args.limit]).fetchall()
    print_rows(rows, args.format)


def cmd_show(args):
    con = connect(readonly=True)
    kinds = args.kinds.split(",")
    rows = con.execute(
        f"""SELECT ts, role, kind, tool_name, content FROM events
            WHERE session_id LIKE ? AND kind IN ({','.join('?' * len(kinds))}) ORDER BY ts, id LIMIT ?""",
        [args.session + "%"] + kinds + [args.limit]).fetchall()
    print_rows(rows, args.format)


def cmd_sql(args):
    con = connect(readonly=True)
    print_rows(con.execute(args.query).fetchall(), args.format)


def main():
    p = argparse.ArgumentParser(prog="agentlog", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)

    def common(sp, project=True):
        sp.add_argument("--limit", type=int, default=20)
        sp.add_argument("--format", choices=["text", "json"], default="text")
        if project:
            sp.add_argument("--project", help="filtrar por directorio (prefijo)")

    sp = sub.add_parser("init", help="crear la base e instalar los hooks de Claude Code")
    sp.add_argument("--settings", default="~/.claude/settings.json")
    sp.add_argument("--no-hooks", action="store_true", help="solo crear la base")
    sp.set_defaults(fn=cmd_init)
    sub.add_parser("hook", help="uso interno: hook de Claude Code").set_defaults(fn=cmd_hook)
    sp = sub.add_parser("ingest-later", help="uso interno: relectura diferida")
    sp.add_argument("paths", nargs="+")
    sp.set_defaults(fn=cmd_ingest_later)
    sub.add_parser("backfill", help="ingerir todos los transcripts existentes (Claude Code y Codex)").set_defaults(fn=cmd_backfill)
    sub.add_parser("sync", help="ingerir lo nuevo de las sesiones de Codex").set_defaults(fn=cmd_sync)

    sp = sub.add_parser("search", help="búsqueda full-text en mensajes y acciones")
    sp.add_argument("query")
    sp.add_argument("--kind", choices=["prompt", "text", "tool_use", "tool_result", "thinking", "meta"])
    common(sp); sp.set_defaults(fn=cmd_search)

    sp = sub.add_parser("decide", help="registrar una decisión")
    sp.add_argument("--title", required=True)
    sp.add_argument("--decision", required=True)
    sp.add_argument("--why", help="motivo")
    sp.add_argument("--alternatives", help="alternativas descartadas")
    sp.add_argument("--tags", help="tags separados por coma")
    sp.add_argument("--project", help="default: directorio actual")
    sp.add_argument("--session")
    sp.add_argument("--supersedes", type=int, help="id de la decisión que reemplaza")
    sp.set_defaults(fn=cmd_decide)

    sp = sub.add_parser("decisions", help="listar o buscar decisiones")
    sp.add_argument("query", nargs="?")
    sp.add_argument("--all", action="store_true", help="incluir reemplazadas")
    common(sp); sp.set_defaults(fn=cmd_decisions)

    sp = sub.add_parser("inbox", help="interacciones con el inbox de autoloop (respuestas, notas, filas)")
    sp.add_argument("query", nargs="?")
    common(sp); sp.set_defaults(fn=cmd_inbox)

    sp = sub.add_parser("sessions", help="listar sesiones")
    common(sp); sp.set_defaults(fn=cmd_sessions)

    sp = sub.add_parser("show", help="ver una sesión")
    sp.add_argument("session", help="id o prefijo")
    sp.add_argument("--kinds", default="prompt,text,tool_use")
    common(sp, project=False); sp.set_defaults(fn=cmd_show)
    sp.set_defaults(limit=500)

    sp = sub.add_parser("sql", help="consulta SQL de solo lectura")
    sp.add_argument("query")
    common(sp, project=False); sp.set_defaults(fn=cmd_sql)

    args = p.parse_args()
    if args.fn in (cmd_search, cmd_decisions, cmd_inbox, cmd_sessions, cmd_show, cmd_sql):
        try:  # Codex no tiene un hook instalado: antes de consultar, traer lo nuevo
            con = connect()
            sync_codex(con)
            con.close()
        except Exception as e:
            log_error(e)
    sys.exit(args.fn(args) or 0)


if __name__ == "__main__":
    main()
