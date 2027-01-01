#!/usr/bin/env python3
"""Bounded HTTP load smoke. Reports observed local/CI latency; not a capacity claim."""
import concurrent.futures
import json
import os
import statistics
import time
import urllib.request

BASE = os.getenv('INSTAMAPS_TEST_URL', 'http://127.0.0.1:8080').rstrip('/')


def one(_):
    start = time.perf_counter()
    with urllib.request.urlopen(BASE + '/api/v1/posts?offset=0&limit=20', timeout=20) as r:
        data = json.load(r)
        assert r.status == 200 and isinstance(data['posts'], list)
    return (time.perf_counter() - start) * 1000


for concurrency in (1, 4, 8, 16):
    start = time.perf_counter()
    with concurrent.futures.ThreadPoolExecutor(max_workers=concurrency) as pool:
        samples = sorted(pool.map(one, range(64)))
    elapsed = time.perf_counter() - start
    print(json.dumps({'concurrency': concurrency, 'requests': len(samples), 'errors': 0,
                      'rps': round(len(samples)/elapsed, 2), 'p50_ms': round(statistics.median(samples), 2),
                      'p95_ms': round(samples[60], 2), 'max_ms': round(samples[-1], 2)}))
