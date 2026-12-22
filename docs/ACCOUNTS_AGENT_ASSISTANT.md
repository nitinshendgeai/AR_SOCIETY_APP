# Accounts Agent — OpenAI conversational assistant (Prompt 6)

The assistant **explains**. The deterministic Accounts Agent (worker, rules, findings, proposals, maker-checker, controlled
auto-correction, notifications, audit) remains the only authority for accounting outcomes, and works with the assistant switched off.

## Flow

`Flutter → authenticated API (manager-and-above) → society + permission checks → chat service → OpenAI (Responses API)`
`↔ read-only backend functions (existing services) → answer + server-made sources → stored conversation`.

OpenAI never sees a database, a connection string or a society id. It receives the question, a few recent turns and the *trimmed*
results of the read-only functions it asks for. Requests use `store=False` and an opaque per-user hash (`safety_identifier`);
no name, email, society name or id is sent. Text a user types goes to the provider: tell users not to paste personal data.

## Configuration (server side only)

| Variable | Default | Meaning |
|---|---|---|
| `ACCOUNTS_AGENT_AI_ENABLED` | `false` | Master switch for the deployment. |
| `OPENAI_API_KEY` | empty | Secret. Read only by `chat/openai_client.py`; never returned, logged or sent to the app. |
| `OPENAI_MODEL` | `gpt-5.4-mini` | Change without code. Must be a model your key can use with the Responses API and function calling. |
| `OPENAI_TIMEOUT_SECONDS` / `OPENAI_TOTAL_TIMEOUT_SECONDS` | 30 / 60 | One request / a whole answer incl. retries and function rounds. |
| `OPENAI_MAX_RETRIES` | 2 | Extra attempts for **transient** failures only. |
| `OPENAI_MAX_OUTPUT_TOKENS` | 1200 | Per provider request. |
| `CHAT_MAX_TOOL_ROUNDS` | 4 | Function-call rounds per answer (the last is forced to answer). |
| `CHAT_MAX_MESSAGE_CHARS` / `CHAT_MAX_ANSWER_CHARS` | 2000 / 6000 | Request and stored-answer bounds. |
| `CHAT_HISTORY_MESSAGES` / `CHAT_HISTORY_CHARS` | 8 / 6000 | Recent turns sent to the model (no summaries: older turns are dropped). |
| `CHAT_MAX_MESSAGES_PER_CONVERSATION` | 200 | Then "start a new conversation". |
| `CHAT_RATE_LIMIT_PER_MINUTE` | 10 | Per user, per process. |
| `CHAT_MAX_INPUT_TOKENS_PER_QUESTION` | 8000 | Estimated input (instructions, function list, recent turns, passages, question). Older turns, then passages, are dropped to fit; a question that cannot fit alone is refused (422). |
| `CHAT_MAX_OUTPUT_TOKENS_PER_QUESTION` | 2000 | Output ADDED UP over every provider request of one question (each request is also capped by `OPENAI_MAX_OUTPUT_TOKENS`). |
| `CHAT_MAX_TOKENS_PER_QUESTION` | 10000 | Input + output over every round of one question; also the most one question reserves. |
| `CHAT_MAX_TOKENS_PER_CONVERSATION` / `CHAT_MAX_QUESTIONS_PER_CONVERSATION` | 30000 / 20 | One conversation. Tokens block AI questions (local answers continue); the question count blocks everything. |
| `CHAT_RESERVATION_SECONDS` | 150 | A reservation of a question that never finished (a crash) is ignored after this. |

The assistant is available to a society only when **all** hold: the switch is on, a key is set, the society's plan includes AI (existing
`assist/entitlement.py`, set by the platform administrator), and tokens remain in the plan allowance and in the committee's own monthly
budget (`token_guard`, feature `chat`). Otherwise `POST …/messages` returns 200 with `ai_available:false` and a reason, nothing is stored,
and `GET /accounts-agent/chat/status` says why. The worker, monitoring, findings, notifications and approvals never import this package.

### Railway
Set the variables on the **web (API) service only**. The worker does not need them. Do not put them in any Flutter or public build
configuration. Rotate the key in the OpenAI dashboard and in Railway Variables if it is ever exposed. The migration `e8a0c2d4f6b5`
runs with the usual `RUN_MIGRATIONS=true`. Nothing is deployed by this change.

