# Phase 7: Shifting Charges screens

Status: Implemented, not yet deployed
Scope approved: the proposal as written, field APK left out (product owner, 2027-01-01, "Approve and build").

## Findings

- The backend is complete (`docs/MODULES/SHIFTING.md`); `mobile/` has no shifting screen, route or menu entry.
- Shifting receipts already appear in the Receipts Register.
- The app builds menus and route guards from form codes; shifting has permissions but no form code.
- The API says what may be done with one request (`can_decide`, `can_collect`, `can_cancel_receipt`) but not whether the
  user may create or configure, or which flats a resident owns. The screens need that.
- To reuse: `AppPage`, `AppFormPage`, `AppDataTable`, `KpiGrid`, `PdfActions`, `RegisterPeriodBar`, `AppSheetFrame`,
  `AppErrorBanner`, `saveFileBytes`, `approvals_hub_screen.dart`.

## Proposal

### Where it appears

| Who | Menu | Opens |
|---|---|---|
| Admin, committee, manager | Billing > **Shifting Charges** | Requests, Register, Settings |
| Resident (owner or co-owner) | My Home > **Shifting** | Own requests and receipts |
| Approver on a phone | **Approvals** > Shifting requests | Requests waiting for them |

No bottom-bar tab is added or replaced.

### 1. Requests list (office)

Desktop: table. Phone: cards. Filter chips: Waiting approval, To collect, Collected, All; plus Inward / Outward, flat search.

```
Shifting Charges                                    [Register] [Settings] [+ New request]
(Waiting approval 2) (To collect 3) (Collected) (All)        [Type v]  [Search flat]
Request        Flat    Type     Tenant       Shifting on   Amount    Status
SHF/26-27/0004 A-101   Inward   Asha Rao     12-01-2027    5,000     Waiting approval
SHF/26-27/0003 B-204   Outward  N. Shah      05-01-2027    5,000     Approved · on bill INV-91
```

### 2. New request (office and resident), `AppFormPage`

Flat (searchable; a resident picks only from flats they own), Inward / Outward, shifting date, tenant (pick from the
flat's tenants or type a name), contact number, remarks, attach up to 5 files. The amount is shown, not typed. If the
flat already has an open request of that type, the server's message is shown with a link to it.

### 3. Request detail (the one place for every action)

```
SHF/2026-27/0003 · B-204 · Outward              [Approved]
Owner · Tenant · Contact · Shifting date · Amount Rs. 5,000
Requested by … · Approved by …                  Documents (2)

! Maintenance bill INV-91 has "In & Out Charges" Rs. 5,000 (Paid)
  [It is this charge]  [Not this charge]

Receipt RCP-2026-27-00012 · Issued · Pending verification    [View receipt] [Cancel receipt]

                                   [Reject] [Approve]  or  [Collect Rs. 5,000]
```

- Only the buttons the server allows are shown. The maker sees "Another person must approve this".
- Receipt status and posting status are two separate chips.
- The billed-charge panel holds link, dismiss (reason), close (part paid: Accounts chooses covered / not covered, with a
  note) and reopen. Collect stays disabled with the reason until it is settled.

### 4. Collect (bottom sheet on phone, dialog on desktop)

Date, mode, reference (required unless cash), bank name, remarks. Amount is read-only. One Collect button, disabled while
saving. Success offers View receipt. The cash or bank ledger is the society's default; no picker in this version.

### 5. Receipt

The existing printed layout through `PdfActions` (view, print, share). Reprinting makes no entry.

### 6. Register

`RegisterPeriodBar`, Date / Flat / Ledger switch, filters (wing, flat, owner, tenant, type, receipt no., status), total
tiles (`KpiGrid`), a ledger check line ("Agrees with ledger" or the difference), table or cards, PDF, Excel, CSV.
A second tab, **On maintenance bills**, shows the older billed charges.

### 7. Settings (admin and committee)

Inward and outward amounts; ledger names shown read-only; GST shown off and not switchable. If a ledger of the same name
sits in another group, the server's message is shown with "Move it into the shifting group".

### 8. Warnings (never block)

- Flat detail and the move-in / move-out sheet: "1 shifting charge of Rs. 5,000 not yet collected", with a link.
- Fines & Charges: show the server's warning after adding a charge worded like shifting.

### 9. Resident

Cards: request, status, amount, receipt. New request (owners and co-owners), withdraw while waiting, view receipt.
Others see "Shifting requests are made by the flat's owner".

### States, looks, languages

Loading skeleton, empty ("No shifting requests yet"), not set up ("Ask an administrator to save the shifting amounts"),
error with retry, permission denied, success toast. Light and Command deck. All text through `context.tr`, with Hindi and
Marathi added. No new shared component, colour, breakpoint or dependency.

## Needs your approval beyond the screens

1. **Two form codes**, `shifting` (admin, committee, manager) and `my_shifting` (Resident), with a data migration, so the
   menu, route guard and Forms Matrix control who sees the screens. An Accounts Entry user given the collect permission
   also needs the form granted to their role.
2. **Small API additions**: `GET /shifting/me` (what I may do, amounts, my flats) and `can_withdraw`, `can_settle` on a
   request. No table changes.
3. **Field APK**: recommended not to include it, as in the approved plan. Residents who use the Android app will not see
   Shifting there; they use the website, or the office raises the request. Including it means adding `my_shifting` to the
   field edition.

## Acceptance criteria

1. At 390 px and 1440 px, in both looks and in Marathi, no screen overflows and the main button is fully visible.
2. A user without the form code sees no menu entry and a typed URL is turned away.
3. The request's maker sees no Approve button.
4. Collect is unavailable while a billed charge is unsettled, and the reason is on screen.
5. A receipt awaiting the Treasurer shows "Pending verification".
6. No warning stops a move-in or move-out.
7. Register totals on screen equal the exported file's.
8. `flutter analyze` and `flutter test` pass, with widget tests for the list, form, detail, collect and register.

## Order of build, if approved

a) form codes and API additions; b) list, form, detail, approvals row; c) collect and receipt; d) register and settings;
e) resident screen and warnings. Screenshots need a local demo backend, never production.

