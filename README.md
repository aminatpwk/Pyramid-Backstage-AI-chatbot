# Pyramid Backstage — Bilingual (Albanian/English) Booking Chatbot

FastAPI service that answers booking questions in Albanian or English,
based on **real data from the PyramidBackstage SQL Server database**
(`schema-pyramid-backstage.sql`) — the model never invents availability,
it calls tools that query `Spaces` and `Bookings` directly. It can also
**create a booking** (an `EventRequest` + `Booking` with status `Held`)
once it has gathered the required details and the user has explicitly
confirmed.

## How it works

1. User sends a message → `language.py` detects Albanian (`sq`) or English (`en`)
2. Message goes to the LLM along with 4 tools: `check_availability`,
   `suggest_slots`, `list_available_days`, `create_event_request`
3. If the date is free → LLM confirms it, naming the matching `Space`(s)
   and their `HourlyRate`/`DailyRate`, and offers to book it
4. If the date is busy → LLM asks for **duration (hours)**, **headcount**,
   and optionally **event type** (Wedding/Conference/Birthday/etc.),
   then calls `suggest_slots` or `list_available_days` and proposes real options
5. **To book:** the LLM collects organizer name, date, start time, duration,
   and headcount (asking one or two questions at a time, not all at once),
   summarizes the booking back to the user, and waits for an **explicit
   confirmation** ("yes" / "po" / "confirm") before calling
   `create_event_request` — which writes a new `EventRequest` (status `New`)
   and `Booking` (status `Held`) to the database in a single transaction
6. Reply is returned in whichever language the user used

The booking this creates is **`Held`**, not `Confirmed` — a staff member
still finalizes it from there (Matched → Quoted → Confirmed), exactly the
workflow the schema's `Status` columns are designed around.

## Schema alignment

`app/models.py` mirrors `schema-pyramid-backstage.sql` table-for-table,
column-for-column:

| Table | Used for |
|---|---|
| `Spaces` | Capacity, pricing, EventTypes/Features (comma-joined columns) |
| `Bookings` | Availability checks (read) + new rows on booking creation (write), scoped to `Held`/`Confirmed` status only counting as "occupied" |
| `EventRequests` | New row created (status `New`) every time `create_event_request` succeeds |
| `Equipment` / `EquipmentReservations` | Modeled, not yet used by any tool |
| `Quotations` / `QuotationLineItems` | Modeled, not yet used — natural next step once staff start quoting Held bookings |
| `Tasks`, `Users` | Modeled for completeness, unused by the chatbot |

**Important — booking status logic:** only `Bookings` rows with status
`Held` or `Confirmed` block a time slot (see `BLOCKING_BOOKING_STATUSES` in
`app/models.py`). `Rejected` and `Cancelled` bookings are correctly treated
as not occupying the space. This was tested directly — see the test note
at the bottom of this file.

## Setup

### 1. Install dependencies
```bash
pip install -r requirements.txt
```
Uses `pyodbc`, so you'll also need the **ODBC Driver 18 for SQL Server**
installed on the machine running this (not a Python package — OS-level):
- Ubuntu/Debian: follow Microsoft's `msodbcsql18` apt instructions
- macOS: `brew install msodbcsql18`
- Windows: usually already present, or grab the MSI from Microsoft

### 2. Point at your real database
```bash
export DATABASE_URL="mssql+pyodbc://sa:YourPassword@localhost:1433/PyramidBackstage?driver=ODBC+Driver+18+for+SQL+Server&TrustServerCertificate=yes"
```

### 3. Create the database
Either:
- **Run `schema-pyramid-backstage.sql` directly** (fastest path, what this
  code currently targets), or
- Once NuGet access is available, run `dotnet ef migrations add InitialCreate`
  against `PyramidContext` — per the note at the top of that .sql file, this
  is the better long-term path. If column shapes drift from a future EF
  migration, diff against `app/models.py` and adjust.

### 4. Run the open-source model (Qwen2.5-14B-Instruct)

**Option A — vLLM (recommended for production, needs a GPU with ~30GB VRAM
for 14B in fp16, or use AWQ/GPTQ quantized version for ~10GB VRAM):**
```bash
pip install vllm
vllm serve Qwen/Qwen2.5-14B-Instruct --port 8000
```

**Option B — Ollama (easiest for local dev/testing, CPU-friendly with quantization):**
```bash
ollama pull qwen2.5:14b
ollama serve
export LLM_API_BASE="http://localhost:11434/v1"
export LLM_MODEL_NAME="qwen2.5:14b"
```

Both expose an OpenAI-compatible `/v1/chat/completions` endpoint, which is
what `app/llm_client.py` calls.

### 5. Run the API
```bash
uvicorn app.main:app --reload --port 8080
```

### 6. Test it
```bash
curl -X POST http://localhost:8080/chat \
  -H "Content-Type: application/json" \
  -d '{"message": "A është e lirë salla kryesore për dasmë me 50 vetë më 5 korrik?"}'

curl -X POST http://localhost:8080/chat \
  -H "Content-Type: application/json" \
  -d '{"message": "Is the Main Hall available for a wedding with 50 guests on July 5th?"}'
```

## Switching to a different model later

Everything outside `app/llm_client.py` is model-agnostic (plain OpenAI-style
tool calling). To swap models, change `LLM_MODEL_NAME`/`LLM_API_BASE`, or
uncomment the Claude API path at the bottom of `llm_client.py`.

## How booking creation works (`app/booking_creation.py`)

This is the **only** place in the app that writes to the database —
`app/availability.py` stays read-only.

`create_booking()`:
1. **Re-checks availability at write time** (not just relying on what the
   LLM saw earlier) — guards against a race condition where the slot got
   booked by someone else between the LLM's last `check_availability` call
   and now.
2. Picks the smallest `Space` that fits the headcount/event type and is
   actually free for the requested window.
3. Inserts one `EventRequest` row (`Status="New"`) and one `Booking` row
   (`Status="Held"`), linked together, in a **single transaction** — if
   either insert fails, both roll back, so you never get an orphaned
   `EventRequest` without a matching `Booking`.

The LLM only calls this tool after collecting all required fields
(organizer name, date, start time, duration, headcount) **and** getting an
explicit confirmation from the user — this is enforced in the system
prompt (`app/prompts.py`, rules 7-11), not in code, so it depends on the
model reliably following instructions. See "Production notes" below for
why you may want a code-level confirmation gate too, not just a prompted one.


## Testing note

The availability logic (`app/availability.py`) was verified against an
in-memory SQLite DB seeded with two `Spaces` and two `Bookings` — one
`Held` (correctly blocks its Space) and one `Cancelled` (correctly does
**not** block its Space), confirming `BLOCKING_BOOKING_STATUSES` behaves
as intended. `Uuid` primary keys were used instead of the MSSQL-specific
`UNIQUEIDENTIFIER` type so this test harness works without a live SQL
Server instance — in production, SQLAlchemy maps `Uuid` to
`UNIQUEIDENTIFIER` automatically on the `mssql` dialect, so no behavior
changes against your real database.

Booking creation (`app/booking_creation.py`) was verified the same way:
a successful booking correctly writes one `EventRequest` (`New`) + one
`Booking` (`Held`); attempting to book the same Space/window again
correctly raises `BookingCreationError` instead of double-booking;
requesting a headcount no Space can fit correctly raises an error too;
and in both failure cases, no rows were left in the database (the
single-transaction commit means partial writes don't happen).

[Relevant Backend Project](https://github.com/aminatpwk/Pyramid-Backstage-API)
