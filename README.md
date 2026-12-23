# Credential Desk

A two-tenant certificate console built with Vue 3.5.22, FastAPI and SQLite. It runs on loopback and serves its own front end. The [written answers](written-answers.md), [decision log](ai/decision-log.md) and [verification output](ai/verification.txt) are included.

## Start

From the repository root, with Python 3.11+ and the standard venv and pip modules, run

```sh
python run.py
```

Open [the console](http://127.0.0.1:8000/) or [the API explorer](http://127.0.0.1:8000/docs). Use `python3` if required by your system. The launcher reuses matching direct dependencies or creates a local `.venv` and installs [the requirements](requirements.txt) with [tested dependency constraints](constraints.txt). A first installation needs package index access. Vue and its MIT license ship in `web/`. No Node build is needed. Stop the server with Ctrl+C. Set `PORT` to override 8000.

The first launch seeds 15 certificates per tenant in `data/console.sqlite3`. Restarting preserves changes. Point `CERT_DB` at an unused file for a fresh fixture. The demo trusts a caller-selected actor. Keep it on localhost.

| UI account / HTTP X-Actor | Tenant | Time zone | Safety 101 | Alex Lee certificate ID |
|---|---|---|---:|---:|
| alice@east.test | East | Australia/Sydney | 1 | 1 |
| bob@west.test | West | Australia/Perth | 101 | 16 |

Select an actor at the top right. Click a learner for details and activity. Use the table headings or sort menu. Export includes all matching pages. **Bulk issue** previews eligibility and displays the outcome of every enrollment.

**Recover a lost response.** Return to the same actor in the same browser tab, even after refreshing. Select **Recover result**. The client looks up the committed operation first. If there is no result yet, use **Retry same request**. The tab retains only pending keys by actor and course. If session storage is unavailable the fallback lasts until page reload. Closing a tab can discard pending keys. The database still prevents duplicate issuance.

## Verify

```sh
python run.py --verify
```

The [verification suite](verify.py) runs [six unit tests](tests/test_units.py), starts a real HTTP server on a free loopback port and creates a temporary database. It exits nonzero on failure and can run alongside the console. Tests include an independent CSV oracle, 20-way races, a fresh process reading committed state, real lock contention, injected database failures, page boundaries and a 100,000-outcome replay. The injected 500 and 503 responses are expected. The suite verifies that both errors leave the operation retryable.

**Optional browser suite.** Run `python run.py --ui-check`, open [the browser checks](http://127.0.0.1:8128/checks) and select **Run checks**. The [runner](tests/browser.js) drives the rendered Vue app. It drops a response after a real commit, reloads the page and counts submissions during recovery. The test server uses its own temporary database and test-only routes. Restart it and reload the page for another run. The file picker and disk destination are simulated for the large export test.

For the large interactive dataset stop the normal server and run `python run.py --large`. With `CERT_DB` unset this creates or reuses **data/large.sqlite3**, leaving the normal fixture untouched. To generate only, use `python database.py --large` in a Python environment with the dependencies. The large fixture adds 100,000 East certificates to the original 15. A search for `Benchmark` selects exactly those 100,000 rows. An explicit `CERT_DB` overrides both defaults.

## HTTP contract

Send `X-Actor` on every API request. Unknown or missing actors receive 401. Actor scope is resolved from the database. A query parameter cannot select another tenant.

| Method and path | Input and result |
|---|---|
| GET /api/courses | Tenant courses with enrolled and eligible counts |
| GET /api/certificates | Optional `q`, `sort`, `order`, `page` (1-based), `size` (1–100, default 10). Returns `items` and `total`. |
| GET /api/certificates/export | Same search and order, no pagination. UTF-8 CSV with learner, course, serial and local issue date. |
| GET /api/certificates/{id} | Certificate, UTC timestamp, local time, zone and audit history |
| POST /api/issue | JSON `{"course_id":1}` and `Idempotency-Key` (1–128 characters). Returns one operation ID, counts and all outcomes. The UI uses `?paged=true` to retrieve just the first 100 outcomes. |
| GET /api/issue/result | Same actor and key headers. Pass `?page=2` for the next 100 outcomes. Unknown operations, other actors' results and missing pages return 404. This request cannot issue certificates. |
| POST /api/certificates/{id}/revoke | No body required. Returns status and whether it changed. |

Search matches a literal substring of learner or serial. Both operands use Unicode NFC normalization and case folding. Accents remain significant. Sort by `date` (default), `learner`, `course`, `serial` or `status` with `order=asc` or `desc` (default). Certificate ID breaks ties in the same direction. Date means tenant calendar day. The time shown beside it is informational. Revoked certificates remain in search and CSV.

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
- List and export share a parameterized filter and allowlisted sort. Each export holds a read snapshot under WAL and fetches 1,024 rows per batch. The A6 test observes that the server iterator is still active after the list responds. SQLite can use temporary sort space. Long readers can delay WAL checkpoints. Normal downloads buffer a Blob. For 10,000+ matches, browsers with a native save picker also offer direct streaming to a selected file.
- SQLite has a single writer. A 30-second lock timeout returns 503 with a Retry-After header. Other database errors before response streaming return a generic 500 and a reference for log lookup. An interrupted stream must be downloaded again.
- The server processes 100 enrollments at a time inside one transaction. It stores each page and a summary, then streams full results for unpaged requests. This bounds Python batch memory. Long operations still hold the writer lock. The result archive has no automatic expiry. A production deployment would need a retention agreement, authenticated actors and a policy for untrusted spreadsheet cells.
- Use a new database for assessment. Older demo files can replay their existing inline results. New table constraints do not retrofit existing SQLite tables. No hosted repository or email delivery is included in the local archive.

## Review materials

See [session index](ai/session-index.csv), [evidence scope](ai/completeness.md) and [decision log](ai/decision-log.md). From the unpacked submission directory, run `git clone credential-desk.bundle review` and then `git -C review rev-parse HEAD`. Compare the output with `HEAD.txt`. The adjacent `credential-desk/` directory contains the tracked files for immediate use.
