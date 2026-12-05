#!/usr/bin/env python3
"""Linter for CVs, cover letters, and LinkedIn messages against config/humanise.md."""

from __future__ import annotations

import argparse
import html
import re
import statistics
import sys
from dataclasses import dataclass
from pathlib import Path

MONTH_NAMES = {
    "jan", "january", "feb", "february", "mar", "march", "apr", "april",
    "may", "jun", "june", "jul", "july", "aug", "august", "sep", "sept",
    "september", "oct", "october", "nov", "november", "dec", "december",
}

BANNED_SINGLE_PATTERNS: list[tuple[str, str]] = [
    ("delve", r"\bdelv(?:e|es|ed|ing)\b"),
    ("leverage", r"\bleverag(?:e|es|ed|ing)\b"),
    ("utilise/utilize", r"\butili[sz](?:e|es|ed|ing)\b"),
    ("spearhead", r"\bspearhead(?:s|ed|ing)?\b"),
    ("seamless", r"\bseamless(?:ly)?\b"),
    ("robust", r"\brobust\b"),
    ("synergy", r"\bsynergy\b"),
    ("cutting-edge", r"\bcutting-edge\b"),
    ("game-changer", r"\bgame-changer\b"),
    ("holistic", r"\bholistic\b"),
    ("tapestry", r"\btapestry\b"),
    ("landscape", r"\blandscape\b"),
    ("realm", r"\brealm\b"),
    ("embark", r"\bembark(?:s|ed|ing)?\b"),
    ("foster", r"\bfoster(?:s|ed|ing)?\b"),
    ("pivotal", r"\bpivotal\b"),
    ("meticulous", r"\bmeticulous(?:ly)?\b"),
    ("testament to", r"\btestament to\b"),
    ("navigate", r"\bnavigat(?:e|es|ed|ing)\b"),
    ("elevate", r"\belevat(?:e|es|ed|ing)\b"),
    ("empower", r"\bempower(?:s|ed|ing)?\b"),
    ("unlock", r"\bunlock(?:s|ed|ing)?\b"),
    ("harness", r"\bharness(?:es|ed|ing)?\b"),
    ("proven track record", r"\bproven track record\b"),
    ("passionate about", r"\bpassionate about\b"),
    ("I am excited to", r"\bi am excited to\b"),
    ("I am writing to apply", r"\bi am writing to apply\b"),
    ("I am writing to express", r"\bi am writing to express\b"),
    ("aligns perfectly", r"\baligns? perfectly\b"),
    ("a perfect fit", r"\ba perfect fit\b"),
    ("hit the ground running", r"\bhit the ground running\b"),
    ("fast-paced environment", r"\bfast-paced environment\b"),
    ("in today's", r"\bin today['’]s\b"),
    ("dynamic", r"\bdynamic\b"),
    ("thrilled", r"\bthrilled\b"),
    ("eager to", r"\beager to\b"),
    ("I believe I would", r"\bi believe i would\b"),
    ("which is exactly", r"\bwhich is exactly\b"),
    ("the exact work", r"\bthe exact work\b"),
    ("not only ... but also", r"\bnot only\b[^.!?]*?\bbut also\b"),
    ("bridging the gap", r"\bbridging the gap\b"),
]

NON_ADVERB_LY = {
    "only", "family", "early", "daily", "weekly", "monthly", "yearly",
    "friendly", "likely", "supply", "apply", "reply", "rely", "july",
    "italy", "holy", "ugly", "silly", "lonely", "lovely", "lively",
    "costly", "timely", "orderly", "elderly", "therly",
}


@dataclass
class Issue:
    level: str  # "ERROR" or "WARN"
    rule: str
    snippet: str


def detect_kind(path: Path, explicit_kind: str | None) -> str:
    if explicit_kind:
        return explicit_kind
    name = path.name
    if "_CV" in name:
        return "cv"
    if "_Cover_Letter" in name:
        return "cover"
    if path.suffix.lower() == ".txt":
        return "message"
    return "cover"


