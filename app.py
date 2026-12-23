"""Same-origin API. An actor's tenant is resolved only from the admin table."""

import csv
import io
import json
import logging
import sqlite3
import uuid
from contextlib import asynccontextmanager
from typing import Annotated, Any, Literal

from fastapi import Body, Depends, FastAPI, Header, HTTPException, Query
from fastapi.responses import JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

from database import ROOT, connection, fold, initialize, issue, local, now


@asynccontextmanager
async def lifespan(_):
    initialize()
    yield


app = FastAPI(title="Certificate Console", lifespan=lifespan)


@app.exception_handler(sqlite3.Error)
async def database_error(request, exc):
    # Record diagnostic details server-side without returning SQL or filesystem paths.
    reference = uuid.uuid4().hex[:12]
    code = getattr(exc, "sqlite_errorcode", 0) & 255
    busy = code in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED)
    logging.getLogger("uvicorn.error").warning(
        "database error ref=%s path=%s code=%s", reference, request.url.path, code
    )
    return JSONResponse(
        status_code=503 if busy else 500,
        headers={"Retry-After": "1"} if busy else {},
        content={
            "code": "database_busy" if busy else "database_error",
            "detail": "Database busy. Retry shortly." if busy else "Storage operation failed.",
            "reference": reference,
        },
    )


def identify(x_actor: Annotated[str | None, Header()] = None):
    with connection() as db:
        actor = db.execute(
            """SELECT a.email,a.tenant,t.zone FROM admins a
                              JOIN tenants t ON a.tenant=t.id WHERE a.email=?""",
            (x_actor,),
        ).fetchone()
        if not actor:
            raise HTTPException(401, "Choose a valid admin.")
        return dict(actor)


Actor = Annotated[dict, Depends(identify)]


@app.get("/api/courses")
def courses(actor: Actor):
    with connection() as db:
        rows = db.execute(
            """SELECT c.id,c.title,count(e.learner_id) AS enrolled,
                            sum(CASE WHEN complete=1 AND x.id IS NULL THEN 1 ELSE 0 END) AS eligible
                            FROM courses c LEFT JOIN enrollments e ON (c.tenant,c.id)=(e.tenant,e.course_id)
                            LEFT JOIN certificates x ON (x.tenant,x.course_id,x.learner_id)=
                            (e.tenant,e.course_id,e.learner_id)
                            WHERE c.tenant=? GROUP BY c.id ORDER BY c.id""",
            (actor["tenant"],),
        )
        return {**actor, "courses": [dict(r) for r in rows]}


SELECT = (
    """SELECT x.id,x.serial,x.status,x.issued_at,x.local_date,l.name AS learner,c.title AS course """
)
JOIN = """FROM certificates x
          JOIN learners l ON (l.tenant,l.id)=(x.tenant,x.learner_id)
          JOIN courses c ON (c.tenant,c.id)=(x.tenant,x.course_id)
          WHERE x.tenant=? """
SORT = {
    "learner": "fold(l.name)",
    "serial": "x.serial",
    "course": "fold(c.title)",
    "date": "x.local_date",
    "status": "x.status",
}


def selection(
    actor: Actor,
    q: str = "",
    sort: Literal["learner", "serial", "course", "date", "status"] = "date",
    order: Literal["asc", "desc"] = "desc",
):
    clause, params = JOIN, [actor["tenant"]]
    if term := fold(q.strip()):
        clause += " AND (instr(fold(l.name),?)>0 OR instr(fold(x.serial),?)>0)"
        params.extend((term, term))
    # Within a calendar day order by immutable id, not by UTC timestamp.
    ordering = f" ORDER BY {SORT[sort]} {order}, x.id {order}"
    return clause, params, ordering


Selection = Annotated[tuple, Depends(selection)]


def present(row, actor):
    return {**dict(row), "local_time": local(row["issued_at"], actor["zone"]), "zone": actor["zone"]}


@app.get("/api/certificates")
def certificates(
    actor: Actor,
    query: Selection,
    page: int = Query(1, ge=1, le=100000000),
    size: int = Query(10, ge=1, le=100),
):
    clause, params, ordering = query
    with connection() as db:
        total = db.execute("SELECT count(*) " + clause, params).fetchone()[0]
        rows = db.execute(
            SELECT + clause + ordering + " LIMIT ? OFFSET ?", [*params, size, (page - 1) * size]
        )
        return {
            "items": [present(row, actor) for row in rows],
            "total": total,
            "page": page,
            "size": size,
            "tenant": actor["tenant"],
            "zone": actor["zone"],
        }


