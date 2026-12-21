"""The Accounts Agent's accounting skill: given an entry in the person's own words, work out what KIND of entry it is
and book it the way a housing society's accountant would — or ask the one thing that is missing, or say where it
belongs. It never posts anything: the entry becomes a pending voucher that another person approves.

The playbook below is the whole skill. Each entry type ("treatment") knows
  * how to recognise itself (English, Hindi and Marathi words; nothing here costs an API token),
  * the voucher it needs (payment, receipt, contra or journal) and the debit and credit ledgers,
  * why that is the right entry, and what to check before approving it.
To teach the agent a new entry type, add one `Treatment` to TREATMENTS and one `Trigger` to its entry in `_TRIGGERS`.

How an entry is sorted (decide()):
  1. If the person named the entry type, that is used.
  2. Otherwise the description is scored against every treatment; the clear winner is used.
  3. Two equally likely treatments, or none and no way to tell money in from money out, give a QUESTION with the
     choices, never a guess.
  4. A treatment that lacks a fact (which fund, how much interest, which flat) asks for exactly that fact.
  5. An ordinary expense or income is left to the entry flow, which picks the ledger from the description (see
     ledger_key_from_words) and asks when it cannot.
"""
import re
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from typing import Callable, Dict, List, Optional, Sequence, Tuple
from uuid import UUID

from fastapi import HTTPException

from app.modules.accounts_agent.assist import prompt_opt


# ── Entry types ──────────────────────────────────────────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class Treatment:
    key: str
    name: str                 # what the person sees: "Purchase of a fixed asset"
    kind: str                 # payment | receipt | contra | journal | advice (nothing is drafted: it is done elsewhere)
    summary: str              # one sentence: the entry and why
    example: str              # a sentence that reaches this treatment
    cautions: Tuple[str, ...] = ()