def extract_html_content(raw_html: str) -> tuple[str, list[str], list[str], list[str]]:
    """Return (plain_text, paragraphs, li_items, raw_dash_entities)."""
    body_match = re.search(r"<body[^>]*>(.*?)</body>", raw_html, flags=re.IGNORECASE | re.DOTALL)
    body_html = body_match.group(1) if body_match else raw_html

    # Strip <style> and <script> blocks
    body_html = re.sub(r"<style[^>]*>.*?</style>", " ", body_html, flags=re.IGNORECASE | re.DOTALL)
    body_html = re.sub(r"<script[^>]*>.*?</script>", " ", body_html, flags=re.IGNORECASE | re.DOTALL)

    # Detect &mdash; / &ndash; before unescaping
    raw_entities = re.findall(r"&(?:mdash|ndash);", body_html, flags=re.IGNORECASE)

    # Extract <li> items for CV mode
    li_raw = re.findall(r"<li[^>]*>(.*?)</li>", body_html, flags=re.IGNORECASE | re.DOTALL)
    li_items = []
    for item in li_raw:
        cleaned = html.unescape(re.sub(r"<[^>]+>", " ", item))
        cleaned = re.sub(r"\s+", " ", cleaned).strip()
        if cleaned:
            li_items.append(cleaned)

    # Extract <p> paragraphs
    p_raw = re.findall(r"<p[^>]*>(.*?)</p>", body_html, flags=re.IGNORECASE | re.DOTALL)
    paragraphs = []
    for p in p_raw:
        cleaned = html.unescape(re.sub(r"<[^>]+>", " ", p))
        cleaned = re.sub(r"\s+", " ", cleaned).strip()
        if cleaned:
            paragraphs.append(cleaned)

    # Full plain text with block boundaries preserved
    text_html = re.sub(r"</(?:p|li|div|h[1-6]|tr|section|header|footer)>|<br\s*/?>", "\n", body_html, flags=re.IGNORECASE)
    plain = html.unescape(re.sub(r"<[^>]+>", " ", text_html))
    lines = [re.sub(r"[ \t]+", " ", line).strip() for line in plain.splitlines()]
    plain_text = "\n".join(line for line in lines if line)

    if not paragraphs:
        paragraphs = [p.strip() for p in plain_text.split("\n") if p.strip()]

    return plain_text, paragraphs, li_items, raw_entities


def split_sentences(text: str) -> list[str]:
    """Split text into sentences on . ! ? followed by whitespace, avoiding decimals and abbreviations."""
    protected = re.sub(r"\b(e\.g|i\.e|etc|Dr|Mr|Ms|Mrs|Prof|vs)\.", r"\1<DOT>", text, flags=re.IGNORECASE)
    parts = re.split(r"(?<!\d)(?<=[.!?])\s+", protected.strip())
    sentences = [p.replace("<DOT>", ".").strip() for p in parts if p.strip()]
    return sentences


def _is_date_or_numeric_dash(left_word: str, right_word: str) -> bool:
    if left_word.isdigit() or right_word.isdigit():
        return True
    if left_word.lower() in MONTH_NAMES or right_word.lower() in MONTH_NAMES:
        return True
    return False


def lint_text(
    plain_text: str,
    paragraphs: list[str],
    li_items: list[str],
    raw_entities: list[str],
    kind: str,
    raw_html: str = "",
) -> list[Issue]:
    issues: list[Issue] = []

    # 1. Hard bans: dashes
    for ent in raw_entities:
        issues.append(Issue("ERROR", "dashes", ent))

    for m in re.finditer(r"—", plain_text):
        start = max(0, m.start() - 15)
        end = min(len(plain_text), m.end() + 15)
        issues.append(Issue("ERROR", "dashes", plain_text[start:end].strip()))

    for m in re.finditer(r"(\b[A-Za-z0-9]+)\s+[–-]\s+([A-Za-z0-9]+\b)", plain_text):
        left_w, right_w = m.group(1), m.group(2)
        if not _is_date_or_numeric_dash(left_w, right_w):
            issues.append(Issue("ERROR", "dashes", m.group(0)))

    # 2. Hard bans: banned words/phrases
    for label, pattern in BANNED_SINGLE_PATTERNS:
        for m in re.finditer(pattern, plain_text, flags=re.IGNORECASE):
            issues.append(Issue("ERROR", "banned-word", m.group(0)))

    streamline_matches = list(re.finditer(r"\bstreamlin(?:e|es|ed|ing)\b", plain_text, flags=re.IGNORECASE))
    if len(streamline_matches) > 1:
        for m in streamline_matches[1:]:
            issues.append(Issue("ERROR", "banned-word", f"{m.group(0)} (max 1 allowed)"))

    # 3. Hard bans: rule-of-three (> 1 per document)
    rot_matches = list(re.finditer(r"\b[A-Za-z]+,\s+[A-Za-z]+,?\s+and\s+[A-Za-z]+\b", plain_text))
    if len(rot_matches) > 1:
        for m in rot_matches[1:]:
            issues.append(Issue("ERROR", "rule-of-three", m.group(0)))

    # 4. Hard bans: exclamation marks in CVs/cover letters
    if kind in ("cv", "cover"):
        for m in re.finditer(r"[^.!?\n]*!", plain_text):
            issues.append(Issue("ERROR", "exclamation", m.group(0).strip()[-40:]))

    # Sentences
    if kind == "cv" and li_items:
        sentences = li_items
    else:
        sentences = split_sentences(plain_text)

    # 5. Soft check: sentence > 35 words
    word_counts: list[int] = []
    for sent in sentences:
        words = re.findall(r"\b[\w'’-]+\b", sent)
        wc = len(words)
        word_counts.append(wc)
        if wc > 35:
            snippet = sent[:60] + ("..." if len(sent) > 60 else "")
            issues.append(Issue("WARN", "long-sentence", f"{wc} words: {snippet}"))

    # 6. Soft check: paragraph with > 3 numbers/metrics
    for para in paragraphs:
        metrics = re.findall(r"\b\d[\d,]*(?:\.\d+)?%?\b", para)
        if len(metrics) > 3:
            snippet = para[:60] + ("..." if len(para) > 60 else "")
            issues.append(Issue("WARN", "metric-dense", f"{len(metrics)} metrics: {snippet}"))

    # 7. Soft check: adverb stacks (2+ -ly adverbs in one sentence)
    for sent in sentences:
        ly_words = [
            w for w in re.findall(r"\b[A-Za-z]{4,}ly\b", sent)
            if w.lower() not in NON_ADVERB_LY
        ]
        if len(ly_words) >= 2:
            issues.append(Issue("WARN", "adverb-stack", ", ".join(ly_words)))

    # Cover-letter / message checks (skipped for CVs)
    if kind != "cv":
        # Low burstiness (cover letter)
        if kind == "cover" and len(word_counts) >= 2:
            stdev = statistics.stdev(word_counts)
            has_short = any(wc < 10 for wc in word_counts)
            if stdev < 5.0 or not has_short:
                issues.append(
                    Issue(
                        "WARN",
                        "low-burstiness",
                        f"stdev={stdev:.1f}, min_words={min(word_counts)}",
                    )
                )

        # Same sentence opening used 3+ times
        openings: dict[str, int] = {}
        for sent in sentences:
            m = re.match(r"^([A-Za-z'’]+)\b", sent)
            if m:
                first = m.group(1).lower()
                openings[first] = openings.get(first, 0) + 1
        for word, count in openings.items():
            if count >= 3:
                issues.append(Issue("WARN", "repeated-opening", f"'{word}' used {count} times"))

        # Cover letter paragraph starting with "In my role as" / "With my" / "As a"
        if kind == "cover":
            for para in paragraphs:
                m = re.match(r"^(In my role as|With my|As a)\b", para, flags=re.IGNORECASE)
                if m:
                    issues.append(Issue("WARN", "cliche-para-start", para[:50]))

    # CV bullet shape check
    if kind == "cv" and raw_html:
        li_raw = re.findall(r"<li[^>]*>(.*?)</li>", raw_html, flags=re.IGNORECASE | re.DOTALL)
        if len(li_raw) >= 3:
            bold_label_count = sum(
                1 for item in li_raw
                if re.match(r"^\s*<(?:strong|b)[^>]*>[^<]+:</(?:strong|b)>", item, flags=re.IGNORECASE)
            )
            if bold_label_count > (2 * len(li_raw) / 3):
                issues.append(
                    Issue(
                        "WARN",
                        "uniform-bullets",
                        f"{bold_label_count}/{len(li_raw)} bullets use 'Bold Label:' shape",
                    )
                )

    return issues


