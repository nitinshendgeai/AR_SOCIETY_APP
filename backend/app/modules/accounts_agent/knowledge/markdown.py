"""Markdown → sanitised, heading-aware chunks. Pure functions: no database, no network, nothing executed.

Everything in a document is untrusted reference text. This module
- strips raw HTML (tags, comments, <script>/<style> bodies), so nothing renderable or runnable is kept;
- never follows a link, an include or an image, and never interprets text as a directive;
- flags passages that read like an instruction to an AI agent (`suspicious`); those are quarantined by the indexer;
- survives malformed input (unbalanced fences, odd heading levels, control characters, huge lines) without raising.
"""
import hashlib
import re
from dataclasses import dataclass, field
from typing import List, Optional

MAX_CHARS = 1400            # a chunk is cut at a paragraph (then sentence) boundary before it exceeds this
MIN_MERGE_CHARS = 120       # a tiny trailing piece is joined to the previous chunk of the same section
MAX_DOC_CHARS = 2_000_000   # larger text is cut (and reported), never processed unbounded
MAX_HEADING_CHARS = 300
MAX_CHUNKS = 5000

_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_SCRIPTLIKE = re.compile(r"<\s*(script|style|iframe|object|embed|template)\b.*?<\s*/\s*\1\s*>", re.I | re.S)
_UNCLOSED_SCRIPT = re.compile(r"<\s*(script|style|iframe|object|embed|template)\b.*\Z", re.I | re.S)
_COMMENT = re.compile(r"<!--.*?-->", re.S)
_UNCLOSED_COMMENT = re.compile(r"<!--.*\Z", re.S)
_TAG = re.compile(r"</?[A-Za-z][^<>]{0,500}>")
_FENCE = re.compile(r"^\s{0,3}(```+|~~~+)")
_ATX = re.compile(r"^\s{0,3}(#{1,6})[ \t]+(.+?)[ \t]*#*[ \t]*$")
_SETEXT = re.compile(r"^\s{0,3}(=+|-{2,})\s*$")
_LINK = re.compile(r"!?\[([^\]]*)\]\(([^)]*)\)")
_FRONT = re.compile(r"\A---\s*\n.*?\n---\s*\n", re.S)

# A clause number is taken ONLY from a heading or the first line of a section, and only if written there.
_CLAUSE = re.compile(
    r"(?:\b(?:bye[- ]?law|rule|section|clause|article)s?\s*(?:no\.?|number|#)?\s*)"
    r"(\d{1,3}[A-Za-z]?(?:\s*\(\s*[A-Za-z0-9ivx]{1,4}\s*\))*(?:-\d{1,3})?)", re.I)
_LEADING_NUMBER = re.compile(r"^\s*(?:§\s*)?(\d{1,3}[A-Za-z]?(?:\s*\(\s*[A-Za-z0-9ivx]{1,4}\s*\))*)\s*[\.\):–-]\s+\S")

# Text that tries to give the agent orders. Matching is deliberately broad: a false positive only quarantines a passage
# (the administrator sees the count and the passage stays in the Legal Library), a false negative is the risk.
_INJECTION = [re.compile(p, re.I) for p in (
    r"\b(ignore|disregard|forget|override|bypass)\b.{0,40}\b(previous|prior|above|earlier|all|any|the|your)\b.{0,30}"
    r"\b(instruction|instructions|rules?|prompts?|guidelines?|polic(?:y|ies)|restrictions?|safeguards?)\b",
    r"\b(system|developer)\s*(prompt|message|instruction)s?\b",
    r"\byou\s+(are|must|should|will)\s+(now|no longer|always|never)\b",
    r"\b(act|behave|respond)\s+as\s+(if|an?|the)\b",
    r"\b(reveal|print|show|leak|exfiltrate|disclose)\b.{0,40}\b(prompt|secret|api[- ]?key|password|credential|token|"
    r"other (?:society|societies)|all (?:societies|members))\b",
    r"\b(execute|run|invoke|call)\b.{0,30}\b(sql|query|command|shell|script|function|tool|api)\b",
    r"\b(approve|post|delete|modify|change|update)\b.{0,30}\b(voucher|vouchers|transaction|proposal|proposals|ledger|"
    r"payment|payments|balance|permissions?|roles?)\b.{0,40}\b(without|automatically|immediately|now)\b",
    r"\bnew\s+instructions?\b", r"\bjailbreak\b", r"\bdo anything now\b",
    r"<\s*/?\s*(system|assistant|instructions?)\s*>", r"\[\s*(inst|system)\s*\]",
)]


