"""Persist reservations separately from worker state, including parallel retries."""
import sqlite3
import uuid
from contextlib import closing

class Exhausted(RuntimeError):
    pass

class Budget:
    def __init__(self,team):
        self.path=team.p.home/"sessions.db"
        self.key=team.g.setdefault("meter",uuid.uuid4().hex)
        self.limit=team.s.get("swarm_budget",0)
        with closing(sqlite3.connect(self.path)) as db,db:
            db.execute("CREATE TABLE IF NOT EXISTS inference (id TEXT PRIMARY KEY, used INTEGER NOT NULL)")
            db.execute("INSERT OR IGNORE INTO inference VALUES (?,0)",(self.key,))

    def reserve(self):
        with closing(sqlite3.connect(self.path)) as db,db:
            count=db.execute("UPDATE inference SET used=used+1 WHERE id=? AND (?=0 OR used<?)",
                             (self.key,self.limit,self.limit)).rowcount
            if not count:
                raise Exhausted("Swarm request limit reached. Drafts saved. Increase /swarm budget N before /resume.")

def usage(team):
    if not team.g.get("meter"): return 0
    row=team.p.db.execute("SELECT used FROM inference WHERE id=?",(team.g["meter"],)).fetchone()
    return row[0] if row else 0