def load_allowlist(path: Path) -> list[str]:
    """Proper nouns / official titles that may contain dashes or banned words.
    Global list: config/humanise_allow.txt; per-application list: allow.txt next to the file."""
    phrases: list[str] = []
    for f in (Path(__file__).resolve().parent / "config" / "humanise_allow.txt", path.parent / "allow.txt"):
        if f.exists():
            phrases += [ln.strip() for ln in f.read_text(encoding="utf-8").splitlines()
                        if ln.strip() and not ln.lstrip().startswith("#")]
    return sorted(set(phrases), key=len, reverse=True)


def _mask(text: str, phrases: list[str]) -> str:
    for p in phrases:
        text = re.sub(re.escape(p), "ALLOWEDNAME", text, flags=re.IGNORECASE)
    return text


def lint_file(path: Path, explicit_kind: str | None = None) -> list[Issue]:
    kind = detect_kind(path, explicit_kind)
    raw = path.read_text(encoding="utf-8")
    allow = load_allowlist(path)
    if path.suffix.lower() in (".html", ".htm"):
        plain_text, paragraphs, li_items, raw_entities = extract_html_content(raw)
        if kind == "cover" and paragraphs:
            plain_text = "\n\n".join(paragraphs)
        plain_text = _mask(plain_text, allow)
        paragraphs = [_mask(p, allow) for p in paragraphs]
        li_items = [_mask(li, allow) for li in li_items]
        return lint_text(plain_text, paragraphs, li_items, raw_entities, kind, raw_html=raw)
    else:
        raw = _mask(raw, allow)
        paragraphs = [p.strip() for p in re.split(r"\n\s*\n", raw) if p.strip()]
        return lint_text(raw, paragraphs, [], [], kind)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Lint CVs, cover letters, and messages against config/humanise.md.")
    parser.add_argument("files", nargs="+", type=Path, help="Files to lint (.html, .txt, .md)")
    parser.add_argument("--kind", choices=["cv", "cover", "message"], default=None, help="Document kind override")
    args = parser.parse_args(argv)

    any_error = False
    for path in args.files:
        if not path.exists():
            print(f"ERROR file-not-found: \"{path}\"", file=sys.stderr)
            any_error = True
            continue
        issues = lint_file(path, args.kind)
        errors = sum(1 for i in issues if i.level == "ERROR")
        warns = sum(1 for i in issues if i.level == "WARN")
        if errors > 0:
            any_error = True
        for issue in issues:
            print(f'{issue.level} {issue.rule}: "{issue.snippet}"')
        print(f"{path}: {errors} error(s), {warns} warning(s)")

    return 1 if any_error else 0


if __name__ == "__main__":
    raise SystemExit(main())
