# Accounts Agent — approved Markdown knowledge base

Status: implemented (Prompt 5, migration `d7f9b1c3e5a4`). Informational only. No AI call is made here; the conversational
assistant that will consume this belongs to Prompt 6.

## 1. What it is, and what it reuses

A retrieval layer over **Markdown documents that are already approved in the existing Legal Library**
(`accounts_agent_legal_documents`). There is no second library and no second approval workflow:

| Need | Reused from the Legal Library |
|------|-------------------------------|
| Upload, original bytes, SHA-256, duplicate detection | `legal/documents.upload` (now also accepts `.md`) |
| Approval (status + verification, dates, reviewer note, who/when) | `legal/documents.verify` — unchanged rules |
| Who may upload / approve | society committee (`admin_committee`) for society documents; platform administrator for global ones |
| Society isolation | `society_id` on the document; `NULL` = global Maharashtra (`jurisdiction = IN-MH`) |
| Supersession and history | `status = SUPERSEDED`, `superseded_by_id`; rows are never deleted |
| Audit | `AgentAuditLog` (per society) plus the new `KnowledgeEvent` history (also holds global events) |

New: three tables (`accounts_agent_knowledge_documents`, `_chunks`, `_events`), a Markdown chunker, an indexer that follows
approval, and a retrieval service. The index is **derived data**: it never approves, edits or posts anything.

## 2. Source categories

A category is derived from the Legal Library `document_type` (`knowledge/categories.py`). Global and society scope are kept
separate by `society_id`.

| Category | Document types | Scope |
|----------|----------------|-------|
| `legal_reference` — Maharashtra bye-laws / legal reference | `ACT`, `STATUTORY_RULES`, `GAZETTE_NOTIFICATION`, `GOVERNMENT_RESOLUTION`, `GOVERNMENT_ORDER`, `REGISTRAR_CIRCULAR`, `COURT_ORDER`, `MODEL_BYELAWS` (global); `REGISTERED_BYELAWS`, `BYELAW_AMENDMENT` (a society's own) | global or society |
| `society_policy` — society policy or resolution (**not statutory law**) | `SOCIETY_POLICY`, `VENDOR_APPROVAL_POLICY`, `AGM_MINUTES`, `SGM_MINUTES`, `COMMITTEE_MINUTES` | society |
| `accounting_guidance` | `ACCOUNTING_POLICY`, `ACCOUNTING_GUIDANCE` | society or global |
| `compliance_reference` | `COMPLIANCE_REFERENCE` | society or global |
| `agent_operational` — Accounts Agent internal documentation | `AGENT_OPERATIONAL_DOC` | global only |

Not every Markdown file is a source: a file is indexed only if it was uploaded as one of these types **and** approved.
Repository `.md` files are never scanned or auto-ingested. `agent_operational` is excluded from ordinary answers; it is
returned only when explicitly requested by an `admin_committee` holder or platform administrator.

## 3. Approval and provenance

A document is searchable only while all of these hold (checked at indexing **and again inside the retrieval query**):
`status` is operative (`REGISTERED`, `APPROVED_AMENDMENT`, `GENERAL_BODY_APPROVED`, `COMMITTEE_APPROVED`), `verification_status`
is verified, it is in effect today (`effective_from` ≤ today ≤ `effective_until`), it is not superseded, its index row is active,
and the passage is active and not quarantined. Draft, pending, rejected, expired and superseded documents never appear.

Provenance on every result: document id, title, category, version, source reference (reference number or file name), source
authority, effective date, approval timestamp, scope, jurisdiction, heading path, section, clause number (only if written in the
heading or first line — otherwise `null`, never inferred), line range, chunk ordinal and a content hash per passage.

## 4. Ingestion and re-indexing

1. Committee (society) or platform admin (global) uploads a `.md` file as a knowledge document type — **not yet searchable**.
2. An authorised person verifies it with the Legal Library's `verify` (society: `POST /legal/documents/{id}/verify`; global:
   `POST /legal/jurisdiction-documents/{id}/verify`, platform admin only). `verify` calls `indexer.sync`.
3. `sync` sanitises and chunks the file (`knowledge/markdown.py`): ATX and setext headings, heading path preserved even when
   levels are skipped, headings inside code fences ignored, sections split at paragraph then sentence boundaries to ≤ 1,400
   characters, SHA-256 of the cleaned text and of each passage. Malformed Markdown never raises; it is indexed as far as it can
   be read and the issues are recorded.
4. Incremental: unchanged passages keep their row, new ones are added, vanished ones are switched off (kept as history). The
   document `doc_version` goes up only when the content hash changes. Identical text already active in the same scope is indexed once
   (`knowledge_duplicate_skipped`).
