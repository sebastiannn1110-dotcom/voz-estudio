import json
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path


def now():
    return datetime.now(timezone.utc).isoformat()


class Store:
    def __init__(self, path):
        self.path = path
        self.lock = threading.RLock()
        self.conn = sqlite3.connect(path, check_same_thread=False)
        self.conn.execute('PRAGMA journal_mode=WAL')
        self.conn.execute('PRAGMA synchronous=FULL')
        self.conn.execute('CREATE TABLE IF NOT EXISTS records(kind TEXT, id TEXT, body TEXT, PRIMARY KEY(kind,id))')
        self.conn.commit()

    def get(self, kind, key):
        with self.lock:
            row = self.conn.execute('SELECT body FROM records WHERE kind=? AND id=?',(kind,key)).fetchone()
        return json.loads(row[0]) if row else None

    def all(self, kind):
        with self.lock:
            rows = self.conn.execute('SELECT body FROM records WHERE kind=? ORDER BY rowid DESC',(kind,)).fetchall()
        return [json.loads(x[0]) for x in rows]

    def put(self, kind, item):
        with self.lock:
            self.conn.execute('INSERT INTO records VALUES(?,?,?) ON CONFLICT(kind,id) DO UPDATE SET body=excluded.body',
                              (kind,item['id'],json.dumps(item,ensure_ascii=False)))
            self.conn.commit()
        return item

    def insert_many(self, records):
        """Create all records in one transaction. An existing ID aborts the batch."""
        rows = ((kind, item['id'], json.dumps(item, ensure_ascii=False)) for kind, item in records)
        with self.lock, self.conn:
            self.conn.executemany('INSERT INTO records(kind,id,body) VALUES(?,?,?)', rows)

    def remove(self, kind, key):
        with self.lock:
            self.conn.execute('DELETE FROM records WHERE kind=? AND id=?',(kind,key))
            self.conn.commit()

    def close(self):
        with self.lock:
            self.conn.close()
