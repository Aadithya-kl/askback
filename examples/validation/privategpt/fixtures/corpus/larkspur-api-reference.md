# Larkspur Ingest API Reference

Version 2.3. This reference is fictional and was written to test document retrieval.

## Section 1. Authentication

Every request carries an API key in the X-Larkspur-Key header. Keys beginning with lk_test_ write
to the sandbox and keys beginning with lk_live_ write to production. A key is shown once, when it
is created, and cannot be recovered.

## Section 2. Sending events

Send events with POST /v2/events. One request accepts at most 250 events and at most 512 kilobytes
of body. Each event needs a name, a timestamp in RFC 3339 form, and an idempotency_key. The service
discards a repeated idempotency_key for 72 hours.

## Section 3. Rate limits

A live key may send 40 requests per second, with bursts of up to 90. A sandbox key may send 5
requests per second. A request over the limit receives HTTP 429 with a Retry-After header in
seconds.

## Section 4. Errors

HTTP 400 with code LS-1004 means a timestamp is older than 30 days. HTTP 413 means the body is too
large. HTTP 422 with code LS-2210 means an event is missing its idempotency_key.

## Section 5. Retention

Raw events are retained for 45 days. Hourly aggregates are retained for 18 months. Deleting a
project removes its data within 6 days.