## Implementation notes (after approval)

- Screens in `mobile/lib/features/shifting/`; routes `/shifting`, `/shifting/mine`, `/shifting/new`,
  `/shifting/requests/:id`, `/shifting/register`, `/shifting/settings`.
- Menu: **Finance & Maintenance > Shifting Charges** and the resident's **Payments > Shifting** (the app's group names;
  the proposal called them Billing and My Home).
- Approvals row: admin and committee only, and not in the field APK.
- API additions: `GET /shifting/me`, `GET /shifting/flats/{flat_id}/people`, `can_withdraw` / `can_settle` /
  `can_reopen` on a request. Migration `e9c4f6a1b3d5` adds the two form codes; no table changes.
- Differences from the proposal: after collecting, the receipt appears on the same page with share and download (no
  separate "View receipt" prompt); ledger balances are a line beside the ledger check, not tiles; the register table on
  screen leaves out the Society column (the files keep it); on a phone the register filters are folded away; the
  collect button in the sheet reads "Issue receipt".
## Test results

2027-01-01:

- `flutter analyze --no-fatal-infos`: no errors or warnings. `flutter test`: 1438 passed. `flutter build web`: both the
  web and the field edition build.
- Backend `tests/shifting` and `tests/rbac`: 111 passed, 19 skipped. Migration check on PostgreSQL passed (upgrade,
  grants, downgrade, upgrade).
- Widget tests (`mobile/test/shifting_test.dart`): six screens at 390 and 1440 px, both looks, English and Marathi, without
  overflow; menu and route guard; maker has no Approve; Collect off while a billed charge is unsettled; reference
  required for UPI; "Pending verification" shown; register totals shown as the server sends them; duplicate request
  offers the open one.
- Seen in a browser against a local backend with made-up data (390 and 1440 px, Light, English): list, request,
  receipt, new request, register, settings, Approvals, and the resident's list. Collect, the billed-charge panel and
  the unpaid warnings were not looked at there; Command deck, Hindi and Marathi were not looked at by eye.
- Not tested: a real phone; Hindi wording review; register export opened from the app.
## Follow-ups (out of scope)
- Cash or bank ledger picker on the collect sheet.
- Push notification that opens the request.