TREATMENTS: Dict[str, Treatment] = {t.key: t for t in (
    # An ordinary expense or income: the entry flow picks the ledger.
    Treatment("expense_payment", "An ordinary expense", "payment",
              "Money paid for a running cost of the society: debit the expense ledger, credit bank or cash.",
              "Paid ₹4,500 for electrician repairs, bill E-118"),
    Treatment("income_receipt", "An ordinary income", "receipt",
              "Money received that is the society's own income (not a member's maintenance): debit bank or cash, credit the income ledger.",
              "Received ₹8,000 hall rent from an outside party"),
    # Payments ---------------------------------------------------------------------------------------------------
    Treatment("capital_purchase", "Purchase of an asset", "payment",
              "Something that will serve the society for years is an asset, not an expense: debit the asset ledger, credit bank or cash.",
              "Bought a new printer for the office, ₹18,500",
              ("A purchased asset is depreciated every year: check it appears in Accounts → Depreciation.",
               "If the committee's policy treats small items as an expense, draft it as an ordinary expense instead.",
               "Check the purchase was approved the way the bye-laws and the committee's powers require.")),
    Treatment("vendor_advance", "Advance paid to a vendor or staff", "payment",
              "Money paid before the bill or the work exists is still the society's asset: debit Advances to Vendors & Staff, credit bank or cash.",
              "Paid ₹20,000 advance to ABC Lift Services",
              ("It becomes an expense only when the bill arrives: set the advance off against that bill.",)),
    Treatment("prepaid_expense", "Expense paid in advance", "payment",
              "A cost paid now for a period that has not begun is an asset until it is used: debit Prepaid Expenses, credit bank or cash.",
              "Paid ₹24,000 insurance premium for next year, prepaid",
              ("Charge it to the expense ledger as the period passes (at least at year-end).",)),
    Treatment("tds_deposit", "TDS deposited with the government", "payment",
              "TDS deducted from vendors is the government's money held by the society: debit TDS Payable, credit bank. It is not an expense.",
              "Deposited ₹6,200 TDS challan for October",
              ("TDS is due by the 7th of the next month; a late deposit costs interest and a late fee.",
               "Keep the challan with the voucher and match it to the TDS deducted in Vendor Bills.")),
    Treatment("gst_deposit", "GST paid to the government", "payment",
              "GST collected or payable is owed to the government: debit GST Payable, credit bank. It is not an expense.",
              "Paid ₹9,000 GST challan on the portal",
              ("Check the amount against the GST return before paying.",)),
    Treatment("deposit_refund", "Deposit returned", "payment",
              "A refundable deposit is a liability, so returning it clears the liability: debit the deposit ledger, credit bank. It is not an expense.",
              "Refunded ₹10,000 security deposit to the tenant of A-101",
              ("Return a deposit only after the inspection or the booking is closed, and keep the receipt.",)),
    Treatment("member_refund", "Refund to a member", "payment",
              "Money the member paid in excess or in advance is returned from their account: debit Members' Dues for that flat, credit bank.",
              "Refunded ₹3,000 excess maintenance to A-101",
              ("Refund only what the flat has paid in excess: a flat that owes bills should have it set off first.",)),
    Treatment("loan_repayment", "Loan instalment", "payment",
              "An instalment repays the loan (a liability) and pays interest (an expense): debit Loans for the principal and Interest on Loans for the interest, credit bank.",
              "Paid ₹50,000 loan instalment to the bank",
              ("Take the principal / interest split from the bank's loan statement.",)),
    Treatment("fund_expense", "Spent from a fund", "payment",
              "Money spent out of a fund the members contributed to is charged to that fund: debit the fund ledger, credit bank.",
              "Paid ₹1,20,000 for the lift overhaul from the sinking fund",
              ("A fund may be used only for its purpose and as the bye-laws and the general body allow: keep the resolution (Accounts Agent → Resolutions).",
               "Note what the money was used for in the narration.")),
    Treatment("fd_investment", "Fixed deposit made", "payment",
              "Putting money into a fixed deposit changes the form of the society's money, it is not a cost: debit Fixed Deposits, credit bank.",
              "Booked a fixed deposit of ₹5,00,000 with the co-operative bank",
              ("Keep the FD receipt. Interest is booked when it is received or credited.",)),
    # Receipts ---------------------------------------------------------------------------------------------------
    Treatment("bank_interest", "Interest on the savings account", "receipt",
              "Interest the bank credits is the society's income: debit bank, credit Interest on Savings Bank Account.",
              "Received ₹1,850 savings bank interest",
              ("If tax was deducted by the bank, book that tax as TDS Receivable (a journal) so the year's TDS agrees with Form 26AS.",)),
    Treatment("fd_interest", "Interest on a fixed deposit", "receipt",
              "Interest on a fixed deposit is the society's income: debit bank, credit Interest on Fixed Deposits.",
              "Received ₹32,400 FD interest",
              ("If the bank deducted TDS, the amount that reached the bank is net: book the TDS as TDS Receivable (a journal) so the interest is shown in full.",)),
    Treatment("fd_maturity", "Fixed deposit matured", "receipt",
              "The principal coming back is the FD closing (credit Fixed Deposits) and the extra is interest (credit Interest on Fixed Deposits): debit bank for the whole amount.",
              "FD matured, received ₹5,41,000 in bank",
              ("Take the interest from the bank's maturity advice: only the interest is income.",)),
    Treatment("deposit_received", "Deposit received", "receipt",
              "A refundable deposit is not income, it is owed back: debit bank or cash, credit the deposit ledger.",
              "Received ₹10,000 security deposit from the tenant of A-101",
              ("Do not spend it: it must be returned when the deposit ends.",)),
    Treatment("share_capital", "Share money received", "receipt",
              "Share money from a new member is the society's capital, not income: debit bank or cash, credit Share Capital.",
              "Received ₹500 share money from new member",
              ("An entrance fee is income and is a separate entry; transfer fees and premium are income too.",)),
    Treatment("loan_received", "Loan received", "receipt",
              "Money borrowed is a liability, not income: debit bank, credit Loans.",
              "Loan of ₹10,00,000 received from the bank",
              ("Borrowing needs the general body's approval as the bye-laws require: keep the resolution (Accounts Agent → Resolutions).",)),
    Treatment("advance_returned", "Advance returned", "receipt",
              "An advance coming back reduces the asset it created: debit bank or cash, credit Advances to Vendors & Staff.",
              "Vendor returned ₹5,000 of the advance",
              ()),
    # Moving money between cash and bank -------------------------------------------------------------------------------
    Treatment("cash_withdrawal", "Cash withdrawn from the bank", "contra",
              "Money only moves from the bank to the cash box: debit Cash in Hand, credit Bank. Neither income nor expense.",
              "Withdrew ₹10,000 cash from the bank",
              ()),
    Treatment("cash_deposit", "Cash deposited in the bank", "contra",
              "Money only moves from the cash box to the bank: debit Bank, credit Cash in Hand. Neither income nor expense.",
              "Deposited ₹25,000 cash in the bank",
              ()),
    Treatment("petty_cash_topup", "Petty cash topped up", "contra",
              "Money moves from the bank to the petty cash float: debit Petty Cash, credit Bank. The spending is booked when the petty cash is spent.",
              "Gave ₹5,000 to petty cash",
              ()),
    # A journal: no money moves -----------------------------------------------------------------------------------------
    Treatment("accrual_provision", "Expense incurred, not yet paid", "journal",
              "A cost belongs to the period it was incurred, even if unpaid: debit the expense ledger, credit Outstanding Expenses. No money moves.",
              "Provide ₹15,000 for audit fees, not yet paid",
              ("When the bill is booked in Vendor Bills, reverse this provision or the expense is counted twice.",)),
    # Done elsewhere ----------------------------------------------------------------------------------------------------
    Treatment("depreciation", "Depreciation", "advice",
              "Depreciation is worked out for every asset together at year-end, not entered by hand.",
              "Charge depreciation for the year"),
    Treatment("write_off", "Writing off an amount", "advice",
              "Writing off a due or waiving interest gives up the society's money, so it needs a resolution before any entry.",
              "Write off the arrears of A-101"),
)}

KINDS = ("payment", "receipt", "contra", "journal")


# ── Recognising an entry ─────────────────────────────────────────────────────────────────────────────────────────

_WORD = prompt_opt._WORD
_EXTRA_SUFFIXES = ["ेत", "ेचा", "ेची", "ेचे", "ेला", "ेकडे", "ाला"]      # "बँकेत" (in the bank) → "बँक"


def _stem(w: str) -> str:
    """A rough stem so "purchased", "purchase" and "purchases" meet (and "salary" meets "salaries")."""
    if len(w) <= 3 or not w.isascii():
        return w
    for suf in ("ies", "ing", "ed", "es", "s"):
        if w.endswith(suf) and len(w) - len(suf) >= 3:
            w = w[: -len(suf)] + ("y" if suf == "ies" else "")
            break
    return w[:-1] if len(w) > 3 and w.endswith("e") else w


def _norm_phrase(p: str) -> str:
    return " ".join(_stem(x) for x in _WORD.findall(p.lower()))


