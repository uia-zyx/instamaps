"""Postgres transactional outbox to Kafka. Commit only after broker delivery acknowledgement."""
import json
import logging
import os
import signal
import time
from confluent_kafka import Producer
from db import connect, ensure_schema
from domain import parse_event
from metrics import EVENTS_PUBLISHED, EVENTS_REPLAYED, OUTBOX_INVALID, PUBLISH_ERRORS, LAST_LOOP, start_metrics

log = logging.getLogger('publisher')
RUNNING = True

def stop(*_):
    global RUNNING
    RUNNING = False


def publish_one(producer, replay=False):
    with connect() as db:
        if replay:
            row = db.execute("""
                SELECT o.id,o.topic,o.payload FROM public.instamaps_outbox o
                LEFT JOIN public.instamaps_outbox_reconcile r ON r.event_id=o.id
                WHERE o.published_at < now()-interval '10 minutes'
                  AND (r.event_id IS NULL OR (r.replay_count<3 AND r.last_replayed_at < now()-interval '10 minutes'))
                  AND NOT EXISTS(SELECT 1 FROM public.instamaps_event_jobs j WHERE j.event_id=o.id)
                  AND NOT EXISTS(SELECT 1 FROM public.instamaps_outbox_invalid i WHERE i.event_id=o.id)
                ORDER BY o.published_at,o.id LIMIT 1 FOR UPDATE OF o SKIP LOCKED
            """).fetchone()
        else:
            row = db.execute("""
            SELECT o.id, o.topic, o.payload FROM public.instamaps_outbox o
            WHERE published_at IS NULL AND NOT EXISTS(SELECT 1 FROM public.instamaps_outbox_invalid i WHERE i.event_id=o.id)
            ORDER BY created_at,id LIMIT 1 FOR UPDATE OF o SKIP LOCKED
        """).fetchone()
        if row is None:
            return False
        try:
            # Never forward arbitrary fields from a database payload to Kafka.
            payload = parse_event(json.dumps(row['payload']).encode())
            if payload['event_id'] != str(row['id']) or payload['type'] != row['topic']:
                raise ValueError('Outbox id mismatch')
        except (ValueError,TypeError,KeyError,UnicodeError,RecursionError,OverflowError) as exc:
            db.execute("INSERT INTO public.instamaps_outbox_invalid(event_id,error_class) VALUES(%s,%s) ON CONFLICT DO NOTHING",
                       (row['id'],type(exc).__name__))
            OUTBOX_INVALID.inc()
            return True
        # Use aggregate key for consistent partition assignment; processing is still idempotent.
        key = str(payload.get('post_id', payload.get('media_id', row['id']))) if isinstance(payload,dict) else str(row['id'])
        errors, delivered = [], []
        def delivery(error, _):
            if error is not None:
                errors.append(error)
            else:
                delivered.append(True)
        producer.produce(os.environ.get('KAFKA_TOPIC', 'instamaps.events.v1'),
                         key=key, value=json.dumps(payload, separators=(',',':')).encode(), on_delivery=delivery)
        if producer.flush(12) or errors or not delivered:
            raise RuntimeError('Kafka delivery not confirmed')
        if replay:
            db.execute("""INSERT INTO public.instamaps_outbox_reconcile(event_id) VALUES(%s)
                ON CONFLICT(event_id) DO UPDATE SET last_replayed_at=now(),replay_count=instamaps_outbox_reconcile.replay_count+1""",(row['id'],))
        else:
            db.execute('UPDATE public.instamaps_outbox SET published_at=now() WHERE id=%s', (row['id'],))
    (EVENTS_REPLAYED if replay else EVENTS_PUBLISHED).inc()
    return True


def main():
    logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(name)s %(message)s')
    signal.signal(signal.SIGTERM,stop); signal.signal(signal.SIGINT,stop)
    ensure_schema(); start_metrics(9100, db_metrics=True)
    producer = Producer({'bootstrap.servers':os.environ['KAFKA_BOOTSTRAP_SERVERS'],
                         'enable.idempotence':True,'acks':'all','delivery.timeout.ms':10000,
                         'request.timeout.ms':5000,'max.in.flight.requests.per.connection':1})
    next_replay = 0.0
    while RUNNING:
        try:
            if time.monotonic() >= next_replay:
                # Only one old receipt is replayed per cycle; fresh outbox work keeps priority.
                next_replay = time.monotonic() + 15
                publish_one(producer,replay=True)
            sent = publish_one(producer)
            LAST_LOOP.set(time.time())
            if not sent:
                time.sleep(.5)
        except Exception as exc:
            PUBLISH_ERRORS.inc(); log.warning('publish failed: %s',type(exc).__name__); time.sleep(2)
    producer.flush(12)

if __name__ == '__main__':
    main()
