# Credential Desk

A two-tenant certificate console built with Vue 3.5.22, FastAPI and SQLite. It runs on loopback and serves its own front end. The [written answers](written-answers.md), [decision log](ai/decision-log.md) and [verification output](ai/verification.txt) are included.

## Start

From the repository root, with Python 3.11+ and the standard venv and pip modules, run

```sh
python run.py
```

Open [the console](http://127.0.0.1:8000/) or [the API explorer](http://127.0.0.1:8000/docs). Use `python3` if required by your system. The launcher reuses matching dependencies or creates a local `.venv` and installs [the pinned packages](requirements.txt) from the configured Python package index. The first installation needs package access. Vue and its MIT license ship in `web/`. No Node build is needed. Stop the server with Ctrl+C. Set `PORT` to override 8000.

The first launch seeds 15 certificates per tenant in `data/console.sqlite3`. Restarting preserves changes. Point `CERT_DB` at an unused file for a fresh fixture. The demo trusts a caller-selected actor. Keep it on localhost.

| UI account / HTTP X-Actor | Tenant | Time zone | Safety 101 | Alex Lee certificate ID |
|---|---|---|---:|---:|
| alice@east.test | East | Australia/Sydney | 1 | 1 |
| bob@west.test | West | Australia/Perth | 101 | 16 |

Select an actor at the top right. Click a learner for details and activity. Use the table headings or sort menu. Export includes all matching pages. **Bulk issue** previews eligibility and displays the outcome of every enrollment. If the response is lost, retry within the same dialog to reuse its key.

## Verify

```sh
python run.py --verify
```

This starts a real HTTP server on a free loopback port, uses a fresh temporary database, and exits nonzero on any failed check. It works while the console is open. [The test code](verify.py) includes exact requests, assertions on persisted rows and an independent CSV oracle. Python 3.12.10 on Windows was used for the recorded run. It also tested isolated audit failure and six simultaneous **different** keys.

For the large interactive dataset stop the normal server and run `python run.py --large`. With `CERT_DB` unset this creates or reuses **data/large.sqlite3**, leaving the normal fixture untouched. To generate only, use `python database.py --large` in a Python environment with the dependencies. The large fixture adds 100,000 East certificates to the original 15. A search for `Benchmark` selects exactly those 100,000 rows. An explicit `CERT_DB` overrides both defaults.

## HTTP contract

Send `X-Actor` on every API request. Unknown or missing actors receive 401. Actor scope is resolved from the database. A query parameter cannot select another tenant.

| Method and path | Input and result |
|---|---|
| GET /api/courses | Tenant courses with enrolled and eligible counts |
| GET /api/certificates | Optional `q`, `sort`, `order`, `page` (1-based), `size` (1–100, default 10). Returns `items` and `total`. |
| GET /api/certificates/export | Same search and order, no pagination. UTF-8 CSV with learner, course, serial and local issue date. |
| GET /api/certificates/{id} | Certificate, UTC timestamp, local time, zone and audit history |
| POST /api/issue | JSON `{"course_id":1}` and `Idempotency-Key` (1–128 characters). Returns one operation ID, counts and outcomes. |
| POST /api/certificates/{id}/revoke | No body required. Returns status and whether it changed. |

Search is a literal substring of learner or serial, case-insensitive for ASCII. Sort by `date` (default), `learner`, `course`, `serial` or `status` with `order=asc` or `desc` (default). The final tie-breaker is certificate ID in the same direction. Date means tenant calendar day. The time shown beside it is informational. A certificate remains in search and CSV after revocation.

For example, in PowerShell

```powershell
$api = 'http://127.0.0.1:8000/api'
$alice = @{ 'X-Actor' = 'alice@east.test'; 'Idempotency-Key' = 'safety-01' }
$bob = @{ 'X-Actor' = 'bob@west.test'; 'Idempotency-Key' = 'safety-01' }
Invoke-RestMethod "$api/certificates?q=alex" -Headers $alice
Invoke-RestMethod "$api/issue" -Method Post -Headers $alice -ContentType 'application/json' -Body '{"course_id":1}'
Invoke-RestMethod "$api/certificates/1" -Headers $alice
```

## Acceptance walkthrough

Use a fresh fixture. A2, A3 and A4 refer to the same initial Safety 101 operation. The command above is a convenient way to run it.

| Case | Reproduction and expected result |
|---|---|
| A1 | As Bob, search list and export for `E-2026` and try `?tenant=East`. No East results. GET certificate 1, POST its revoke endpoint and POST course 1 with a new key. All three return 404. The automated test compares counts of certificates, audit and operations before and after. |
| A2 | Repeat the sample POST with the same key. Compare the whole JSON including the operation ID and serials. Run verification for a synchronized 12-client cold start followed by a sequential replay. It checks one operation, two new certificates and one issuance event per new certificate. |
| A3 | Reuse that key with course 2, then add an extra field to the original body. Both return 409. Send the original payload again to retrieve the unchanged result. |
| A4 | Inspect A2 or use Bulk issue on a fresh East fixture. Jordan Park and Noah Williams receive certificates. Mia Chen is incomplete. Alex Lee and Amelia Tran already have certificates. A new key skips all five on the next run. |
| A5 | Search Alex Lee in both accounts and open details. Both timestamps are `2026-01-10T13:30:00Z`. Sydney shows `2026-01-11 00:30`, Perth `2026-01-10 21:30`. Export each filtered list and check dates. Toggle Issued to sort by date, then ID. |
| A6 | Run the large fixture. Search `Benchmark`, choose Learner A–Z and export twice. During the first export request the list with the same filters. The automated test pauses consumption after the CSV header, requests the list, compares all four fields of every row against the fixture formula and checks equal hashes. Each of 2,000 names occurs 50 times. Both exports must finish within 60 seconds each. |
| A7 | As Alice open certificate 1 and confirm revocation. POST `/api/certificates/1/revoke` again. The repeat returns `changed=false`, and details contain one issuance and one revocation. |

## Design and limits

- Composite foreign keys bind courses, learners, enrollments and certificates to a tenant. The unique enrollment certificate survives revocation. Reissuing a revoked certificate is outside this demo.
- SQLite `BEGIN IMMEDIATE` serializes writers before the replay lookup. The normalized request, response, certificate and audit changes commit together. A learner savepoint rolls back a constraint failure without losing other outcomes. A database-wide failure aborts the operation. Keys are scoped by tenant and actor and persist without expiration.
- Local dates are materialized at issue time using IANA rules. Zones are fixed in the fixture. Changing a tenant zone would require an explicit historical-date policy and possibly a backfill.
- List and export share a parameterized filter and allowlisted sort. Each export holds a read snapshot under WAL and fetches 1,024 rows per batch. SQLite can use temporary sort space. The browser buffers the downloaded Blob. Very long readers can delay WAL checkpoints.
- Writes are synchronous with one SQLite writer, a 30-second lock wait and an in-memory outcomes list. The 100k target is for export. Large issuance jobs, unbounded replay storage, full Unicode case folding and authenticated access would need additional work for production. The fixture has no untrusted user-entered spreadsheet cells.
- The recorded checks used existing Python packages. A clean source extraction was tested. Installation from an empty package cache depends on external index availability. No hosted repository or email submission is part of this local package.

## Review materials

See [session index](ai/session-index.csv), [evidence scope](ai/completeness.md) and [decision log](ai/decision-log.md). For the accompanying Git bundle, run `git clone credential-desk.bundle credential-desk` and then `git -C credential-desk rev-parse HEAD`. The source ZIP contains the same tracked files without Git metadata.
