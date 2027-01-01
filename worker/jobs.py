"""Celery processing. Database row locks make re-delivered tasks harmless."""
from __future__ import annotations

import os
import time
from pathlib import Path
from celery import Celery, signals
from psycopg.types.json import Jsonb
from db import connect, ensure_schema
from domain import analyze_media, parse_event, EVENT_TYPES
from metrics import ACTIVE_JOBS, JOB_OUTCOMES, JOB_DURATION, LAST_LOOP, start_metrics
import json

app = Celery('instamaps', broker=os.environ.get('CELERY_BROKER_URL','redis://redis:6379/0'))
app.conf.update(task_serializer='json', accept_content=['json'], result_serializer='json',
                task_ignore_result=True, task_acks_late=True, task_reject_on_worker_lost=True,
                worker_prefetch_multiplier=1, task_default_queue='instamaps',
                broker_connection_retry_on_startup=True, broker_connection_timeout=5,
                broker_transport_options={'visibility_timeout': 3600, 'socket_timeout':5, 'socket_connect_timeout':5},
                task_publish_retry_policy={'max_retries':3,'interval_start':0,'interval_step':.5,'interval_max':1})

@signals.worker_ready.connect
def metrics_ready(**_):
    ensure_schema()
    start_metrics(9102)


def project_post(db, post_id: int) -> dict:
    # Read the latest state, never replay stale content. Hold the row lock until projection commit.
    row = db.execute('SELECT status FROM instamaps_v3.posts WHERE id=%s FOR UPDATE',(post_id,)).fetchone()
    if row is None or row['status'] != 'published':
        db.execute('DELETE FROM public.instamaps_post_index WHERE post_id=%s',(post_id,))
        return {'indexed':False}
    db.execute("""
        INSERT INTO public.instamaps_post_index(post_id,search_document,tags,updated_at)
        SELECT id, setweight(to_tsvector('simple',coalesce(title,'')),'A') ||
            setweight(to_tsvector('simple',coalesce(array_to_string(tags,' '),'')),'A') ||
            setweight(to_tsvector('simple',coalesce(description,'') || ' ' || coalesce(place_name,'') || ' ' || coalesce(category,'')),'B'),
            coalesce(tags,'{}'::text[]),now()
        FROM instamaps_v3.posts WHERE id=%s
        ON CONFLICT(post_id) DO UPDATE SET search_document=excluded.search_document,tags=excluded.tags,updated_at=now()
    """, (post_id,))
    return {'indexed':True}


def run_job(event_id: str) -> tuple[str,str,int]:
    with connect() as db:
        row = db.execute('SELECT * FROM public.instamaps_event_jobs WHERE event_id=%s FOR UPDATE',(event_id,)).fetchone()
        if row is None:
            # Dispatcher writes receipt before sending the task; missing receipt is an infra problem.
            raise RuntimeError('Missing event receipt')
        kind = row['event_type']
        if row['status'] in {'succeeded','failed'}:
            return kind,'duplicate',row['attempts']
        attempt = row['attempts'] + 1
        try:
            with db.transaction():
                payload = parse_event(json.dumps(row['payload']).encode())
                result = analyze_media(Path(os.environ.get('MEDIA_DIR','/data/media')),payload) if kind == 'media.uploaded' else project_post(db,payload['post_id'])
        except Exception as exc:
            # Retain only class, not file paths, tokens, SQL, or photo data.
            status = 'failed' if attempt >= 5 else 'retrying'
            db.execute("""UPDATE public.instamaps_event_jobs SET status=%s,attempts=%s,last_error=%s,updated_at=now(),
                completed_at=CASE WHEN %s='failed' THEN now() ELSE NULL END WHERE event_id=%s""",
                (status,attempt,type(exc).__name__[:100],status,event_id))
            return kind,status,attempt
        db.execute("""UPDATE public.instamaps_event_jobs SET status='succeeded',attempts=%s,result=%s,last_error=NULL,
            updated_at=now(),completed_at=now() WHERE event_id=%s""",(attempt,Jsonb(result),event_id))
        return kind,'succeeded',attempt


@app.task(bind=True, name='instamaps.process_event', max_retries=None)
def process_event(self,event_id: str):
    start = time.monotonic()
    with ACTIVE_JOBS.track_inprogress():
        try:
            kind,outcome,attempt = run_job(event_id)
        except Exception as exc:
            JOB_OUTCOMES.labels('unknown','infrastructure_retry').inc()
            raise self.retry(exc=RuntimeError(type(exc).__name__),countdown=min(60,2**min(self.request.retries+1,6)))
        finally:
            LAST_LOOP.set(time.time())
        metric_type = kind if kind in EVENT_TYPES else 'unknown'
        JOB_OUTCOMES.labels(metric_type,outcome).inc()
        JOB_DURATION.labels(metric_type).observe(time.monotonic()-start)
        if outcome == 'retrying':
            raise self.retry(exc=RuntimeError('Transient event processing error'),countdown=min(60,2**attempt))
        return outcome
