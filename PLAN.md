# Certificate console — implementation plan

Start with the two-tenant fixture and HTTP invariants. Keep UI and API on the same origin, backed by SQLite in WAL mode. Resolve scope from a seeded actor. Use database constraints as well as scoped queries. Serialize write decisions in a transaction; store the original response with the operation. Generate CSV with a stable tie-breaker and a separate read connection.

1. Implement and exercise A1–A5 and A7 against isolated fixtures.
2. Exercise A6 over HTTP with a separate dataset, a live list request and two CSV comparisons.
3. Connect the Vue console, verify in a browser, document startup, risks and evidence.
4. Include the requested AI-assisted written responses and disclose the exception to the assessment rules.
