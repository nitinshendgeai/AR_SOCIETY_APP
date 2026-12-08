"""One rule for every amount a person can type, so a typo is refused with a clear message and never reaches the database:
rupees and paise (at most 2 decimal places), within what the database holds, never NaN or infinite. Use it as
`Field(ge=0, **MONEY)` (or `gt=0`); the vendor module already follows the same convention."""

# 12 digits in all, 2 of them paise: up to ₹9,999,999,999.99 (nearly ₹1,000 crore), far more than a society books in one entry.
MONEY = dict(max_digits=12, decimal_places=2)

# The longest text a person may type into a voucher's narration, and a payment's reference / bank name (database column sizes).
MAX_NARRATION = 1000
MAX_REFERENCE = 100
