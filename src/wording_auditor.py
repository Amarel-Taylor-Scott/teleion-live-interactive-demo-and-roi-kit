"""Deterministic wording, analog-language, and zero-CDN compliance auditor with Wilson 95% CIs."""

from __future__ import annotations

import html
import json
import math
import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from .grid_runtime import GridCell, load_default_grid

JSON_SCRIPT_RE = re.compile(
    r'(?is)<script\b[^>]*type=["\']application/json["\'][^>]*>(.*?)</script>'
)
SCRIPT_STYLE_SVG_RE = re.compile(
    r"(?is)<(?:script|style|svg|noscript)\b[^>]*>.*?</(?:script|style|svg|noscript)>"
)
LEAF_CLOSED_DETAILS_RE = re.compile(
    r"(?is)<details\b(?![^>]*\bopen\b)[^>]*>(?:(?!</?details\b).)*?</details>"
)
LEAF_OPEN_DETAILS_RE = re.compile(
    r"(?is)<details\b[^>]*\bopen\b[^>]*>((?:(?!</?details\b).)*?)</details>"
)
HIDDEN_BLOCK_RE = re.compile(
    r"(?is)<(?P<tag>section|div|aside|form|pre|article|p)\b[^>]*\bhidden\b[^>]*>.*?</(?P=tag)>"
)
VISIBLE_PRE_RE = re.compile(r"(?is)<pre\b[^>]*>.*?</pre>")
HTML_TAG_RE = re.compile(r"<[^>]+>")
WHITESPACE_RE = re.compile(r"\s+")
TITLE_RE = re.compile(r"(?is)<title\b[^>]*>(.*?)</title>")
META_DESC_RE = re.compile(
    r'(?is)<meta\b[^>]*name=["\']description["\'][^>]*content=["\']([^"\']*)["\']'
)
EXTERNAL_CDN_RE = re.compile(
    r'(?i)(?:src|href)\s*=\s*["\']https?://[^"\']+["\']|url\(\s*["\']?https?://[^)]+\)|@import\s+["\']https?://[^"\']+["\']'
)


@dataclass(frozen=True)
class CompiledWordingRule:
    """Single compiled declarative wording invariant."""

    rule_id: str
    category: str
    source: str
    weight: float
    scan_scope: str
    regex: Optional[re.Pattern[str]]
    literal_char: Optional[str]
    remediation: str


def default_rules_path() -> Path:
    """Resolve the canonical declarative wording rules specification path."""
    return Path(__file__).resolve().parent.parent / "config" / "wording_rules_spec.json"


def wilson_score_interval(
    success_units: float,
    total_units: float,
    cell: GridCell,
) -> Dict[str, float]:
    """Compute continuous 0 to 100 score and exact Wilson 95% confidence interval."""
    scale_min = cell.get_float("score_scale_min")
    scale_max = cell.get_float("score_scale_max")
    z_score = cell.get_float("ci_z_score")
    half_div = cell.get_float("wilson_half_divisor")
    quad_div = cell.get_float("wilson_quad_divisor")
    digits = cell.get_int("score_round_digits")
    ci_level = cell.get_float("ci_level_pct")

    if total_units <= 0.0:
        return {
            "score": scale_min,
            "ci_low": scale_min,
            "ci_high": scale_min,
            "ci_level_pct": ci_level,
            "effective_units": 0.0,
        }

    clamped_success = max(0.0, min(float(total_units), float(success_units)))
    proportion = clamped_success / float(total_units)
    z_sq = z_score * z_score
    denom = 1.0 + (z_sq / float(total_units))
    center = (proportion + (z_sq / (half_div * float(total_units)))) / denom
    variance_term = (
        (proportion * (1.0 - proportion)) / float(total_units)
        + z_sq / (quad_div * float(total_units) * float(total_units))
    )
    margin = (z_score / denom) * math.sqrt(max(0.0, variance_term))

    score_pct = round(max(scale_min, min(scale_max, proportion * scale_max)), digits)
    ci_low_pct = round(max(scale_min, min(score_pct, (center - margin) * scale_max)), digits)
    ci_high_pct = round(max(score_pct, min(scale_max, (center + margin) * scale_max)), digits)

    return {
        "score": score_pct,
        "ci_low": ci_low_pct,
        "ci_high": ci_high_pct,
        "ci_level_pct": ci_level,
        "effective_units": round(float(total_units), digits),
    }


