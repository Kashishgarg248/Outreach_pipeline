# Interview Preparation Guide
## Automated Outreach Pipeline

---

## 1. Architecture Decision Explainer

### Why async (asyncio + httpx) instead of synchronous requests?

**Short answer**: Stage 3 (Eazyreach) must resolve emails for potentially 100+ contacts. Synchronous code would wait for each HTTP round-trip before starting the next — at 500ms per call, 100 contacts = 50 seconds of dead waiting. With `asyncio.gather` + a `Semaphore`, all 100 requests are in-flight concurrently and finish in ~2 seconds.

**Trade-off**: Async code is harder to debug and reason about. I chose to keep Stages 1, 2, and 4 sequential (per-item loops) because they need fewer calls and order matters — the additional complexity of full concurrency wasn't justified.

### Why Pydantic for models instead of dataclasses?

Pydantic provides:
- Runtime validation (catches bad API responses immediately at the boundary)
- Automatic JSON serialisation/deserialisation
- Field descriptions → self-documenting JSON schema
- Coercive parsing (e.g. normalising domains in a `@field_validator`)

Dataclasses would require manual validation — duplicating logic across every parsing function.

### Why structlog + stdlib logging instead of loguru?

structlog produces structured (key=value) log lines that can be piped into log aggregators (Datadog, ELK, CloudWatch) without parsing. Loguru is more ergonomic for humans but produces unstructured text — harder to query in production.

### Why Jinja2 for email templates instead of f-strings?

1. Templates live in separate `.html` files — marketers can edit copy without touching Python code.
2. `StrictUndefined` raises an error if a variable is missing rather than silently outputting an empty string — catches bugs before emails go out.
3. Autoescape prevents XSS-style injection in HTML emails.

### Why `BaseAPIClient` with shared error mapping?

Without it, each of the four clients would need its own status-code → exception mapping. That's 4× the code, 4× the places to fix when an API changes its error format. The base class maps HTTP errors once; subclasses add only service-specific headers and response parsing.

---

## 2. Likely Interview Questions + Strong Answers

### "Walk me through what happens when I type `python -m src.main run acme.com`."

> The CLI is Typer, so the `run` command is invoked with `domain="acme.com"`. It calls `setup_logging` to configure console + file logging, then `asyncio.run(_run_pipeline(...))`.
>
> Inside the Pipeline, Stage 1 calls `OceanClient.find_lookalikes("acme.com")`. The client POSTs to `/v1/similar-companies` with the domain and limit, parses the response into `Company` objects, deduplicates by domain, and returns them.
>
> Stage 2 iterates those companies and for each calls `ProspeoClient.find_decision_makers(domain)`. Contacts are filtered to C-suite and VP level, stamped with the company name, and accumulated.
>
> Stage 3 passes all contacts to `EazyreachClient.resolve_emails()`. Contacts without LinkedIn URLs are skipped for free. The rest are resolved concurrently (max 3 in-flight at once via Semaphore). Verified emails are zipped with their contacts into `EnrichedContact` objects.
>
> Stage 4 displays the safety checkpoint via Rich — counts, previews, and a "type yes to confirm" prompt. On confirmation, Brevo's transactional API sends each email individually for full personalisation. Every send is logged as a `SendRecord`.
>
> Finally, a `CampaignSummary` is written to JSON in `results/`.

---

### "How do you handle rate limits?"

> Every client uses the `@with_retry` decorator, which catches `RateLimitError` (HTTP 429). If the API returns a `Retry-After` header, we sleep for exactly that many seconds. If not, we fall back to exponential back-off: 1s → 2s → 4s (configurable via `RETRY_BACKOFF_MULTIPLIER`).
>
> For Eazyreach specifically, I also use an `asyncio.Semaphore(_MAX_CONCURRENT=3)` to cap concurrent requests — this prevents bursting too many calls at once and triggering rate limits in the first place. Prevention is better than retry.

---

### "What happens if one company has no contacts in Prospeo?"

> The Stage 2 loop wraps each `find_decision_makers` call in a try/except. If it fails or returns an empty list, we log a warning, increment the error counter in `StageResult`, and continue with the next company. The pipeline never crashes on a per-item failure — only a complete Stage 1 failure (no companies at all) is treated as fatal because there's nothing to continue with.

---

### "How do you prevent sending duplicate emails on a re-run?"

> Currently, deduplication is per-run — the run produces a unique `run_id` and every `SendRecord` is persisted to JSON. To add cross-run deduplication:
>
> 1. Load the previous `send_records.json` files at startup.
> 2. Build a `Set[str]` of already-sent email addresses.
> 3. Filter `EnrichedContact` list before the checkpoint to exclude already-sent addresses.
>
> For a production system I'd use a database (PostgreSQL) with a unique constraint on `(recipient_email, campaign_id)` and check before each send. That's a one-hour addition given the current architecture.

