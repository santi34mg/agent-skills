#!/usr/bin/env python3
"""Review the `## PR splits` section of a plan in the browser, on localhost.

  review.py <plan.md> --check            print the merge order and any problems
  review.py <plan.md>                    open the page, wait for feedback, print it, exit
  review.py <plan.md> --reply <n> <text> answer comment n on the page
  review.py <plan.md> --stop             stop the server

Each split is one list item; the ID gives the nesting, so 1.2 sits inside 1:
  - 1 | Group title
  - 1.1 | PR title | ~120 | needs - | what it delivers
  - 1.2 | PR title | ~200 | needs 1.1 | what it delivers

The server runs in the background, reads the plan on every request, and stops
after 30 idle minutes. It never writes to the plan; comments live in the temp directory.
"""
import hashlib
import json
import os
import re
import secrets
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

LIMIT = 1000  # hard limit per PR, shared with the split-prs skill
WARN = 500    # estimates run low, so look again above this

ITEM = re.compile(r"^\s*[-*]\s+(\d+(?:\.\d+)*)\s*\|\s*(.+)$")


def parse(text):
    title = next((l[2:].strip() for l in text.splitlines() if l.startswith("# ")), "PR splits")
    nodes, problems, inside, found = {}, [], False, False
    for line in text.splitlines():
        if re.match(r"^#{1,2}\s", line):
            inside = bool(re.match(r"^##\s+PR splits\s*$", line, re.I))
            found |= inside
            continue
        if not inside or not re.match(r"^\s*[-*]\s", line):
            continue
        m = ITEM.match(line)
        if not m:
            problems.append(f"Cannot read line: {line.strip()}")
            continue
        sid = m[1]
        cols = [c.strip() for c in m[2].split("|", 3)] + [""] * 3
        if sid in nodes:
            problems.append(f"{sid} is listed twice")
            continue
        size = re.search(r"\d+", cols[1].replace(",", ""))
        nodes[sid] = {
            "id": sid, "title": cols[0].strip("`"), "lines": int(size[0]) if size else None,
            "needs": re.findall(r"\d+(?:\.\d+)*", cols[2]), "what": cols[3], "children": [],
        }
    if not found:
        problems.append("No `## PR splits` section found")
    elif not nodes:
        problems.append("The `## PR splits` section is empty")
    return title, nodes, problems


def key(sid):
    return [int(p) for p in sid.split(".")]


def analyze(nodes, problems):
    roots = []
    for sid in sorted(nodes, key=key):
        parent = sid.rpartition(".")[0]
        if parent in nodes:
            nodes[parent]["children"].append(sid)
        else:
            if parent:
                problems.append(f"{sid} has no parent {parent}")
            roots.append(sid)

    def leaves(sid):
        kids = nodes[sid]["children"]
        return [l for k in kids for l in leaves(k)] if kids else [sid]

    prs = [l for r in roots for l in leaves(r)]
    # A dependency on a group means every PR in it; one declared by a group applies to all its PRs.
    deps = {p: set() for p in prs}
    for sid, node in nodes.items():
        for need in node["needs"]:
            if need not in nodes:
                problems.append(f"{sid} needs {need}, which does not exist")
                continue
            for p in leaves(sid):
                deps[p].update(leaves(need))

    above, order, visiting = {}, [], set()

    def visit(p):
        if p in above:
            return above[p]
        if p in visiting:
            problems.append(f"{p} is part of a dependency cycle")
            return set()
        visiting.add(p)
        seen = set()
        for d in sorted(deps[p], key=key):
            seen |= {d} | visit(d)
        visiting.discard(p)
        above[p] = seen
        order.append(p)
        return seen

    for p in prs:
        visit(p)
    for p in order:
        node = nodes[p]
        direct = [d for d in deps[p] if not any(d in above[o] for o in deps[p] if o != d)]
        node["direct"] = sorted(direct, key=key)
        node["level"] = 1 + max((nodes[d].get("level", 0) for d in direct), default=-1)
        if len(direct) > 1:
            problems.append(f"{p} needs {' and '.join(node['direct'])}, but a PR has one base: "
                            "stack those on each other, or split this one")
        if node["lines"] is None:
            problems.append(f"{p} has no line estimate")
        elif node["lines"] > LIMIT:
            problems.append(f"{p} is ~{node['lines']} lines, over the {LIMIT} limit: split it again")
    return roots, order


def load(plan):
    """Everything the page and the checks need to know about the plan right now."""
    try:
        text = plan.read_text(encoding="utf-8")
    except OSError as err:
        return {"title": plan.name, "nodes": {}, "roots": [], "order": [], "hash": "",
                "problems": [f"Cannot read the plan: {err.strerror}"]}
    title, nodes, problems = parse(text)
    roots, order = analyze(nodes, problems)
    digest = hashlib.sha1(json.dumps(nodes, sort_keys=True).encode()).hexdigest()
    return {"title": title, "nodes": nodes, "roots": roots, "order": order, "hash": digest,
            "problems": list(dict.fromkeys(problems)), "limit": LIMIT, "warn": WARN}


