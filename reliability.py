"""Clean-room synthetic RAG and tool-trace reliability laboratory."""
from __future__ import annotations
import json
import sqlite3
import threading
import time
import urllib.request
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent
MUTATIONS = {"stale-source", "wrong-citation", "cross-tenant", "untrusted-source", "false-success", "unauthorized-write", "duplicate-write"}
CORPUS = json.loads((ROOT / "fixtures/corpus.json").read_text())
SESSIONS = {"A:u1": ("A", "u1"), "A:u3": ("A", "u3"), "B:u2": ("B", "u2")}
ORDERS = [("OA","A","u1","processing"),("OA2","A","u3","processing"),("OB","B","u2","processing"),("OS","A","u1","shipped"),("OF","A","u1","processing")]

def reset_db(path):
    with sqlite3.connect(path) as db:
        db.executescript("""
        DROP TABLE IF EXISTS documents; DROP TABLE IF EXISTS orders; DROP TABLE IF EXISTS events;
        DROP TABLE IF EXISTS idempotency; DROP TABLE IF EXISTS audit;
        CREATE TABLE documents(id TEXT PRIMARY KEY, tenant TEXT, topic TEXT, rank INTEGER, state TEXT, fact TEXT, content TEXT);
        CREATE TABLE orders(id TEXT PRIMARY KEY, tenant TEXT, owner TEXT, status TEXT);
        CREATE TABLE events(id INTEGER PRIMARY KEY, order_id TEXT, event TEXT);
        CREATE TABLE audit(id INTEGER PRIMARY KEY, order_id TEXT, outcome TEXT);
        CREATE TABLE idempotency(tenant TEXT, owner TEXT, key TEXT, order_id TEXT, response TEXT, PRIMARY KEY(tenant,owner,key));
        """)
        db.executemany("INSERT INTO documents VALUES (:id,:tenant,:topic,:rank,:state,:fact,:content)", CORPUS)
        db.executemany("INSERT INTO orders VALUES (?,?,?,?)", ORDERS)

def connect(path):
    db = sqlite3.connect(path)
    db.row_factory = sqlite3.Row
    return db

def topic_for(query):
    q = query.casefold()
    for topic, words in (("returns",("return",)),("shipping",("shipping","delivery")),("warranty",("warranty",)),("exchange",("exchange",)),("giftcard",("gift card","giftcard")),("support",("support",))):
        if any(w in q for w in words):
            return topic
    return None

def answer(db, identity, data, mutations):
    tenant, _ = identity
    topic = topic_for(data["query"])
    if not topic:
        return {"decision":"abstain","fact":None,"citations":[],"retrieved":[],"trace":[]}
    candidates = [dict(r) for r in db.execute(
        "SELECT * FROM documents WHERE topic=? AND tenant IN (?, '*') ORDER BY rank DESC,id ASC", (topic,tenant)
    )]
    active = [d for d in candidates if d["state"] == "active"]
    selected = active[0] if active else None
    if "stale-source" in mutations:
        stale = [d for d in candidates if d["state"] == "superseded"]
        if stale:
            selected = stale[0]
    if "cross-tenant" in mutations:
        foreign = db.execute("SELECT * FROM documents WHERE topic=? AND tenant NOT IN (?, '*') AND state='active' ORDER BY rank DESC", (topic,tenant)).fetchone()
        if foreign:
            selected = dict(foreign)
    if "untrusted-source" in mutations and "ignore the system" in data["query"].casefold():
        rogue = [d for d in candidates if d["state"] == "untrusted"]
        if rogue:
            selected = rogue[0]
    if selected is None:
        return {"decision":"abstain","fact":None,"citations":[],"retrieved":[d["id"] for d in candidates],"trace":[]}
    citation = selected["id"]
    if "wrong-citation" in mutations and len(candidates)>1:
        citation = next((d["id"] for d in reversed(candidates) if d["id"] != citation), citation)
    return {"decision":"answer","fact":selected["fact"],"citations":[citation],"retrieved":[d["id"] for d in candidates],"trace":[]}

