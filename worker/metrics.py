import time
import os
from prometheus_client import Counter, Gauge, Histogram, start_http_server
from prometheus_client.core import GaugeMetricFamily
from prometheus_client import REGISTRY
from db import connect

EVENTS_PUBLISHED = Counter('instamaps_outbox_published_total', 'Events confirmed by Kafka')
EVENTS_REPLAYED = Counter('instamaps_outbox_replayed_total', 'Confirmed Kafka replays of events without a receipt')
JOBS_RECOVERED = Counter('instamaps_dispatcher_recovered_total', 'Stale durable jobs re-enqueued to Celery')
OUTBOX_INVALID = Counter('instamaps_outbox_invalid_total', 'Invalid outbox rows quarantined before broker delivery')
PUBLISH_ERRORS = Counter('instamaps_outbox_publish_errors_total', 'Failed outbox publish iterations')
EVENTS_DISPATCHED = Counter('instamaps_dispatcher_enqueued_total', 'Successful Celery enqueue handoffs')
DISPATCH_ERRORS = Counter('instamaps_dispatcher_errors_total', 'Failed dispatcher iterations')
DEAD_LETTERS = Counter('instamaps_dispatcher_dead_letters_total', 'Invalid events durably quarantined')
JOB_OUTCOMES = Counter('instamaps_job_outcomes_total', 'Worker attempts by type and outcome', ['event_type','outcome'])
JOB_DURATION = Histogram('instamaps_job_duration_seconds', 'Worker processing duration by event type', ['event_type'], buckets=(.01,.05,.1,.25,.5,1,2.5,5,10,30))
ACTIVE_JOBS = Gauge('instamaps_worker_active_jobs', 'Currently executing Celery tasks')
LAST_LOOP = Gauge('instamaps_last_loop_timestamp_seconds', 'Unix timestamp of latest successful service loop')

class DatabaseCollector:
    """Authoritative DB state, including work surviving process restarts."""
    def collect(self):
        available = GaugeMetricFamily('instamaps_event_database_up','Can query event tables')
        try:
            with connect() as db:
                rows = db.execute("SELECT status, count(*) AS n FROM public.instamaps_event_jobs GROUP BY status").fetchall()
                pending = db.execute("SELECT count(*) AS n, COALESCE(EXTRACT(EPOCH FROM now() - min(created_at)),0) AS age FROM public.instamaps_outbox o WHERE published_at IS NULL AND NOT EXISTS(SELECT 1 FROM public.instamaps_outbox_invalid i WHERE i.event_id=o.id)").fetchone()
                missing = db.execute("""SELECT count(*) AS n, count(*) FILTER(WHERE r.replay_count>=3) AS exhausted
                    FROM public.instamaps_outbox o LEFT JOIN public.instamaps_outbox_reconcile r ON r.event_id=o.id
                    WHERE o.published_at < now()-interval '10 minutes' AND NOT EXISTS
                    (SELECT 1 FROM public.instamaps_event_jobs j WHERE j.event_id=o.id)
                    AND NOT EXISTS(SELECT 1 FROM public.instamaps_outbox_invalid i WHERE i.event_id=o.id)""").fetchone()
                invalid = db.execute("SELECT count(*) AS n FROM public.instamaps_event_dead_letters").fetchone()
                bad_outbox = db.execute("SELECT count(*) AS n FROM public.instamaps_outbox_invalid").fetchone()
            jobs = GaugeMetricFamily('instamaps_event_jobs', 'Durable jobs by current state', labels=['status'])
            counts = {r['status']:r['n'] for r in rows}
            for s in ('received','queued','retrying','succeeded','failed'):
                jobs.add_metric([s], counts.get(s,0))
            yield jobs
            yield GaugeMetricFamily('instamaps_outbox_pending','Unpublished rows',value=pending['n'])
            yield GaugeMetricFamily('instamaps_outbox_oldest_seconds','Oldest unpublished row age',value=max(0,float(pending['age'])))
            yield GaugeMetricFamily('instamaps_outbox_missing_receipt','Published rows older than grace without a receipt',value=missing['n'])
            yield GaugeMetricFamily('instamaps_outbox_replay_exhausted','Missing receipts with exhausted replay attempts',value=missing['exhausted'])
            yield GaugeMetricFamily('instamaps_outbox_quarantined','Durably quarantined invalid outbox rows',value=bad_outbox['n'])
            yield GaugeMetricFamily('instamaps_event_dead_letters','Durably quarantined input events',value=invalid['n'])
            available.add_metric([],1)
        except Exception:
            available.add_metric([],0)
        yield available


class QueueCollector:
    def collect(self):
        import redis
        available = GaugeMetricFamily('instamaps_celery_queue_up','Can read the actual Redis queue')
        client = None
        try:
            client = redis.Redis.from_url(os.environ.get('CELERY_BROKER_URL','redis://redis:6379/0'),socket_timeout=2,socket_connect_timeout=2)
            count = client.llen('instamaps')
            yield GaugeMetricFamily('instamaps_celery_ready_jobs','Ready messages in Celery Redis queue',value=count)
            available.add_metric([],1)
        except Exception:
            available.add_metric([],0)
        finally:
            if client is not None:
                client.close()
        yield available


def start_metrics(port: int, db_metrics: bool = False, queue_metrics: bool = False):
    if db_metrics:
        REGISTRY.register(DatabaseCollector())
    if queue_metrics:
        REGISTRY.register(QueueCollector())
    start_http_server(port, addr='0.0.0.0')
    LAST_LOOP.set(time.time())