---

### "How would you scale this to 10,000 companies per day?"

> The current design is single-process; for scale I'd:
>
> 1. **Queue-based workers**: Push companies into a Redis/SQS queue. Multiple worker processes each consume one company, run Stages 2–4 for it, and mark it done. Horizontally scalable.
> 2. **Rate-limit budget tracking**: Track API credits consumed per minute across all workers using Redis counters. Workers sleep or slow down when approaching limits.
> 3. **Database persistence**: Replace JSON file output with PostgreSQL. Enables deduplication, re-run detection, and campaign analytics.
> 4. **Async Stage 2**: Currently sequential per-company. Switch to `asyncio.gather` with a Semaphore limit for a 5–10× throughput improvement with no architecture change.
> 5. **Observability**: Add Prometheus metrics (emails_sent_total, api_errors_total, stage_duration_seconds) and alert on error rate spikes.

---

### "Why not just use `asyncio.gather` for Stage 2 (Prospeo)?"

> Good question — I deliberately kept it sequential. Prospeo's free tier has strict rate limits, and firing 20 requests simultaneously would immediately hit 429s, causing all 20 to sleep and retry — slower than sequential with natural spacing. The `Semaphore` pattern in Stage 3 is the right middle ground; I didn't apply it to Stage 2 because the number of companies is smaller and the risk of credit exhaustion is higher.

---

### "What's the purpose of the `raw_data` field on models?"

> Every model stores the original API response payload in `raw_data` (excluded from serialisation by default). This means:
>
> - When debugging a parsing bug, I can inspect what the API actually returned without making another API call.
> - When an API adds new fields we don't yet use, the data isn't lost — it's in `raw_data` waiting for us to add a new model field.
>
> This pattern is sometimes called "round-trip safe" parsing.

---

### "What would you change given more time?"

> 1. **Async Stage 2** with tuned concurrency.
> 2. **Database backend** (SQLAlchemy + PostgreSQL) for cross-run deduplication and analytics.
> 3. **Webhook / callback support**: instead of blocking on `asyncio.gather`, use Eazyreach's async webhook if available — fire-and-forget, receive results as they arrive.
> 4. **Email unsubscribe handling**: auto-process Brevo bounce/unsubscribe webhooks and block those addresses from future runs.
> 5. **A/B test tracking**: record which template variant each contact received and correlate with reply rate.
> 6. **Docker + CI**: `Dockerfile`, `docker-compose.yml`, and a GitHub Actions workflow for automated tests on every push.

---

## 3. Live Code-Tweak Scenarios

These are changes the interviewer might ask you to make on the spot:

### "Add a fourth email template variant"

1. Create `src/prompts/outreach_template_d.html`
2. In `email_service.py`, add `"d"` to `_TEMPLATE_NAMES` and `_SUBJECTS`
3. Done — the `_pick_variant` hash function automatically distributes to 4 variants.

### "Add Director-level contacts to the filter"

In `prospeo_client.py`, add `Seniority.DIRECTOR` to the `_SENIOR_LEVELS` set:
```python
_SENIOR_LEVELS = {Seniority.C_SUITE, Seniority.VP, Seniority.DIRECTOR}
```

### "Write the results to a CSV instead of JSON"

In `storage_service.py`, add a `save_contacts_csv` method using Python's `csv` module — the models are already serialisable via `model_dump()`.

### "Limit the pipeline to 3 companies for the demo"

```bash
OCEAN_LOOKALIKE_LIMIT=3 python -m src.main run acme.com
```

No code change needed — it's an env var.

---

## 4. Demo Script (Live Interview)

```
1. "Let me show you the project structure first."
   → ls src/ and briefly name each folder

2. "Here's the CLI help."
   → python -m src.main --help

3. "First, validate the API keys are set."
   → python -m src.main validate

4. "I'll do a dry-run first so you can see the full flow without spending credits."
   → python -m src.main run stripe.com --dry-run
   [walk through each stage as it prints]

5. "Notice the safety checkpoint — it shows me exactly what's about to go out."
   [point to the Rich preview panels]

6. "And here are the results persisted to disk."
   → ls results/ && cat results/<latest>/summary.json | python -m json.tool

7. "Now let me show you the test suite."
   → pytest src/tests/unit/ -v

8. "Any questions about the design? I'm happy to open any file."
```

---

## 5. Key Numbers to Know

| Metric | Value |
|--------|-------|
| Lines of production code | ~1,100 |
| Lines of test code | ~400 |
| Number of API clients | 4 |
| Template variants | 3 (A/B/C) |
| Max concurrent Eazyreach calls | 3 (Semaphore) |
| Default lookalike limit | 20 |
| Default max retries | 3 |
| Default retry back-off | Exponential × 2 |
| Results format | JSON (one dir per run) |
| Python version | 3.11+ |