class Said:
    """What the description says, as stems and whole phrases, in a form triggers can ask about."""

    def __init__(self, text: str):
        low = (text or "").lower()
        words = _WORD.findall(low)
        stems = set()
        for w in words:
            forms = {w, *prompt_opt.lookup(w)}
            if not w.isascii():
                forms.update(w[: -len(x)] for x in prompt_opt._SUFFIXES + _EXTRA_SUFFIXES if w.endswith(x) and len(w) > len(x) + 1)
            stems.update(_stem(f) for f in forms)
        self.stems = stems
        self.phrases = " " + " ".join(_stem(w) for w in words) + " "
        self.matched: List[str] = []

    def has(self, spec: str) -> bool:
        """Any of the `|`-separated words or phrases is said."""
        for item in spec.split("|"):
            item = item.strip()
            if not item:
                continue
            if " " in item or "-" in item:
                if f" {_norm_phrase(item)} " in self.phrases:
                    self.matched.append(item)
                    return True
            elif _stem(item.lower()) in self.stems:
                self.matched.append(item)
                return True
        return False


@dataclass(frozen=True)
class Trigger:
    all_of: Tuple[str, ...]     # every group (words separated by |) must be said
    veto: str = ""              # none of these may be said
    weight: int = 2             # a more specific trigger outweighs a general one


def T(*groups: str, veto: str = "", w: int = 2) -> Trigger:
    return Trigger(tuple(groups), veto, w)


_MEMBERISH = "maintenance|member|flat|tenant|dues|arrears|सदस्य|सभासद|थकबाकी|बकाया|फ्लॅट|फ्लैट"
_DEPOSITWORDS = "deposit|deposits|ठेव|जमानत"
_FDWORDS = "fd|fdr|fixed deposit|term deposit|fixed deposits|मुदत ठेव|फिक्स्ड डिपॉझिट"

_TRIGGERS: Dict[str, Tuple[Trigger, ...]] = {
    "capital_purchase": (
        T("purchase|bought|buy|buying|purchased|installed|install|installation|new|खरेदी|खरीद|खरेदी केले|खरीदा|नवीन",
          "computer|laptop|desktop|printer|scanner|photocopier|ups|projector|cctv|camera|dvr|intercom|biometric|server|router|"
          "tablet|television|tv|air conditioner|ac|furniture|table|chair|sofa|almirah|cupboard|cabinet|bench|rack|"
          "notice board|pump|motor|lift|generator|dg set|transformer|compressor|water purifier|solar|inverter|"
          "gym equipment|treadmill|boom barrier|clubhouse|club house|compound wall|"
          "पंप|मोटर|लिफ्ट|जनरेटर|संगणक|कॉम्प्युटर|प्रिंटर|कॅमेरा|खुर्ची|टेबल|कपाट|फर्निचर|सीसीटीव्ही",
          veto="repair|maintenance|amc|service|servicing|rent|rental|hire|spare|cartridge|insurance|stationery|consumable|"
               "bill no|दुरुस्ती|देखभाल|भाडे", w=3),),
    "vendor_advance": (T("advance|advances|अॅडव्हान्स|ॲडव्हान्स|अग्रिम|अडव्हान्स", veto=_MEMBERISH + "|booking|hall|prepaid|next year|refund|return|returned|received", w=2),),
    "prepaid_expense": (T("prepaid|next year|next financial year|paid in advance|advance premium", veto="refund|return|received|member", w=4),),
    "tds_deposit": (T("tds", "deposit|deposited|paid|pay|challan|remit|remitted|government|govt|income tax|भरला|भरले|जमा", veto="receivable|refund|received", w=4),),
    "gst_deposit": (T("gst|cgst|sgst|igst", "challan|government|govt|portal|gstr|deposit|deposited|remit|remitted|भरला", veto="input|received|refund", w=4),),
    "deposit_refund": (
        T("refund|refunded|return|returned|repay|repaid|gave back|परत|परतावा|वापस",
          _DEPOSITWORDS, veto=_FDWORDS + "|received|from vendor|from electricity", w=4),),
    "member_refund": (
        T("refund|refunded|return|returned|repay|repaid|परतावा|वापस",
          "maintenance|excess|extra|double|wrong|member|flat|tenant|मेंटेनन्स|सदस्य|फ्लॅट|फ्लैट",
          veto=_DEPOSITWORDS + "|received|from vendor|bank|fd|fdr|loan", w=3),),
    "loan_repayment": (
        T("loan|कर्ज|लोन", "repay|repaid|repayment|instalment|installment|emi|paid|pay|hapta|हप्ता|परतफेड|भरले|भरला",
          veto="received|disbursed|sanctioned|taken|availed|drawn|credited|मिळाले", w=4),),
    "fund_expense": (
        T("sinking fund|repair fund|repairs fund|major repair fund|reserve fund|building fund|education fund|from fund|out of fund|"
          "from the fund|fund se|निधी|फंड",
          "paid|pay|payment|spent|expense|used|bill|खर्च|भरले|भरला",
          veto="received|collected|contribution|transfer to|invest|invested|fd|fdr|fixed deposit|interest", w=4),),
    "fd_investment": (
        T(_FDWORDS, "made|make|open|opened|book|booked|invest|invested|placed|create|created|new|purchase|purchased|started|kela|केली|केले",
          veto="interest|matured|maturity|closed|redeemed|broken|encashed|received|premature|व्याज", w=4),),
    "bank_interest": (
        T("interest|व्याज|ब्याज", "bank|savings|sb|saving|बँक|बैंक|बचत",
          veto=_FDWORDS + "|loan|arrears|paid|कर्ज", w=3),),
    "fd_interest": (
        T("interest|व्याज|ब्याज", _FDWORDS, veto="matured|maturity|closed|redeemed|encashed|paid|loan", w=4),),
    "fd_maturity": (
        T(_FDWORDS, "matured|maturity|closed|redeemed|broken|encashed|premature|मॅच्युअर|परिपक्व", veto="interest only", w=5),),
    "deposit_received": (
        T(_DEPOSITWORDS + "|refundable|caution", "received|receive|collected|from|credited|जमा|मिळाले|मिला|प्राप्त",
          veto=_FDWORDS + "|refund|refunded|return|returned|repay|repaid|cash in bank|into bank|to bank|parat|परत|परतावा", w=3),),
    "share_capital": (
        T("share money|share capital|share certificate|shares|share|शेअर", "received|receive|new member|admission|collected|from|जमा|मिळाले",
          veto="bank|invest|investment|cooperative bank|co-operative bank|purchase|bought", w=3),),
    "loan_received": (
        T("loan|कर्ज|लोन", "received|disbursed|sanctioned|taken|availed|drawn|credited|borrowed|मिळाले|मिळाले", veto="repay|repaid|repayment|instalment|installment|emi|hapta|हप्ता", w=4),),
    "advance_returned": (
        T("advance|advances|अग्रिम|अॅडव्हान्स", "returned|return|refund|refunded|recovered|received back|back|परत|वापस", veto=_MEMBERISH + "|paid to|gave", w=3),),
    "cash_withdrawal": (
        T("withdrawn|withdraw|withdrew|withdrawal|drew|drawn|काढले|काढ", "cash|atm|bank|self|cheque|रोख|नकद", veto="fund|fd|fdr|loan", w=4),),
    "cash_deposit": (
        T("deposit|deposited|bharle|भरले|जमा", "cash|rokh|रोख|नकद", "bank|account|बँक|बैंक",
          veto="security|caution|refundable|tenant|amenity|booking|member|received|collected|refund|fd|fdr", w=4),),
    "petty_cash_topup": (
        T("petty cash|petty|imprest", "given|give|gave|topup|top up|top-up|replenish|replenished|reimburse|reimbursed|transfer|transferred|"
          "issued|drawn|withdrawn|advance|float", w=4),),
    "accrual_provision": (
        T("provision|provide|provided|outstanding|accrued|accrual|not yet paid|bill not received|due but not paid|unpaid|yet to be paid|"
          "payable|तरतूद|देय", veto="member|maintenance|dues|received|vendor bill", w=3),),
    "depreciation": (T("depreciation|depreciate|depreciated|घसारा", w=5),),
    "write_off": (T("write off|written off|write-off|bad debt|irrecoverable|waive|waived|waiver|माफ", w=5),),
}

