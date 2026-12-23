"""Black-box HTTP scenarios with additional direct checks of committed state."""

import csv
import hashlib
import http.client
import io
import json
import os
import socket
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlencode

import uvicorn

import database as d
from database import EAST, WEST

LIST = "/api/certificates"
EXPORT = LIST + "/export"
ISSUE = "/api/issue"
port = None


def request(path, who=EAST, body=None, key=None, status=200):
    headers = {"X-Actor": who, "Content-Type": "application/json"}
    if key:
        headers["Idempotency-Key"] = key
    client = http.client.HTTPConnection("127.0.0.1", port, timeout=60)
    try:
        client.request(
            "GET" if body is None else "POST", path, None if body is None else json.dumps(body), headers
        )
        response = client.getresponse()
        raw = response.read()
        allowed = status if isinstance(status, tuple) else (status,)
        assert response.status in allowed, (path, response.status, raw[:300])
        if status == 503:
            assert response.getheader("Retry-After") == "1"
        if response.headers.get_content_type() == "text/csv":
            return list(csv.reader(io.StringIO(raw.decode())))
        return json.loads(raw)
    finally:
        client.close()


def totals():
    with d.connection() as db:
        return tuple(
            db.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
            for table in ("certificates", "audit", "operations")
        )


def scenarios():
    safety = {"course_id": 1}
    before = totals()
    request(LIST, "unknown", status=401)
    request(LIST + "/1", WEST, status=404)
    request(LIST + "/99999999999999999999999", WEST, status=404)
    request(LIST + "/1/revoke", WEST, {}, status=404)
    request(ISSUE, WEST, safety, "foreign", 404)
    assert request(LIST + "?tenant=East&q=E-2026", WEST)["total"] == 0
    west = request(EXPORT + "?tenant=East", WEST)
    assert len(west) == 16 and all(row[2].startswith("W-") for row in west[1:])
    assert [r["id"] for r in request("/api/courses", WEST)["courses"]] == [101, 102, 103]
    assert totals() == before == (30, 30, 0)
    print("A1 PASS  foreign reads and writes isolated, zero side effects")

    for actor, expected in [(EAST, "2026-01-11 00:30"), (WEST, "2026-01-10 21:30")]:
        query = "?q=alex%20lee&sort=date&order=asc"
        (alex,) = request(LIST + query, actor)["items"]
        assert alex["issued_at"] == d.FIXED and alex["local_time"] == expected
        assert request(LIST + f"/{alex['id']}", actor)["local_time"] == expected
        assert request(EXPORT + query, actor)[1:] == [
            ["Alex Lee", "Safety 101", alex["serial"], expected[:10]]
        ]
        page = request(LIST + "?sort=date&order=asc&size=100", actor)["items"]
        assert page == sorted(page, key=lambda r: (r["local_date"], r["id"]))
        assert request(LIST + "?sort=date&order=asc&size=5&page=2", actor)["items"] == page[5:10]
        assert request(LIST + "?q=" + alex["serial"].lower(), actor)["total"] == 1
    assert d.local("2026-07-10T13:30:00Z", "Australia/Sydney") == "2026-07-10 23:30"
    print("A5 PASS  Sydney and Perth dates, winter offset, pagination, literal search and CSV")

    gate = threading.Barrier(12)

    def compete(_):
        gate.wait(timeout=10)
        return request(ISSUE, EAST, safety, "one")

    with ThreadPoolExecutor(12) as pool:
        results = list(pool.map(compete, range(12)))
    original = results[0]
    assert all(x == original for x in results) and request(ISSUE, EAST, safety, "one") == original
    assert totals() == (32, 32, 1)
    for result in original["outcomes"]:
        if result["status"] == "issued":
            events = request(LIST + f"/{result['certificate_id']}")["audit"]
            assert [(r["actor"], r["action"]) for r in events] == [(EAST, "ISSUED")]
    print("A2 PASS  12 concurrent callers and replay, one operation and two issuance events")
    request(ISSUE, EAST, {"course_id": 2}, "one", 409)
    request(ISSUE, EAST, {**safety, "extra": 1}, "one", 409)
    request(ISSUE, EAST, [1], "one", 409)
    request(ISSUE, EAST, [1], "unused", 422)
    assert request(ISSUE, EAST, safety, "one") == original and totals() == (32, 32, 1)
    print("A3 PASS  changed course and changed payload both conflict, original response preserved")

    assert original["counts"] == {"issued": 2, "skipped": 3, "failed": 0}
    assert [r.get("reason", r["status"]) for r in original["outcomes"]] == [
        "Already certified",
        "issued",
        "Incomplete",
        "issued",
        "Already certified",
    ]
    assert request(ISSUE, EAST, safety, "two")["counts"]["skipped"] == 5
    assert totals() == (32, 32, 2)
    print("A4 PASS  two eligible, two already certified and one incomplete")

    assert request(LIST + "/1/revoke", EAST, {})["changed"]
    assert not request(LIST + "/1/revoke", EAST, {})["changed"]
    record = request(LIST + "/1")
    assert record["status"] == "REVOKED"
    assert [(r["actor"], r["action"]) for r in record["audit"]] == [(EAST, "ISSUED"), (EAST, "REVOKED")]
    assert request(ISSUE, EAST, safety, "one") == original
    assert totals() == (32, 33, 2)
    print("A7 PASS  repeated revocation, single transition and audit")

    with d.connection(write=True) as db:
        db.execute("""CREATE TRIGGER reject_test BEFORE INSERT ON audit WHEN NEW.actor='bob@west.test'
                      AND (SELECT learner_id FROM certificates WHERE id=NEW.certificate_id)=102
                      BEGIN SELECT RAISE(ABORT,'test failure'); END""")
    failed = request(ISSUE, WEST, {"course_id": 101}, "one")
    assert failed["counts"] == {"issued": 1, "failed": 1, "skipped": 3}
    assert request(LIST + "?q=Jordan", WEST)["total"] == 0 and totals() == (33, 34, 3)
    print("Extra PASS  same key across actors, injected audit failure rolls back only affected learner")

    with ThreadPoolExecutor(6) as pool:
        distinct = list(
            pool.map(lambda n: request(ISSUE, EAST, {"course_id": 2}, f"race-{n}"), range(6))
        )
    assert sum(r["counts"]["issued"] for r in distinct) == 1
    assert totals() == (34, 35, 9)
    print("Extra PASS  six competing keys for one eligible learner, one certificate and audit")


