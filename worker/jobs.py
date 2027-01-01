"""Celery processing. Database row locks make re-delivered tasks harmless."""
from __future__ import annotations

import os
import logging
import re
import time
from pathlib import Path
from celery import Celery, signals
from psycopg.types.json import Jsonb
from db import connect, ensure_schema
from domain import analyze_media, parse_event, EVENT_TYPES
from media_processor import process_upload,cleanup_job,InvalidMedia,MediaBusy
from metrics import ACTIVE_JOBS, JOB_OUTCOMES, JOB_DURATION, LAST_LOOP, start_metrics
from telemetry import celery_trace_headers, configure_tracing, traceparent_from_headers, trace_span
import json

log=logging.getLogger('jobs')


class _PrivateCeleryLifecycle(logging.Filter):
    """Celery's lifecycle loggers include UUIDs/URLs/exception representations.

    Drop routine per-task noise; retain higher-severity operational signals with
    no interpolation, tracebacks, or dynamic values other than safe class names.
    Our own bounded job metrics and warnings remain enabled.
    """
    def filter(self,record):
        if record.levelno < logging.WARNING:
            return False
        kind=record.exc_info[0].__name__ if record.exc_info and record.exc_info[0] else 'unknown'
        if not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]{0,79}',kind):
            kind='unknown'
        record.msg='Celery lifecycle issue (details redacted): %s'
        record.args=(kind,)
        record.exc_info=None
        record.exc_text=None
        record.stack_info=None
        return True


def _configure_private_worker_logs():
    for name in ('celery.app.trace','celery.worker.strategy','celery.worker.request',
                 'celery.worker.consumer.connection','celery.worker.consumer.consumer',
                 'kombu.connection'):
        logger=logging.getLogger(name)
        if not any(isinstance(f,_PrivateCeleryLifecycle) for f in logger.filters):
            logger.addFilter(_PrivateCeleryLifecycle())


_configure_private_worker_logs()

app = Celery('instamaps', broker=os.environ.get('CELERY_BROKER_URL','redis://redis:6379/0'))
app.conf.update(task_serializer='json', accept_content=['json'], result_serializer='json',
                task_ignore_result=True, task_acks_late=True, task_reject_on_worker_lost=True,
                worker_prefetch_multiplier=1, task_default_queue='instamaps',
                broker_connection_retry_on_startup=True, broker_connection_timeout=5,
                broker_transport_options={'visibility_timeout': 3600, 'socket_timeout':5, 'socket_connect_timeout':5},
                task_publish_retry_policy={'max_retries':3,'interval_start':0,'interval_step':.5,'interval_max':1})

@signals.worker_ready.connect
def metrics_ready(**_):
    _configure_private_worker_logs()
    ensure_schema()
    start_metrics(9102)
    configure_tracing('instamaps-worker')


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
        upload_id=None
        try:
            with db.transaction():
                payload = parse_event(json.dumps(row['payload']).encode())
                if kind == 'media.process_requested':
                    upload_id=payload['job_id']
                    # Visible state is committed separately, while the event
                    # receipt lock prevents concurrent processing of this task.
                    with connect() as marker:
                        marker.execute("UPDATE instamaps_v3.media_upload_jobs SET status='processing',updated_at=now() WHERE id=%s AND status IN ('queued','processing')",(upload_id,))
                    result=process_upload(db,upload_id)
                elif kind == 'media.uploaded':
                    # Only the durable media record chooses remote credentials/location.
                    media=db.execute('SELECT storage_id,kind FROM instamaps_v3.media WHERE id=%s',(payload['media_id'],)).fetchone()
                    if media is None:
                        result={'skipped':True,'reason':'media_removed'}
                    else:
                        result=analyze_media(Path(os.environ.get('MEDIA_DIR','/data/media')),payload,store_id=media['storage_id'],kind=media['kind'])
                else:
                    result=project_post(db,payload['post_id'])
        except Exception as exc:
            # Retain only class, not file paths, tokens, SQL, or photo data.
            if isinstance(exc,MediaBusy):attempt=row['attempts']
            status = 'failed' if isinstance(exc,InvalidMedia) or attempt >= 5 else 'retrying'
            if upload_id is not None:
                db.execute("""UPDATE instamaps_v3.media_upload_jobs SET status=%s,error_code=%s,updated_at=now()
                    WHERE id=%s AND status IN ('queued','processing')""",
                    ('failed' if status=='failed' else 'queued',
                     ('invalid_media' if isinstance(exc,InvalidMedia) else 'processing_failed') if status=='failed' else None,upload_id))
            log.warning('Job processing %s: %s',status,type(exc).__name__)
            db.execute("""UPDATE public.instamaps_event_jobs SET status=%s,attempts=%s,last_error=%s,updated_at=now(),
                completed_at=CASE WHEN %s='failed' THEN now() ELSE NULL END WHERE event_id=%s""",
                (status,attempt,type(exc).__name__[:100],status,event_id))
            return kind,status,attempt
        db.execute("""UPDATE public.instamaps_event_jobs SET status='succeeded',attempts=%s,result=%s,last_error=NULL,
            updated_at=now(),completed_at=now() WHERE event_id=%s""",(attempt,Jsonb(result),event_id))
        return kind,'succeeded',attempt


