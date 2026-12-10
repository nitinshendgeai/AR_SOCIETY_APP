"""Contract & document review — a checklist read of a draft contract (or any document) for a housing society.

What it does
- Reads the uploaded file with the same extractor as the legal library (PDF text layer or OCR, DOCX, DOC, text).
- Applies a fixed checklist written for vendor / service / works / manpower contracts of a co-operative housing society:
  * RISKY wording that is present (auto-renewal, one-sided termination, heavy penalty or interest, unlimited
    indemnity, large advance, unilateral change of terms, …) — quoted exactly, with the page;
  * MISSING protections (duration, scope, payment and tax wording, statutory compliance, insurance, dispute
    resolution, notices, amendments in writing, performance security, authority to sign, …);
  * BLANKS left in a draft ("____", "[●]", "TBD").
- Every finding carries a plain-language reason, a suggested change and suggested clause wording.
- Returns a marked-up PDF: the document text with each flagged passage highlighted and numbered, followed by the
  numbered findings with the suggested changes.

What it does not do: it is not legal advice and does not decide whether a clause is lawful. The reasons are hedged on
purpose, and each finding is for the committee's lawyer to confirm. Nothing here changes any accounting record.
"""
import hashlib
import io
import re
from typing import Dict, List, Optional
from xml.sax.saxutils import escape

from app.modules.accounts_agent.legal import documents

DISCLAIMER = ("This is an automated checklist review to help the committee prepare questions for its lawyer. It is not "
              "legal advice, it can miss problems, and every point should be confirmed by a qualified advocate before "
              "the contract is signed.")

SEVERITY_ORDER = {"HIGH": 0, "MEDIUM": 1, "LOW": 2}
SEVERITY_LABEL = {"HIGH": "High", "MEDIUM": "Medium", "LOW": "Low"}
KINDS = {"risky": "Risky wording", "missing": "Missing clause", "blank": "Left blank"}

CONTRACT_KINDS = {
    "GENERAL": "Any contract / document",
    "SERVICE": "Service / AMC contract",
    "MANPOWER": "Manpower contract (security, housekeeping)",
    "WORKS": "Works / repair contract",
    "SUPPLY": "Supply / purchase",
    "LEASE": "Lease / licence",
}
_MANPOWER = re.compile(r"\b(guards?|security (personnel|staff|agency)|housekeeping|manpower|workmen|labou?r|workers)\b", re.I)

