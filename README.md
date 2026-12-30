# VisitDesk

**Ritesh Nipane · Shramii AI/ML internship assignment**

VisitDesk simulates tomorrow’s repair calls. A customer can confirm, cancel or move an appointment, ask a question in Hindi or English, and request no more calls. A dispatcher sees which reservations are ready and which need attention. All names, prices and conversations are fictional.

[Agent flow](docs/flow.svg) · [Integration design](docs/integration.pdf) · [Test results](docs/results.json) · [Training examples](data/training.jsonl) · [Demo captions](docs/walkthrough.srt)

## Reviewer guide

**All eight required cases and two additional calls passed.** See [the ten outcomes](docs/results.json), [the queries and returned records](docs/database-evidence.json) and the two LangSmith recordings below.

| Demo time | What to check |
| --- | --- |
| 00:00 to 00:42 | Starting schedule, keypad, Hindi extraction and confirmation |
| 00:42 to 01:00 | Sourced visit fee and an unsupported repair price |
| 01:00 to 02:06 | Retry, urgent escalation, opt-out, reversal, ambiguous time, a full slot and the waiting list |
| 02:06 to 02:42 | PostgreSQL constraints and schedule, MongoDB document and human handoffs |
| 02:42 to 03:00 | Updated dispatch list and [successful confirmation](https://aws.smith.langchain.com/public/5f43a86c-c4b0-4a13-b0e6-703ec004e2a9/r) compared with a [rejected conflicting event](https://aws.smith.langchain.com/public/7a0084a8-ac80-4efd-a1f0-3bae77b8d458/r) |

The three-minute demo has an AI-generated English voiceover and synchronized captions. The simulator screens show the local Qwen run with SQLite. The database panels show a separate ten-call run with PostgreSQL and MongoDB. The linked records let you inspect each result independently.

## Try it

Use Python 3.12. The commands below use PowerShell in the repository root. On Linux or macOS, activate with `source .venv/bin/activate`.

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python run.py web
```

Open [localhost:5050](http://127.0.0.1:5050). A new browser tab starts an isolated service day. Without an environment file, the app uses SQLite and a small rule-based extractor. This lets you exercise the graph, transactions, FAQ matching and UI without an API key. Use the full configuration below to evaluate the LLM and both databases.

1. Choose **Run 10 calls** to run the assignment cases, one cancellation and one Hindi confirmation. The first model call can take longer while Ollama loads the model.
2. Check **Decisions → Human handoffs**. C06 reports a burning smell. C07 requests an unknown repair price.
3. Open C05 from the timetable. Reply `17:00` without pressing another key. The original request for 09:00 was full. The agent reuses the problem and landmark and schedules the accepted alternative.
4. Choose **New day** for another isolated run. In **Call simulator**, select C10, press **1**, choose **हिन्दी** and send. You can also send the key and details as separate turns.
5. Try **Visit fee** and **Unknown cost**. The first cites the guide. The second asks a person to help. Use **Data inspector** for the schema, schedule query, saved document and handoff query.

Optional browser speech controls use the browser’s speech APIs. Dictation needs permission and may use an external speech service. Use mock replies only. Typed input works independently. The app never dials a telephone.

## Full setup

Use Docker Compose for PostgreSQL and MongoDB. Ollama runs on the host. The default local model is Qwen 2.5 Coder 7B Instruct Q4_K_M. Choose a model supporting structured JSON output. Start Ollama first, then run the following.

```powershell
docker compose up -d --wait
ollama pull qwen2.5-coder:7b-instruct-q4_K_M
if (!(Test-Path .env)) { Copy-Item .env.example .env }
python run.py web
```

If you already have an `.env` with a key, keep it and add any missing settings shown below. Shell variables override the file.

```dotenv
DATABASE_URL=postgresql+psycopg2://visitdesk:demo-local@127.0.0.1:55432/visitdesk
MONGO_URI=mongodb://127.0.0.1:57017/
EXTRACTOR=ollama
MODEL=qwen2.5-coder:7b-instruct-q4_K_M
MODEL_BASE_URL=http://127.0.0.1:11434/v1
LANGSMITH_PROJECT=visitdesk
LANGSMITH_TRACING=false
```

For another OpenAI-compatible provider, set `EXTRACTOR=openai`, `MODEL_BASE_URL`, `MODEL` and `MODEL_API_KEY`. Only send fictional text. Set `MODEL_TIMEOUT` in seconds if needed. An unavailable model queues a handoff. The application never silently replaces a configured live database with SQLite. The database ports bind to loopback and the credentials are for a local demonstration.

When finished, `docker compose stop` stops the databases and retains their volumes.

## Agent flow

![Agent flow](docs/flow.svg)

- **Calling agent** records every event, including a wrong digit or no answer. A durable opt-out blocks the next call. Hazard and opt-out checks precede model extraction.
- **Detail agent** uses a LangChain chat prompt and a Pydantic schema for structured output. A time-only reply is parsed directly. Follow-up replies can supply one missing field at a time. A clarification that makes no progress goes to support.
- **Knowledge branch** retrieves an unambiguous passage by bilingual topic phrases from [the service guide](data/faq.json). In model mode, a second structured LangChain call must return supporting text from that passage. The app displays the approved passage with its source ID. Ambiguous matches, unsupported questions or failed extraction route to support. This small corpus uses lexical retrieval and can miss paraphrases.
- **Decision agent** handles cancellation, clarification, retry and escalation. Python and SQL choose the appointment. A model cannot write to a calendar. Each outcome includes a reason. The human branch persists an urgent or support queue item and pauses automated calls.
- **Persistence** saves the response, booking change, waiting-list promotion and pending document together. A subsequent event loads the last turn. Reusing an event ID with the same content replays the result. Conflicting content is rejected. Each graph invocation handles one event.

## Scheduling assumptions

Each mock campaign represents one service day in India, calculated on creation. Campaigns are independent, including their opt-out flags. A production platform would store consent against a shared customer identity. Three technicians each have four fixed start times. All four waitlisted customers have pre-approved any freed time.

A cancellation releases the original slot. A move secures a replacement first. The first eligible standby customer takes the released time. For multiple free technicians the least busy wins, with technician ID breaking ties. Ambiguous, unanswered and full-slot cases keep a reservation on hold. Only confirmed, rescheduled and promoted visits are dispatchable. After a wrong key or no answer the operator can retry once. The simulator does not run a background dialler.

## Why two databases?

| Store | Records and rationale | How to verify |
| --- | --- | --- |
| PostgreSQL | Customers, technicians, visits, schedules, queue and call responses share foreign keys and transactions. One campaign row serializes scheduling writes. A unique key on campaign, technician and slot rejects duplicates. | [Schema](agent/schema.sql) and **Data inspector → Schedule query** |
| MongoDB | The `visitdesk.calls` collection holds nested transcripts, variable extracted fields, decisions, FAQ sources and routing steps. Events are upserted by stable ID. | **Call document** and **Human query** |
| SQL outbox | The transaction keeps a JSON copy so a failed MongoDB write is recoverable. Pending items are retried on the next write or by the flush command. | Check the footer for pending delivery. In sandbox mode the inspector labels the local outbox explicitly. |

A visit version rejects stale user turns after a slow model call. SQL commits before document delivery. A provider timeout cannot undo a committed schedule change. A production implementation would add a scheduled outbox worker and retention rules.

## Verification and evidence

```powershell
python -m pytest -q
python run.py evaluate
python run.py inspect --campaign CAMPAIGN_ID
python run.py flush --campaign CAMPAIGN_ID
```

The inspect command saves the schedule, first call and handoff query results in `.working/database-evidence.json`. To use a different output directory, pass `--output DIRECTORY` to both evaluate and inspect.

The evaluation prints its campaign ID and writes `.working/results.json`. Substitute that ID above. Inspect and flush require MongoDB. Two connected tests run when both database URLs are set. They replay each call and race two requests for the last slot. The suite uses a repeatable extractor and isolates each service day. Without those URLs, the two connected tests skip and the remaining tests run locally. They cover simultaneous requests for the last slot, database constraints, opt-outs, retries, model failure and document redelivery.

The checked-in [evaluation](docs/results.json) used local Qwen through Ollama, PostgreSQL and MongoDB. [Database evidence](docs/database-evidence.json) includes the same campaign ID, ten schedule rows, one saved call document and the two human handoffs. The first eight calls reproduce the assignment in order. The last two exercise the waiting list and a normal confirmation. The [ten JSONL rows](data/training.jsonl) are examples for the extraction schema. No training was performed.

| Case | Expected behavior |
| --- | --- |
| 1 · Press 7 | Save the digit and offer one retry |
| 2 · No answer | Record the result and keep the reservation |
| 3 · Confirm, then unavailable | Ask whether to cancel or move |
| 4 · After lunch, maybe | Ask for a precise time |
| 5 · Full time | Retain the booking and offer 17:00 |
| 6 · Burning smell | Open urgent human review |
| 7 · Unknown repair cost | Abstain and route to support |
| 8 · No more calls | Save opt-out and suppress later calls |

## LangSmith

Add `LANGSMITH_API_KEY` privately to `.env`. If the dashboard is `aws.smith.langchain.com`, set `LANGSMITH_ENDPOINT=https://aws.api.smith.langchain.com` for that workspace. The first command below captures the two run trees locally. The second records only the two synthetic trace examples in the configured LangSmith project and checks the status of each hosted root. Set `LANGSMITH_TRACING=true` only if you want every simulated call traced.

```powershell
python run.py traces --output .working/local
python run.py traces --online --output .working/hosted
```

| Reviewer link | What happened | Offline copy |
| --- | --- | --- |
| [Confirmed visit](https://aws.smith.langchain.com/public/5f43a86c-c4b0-4a13-b0e6-703ec004e2a9/r) | C10 confirms the reserved 17:00 visit. | [13 spans](docs/traces/confirmed.json) |
| [Conflicting event](https://aws.smith.langchain.com/public/7a0084a8-ac80-4efd-a1f0-3bae77b8d458/r) | A second payload uses the confirmation ID for a cancellation. The calling agent raises a conflict before changing the schedule. | [2 spans](docs/traces/conflict.json) |

These are recordings of local LangGraph executions imported into LangSmith. The shared data includes the mock input and outcome, span names, timings and error information. The second trace deliberately exercises a failure. The online command creates private runs for any new test.

On Windows, `CheckConnected.cmd` runs both external checks. It starts local Ollama if needed, records two private mock traces, starts the Compose services, installs dependencies in a project virtual environment, and runs the live tests. It saves verification results under `.working/hosted` and `.working/live`. To run just one group, use `python check_connected.py traces` or `python check_connected.py databases`.

### If LangSmith rejects a request

On Windows, run `RetryTraces.cmd` and select the exact host visible in the LangSmith address bar. It checks access to the selected region before tracing. If the project check returns HTTP 401 or 403, verify that the personal token is active and belongs to that region and workspace. For a specific workspace, add `LANGSMITH_WORKSPACE_ID` in the private environment file. If project access succeeds but ingestion fails, check permission to create traces and projects. Keep credentials out of screenshots, commits and support messages.

Use `CheckDatabases.cmd` to verify the two databases separately. No LangSmith account is needed for that command. Each check writes a status under `.working/`.

## Re-record with the live databases

For the connected recording, start Docker Desktop, run the database check above, and use the project virtual environment. This optional tool also needs Node.js, Chrome, Ollama and the local model. It captures actual browser states, overlays timed captions and stops if either database cannot be verified.

```powershell
python -m pip install imageio-ffmpeg
npm install --no-save --no-package-lock playwright
python check_connected.py video
```

The three-minute MP4, captions and a contact sheet are written under `.working/video`. The video command selects the local Compose ports from `.env.example` so the recording cannot accidentally use a production database.

## Repository guide

| Location | Contents |
| --- | --- |
| `agent/graph.py` | State, conditional edges, escalation and turn handling |
| `agent/language.py` and `agent/faq.py` | Structured extraction, input checks and retrieval |
| `agent/store.py` and `agent/schema.sql` | Scheduling, transactions and outbox |
| `agent/web.py`, `templates/` and `static/` | Local Flask API and browser controls |
| `tests/` | Assignment cases, regression tests and live database check |
| `docs/` | Flow, integration page, run evidence and captions |

The integration document describes the proposed booking-platform APIs and webhooks. The current application is a local simulator. It has no production login, live phone provider or external dispatch integration.