_RECEIPT_WORDS = "received|receive|collected|credited|recd|rcvd|मिळाले|मिला|प्राप्त|जमा झाले|आले"
_PAYMENT_WORDS = "paid|pay|payment|spent|diya|dile|bhara|bharle|भुगतान|भरले|भरला|खर्च|दिले|दिए"


def score(said: Said, key: str) -> int:
    best = 0
    for t in _TRIGGERS.get(key, ()):
        if t.veto and said.has(t.veto):
            continue
        if all(said.has(g) for g in t.all_of):
            best = max(best, t.weight)
    return best


def candidates(text: str, kinds: Sequence[str] = KINDS + ("advice",)) -> List[Tuple[str, int]]:
    """(treatment key, score) for every treatment the description reaches, best first."""
    said = Said(text)
    out = [(k, s) for k in _TRIGGERS if TREATMENTS[k].kind in kinds and (s := score(said, k)) > 0]
    out.sort(key=lambda x: (-x[1], list(TREATMENTS).index(x[0])))
    return out


# ── Words → ledgers, for an ordinary expense or income ───────────────────────────────────────────────────────────────

# (system key, words). The first ledger whose words are said wins, so list the more specific ones first.
_EXPENSE_WORDS: Tuple[Tuple[str, str], ...] = (
    ("interest_on_loans", "loan interest|interest on loan|कर्ज व्याज"),
    ("bank_charges", "bank charge|bank charges|sms charge|sms charges|cheque book|ecs charge|processing fee|bank fees|chargesbank"),
    ("audit_fees", "audit fee|audit fees|auditor|audit|ऑडिट|लेखापरीक्षण"),
    ("legal_fees", "legal|lawyer|advocate|solicitor|ca fees|chartered accountant|professional fee|professional fees|stamp duty|"
                   "registration fee|वकील|कायदेशीर"),
    ("salaries", "salary|salaries|wages|wage|payroll|bonus|manager pay|पगार|वेतन|मजुरी|पगारी"),
    ("printing_stationery", "stationery|printing|xerox|photocopy|photocopies|register book|ink|paper|notice print|स्टेशनरी|झेरॉक्स"),
    ("postage_telephone", "telephone|phone bill|internet|broadband|postage|courier|speed post|wifi|wi-fi|mobile recharge|recharge|टेलिफोन|इंटरनेट"),
    ("meeting_expenses", "agm|sgm|meeting|tea|snacks|refreshment|refreshments|hall hire|committee meeting|सभा|चहा|नाश्ता"),
    ("computer_expenses", "software|tally|website|domain|hosting|erp|app subscription|computer repair|antivirus"),
    ("security_charges", "security|guard|guards|watchman|सुरक्षा|सिक्युरिटी|वॉचमन"),
    ("housekeeping", "housekeeping|cleaning|sweeper|sweeping|mopping|garbage|waste|सफाई|स्वच्छता|साफसफाई"),
    ("garden", "garden|gardener|gardening|plants|landscaping|बाग|माळी"),
    ("lift_maintenance", "lift|elevator|लिफ्ट"),
    ("generator_maintenance", "generator|dg set|dg|diesel|genset|जनरेटर"),
    ("fire_safety", "fire|extinguisher|hydrant|fire fighting|अग्नी"),
    ("cctv_maintenance", "cctv|camera|dvr|surveillance|सीसीटीव्ही"),
    ("pest_control", "pest|termite|rodent|fumigation|mosquito|कीटक"),
    ("repairs_plumbing", "plumber|plumbing|leakage|leak|pipe|pipeline|tap|drainage|sewage|नळ|प्लंबर|गळती"),
    ("repairs_electrical", "electrician|electrical|wiring|bulb|tube light|led|switch|mcb|panel repair|इलेक्ट्रिशियन|वायरिंग"),
    ("repairs_building", "painting|paint|waterproofing|plaster|tiles|tile|mason|civil|terrace|compound wall repair|colour|रंगकाम|दुरुस्ती"),
    ("electricity", "electricity|msedcl|mseb|light bill|power bill|common electricity|वीज|विजेचे"),
    ("water_charges", "water bill|water tanker|tanker|water charges|municipal water|पाणी बिल|टँकर"),
    ("property_tax", "property tax|municipal tax|bmc tax|मालमत्ता कर"),
    ("insurance", "insurance|premium|policy|विमा"),
    ("lease_rent", "lease rent|na tax|non agricultural|भाडेपट्टा"),
    ("repairs_general", "repair|repairs|maintenance|amc|servicing|service|दुरुस्ती"),
)