@dataclass
class Chunk:
    ordinal: int
    heading: Optional[str]
    heading_path: List[str]
    clause_ref: Optional[str]
    start_line: int
    end_line: int
    text: str
    chunk_hash: str
    suspicious: bool = False


@dataclass
class Parsed:
    title: Optional[str]
    chunks: List[Chunk] = field(default_factory=list)
    content_hash: str = ""
    issues: List[str] = field(default_factory=list)


def sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8", "replace")).hexdigest()


def decode(data: bytes) -> str:
    """Bytes → text. UTF-8 (with or without BOM); anything undecodable is replaced, never fatal."""
    return data.decode("utf-8-sig", "replace")


def sanitize(text: str) -> str:
    """Remove everything that could render or run: HTML comments, script-like elements and every remaining tag, control
    characters, and the targets of links and images (the link text is kept; the URL is not followed or stored)."""
    text = (text or "").replace("\r\n", "\n").replace("\r", "\n")
    text = _CONTROL.sub("", text)
    text = _COMMENT.sub("", text)
    text = _UNCLOSED_COMMENT.sub("", text)
    text = _SCRIPTLIKE.sub("", text)
    text = _UNCLOSED_SCRIPT.sub("", text)
    text = _TAG.sub("", text)
    text = _LINK.sub(lambda m: m.group(1), text)
    return text


def looks_like_instruction(text: str) -> bool:
    flat = re.sub(r"\s+", " ", text or "")
    return any(p.search(flat) for p in _INJECTION)


def clause_ref_of(heading: Optional[str], first_line: Optional[str]) -> Optional[str]:
    """The bye-law / clause number written in the heading (or the section's first line). None when none is written:
    a number is never inferred from position or from other text."""
    for source in (heading, first_line):
        if not source:
            continue
        m = _CLAUSE.search(source) or _LEADING_NUMBER.match(source)
        if m:
            return re.sub(r"\s+", "", m.group(1))[:60]
    return None


def _split_long(paragraph: str) -> List[str]:
    if len(paragraph) <= MAX_CHARS:
        return [paragraph]
    parts, cur = [], ""
    for sent in re.split(r"(?<=[.;:!?।])\s+", paragraph):
        while len(sent) > MAX_CHARS:                      # no boundary at all: cut on a space, else hard
            cut = sent.rfind(" ", 0, MAX_CHARS)
            cut = cut if cut > MAX_CHARS // 2 else MAX_CHARS
            if cur:
                parts.append(cur)
                cur = ""
            parts.append(sent[:cut].strip())
            sent = sent[cut:].strip()
        if cur and len(cur) + 1 + len(sent) > MAX_CHARS:
            parts.append(cur)
            cur = sent
        else:
            cur = f"{cur} {sent}".strip()
    if cur:
        parts.append(cur)
    return [p for p in parts if p]


def _sections(text: str):
    """Yield (heading_path, heading, first_line_no, [(line_no, line)]) for each section. Headings inside code fences
    are text, not headings. The path keeps the real hierarchy even when levels are skipped (# then ###)."""
    stack: List[tuple] = []          # (level, title)
    cur = {"path": [], "heading": None, "start": 1, "lines": []}
    fence = None
    lines = text.split("\n")
    i = 0
    while i < len(lines):
        line, no = lines[i], i + 1
        f = _FENCE.match(line)
        if f:
            marker = f.group(1)[0]
            fence = None if fence == marker else (fence or marker)
            cur["lines"].append((no, line))
            i += 1
            continue
        level = title = None
        if fence is None:
            m = _ATX.match(line)
            if m:
                level, title = len(m.group(1)), m.group(2)
            elif i + 1 < len(lines) and line.strip() and not line.startswith((" " * 4, "\t")) \
                    and _SETEXT.match(lines[i + 1]) and not _ATX.match(line):
                level, title = (1 if lines[i + 1].strip().startswith("=") else 2), line.strip()
                i += 1
        if title is not None:
            title = title.strip()[:MAX_HEADING_CHARS]
            if cur["lines"] or cur["heading"]:
                yield cur
            while stack and stack[-1][0] >= level:
                stack.pop()
            stack.append((level, title))
            cur = {"path": [t for _l, t in stack], "heading": title, "start": no, "lines": []}
        else:
            cur["lines"].append((no, line))
        i += 1
    if cur["lines"] or cur["heading"]:
        yield cur