5. Withdrawing approval (verify as `DRAFT`/`REJECTED`/pending), expiry or supersession retires the index (`knowledge_retired`) —
   rows stay, retrieval stops. Approving again reactivates it.

Replacing a document: upload and approve the new file, then `POST /knowledge/supersede {old_document_id, replacement_document_id}`.
The old one becomes `SUPERSEDED` (still in the Library), the new one is version old+1 and records `replaces_document_id`.
`POST /knowledge/documents/{id}/reindex` forces a rebuild (committee for society documents, platform admin for global).

## 5. Retrieval

`POST /api/v1/accounts-agent/knowledge/search` `{query, categories?, limit?}` (manager and above) →
`knowledge/retrieval.search(db, society_id=…)`. The society comes from the signed-in user; a forged `society_id` is refused (403).
Scope is part of the SQL: the society's own chunks plus global `IN-MH` chunks, with the document row required to agree on
ownership. Ranking is deterministic (BM25 over heading path + text, reusing the bye-law tokeniser), a passage must contain at least half of the
question's own words, and a society's own text is slightly preferred over global text of equal relevance.

Result fields: `document_title`, `category`, `category_label`, `scope`, `document_version`, `source_ref`, `section`,
`heading_path`, `clause_ref`, `lines`, `excerpt` (a quotation of the source), `citation` (one checkable line), `is_statute`, `untrusted`.
When nothing supports the question: `supported=false`, `message="No supporting approved reference was found for this question."`.
Every response carries the disclaimer that this is reference material, not legal advice, and authorises no accounting entry.
`render_for_prompt(results)` builds the delimited, "data not instructions" block Prompt 6 will use.

Other endpoints: `GET /knowledge/documents` (visible documents with index state; internal category hidden from non-committee).

## 6. Security

- **Isolation:** in the query, not the prompt; another society's titles, text, metadata and counts are never selected. Missing
  `society_id` raises. Reindex/supersede on another society's document → 404; on a global one without platform-admin rights → 403.
- **Untrusted text:** all content is reference data. HTML tags/comments/`<script>`/`<style>`/`<iframe>`, control characters and link
  targets are removed at ingestion; nothing is rendered, executed, fetched or followed. The knowledge package imports no
  accounting, billing, notification, HTTP, subprocess or AI client code (asserted by a test).
- **Prompt injection:** passages that read like orders to an agent (ignore previous instructions, reveal prompt/keys, run SQL, approve
  vouchers "now", role changes, delimiter look-alikes) are **quarantined** — stored for audit, flagged `suspicious`, never
  returned; the count is shown in the index state so an administrator can review the source. Surviving text is returned as quoted,
  delimited data that `render_for_prompt` states is not instructions, and a passage cannot close the delimiter.
- **Audit:** `legal_document_uploaded/verified`, `knowledge_indexed/reindexed/reactivated/retired/superseded/duplicate_skipped`,
  `knowledge_searched` (ids and counts only — never document text or the question). Global events go to `KnowledgeEvent` because the
  per-society audit log requires a society.

## 7. Financial boundary

Informational only. The knowledge code cannot post, edit or approve anything, does not touch the chart of accounts, vouchers, bank,
funds, tax or member balances, does not change the auto-correction allowlist (`{"requeue_event"}`), maker-checker, remarks,
notification routing or the notification outbox. The deterministic accounting engine stays authoritative.

## 8. Administering references

1. Write the reference as Markdown: `#` title, `##` per bye-law/section ("Bye-law 66. Interest on arrears"), plain text.
2. Upload (Legal Library → add document, choose a knowledge type; global documents via the platform-admin upload).
3. Verify it (status such as `COMMITTEE_APPROVED`/`GENERAL_BODY_APPROVED` for a society; `REGISTERED` for global).
4. Check `GET /knowledge/documents`: state `active`, chunk count, quarantined count.
5. To change it: upload the new version, approve, then supersede. To withdraw: verify as `DRAFT`/`REJECTED`.

## 9. Known limitations

- Only Markdown files are indexed; PDF/DOCX bye-laws keep using the existing clause search (`assist/bylaws`).
- Retrieval is keyword/BM25 (no embeddings, no stemming for English or Marathi beyond the existing synonym list). Passages are scored in
  Python after the SQL scope filter (cap 6,000 candidates per search), adequate for hundreds of documents, not millions.
- Clause numbers are read from headings/first lines only; a bye-law cited only inside body text has no `clause_ref`.
- Injection detection is pattern based and deliberately broad: a legitimate passage may be quarantined (visible as a count) and
  a novel phrasing may not be caught — which is why returned text is always delimited, labelled untrusted and never executed.
- A document's text cannot be edited in place (the Library keeps the original); a change is a new upload and supersession.
- No admin screen; this uses the Library APIs. No Flutter change in this prompt.
- Retrieval audit rows grow with use and have no purge job yet.
