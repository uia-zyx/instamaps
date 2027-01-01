"""Loop freshness probe without invoking expensive database/queue collectors."""
import math
import sys
import time
from urllib.parse import urlencode
from urllib.request import urlopen

METRIC = 'instamaps_last_loop_timestamp_seconds'


def is_ready(port: int, limit: int) -> bool:
    # prometheus-client's named restricted registry selects only this gauge.
    # A full /metrics scrape would query all event rows at every readiness tick.
    query = urlencode({'name[]': METRIC})
    try:
        with urlopen(f'http://127.0.0.1:{port}/metrics?{query}', timeout=3) as response:
            data = response.read(16 * 1024 + 1)
        if len(data) > 16 * 1024:
            return False
        for row in data.decode().splitlines():
            if row.startswith(METRIC + ' '):
                stamp = float(row.split()[-1])
                return math.isfinite(stamp) and 0 <= time.time() - stamp <= limit
    except (OSError, ValueError):
        return False
    return False


if __name__ == '__main__':
    sys.exit(0 if is_ready(int(sys.argv[1]), int(sys.argv[2])) else 1)