_INCOME_WORDS: Tuple[Tuple[str, str], ...] = (
    ("hall_booking", "hall|clubhouse|club house|amenity|party|function|banquet|booking|सभागृह"),
    ("transfer_premium", "transfer fee|transfer premium|premium|transfer charges|हस्तांतरण"),
    ("interest_sb", "bank interest|savings interest"),
    ("misc_income", "rent|rental|tower|hoarding|advertisement|advertising|scrap|sale|sold|donation|commission|"
                    "भाडे|जाहिरात|देणगी"),
)


def ledger_key_from_words(text: str, kind: str) -> Optional[str]:
    """The standard ledger an ordinary expense or income most likely belongs to, from the words alone."""
    said = Said(text)
    for key, words in (_EXPENSE_WORDS if kind == "payment" else _INCOME_WORDS):
        if said.has(words):
            return key
    return None


def direction_from_words(text: str) -> Optional[str]:
    """payment or receipt, when the description says which way the money went (or what it was for)."""
    said = Said(text)
    pay, rec = said.has(_PAYMENT_WORDS), said.has(_RECEIPT_WORDS)
    if rec and not pay:
        return "receipt"
    if pay and not rec:
        return "payment"
    if not pay and not rec and ledger_key_from_words(text, "payment"):
        return "payment"
    return None


# ── The decision ───────────────────────────────────────────────────────────────────────────────────────────────

class NeedsAnswers(Exception):
    """The entry can be sorted once one more fact is known. `payload` carries the questions."""

    def __init__(self, payload: dict):
        super().__init__(payload.get("message"))
        self.payload = payload


class Advice(Exception):
    """The entry is not drafted here: `payload` says why and where it belongs."""

    def __init__(self, payload: dict):
        super().__init__(payload.get("message"))
        self.payload = payload


@dataclass
class Plain:
    """An ordinary expense or income: the entry flow picks the ledger."""
    kind: str
    reasons: List[str] = field(default_factory=list)
    treatment: str = ""


@dataclass
class Sorted:
    treatment: Treatment
    kind: str
    lines: List[dict]                      # {"account": Account, "debit": Decimal, "credit": Decimal, "flat_id": UUID|None}
    reasons: List[str]
    cautions: List[str]
    alternatives: List[dict]
    vendor_ok: bool = False                # a payment to a vendor with unpaid bills should settle those bills instead

    def accounting(self) -> str:
        dr = [l["account"].name for l in self.lines if l["debit"]]
        cr = [l["account"].name for l in self.lines if l["credit"]]
        return f"Dr {' + '.join(dr)} · Cr {' + '.join(cr)}"

    def info(self) -> dict:
        t = self.treatment
        return {"key": t.key, "name": t.name, "kind": self.kind, "summary": t.summary, "reasons": self.reasons,
                "cautions": self.cautions, "accounting": self.accounting(), "alternatives": self.alternatives}


@dataclass
class Ctx:
    """Everything decide() may look at. The entry flow fills it; the skill reads and never writes the books."""
    text: str
    amount: Decimal
    chart: Dict[str, object]               # system key → Account
    money_key: str = "bank"                # bank | cash
    explicit_kind: Optional[str] = None    # the person chose Payment or Receipt
    treatment: Optional[str] = None        # the person named the entry type
    answers: Dict[str, str] = field(default_factory=dict)
    ledger_id: Optional[str] = None        # a ledger the person chose
    expense_ids: frozenset = frozenset()
    income_ids: frozenset = frozenset()
    vendor_id: Optional[UUID] = None
    parsed_kind: Optional[str] = None      # what reading the description (by the app or Claude) said
    parsed_ledger_id: Optional[str] = None  # the ledger reading the description matched (its nature says money in or out)
    find_flat: Callable = lambda text: None
    flat_owed: Callable = lambda flat_id: Decimal("0")
    expense_choices: Callable = lambda: []   # [{"id", "name"}] ledgers an expense may use, for a question
    expense_account: Callable = lambda ledger_id: None   # the Account for a chosen expense ledger id, if it may be used