def csv_chunks(query):
    clause, params, ordering = query
    with connection() as db:
        rows = db.execute("SELECT l.name,c.title,x.serial,x.local_date " + clause + ordering, params)
        buffer = io.StringIO(newline="")
        writer = csv.writer(buffer)
        writer.writerow(("Learner name", "Course title", "Serial number", "Issue date"))
        yield buffer.getvalue()
        while batch := rows.fetchmany(1024):
            buffer.seek(0)
            buffer.truncate()
            writer.writerows(batch)
            yield buffer.getvalue()


@app.get("/api/certificates/export")
def export_csv(actor: Actor, query: Selection):
    return StreamingResponse(
        csv_chunks(query),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{actor["tenant"]}-certificates.csv"'},
    )


@app.get("/api/certificates/{cert_id}")
def detail(cert_id: int, actor: Actor):
    if not 0 < cert_id < 2**63:
        raise HTTPException(404, "Certificate not found.")
    with connection() as db:
        args = (actor["tenant"], cert_id)
        row = db.execute(SELECT + JOIN + " AND x.id=?", args).fetchone()
        if not row:
            raise HTTPException(404, "Certificate not found.")
        audit = db.execute(
            """SELECT actor,action,occurred_at FROM audit
                              WHERE tenant=? AND certificate_id=? ORDER BY id""",
            args,
        )
        return {
            **present(row, actor),
            "audit": [
                {**dict(event), "local_time": local(event["occurred_at"], actor["zone"])}
                for event in audit
            ],
        }


@app.post("/api/certificates/{cert_id}/revoke")
def revoke(cert_id: int, actor: Actor):
    if not 0 < cert_id < 2**63:
        raise HTTPException(404, "Certificate not found.")
    with connection(write=True) as db:
        args = (actor["tenant"], cert_id)
        changed = db.execute(
            """UPDATE certificates SET status='REVOKED'
                                WHERE tenant=? AND id=? AND status='ACTIVE'""",
            args,
        ).rowcount
        if changed:
            db.execute(
                """INSERT INTO audit(tenant,certificate_id,actor,action,occurred_at)
                          VALUES(?,?,?,'REVOKED',?)""",
                (*args, actor["email"], now()),
            )
        elif not db.execute("SELECT 1 FROM certificates WHERE tenant=? AND id=?", args).fetchone():
            raise HTTPException(404, "Certificate not found.")
        return {"status": "REVOKED", "changed": bool(changed)}


def issue_one(db, actor, course_id, row, stamp):
    if not row["complete"]:
        return {"status": "skipped", "reason": "Incomplete"}
    if row["existing"]:
        return {"status": "skipped", "reason": "Already certified"}
    serial = actor["tenant"][0] + "-" + stamp[:4] + "-" + uuid.uuid4().hex[:12].upper()
    db.execute("SAVEPOINT learner")
    try:
        cert_id = issue(
            db, actor["tenant"], actor["email"], course_id, row["id"], serial, stamp, actor["zone"]
        )
        return {"status": "issued", "serial": serial, "certificate_id": cert_id}
    except sqlite3.IntegrityError:
        db.execute("ROLLBACK TO learner")
        return {"status": "failed", "reason": "Certificate or audit constraint failed"}
    finally:
        db.execute("RELEASE learner")


PAGE_SIZE = 100
Key = Annotated[str, Header(min_length=1, max_length=128)]