# ── Risky wording that is present ───────────────────────────────────────────────────────────────────────────────────
# (rule_id, title, severity, pattern, why, suggestion, suggested wording)
_RISKY = [
    ("auto_renewal", "Renews automatically", "HIGH",
     r"(automatic(ally)?|auto)[ -]?(renew|extend)\w*|evergreen|deemed to (be )?(renewed|extended)",
     "A contract that renews itself keeps the society bound unless it remembers to give notice in time.",
     "Remove automatic renewal, or require a written renewal approved by the committee, with a short notice window "
     "the society can meet.",
     "This agreement shall expire on the end date and may be renewed only by a written agreement signed by both "
     "parties after approval of the managing committee."),
    ("non_cancellable", "Cannot be cancelled", "HIGH",
     r"non[- ]?cancel+able|cannot be (terminated|cancelled|canceled)|irrevocabl[ey]",
     "The society may be left paying for a service it no longer needs or that is poorly performed.",
     "Give the society the right to terminate on written notice, and immediately for poor performance or breach.",
     "The society may terminate this agreement by giving thirty (30) days' written notice, or immediately by written "
     "notice if the service provider commits a material breach."),
    ("one_sided_termination", "Termination without reason or notice", "MEDIUM",
     r"terminat\w*[^.;]{0,70}without (assigning |giving )?(any )?(reason|notice|cause)",
     "Check who holds this right. If only the vendor does, the society can be left without service at short notice.",
     "Make termination rights mutual, with a written notice period (for example 30 days).",
     "Either party may terminate this agreement by giving the other not less than thirty (30) days' prior written notice."),
    ("heavy_penalty", "Forfeiture or heavy penalty", "MEDIUM",
     r"forfeit\w*|liquidated damages|penalt(y|ies)",
     "Courts generally allow only reasonable compensation for a breach (Indian Contract Act, 1872, s.74). Check that "
     "the amount is reasonable and applies to both sides, and who decides that a breach happened.",
     "Cap the amount, make it apply to both parties, and tie it to a proven breach with notice and time to cure.",
     "Any compensation for breach shall be limited to the actual loss suffered and shall not exceed [__]% of the "
     "contract value."),
    ("one_sided_indemnity", "Wide indemnity or unlimited liability", "HIGH",
     r"indemnif\w*|unlimited liability|liable for all (loss|damage|claims)|save harmless|hold harmless",
     "Check who indemnifies whom. A society-side indemnity can make the society answer for the vendor's staff, "
     "accidents or legal violations without any limit.",
     "Make the vendor responsible for its own staff, work and compliance, and limit any society liability.",
     "The service provider shall indemnify the society against all claims, loss or damage arising from the acts or "
     "omissions of the service provider or its personnel, including claims under labour and other applicable laws."),
    ("exclusive_jurisdiction", "Courts of one place only", "MEDIUM",
     r"(exclusive\s+jurisdiction|jurisdiction\s+of\s+(the\s+)?(courts?|tribunals?)\s+(at|in|of))[^.;]{0,80}",
     "Disputes may have to be fought far from the society. Disputes between a society and others can also have a "
     "special forum under the co-operative societies law (for example whether Section 91 of the MCS Act applies "
     "is a question for the lawyer).",
     "Name the courts where the society is located, and have the lawyer confirm whether a co-operative court or "
     "arbitration route applies.",
     "The courts at [city of the society] shall have jurisdiction, subject to any forum provided by the "
     "Maharashtra Co-operative Societies Act, 1960."),
    ("vendor_arbitrator", "Arbitrator chosen by the vendor", "HIGH",
     r"(sole )?arbitrator[^.;]{0,90}(appointed|nominated|chosen) by (the )?(contractor|vendor|company|service provider|agency|first party)",
     "Under the Arbitration and Conciliation Act, 1996 a person with an interest in the dispute should not be able "
     "to appoint the arbitrator alone (see s.12 and the Seventh Schedule). A lawyer should confirm.",
     "Appoint the arbitrator by mutual consent or through the court.",
     "Disputes shall be referred to a sole arbitrator appointed by mutual consent of the parties, failing which as "
     "provided in the Arbitration and Conciliation Act, 1996."),
    ("unilateral_price_rise", "Vendor can raise the price", "HIGH",
     r"(rates?|prices?|charges|fees)[^.;]{0,60}(revis\w+|increas\w+|escalat\w+)[^.;]{0,80}(sole discretion|unilateral\w*|without (prior )?(consent|notice|approval))"
     r"|(revis\w+|increas\w+|escalat\w+)[^.;]{0,50}(sole discretion|without (prior )?(consent|approval))",
     "The society's committee must approve spending; a price that can rise without its consent defeats that control.",
     "Fix the price for the term. If a rise is unavoidable, allow it only by written agreement.",
     "The charges are fixed for the term of this agreement. Any revision requires the prior written consent of the "
     "society, approved by its managing committee."),
    ("annual_escalation", "Built-in yearly increase", "MEDIUM",
     r"(annual|yearly|every year)[^.;]{0,40}(increase|escalation|hike|revision)[^.;]{0,30}(of|by)\s*(\d{1,3}(\.\d+)?)\s*%",
     "A fixed yearly increase compounds. Check it against the society's budget and the market rate.",
     "Cap the increase and tie it to an index or to committee approval.",
     "Charges may be revised once a year by agreement, subject to a maximum of [__]% and prior approval of the committee."),
    ("long_penal_rate", "Very high interest on late payment", "MEDIUM",
     r"interest[^.;]{0,50}\d",
     "Interest well above what the society itself charges members can be challenged as unreasonable.",
     "Reduce the rate and start it only after written notice of non-payment.",
     "Delayed payment shall carry simple interest at [__]% per annum from the due date, after written notice."),
    ("assignment", "Vendor may hand over or sub-contract", "MEDIUM",
     r"(assign\w*|sub-?contract\w*)[^.;]{0,80}(without|no)\s+(the )?(prior )?(written )?(consent|approval|permission)"
     r"|(may|shall be entitled to|is entitled to) (freely )?(assign|sub-?contract)",
     "The society chose this vendor. Work or staff passed to a stranger weakens its checks and its remedies.",
     "Require the society's prior written consent to any assignment or sub-contract, with the vendor still responsible.",
     "The service provider shall not assign or sub-contract any part of this agreement without the society's prior "
     "written consent and shall remain fully responsible for the work."),
    ("unilateral_variation", "One side can change the terms", "HIGH",
     r"(reserves? the right|may|is entitled|shall be entitled)[^.;]{0,50}(amend|vary|modify|change|alter|revise)[^.;]{0,70}"
     r"(terms|agreement|contract|conditions)[^.;]{0,70}(sole discretion|without|at any time)",
     "Terms that one party can change on its own are not really agreed terms.",
     "Allow changes only by a written document signed by both parties.",
     "No amendment of this agreement is valid unless it is in writing and signed by both parties."),
    ("waiver_of_rights", "Society gives up claims", "HIGH",
     r"waives?[^.;]{0,50}(rights?|claims?|remed\w+)|no claims?[^.;]{0,30}(shall|will) (lie|be (made|entertained))|"
     r"shall not be entitled to (make|raise|claim)",
     "A waiver can remove the society's remedies for poor work, delay or loss.",
     "Delete the waiver or limit it to something narrow and clear.",
     "Nothing in this agreement limits the society's rights and remedies under this agreement or in law."),
    ("society_liable_for_staff", "Society made answerable for vendor's staff", "HIGH",
     r"(society|client|principal employer)[^.;]{0,50}(responsible|liable|answerable)[^.;]{0,70}(workmen|workers?|employees?|staff|labou?r|personnel)",
     "The vendor's workers are the vendor's employees. Making the society responsible for their wages, dues or "
     "injury exposes the society to claims (a lawyer should confirm the position as principal employer).",
     "Make the vendor solely responsible for its workers' wages, statutory dues and injury, and keep proof of "
     "payment.",
     "The service provider is the sole employer of its personnel and is responsible for their wages, statutory dues "
     "and compensation. The society shall have no liability towards them."),
]

