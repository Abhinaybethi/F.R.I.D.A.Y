"""Single-slot persistent background research queue.

Only explicit research requests are accepted. No shell, UI automation, arbitrary
tool calls or automatic replay of interrupted jobs. SQLite transactions enforce
one running job even when separate CLI/dashboard processes share the queue.
"""
from __future__ import annotations

from contextlib import contextmanager
import json
import os
from pathlib import Path
import re
import sqlite3
import threading
import time

import psutil


class BackgroundResearchQueue:
    def __init__(self, path, governor, agent_factory, permitted, retry_seconds=5.0):
        self.path = Path(path)
        self.governor = governor
        self.agent_factory = agent_factory
        self.permitted = permitted
        self.retry_seconds = max(0.1, retry_seconds)
        self._lock = threading.RLock()
        self._event = threading.Event()
        self._closed = False
        self._paused = False
        self._worker = None
        self._pid = os.getpid()
        self._started = psutil.Process(self._pid).create_time()

    @contextmanager
    def _db(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        db = sqlite3.connect(str(self.path), timeout=3)
        db.row_factory = sqlite3.Row
        try:
            db.execute("""CREATE TABLE IF NOT EXISTS jobs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                query TEXT NOT NULL, state TEXT NOT NULL,
                result TEXT NOT NULL DEFAULT '', owner INTEGER,
                owner_started REAL, created REAL NOT NULL)""")
            db.commit()
            yield db
            db.commit()
        finally:
            db.close()

    def _recover(self, db):
        # A killed process cannot finish a running request. Never silently
        # replay it; expose interruption to the user instead.
        for row in db.execute("SELECT id, owner, owner_started FROM jobs WHERE state IN ('running','cancel_requested')"):
            try:
                live = psutil.Process(row["owner"]).create_time() == row["owner_started"]
            except (psutil.NoSuchProcess, TypeError, ValueError):
                live = False
            except psutil.Error:
                live = True  # uncertain owner: do not claim another worker's job
            if not live:
                db.execute("UPDATE jobs SET state='interrupted' WHERE id=?", (row["id"],))

    def enqueue(self, query):
        if not self.permitted():
            return "Background research is disabled by your research or execution permissions."
        if not query or len(query) > 500:
            return "Give me a research query of 1 to 500 characters."
        with self._lock:
            if self._closed:
                return "Background research is shutting down."
            with self._db() as db:
                db.execute("BEGIN IMMEDIATE")
                self._recover(db)
                count = db.execute("SELECT COUNT(*) FROM jobs WHERE state IN ('queued','running','cancel_requested')").fetchone()[0]
                if count >= 10:
                    return "The background queue is full. Finish or cancel a job first."
                job = db.execute("INSERT INTO jobs(query,state,created) VALUES(?,'queued',?)",
                                 (query, time.time())).lastrowid
            self._start()
        return f"Research task {job} queued. Ask for background status or background result {job}."

    def _start(self):
        self._event.set()
        if not self._closed and not self._paused and (self._worker is None or not self._worker.is_alive()):
            self._worker = threading.Thread(target=self._run, name="friday-background-research", daemon=True)
            self._worker.start()

    def _claim(self):
        with self._db() as db:
            db.execute("BEGIN IMMEDIATE")
            self._recover(db)
            if db.execute("SELECT 1 FROM jobs WHERE state IN ('running','cancel_requested') LIMIT 1").fetchone():
                return None
            row = db.execute("SELECT id,query FROM jobs WHERE state='queued' ORDER BY id LIMIT 1").fetchone()
            if row:
                db.execute("UPDATE jobs SET state='running',owner=?,owner_started=? WHERE id=?",
                           (self._pid, self._started, row["id"]))
                return dict(row)
        return None

    def _finish(self, job, state, result):
        with self._db() as db:
            db.execute("""UPDATE jobs SET state=CASE WHEN state='cancel_requested' THEN 'cancelled' ELSE ? END,
                result=CASE WHEN state='cancel_requested' THEN '' ELSE ? END
                WHERE id=? AND state IN ('running','cancel_requested') AND owner=? AND owner_started=?""",
                       (state, result, job["id"], self._pid, self._started))

    def _run(self):
        # No worker exists until an explicit enqueue/resume command. Waiting
        # consumes no busy-loop CPU; resource pressure defers the next claim.
        try:
            while True:
                with self._lock:
                    if self._closed or self._paused:
                        return
                    if not self.permitted():
                        return
                    denied = self.governor.denial("live research")
                    job = None if denied else self._claim()
                if job is None:
                    with self._db() as db:
                        pending = db.execute("SELECT 1 FROM jobs WHERE state='queued' LIMIT 1").fetchone()
                    if not pending:
                        return
                    self._event.wait(self.retry_seconds)
                    self._event.clear()
                    continue
                try:
                    agent = self.agent_factory()
                    if agent is None:
                        raise RuntimeError("Research provider unavailable")
                    # Force an explicit research request, not an incidental LLM action.
                    resp = agent.research("search for " + job["query"])
                    if not resp.success or not resp.results:
                        self._finish(job, "failed", "No verified search results returned.")
                    else:
                        sources = [{"title": str(x.title)[:250], "url": str(x.url)[:1000]}
                                   for x in resp.results[:5]]
                        self._finish(job, "completed", json.dumps(sources))
                except Exception as exc:
                    self._finish(job, "failed", f"Research failed ({type(exc).__name__}).")
        finally:
            with self._lock:
                self._worker = None
                # A concurrent enqueue may occur just as the worker exits.
                # Only restart if it signalled work and the queue is runnable.
                if self._event.is_set() and not self._closed and not self._paused and self.permitted():
                    self._event.clear()
                    with self._db() as db:
                        pending = db.execute("SELECT 1 FROM jobs WHERE state='queued' LIMIT 1").fetchone()
                    if pending:
                        self._start()

    def status(self):
        with self._db() as db:
            self._recover(db)
            rows = list(db.execute("SELECT id,state,query FROM jobs ORDER BY id DESC LIMIT 5"))
        if not rows:
            return "No background research tasks yet."
        items = "; ".join(f"{r['id']}: {r['state']} ({r['query'][:50]})" for r in rows)
        return ("Background worker paused. " if self._paused else "") + items

    def result(self, job_id):
        with self._db() as db:
            self._recover(db)
            row = db.execute("SELECT state,result FROM jobs WHERE id=?", (job_id,)).fetchone()
        if not row:
            return f"No task {job_id}."
        if row["state"] == "completed":
            return "\n".join(f"{x['title']} — {x['url']}" for x in json.loads(row["result"]))
        return f"Task {job_id}: {row['state']}. {row['result']}".strip()

    def cancel(self, job_id):
        with self._db() as db:
            db.execute("BEGIN IMMEDIATE")
            self._recover(db)
            row = db.execute("SELECT state FROM jobs WHERE id=?", (job_id,)).fetchone()
            if not row:
                return f"No task {job_id}."
            if row["state"] == "queued":
                db.execute("UPDATE jobs SET state='cancelled' WHERE id=?", (job_id,))
                return f"Task {job_id} cancelled."
            if row["state"] == "running":
                db.execute("UPDATE jobs SET state='cancel_requested' WHERE id=?", (job_id,))
                return f"Task {job_id} result will be discarded. Its current network request may finish."
            return f"Task {job_id} is {row['state']}."

    def command(self, text):
        original = text.strip()
        low = original.lower().strip(" .!?")
        if low == "background status":
            return self.status()
        if low == "pause background tasks":
            with self._lock:
                self._paused = True
                self._event.set()
            return "Background queue paused. An already running request may finish."
        if low == "resume background tasks":
            with self._lock:
                self._paused = False
                self._start()
            return "Background queue resumed; jobs run when resources and permissions allow."
        match = re.fullmatch(r"background result (\d+)", low)
        if match:
            return self.result(int(match[1]))
        match = re.fullmatch(r"cancel background task (\d+)", low)
        if match:
            return self.cancel(int(match[1]))
        match = re.fullmatch(r"research (.+?) in (?:the )?background[.!?]*", original, re.I)
        if match:
            return self.enqueue(match[1].strip())
        return None

    def close(self):
        with self._lock:
            self._closed = True
            self._event.set()
            worker = self._worker
        if worker is not None:
            worker.join(timeout=0.5)