@app.task(name='instamaps.cleanup_media_uploads',ignore_result=True)
def cleanup_uploads(limit=8):
    # Staging was interrupted before a durable event or the owner was removed.
    # Active processing rows are locked by the receipt worker and skipped.
    try:
        with connect() as db:
            db.execute("""WITH stale AS (
              SELECT id FROM instamaps_v3.media_upload_jobs
              WHERE (status='staging' AND updated_at < now()-interval '20 minutes')
                 OR (owner_id IS NULL AND status<>'failed')
              ORDER BY updated_at LIMIT 32 FOR UPDATE SKIP LOCKED
            ) UPDATE instamaps_v3.media_upload_jobs j SET status='failed',error_code='processing_failed',
                cleanup_pending=true,updated_at=now() FROM stale WHERE j.id=stale.id""")
        for _ in range(max(1,min(16,int(limit)))):
            with connect() as db:
                row=db.execute("""SELECT id FROM instamaps_v3.media_upload_jobs WHERE cleanup_pending
                    AND status IN ('ready','failed') ORDER BY updated_at LIMIT 1 FOR UPDATE SKIP LOCKED""").fetchone()
                if row is None:break
                cleanup_job(db,row['id'])
    except Exception as exc:
        # Cleanup stays durable; a later scheduled pass retries if storage is down.
        log.warning('Media cleanup deferred: %s',type(exc).__name__)


@app.task(bind=True, name='instamaps.process_event', max_retries=None)
def process_event(self,event_id: str):
    start = time.monotonic()
    try:
        incoming=traceparent_from_headers(self.request.headers)
    except Exception:
        incoming=None
    with trace_span('celery.process',incoming) as span:
        # Preserve only the accepted traceparent on Celery retries. With no incoming
        # context, an enabled worker may use its own new trace as retry parent.
        retry_headers=celery_trace_headers(incoming or span.traceparent)
        with ACTIVE_JOBS.track_inprogress():
            try:
                kind,outcome,attempt = run_job(event_id)
            except Exception as exc:
                span.event_type('unknown')
                span.outcome('infrastructure_retry')
                JOB_OUTCOMES.labels('unknown','infrastructure_retry').inc()
                log.warning('Job infrastructure retry: %s',type(exc).__name__)
                raise self.retry(exc=RuntimeError(type(exc).__name__),countdown=min(60,2**min(self.request.retries+1,6)),headers=retry_headers)
            finally:
                LAST_LOOP.set(time.time())
            metric_type = kind if kind in EVENT_TYPES else 'unknown'
            span.event_type(metric_type)
            span.outcome(outcome)
            JOB_OUTCOMES.labels(metric_type,outcome).inc()
            JOB_DURATION.labels(metric_type).observe(time.monotonic()-start)
            if kind=='media.process_requested' and outcome in ('succeeded','failed','duplicate'):
                try:
                    with connect() as db:
                        row=db.execute('SELECT payload FROM public.instamaps_event_jobs WHERE event_id=%s',(event_id,)).fetchone()
                        if row is not None:cleanup_job(db,row['payload']['job_id'])
                except Exception as exc:
                    log.warning('Media cleanup deferred: %s',type(exc).__name__)
            if outcome == 'retrying':
                raise self.retry(exc=RuntimeError('Transient event processing error'),countdown=max(5,min(60,2**attempt)),headers=retry_headers)
            return outcome