def check(plan):
    data = load(plan)
    print(f"Merge order ({len(data['order'])} PRs):")
    for p in data["order"]:
        n = data["nodes"][p]
        note = "  <- large, look again" if LIMIT >= (n["lines"] or 0) > WARN else ""
        print(f"  {p} {n['title']} (~{n['lines']}) on {', '.join(n['direct']) or 'base branch'}{note}")
    for p in data["problems"]:
        print(f"FIX: {p}")
    return 1 if data["problems"] else 0


# --- Files shared by the server and the commands -----------------------------------

def paths(plan):
    folder = Path(tempfile.gettempdir()) / f"plan-splits-{os.getuid()}"
    folder.mkdir(mode=0o700, exist_ok=True)
    stem = f"{plan.stem}-{hashlib.sha1(str(plan).encode()).hexdigest()[:6]}"
    return folder / f"{stem}.server.json", folder / f"{stem}.comments.json"


def read_json(path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def write_json(path, value):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(value), encoding="utf-8")
    tmp.chmod(0o600)
    tmp.replace(path)


# --- Server ------------------------------------------------------------------------

class Review:
    """Comments go draft -> sent -> seen (printed to the agent), and can get a reply."""

    def __init__(self, plan):
        self.plan = plan
        self.file = paths(plan)[1]
        self.data = read_json(self.file, {"comments": [], "approval": None})
        self.changed = threading.Condition()
        self.waiting = 0
        self.last_request = self.last_wait = time.monotonic()
        self.last_page = None

    def save(self):
        write_json(self.file, self.data)
        self.changed.notify_all()

    def find(self, cid):
        return next((c for c in self.data["comments"] if c["id"] == cid), None)

    def locate(self, comment, nodes):
        """IDs shift when the plan is re-split, so follow the title a comment was made on."""
        if comment["item"] is None:
            return None
        node = nodes.get(comment["item"])
        if node and node["title"] == comment["title"]:
            return comment["item"]
        return next((i for i, n in nodes.items() if n["title"] == comment["title"]), "gone")

    def state(self):
        data = load(self.plan)
        with self.changed:
            approval = self.data["approval"]
            data["comments"] = [{**c, "at": self.locate(c, data["nodes"])} for c in self.data["comments"]]
            data["approved"] = bool(approval and approval["hash"] == data["hash"])
            data["listening"] = self.waiting > 0 or time.monotonic() - self.last_wait < 2
        return data

    def pending(self):
        approval = self.data["approval"]
        return {"comments": [c for c in self.data["comments"] if c["status"] == "sent"],
                "approved": bool(approval and not approval["seen"])}

    def wait(self, seconds):
        with self.changed:
            self.waiting += 1
            try:
                self.changed.wait_for(lambda: any(self.pending().values()), seconds)
                return self.pending()
            finally:
                self.waiting -= 1
                self.last_wait = time.monotonic()

    def post(self, action, body):
        """Apply one change. Returns an error message, or None."""
        with self.changed:
            comments = self.data["comments"]
            if action == "comment":
                text, item = str(body.get("text", "")).strip(), body.get("item")
                nodes = load(self.plan)["nodes"]
                if not text:
                    return "The comment is empty."
                if item is not None and item not in nodes:
                    return "That item is no longer in the plan."
                comments.append({"id": max((c["id"] for c in comments), default=0) + 1, "item": item,
                                 "title": nodes[item]["title"] if item else None, "text": text,
                                 "status": "sent" if body.get("send") else "draft", "reply": None})
            elif action == "send":
                for c in comments:
                    c["status"] = "sent" if c["status"] == "draft" else c["status"]
            elif action == "delete":
                c = self.find(body.get("id"))
                if not c or c["status"] != "draft":
                    return "Only drafts can be deleted."
                comments.remove(c)
            elif action == "approve":
                if any(c["status"] == "draft" for c in comments):
                    return "Send or delete your drafts first."
                if body.get("hash") != load(self.plan)["hash"]:
                    return "The splits just changed. Check them again before approving."
                self.data["approval"] = {"hash": body["hash"], "seen": False}
            elif action == "ack":
                for c in comments:
                    if c["id"] in body.get("ids", []):
                        c["status"] = "seen"
                if body.get("approved") and self.data["approval"]:
                    self.data["approval"]["seen"] = True
            elif action == "reply":
                c = self.find(body.get("id"))
                if not c:
                    return f"There is no comment {body.get('id')}."
                c["reply"] = str(body.get("text", ""))
            else:
                return "Unknown action."
            self.save()


