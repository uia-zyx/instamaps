#!/usr/bin/env python3
"""Bounded public-feed HTTP load smoke; run only against your own test deployment."""
import argparse
from collections import Counter
import concurrent.futures
import json
import math
import os
import statistics
import time
import urllib.error
import urllib.parse
import urllib.request


def one(base):
    start = time.perf_counter()
    error = None
    try:
        with urllib.request.urlopen(base + '/api/v1/posts?offset=0&limit=20', timeout=20) as r:
            data = json.loads(r.read(4 * 1024 * 1024 + 1))
            if r.status != 200 or not isinstance(data.get('posts'), list):
                error = 'invalid_response'
    except urllib.error.HTTPError as exc:
        error = 'http_' + str(exc.code)
    except (OSError, ValueError, AttributeError):
        error = 'transport_or_format'
    return (time.perf_counter() - start) * 1000, error


def measure(base, concurrency, n):
    start = time.perf_counter()
    with concurrent.futures.ThreadPoolExecutor(max_workers=concurrency) as pool:
        results = list(pool.map(one, [base] * n))
    elapsed = time.perf_counter() - start
    good = sorted(ms for ms, error in results if error is None)
    errors = Counter(error for _, error in results if error is not None)
    return {
        'concurrency': concurrency, 'requests': n, 'errors': sum(errors.values()),
        'error_classes': dict(errors), 'successful_rps': round(len(good) / elapsed, 2),
        'rps': round(n / elapsed, 2),
        'p50_ms': round(statistics.median(good), 2) if good else None,
        'p95_ms': round(good[math.ceil(.95 * len(good)) - 1], 2) if good else None,
        'max_ms': round(good[-1], 2) if good else None,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--base', default=os.getenv('INSTAMAPS_TEST_URL', 'http://127.0.0.1:8080'))
    parser.add_argument('--concurrency', type=int, nargs='+', default=[1, 4, 8, 16])
    parser.add_argument('--requests', type=int, default=64)
    parser.add_argument('--max-error-rate', type=float, default=0.0)
    args = parser.parse_args()
    base = args.base.rstrip('/')
    url = urllib.parse.urlsplit(base)
    if url.scheme not in ('http', 'https') or not url.hostname or url.path or url.query or url.fragment or url.username or url.password:
        parser.error('base must be an HTTP(S) origin without userinfo, path or query')
    if not 1 <= args.requests <= 4096 or not 1 <= len(args.concurrency) <= 8 or any(not 1 <= n <= min(128, args.requests) for n in args.concurrency) or not 0 <= args.max_error_rate <= 1:
        parser.error('bounded test: requests 1..4096; up to 8 concurrency levels of 1..min(128, requests); error rate 0..1')
    healthy = True
    for level in args.concurrency:
        result = measure(base, level, args.requests)
        print(json.dumps(result), flush=True)
        healthy = healthy and result['errors'] / result['requests'] <= args.max_error_rate
    return 0 if healthy else 1


if __name__ == '__main__':
    raise SystemExit(main())