# Advance payments are checked with a number, see _advance().
_ADVANCE = re.compile(r"(\d{2,3}(?:\.\d+)?)\s*%[^.;]{0,40}(advance|in advance|upfront|up-front|mobili[sz]ation)", re.I)
_INTEREST_PA = re.compile(r"(\d{1,3}(?:\.\d+)?)\s*%\s*(?:p\.?\s?a\.?|per annum|per year|yearly)", re.I)
_INTEREST_PM = re.compile(r"(\d{1,3}(?:\.\d+)?)\s*%\s*(?:p\.?\s?m\.?|per month|monthly)", re.I)
_BLANK = re.compile(r"_{3,}|\[\s*●\s*\]|\[\s*\]|\bTBD\b|\bT\.B\.D\b|\bX{3,}\b|\.{6,}|\[\s*(insert|name|date|amount)[^\]]*\]", re.I)

# ── Missing protections ─────────────────────────────────────────────────────────────────────────────────────────────
# (rule_id, title, severity, any-of patterns that show it is present, why, suggestion, wording, only-when)
_MISSING = [
    ("no_term", "No clear start, end or duration", "HIGH",
     [r"\bterm of (this|the) (agreement|contract)", r"commenc\w+ (on|from)", r"period of (this|the )?(agreement|contract)",
      r"valid (for|until|up to)", r"\bexpir\w+", r"\bfrom\s+\d{1,2}[./-]\d{1,2}[./-]\d{2,4}\s+to\b", r"for a period of"],
     "Without dates it is unclear when the contract starts, ends or can be ended.",
     "State the start date, the end date or duration, and what happens at the end.",
     "This agreement commences on [date] and continues for [__] months, unless terminated earlier as provided herein.",
     None),
    ("no_termination", "No right to terminate for breach", "HIGH",
     [r"terminat\w+"],
     "Without a termination clause the society may have to go to court to end a contract the vendor is breaching.",
     "Add termination by notice and immediate termination for breach, with return of society property.",
     "Either party may terminate this agreement on thirty (30) days' written notice. The society may terminate "
     "immediately by written notice if the service provider commits a material breach that is not cured within seven "
     "(7) days of notice.", None),
    ("no_scope", "Scope of work or services not defined", "HIGH",
     [r"scope of (the )?(work|services?)", r"schedule of (work|services)", r"annexure", r"specifications?",
      r"(services|work)s? (to be|shall be) (provided|rendered|performed|carried out)", r"duties"],
     "If the work is not described, there is nothing to measure the vendor against.",
     "Attach a schedule of work: what, where, how often, standards, working hours and staff numbers.",
     "The service provider shall perform the services described in Annexure A, at the times and to the standards "
     "stated there.", None),
    ("no_payment_terms", "Payment terms unclear", "HIGH",
     [r"payment", r"invoice", r"\bbills?\b", r"consideration"],
     "The amount, schedule and conditions of payment must be clear before the committee approves expenditure.",
     "State the amount, when invoices are raised, the credit period, and that payment follows satisfactory work.",
     "The society shall pay the charges within thirty (30) days of receipt of a correct invoice, for services "
     "satisfactorily performed.", None),
    ("no_tax_wording", "GST and TDS not addressed", "MEDIUM",
     [r"\bGST\b", r"goods and services tax", r"\bTDS\b", r"tax deducted", r"inclusive of (all )?tax", r"taxes"],
     "It should be clear whether the price includes GST and that the society may deduct tax at source where the law "
     "requires.",
     "Say whether the price is inclusive or exclusive of GST and allow tax deduction at source as required by law.",
     "The charges are [inclusive/exclusive] of GST. The society may deduct tax at source as required by law and "
     "shall issue the certificate.", None),
    ("no_compliance", "No promise to follow the law", "HIGH",
     [r"statutory", r"applicable laws?", r"in accordance with (the )?(law|laws|act|rules)", r"comply with", r"compliance",
      r"provident fund", r"\bESI\b", r"minimum wages", r"licen[cs]e"],
     "The vendor should be responsible for its own licences, registrations, wages and statutory payments.",
     "Add a compliance clause, and for staff contracts a right to see proof of wage and statutory payments.",
     "The service provider shall comply with all applicable laws, hold all required licences and registrations, and "
     "on request give proof of payment of wages and statutory dues of its personnel.", None),
    ("no_insurance", "No insurance or compensation cover", "MEDIUM",
     [r"insur\w+", r"workmen'?s compensation", r"employee'?s compensation"],
     "If a worker is hurt or property is damaged, the society should not be the one to pay.",
     "Require insurance for the vendor's staff and for damage, with copies of the policies.",
     "The service provider shall maintain insurance covering its personnel and any damage to society property, and "
     "give copies of the policies on request.", None),
    ("no_dispute_resolution", "No way of settling disputes", "MEDIUM",
     [r"arbitrat\w+", r"disputes?", r"mediation", r"jurisdiction", r"governing law", r"governed by"],
     "Without a dispute clause the forum, the governing law and the steps are all open.",
     "Add governing law and a dispute route; ask the lawyer whether the co-operative court or arbitration applies.",
     "This agreement is governed by the laws of India. Disputes shall first be discussed in good faith and, failing "
     "settlement, resolved as provided by law at [place].", None),
    ("no_notices", "No address for notices", "LOW",
     [r"\bnotices?\b[^.;]{0,50}(writing|address|served|sent|delivered)", r"address for (notice|communication)"],
     "Notices of breach or termination need an agreed address and mode.",
     "Add the parties' addresses and that notices are in writing.",
     "Notices under this agreement shall be in writing and sent to the addresses stated above.", None),
    ("no_written_amendment", "Changes need not be in writing", "LOW",
     [r"in writing[^.;]{0,60}(signed|both parties)", r"amend\w*[^.;]{0,60}writing", r"modif\w*[^.;]{0,60}writing"],
     "Oral changes lead to disputes about what was agreed.",
     "Add that the agreement can be changed only by a signed writing.",
     "No amendment of this agreement is valid unless it is in writing and signed by both parties.", None),
    ("no_security_or_warranty", "No performance security or warranty", "MEDIUM",
     [r"performance (security|guarantee|bond)", r"security deposit", r"warrant\w+", r"defects? liability", r"guarantee"],
     "Work or supply with no warranty or security leaves the society without a remedy when it fails.",
     "Ask for a security deposit or guarantee and a warranty or defect-liability period.",
     "The contractor shall rectify any defect appearing within [__] months of completion at its own cost.",
     "WORKS,SUPPLY"),
    ("no_police_verification", "No police verification of staff", "MEDIUM",
     [r"police verification", r"antecedent", r"background (check|verification)", r"\bKYC\b", r"identity proof"],
     "Staff who enter the premises and homes should be identified and verified.",
     "Require police verification and identity records for every person deployed.",
     "The service provider shall deploy only persons whose identity and antecedents are verified by the police and "
     "shall give the society a list with photographs and identity proof.", "MANPOWER"),
    ("no_authority", "No sign of committee approval or signing authority", "MEDIUM",
     [r"resolution", r"authori[sz]ed (signatory|representative|person)", r"managing committee", r"general body", r"\bAGM\b"],
     "A society contract should be backed by a committee (or general body) resolution within the bye-law limits on "
     "spending, and signed by those authorised.",
     "Record the resolution number and date, and who signs on the society's behalf.",
     "Executed on behalf of the society by [name, designation], authorised by resolution no. [__] dated [__] of the "
     "managing committee.", None),
    ("no_stamp_duty", "Stamp duty not mentioned", "LOW",
     [r"stamp duty", r"stamped", r"franking", r"stamp paper"],
     "An unstamped or under-stamped agreement may not be admitted as evidence until duty and penalty are paid; "
     "the amount depends on the kind of agreement (a lawyer should confirm).",
     "State who bears stamp duty and execute on the correct stamp paper.",
     "The stamp duty on this agreement shall be borne by [party].", None),
    ("no_signatures", "No signature or witness block", "LOW",
     [r"in witness whereof", r"signed", r"executed", r"witness", r"signature"],
     "A contract is not complete without signatures, date and place.",
     "Add signature blocks with name, designation, date and witnesses.",
     "IN WITNESS WHEREOF the parties have signed this agreement on the date and at the place first written above.", None),
]