def _money(v) -> Optional[Decimal]:
    try:
        d = Decimal(str(v).replace(",", "").replace("₹", "").strip()).quantize(Decimal("0.01"))
    except (InvalidOperation, ValueError, TypeError):
        return None
    return d


def _acct(ctx: Ctx, key: str):
    a = ctx.chart.get(key)
    if a is None or not getattr(a, "is_active", True):
        raise HTTPException(422, f"The society's chart has no active '{key}' ledger: add or re-activate it, then try again.")
    return a


def _line(account, debit: Decimal = Decimal("0"), credit: Decimal = Decimal("0"), flat_id=None) -> dict:
    return {"account": account, "debit": debit, "credit": credit, "flat_id": flat_id}


def _ask(message: str, questions: List[dict], treatment: Optional[Treatment] = None) -> NeedsAnswers:
    return NeedsAnswers({"message": message, "questions": questions,
                         "treatment": None if treatment is None else {"key": treatment.key, "name": treatment.name}})


def _choice(qid: str, text: str, options: List[Tuple[str, str]]) -> dict:
    return {"id": qid, "text": text, "kind": "choice", "options": [{"value": v, "label": l} for v, l in options]}


_ASSET_CLASSES: Tuple[Tuple[str, str, str], ...] = (
    ("office_equipment", "Office equipment & computers",
     "computer|laptop|desktop|printer|scanner|photocopier|ups|projector|cctv|camera|dvr|intercom|biometric|server|router|tablet|"
     "television|tv|air conditioner|ac|संगणक|कॉम्प्युटर|प्रिंटर|कॅमेरा|सीसीटीव्ही"),
    ("furniture", "Furniture & fixtures", "furniture|table|chair|sofa|almirah|cupboard|cabinet|bench|rack|notice board|"
                                          "खुर्ची|टेबल|कपाट|फर्निचर"),
    ("plant_machinery", "Plant & machinery (lift, pumps, DG)",
     "pump|motor|lift|generator|dg set|transformer|compressor|water purifier|solar|inverter|gym equipment|treadmill|boom barrier|"
     "पंप|मोटर|लिफ्ट|जनरेटर"),
    ("land_building", "Land & building", "clubhouse|club house|compound wall|building|construction|extension"),
)
_FUNDS: Tuple[Tuple[str, str, str], ...] = (
    ("major_repair_fund", "Major Repair Fund", "major repair"),
    ("sinking_fund", "Sinking Fund", "sinking"),
    ("repair_fund", "Repairs & Maintenance Fund", "repair fund|repairs fund|repairs and maintenance fund|r&m fund"),
    ("reserve_fund", "Reserve Fund", "reserve"),
    ("education_fund", "Education & Training Fund", "education"),
    ("building_fund", "Building Fund", "building fund"),
)


def _alternatives(chosen: str, kind: str, said_scores: List[Tuple[str, int]]) -> List[dict]:
    """The entry types the person can switch to if the agent read it wrongly: the other likely ones, then the ordinary one."""
    keys = [k for k, _ in said_scores if k != chosen][:3]
    plain = "expense_payment" if kind in ("payment", "contra", "journal") else "income_receipt"
    if plain != chosen and plain not in keys:
        keys.append(plain)
    return [{"key": k, "name": TREATMENTS[k].name} for k in keys]


def _split(ctx: Ctx, what: str, why: str, t: Treatment) -> Decimal:
    """The interest part of a loan instalment or an FD's maturity amount: asked once, 0 is allowed."""
    raw = ctx.answers.get("interest")
    if raw in (None, ""):
        raise _ask(why, [{"id": "interest", "text": f"How much of ₹{ctx.amount:,.2f} is interest? (0 if none)", "kind": "amount",
                          "default": "0", "hint": what}], t)
    interest = _money(raw)
    if interest is None or interest < 0 or interest > ctx.amount:
        raise HTTPException(422, "The interest must be a number between 0 and the amount of the entry.")
    return interest


