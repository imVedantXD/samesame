"""The catalogue store.

SQLite here so the demo needs no server; the schema is plain SQL and runs on PostgreSQL with
the type changes noted in docs/ARCHITECTURE.md.

What is durable, and why:
    listing      what suppliers sent (canonical form)
    decision     everything a person decided; undo flips `active`, nothing is deleted
    receipt      append-only audit log; each row carries the hash of the row before it
    product_id   supplier record -> product id, so ids survive re-runs and new suppliers
    request_key  answers already given to a write request, so a retry never acts twice
The catalogue tables (product, variant, mapping, ...) are derived: the offline job can
rebuild them at any time from listings + decisions + model.
"""
import hashlib
import json
import sqlite3
import threading
import time

SCHEMA = """
CREATE TABLE IF NOT EXISTS listing(
  row_id INTEGER PRIMARY KEY, supplier TEXT NOT NULL, vertical TEXT NOT NULL, city TEXT NOT NULL,
  product_code TEXT NOT NULL, option_code TEXT NOT NULL, doc TEXT NOT NULL, UNIQUE(supplier, option_code));
CREATE TABLE IF NOT EXISTS supplier(
  supplier TEXT PRIMARY KEY, name TEXT, confirmed INTEGER NOT NULL DEFAULT 0, failed INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS decision(
  id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT NOT NULL, actor TEXT NOT NULL, kind TEXT NOT NULL,
  payload TEXT NOT NULL, active INTEGER NOT NULL DEFAULT 1, action_id TEXT);
CREATE TABLE IF NOT EXISTS request_key(
  key TEXT PRIMARY KEY, ts TEXT NOT NULL, response TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS receipt(
  id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT NOT NULL, actor TEXT NOT NULL, action TEXT NOT NULL,
  subject TEXT NOT NULL, detail TEXT NOT NULL, prev_hash TEXT NOT NULL, hash TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS product_id(
  supplier TEXT NOT NULL, product_code TEXT NOT NULL, product_id TEXT NOT NULL, PRIMARY KEY(supplier, product_code));
CREATE TABLE IF NOT EXISTS product(
  product_id TEXT PRIMARY KEY, vertical TEXT, city TEXT, name TEXT, lat REAL, lon REAL, category TEXT, star REAL,
  address TEXT, description TEXT, fill_rate REAL, suppliers INTEGER, images INTEGER);
CREATE TABLE IF NOT EXISTS merged_attribute(
  product_id TEXT NOT NULL, attribute TEXT NOT NULL, value TEXT, source TEXT, PRIMARY KEY(product_id, attribute));
CREATE TABLE IF NOT EXISTS variant(
  variant_id TEXT PRIMARY KEY, product_id TEXT NOT NULL, label TEXT, status TEXT, facts TEXT);
CREATE TABLE IF NOT EXISTS mapping(
  supplier TEXT NOT NULL, option_code TEXT NOT NULL, product_id TEXT NOT NULL, variant_id TEXT NOT NULL, how TEXT,
  PRIMARY KEY(supplier, option_code));
CREATE TABLE IF NOT EXISTS signature_slot(
  supplier TEXT NOT NULL, option_code TEXT NOT NULL, slot TEXT NOT NULL, value TEXT, evidence TEXT, source TEXT,
  PRIMARY KEY(supplier, option_code, slot));
CREATE TABLE IF NOT EXISTS review_item(
  review_id TEXT PRIMARY KEY, kind TEXT, vertical TEXT, city TEXT, payload TEXT);
CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT);
CREATE INDEX IF NOT EXISTS mapping_variant ON mapping(variant_id);
CREATE INDEX IF NOT EXISTS variant_product ON variant(product_id);
"""
GENESIS = "0" * 64


def _now():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


