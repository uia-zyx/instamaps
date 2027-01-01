# InstaMaps engineering conventions

## Architecture

- Preserve the original product: photo-first community, geographic discovery, profiles and messenger. Keep the old implementation in the archive branch; do not activate it in the current stack.
- Rust/Axum owns all HTTP/API authorization, PostGIS owns durable geodata and PostgreSQL owns user/message history. Keep Python only where it is useful for Celery workers; Kafka transports durable application events via the transactional outbox.
- Treat Redis as an accelerator (disposable public-data cache) or a separate task broker (durable, no eviction), never as the only copy of user records. Never cache personalized data, private messages, drafts, credentials or authorization decisions in a public cache. Invalidate public read models transactionally through PostgreSQL revisioning and fail open to authorized SQL when cache is unavailable.
- For private messaging, authorize every resource access by participant membership; durable writes over REST, realtime invalidation signals via authenticated first-frame WebSocket, no token in URLs. Use monotonic cursors and idempotency keys; support replay/reconnect and never claim end-to-end encryption unless implemented and audited.
- Use supported, compatible versions and lockfiles. Prefer simple Rust/Vue components and documented shared APIs; no WebGPU requirement or GPU-only UI path. Place security, availability and actual performance above adding dependencies for their own sake.
- Maintain Docker Compose for a reproducible local stack and Helm manifests for Kubernetes. Kubernetes production dependencies and media storage mode are explicit; no secrets in Git. Document migrations and recovery; destructive resets are not default behavior.
- Observe real service state: metrics, structured redacted logs, request correlation, dashboards and alerts. Use bounded low-cardinality metrics. Do not fabricate traces, counts, benchmarks, successful tests or external deployments.

## Design

- The original Photo Map visual direction is dark charcoal and black navigation, pink/violet/cyan accent, centered image-first cards, translucent photo overlays, profile cover + map + gallery. The interface should feel like a modern photo community, not a generic admin panel. Improve empty space, legibility and responsiveness rather than copying the scaled prototype.
- Reuse the Liquid Glass system from RustMap where compatible with Vue; preserve MIT notices and upstream provenance, use semantic controls and CSS alternatives where GPU effects are unsuitable. Keep card actions and active/focus states accessible with keyboard, touch and reduced-motion preferences.
- Do not embed third-party placeholder photos, duplicate fake posts, invented follower counts or hidden test data in production UI. Keep test fixtures explicitly labeled. Required map attribution stays visible; offline coordinate grid must be clearly distinguished from a geographic basemap.
- Prefer reusable component and theme tokens, compact menu labels, clear empty/loading/error states, and mobile/desktop layouts. Validate visual work using real browser captures and interactions.

## Delivery

- Keep independent work small and coherent. Integration, unit, UI and CI checks run against actual code and disposable local data; treat CI failures as defects or documented external blockers, never remove a meaningful assertion to turn a check green.
- Changes are published to `main` promptly per project workflow; tests can run in parallel afterward. Keep old data and branch history intact and correct failures with forward commits. Record what was actually tested and what remains unverified.