# ── Helpers ─────────────────────────────────────────────────────────────────────────────────────────────────────────

def _collapse(s: str) -> str:
    return re.sub(r"\s+", " ", s or "").strip()


def _sentence(text: str, start: int, end: int, limit: int = 260) -> str:
    """The sentence around a match, cut at blank lines and capped in length."""
    left = max(0, start - limit)
    seg_left = text[left:start]
    cut = max(seg_left.rfind(". "), seg_left.rfind(".\n"), seg_left.rfind("\n\n"), seg_left.rfind(";"))
    a = left + cut + 1 if cut >= 0 else left
    right = min(len(text), end + limit)
    seg_right = text[end:right]
    stops = [i for i in (seg_right.find(". "), seg_right.find(".\n"), seg_right.find("\n\n")) if i >= 0]
    b = end + (min(stops) + 1 if stops else len(seg_right))
    q = _collapse(text[a:b])
    return q[:limit + 120]


def _finding(rule_id, title, severity, kind, issue, suggestion, wording, page=None, quote=None, extra_pages=None) -> dict:
    return {"rule_id": rule_id, "title": title, "severity": severity, "kind": kind, "issue": issue,
            "suggestion": suggestion, "suggested_wording": wording, "page": page, "quote": quote,
            "also_on_pages": extra_pages or [], "source": "checklist"}


