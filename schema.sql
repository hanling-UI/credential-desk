CREATE TABLE IF NOT EXISTS tenants (
    id TEXT PRIMARY KEY, zone TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS admins (
    email TEXT PRIMARY KEY, tenant TEXT NOT NULL REFERENCES tenants
);
CREATE UNIQUE INDEX IF NOT EXISTS admin_scope ON admins(tenant,email);
CREATE TABLE IF NOT EXISTS courses (
    id INTEGER PRIMARY KEY, tenant TEXT NOT NULL REFERENCES tenants, title TEXT NOT NULL,
    UNIQUE(tenant,id)
);
CREATE TABLE IF NOT EXISTS learners (
    id INTEGER PRIMARY KEY, tenant TEXT NOT NULL REFERENCES tenants, name TEXT NOT NULL,
    UNIQUE(tenant,id)
);
CREATE TABLE IF NOT EXISTS enrollments (
    tenant TEXT NOT NULL, course_id INTEGER NOT NULL, learner_id INTEGER NOT NULL,
    complete INTEGER NOT NULL CHECK(complete IN (0,1)),
    PRIMARY KEY(tenant,course_id,learner_id),
    FOREIGN KEY(tenant,course_id) REFERENCES courses(tenant,id),
    FOREIGN KEY(tenant,learner_id) REFERENCES learners(tenant,id)
);
CREATE TABLE IF NOT EXISTS certificates (
    id INTEGER PRIMARY KEY, serial TEXT UNIQUE NOT NULL,
    tenant TEXT NOT NULL, course_id INTEGER NOT NULL, learner_id INTEGER NOT NULL,
    issued_at TEXT NOT NULL, local_date TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'ACTIVE' CHECK(status IN ('ACTIVE','REVOKED')),
    UNIQUE(tenant,course_id,learner_id), UNIQUE(tenant,id),
    FOREIGN KEY(tenant,course_id,learner_id) REFERENCES enrollments
);
CREATE INDEX IF NOT EXISTS by_date ON certificates(tenant,local_date,id);
CREATE TABLE IF NOT EXISTS operations (
    tenant TEXT NOT NULL, actor TEXT NOT NULL REFERENCES admins,
    key TEXT NOT NULL, request TEXT NOT NULL, result TEXT NOT NULL,
    PRIMARY KEY(tenant,actor,key),
    FOREIGN KEY(tenant,actor) REFERENCES admins(tenant,email)
);
-- Pages and summary become visible together at commit, even for a large course.
CREATE TABLE IF NOT EXISTS operation_pages (
    tenant TEXT NOT NULL, actor TEXT NOT NULL, key TEXT NOT NULL,
    page INTEGER NOT NULL CHECK(page >= 1), outcomes TEXT NOT NULL,
    PRIMARY KEY(tenant,actor,key,page),
    FOREIGN KEY(tenant,actor,key) REFERENCES operations(tenant,actor,key)
        ON DELETE CASCADE DEFERRABLE INITIALLY DEFERRED
) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS audit (
    id INTEGER PRIMARY KEY, tenant TEXT NOT NULL, certificate_id INTEGER NOT NULL,
    actor TEXT NOT NULL REFERENCES admins, action TEXT NOT NULL CHECK(action IN ('ISSUED','REVOKED')),
    occurred_at TEXT NOT NULL, UNIQUE(tenant,certificate_id,action),
    FOREIGN KEY(tenant,certificate_id) REFERENCES certificates(tenant,id),
    FOREIGN KEY(tenant,actor) REFERENCES admins(tenant,email)
);