def execute_course(db, actor, scope, request, course_id):
    """Walk a stable keyset. Finish each SELECT before modifying joined tables."""
    params = actor["tenant"], course_id
    if not db.execute("SELECT 1 FROM courses WHERE tenant=? AND id=?", params).fetchone():
        raise HTTPException(404, "Course not found.")
    stamp = now()
    counts = {"issued": 0, "skipped": 0, "failed": 0}
    last_id, page = 0, 0
    while True:
        learners = db.execute(
            """SELECT l.id,l.name,e.complete,x.id AS existing
            FROM enrollments e JOIN learners l ON (l.tenant,l.id)=(e.tenant,e.learner_id)
            LEFT JOIN certificates x ON (x.tenant,x.course_id,x.learner_id)=(e.tenant,e.course_id,e.learner_id)
            WHERE e.tenant=? AND e.course_id=? AND e.learner_id>?
            ORDER BY e.learner_id LIMIT ?""",
            (*params, last_id, PAGE_SIZE),
        ).fetchall()
        if not learners and page:
            break
        outcomes = []
        for row in learners:
            outcome = issue_one(db, actor, course_id, row, stamp)
            counts[outcome["status"]] += 1
            outcomes.append({"learner_id": row["id"], "learner": row["name"], **outcome})
            last_id = row["id"]
        page += 1
        db.execute(
            "INSERT INTO operation_pages VALUES(?,?,?,?,?)", (*scope, page, json.dumps(outcomes))
        )
        if len(learners) < PAGE_SIZE:
            break
    summary = {
        "operation_id": uuid.uuid4().hex,
        "course_id": course_id,
        "status": "completed",
        "counts": counts,
        "pages": page,
    }
    db.execute("INSERT INTO operations VALUES(?,?,?,?,?)", (*scope, request, json.dumps(summary)))
    return summary


def read_page(db, scope, summary, page):
    # Older databases stored the whole result in operations.result.
    if not 1 <= page <= summary.get("pages", 1):
        raise HTTPException(404, "Result page not found.")
    if "outcomes" in summary:
        return {**summary, "page": 1, "pages": 1}
    data = db.execute(
        """SELECT outcomes FROM operation_pages
                         WHERE tenant=? AND actor=? AND key=? AND page=?""",
        (*scope, page),
    ).fetchone()
    return {**summary, "page": page, "outcomes": json.loads(data[0])}


def stream_outcomes(scope, summary):
    # Each stored page is a JSON array. Join array interiors without rehydrating all rows.
    with connection() as db:
        chunks = db.execute(
            """SELECT outcomes FROM operation_pages
                              WHERE tenant=? AND actor=? AND key=? ORDER BY page""",
            scope,
        )
        yield json.dumps(summary)[:-1] + ', "outcomes":['
        for index, row in enumerate(chunks):
            yield ("," if index else "") + row[0][1:-1]
        yield "]}"


@app.get("/api/issue/result")
def operation_result(actor: Actor, idempotency_key: Key, page: int = Query(1, ge=1)):
    """Retrieve a committed result without starting an operation."""
    scope = actor["tenant"], actor["email"], idempotency_key
    with connection() as db:
        row = db.execute(
            "SELECT result FROM operations WHERE tenant=? AND actor=? AND key=?", scope
        ).fetchone()
        if not row:
            raise HTTPException(404, "Operation not found.")
        return read_page(db, scope, json.loads(row[0]), page)


@app.post("/api/issue")
def bulk_issue(
    actor: Actor,
    idempotency_key: Key,
    paged: bool = False,
    payload: Any = Body(default=None, examples=[{"course_id": 1}]),
):
    if not idempotency_key.strip():
        raise HTTPException(422, "Missing idempotency key.")
    scope = (actor["tenant"], actor["email"], idempotency_key)
    request = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    with connection(write=True) as db:
        prior = db.execute(
            "SELECT request,result FROM operations WHERE tenant=? AND actor=? AND key=?", scope
        ).fetchone()
        if prior:
            if prior["request"] != request:
                raise HTTPException(409, "This key already belongs to a different request.")
            summary = json.loads(prior["result"])
        else:
            if not isinstance(payload, dict):
                raise HTTPException(422, "Expected a JSON object with course_id.")
            course_id = payload.get("course_id")
            if set(payload) != {"course_id"} or type(course_id) is not int or not 0 < course_id < 2**63:
                raise HTTPException(422, "Provide only an integer course_id.")
            summary = execute_course(db, actor, scope, request, course_id)
        if paged or summary.get("pages", 1) == 1:
            if not paged and "outcomes" in summary:
                return summary
            return read_page(db, scope, summary, 1)
    return StreamingResponse(stream_outcomes(scope, summary), media_type="application/json")


app.mount("/", StaticFiles(directory=ROOT / "web", html=True), name="console")
