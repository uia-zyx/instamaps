"""Loop freshness probe for the publisher and dispatcher (not just process existence)."""
from urllib.request import urlopen
import sys
import time

port = int(sys.argv[1])
limit = int(sys.argv[2])
with urlopen(f'http://127.0.0.1:{port}/metrics',timeout=3) as response:
    body = response.read(2_000_000).decode()
for row in body.splitlines():
    if row.startswith('instamaps_last_loop_timestamp_seconds '):
        if time.time() - float(row.split()[-1]) <= limit:
            sys.exit(0)
sys.exit(1)
