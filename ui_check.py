"""Disposable same-origin browser tests. Never attach these routes to the normal app."""

import tempfile
from pathlib import Path

import uvicorn
from fastapi import FastAPI
from fastapi.responses import FileResponse

import database as d
from app import app


def main(port):
    tests = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)

    @tests.get("/checks")
    def check_runner():
        return FileResponse(d.ROOT / "tests" / "browser.html")

    @tests.get("/checks.js")
    def check_suite():
        return FileResponse(d.ROOT / "tests" / "browser.js")

    @tests.post("/checks/large")
    def large():
        d.generate()
        return {"ready": True}

    tests.mount("/", app)
    with tempfile.TemporaryDirectory() as directory:
        d.DB = Path(directory) / "browser.sqlite3"
        d.initialize()
        with d.connection(write=True) as db:
            db.execute("INSERT INTO courses VALUES(4,'East','Page boundary')")
            db.executemany(
                "INSERT INTO learners VALUES(?,'East',?)",
                ((i, f"Page learner {i}") for i in range(500, 601)),
            )
            db.execute(
                "INSERT INTO enrollments SELECT 'East',4,id,1 FROM learners WHERE id BETWEEN 500 AND 600"
            )
        print(
            f"Open http://127.0.0.1:{port}/checks and select Run checks. Restart for a fresh fixture."
        )
        uvicorn.run(tests, host="127.0.0.1", port=port, access_log=False)