### Health and troubleshooting
- `GET /accounts-agent/chat/status` (signed in): `ai_available`, `code` (`not_configured`, `not_included`, `over_budget`), `reason`.
- `not_configured`: switch/key missing, or the `openai` package is not installed (`pip install -r requirements.txt`).
- Users see "The assistant is unavailable right now" (HTTP 503, header `X-AI-Error`: `auth`, `quota`, `bad_request`, `server_error`, `unavailable`,
  `provider_error`), 504 (`timeout`) or 429 (`rate_limited`). The server log has one line per failed attempt with only the *kind* and HTTP status
  (`assistant provider request failed: kind=auth status=401`): `auth` = wrong/revoked key, `quota` = billing, `bad_request` = unsupported model or parameter.
- Audit trail (`GET /accounts-agent/audit-logs`): `chat_answered`, `chat_failed`, `chat_action_refused`, `chat_conversation_*` (ids, counts, tool names; never text).

## API (`/api/v1/accounts-agent/chat`, all manager-and-above)

`GET /status` · `POST /conversations` · `GET /conversations?status=active|archived` · `GET /conversations/{id}` ·
`PATCH /conversations/{id}` (rename, archive/restore) · `DELETE /conversations/{id}` (messages are removed for good; the audit trail keeps the fact) ·
`POST /conversations/{id}/messages` (`content`, optional `request_id` — a repeat returns the stored answer, a pending twin gets 409).

## Conversation design

`accounts_agent_chat_conversations` (society, user, title, status, counts, timestamps) and `accounts_agent_chat_messages` (role, content, status
`pending|ok|failed|refused`, request id, model, input/output tokens, `sources` JSON, `access`). A conversation is private to its user **in its
society**: every query filters on both ids; another user's (even an administrator's) or another society's id is a 404. Permissions are
re-read on every request. An answer that used information needing a higher permission (`access=admin_committee`) is withheld from the reader, and
from the model's history, if they no longer hold it. Provider failures keep the question (`failed`) so it can be retried with the same request id.

## Read-only functions offered to the model

`get_accounts_agent_status`, `get_monitoring_summary`, `list_findings`, `get_finding_details`, `get_finding_remarks`, `list_proposals`,
`get_proposal_details`, `get_auto_correction_status`, `get_notification_status` (admin/committee only; state and counts, never alert text or
recipients), `search_approved_knowledge`. None takes a society id; ids from the model are looked up inside the caller's society only;
arguments are validated against strict schemas; results are bounded; failures return a short message. There is no write function, no SQL and
no code execution. Each answer's `references` (findings/proposals looked at) and `citations` are recorded **by the server**.

## Knowledge and citations

