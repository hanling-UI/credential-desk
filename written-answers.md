# Technical answers

## 1. Renaming a column during a rolling deployment

There is no safe instant to apply the proposed migration. If I deploy the code first, new instances query a column that does not exist. If I migrate first, old instances and any rolled-back instances still refer to the dropped column. Even if both columns exist briefly, an old instance can change a name just after a backfill has copied it. A new instance would then return the previous name.

I would keep one authoritative value throughout each phase.

1. **Expand.** Add a nullable `full_name` with compatible type and collation. Keep `display_name` and its constraints intact. Test the DDL on a realistically sized table, bound the lock wait and defer the change if it would stall traffic.
2. **Deploy a bridge.** Keep reads on `display_name`. Have every writer update both columns in the same statement or transaction, including imports and background jobs. While old writers coexist, only the old column is authoritative. Wait for old processes and in-flight jobs to drain.
3. **Reconcile.** Backfill in small primary-key ranges using an in-database assignment from the current `display_name`. Repair *all* differences using a null-safe comparison. A pass over nulls alone misses rows changed by old writers. Avoid reading values into a script and writing them back later. Use row locks or a conditional update with retry if needed. Verify zero mismatches, shadow-read a sample, then validate the new constraints.
4. **Switch reads.** Gradually enable reads from `full_name` while continuing the atomic dual writes. Watch mismatch and error rates. I can switch reads back immediately. If rollback goes all the way to an old single-column writer, I first switch every reader back to `display_name` and repeat reconciliation before trying again.
5. **Contract later.** Keep both columns synchronized through the agreed rollback window. Once old readers and rollback builds are retired, relax any old constraint that would break new-only inserts, deploy new-only code and drain all bridge instances. Check reports, indexes and jobs for references before dropping the old column in a separate migration. From that point, a rollback target must itself work with the new schema. If arbitrary old binaries must remain deployable, I cannot drop the compatibility column yet.

My release test would run old and bridge writers against the same row during backfill, switch the read flag in both directions, then verify that the most recently committed name is visible after rollback.

## 2. Preventing stale reads after revocation

A five-second TTL starts when A fills the cache. A could pause for a minute, resume after B has committed and invalidated the key, then create a brand-new five-second window of incorrect answers. A second deletion after a delay would still be vulnerable to a longer pause.

For certificate details I would start with a primary database read. The lookup is by a single tenant and certificate ID, and the cost is predictable.

- **Read.** Bypass caches for status. Start a fresh statement against the authoritative primary for each request. Return the status read there and set `Cache-Control: no-store` on the assembled response. Remove any existing response-cache route before enabling the guarantee. If the primary is unavailable, return 503 rather than an unverified ACTIVE value.
- **Revoke.** Within a transaction, update the scoped row only if active and insert the audit event only if the update changed a row. Commit durably before returning success. A repeated request can return the existing revoked state.
- **Why it holds.** Assuming a strongly consistent primary, a read beginning after success takes its snapshot after the revocation commit. It cannot use A's snapshot, a lagging replica or a cached status. A read already in progress when B commits can still return the earlier state, which the stated requirement permits.

If assembling the rest of the detail is expensive, I would cache only immutable fields by tenant and certificate ID. I would compose the live status after fetching those fields. For mutable metadata I would fetch its version alongside status and include that version in the metadata cache key. A late fill can then populate only its own version. This still costs one small authoritative read.

To test the race, I would pause A after its database read, complete B, release A, then start C on a different instance. C must return REVOKED even if the old cache entry is present. I would repeat with the primary unavailable and expect an explicit error.

## 3. Keeping unrelated endpoints available

At 1,000 requests/s and 20 ms per downstream call, about 20 workers are busy on average before other work. When B slows down, 50 workers can be occupied within roughly 50 ms, before the first 100 ms timeout fires.

Assuming synchronous calls and three **additional** retries, one report holds a worker for about 400 ms even if every timeout is enforced precisely. That caps throughput at roughly 50 / 0.4 = 125 reports/s. With an unbounded queue, the backlog grows by about 875 requests/s. Other endpoints wait behind those reports. Up to four attempts per report multiply the offered work. The actual send rate is constrained by A's workers, and abandoned requests may still run for two seconds on B. Even removing retries leaves a capacity of only 500 reports/s at 100 ms.

I would bound the damage at admission, before a report can wait in the shared worker queue.

- Give reports a separate pool and outbound connection limit. For example, allow 30 concurrent reports and reserve 20 workers for other endpoints, then size both from measured latency and demand. Reject excess work immediately. A semaphore that blocks all 50 shared workers while they wait for a permit defeats the isolation.
- Give each report one end-to-end deadline including pool acquisition and network time. Propagate cancellation to B. Disable retries during saturation. For transient failures on an idempotent request, permit at most one jittered retry only within the remaining deadline and a small shared retry budget.
- Open a circuit breaker when the timeout rate crosses a threshold over a meaningful sample. Fail fast while open, allow a few probes after cooldown, and restore traffic gradually when latency recovers.

When B is unhealthy and there is no explicitly approved stale report, I would return **503 Service Unavailable** with a short `Retry-After` and a stable `report_unavailable` error code. A successful empty report would be misleading. I would inject two-second latency at the stated load and check unrelated endpoint p99 latency, pool occupancy, queue depth, attempts per report, rejection rate and recovery after B returns to normal.