def edge_cases():
    # Exercise SQLite's actual lock path without a 30 second pause in the test suite.
    before = totals()
    timeout = d.BUSY_SECONDS
    try:
        with d.connection(write=True):
            d.BUSY_SECONDS = 0.05
            error = request(ISSUE, EAST, {"course_id": 3}, "locked", 503)
            assert error["code"] == "database_busy" and error["reference"]
    finally:
        d.BUSY_SECONDS = timeout
    assert totals() == before
    assert request(ISSUE, EAST, {"course_id": 3}, "locked")["counts"]["issued"] == 1
    print("Extra PASS  writer contention returns 503 and Retry-After, same key succeeds after unlock")

    with d.connection(write=True) as db:
        for sql in (
            "INSERT INTO operations VALUES ('East','bob@west.test','bad','{}','{}')",
            "INSERT INTO audit(tenant,certificate_id,actor,action,occurred_at) "
            "VALUES('East',2,'bob@west.test','REVOKED','2026-03-01T00:00:00Z')",
        ):
            try:
                db.execute(sql)
            except sqlite3.IntegrityError as exc:
                assert exc.sqlite_errorcode == sqlite3.SQLITE_CONSTRAINT_FOREIGNKEY
            else:
                raise AssertionError("Tenant mismatch was accepted")
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []
    print("Extra PASS  foreign administrator rejected by both audit and operation constraints")

    name = 'Élodie, "李" Straße_%'
    with d.connection(write=True) as db:
        db.execute("UPDATE learners SET name=? WHERE id=1", (name,))
    for needle in ("Élodie", "E\u0301LODIE", "élodie", "李", "STRASSE", "_%", name):
        q = "?" + urlencode({"q": needle})
        assert request(LIST + q)["total"] == 1
        assert request(EXPORT + q)[1:] == [[name, "Safety 101", "E-2026-00001", "2026-01-11"]]
        assert request(LIST + q, WEST)["total"] == 0
    print(
        "Extra PASS  Unicode canonical equivalence, case folding, Chinese, literal search and CSV quoting"
    )

    for actor in (EAST, WEST):
        for field in ("learner", "serial", "course", "date", "status"):
            for order in ("asc", "desc"):
                query = f"?sort={field}&order={order}&q=2026"
                rows = []
                for page in range(1, 15):
                    result = request(LIST + query + f"&page={page}&size=3", actor)
                    rows.extend(result["items"])
                    if len(rows) >= result["total"]:
                        break
                assert len(rows) == result["total"] == len({r["id"] for r in rows})
                assert request(EXPORT + query, actor)[1:] == [
                    [r["learner"], r["course"], r["serial"], r["local_date"]] for r in rows
                ]
    print("Extra PASS  all 20 tenant/sort/direction combinations across pages match CSV")