def _build(ctx: Ctx, t: Treatment, said: Said) -> Tuple[List[dict], List[str], bool]:
    """(lines, reasons, vendor_ok) for a treatment, or raise NeedsAnswers / Advice."""
    a = ctx.amount
    money = _acct(ctx, ctx.money_key if ctx.money_key in ("bank", "cash") else "bank")
    reasons: List[str] = []
    dr = lambda acct, amt=a, **kw: _line(acct, debit=amt, **kw)      # noqa: E731
    cr = lambda acct, amt=a, **kw: _line(acct, credit=amt, **kw)     # noqa: E731
    k = t.key

    if k in ("depreciation", "write_off"):
        route, label = (("depreciation", "Open Depreciation") if k == "depreciation" else ("resolutions", "Open Resolutions"))
        message = ("Depreciation is calculated for every asset together, at the society's own rates, and posted from "
                   "Accounts → Depreciation. An entry made by hand here would be counted twice."
                   if k == "depreciation" else
                   "Writing off a due, or waiving interest, gives up the society's money. Record the committee's or the "
                   "general body's resolution first (Accounts Agent → Resolutions); after that the amount is adjusted by "
                   "a journal that refers to it.")
        raise Advice({"treatment": {"key": k, "name": t.name}, "title": t.name, "message": message,
                      "route": route, "route_label": label})

    if k == "capital_purchase":
        key = ctx.answers.get("asset")
        if not key:
            for ck, label, words in _ASSET_CLASSES:
                if said.has(words):
                    key = ck
                    reasons.append(f"'{said.matched[-1]}' is {label.lower()}.")
                    break
        if not key:
            raise _ask("What kind of asset is it?", [_choice("asset", "What kind of asset is it?",
                                                              [(ck, label) for ck, label, _ in _ASSET_CLASSES])], t)
        reasons.insert(0, "A purchase of something that lasts for years is capitalised.")
        return [dr(_acct(ctx, key)), cr(money)], reasons, True

    if k == "vendor_advance":
        return [dr(_acct(ctx, "advances")), cr(money)], ["The word 'advance': the work or the bill has not come yet."], False
    if k == "prepaid_expense":
        return [dr(_acct(ctx, "prepaid_expenses")), cr(money)], ["Paid for a period that has not started."], False
    if k == "tds_deposit":
        return [dr(_acct(ctx, "tds_payable")), cr(money)], ["TDS deposited with the government clears TDS Payable."], False
    if k == "gst_deposit":
        return [dr(_acct(ctx, "gst_payable")), cr(money)], ["GST paid to the government clears GST Payable."], False
    if k == "deposit_refund":
        amenity = said.has("hall|amenity|clubhouse|club house|booking|party|function")
        acct = _acct(ctx, "amenity_deposits" if amenity else "member_deposits")
        return [dr(acct), cr(money)], [f"A deposit coming back clears {acct.name}."], False
    if k == "member_refund":
        hit = ctx.find_flat(ctx.text) or ctx.find_flat(ctx.answers.get("flat") or "")
        if hit is None:
            raise _ask("Which flat is the refund for?", [{"id": "flat", "text": "Which flat is the refund for?", "kind": "text",
                                                           "hint": "for example A-101"}], t)
        flat, wing = hit
        owed = ctx.flat_owed(flat.id)
        label = f"{wing.name} {flat.flat_number}"
        reasons = [f"A refund to {label} comes out of that flat's account."]
        if owed > 0:
            reasons.append(f"{label} has ₹{owed:,.2f} of unpaid bills: refund only what was paid in excess.")
        return [dr(_acct(ctx, "members_dues"), flat_id=flat.id), cr(money)], reasons, False
    if k == "loan_repayment":
        interest = _split(ctx, "Take it from the bank's loan statement",
                          "An instalment repays part of the loan and pays interest on it: the two are booked to different ledgers.", t)
        lines = []
        if a - interest > 0:
            lines.append(dr(_acct(ctx, "loans"), a - interest))
        if interest > 0:
            lines.append(dr(_acct(ctx, "interest_on_loans"), interest))
        lines.append(cr(money))
        return lines, [f"Principal ₹{a - interest:,.2f} reduces the loan; interest ₹{interest:,.2f} is an expense."], False
    if k == "fund_expense":
        key = ctx.answers.get("fund")
        if not key:
            for fk, label, words in _FUNDS:
                if said.has(words):
                    key = fk
                    break
        if not key:
            raise _ask("Which fund is this paid from?", [_choice("fund", "Which fund is this paid from?",
                                                                  [(fk, label) for fk, label, _ in _FUNDS])], t)
        acct = _acct(ctx, key)
        return [dr(acct), cr(money)], [f"Spending that the {acct.name} is held for is charged to it, not to income."], False
    if k == "fd_investment":
        return [dr(_acct(ctx, "fixed_deposits")), cr(money)], ["Money moves into a fixed deposit: an investment, not a cost."], False
    if k == "bank_interest":
        return [dr(money), cr(_acct(ctx, "interest_sb"))], ["Interest from the savings account is the society's income."], False
    if k == "fd_interest":
        return [dr(money), cr(_acct(ctx, "interest_fd"))], ["Interest on a fixed deposit is the society's income."], False
    if k == "fd_maturity":
        interest = _split(ctx, "Take it from the bank's maturity advice",
                          "A matured deposit returns the amount put in, which is not income, plus interest, which is: they are booked separately.", t)
        lines = [dr(money)]
        if a - interest > 0:
            lines.append(cr(_acct(ctx, "fixed_deposits"), a - interest))
        if interest > 0:
            lines.append(cr(_acct(ctx, "interest_fd"), interest))
        return lines, [f"Principal ₹{a - interest:,.2f} closes the deposit; interest ₹{interest:,.2f} is income."], False
    if k == "deposit_received":
        amenity = said.has("hall|amenity|clubhouse|club house|booking|party|function")
        acct = _acct(ctx, "amenity_deposits" if amenity else "member_deposits")
        return [dr(money), cr(acct)], [f"A refundable deposit is a liability: it goes to {acct.name}, not to income."], False
    if k == "share_capital":
        return [dr(money), cr(_acct(ctx, "share_capital"))], ["Share money is the society's capital."], False
    if k == "loan_received":
        return [dr(money), cr(_acct(ctx, "loans"))], ["Borrowed money is a liability."], False
    if k == "advance_returned":
        return [dr(money), cr(_acct(ctx, "advances"))], ["An advance coming back reduces Advances to Vendors & Staff."], False
    if k == "cash_withdrawal":
        return [dr(_acct(ctx, "cash")), cr(_acct(ctx, "bank"))], ["Cash taken out of the bank: money only changes place."], False
    if k == "cash_deposit":
        return [dr(_acct(ctx, "bank")), cr(_acct(ctx, "cash"))], ["Cash put into the bank: money only changes place."], False
    if k == "petty_cash_topup":
        # "petty cash" itself contains the word cash: only a cash the person names besides it is a source.
        rest = Said(re.sub(r"petty\s*cash|पेटी\s*कॅश", " ", ctx.text, flags=re.IGNORECASE))
        src = "cash" if rest.has("cash|रोख|नकद") and not rest.has("bank|बँक|बैंक") else "bank"
        return [dr(_acct(ctx, "petty_cash")), cr(_acct(ctx, src))], ["Money moves to the petty cash float; spending is booked as it is spent."], False
    if k == "accrual_provision":
        eid = ctx.ledger_id or ctx.answers.get("ledger_id")
        exp = ctx.expense_account(eid) if eid else None
        if eid and exp is None:
            raise HTTPException(422, "Choose an active expense ledger of this society for the provision.")
        if exp is None and (key := ledger_key_from_words(ctx.text, "payment")) is not None:
            exp = ctx.chart.get(key)
        if exp is None:
            raise _ask("Which expense is this provision for?",
                       [_choice("ledger_id", "Which expense is this provision for?",
                                [(c["id"], c["name"]) for c in ctx.expense_choices()])], t)
        return ([dr(exp), cr(_acct(ctx, "outstanding_expenses"))],
                [f"The cost of {exp.name} belongs to this period even though it is unpaid."], False)
    raise HTTPException(422, f"No rule for the entry type '{k}'.")


