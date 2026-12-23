"""Persistent fixtures and connection/transaction boundaries."""

import os
import sqlite3
import unicodedata
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent
DB = Path(os.getenv("CERT_DB", ROOT / "data" / "console.sqlite3")).resolve()
FIXED = "2026-01-10T13:30:00Z"
EAST = "alice@east.test"
WEST = "bob@west.test"
BUSY_SECONDS = 30


def fold(value):
    """Use identical Unicode normalization for stored fields and user input."""
    return unicodedata.normalize("NFC", unicodedata.normalize("NFC", value).casefold())


def local(stamp, zone):
    return datetime.fromisoformat(stamp).astimezone(ZoneInfo(zone)).strftime("%Y-%m-%d %H:%M")


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


@contextmanager
def connection(write=False):
    # A streaming iterator can resume on another worker. Never share across requests.
    db = sqlite3.connect(DB, timeout=BUSY_SECONDS, isolation_level=None, check_same_thread=False)
    db.row_factory = sqlite3.Row
    try:
        db.create_function("fold", 1, fold, deterministic=True)
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
        yield db
        db.commit()
    finally:
        db.close()  # rolls back on exception


def issue(db, tenant, actor, course, learner, serial, stamp, zone):
    cursor = db.execute(
        """INSERT INTO certificates(tenant,course_id,learner_id,serial,issued_at,local_date)
           VALUES(?,?,?,?,?,?)""",
        (tenant, course, learner, serial, stamp, local(stamp, zone)[:10]),
    )
    db.execute(
        "INSERT INTO audit(tenant,certificate_id,actor,action,occurred_at) VALUES(?,?,?,'ISSUED',?)",
        (tenant, cursor.lastrowid, actor, stamp),
    )
    return cursor.lastrowid


def initialize():
    DB.parent.mkdir(exist_ok=True, parents=True)
    with connection() as db:
        db.executescript("PRAGMA journal_mode=WAL;\n" + (ROOT / "schema.sql").read_text())
    with connection(write=True) as db:
        if db.execute("SELECT 1 FROM tenants").fetchone():
            return
        for tenant, city, actor, base in [("East", "Sydney", EAST, 0), ("West", "Perth", WEST, 100)]:
            zone = "Australia/" + city
            db.execute("INSERT INTO tenants VALUES(?,?)", (tenant, zone))
            db.execute("INSERT INTO admins VALUES(?,?)", (actor, tenant))
            for i, title in enumerate(["Safety 101", "First Aid", "Workplace Essentials"], 1):
                db.execute("INSERT INTO courses VALUES(?,?,?)", (base + i, tenant, title))
            names = [
                "Alex Lee",
                "Jordan Park",
                "Mia Chen",
                "Noah Williams",
                "Amelia Tran",
                "Aisha Khan",
                "Oliver Smith",
                "Hannah Wu",
                "Leo Patel",
                "Sofia Kim",
                "Ethan Brown",
                "Isla Nguyen",
                "Grace Walker",
                "Liam Taylor",
                "Zoe Martin",
                "Kaito Ito",
                "Riley Adams",
                "Ruby Davis",
                "Theo Green",
                "Ella Wilson",
            ]
            for i, name in enumerate(names, 1):
                learner = base + i
                course = base + (1 if i <= 5 else 2 + i % 2)
                db.execute("INSERT INTO learners VALUES(?,?,?)", (learner, tenant, name))
                db.execute("INSERT INTO enrollments VALUES(?,?,?,?)", (tenant, course, learner, i != 3))
                if i in (2, 3, 4, 19, 20):
                    continue
                stamp = (datetime.fromisoformat(FIXED) - timedelta(hours=(i - 1) * 15)).strftime(
                    "%Y-%m-%dT%H:%M:%SZ"
                )
                issue(db, tenant, actor, course, learner, f"{tenant[0]}-2026-{i:05}", stamp, zone)


def generate():
    """Append a repeatable synthetic cohort. Keep Safety 101 small."""
    initialize()
    with connection(write=True) as db:
        if db.execute("SELECT 1 FROM courses WHERE id=900").fetchone():
            return
        db.execute("INSERT INTO courses VALUES(900,'East','Field Operations')")
        db.executemany(
            "INSERT INTO learners VALUES(?,'East',?)",
            ((i + 1000, f"Benchmark {i % 2000:04}") for i in range(100_000)),
        )
        db.execute("""INSERT INTO enrollments SELECT 'East',900,id,1 FROM learners
                      WHERE tenant='East' AND id BETWEEN 1000 AND 100999""")
        times = [
            (datetime.fromisoformat(FIXED) - timedelta(days=i)).strftime("%Y-%m-%dT%H:%M:%SZ")
            for i in range(30)
        ]
        db.execute("CREATE TEMP TABLE dates(day INTEGER PRIMARY KEY, utc TEXT, calendar TEXT)")
        db.executemany(
            "INSERT INTO dates VALUES(?,?,?)",
            ((i, t, local(t, "Australia/Sydney")[:10]) for i, t in enumerate(times)),
        )
        db.execute("""INSERT INTO certificates(serial,tenant,course_id,learner_id,issued_at,local_date)
                      SELECT printf('E-BENCH-%06d',learner_id-1000),tenant,course_id,learner_id,
                      utc,calendar FROM enrollments JOIN dates ON day=(learner_id-1000)%30
                      WHERE tenant='East' AND course_id=900 ORDER BY learner_id""")
        db.execute(
            """INSERT INTO audit(tenant,certificate_id,actor,action,occurred_at)
                      SELECT tenant,id,?,'ISSUED',issued_at FROM certificates
                      WHERE tenant='East' AND course_id=900""",
            (EAST,),
        )


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("--large", action="store_true")
    args = parser.parse_args()
    if args.large:
        if "CERT_DB" not in os.environ:
            DB = ROOT / "data" / "large.sqlite3"
        generate()
    else:
        initialize()
    print(DB)
