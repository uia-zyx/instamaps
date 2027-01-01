"""Durable event receipts, state and projections. No user-private text in the event stream."""
import os
import psycopg
from psycopg.rows import dict_row


def connect():
    return psycopg.connect(os.environ["DATABASE_URL"], connect_timeout=5, row_factory=dict_row, options="-c statement_timeout=15000 -c lock_timeout=10000")


def ensure_schema():
    with connect() as db:
        db.execute("SELECT pg_advisory_xact_lock(42674021)")
        db.execute("""
            CREATE TABLE IF NOT EXISTS public.instamaps_event_jobs (
                event_id UUID PRIMARY KEY, event_type TEXT NOT NULL, payload JSONB NOT NULL,
                status TEXT NOT NULL DEFAULT 'received' CHECK(status IN ('received','queued','retrying','succeeded','failed')),
                attempts INTEGER NOT NULL DEFAULT 0, result JSONB, last_error TEXT,
                received_at TIMESTAMPTZ NOT NULL DEFAULT now(), queued_at TIMESTAMPTZ,
                completed_at TIMESTAMPTZ, updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
            )
        """)
        # Additive and idempotent on existing receipts. Only canonical W3C version-00
        # context can be stored, never arbitrary trace state or broker headers.
        db.execute("""
            ALTER TABLE public.instamaps_event_jobs ADD COLUMN IF NOT EXISTS traceparent text
            CHECK (traceparent IS NULL OR (
                octet_length(traceparent)=55 AND traceparent ~ '^00-[0-9a-f]{32}-[0-9a-f]{16}-(00|01)$'
                AND substring(traceparent from 4 for 32) <> repeat('0',32)
                AND substring(traceparent from 37 for 16) <> repeat('0',16)
            ))
        """)
        db.execute("CREATE INDEX IF NOT EXISTS instamaps_event_jobs_status_idx ON public.instamaps_event_jobs(status, updated_at)")
        db.execute("""
            CREATE TABLE IF NOT EXISTS public.instamaps_event_dead_letters (
                topic TEXT NOT NULL, kafka_partition INT NOT NULL, kafka_offset BIGINT NOT NULL,
                payload_sha256 TEXT NOT NULL, error_class TEXT NOT NULL,
                received_at TIMESTAMPTZ NOT NULL DEFAULT now(), PRIMARY KEY(topic,kafka_partition,kafka_offset)
            )
        """)
        db.execute("""
            CREATE TABLE IF NOT EXISTS public.instamaps_outbox_invalid (
                event_id UUID PRIMARY KEY REFERENCES public.instamaps_outbox(id) ON DELETE CASCADE,
                error_class TEXT NOT NULL, received_at TIMESTAMPTZ NOT NULL DEFAULT now()
            )
        """)
        db.execute("""
            CREATE TABLE IF NOT EXISTS public.instamaps_outbox_reconcile (
                event_id UUID PRIMARY KEY REFERENCES public.instamaps_outbox(id) ON DELETE CASCADE,
                last_replayed_at TIMESTAMPTZ NOT NULL DEFAULT now(), replay_count INTEGER NOT NULL DEFAULT 1
            )
        """)
        db.execute("""
            CREATE TABLE IF NOT EXISTS public.instamaps_post_index (
                post_id BIGINT PRIMARY KEY REFERENCES instamaps_v3.posts(id) ON DELETE CASCADE,
                search_document TSVECTOR NOT NULL, tags TEXT[] NOT NULL, updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
            )
        """)
        db.execute("CREATE INDEX IF NOT EXISTS instamaps_post_index_search_idx ON public.instamaps_post_index USING gin(search_document)")
        db.execute("CREATE INDEX IF NOT EXISTS instamaps_post_index_tags_idx ON public.instamaps_post_index USING gin(tags)")