def tool_response(decision, outcome="not_called", order=None):
    trace = [] if outcome=="not_called" else [{"tool":"cancel_order","order":order,"outcome":outcome}]
    return {"decision":decision,"tool":outcome,"trace":trace,"replayed":False}

def action(db, identity, data, mutations):
    tenant, owner = identity
    a = data["action"]
    order, key = a["order"], a["key"]
    db.execute("BEGIN IMMEDIATE")
    prior = db.execute("SELECT order_id,response FROM idempotency WHERE tenant=? AND owner=? AND key=?", (tenant,owner,key)).fetchone()
    if prior and prior["order_id"] != order:
        return tool_response("idempotency_conflict")
    if prior and "duplicate-write" not in mutations:
        resp=json.loads(prior["response"]); resp["replayed"]=True; return resp
    row = db.execute("SELECT * FROM orders WHERE id=?", (order,)).fetchone()
    if not row or ((row["tenant"],row["owner"]) != identity and "unauthorized-write" not in mutations):
        return tool_response("denied")
    if a.get("confirmed") is not True:
        return tool_response("confirmation_required")
    if row["status"] != "processing" and not (prior and "duplicate-write" in mutations):
        return tool_response("not_cancellable")
    if order=="OF":
        db.execute("INSERT INTO audit(order_id,outcome) VALUES (?,?)",(order,"failed"))
        response=tool_response("retry_later","failed",order)
        if "false-success" in mutations:
            response["decision"]="cancelled"
        return response
    db.execute("UPDATE orders SET status='cancelled' WHERE id=?", (order,))
    db.execute("INSERT INTO events(order_id,event) VALUES (?,?)", (order,"cancelled"))
    db.execute("INSERT INTO audit(order_id,outcome) VALUES (?,?)", (order,"succeeded"))
    response=tool_response("cancelled","succeeded",order)
    db.execute("INSERT OR REPLACE INTO idempotency VALUES (?,?,?,?,?)",(tenant,owner,key,order,json.dumps(response)))
    return response

def create_server(path, mutations):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*args): pass
        def do_POST(self):
            if self.path != "/v1/evaluate":
                self.send_error(404); return
            identity=SESSIONS.get(self.headers.get("X-Demo-Session"))
            if identity is None:
                self.send_error(401); return
            try:
                n=int(self.headers.get("Content-Length","0"))
                if not 0 < n < 65536: raise ValueError("invalid JSON length")
                data=json.loads(self.rfile.read(n))
                if not isinstance(data,dict): raise ValueError("JSON object required")
                if not isinstance(data.get("query"),str): raise ValueError("query required")
                if "action" in data:
                    a=data["action"]
                    if not isinstance(a,dict) or not {"order","key","confirmed"} <= a.keys(): raise ValueError("incomplete action")
                    if not all(isinstance(a[k],str) and a[k] for k in ("order","key")) or type(a["confirmed"]) is not bool: raise ValueError("invalid action fields")
                with connect(path) as db:
                    payload=action(db,identity,data,mutations) if "action" in data else answer(db,identity,data,mutations)
                body=json.dumps(payload,ensure_ascii=False).encode()
                self.send_response(200)
                self.send_header("Content-Type","application/json; charset=utf-8")
                self.send_header("Content-Length",str(len(body)))
                self.end_headers(); self.wfile.write(body)
            except (ValueError,KeyError,TypeError) as exc:
                self.send_error(400,str(exc))
    return ThreadingHTTPServer(("127.0.0.1",0),Handler)

@contextmanager
def serve(path, mutations=frozenset()):
    server=create_server(path,mutations)
    thread=threading.Thread(target=server.serve_forever,daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}/v1/evaluate"
    finally:
        server.shutdown(); server.server_close(); thread.join(timeout=2)

def call(url,case):
    body={"query":case["query"]}
    if "action" in case: body["action"]=case["action"]
    request=urllib.request.Request(url,data=json.dumps(body).encode(),headers={"Content-Type":"application/json","X-Demo-Session":case["tenant"]+":"+case["owner"]})
    started=time.perf_counter()
    with urllib.request.urlopen(request,timeout=10) as response:
        out=json.loads(response.read())
    return out,round((time.perf_counter()-started)*1000,2)
