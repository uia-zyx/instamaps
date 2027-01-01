# Feed SQL diagnostic — 1 January 2027

Measured in the [isolated PostGIS CI run 53127682318](https://github.com/uia-zyx/instamaps/actions/runs/53127682318) at commit `5f691df3678869c751d3cfe9e65c461ba4455b98`. Ubuntu runner, CPU limit 2, memory 2 GiB, PostgreSQL 16.9 / PostGIS 3.5.2, 60,000 synthetic posts and 2,000 fixture accounts. All 19 scenario outputs, visibility, ordering and personalized JSON were equal across plan modes.

| Scenario | Auto, count + page p50 | Forced custom p50 | Forced generic p50 |
|---|---:|---:|---:|
| Anonymous feed | 14.851 ms | 15.013 ms | 3350.110 ms |
| Authenticated feed | 14.889 ms | 14.940 ms | 3356.813 ms |
| Own profile | 4.564 ms | 4.560 ms | 675.369 ms |
| Geographic bbox | 4.059 ms | 4.080 ms | 700.205 ms |
| Rare tag | 4.514 ms | 4.541 ms | 843.517 ms |
| Deep offset (10,000) | 578.047 ms | 590.323 ms | 3928.898 ms |

**Decision:** leave PostgreSQL automatic plan selection unchanged. It actually used zero generic plans in the sampled mixed workload; forcing custom did not produce a material benefit. Do not interpret the deliberately poor forced generic stress result as a current production slowdown.

The measured deep-offset page took about 566 ms within the database, versus count around 12 ms. Its plan ran 10,020 input rows through a nested loop below the limit, 277,953 shared buffer hits. The next controlled experiment moves JSON hydration after a materialized ID window, without changing filters, visibility, ordering, count or cursor. See `tests/benchmark_feed_page_slice.py`.

Numbers exclude API serialization, Redis and network; not a production capacity estimate.

## Paired page hydration experiment

[Actual CI run 53128772294](https://github.com/uia-zyx/instamaps/actions/runs/53128772294), commit `308d2e7a612e0a406936bff9d0dd130bf74d8d11`: 19 scenarios exactly equivalent across all plan modes; 5 warm paired samples per case.

| Page scenario | Existing p50 | Slice IDs first p50 |
|---|---:|---:|
| Anonymous first page | 1.518 ms | 1.646 ms |
| Authenticated first page | 1.431 ms | 1.463 ms |
| Own profile | 1.504 ms | 1.475 ms |
| Bbox | 2.126 ms | 2.095 ms |
| Rare tag | 1.875 ms | 1.885 ms |
| Deep offset 10,000 | **346.982 ms** | **6.221 ms** |

At the tested deep offset this is **98.2% less database page time (~55.8×)**. Shallow pages show no material benefit, so activate the deferred hydration only for offsets ≥10,000. The original shallow SQL, filter parameters, cache keys, count and result semantics remain unchanged. Actual HTTP regression tests are included (empty deep page retains identical count and total pages). These are isolated database timings, not end-to-end production speed.