def _pages(extracted: dict) -> List[dict]:
    rows = extracted.get("pages") or []
    out = []
    for i, p in enumerate(rows, start=1):
        out.append({"page": p.get("page") or i, "text": p.get("text") or ""})
    return out


def detect_kind(text: str) -> str:
    return "MANPOWER" if len(_MANPOWER.findall(text)) >= 3 else "GENERAL"


def _scan_risky(pages: List[dict]) -> List[dict]:
    found: List[dict] = []
    for rule_id, title, sev, pat, why, sug, wording in _RISKY:
        rx = re.compile(pat, re.I)
        hits = []
        for p in pages:
            for m in rx.finditer(p["text"]):
                quote = _sentence(p["text"], m.start(), m.end())
                if rule_id == "long_penal_rate" and not _high_interest(quote):
                    continue
                hits.append((p["page"], quote))
                break    # one per page is enough
        if hits:
            f = _finding(rule_id, title, sev, "risky", why, sug, wording, hits[0][0], hits[0][1],
                         [pg for pg, _ in hits[1:]])
            f["locations"] = hits
            found.append(f)
    # advance payments
    adv = []
    for p in pages:
        for m in _ADVANCE.finditer(p["text"]):
            pct = float(m.group(1))
            if pct >= 30:
                adv.append((p["page"], _sentence(p["text"], m.start(), m.end()), pct))
                break
    if adv:
        pct = max(a[2] for a in adv)
        first = max(adv, key=lambda a: a[2])
        sev = "HIGH" if pct >= 50 else "MEDIUM"
        f = _finding("large_advance", f"{pct:g}% paid in advance", sev, "risky",
                     "A large advance leaves the society with little hold over delivery and exposes it to loss if the "
                     "vendor fails.",
                     "Pay in stages against work done, or against a bank guarantee. Keep any advance small.",
                     "Payment shall be made in stages against certified completion of work, with not more than 10% "
                     "as advance against a bank guarantee.", first[0], first[1])
        f["locations"] = [(a[0], a[1]) for a in adv]
        found.append(f)
    return found