def races_and_recovery():
    before = totals()
    gate = threading.Barrier(20)

    def conflict(n):
        gate.wait(timeout=15)
        result = request(ISSUE, EAST, {"course_id": 1 + n % 2}, "mixed", (200, 409))
        return result if "operation_id" in result else None

    with ThreadPoolExecutor(20) as pool:
        responses = list(pool.map(conflict, range(20)))
    successes = [r for r in responses if r is not None]
    assert len(successes) == 10 and all(r == successes[0] for r in successes)
    assert all((r is None) == (1 + i % 2 != successes[0]["course_id"]) for i, r in enumerate(responses))
    assert totals() == (before[0], before[1], before[2] + 1)
    print("Extra PASS  conflicting course race, 10 identical responses and 10 conflicts")

    gate = threading.Barrier(20)

    def revoke(_):
        gate.wait(timeout=15)
        return request(LIST + "/2/revoke", EAST, {})["changed"]

    with ThreadPoolExecutor(20) as pool:
        assert sum(pool.map(revoke, range(20))) == 1
    assert [e["action"] for e in request(LIST + "/2")["audit"]] == ["ISSUED", "REVOKED"]
    print("Extra PASS  20 concurrent revocations, one change and one revocation event")

    # Re-open the same on-disk fixture in a fresh interpreter. No in-process cache is shared.
    expected = request(ISSUE, EAST, {"course_id": 1}, "one")
    before = totals()
    probe = """
import json, database, app
database.initialize()
actor = app.identify(database.EAST)
assert app.detail(2,actor)["status"] == "REVOKED"
print(json.dumps(app.bulk_issue(actor, "one", payload={"course_id":1})))
"""
    result = subprocess.check_output(
        [sys.executable, "-c", probe], env={**os.environ, "CERT_DB": str(d.DB)}
    )
    assert json.loads(result) == expected and totals() == before
    print("Extra PASS  fresh process recovers the same issuance result and committed revocation")


def paged_issue():
    # Roll back an entire transaction after two result pages were already inserted.
    with d.connection(write=True) as db:
        db.execute("INSERT INTO courses VALUES(500,'East','Paged test')")
        db.executemany(
            "INSERT INTO learners VALUES(?,'East',?)", ((i, f"Starter {i}") for i in range(500, 701))
        )
        db.execute(
            """INSERT INTO enrollments SELECT 'East',500,id,1 FROM learners WHERE id BETWEEN 500 AND 700"""
        )
        db.execute("""CREATE TRIGGER fail_summary BEFORE INSERT ON operations WHEN NEW.key='paged'
                      BEGIN SELECT RAISE(ABORT,'private injected error'); END""")
    before = totals()
    payload = {"course_id": 500}
    problem = request(ISSUE, EAST, payload, "paged", 500)
    assert "private" not in str(problem) and problem["code"] == "database_error"
    assert totals() == before
    with d.connection(write=True) as db:
        assert not db.execute("SELECT 1 FROM operation_pages WHERE key='paged'").fetchone()
        db.execute("DROP TRIGGER fail_summary")
    first = request(ISSUE + "?paged=true", EAST, payload, "paged")
    assert first["pages"] == 3 and first["counts"]["issued"] == 201
    assert totals() == (before[0] + 201, before[1] + 201, before[2] + 1)
    captured = []
    for i in range(1, 4):
        page = request(ISSUE + f"/result?page={i}", key="paged")
        assert page["page"] == i and page["operation_id"] == first["operation_id"]
        captured.extend(page["outcomes"])
    assert [x["learner_id"] for x in captured] == list(range(500, 701))
    assert request(ISSUE, EAST, payload, "paged")["outcomes"] == captured
    request(ISSUE + "/result", WEST, key="paged", status=404)
    request(ISSUE + "/result?page=4", key="paged", status=404)
    print(
        "Extra PASS  multi-page failure fully rolls back, retry issues 201 once, replay and scoped page reads agree"
    )


def growth():
    # Observe the actual server iterator. An open client response alone is insufficient:
    # a small CSV might already have fit entirely into the transport buffers.
    import app

    finished = threading.Event()
    started = threading.Event()
    source = app.csv_chunks

    def observe(query):
        try:
            for chunk in source(query):
                started.set()
                yield chunk
        finally:
            finished.set()

    with patch.object(app, "csv_chunks", observe):
        benchmark(started, finished)