def decide(ctx: Ctx):
    """Sort the entry. Returns Sorted (a voucher the agent can draft) or Plain (an ordinary expense or income for the
    entry flow); raises NeedsAnswers (ask first) or Advice (it belongs elsewhere)."""
    said = Said(ctx.text)
    kinds = (ctx.explicit_kind,) if ctx.explicit_kind in ("payment", "receipt") else KINDS
    found = [(k, s) for k, s in candidates(ctx.text, kinds + ("advice",))]
    chosen: Optional[str] = None
    reasons: List[str] = []

    if ctx.treatment:
        if ctx.treatment not in TREATMENTS:
            raise HTTPException(422, "Unknown entry type.")
        chosen = ctx.treatment
        reasons.append("Entry type as you confirmed it.")
    elif ctx.ledger_id:
        pass                                           # the person chose the ledger: an ordinary entry
    elif found:
        top = [k for k, s in found if s == found[0][1]]
        if len(top) > 1:
            opts = [(k, f"{TREATMENTS[k].name} — {TREATMENTS[k].summary.split(':')[0]}") for k in top[:4]]
            opts.append(("expense_payment" if (ctx.explicit_kind or ctx.parsed_kind or "payment") == "payment" else "income_receipt",
                         "Neither: an ordinary expense or income"))
            raise _ask("This could be more than one kind of entry. Which is it?",
                       [_choice("treatment", "Which kind of entry is it?", opts)])
        chosen = top[0]
        reasons.append("Read from: " + ", ".join(f"'{m}'" for m in _matched_words(Said(ctx.text), chosen)) + ".")

    if chosen in ("expense_payment", "income_receipt") or chosen is None:
        kind = (TREATMENTS[chosen].kind if chosen else None) or ctx.explicit_kind
        if kind not in ("payment", "receipt"):
            lid = ctx.ledger_id or ctx.answers.get("ledger_id")
            if lid and str(lid) in ctx.expense_ids:
                kind = "payment"
            elif lid and str(lid) in ctx.income_ids:
                kind = "receipt"
            elif ctx.vendor_id:
                kind = "payment"
            elif said.has(_RECEIPT_WORDS) != said.has(_PAYMENT_WORDS):
                # "Received … rent": the words say which way the money went, so a ledger whose name merely shares a word
                # ("Lease Rent", an expense) does not turn a receipt into a payment.
                kind = "receipt" if said.has(_RECEIPT_WORDS) else "payment"
            elif ctx.parsed_ledger_id and str(ctx.parsed_ledger_id) in ctx.expense_ids:
                kind = "payment"
            elif ctx.parsed_ledger_id and str(ctx.parsed_ledger_id) in ctx.income_ids:
                kind = "receipt"
            else:
                kind = (direction_from_words(ctx.text)
                        or ("receipt" if ledger_key_from_words(ctx.text, "receipt") else None)
                        or ctx.parsed_kind)
        if kind not in ("payment", "receipt"):
            raise _ask("Is this money you received, or money you paid?",
                       [_choice("treatment", "Is this money received or paid?",
                                [("income_receipt", "Money received (income)"), ("expense_payment", "Money paid (an expense)")])])
        return Plain(kind, reasons, treatment="expense_payment" if kind == "payment" else "income_receipt")

    t = TREATMENTS[chosen]
    lines, why, vendor_ok = _build(ctx, t, said)
    kind = t.kind
    if ctx.explicit_kind in ("payment", "receipt") and kind != ctx.explicit_kind:
        raise HTTPException(422, f"This is {t.name.lower()}, which is entered as a {kind}, not a {ctx.explicit_kind}. "
                                 "Let the agent decide the entry type.")
    cautions = list(t.cautions)
    return Sorted(t, kind, lines, reasons + why, cautions, _alternatives(chosen, kind, found), vendor_ok)


def _matched_words(said: Said, key: str) -> List[str]:
    """The words of the description that led to a treatment (for the person to see why)."""
    out: List[str] = []
    for t in _TRIGGERS.get(key, ()):
        if t.veto and said.has(t.veto):
            continue
        marker = len(said.matched)
        if all(said.has(g) for g in t.all_of):
            out += said.matched[marker:]
            break
    seen, uniq = set(), []
    for w in out:
        if w not in seen:
            seen.add(w)
            uniq.append(w)
    return uniq[:5]


def catalogue() -> List[dict]:
    """Every entry type the agent can sort, for the screen's "choose the entry type" list."""
    return [{"key": t.key, "name": t.name, "kind": t.kind, "summary": t.summary, "example": t.example}
            for t in TREATMENTS.values()]