def _high_interest(quote: str) -> bool:
    for m in _INTEREST_PA.finditer(quote):
        if float(m.group(1)) > 18:
            return True
    for m in _INTEREST_PM.finditer(quote):
        if float(m.group(1)) > 2:
            return True
    return False


def _scan_blanks(pages: List[dict]) -> Optional[dict]:
    hits = []
    for p in pages:
        for m in _BLANK.finditer(p["text"]):
            hits.append((p["page"], _sentence(p["text"], m.start(), m.end(), limit=160)))
    if not hits:
        return None
    first = hits[0]
    pg = sorted({h[0] for h in hits})
    f = _finding("blank_placeholders", f"{len(hits)} blank or placeholder{'s' if len(hits) != 1 else ''} left in the draft",
                 "MEDIUM", "blank",
                 "Blanks such as '____' or '[●]' mean the draft is not final. Signing with blanks lets someone fill "
                 "them in later.",
                 "Fill every blank (amounts, dates, names, addresses) or strike it out before signing.",
                 "Strike through any unused space and initial every page.", first[0], first[1], pg[1:] if len(pg) > 1 else [])
    f["locations"] = hits[:25]
    return f


def _scan_missing(full_text: str, kind: str, is_manpower: bool) -> List[dict]:
    found = []
    for rule_id, title, sev, present, why, sug, wording, only in _MISSING:
        if only:
            wanted = set(only.split(","))
            if "MANPOWER" in wanted and not (kind == "MANPOWER" or is_manpower):
                continue
            if "MANPOWER" not in wanted and kind not in wanted and kind != "GENERAL":
                continue
            if "MANPOWER" not in wanted and kind == "GENERAL":
                # works / supply protections only when the document looks like one
                if not re.search(r"\b(works?|supply|supplier|contractor|materials?|installation)\b", full_text, re.I):
                    continue
        if any(re.search(p, full_text, re.I) for p in present):
            continue
        found.append(_finding(rule_id, title, sev, "missing", why, sug, wording))
    return found


def _sorted(findings: List[dict]) -> List[dict]:
    kind_rank = {"risky": 0, "blank": 1, "missing": 2}
    return sorted(findings, key=lambda f: (SEVERITY_ORDER[f["severity"]], kind_rank[f["kind"]], f.get("page") or 999))


# ── Optional AI reading ─────────────────────────────────────────────────────────────────────────────────────────────

def quote_in_document(quote: str, pages: List[dict]) -> Optional[int]:
    """The page a quote really appears on (whitespace and case ignored), or None when it is not in the document."""
    q = _collapse(quote).lower()
    if len(q) < 12:
        return None
    for p in pages:
        if q in _collapse(p["text"]).lower():
            return p["page"]
    return None


def merge_ai(findings: List[dict], ai_items: list, pages: List[dict]) -> int:
    """Add the AI's extra findings, keeping only those whose quote is really in the document. Returns how many."""
    added = 0
    for it in ai_items or []:
        sev = str(getattr(it, "severity", "MEDIUM")).upper()
        sev = sev if sev in SEVERITY_ORDER else "MEDIUM"
        quote = (getattr(it, "quote", "") or "").strip()
        page = quote_in_document(quote, pages)
        if page is None:
            continue
        if any(f.get("quote") and _collapse(f["quote"]).lower() in _collapse(quote).lower() or
               (f.get("quote") and _collapse(quote).lower() in _collapse(f["quote"]).lower()) for f in findings):
            continue
        findings.append({"rule_id": "ai_reading", "title": (getattr(it, "title", "") or "Point to check")[:140],
                         "severity": sev, "kind": "risky", "issue": (getattr(it, "issue", "") or "")[:900],
                         "suggestion": (getattr(it, "suggestion", "") or "")[:900],
                         "suggested_wording": (getattr(it, "suggested_wording", "") or "")[:900] or None,
                         "page": page, "quote": _collapse(quote)[:600], "also_on_pages": [], "source": "ai"})
        added += 1
    return added


# ── Entry point ─────────────────────────────────────────────────────────────────────────────────────────────────────