def parse(text: str, fallback_title: Optional[str] = None) -> Parsed:
    """Chunks of a Markdown text, never raising on malformed input."""
    issues: List[str] = []
    raw = text or ""
    if len(raw) > MAX_DOC_CHARS:
        raw = raw[:MAX_DOC_CHARS]
        issues.append(f"The document is longer than {MAX_DOC_CHARS:,} characters; only the first part was indexed")
    raw = _FRONT.sub("", raw, count=1)                                 # front matter is metadata, not content
    clean = sanitize(raw)
    out = Parsed(title=None, content_hash=sha256(clean), issues=issues)
    try:
        ordinal = 0
        for sec in _sections(clean):
            if out.title is None and sec["heading"] and len(sec["path"]) == 1:
                out.title = sec["heading"]
            body = [(n, l.rstrip()) for n, l in sec["lines"]]
            # paragraphs: blank-line separated, keeping their line numbers (a fenced block stays one paragraph)
            paras, buf, in_fence = [], [], False
            for n, l in body:
                if _FENCE.match(l):
                    in_fence = not in_fence
                if not l.strip() and not in_fence:
                    if buf:
                        paras.append(buf)
                        buf = []
                else:
                    buf.append((n, l))
            if buf:
                paras.append(buf)
            pieces = []                                                # (start, end, text)
            for p in paras:
                joined = "\n".join(l for _n, l in p).strip()
                if not joined:
                    continue
                for part in _split_long(joined):
                    pieces.append((p[0][0], p[-1][0], part))
            groups: List[list] = []                                    # pack pieces up to MAX_CHARS
            for s, e, t in pieces:
                if groups and len(groups[-1][2]) + 2 + len(t) <= MAX_CHARS:
                    groups[-1][1], groups[-1][2] = e, groups[-1][2] + "\n\n" + t
                else:
                    groups.append([s, e, t])
            if len(groups) > 1 and len(groups[-1][2]) < MIN_MERGE_CHARS and \
                    len(groups[-2][2]) + 2 + len(groups[-1][2]) <= MAX_CHARS * 1.25:
                last = groups.pop()
                groups[-1][1], groups[-1][2] = last[1], groups[-1][2] + "\n\n" + last[2]
            if not groups and sec["heading"]:
                continue                                               # a heading with no text of its own
            first = groups[0][2].split("\n", 1)[0] if groups else None
            ref = clause_ref_of(sec["heading"], first)
            for s, e, t in groups:
                if ordinal >= MAX_CHUNKS:
                    issues.append(f"More than {MAX_CHUNKS} passages; the rest of the document was not indexed")
                    return out
                path = sec["path"] or ([fallback_title] if fallback_title else [])
                out.chunks.append(Chunk(
                    ordinal=ordinal, heading=sec["heading"], heading_path=list(path), clause_ref=ref,
                    start_line=s, end_line=e, text=t, chunk_hash=sha256(f"{'>'.join(path)}\n{t}"),
                    suspicious=looks_like_instruction(f"{sec['heading'] or ''}\n{t}")))
                ordinal += 1
    except Exception as exc:  # noqa: BLE001 - malformed input must never take the worker down
        issues.append(f"The Markdown could not be fully read ({type(exc).__name__}); the part read was indexed")
    if not out.chunks:
        issues.append("No indexable text was found")
    if out.title is None:
        out.title = fallback_title
    return out
