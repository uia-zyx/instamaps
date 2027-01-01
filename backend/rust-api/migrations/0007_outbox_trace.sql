-- Optional W3C trace context, stored atomically with the event. Never persist baggage,
-- tracestate, request headers, credentials, or request content. Existing rows remain NULL.
ALTER TABLE public.instamaps_outbox ADD COLUMN traceparent text;
ALTER TABLE public.instamaps_outbox ADD CONSTRAINT instamaps_outbox_traceparent_canonical CHECK (
    traceparent IS NULL OR (
        octet_length(traceparent)=55
        AND traceparent COLLATE "C" ~ '^00-[0-9a-f]{32}-[0-9a-f]{16}-(00|01)$'
        AND substring(traceparent FROM 4 FOR 32) <> '00000000000000000000000000000000'
        AND substring(traceparent FROM 37 FOR 16) <> '0000000000000000'
    )
);
