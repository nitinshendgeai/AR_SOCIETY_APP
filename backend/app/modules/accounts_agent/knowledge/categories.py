"""Knowledge categories: which Legal Library document types are reference material, and how they are told apart.

Every category is derived from the Legal Library's own `document_type`, so the approval a document needs is the one the
library already enforces (documents.verify). Nothing here approves anything."""
from typing import Optional

LEGAL = "legal_reference"            # Act, rules, notifications, GRs, model bye-laws; a society's registered bye-laws
POLICY = "society_policy"            # society-specific approved policies, procedures and resolutions
ACCOUNTING = "accounting_guidance"   # accounting policy and approved accounting guidance
OPERATIONAL = "agent_operational"    # how the Accounts Agent itself works (internal documentation)
COMPLIANCE = "compliance_reference"  # compliance and operational reference documents

CATEGORIES = (LEGAL, POLICY, ACCOUNTING, OPERATIONAL, COMPLIANCE)
# What an answer about law, accounting or society rules may draw on unless the caller asks, and is allowed, for more.
DEFAULT_CATEGORIES = (LEGAL, POLICY, ACCOUNTING, COMPLIANCE)
INTERNAL_CATEGORIES = (OPERATIONAL,)

LABELS = {
    LEGAL: "Maharashtra bye-laws / legal reference",
    POLICY: "Society policy or resolution (not statutory law)",
    ACCOUNTING: "Accounting guidance",
    OPERATIONAL: "Accounts Agent operational documentation (internal)",
    COMPLIANCE: "Compliance / operational reference",
}

BY_TYPE = {
    "ACT": LEGAL, "STATUTORY_RULES": LEGAL, "GAZETTE_NOTIFICATION": LEGAL, "GOVERNMENT_RESOLUTION": LEGAL,
    "GOVERNMENT_ORDER": LEGAL, "REGISTRAR_CIRCULAR": LEGAL, "COURT_ORDER": LEGAL, "REGISTERED_BYELAWS": LEGAL,
    "BYELAW_AMENDMENT": LEGAL, "MODEL_BYELAWS": LEGAL,
    "SOCIETY_POLICY": POLICY, "VENDOR_APPROVAL_POLICY": POLICY, "AGM_MINUTES": POLICY, "SGM_MINUTES": POLICY,
    "COMMITTEE_MINUTES": POLICY,
    "ACCOUNTING_POLICY": ACCOUNTING, "ACCOUNTING_GUIDANCE": ACCOUNTING,
    "AGENT_OPERATIONAL_DOC": OPERATIONAL,
    "COMPLIANCE_REFERENCE": COMPLIANCE,
}


def category_of(document_type: str) -> Optional[str]:
    return BY_TYPE.get(document_type)