Before the model runs, the app searches the approved knowledge base (Prompt 5) for the question and gives the model the passages in a delimited
`<reference_data>` block marked `[K1]…`; the model may search again. Citations carry document title, category (society policy is labelled "not
statutory law"), version, section, clause (only if written in the passage), source reference and excerpt. A `[K#]` the server did not produce is
removed; only cited passages are shown; a clause/section number in the answer that no retrieved text contains is flagged. Without support the
model is told to answer "No supporting approved reference was found for this question." Operational documentation needs admin/committee, as in Prompt 5.

## Financial safety

Defence is structural: no write function exists; the allowlist (`requeue_event`) is unchanged and not imported; the assistant imports no posting,
proposal, learning or accounting-service code (tests). A request to change records ("approve", "correct", "cancel", "requeue", "make admin"…) is
answered with the existing workflow, without a provider call. Prompt injection in documents is quarantined at indexing; in function results or
user text it can at worst make the model *ask* for a function, which is permission-checked, scoped and read-only.

## Anthropic

`assist/claude.py` (bye-law wording, entry reading, contract review; `ANTHROPIC_API_KEY`), the society setting `llm_provider` (`disabled|anthropic`,
`schemas/agent.py`) and the platform-admin AI-plan screen (`platform_admin.py`, Flutter `platform_ai.dart`) still use Anthropic and are **unchanged**
(`services/llm.py` is a provider-neutral stub). The `openai>=3,<4` dependency was added beside `anthropic`; nothing was removed: their callers exist, no replacement was requested, and removing them
would break those features. The new assistant uses OpenAI only; the two share the plan entitlement and token budget (`assist/token_guard.py`). The society's `llm_provider` setting does not gate the assistant; the platform switch, plan and the committee budget (0 = never call AI) do.

## Limitations
- Rate limiting is per process (several API instances multiply the limit); the token budget is the global bound.
- Older turns are dropped, not summarised. No streaming. Answers are not translated by the server; the model replies in the user's language.
- The assistant cannot see vouchers beyond what findings/proposals expose, and has no tool for general ledger questions.
- Unverified live behaviour: no real OpenAI call was made in tests (all provider responses are mocked); validate the model name and a real
  tool-calling round trip in staging before relying on it.

## Local-first answers and token controls

**Order of work for every question** (`chat/service.py::send_message`): (1) a request to change records is refused with the workflow (no tokens, as before); (2) `chat/local.py` classifies the question with fixed patterns and, if it clearly asks for a status, a count, a list, a finding or proposal by id, the automatic-correction setting, alert delivery state or the AI usage, answers it from the same read-only functions the model could call, with deterministic wording: **no provider call, 0 tokens, and it works when AI is off, not in the plan, or over allowance**; (3) anything else (explanations, reasons, comparisons, bye-law interpretation, "should we…", anything over 300 characters) goes to the provider path: approved passages are retrieved first, permissions and society isolation apply as before, the input is fitted to the per-question limit, the allowance is **reserved**, then the provider is asked. Whether a model is needed is never decided by a model.

**Usage** is recorded per answer (`input_tokens`, `output_tokens`, summed over every tool round; a failed question keeps whatever the provider reported before failing; the sources record the estimate, the reservation and the rounds), per conversation (`accounts_agent_chat_conversations`: tokens, questions, local and AI-assisted answers) and per month (`accounts_agent_ai_usage`, feature `chat`; local answers count under `answered_locally` with zero tokens). `GET /status` and every send return a `usage` block: the month (budget = the LOWER of the plan allowance and the committee budget, spent, remaining, % used, warning level), the conversation (tokens, questions, limits, local/AI counts) and the latest answer (tokens, source, estimate).

**Concurrency (one allowance for every AI feature).** `token_guard.reserved_tokens()` is the sum of every unexpired hold on the society's allowance. The assistant holds its share on its pending message (`reserved_tokens` / `reserved_until`); bye-law answers, entry reading (Draft an Entry) and contract review hold theirs on their usage row through `token_guard.reserved_call()` (admitted when the estimate fits, held at the most the request can use: its input plus its whole reply cap, 5 minutes at most). Both are committed under a row lock on the society's agent settings, so a simultaneous request of ANY feature sees them and cannot spend the same remainder; the hold is replaced by the provider's reported usage when the request finishes, fails or raises. Usage counters are incremented by the database (`col = col + n`), and the month's first usage row is created safely under a race.

**Provider usage and retries.** Usage the provider reports is counted once, also for a response that failed (`status: failed`) or could not be read, and across retried attempts. An attempt that fails with no usage report cannot be priced: it is counted apart (`unknown_usage_calls` on the usage row, `unknown_usage_attempts` in the audit) and never assumed to be free. A request answered with no usage block is counted the same way.

**Natural wording.** The local router accepts short factual phrasings ("How is monitoring?", "Any open findings?", "Show pending approvals", "How many proposals are waiting?", "Any failed notifications?", "Is auto correction on?"). A list or count narrowed by something it cannot apply (a vendor, a flat, a date, a topic) and anything asking for an explanation, comparison or opinion goes to the provider path.

**Warnings.** When the month's allowance passes 75%, 90% and 100% one notification job is queued per society, month and level (idempotent), through the existing outbox and Treasurer-first routing. At 100% AI answers pause; findings, monitoring, approvals and local answers keep working.

**Known limits.** The input estimate is about three characters per token (conservative for English, rough for Devanagari); the provider's own count replaces it afterwards, so a request can overshoot its reservation by the estimation error (at most one request). An attempt that failed without any usage report is counted as unknown usage, not priced. Rate limiting stays per process. The 8,000 / 2,000 / 10,000 per-question and 30,000 / 20 per-conversation limits apply to the assistant; the other AI features keep their own fixed input and reply caps and share the allowance.