def analyse(file_name: str, data: bytes, contract_kind: Optional[str] = None) -> dict:
    ext = documents.extract(file_name, data)
    pages = _pages(ext)
    full = "\n".join(p["text"] for p in pages)
    result = {"extraction_quality": ext.get("quality"), "extraction_issues": ext.get("issues") or [],
              "language": ext.get("language"), "page_count": len(pages), "pages": pages, "findings": [],
              "contract_kind": None, "readable": bool(full.strip())}
    if not result["readable"]:
        result["extraction_issues"] = list(result["extraction_issues"]) + [
            "No text could be read from this file, so it could not be reviewed. Upload a text PDF, a Word file, or a "
            "clearer scan."]
        return result
    kind = contract_kind if contract_kind in CONTRACT_KINDS else detect_kind(full)
    result["contract_kind"] = kind
    is_manpower = bool(len(_MANPOWER.findall(full)) >= 3)
    findings = _scan_risky(pages)
    blank = _scan_blanks(pages)
    if blank:
        findings.append(blank)
    findings += _scan_missing(full, kind, is_manpower)
    result["findings"] = _sorted(findings)
    if (ext.get("language") or "en") not in ("en", "english", "unknown", None):
        result["extraction_issues"] = list(result["extraction_issues"]) + [
            "The checklist reads English wording. This document is mostly in another language, so important points "
            "may be missed."]
    return result


def number(findings: List[dict]) -> List[dict]:
    for i, f in enumerate(findings, start=1):
        f["no"] = i
    return findings


def summary_of(findings: List[dict]) -> dict:
    by = {"HIGH": 0, "MEDIUM": 0, "LOW": 0}
    for f in findings:
        by[f["severity"]] = by.get(f["severity"], 0) + 1
    return {"total": len(findings), "high": by["HIGH"], "medium": by["MEDIUM"], "low": by["LOW"],
            "risky": sum(1 for f in findings if f["kind"] == "risky"),
            "missing": sum(1 for f in findings if f["kind"] == "missing"),
            "blank": sum(1 for f in findings if f["kind"] == "blank")}


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


# ── Marked-up PDF ───────────────────────────────────────────────────────────────────────────────────────────────────

_COLOURS = {"HIGH": "#ffb3b3", "MEDIUM": "#ffe08a", "LOW": "#bfe0ff"}


def _latin(s: str) -> str:
    """Standard PDF fonts hold Latin-1 only; typographic quotes and dashes are mapped, anything else becomes '?'."""
    s = (s or "").translate({0x2018: "'", 0x2019: "'", 0x201C: '"', 0x201D: '"', 0x2013: "-", 0x2014: "-", 0x2022: "*",
                             0x25CF: "*", 0x20B9: "Rs ", 0x2026: "..."})
    return s.encode("latin-1", "replace").decode("latin-1")


def _mark_paragraph(par: str, marks: List[tuple]) -> str:
    """XML for one paragraph with each (quote, severity, no) highlighted and followed by its number."""
    spans = []
    low = par.lower()
    for quote, sev, no in marks:
        q = _collapse(quote).lower()
        if not q:
            continue
        i = low.find(q)
        if i < 0:
            continue
        spans.append((i, i + len(q), sev, no))
    spans.sort()
    out, pos = [], 0
    for a, b, sev, no in spans:
        if a < pos:
            continue
        out.append(escape(par[pos:a]))
        out.append(f'<font backColor="{_COLOURS[sev]}">{escape(par[a:b])}</font>'
                   f'<font size="7" color="#b00020"><super><b> [{no}]</b></super></font>')
        pos = b
    out.append(escape(par[pos:]))
    return "".join(out)


