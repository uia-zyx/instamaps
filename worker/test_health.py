"""The readiness probe must not execute a database/queue-wide scrape."""
import time
import unittest
from prometheus_client import CollectorRegistry, Gauge, start_http_server
from prometheus_client.core import GaugeMetricFamily
from health import METRIC, is_ready


class ExpensiveCollector:
    def __init__(self):
        self.calls = 0

    def describe(self):
        yield GaugeMetricFamily('test_global_db_rows', 'Placeholder for full database scan')

    def collect(self):
        self.calls += 1
        yield GaugeMetricFamily('test_global_db_rows', 'Placeholder for full database scan', value=10)


class HealthTests(unittest.TestCase):
    def test_only_fresh_loop_gauge_collected(self):
        registry = CollectorRegistry(auto_describe=True)
        expensive = ExpensiveCollector()
        registry.register(expensive)
        loop = Gauge(METRIC, 'Loop timestamp', registry=registry)
        server, thread = start_http_server(0, addr='127.0.0.1', registry=registry)
        port = server.server_port
        try:
            self.assertFalse(is_ready(port, 45))
            loop.set(time.time())
            self.assertTrue(is_ready(port, 45))
            loop.set(time.time() - 46)
            self.assertFalse(is_ready(port, 45))
            loop.set(time.time() + 60)
            self.assertFalse(is_ready(port, 45))
            loop.set(float('nan'))
            self.assertFalse(is_ready(port, 45))
            self.assertEqual(expensive.calls, 0)
        finally:
            server.shutdown()
            server.server_close()
            thread.join(3)


if __name__ == '__main__':
    unittest.main()
