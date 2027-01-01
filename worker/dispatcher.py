"""Broker bridge: Kafka offsets commit after durable receipt and Redis/Celery acknowledgement."""
import hashlib
from contextlib import ExitStack
import logging
import os
import signal
import time
from confluent_kafka import Consumer, KafkaException
from psycopg.types.json import Jsonb
from db import connect, ensure_schema
from kafka_config import kafka_config
from domain import parse_event
from jobs import process_event, cleanup_uploads
from telemetry import canonical_traceparent, celery_trace_headers, configure_tracing, traceparent_from_headers, trace_span
from metrics import EVENTS_DISPATCHED, JOBS_RECOVERED, DISPATCH_ERRORS, DEAD_LETTERS, LAST_LOOP, start_metrics

log = logging.getLogger('dispatcher')
RUNNING = True

def stop(*_):
    global RUNNING
    RUNNING = False


def handoff(message):
    try:
        payload = parse_event(message.value())
    except (ValueError,TypeError,KeyError,UnicodeError,RecursionError,OverflowError) as exc:
        with connect() as db:
            db.execute("""INSERT INTO public.instamaps_event_dead_letters
                (topic,kafka_partition,kafka_offset,payload_sha256,error_class) VALUES(%s,%s,%s,%s,%s)
                ON CONFLICT DO NOTHING""",(message.topic(),message.partition(),message.offset(),hashlib.sha256(message.value() or b'').hexdigest(),type(exc).__name__))
        DEAD_LETTERS.inc()
        return
    # Trace metadata is independent of the validated business payload. Missing,
    # malformed or duplicate context must never affect Kafka offset processing.
    try:
        incoming=traceparent_from_headers(message.headers())
    except Exception:
        incoming=None
    with trace_span('kafka.dispatch',incoming,payload['type']) as span:
        candidate=canonical_traceparent(span.traceparent)
        try:
            with connect() as db:
                row = db.execute("""INSERT INTO public.instamaps_event_jobs(event_id,event_type,payload,traceparent) VALUES(%s,%s,%s,%s)
                    ON CONFLICT(event_id) DO UPDATE SET event_id=excluded.event_id RETURNING status,event_type,payload,traceparent""",
                    (payload['event_id'],payload['type'],Jsonb(payload),candidate)).fetchone()
                if row['payload'] != payload or row['event_type'] != payload['type']:
                    # A conflicting event id must be quarantined, not processed under a different meaning.
                    db.execute("""INSERT INTO public.instamaps_event_dead_letters
                        (topic,kafka_partition,kafka_offset,payload_sha256,error_class) VALUES(%s,%s,%s,%s,'EventIdConflict')
                        ON CONFLICT DO NOTHING""",(message.topic(),message.partition(),message.offset(),hashlib.sha256(message.value()).hexdigest()))
                    DEAD_LETTERS.inc()
                    span.outcome('invalid')
                    return
                if row['status'] in {'succeeded','failed'}:
                    span.outcome('duplicate')
                    return
                stored=canonical_traceparent(row.get('traceparent'))
                # Preserve the first valid dispatch context for stale recovery. Never
                # overwrite it from a duplicate or an event-id conflict.
                if stored is None and candidate is not None:
                    db.execute("UPDATE public.instamaps_event_jobs SET traceparent=%s WHERE event_id=%s AND traceparent IS NULL",(candidate,payload['event_id']))
            # Receipt (and its trace context, if any) is committed before the broker can
            # deliver the job. Crash before offset commit can duplicate this send; the
            # worker's row lock and terminal status enforce exactly-once effect.
            headers=celery_trace_headers(candidate or stored)
            trace_options={'headers':headers} if headers else {}
            process_event.apply_async(args=[payload['event_id']], task_id=payload['event_id'], **trace_options)
            with connect() as db:
                db.execute("""UPDATE public.instamaps_event_jobs SET status='queued',queued_at=coalesce(queued_at,now()),updated_at=now()
                    WHERE event_id=%s AND status='received'""",(payload['event_id'],))
            EVENTS_DISPATCHED.inc()
            span.outcome('success')
        except Exception:
            span.outcome('error')
            raise


def recover_stale(limit: int=10):
    """SQL source of truth survives Redis AOF's acknowledged-write loss window.

    Lock one stale receipt at a time; workers holding a row lock are skipped. Redis send
    before timestamp update means a crash can duplicate, never silently consume a job.
    """
    for _ in range(limit):
        with ExitStack() as stack:
            span=None
            try:
                with connect() as db:
                    row=db.execute("""SELECT event_id,event_type,traceparent FROM public.instamaps_event_jobs
                        WHERE status IN ('received','queued','retrying') AND updated_at < now()-interval '10 minutes'
                        ORDER BY updated_at,event_id LIMIT 1 FOR UPDATE SKIP LOCKED""").fetchone()
                    if row is None:
                        break
                    event_id=str(row['event_id'])
                    span=stack.enter_context(trace_span('celery.recover',row.get('traceparent'),row.get('event_type') or 'unknown'))
                    headers=celery_trace_headers(span.traceparent)
                    trace_options={'headers':headers} if headers else {}
                    process_event.apply_async(args=[event_id],task_id=event_id,**trace_options)
                    db.execute("""UPDATE public.instamaps_event_jobs SET status='queued',queued_at=coalesce(queued_at,now()),updated_at=now()
                        WHERE event_id=%s""",(event_id,))
                if span is not None:
                    span.outcome('success')
            except Exception:
                if span is not None:
                    span.outcome('error')
                raise
        JOBS_RECOVERED.inc()


def main():
    logging.basicConfig(level=logging.INFO,format='%(asctime)s %(levelname)s %(name)s %(message)s')
    signal.signal(signal.SIGTERM,stop); signal.signal(signal.SIGINT,stop)
    ensure_schema(); start_metrics(9101, queue_metrics=True)
    configure_tracing('instamaps-dispatcher')
    next_recover = 0.0
    while RUNNING:
        consumer=Consumer({**kafka_config(),'group.id':'instamaps-celery-v1',
                           'enable.auto.commit':False,'enable.auto.offset.store':False,'auto.offset.reset':'earliest',
                           'max.poll.interval.ms':300000})
        consumer.subscribe([os.environ.get('KAFKA_TOPIC','instamaps.events.v1')])
        try:
            while RUNNING:
                if time.monotonic() >= next_recover:
                    next_recover = time.monotonic() + 30
                    try:
                        recover_stale()
                        cleanup_uploads.apply_async(expires=30)
                    except Exception as exc:
                        DISPATCH_ERRORS.inc(); log.warning('recovery failed: %s',type(exc).__name__)
                message=consumer.poll(1)
                if message is None:
                    LAST_LOOP.set(time.time()); continue
                if message.error():
                    raise KafkaException(message.error())
                while RUNNING:
                    try:
                        handoff(message); break
                    except Exception as exc:
                        DISPATCH_ERRORS.inc(); log.warning('handoff failed: %s',type(exc).__name__); time.sleep(2)
                if RUNNING:
                    offsets=consumer.commit(message=message,asynchronous=False)
                    if offsets and any(o.error for o in offsets):
                        raise RuntimeError('Offset commit failed')
                    LAST_LOOP.set(time.time())
        except Exception as exc:
            DISPATCH_ERRORS.inc(); log.warning('consumer restarting: %s',type(exc).__name__); time.sleep(2)
        finally:
            consumer.close()

if __name__ == '__main__':
    main()