def benchmark(started, finished):
    start = time.monotonic()
    d.generate()
    print(f"Generated 100,000 extra East rows in {time.monotonic() - start:.2f}s")
    query = "?q=benchmark&sort=learner&order=asc"
    previous = None
    for attempt in (1, 2):
        client = http.client.HTTPConnection("127.0.0.1", port, timeout=60)
        client.connect()
        if attempt == 1:
            # Limit read-ahead so the whole CSV cannot fit in the receiver's buffer.
            client.sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 131072)
        start = time.monotonic()
        try:
            client.request("GET", EXPORT + query, headers={"X-Actor": EAST})
            response = client.getresponse()
            assert response.status == 200
            head = response.readline()
            assert head == b"Learner name,Course title,Serial number,Issue date\r\n"
            if attempt == 1:
                assert started.is_set() and not finished.is_set(), "CSV ended before concurrent read"
                t = time.monotonic()
                page = request(LIST + query)
                assert page["total"] == 100000 and len(page["items"]) == 10
                assert not finished.is_set(), "CSV iterator already finished during the list read"
                print(f"List while server CSV iterator active: {time.monotonic() - t:.3f}s")
            raw = response.read()
            elapsed = time.monotonic() - start
            assert elapsed < 60
        finally:
            client.close()
        digest = hashlib.sha256(raw).digest()
        if previous:
            assert digest == previous
        previous = digest
        count = 0
        for pos, row in enumerate(csv.reader(io.StringIO(raw.decode()))):
            # Independent oracle: 2,000 sorted names, each repeated in 50 insertion waves.
            i = (pos % 50) * 2000 + pos // 50
            day = date(2026, 1, 11) - timedelta(days=i % 30)
            assert row == [
                f"Benchmark {i % 2000:04}",
                "Field Operations",
                f"E-BENCH-{i:06}",
                str(day),
            ], (pos, row)
            if pos < 10 and attempt == 1:
                assert page["items"][pos]["serial"] == row[2]
            count += 1
        assert count == 100000
        print(
            f"A6 export {attempt}: {elapsed:.3f}s, {count} verified rows, SHA-256(body) {digest.hex()}"
        )
    assert request(LIST + "?q=Benchmark", WEST)["total"] == 0
    assert len(request(EXPORT + "?q=Benchmark%200123&sort=serial&order=desc")) == 51
    print("A6 PASS  stable bytes and order, independent row oracle, filtered subset and West exclusion")
    before = totals()
    t = time.monotonic()
    first = request(ISSUE + "?paged=true", EAST, {"course_id": 900}, "large")
    assert first["pages"] == 1000 and first["counts"]["skipped"] == 100000
    last = request(ISSUE + "/result?page=1000", key="large")
    assert len(last["outcomes"]) == 100 and last["outcomes"][-1]["learner_id"] == 100999
    whole = request(ISSUE, EAST, {"course_id": 900}, "large")
    assert whole["operation_id"] == last["operation_id"] == first["operation_id"]
    assert len(whole["outcomes"]) == 100000 and whole["outcomes"][-100:] == last["outcomes"]
    assert all(
        row["learner_id"] == idx + 1000 and row["status"] == "skipped"
        for idx, row in enumerate(whole["outcomes"])
    )
    assert totals() == (before[0], before[1], before[2] + 1)
    print(
        f"Extra PASS  100,000 already certified, 1,000 pages and streamed replay in {time.monotonic() - t:.3f}s"
    )


def main():
    global port
    if not __debug__:
        raise RuntimeError("Run verification without -O")
    suite = unittest.defaultTestLoader.discover(str(d.ROOT / "tests"), pattern="test_*.py")
    report = unittest.TextTestRunner(stream=sys.stdout, verbosity=1).run(suite)
    assert report.testsRun >= 6 and report.wasSuccessful()
    original = d.DB
    with tempfile.TemporaryDirectory() as directory, socket.socket() as sock:
        d.DB = Path(directory) / "verify.sqlite3"
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        server = uvicorn.Server(uvicorn.Config("app:app", log_level="error"))
        thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        thread.start()
        try:
            deadline = time.monotonic() + 15
            while not server.started:
                if not thread.is_alive() or time.monotonic() > deadline:
                    raise RuntimeError("Server did not start")
                time.sleep(0.02)
            scenarios()
            edge_cases()
            races_and_recovery()
            paged_issue()
            growth()
        finally:
            server.should_exit = True
            thread.join(10)
            d.DB = original


if __name__ == "__main__":
    main()
