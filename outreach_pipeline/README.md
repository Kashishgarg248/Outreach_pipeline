# Automated Outreach Pipeline

A production-grade, fully automated cold-outreach pipeline that goes from a single company domain to personalised emails in four stages — with **zero manual steps** after the initial input.

```
company.domain
      │
      ▼
┌─────────────┐    lookalike domains    ┌─────────────┐    C-suite/VP contacts
│  Ocean.io   │ ───────────────────────▶│   Prospeo   │ ──────────────────────▶
│  Stage 1    │                         │   Stage 2   │
└─────────────┘                         └─────────────┘
                                                │
                        verified work emails    │
◀──────────────────────────────────────────────┘
│  Eazyreach  │    personalised outreach    │  Brevo   │
│  Stage 3    │ ──────────────────────────▶│  Stage 4 │
└─────────────┘                            └──────────┘
```

---

## Quick Start

### 1. Prerequisites

- Python 3.11+
- Company-email domain (see Setup below)
- API accounts: Ocean.io, Prospeo, Eazyreach, Brevo

### 2. Install

```bash
git clone <your-repo>
cd outreach_pipeline

python -m venv .venv
source .venv/bin/activate      # Windows: .venv\Scripts\activate

pip install -r requirements.txt
```

### 3. Configure

```bash
cp .env.example .env
# Edit .env and fill in all four API keys + sender email
```

### 4. Validate keys

```bash
python -m src.main validate
```

### 5. Run the pipeline

```bash
# Live run (sends real emails — confirmation prompt shown first)
python -m src.main run acme.com

# Dry run (renders emails, shows checkpoint, sends nothing)
python -m src.main run acme.com --dry-run

# Debug logging
python -m src.main run acme.com --log-level DEBUG
```

---

## Project Structure

```
outreach_pipeline/
├── src/
│   ├── main.py                    # CLI entry-point (Typer)
│   ├── config/
│   │   └── settings.py            # Pydantic-settings config + validation
│   ├── clients/
│   │   ├── base.py                # Shared HTTP client (auth, error mapping, timeouts)
│   │   ├── ocean_client.py        # Stage 1: lookalike company discovery
│   │   ├── prospeo_client.py      # Stage 2: decision-maker search
│   │   ├── eazyreach_client.py    # Stage 3: email resolution
│   │   └── brevo_client.py        # Stage 4: transactional email send
│   ├── models/
│   │   └── __init__.py            # Pydantic models (Company, Contact, EmailResult…)
│   ├── services/
│   │   ├── email_service.py       # Jinja2 template rendering + A/B rotation
│   │   └── storage_service.py     # JSON result persistence per run
│   ├── workflows/
│   │   ├── pipeline.py            # Main orchestrator — sequences all 4 stages
│   │   └── checkpoint.py          # Interactive pre-send safety checkpoint (Rich UI)
│   ├── utils/
│   │   ├── logging.py             # structlog + Rich console + file logging
│   │   └── retry.py               # Retry decorator (rate-limit & server-error aware)
│   ├── exceptions/
│   │   └── __init__.py            # Typed exception hierarchy
│   ├── prompts/
│   │   ├── outreach_template_a.html  # Template A: direct value-prop opener
│   │   ├── outreach_template_b.html  # Template B: curiosity/question-led
│   │   └── outreach_template_c.html  # Template C: social proof opener
│   └── tests/
│       ├── conftest.py            # Shared fixtures + sample API payloads
│       ├── unit/
│       │   ├── test_models.py
│       │   ├── test_email_service.py
│       │   └── test_pipeline_validation.py
│       └── mocks/
│           └── test_clients.py    # respx mock-HTTP client tests
├── results/                       # Auto-created; one dir per run
├── logs/                          # Auto-created; pipeline.log
├── requirements.txt
├── pyproject.toml
└── .env.example
```

---

## Architecture Design

### Core principles

| Principle | Implementation |
|-----------|---------------|
| Single responsibility | Each class has one job: clients only do HTTP, models only hold data, services only transform |
| Open/closed | Add a new stage by adding a client + calling it in `pipeline.py` — nothing else changes |
| Dependency inversion | Pipeline depends on abstract client interfaces, not concrete classes |
| DRY | All retry/error-mapping/auth logic lives in `BaseAPIClient` — zero duplication across 4 clients |
| Fail fast | `Settings` validates all env vars at import time — wrong keys surface immediately, not mid-run |

### Data flow