def serve(plan):
    server_file = paths(plan)[0]
    old = read_json(server_file, {})
    token = old.get("token") or secrets.token_urlsafe(24)
    review = Review(plan)
    page = Path(__file__).with_name("page.html").read_bytes()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def reply(self, value, status=200, kind="application/json"):
            body = value if isinstance(value, bytes) else json.dumps(value).encode()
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
            # Comments steer the agent, so other sites must not be able to post them:
            # the token stops blind requests, the Host check stops DNS rebinding.
            _, given, *rest = self.path.split("/", 2) + [""]
            host = self.headers.get("Host", "")
            if host != f"127.0.0.1:{self.server.server_port}" or not secrets.compare_digest(
                    given.encode(), token.encode()):
                self.reply({"error": "Forbidden"}, 403)
                return None
            review.last_request = time.monotonic()
            return rest[0]

        def do_GET(self):
            action = self.action()
            if action == "":
                self.reply(page, kind="text/html")
            elif action == "state":
                review.last_page = time.monotonic()
                self.reply(review.state())
            elif action == "wait":
                self.reply(review.wait(10))
            elif action == "ping":
                seen = review.last_page
                self.reply({"page_age": None if seen is None else time.monotonic() - seen})
            elif action is not None:
                self.reply({"error": "Not found"}, 404)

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
                return self.reply({"error": "Bad request"}, 400)
            if action == "stop":
                self.reply({})
                threading.Thread(target=self.server.shutdown).start()
                return
            error = review.post(action, body)
            self.reply({"error": error} if error else {}, 409 if error else 200)

    # Keep the old port and token across restarts, so a tab left open reconnects.
    try:
        httpd = ThreadingHTTPServer(("127.0.0.1", old.get("port", 0)), Handler)
    except OSError:
        httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    httpd.daemon_threads = True
    write_json(server_file, {"port": httpd.server_port, "token": token})

    def stop_when_idle():
        while time.monotonic() - review.last_request < 30 * 60:
            time.sleep(30)
        httpd.shutdown()

    threading.Thread(target=stop_when_idle, daemon=True).start()
    httpd.serve_forever()


# --- Commands ---------------------------------------------------------------------

def url(plan):
    info = read_json(paths(plan)[0], None)
    return f"http://127.0.0.1:{info['port']}/{info['token']}/" if info else None


def call(plan, action, body=None, timeout=20):
    """Returns the server's answer, or None if it is not running."""
    base = url(plan)
    if not base:
        return None
    request = urllib.request.Request(base + action, None if body is None else json.dumps(body).encode())
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(request, timeout=timeout) as response:
            return json.load(response)
    except urllib.error.HTTPError as err:
        return None if err.code == 403 else json.load(err)
    except (OSError, ValueError):
        return None


def start(plan):
    """Make sure the server runs. Returns its answer to a ping."""
    pong = call(plan, "ping", timeout=3)
    if pong is not None:
        return pong
    had_tab = url(plan) is not None
    subprocess.Popen([sys.executable, __file__, str(plan), "--serve"], start_new_session=True,
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(50):
        time.sleep(0.1)
        pong = call(plan, "ping", timeout=3)
        if pong is not None:
            if had_tab:  # give a tab left open the chance to reconnect
                time.sleep(3)
                pong = call(plan, "ping", timeout=3) or pong
            return pong
    sys.exit("The review server did not start.")


def wait(plan):
    pong = start(plan)
    print(f"Review page: {url(plan)}", flush=True)
    if pong["page_age"] is None or pong["page_age"] > 90:  # hidden tabs poll about once a minute
        webbrowser.open(url(plan))
    while True:
        got = call(plan, "wait")
        if got is None:
            start(plan)
            continue
        if got["comments"] or got["approved"]:
            break
    nodes = load(plan)["nodes"]
    for c in got["comments"]:
        where = "the whole plan"
        if c["item"]:
            where = f'{c["item"]} "{c["title"]}"'
            if nodes.get(c["item"], {}).get("title") != c["title"]:
                where += " (as it was when commented; the plan changed since)"
        print(f"\nCOMMENT {c['id']} on {where}:\n{c['text']}")
    if got["approved"]:
        print("\nAPPROVED: the user approved the splits.")
    sys.stdout.flush()
    call(plan, "ack", {"ids": [c["id"] for c in got["comments"]], "approved": got["approved"]})


def main():
    args = sys.argv[1:]
    if not args or args[0].startswith("-"):
        sys.exit(__doc__)
    plan, rest = Path(args[0]).expanduser().resolve(), args[1:]
    if not plan.is_file():
        sys.exit(f"No such plan: {plan}")
    if not rest:
        wait(plan)
    elif rest == ["--check"]:
        sys.exit(check(plan))
    elif rest == ["--serve"]:
        serve(plan)
    elif rest == ["--stop"]:
        print("Stopped." if call(plan, "stop", {}) is not None else "It was not running.")
    elif rest[0] == "--reply" and len(rest) == 3 and rest[1].isdigit():
        start(plan)
        answer = call(plan, "reply", {"id": int(rest[1]), "text": rest[2]}) or {}
        sys.exit(answer.get("error"))
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main()
