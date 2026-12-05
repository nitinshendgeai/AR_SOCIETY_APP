# Accounts Agent — the accounting skill

When a person gives the Accounts Agent an entry in their own words ("Draft an entry"), the agent no longer stops at
"Choose the ledger" or "enter journals yourself". It uses its **accounting skill** to work out what kind of entry it is,
and then does one of three things:

1. **Drafts it correctly** — a pending voucher (payment, receipt, contra or journal) with the right debit and credit, why,
   and what to check before approving it.
2. **Asks the one thing it still needs** — which fund, how much of an instalment is interest, which flat — never a guess.
3. **Says where it belongs** — depreciation and write-offs are not entered by hand.

Nothing is posted. Every draft is saved as **pending**; another admin or committee member approves it through the normal
voucher approval (maker-checker, closed-year locks and the audit log apply). The skill costs no AI tokens: it reads the
words itself (English, Hindi and Marathi). Claude is still used, as before, only to read a description the app cannot.

Code: `backend/app/modules/accounts_agent/assist/accounting_skill.py` (the playbook), called from `assist/entries.py`.
Screen: Accounts Agent → Draft an entry (`agent_entry_draft_screen.dart`, `agent_entry_cards.dart`).

## How an entry is sorted

1. If the person named the entry type ("Kind of entry" on the screen), that is used.
2. If the person chose a ledger, it is an ordinary entry to that ledger.
3. Otherwise the description is scored against every entry type. The clear winner is used; two equally likely types give a
   question ("Which kind of entry is it?").
4. An ordinary expense or income gets its ledger from the words ("electrician" → Repairs — Electrical), then asks if the
   words do not say.
5. Whether money came in or went out is read from the words, the ledger or the vendor; if none say, the agent asks.
6. Before an entry that settles a vendor's booked bills, the existing rules still apply: it is handed to Vendor Bills.
   A member's maintenance payment is still handed to Billing.

The person can always override: change the entry type from the card under the voucher ("Not right?"), or pick it first.

## Entry types

| Entry type | Voucher | Entry | Needs |
|---|---|---|---|
| Ordinary expense | payment | Dr expense ledger · Cr bank/cash | ledger (from words, else asked) |
| Ordinary income | receipt | Dr bank/cash · Cr income ledger | ledger |
| Purchase of an asset | payment | Dr asset ledger (office equipment / furniture / plant & machinery / land & building) · Cr bank | asset kind (from words, else asked) |
| Advance to a vendor or staff | payment | Dr Advances · Cr bank | |
| Expense paid in advance | payment | Dr Prepaid Expenses · Cr bank | |
| TDS deposited | payment | Dr TDS Payable · Cr bank | |
| GST paid to the government | payment | Dr GST Payable · Cr bank | |
| Deposit returned | payment | Dr Deposits from Members / Amenity Deposits · Cr bank | |
| Refund to a member | payment | Dr Members' Dues (that flat) · Cr bank | flat |
| Loan instalment | payment | Dr Loans (principal) + Dr Interest on Loans · Cr bank | interest part |
| Spent from a fund | payment | Dr the fund ledger · Cr bank | which fund (from words, else asked) |
| Fixed deposit made | payment | Dr Fixed Deposits · Cr bank | |
| Savings-bank interest | receipt | Dr bank · Cr Interest on Savings Bank | |
| FD interest | receipt | Dr bank · Cr Interest on Fixed Deposits | |
| FD matured | receipt | Dr bank · Cr Fixed Deposits (principal) + Cr Interest on FD | interest part |
| Deposit received | receipt | Dr bank/cash · Cr Deposits from Members / Amenity Deposits | |
| Share money received | receipt | Dr bank/cash · Cr Share Capital | |
| Loan received | receipt | Dr bank · Cr Loans | |
| Advance returned | receipt | Dr bank/cash · Cr Advances | |
| Cash withdrawn from the bank | contra | Dr Cash in Hand · Cr bank | |
| Cash deposited in the bank | contra | Dr bank · Cr Cash in Hand | |
| Petty cash topped up | contra | Dr Petty Cash · Cr bank (or cash) | |
| Expense incurred, not yet paid | journal | Dr expense ledger · Cr Outstanding Expenses | expense ledger |
| Depreciation | — | not drafted: posted from Accounts → Depreciation | |
| Writing off an amount | — | not drafted: needs a resolution first (Accounts Agent → Resolutions) | |

The guide for each type (summary, "check before approving" list, example) is in the playbook, and `GET
/api/v1/accounts-agent/entries/treatments` lists them all.

## API

`POST /api/v1/accounts-agent/entries/draft` — as before, plus:

- request: `treatment` (an entry-type key), `answers` (question id → answer, sent back with the same description);
  `voucher_type` is now optional (omit it to let the agent decide).
- response, one of: a voucher (`lines`, `voucher_type`, and `skill`: name, why, cautions, the entry, other types to switch
  to); `questions` (`message`, `questions[]` each `choice` / `text` / `amount`, and the `treatment` they belong to);
  `advice` (`title`, `message`, `route`); or the existing `redirect`.

## Teaching it a new entry type

1. Add a `Treatment(...)` to `TREATMENTS` (name, voucher kind, one-sentence summary, an example, the cautions).
2. Add its words to `_TRIGGERS` (`T("group of words", "second group", veto="…", w=weight)`: every group must be said, no veto
   word may be said; a more specific trigger gets a higher weight).
3. Add its lines to `_build()`; ask with `_ask(...)` for any fact it cannot know.
4. The tests do the rest: each entry type's example must be recognised as itself, and each must draft a balanced voucher
   that the real books accept (`tests/accounts_agent/test_accounting_skill.py`).

## What it will not do

- It never posts or approves anything, and never edits an existing voucher.
- It does not know the society's own policies (for example a capitalisation limit): its notes say what to check.
- Splitting a bank-deducted TDS on interest, or a provision reversal, is a note to the person, not an automatic entry.
