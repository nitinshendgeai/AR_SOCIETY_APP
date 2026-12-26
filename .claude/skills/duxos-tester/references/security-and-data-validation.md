# Security and data validation checklist

Use only the portions relevant to the change, but never omit a high-risk area merely because the happy path passes.

## Identity and access
- [ ] Unauthenticated and invalid/expired session requests are rejected.
- [ ] Authenticated users without the required role/permission are denied.
- [ ] Allowed roles can complete the intended action.
- [ ] Revoked/inactive users and changed society memberships are handled correctly.
- [ ] Client-side visibility is not treated as authorization evidence.

## Tenant boundaries
- [ ] User can access own authorized society data.
- [ ] User cannot read another society's records by changing IDs, filters, URLs or request bodies.
- [ ] Nested child resources, attachments, exports, search and bulk operations enforce ownership.
- [ ] Mixed-tenant input is rejected or safely partitioned according to documented behaviour.
- [ ] Tenant scope is derived from authenticated context, not trusted from the client.

## Financial integrity
- [ ] Amounts, tax, discounts, fees and totals match approved rules and rounding.
- [ ] Zero, negative, maximum, fractional and boundary values are handled intentionally.
- [ ] Duplicate requests/retries do not duplicate financial effects.
- [ ] Concurrent updates do not lose or double-apply transactions.
- [ ] Reversal, cancellation, rollback and audit history remain consistent.

## Workflow integrity
- [ ] Allowed state transitions succeed.
- [ ] Disallowed, stale and repeated transitions fail safely.
- [ ] Role restrictions apply at the backend.
- [ ] Failed operations do not leave partial state or orphaned side effects.
- [ ] Audit and notification effects match the accepted workflow.

## Privacy and resilience
- [ ] Errors do not expose stack traces, secrets or internal database details.
- [ ] Logs and test artifacts contain no credentials or unnecessary personal data.
- [ ] Provider timeout/failure and retry behaviour is safe.
- [ ] Inputs are validated and outputs do not disclose unauthorized fields.
- [ ] Test data and environment are disposable/synthetic and isolated.
