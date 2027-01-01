# Diagnosing the feed's prepared SQL plans

## Hypothesis (not a measured regression)

The Rust feed uses one cached SQL statement shape for a count and one for the
ordered page, regardless of filter combinations. The same optional-parameter
`OR` predicates represent an anonymous public feed, personalized public feed,
own/other-author pages, spatial bbox/polygon/radius filters, tags and free text.
PostgreSQL may replace a sequence of custom prepared plans with a generic
plan when estimated costs suggest reuse is beneficial. A generic plan does not
know the particular bound filters before execution, and may lose the advantage
of selective GIN/GiST or published-only indexes that a custom plan can exploit.
This matters only if **actual auto plan selection chooses generic plans** for
the relevant request mix; a forced-generic stress test is not proof of an
application bottleneck.

Other known costs are exact count, `OFFSET`, and the page-only
`post_json` function's indexed relationship counts/aggregates. This diagnostic
does not remove them, change pagination, precompute counters, alter stored data,
or change cache revision semantics. It is the feed endpoint's SQL including
author filters; it does not pretend to benchmark the separate single-profile
endpoint or the HTTP layer.

References: [PostgreSQL 16 PREPARE](https://www.postgresql.org/docs/16/sql-prepare.html),
[planner configuration / plan_cache_mode](https://www.postgresql.org/docs/16/runtime-config-query.html),
[EXPLAIN and timing/buffers](https://www.postgresql.org/docs/16/sql-explain.html).

## Run safely

From the repository root with Docker available:

```bash
python3 tests/benchmark_feed_sql.py --output tests/query-benchmark-results
```

The benchmark starts a uniquely named, resource-bounded
`postgis/postgis:16-3.5` Docker container matching the example. It has **no
network, no published ports, no external volume mounts, no application
credentials, no Compose dependency**. It applies the repository's real SQL
migrations and loads 60,000 deterministic synthetic posts plus 2,000 fake accounts,
media references, likes, bookmarks and comments. The fixture has inactive
authors, public/private statuses, timestamp ties, sparse tags/text, local
clusters, antimeridian points and null coordinates on private drafts/archives only; every
published fixture post has a valid WGS84 point. No media bytes or real
user data are required. The process removes only its own container and
anonymous volumes after the check.

Optional flags include `--posts 10000` (range 10,000–250,000),
`--repeats 3` (range 3–12) and `--skip-cold-restarts`. Default five warm
observations per measured case. The workflow can run independently from the
normal integration suite; manual or benchmark-file changes trigger it.
The report and raw plans are in `tests/query-benchmark-results/`.

## Correctness and measurement

- The script extracts the current `FILTER` and exact count/page statement
  shape from the Rust source and checks all parameter positions. A source
  shape change deliberately stops the probe for re-audit, rather than quietly
  measuring stale SQL. The report hashes the extracted read statements, not
  unrelated source/write-path changes.
- It executes all 19 result cases under `auto`, `force_generic_plan` and
  `force_custom_plan`, comparing every ordered post JSON value, count, pages,
  empty/deep pages, visibility, owner drafts, inactive authors, personalized
  like/bookmark flags, text escaping, tags, bbox/antimeridian, polygon and radius.
  Independent reference count predicates check the public/owner results.
  No API schema, auth guard, SQL predicates, PostGIS semantics or cache key
  changes are involved.
- Warm sessions explicitly reuse prepared COUNT and page statements after a
  representative broad-first mixed request warmup; queries are measured in
  deterministic shuffled order. `pg_prepared_statements` counters record whether
  each execution actually selected a custom or generic plan.
- `EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON, TIMING OFF, SUMMARY ON)` measures
  actual executor work and planning time, index and sequential scans, buffer
  hit/read and temp I/O. It avoids per-node clock overhead. Report separate
  count/page times and summed server-side planning + execution medians.
- The cold phase restarts only the disposable PostgreSQL process before each
  forced generic/custom pair of anonymous, bbox and rare-tag requests. New
  backend plans and shared buffers start empty (verify reported shared reads);
  OS/filesystem page cache is not cleared, so this is **shared-buffer cold**,
  not a disk-cold claim. The count warms buffers before the page, just like
  production. PostgreSQL auto initially chooses custom plans; forced generic
  cold is an intentionally diagnostic stress comparison.
- Timings are not HTTP latency and do not include cache hits, network traffic,
  serialization or SQLx round-trip cost. These are synthetic data, so no
  production-load improvement is inferred merely from a fixture result.

## Candidate only after evidence

A conservative next experiment is `SET LOCAL plan_cache_mode = force_custom_plan`
for **selective SQL cache misses only**, after existing visibility and canonical
filter validation, before the exact COUNT/page queries in their existing
REPEATABLE READ transaction. This preserves bind values, predicates, transaction
snapshot, privacy, pagination and cache key/revision. Do not apply globally:
custom planning may cost extra time and the prospective statement itself
adds a DB round trip. If auto already uses custom plans, forcing them achieves
little or nothing.

A runtime change is justified only when the actual auto plan counters and
repeatable measured selective improvement (including planning time) warrant
the additional work, and an API-level A/B confirms end-to-end benefit with no
regressions for broad, authenticated or geospatial requests. For example, look
for at least 15% plus 2 ms selective improvement across repeat runs, not a
single favorable run or forced-generic ceiling. Keep acceptance evidence on
the exact runtime commit. The supplied benchmark is diagnostic only and never
promotes an optimization or makes a performance claim automatically.