```
Domain string
    │ Pipeline._validate_domain()
    ▼
[Company]            ← OceanClient.find_lookalikes()
    │
    ▼
[Contact]            ← ProspeoClient.find_decision_makers()  (per company, sequential)
    │
    ▼
[EmailResult]        ← EazyreachClient.resolve_emails()      (concurrent, semaphore-limited)
    │
    ▼
[EnrichedContact]    ← zip(Contact, EmailResult) where status==VERIFIED
    │
    ▼
  Safety checkpoint  ← Rich UI, user types "yes"
    │
    ▼
[SendRecord]         ← BrevoClient.send_email()              (sequential, logged)
    │
    ▼
CampaignSummary      ← written to results/<timestamp>/summary.json
```

### Error handling strategy

| Error type | Behaviour |
|-----------|-----------|
| Stage 1 (Ocean) failure | Abort — no companies, nothing to do |
| Stage 2 (Prospeo) per-company failure | Skip company, continue with others |
| Stage 3 (Eazyreach) per-contact failure | Mark email UNKNOWN, skip that contact |
| Stage 4 (Brevo) per-send failure | Log as FAILED, continue sending others |
| Rate limit (429) | Sleep for `Retry-After` seconds, then retry |
| Server error (5xx) | Exponential back-off retry, up to `MAX_RETRIES` |
| Auth error (401/403) | Raise immediately — no retry (wrong key = programmer error) |

### Retry strategy

```
attempt 1 → fails (ServerError) → sleep 1s
attempt 2 → fails (ServerError) → sleep 2s
attempt 3 → fails (ServerError) → sleep 4s  ← MAX_RETRIES default
             → raise StageError / skip item
```

For 429: honours `Retry-After` header if present, otherwise same exponential back-off.

### Deduplication

- **Companies**: Ocean response deduped by `domain` (normalised) before Stage 2.
- **Contacts**: Prospeo results are per-domain so duplicates are naturally rare; `contact.id` (UUID) ensures uniqueness across the data model.
- **Emails**: `email_result.is_usable` ensures only one verified email per contact reaches Brevo.

---

## API Configuration Guide

### Ocean.io
1. Sign up at ocean.io with your company email
2. Go to Settings → API → Copy your API key
3. Set `OCEAN_API_KEY` in `.env`
4. Docs: https://api.ocean.io/docs

### Prospeo
1. Sign up at app.prospeo.io
2. Go to API → Generate key
3. Set `PROSPEO_API_KEY` in `.env`
4. Docs: https://app.prospeo.io/api

### Eazyreach
1. Create account at eazyreach.app
2. Submit your details to the Vocallabs team for credit top-up
3. Go to API → Copy Bearer token
4. Set `EAZYREACH_API_KEY` in `.env`

### Brevo
1. Sign up at app.brevo.com
2. Go to SMTP & API → API Keys → Generate
3. Set `BREVO_API_KEY`, `BREVO_SENDER_EMAIL`, `BREVO_SENDER_NAME` in `.env`

---

## Running Tests

```bash
# All tests
pytest

# Unit tests only
pytest src/tests/unit/

# Mock API tests
pytest src/tests/mocks/

# With coverage report
pytest --cov=src --cov-report=html
open htmlcov/index.html
```

---

## Demo Guide

### Live interview demo (recommended flow)

```bash
# 1. Show configuration is in place
python -m src.main validate

# 2. Show info
python -m src.main info

# 3. Dry-run first (safe, shows the full flow without sending)
python -m src.main run stripe.com --dry-run

# 4. Live run with a small lookalike limit for speed
OCEAN_LOOKALIKE_LIMIT=5 PROSPEO_CONTACTS_PER_COMPANY=2 \
  python -m src.main run stripe.com

# 5. Show results
ls results/
cat results/<latest>/summary.json | python -m json.tool
```

### Talking points

1. **Architecture**: "I separated concerns into clients, services, and workflows — each with one responsibility."
2. **Error resilience**: "A single company failing in Stage 2 doesn't crash the run — the pipeline continues with the rest."
3. **Safety**: "The checkpoint prevents accidental sends — it previews the first three emails and requires explicit confirmation."
4. **Observability**: "Every stage produces structured JSON logs to file and a human-readable Rich output to the terminal."
5. **Testability**: "Mock HTTP tests use respx to test client behaviour without any real API calls or credits."
6. **Scalability path**: "To add concurrency at Stage 2, I'd replace the sequential loop with `asyncio.gather` + a `Semaphore` — the pattern already exists in Stage 3 for Eazyreach."