def _decode_hex_codepoint(hex_str: str) -> str:
    return chr(int("0x" + hex_str.strip(), 0))


def _escape_raw_evidence(text: str, stealth_chars: Sequence[str], em_dash_char: str) -> str:
    cleaned = text.replace(em_dash_char, "\\u2014") if em_dash_char else text
    for ch in stealth_chars:
        cleaned = cleaned.replace(ch, "")
    return WHITESPACE_RE.sub(" ", cleaned).strip()


def _flatten_json_strings(obj: Any, collected: List[str]) -> None:
    if isinstance(obj, str):
        collected.append(obj)
        return
    if isinstance(obj, Mapping):
        for val in obj.values():
            _flatten_json_strings(val, collected)
        return
    if isinstance(obj, (list, tuple)):
        for item in obj:
            _flatten_json_strings(item, collected)


class WordingAuditor:
    """Deterministic wording compliance auditor driven strictly by declarative rules and GridCell."""

    def __init__(
        self,
        rules_spec: Mapping[str, Any],
        cell: Optional[GridCell] = None,
    ) -> None:
        self._cell = cell or load_default_grid().resolve_cell()
        self.schema_id = str(rules_spec["schema_id"])
        self._stealth_chars: Tuple[str, ...] = tuple(
            _decode_hex_codepoint(h) for h in rules_spec.get("stealth_codepoints_hex", ())
        )
        self._em_dash_char: str = ""
        compiled: List[CompiledWordingRule] = []
        for entry in rules_spec.get("rules", ()):
            literal_char: Optional[str] = None
            compiled_rx: Optional[re.Pattern[str]] = None
            if "codepoint_hex" in entry:
                literal_char = _decode_hex_codepoint(str(entry["codepoint_hex"]))
                if str(entry["codepoint_hex"]).lower() == "2014":
                    self._em_dash_char = literal_char
            else:
                joined = "".join(str(part) for part in entry["pattern_parts"])
                compiled_rx = re.compile(joined, re.IGNORECASE)
            compiled.append(
                CompiledWordingRule(
                    rule_id=str(entry["id"]),
                    category=str(entry["category"]),
                    source=str(entry["source"]),
                    weight=float(entry["weight"]),
                    scan_scope=str(entry["scan_scope"]),
                    regex=compiled_rx,
                    literal_char=literal_char,
                    remediation=str(entry["remediation"]),
                )
            )
        self._rules: Tuple[CompiledWordingRule, ...] = tuple(compiled)

    @classmethod
    def from_files(
        cls,
        rules_path: Optional[Path] = None,
        cell: Optional[GridCell] = None,
    ) -> "WordingAuditor":
        raw = json.loads(Path(rules_path or default_rules_path()).read_text(encoding="utf-8"))
        return cls(raw, cell=cell)

    @property
    def rules(self) -> Tuple[CompiledWordingRule, ...]:
        return self._rules

    def canonicalize_text(self, raw_text: str) -> str:
        """Apply NFKC normalization and invisible stealth-character stripping."""
        normalized = unicodedata.normalize("NFKC", raw_text)
        for ch in self._stealth_chars:
            normalized = normalized.replace(ch, "")
        normalized = "".join(
            ch for ch in normalized if unicodedata.category(ch) != "Cc" or ch in ("\n", "\t", "\r")
        )
        return WHITESPACE_RE.sub(" ", normalized).strip()

    def extract_html_surfaces(self, raw_html: str) -> Tuple[str, str, str, int, int, int]:
        """Extract visible text, open-surface text, embedded JSON payload text, open words, pre count, and CDN hits."""
        title_match = TITLE_RE.search(raw_html)
        desc_match = META_DESC_RE.search(raw_html)
        head_pieces: List[str] = []
        if title_match:
            head_pieces.append(html.unescape(title_match.group(1)))
        if desc_match:
            head_pieces.append(html.unescape(desc_match.group(1)))

        embedded_strings: List[str] = []
        for match in JSON_SCRIPT_RE.finditer(raw_html):
            body = match.group(1).strip()
            if not body:
                continue
            try:
                parsed = json.loads(body)
                _flatten_json_strings(parsed, embedded_strings)
            except json.JSONDecodeError:
                embedded_strings.append(body)
        embedded_text = self.canonicalize_text(" ".join(embedded_strings))

        stripped = SCRIPT_STYLE_SVG_RE.sub(" ", raw_html)
        all_visible_raw = html.unescape(HTML_TAG_RE.sub(" ", stripped))
        visible_text = self.canonicalize_text(" ".join(head_pieces + [all_visible_raw]))

        max_passes = self._cell.get_int("simplicity_max_nesting_passes")
        open_html = stripped
        for _ in range(max_passes):
            next_html = LEAF_CLOSED_DETAILS_RE.sub(" ", open_html)
            next_html = LEAF_OPEN_DETAILS_RE.sub(r" \1 ", next_html)
            if next_html == open_html:
                break
            open_html = next_html
        for _ in range(max_passes):
            next_h = HIDDEN_BLOCK_RE.sub(" ", open_html)
            if next_h == open_html:
                break
            open_html = next_h

        pre_count = len(VISIBLE_PRE_RE.findall(open_html))
        open_visible = self.canonicalize_text(html.unescape(HTML_TAG_RE.sub(" ", open_html)))
        open_words = len(open_visible.split()) if open_visible else 0
        cdn_hits = len(EXTERNAL_CDN_RE.findall(raw_html))
        return visible_text, open_visible, embedded_text, open_words, pre_count, cdn_hits

    def _compute_simplicity_score(self, open_words: int, pre_count: int) -> float:
        scale_min = self._cell.get_float("score_scale_min")
        scale_max = self._cell.get_float("score_scale_max")
        ceiling = float(self._cell.get_int("simplicity_ideal_words_ceiling"))
        divisor = self._cell.get_float("simplicity_excess_word_divisor")
        max_word_pen = self._cell.get_float("simplicity_max_word_penalty")
        digits = self._cell.get_int("score_round_digits")

        excess = max(0.0, float(open_words) - ceiling)
        word_penalty = min(max_word_pen, excess / divisor)
        pre_penalty = float(pre_count) * (max_word_pen / divisor)
        return round(max(scale_min, min(scale_max, scale_max - word_penalty - pre_penalty)), digits)

    def evaluate_text(
        self,
        raw_text: str,
        target_label: str = "inline_text",
        is_html: bool = False,
        positive_anchors: Optional[Mapping[str, str]] = None,
    ) -> Dict[str, Any]:
        """Score raw text, Markdown, JSON strings, or standalone HTML across all wording rules."""
        context_chars = self._cell.get_int("snippet_context_chars")
        max_hits = self._cell.get_int("max_reported_hits_per_rule")
        usable_floor = self._cell.get_float("default_usable_confidence_0_100")

        if is_html:
            (
                visible_text,
                open_visible_text,
                embedded_text,
                open_words,
                open_pre_count,
                cdn_hits,
            ) = self.extract_html_surfaces(raw_html=raw_text)
            combined_copy = self.canonicalize_text(f"{visible_text} {embedded_text}")
        else:
            visible_text = self.canonicalize_text(raw_text)
            open_visible_text = visible_text
            embedded_text = ""
            combined_copy = visible_text
            open_words = len(visible_text.split()) if visible_text else 0
            open_pre_count = 0
            cdn_hits = 0

        violations: List[Dict[str, Any]] = []
        base_total_weight = sum(rule.weight for rule in self._rules)
        effective_total_units = base_total_weight
        passed_units = base_total_weight
        total_hit_count = 0
        em_dash_count = 0

        for rule in self._rules:
            if rule.scan_scope == "raw":
                target_text = raw_text
            elif rule.scan_scope == "html_visible":
                target_text = visible_text if is_html else ""
            else:
                target_text = combined_copy

            hit_snippets: List[str] = []
            hit_count = 0

            if rule.literal_char is not None:
                start_idx = 0
                while True:
                    pos = target_text.find(rule.literal_char, start_idx)
                    if pos == -1:
                        break
                    hit_count += 1
                    if len(hit_snippets) < max_hits:
                        lo = max(0, pos - context_chars)
                        hi = min(len(target_text), pos + context_chars)
                        hit_snippets.append(
                            _escape_raw_evidence(
                                target_text[lo:hi], self._stealth_chars, self._em_dash_char
                            )
                        )
                    start_idx = pos + 1
                if rule.rule_id == "r08_zero_em_dash":
                    em_dash_count = hit_count
            elif rule.regex is not None and target_text:
                for match in rule.regex.finditer(target_text):
                    hit_count += 1
                    if len(hit_snippets) < max_hits:
                        lo = max(0, match.start() - context_chars)
                        hi = min(len(target_text), match.end() + context_chars)
                        hit_snippets.append(
                            _escape_raw_evidence(
                                target_text[lo:hi], self._stealth_chars, self._em_dash_char
                            )
                        )

            if hit_count > 0:
                total_hit_count += hit_count
                passed_units -= rule.weight
                if hit_count > 1:
                    effective_total_units += float(hit_count - 1)
                violations.append(
                    {
                        "rule_id": rule.rule_id,
                        "category": rule.category,
                        "source": rule.source,
                        "weight": rule.weight,
                        "hit_count": hit_count,
                        "sample_snippets": hit_snippets,
                        "remediation": rule.remediation,
                    }
                )

        if cdn_hits > 0:
            total_hit_count += cdn_hits
            effective_total_units += float(cdn_hits)
            violations.append(
                {
                    "rule_id": "zero_external_cdn_policy",
                    "category": "standalone_isolation",
                    "source": "standalone_policy",
                    "weight": float(cdn_hits),
                    "hit_count": cdn_hits,
                    "sample_snippets": ["External HTTP/HTTPS asset reference detected in HTML."],
                    "remediation": "Inline all styles, scripts, and SVG artwork with zero external URLs.",
                }
            )

        compliance_ci = wilson_score_interval(passed_units, effective_total_units, self._cell)
        combined_lower = combined_copy.lower()
        anchors_present: Dict[str, bool] = {}
        if positive_anchors:
            for anchor_name, anchor_phrase in positive_anchors.items():
                anchors_present[str(anchor_name)] = str(anchor_phrase).lower() in combined_lower

        simplicity_score = self._compute_simplicity_score(open_words, open_pre_count)

        return {
            "target": target_label,
            "rules_evaluated": len(self._rules),
            "rules_violated": len(violations),
            "total_violation_hits": total_hit_count,
            "em_dash_count": em_dash_count,
            "external_cdn_hits": cdn_hits,
            "wording_compliance": compliance_ci,
            "meets_usable_floor": compliance_ci["score"] >= usable_floor,
            "usable_confidence_floor": usable_floor,
            "visible_words": len(visible_text.split()) if visible_text else 0,
            "open_surface_words": open_words,
            "open_surface_pre_blocks": open_pre_count,
            "simplicity_score_0_100": simplicity_score,
            "positive_anchors": anchors_present,
            "all_positive_anchors_present": all(anchors_present.values()) if anchors_present else True,
            "violations": violations,
            "open_surface_excerpt": open_visible_text[:context_chars],
        }

    def evaluate_html(
        self,
        raw_html: str,
        target_label: str = "standalone.html",
        positive_anchors: Optional[Mapping[str, str]] = None,
    ) -> Dict[str, Any]:
        """Audit standalone HTML including visible copy, embedded JSON payloads, em dashes, and CDNs."""
        return self.evaluate_text(
            raw_html,
            target_label=target_label,
            is_html=True,
            positive_anchors=positive_anchors,
        )

    def evaluate_json_corpus(
        self,
        corpus_payload: Mapping[str, Any],
        target_label: str = "corpus.json",
        positive_anchors: Optional[Mapping[str, str]] = None,
    ) -> Dict[str, Any]:
        """Audit every string field inside a declarative JSON corpus."""
        strings: List[str] = []
        _flatten_json_strings(corpus_payload, strings)
        joined = "\n".join(strings)
        return self.evaluate_text(
            joined,
            target_label=target_label,
            is_html=False,
            positive_anchors=positive_anchors,
        )
