# Earshot

Earshot reads customer calls, chats and emails and shows a sales or support team what is in them: objections, churn
signals, buying signals, compliance flags, a quality score for the agent and a suggested next step. Many companies share
one deployment, and each sees only its own data.

![Earshot dashboard](docs/dashboard.png)

**[Live demo](https://harsh07032004.github.io/earshot/)** (front end only, no server behind it). The conversations in it are made up. Their analysis came from this pipeline, using its offline rules.

## How it works

```
React + TypeScript ──► api (FastAPI, Cloud Run) ──► transcript in Cloud Storage
                          │                          row + outbox entry in Cloud SQL (PostgreSQL), one transaction
                          ▼
                       Pub/Sub ──push, OIDC──► worker (FastAPI, private Cloud Run service)
                          │                          │  Gemini on Vertex AI, or offline rules
                          ▼                          ▼
                    dead-letter topic          complete_analysis() stored procedure: result + daily rollups

Bulk import:  JSONL file in Cloud Storage ──► Cloud Function ──► worker
CRM import:   customer's MySQL ──► incremental sync job ──► same ingest path
```

Four decisions carry most of the design:

- **A message can arrive twice, but it counts once.** Pub/Sub delivers at least once. `complete_analysis()` locks the
  conversation row, checks its status and writes the result and the rollups in one transaction, so a repeat changes nothing.
- **No conversation is lost between the database and Pub/Sub.** The API writes an outbox row in the same transaction as
  the conversation. If publishing fails, a scheduled flush sends it later.
- **The database enforces tenant isolation.** PostgreSQL row-level security filters every query by tenant, so a
  forgotten `WHERE` clause returns nothing instead of another company's calls.
- **The model has to quote its evidence.** A signal is dropped if its quote does not appear in the transcript, and labels
  outside a fixed list are rejected.

## Measured results

Both run in [CI](.github/workflows/ci.yml) on a 2-CPU GitHub runner, which uploads the raw JSON.

**Delivery under failure** (`backend/bench/delivery_faults.py`, Pub/Sub emulator). 500 conversations were published three
times each while the worker crashed at random: 292 times before doing the work and 205 times after committing it.

| | Expected | Stored |
|---|---|---|
| Analyses | 500 | 500 |
| Signals | 760 | 760 |
| Conversations counted in rollups | 500 | 500 |

That took 1,997 deliveries, of which 1,205 were recognized as duplicates and ignored.

**Dashboard queries** (`backend/bench/dashboard_bench.py`, 200,000 conversations and 400,000 signals, 60 runs). The script
first checks that both versions return the same numbers.

| Period | Aggregating raw rows, p95 | Daily rollups, p95 |
|---|---|---|
| 30 days | 290.6 ms | 23.9 ms |
| 90 days | 618.4 ms | 87.6 ms |

## Security

[SECURITY.md](SECURITY.md) has the threat model: what could go wrong, what stops it, and what is still open. CI runs static
analysis, a dependency audit and a secret scan on every push.

## Run it

```sh
docker compose up --build            # API on :8080, with 200 sample conversations
cd frontend && npm install && npm run dev   # http://localhost:5173
```

Sign in as `demo@earshot.local` with `demo-password`. These exist only in the local stack.

To see the front end without a server, run `npm run build:demo` and serve `frontend/dist`.

Tests need PostgreSQL, and a superuser URL in `ADMIN_DATABASE_URL`:

```sh
pip install -r backend/requirements-dev.txt
pytest
```

The MySQL and Cloud Storage tests are skipped unless those services are running. CI runs them all.

To use Gemini, set `ANALYZER=gemini` and `GEMINI_MODEL` to a model your project can call.

## Deploy

`infra/` holds the Terraform for Cloud Run, Cloud SQL, Cloud Storage, Pub/Sub, the Cloud Function, Cloud Scheduler,
Secret Manager, IAM, and a Cloud Monitoring alert. Each service has its own service account with only the roles it needs.
After `terraform apply`, load `db/schema.sql` as the database admin, then run the *Deploy to Google Cloud* workflow. It
signs in through Workload Identity Federation, so no key is stored in GitHub.

## What has not been tested

- **It has not run on a live Google Cloud project.** The Pub/Sub and Cloud Storage paths run against emulators, and the
  Terraform is formatted and validated but has not been applied.
- **The Gemini analyzer is tested with a stubbed client**, not the live API. Everything measured above used the offline
  rules, which match phrases and will miss anything worded differently.
- The benchmarks measure correctness and query time, not the accuracy of the analysis.
- It takes transcripts as input. It does not transcribe audio.