def markup_pdf(title: str, file_name: str, pages: List[dict], findings: List[dict], summary: dict,
               ai_note: Optional[str] = None) -> bytes:
    """The document text with flagged passages highlighted and numbered, then the numbered findings with the
    suggested changes. Built from the text read from the upload (a scan is shown as it was read, with its OCR errors)."""
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
    from reportlab.lib import colors

    ss = getSampleStyleSheet()
    h1 = ParagraphStyle("h1", parent=ss["Heading1"], fontSize=16, spaceAfter=6)
    h2 = ParagraphStyle("h2", parent=ss["Heading2"], fontSize=12, spaceBefore=8, spaceAfter=4)
    body = ParagraphStyle("b", parent=ss["BodyText"], fontSize=9.2, leading=12.5)
    small = ParagraphStyle("s", parent=body, fontSize=8, leading=10.5, textColor=colors.HexColor("#555555"))
    quote_style = ParagraphStyle("q", parent=body, leftIndent=8, borderPadding=3, backColor=colors.HexColor("#f4f4f4"))

    def P(text, style=body):
        return Paragraph(text, style)

    story = [P(escape(_latin(f"Contract review: {title}")), h1),
             P(escape(_latin(f"File: {file_name}")), small),
             Spacer(1, 3 * mm),
             P(f"<b>{escape(_latin(DISCLAIMER))}</b>", body), Spacer(1, 3 * mm)]
    rows = [["Total points", "High", "Medium", "Low", "Risky wording", "Missing clauses", "Blanks"],
            [summary["total"], summary["high"], summary["medium"], summary["low"], summary["risky"],
             summary["missing"], summary["blank"]]]
    t = Table(rows, hAlign="LEFT")
    t.setStyle(TableStyle([("FONTSIZE", (0, 0), (-1, -1), 8.5), ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#eeeeee")),
                           ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#bbbbbb"))]))
    story += [t, Spacer(1, 3 * mm)]
    story.append(P('Highlight key: <font backColor="#ffb3b3">high</font> &nbsp; <font backColor="#ffe08a">medium</font> '
                   '&nbsp; <font backColor="#bfe0ff">low</font>. The red [n] after a passage is the number of the '
                   'finding below.', small))
    if ai_note:
        story.append(P(escape(_latin(ai_note)), small))

    story += [PageBreak(), P("The document, with flagged passages highlighted", h2)]
    by_page: Dict[int, List[tuple]] = {}
    for f in findings:
        for pg, q in (f.get("locations") or ([(f["page"], f["quote"])] if f.get("quote") else [])):
            by_page.setdefault(pg, []).append((q, f["severity"], f["no"]))
    for p in pages:
        story.append(P(f"<b>Page {p['page']}</b>", small))
        paras = [x for x in re.split(r"\n\s*\n", p["text"]) if x.strip()]
        if len(paras) <= 1:      # no blank lines: break at lines that end a sentence
            paras = [x for x in re.split(r"(?<=[.:;])\s*\n", p["text"]) if x.strip()]
        for par in paras:
            collapsed = _collapse(_latin(par))
            marks = [(_latin(q), s, n) for q, s, n in by_page.get(p["page"], [])]
            story.append(P(_mark_paragraph(collapsed, marks)))
        story.append(Spacer(1, 3 * mm))

    story += [PageBreak(), P("Findings and suggested changes", h2)]
    for f in findings:
        head = (f'<b>[{f["no"]}] {escape(_latin(f["title"]))}</b> &nbsp; '
                f'<font backColor="{_COLOURS[f["severity"]]}"> {SEVERITY_LABEL[f["severity"]]} </font> &nbsp; '
                f'<font size="8" color="#555555">{KINDS[f["kind"]]}'
                f'{(" - page " + str(f["page"])) if f.get("page") else ""}</font>')
        story.append(P(head))
        if f.get("quote"):
            story.append(P("<i>In the document:</i> " + escape(_latin(f["quote"])), quote_style))
        story.append(P("<b>Why it matters:</b> " + escape(_latin(f["issue"]))))
        story.append(P("<b>Suggested change:</b> " + escape(_latin(f["suggestion"]))))
        if f.get("suggested_wording"):
            story.append(P("<b>Suggested wording:</b> " + escape(_latin(f["suggested_wording"])), quote_style))
        if f.get("bylaw_refs"):
            story.append(P("<b>Related bye-laws:</b> " + escape(_latin("; ".join(
                f"{b.get('clause_ref') or ''} {b.get('heading') or ''}".strip() for b in f["bylaw_refs"][:3]))), small))
        story.append(Spacer(1, 3 * mm))
    if not findings:
        story.append(P("No points were raised by the checklist. That does not mean the document is safe to sign."))

    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=16 * mm, rightMargin=16 * mm, topMargin=15 * mm,
                            bottomMargin=15 * mm, title=_latin(f"Contract review: {title}"), author="Society app")

    def footer(canvas, d):
        canvas.saveState()
        canvas.setFont("Helvetica", 7.5)
        canvas.setFillColor(colors.HexColor("#777777"))
        canvas.drawString(16 * mm, 8 * mm, "Automated checklist review - not legal advice")
        canvas.drawRightString(A4[0] - 16 * mm, 8 * mm, f"Page {d.page}")
        canvas.restoreState()

    doc.build(story, onFirstPage=footer, onLaterPages=footer)
    return buf.getvalue()