class Store:
    def __init__(self, path):
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.executescript(SCHEMA)
        if "action_id" not in {row[1] for row in self.db.execute("PRAGMA table_info(decision)")}:
            self.db.execute("ALTER TABLE decision ADD COLUMN action_id TEXT")      # stores made before 1.0
        self.lock = threading.RLock()

    # ---- supplier data -------------------------------------------------------------------
    def replace_listings(self, listings, suppliers):
        with self.lock, self.db:
            self.db.execute("DELETE FROM listing")
            self.db.executemany(
                "INSERT INTO listing(supplier, vertical, city, product_code, option_code, doc) VALUES (?,?,?,?,?,?)",
                [(l["supplier"], l["vertical"], l["city"], l["product_code"], l["option_code"],
                  json.dumps(l, ensure_ascii=False)) for l in listings])
            self.db.execute("DELETE FROM supplier")
            self.db.executemany("INSERT INTO supplier VALUES (?,?,?,?)",
                                [(k, s.get("name", k), s["confirmed"], s["failed"]) for k, s in suppliers.items()])

    def listings(self):
        return [json.loads(doc) for (doc,) in self.db.execute("SELECT doc FROM listing ORDER BY row_id")]

    def suppliers(self):
        return {s: {"name": n, "confirmed": c, "failed": f}
                for s, n, c, f in self.db.execute("SELECT supplier, name, confirmed, failed FROM supplier")}

    # ---- decisions and receipts ----------------------------------------------------------
    def add_decision(self, actor, kind, payload, action_id=None):
        """One row per decision. Rows written by one click share an `action_id`."""
        with self.lock, self.db:
            cur = self.db.execute("INSERT INTO decision(ts, actor, kind, payload, action_id) VALUES (?,?,?,?,?)",
                                  (_now(), actor, kind, json.dumps(payload), action_id))
            return cur.lastrowid

    def decisions(self):
        return [(i, kind, json.loads(p)) for i, kind, p in
                self.db.execute("SELECT id, kind, payload FROM decision WHERE active = 1 ORDER BY id")]

    def last_action(self):
        """Every decision row of the most recent action that is still in force."""
        row = self.db.execute("SELECT id, action_id FROM decision WHERE active = 1 ORDER BY id DESC LIMIT 1").fetchone()
        if not row:
            return []
        where, arg = ("id = ?", row[0]) if row[1] is None else ("action_id = ?", row[1])
        return [(i, kind, json.loads(p)) for i, kind, p in self.db.execute(
            f"SELECT id, kind, payload FROM decision WHERE active = 1 AND {where} ORDER BY id", (arg,))]

    def deactivate(self, decision_ids):
        with self.lock, self.db:
            self.db.executemany("UPDATE decision SET active = 0 WHERE id = ?", [(i,) for i in decision_ids])

    def recall(self, key):
        """The answer already given to a write request with this key, or None."""
        row = self.db.execute("SELECT response FROM request_key WHERE key = ?", (key,)).fetchone()
        return json.loads(row[0]) if row else None

    def remember(self, key, response):
        with self.lock, self.db:
            self.db.execute("INSERT OR IGNORE INTO request_key VALUES (?,?,?)", (key, _now(), json.dumps(response)))

    def receipt(self, actor, action, subject, detail):
        """Append to the audit log. Each receipt commits to the one before it, so an edited
        or deleted row breaks the chain and `verify_chain` reports where."""
        with self.lock, self.db:
            prev = self.db.execute("SELECT hash FROM receipt ORDER BY id DESC LIMIT 1").fetchone()
            prev = prev[0] if prev else GENESIS
            ts, body = _now(), json.dumps(detail, sort_keys=True)
            digest = hashlib.sha256("|".join([prev, ts, actor, action, subject, body]).encode()).hexdigest()
            self.db.execute("INSERT INTO receipt(ts, actor, action, subject, detail, prev_hash, hash) VALUES (?,?,?,?,?,?,?)",
                            (ts, actor, action, subject, body, prev, digest))
            return digest

    def receipts(self, limit=200):
        rows = self.db.execute("SELECT id, ts, actor, action, subject, detail, hash FROM receipt ORDER BY id DESC LIMIT ?",
                               (limit,)).fetchall()
        return [{"id": i, "ts": ts, "actor": a, "action": act, "subject": s, "detail": json.loads(d), "hash": h}
                for i, ts, a, act, s, d, h in rows]

    def verify_chain(self):
        prev, n = GENESIS, 0
        for i, ts, actor, action, subject, body, ph, h in self.db.execute(
                "SELECT id, ts, actor, action, subject, detail, prev_hash, hash FROM receipt ORDER BY id"):
            want = hashlib.sha256("|".join([prev, ts, actor, action, subject, body]).encode()).hexdigest()
            if ph != prev or h != want:
                return {"ok": False, "receipts": n, "broken_at": i}
            prev, n = h, n + 1
        return {"ok": True, "receipts": n, "broken_at": None}

    def engine_inputs(self):
        """Everything the engine needs to reproduce the catalogue exactly."""
        out = {"aliases": [], "p_must": [], "p_cannot": [], "v_must": [], "v_cannot": []}
        for _, kind, p in self.decisions():
            if kind == "alias":
                out["aliases"].append((p["vertical"], p["phrase"], p["kind"], p.get("slot"), p.get("value"), p.get("scope")))
            else:
                out[kind].append((tuple(p["a"]), tuple(p["b"])))
        out["known_ids"] = {(s, c): pid for s, c, pid in self.db.execute("SELECT supplier, product_code, product_id FROM product_id")}
        return out

    # ---- the derived catalogue -----------------------------------------------------------
    def write_catalogue(self, engine):
        """Rewrite the derived tables from the engine's current state, in one transaction."""
        with self.lock, self.db:
            for t in ("product", "merged_attribute", "variant", "mapping", "signature_slot", "review_item", "product_id"):
                self.db.execute(f"DELETE FROM {t}")
            self.db.executemany("INSERT INTO product_id VALUES (?,?,?)", [(k[0], k[1], pid) for k, pid in engine.pid_of.items()])
            for p in engine.products.values():
                g = p["golden"]
                self.db.execute("INSERT INTO product VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                                (p["id"], p["vertical"], p["city"], g["name"], g["lat"], g["lon"], g["category"], g["star"],
                                 g["address"], g["description"], g["fill_rate"], len(g["suppliers"]), len(g["images"])))
                self.db.executemany("INSERT INTO merged_attribute VALUES (?,?,?,?)",
                                    [(p["id"], k, json.dumps(g.get(k) if k != "geo" else [g["lat"], g["lon"]], default=str),
                                      json.dumps(src)) for k, src in g["sources"].items()])
                for v in p["variants"]:
                    f = v["facts"]
                    self.db.execute("INSERT INTO variant VALUES (?,?,?,?,?)",
                                    (v["id"], p["id"], v["label"], v["status"],
                                     json.dumps({"slots": f["v"], "named": sorted(f["dist"]), "unexplained": sorted(f["resid"]),
                                                 "unknown": v["unknown"]}, default=list)))
                    for o in v["members"]:
                        self.db.execute("INSERT OR REPLACE INTO mapping VALUES (?,?,?,?,?)",
                                        (o["key"][0], o["key"][1], p["id"], v["id"], v["how"][o["key"]]))
                        self.db.executemany("INSERT OR REPLACE INTO signature_slot VALUES (?,?,?,?,?,?)",
                                            [(o["key"][0], o["key"][1], slot, json.dumps(o["sig"]["v"].get(slot), default=list), ev[0], ev[1])
                                             for slot, ev in o["sig"]["ev"].items()])
            self.db.executemany("INSERT INTO review_item VALUES (?,?,?,?,?)",
                                [(r["id"], r["kind"], r["vertical"], r["city"], json.dumps(r, default=list)) for r in engine.reviews.values()])
            self.db.execute("INSERT OR REPLACE INTO meta VALUES ('catalogue_written_at', ?)", (_now(),))

    def counts(self):
        return {t: self.db.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
                for t in ("listing", "product", "variant", "mapping", "signature_slot", "review_item", "decision", "receipt")}
