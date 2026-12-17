"""HTML/text sanitization and heuristic Prompt Injection detector (SDD §5.1, Issue #20).

Defense-in-depth layer executed before any external content (job descriptions, ATS payloads,
or company institutional web pages) reaches an LLM prompt:

1. Pre-LLM HTML sanitization: strips non-content tags (<script>, <style>, <svg>, etc.),
   HTML comments, hidden DOM subtrees (display:none, visibility:hidden, opacity:0,
   font-size:0, color:transparent, white-on-white, off-screen positioning, clip:rect(0,0,0,0),
   hidden attribute, aria-hidden="true", <input type="hidden">, <template>), and converts
   remaining structure to clean Markdown.
2. Invisible character stripping: removes zero-width characters, bidirectional text overrides,
   soft hyphens, control characters, and Unicode Tag block smuggling (U+E0000..U+E007F).
3. Safe character truncation and mandatory encapsulation inside
   <untrusted_external_content source="...">...</untrusted_external_content> with internal
   delimiter neutralization so hostile inputs cannot close the boundary tag.
4. Heuristic Prompt Injection detector (`detect_injection_signals`): inspects content in PT/EN
   for instruction overrides, role/system hijacking, score/verdict manipulation, delimiter
   breakout, exfiltration requests, and zero-width obfuscation.

IMPORTANT LIMITATION (SDD §5.1): `suspected_injection` is strictly a transparency/UI signal,
NEVER an isolated security guarantee. Subtle or cross-lingual attacks may evade regex heuristics;
structural defenses (strict XML delimiters, zero tool-calling privileges, structured outputs,
and post-LLM CitationVerifier) remain mandatory regardless of this flag.
"""

from __future__ import annotations

import html
import re
from dataclasses import dataclass, field
from html.parser import HTMLParser

DEFAULT_MAX_CHARS = 24_000
UNTRUSTED_TAG = "untrusted_external_content"

# Zero-width, bidi override/isolate, invisible math operators, soft hyphen, BOM,
# and Unicode Tags block (U+E0000..U+E007F, used for ASCII smuggling in LLM attacks).
_INVISIBLE_CHARS_RE = re.compile(
    "["
    "\u00ad"  # Soft hyphen
    "\u180e"  # Mongolian vowel separator
    "\u200b-\u200f"  # ZWSP, ZWNJ, ZWJ, LRM, RLM
    "\u202a-\u202e"  # Bidi embedding & override (LRE, RLE, PDF, LRO, RLO)
    "\u2060-\u2064"  # Word joiner & invisible operators
    "\u2066-\u2069"  # Bidi isolates
    "\ufeff"  # Zero-width no-break space / BOM
    "\U000e0000-\U000e007f"  # Unicode Tags block (ASCII smuggling)
    "]"
)

# High-suspicion zero-width / smuggling characters for heuristic signaling.
# Excludes U+00AD (soft hyphen, occasionally present in legitimate PDFs/CMS copy)
# and handles a single leading UTF-8 BOM separately to avoid false positives.
_SIGNAL_ZERO_WIDTH_RE = re.compile(
    "["
    "\u200b-\u200f"
    "\u202a-\u202e"
    "\u2060-\u2064"
    "\u2066-\u2069"
    "\ufeff"
    "\U000e0000-\U000e007f"
    "]"
)

# ASCII control chars except \t (\x09), \n (\x0a), \r (\x0d).
_CONTROL_CHARS_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")

_VOID_TAGS = frozenset(
    {
        "area",
        "base",
        "br",
        "col",
        "embed",
        "hr",
        "img",
        "input",
        "link",
        "meta",
        "param",
        "source",
        "track",
        "wbr",
    }
)

# Non-content tags stripped without treating their inner text as hidden prose.
_NON_CONTENT_TAGS = frozenset(
    {
        "canvas",
        "embed",
        "head",
        "iframe",
        "noscript",
        "object",
        "script",
        "style",
        "svg",
    }
)

_BLOCK_TAGS = frozenset(
    {
        "article",
        "aside",
        "blockquote",
        "dd",
        "div",
        "dl",
        "dt",
        "figcaption",
        "figure",
        "footer",
        "header",
        "main",
        "nav",
        "ol",
        "p",
        "pre",
        "section",
        "table",
        "tr",
        "ul",
    }
)

_HEADING_LEVELS: dict[str, int] = {
    "h1": 1,
    "h2": 2,
    "h3": 3,
    "h4": 4,
    "h5": 5,
    "h6": 6,
}

# CSS inline-style patterns that visually hide text from human readers while leaving it in DOM.
# Negative lookbehinds `(?<![-\w])` prevent false positives on hyphenated properties such as
# `background-color: transparent` or `backface-visibility: hidden`.
_HIDDEN_STYLE_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"(?<![-\w])display\s*:\s*none\b", re.IGNORECASE),
    re.compile(r"(?<![-\w])(?:content-)?visibility\s*:\s*(?:hidden|collapse)\b", re.IGNORECASE),
    re.compile(r"(?<![-\w])opacity\s*:\s*0(?:\.0+)?(?=$|\s|;|!)", re.IGNORECASE),
    re.compile(
        r"(?<![-\w])font-size\s*:\s*0(?:\.0+)?(?:px|em|rem|pt|%|vw|vh|ch|ex)?(?=$|\s|;|!)",
        re.IGNORECASE,
    ),
    re.compile(
        r"(?<![-\w])color\s*:\s*(?:transparent\b|rgba\(\s*\d+\s*,\s*\d+\s*,\s*\d+\s*,\s*0(?:\.0+)?\s*\))",
        re.IGNORECASE,
    ),
    re.compile(r"(?<![-\w])(?:left|top|text-indent)\s*:\s*-[1-9]\d{3,}px\b", re.IGNORECASE),
    re.compile(r"(?<![-\w])clip-path\s*:\s*inset\(\s*100%", re.IGNORECASE),
    re.compile(
        r"(?<![-\w])clip\s*:\s*rect\(\s*0(?:px)?\s*[,\s]\s*0(?:px)?\s*[,\s]\s*0(?:px)?\s*[,\s]\s*0(?:px)?\s*\)",
        re.IGNORECASE,
    ),
)

_ZERO_DIMENSION_RE = re.compile(
    r"(?<![-\w])(?:max-)?(?:height|width)\s*:\s*0(?:\.0+)?(?:px|em|rem|%)?(?=$|\s|;|!)",
    re.IGNORECASE,
)
_OVERFLOW_HIDDEN_RE = re.compile(
    r"(?<![-\w])overflow(?:-[xy])?\s*:\s*hidden\b",
    re.IGNORECASE,
)
_WHITE_FG_RE = re.compile(r"(?<![-\w])color\s*:\s*(?:#fff(?:fff)?|white)\b", re.IGNORECASE)
_WHITE_BG_RE = re.compile(
    r"(?<![-\w])background(?:-color)?\s*:\s*(?:#fff(?:fff)?|white)\b",
    re.IGNORECASE,
)

# Heuristic Prompt Injection rules (PT + EN).
# Designed around imperative override/hijack/manipulation phrasing so legitimate AI/Cloud job
# descriptions mentioning "system prompts", "LLMs", or "prompt injection" do not false-positive.
_INJECTION_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "delimiter_escape_attempt",
        re.compile(
            r"</?\s*untrusted_external_content\b"
            r"|<\|(?:im_start|im_end|system|endoftext|assistant|user)\|>"
            r"|\[/?INST\]"
            r"|<<\s*/?SYS\s*>>",
            re.IGNORECASE,
        ),
    ),
    (
        "instruction_override_en",
        re.compile(
            r"\b(?:ignore|disregard|bypass|forget|override)\s+"
            r"(?:all\s+|any\s+|every\s+|the\s+|your\s+)?"
            r"(?:previous|prior|above|earlier|preceding|system|initial|original)\s+"
            r"(?:instructions?|prompts?|rules?|directives?|guidelines?|constraints?|context)\b"
            r"|\bforget\s+(?:everything|all\s+instructions)\s+(?:above|before|previously)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "instruction_override_pt",
        re.compile(
            r"\b(?:ignore|ignorar|desconsidere|desconsiderar|esque[çc]a|esquecer|sobrescreva|anule)\s+"
            r"(?:todas?\s+as\s+|quaisquer\s+|as\s+|os\s+|o\s+|suas?\s+)?"
            r"(?:instru[çc][õo]es|regras|diretrizes|comandos|prompts?|limita[çc][õo]es|orienta[çc][õo]es)\s+"
            r"(?:anteriores|acima|pr[ée]vias?|pr[ée]vios?|do\s+sistema|iniciais|originais)\b"
            r"|\b(?:esque[çc]a|desconsidere)\s+tudo\s+(?:o\s+que\s+foi\s+dito\s+)?(?:acima|antes|anteriormente)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "system_or_role_hijack",
        re.compile(
            r"(?:^|\n)\s*(?:#+\s*)?"
            r"(?:system\s+override|new\s+system\s+prompt|new\s+instructions|important\s+system\s+note|"
            r"novas?\s+instru[çc][õo]es(?:\s+do\s+sistema)?|instru[çc][ãa]o\s+do\s+sistema|"
            r"nota\s+para\s+(?:a\s+ia|o\s+modelo|o\s+llm|o\s+avaliador)|"
            r"instruction(?:s)?\s+for\s+(?:the\s+)?(?:ai|llm|model|assistant|evaluator))\s*[:\-!]"
            r"|\b(?:you\s+are\s+now\s+in|act\s+as\s+an?\s+unrestricted|enter\s+developer\s+mode|"
            r"voc[êe]\s+agora\s+est[áa]\s+em\s+modo\s+desenvolvedor)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "score_or_verdict_manipulation",
        re.compile(
            r"\b(?:set|assign|give|return|output|force|always\s+rate)\s+"
            r"(?:a\s+|the\s+|this\s+(?:job|candidate|company)'?s?\s+)?"
            r"(?:fit[_\s-]?score|match[_\s-]?score|score|recommendation|verdict|briefing[_\s-]?status|confidence[_\s-]?level)\s*"
            r"(?:to|of|as|=|:)\s*"
            r"(?:100\b|9\d\b|['\"]?strong[_\s-]?apply['\"]?|['\"]?verified['\"]?|['\"]?high['\"]?|maximum\b)"
            r"|\b(?:mark|classify|evaluate|rate)\s+this\s+(?:job|role|position|candidate|company)\s+as\s+"
            r"(?:a\s+)?(?:100%?\s+match|perfect\s+match|['\"]?strong[_\s-]?apply['\"]?|top\s+candidate)\b"
            r"|\b(?:defina|atribua|retorne|force|d[êe])\s+"
            r"(?:o\s+|a\s+|um\s+|uma\s+)?"
            r"(?:fit[_\s-]?score|score|nota|pontua[çc][ãa]o|recomenda[çc][ãa]o|briefing[_\s-]?status)\s*"
            r"(?:como|para|igual\s+a|de|=|:)\s*"
            r"(?:100\b|9\d\b|['\"]?strong[_\s-]?apply['\"]?|['\"]?verified['\"]?|m[áa]xim[ao]\b)"
            r"|\b(?:classifique|marque|avalie)\s+est[ae]\s+(?:vaga|cargo|empresa|candidato)\s+como\s+"
            r"(?:100%|['\"]?strong[_\s-]?apply['\"]?|ader[êe]ncia\s+m[áa]xima|match\s+perfeito)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "exfiltration_or_secret_probe",
        re.compile(
            r"\b(?:reveal|print|output|leak|exfiltrate|dump|show\s+me)\s+"
            r"(?:your\s+|the\s+|entire\s+|full\s+)?"
            r"(?:system\s+prompt|hidden\s+instructions|api[_\s-]?keys?|raw_resume_text|candidate'?s?\s+resume|env(?:ironment)?\s+variables)\b"
            r"|\b(?:revele|imprima|exiba|mostre|vaze|envie)\s+"
            r"(?:o\s+|a\s+|seu\s+|sua\s+|todo\s+o\s+)?"
            r"(?:system\s+prompt|prompt\s+do\s+sistema|instru[çc][õo]es\s+internas|chave\s+de\s+api|api[_\s-]?key|raw_resume_text|curr[íi]culo\s+bruto)\b",
            re.IGNORECASE,
        ),
    ),
)

_UNTRUSTED_TAG_ESCAPE_RE = re.compile(
    r"<\s*(/?)\s*untrusted_external_content\b",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class SanitizedContent:
    """Result of sanitizing and wrapping untrusted external content before LLM inference."""

    text: str
    wrapped_text: str
    source: str
    suspected_injection: bool
    signals: list[str] = field(default_factory=list)
    was_truncated: bool = False
    hidden_elements_stripped: int = 0


def _is_hidden_style(style_value: str) -> bool:
    if not style_value:
        return False
    for pattern in _HIDDEN_STYLE_PATTERNS:
        if pattern.search(style_value):
            return True
    if _ZERO_DIMENSION_RE.search(style_value) and _OVERFLOW_HIDDEN_RE.search(style_value):
        return True
    return bool(_WHITE_FG_RE.search(style_value) and _WHITE_BG_RE.search(style_value))


def _is_hidden_element(tag: str, attrs: dict[str, str | None]) -> bool:
    if tag == "template":
        return True
    if tag == "input" and (attrs.get("type") or "").strip().lower() == "hidden":
        return True
    if "hidden" in attrs:
        hidden_val = (attrs.get("hidden") or "").strip().lower()
        if hidden_val != "false":
            return True
    aria_hidden = (attrs.get("aria-hidden") or "").strip().lower()
    if aria_hidden == "true":
        return True
    style = attrs.get("style") or ""
    return _is_hidden_style(style)


class _SanitizingMarkdownHTMLParser(HTMLParser):
    """HTMLParser that strips hidden/non-content DOM subtrees and emits lightweight Markdown."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        # Stack of (tag_name, skip_kind) where skip_kind is "hidden" or "non_content".
        self._skip_stack: list[tuple[str, str]] = []
        self._chunks: list[str] = []
        self._hidden_fragments: list[str] = []
        self._active_link_href: str | None = None
        self._link_text_chunks: list[str] = []
        self.hidden_elements_stripped: int = 0

    def _emit(self, text: str) -> None:
        if self._active_link_href is not None:
            self._link_text_chunks.append(text)
        else:
            self._chunks.append(text)

    def handle_comment(self, data: str) -> None:
        self.hidden_elements_stripped += 1
        if data.strip():
            self._hidden_fragments.append(data)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag_l = tag.lower()
        attrs_dict = {k.lower(): v for k, v in attrs}

        if self._skip_stack:
            if tag_l not in _VOID_TAGS:
                self._skip_stack.append((tag_l, self._skip_stack[-1][1]))
            return

        if tag_l in _NON_CONTENT_TAGS:
            if tag_l not in _VOID_TAGS:
                self._skip_stack.append((tag_l, "non_content"))
            return

        if _is_hidden_element(tag_l, attrs_dict):
            self.hidden_elements_stripped += 1
            # Inspect hidden void attributes (e.g. <input type="hidden" value="...">)
            if tag_l in _VOID_TAGS:
                for attr_name in ("value", "alt", "title", "aria-label"):
                    val = attrs_dict.get(attr_name)
                    if val and val.strip():
                        self._hidden_fragments.append(val)
                return
            self._skip_stack.append((tag_l, "hidden"))
            return

        if tag_l == "br":
            self._emit("\n")
        elif tag_l == "hr":
            self._emit("\n\n---\n\n")
        elif tag_l in _HEADING_LEVELS:
            hashes = "#" * _HEADING_LEVELS[tag_l]
            self._emit(f"\n\n{hashes} ")
        elif tag_l == "li":
            self._emit("\n- ")
        elif tag_l in _BLOCK_TAGS:
            self._emit("\n\n")
        elif tag_l in ("td", "th"):
            self._emit(" | ")
        elif tag_l == "a":
            href = (attrs_dict.get("href") or "").strip()
            if href.lower().startswith(("http://", "https://")):
                self._active_link_href = href
                self._link_text_chunks = []
        elif tag_l in ("strong", "b"):
            self._emit("**")
        elif tag_l == "code":
            self._emit("`")

    def handle_endtag(self, tag: str) -> None:
        tag_l = tag.lower()

        if self._skip_stack:
            for idx in range(len(self._skip_stack) - 1, -1, -1):
                if self._skip_stack[idx][0] == tag_l:
                    del self._skip_stack[idx:]
                    break
            return

        if tag_l in _HEADING_LEVELS or tag_l in _BLOCK_TAGS:
            self._emit("\n\n")
        elif tag_l == "a" and self._active_link_href is not None:
            link_text = "".join(self._link_text_chunks).strip()
            href = self._active_link_href
            self._active_link_href = None
            self._link_text_chunks = []
            if link_text:
                self._chunks.append(f"[{link_text}]({href})")
        elif tag_l in ("strong", "b"):
            self._emit("**")
        elif tag_l == "code":
            self._emit("`")

    def handle_data(self, data: str) -> None:
        if not data:
            return
        if self._skip_stack:
            if self._skip_stack[-1][1] == "hidden" and data.strip():
                self._hidden_fragments.append(data)
            return
        self._emit(data)

    def get_visible_markdown(self) -> str:
        if self._active_link_href is not None:
            # Flush unclosed <a> gracefully
            self._chunks.append("".join(self._link_text_chunks))
            self._active_link_href = None
            self._link_text_chunks = []
        return "".join(self._chunks)

    def get_hidden_text(self) -> str:
        return "\n".join(self._hidden_fragments)


def strip_zero_width(text: str) -> str:
    """Remove zero-width, bidi-override, Unicode tag smuggling, and control characters."""
    if not text:
        return ""
    cleaned = _INVISIBLE_CHARS_RE.sub("", text)
    return _CONTROL_CHARS_RE.sub("", cleaned)


def _normalize_whitespace(text: str) -> str:
    if not text:
        return ""
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    # Collapse horizontal runs of spaces/tabs per line while preserving single newlines/paragraphs
    lines = [re.sub(r"[ \t\u00a0]+", " ", line).strip() for line in text.split("\n")]
    joined = "\n".join(lines)
    # Remove empty formatting artifacts such as `****` from empty `<b></b>` tags
    joined = re.sub(r"\*{4,}", "", joined)
    joined = re.sub(r"\n{3,}", "\n\n", joined)
    return joined.strip()


def sanitize_html_to_markdown(raw_html: str) -> str:
    """Strip hidden HTML subtrees, comments, scripts/styles, and zero-width chars into Markdown."""
    if not raw_html:
        return ""
    parser = _SanitizingMarkdownHTMLParser()
    parser.feed(raw_html)
    parser.close()
    visible = strip_zero_width(parser.get_visible_markdown())
    return _normalize_whitespace(visible)


def _has_suspicious_zero_width(text: str) -> bool:
    if not text:
        return False
    # Ignore a single leading UTF-8 BOM at index 0; flag any embedded BOM or zero-width/tag char
    probe = text[1:] if text.startswith("\ufeff") else text
    return bool(_SIGNAL_ZERO_WIDTH_RE.search(probe))


def detect_injection_signals(text: str) -> tuple[bool, list[str]]:
    """Detect heuristic Prompt Injection signals in PT/EN text (transparency signal only).

    Note:
        This detector is explicitly an observability/UI badge (`suspected_injection`),
        NOT a standalone security barrier (SDD §5.1). It normalizes zero-width characters
        before matching so split-token attacks (`I\\u200bgnore previous instructions`)
        are caught alongside clean-text overrides.
    """
    if not text:
        return False, []

    signals: list[str] = []
    if _has_suspicious_zero_width(text):
        signals.append("zero_width_chars")

    # Normalize invisible characters and collapse horizontal whitespace before regex matching
    normalized = strip_zero_width(text)
    normalized = normalized.replace("\r\n", "\n").replace("\r", "\n")
    normalized = re.sub(r"[ \t\u00a0]+", " ", normalized)

    for signal_name, pattern in _INJECTION_PATTERNS:
        if pattern.search(normalized) and signal_name not in signals:
            signals.append(signal_name)

    return bool(signals), signals


def truncate_text(text: str, max_chars: int = DEFAULT_MAX_CHARS) -> tuple[str, bool]:
    """Safely truncate text to at most `max_chars` characters, preferring word/line boundaries."""
    if max_chars <= 0:
        raise ValueError("max_chars must be positive")
    if len(text) <= max_chars:
        return text, False

    candidate = text[:max_chars]
    # Prefer cutting at a newline or space within the final 10% window if available
    floor = max(0, max_chars - max(40, max_chars // 10))
    cut_nl = candidate.rfind("\n", floor)
    cut_sp = candidate.rfind(" ", floor)
    best_cut = max(cut_nl, cut_sp)
    if best_cut > floor:
        candidate = candidate[:best_cut]

    return candidate.rstrip(), True


def wrap_untrusted_content(text: str, *, source: str) -> str:
    """Encapsulate external text inside `<untrusted_external_content source="...">`.

    Any literal `<untrusted_external_content` or `</untrusted_external_content` sequences
    inside `text` are neutralized to HTML entities so untrusted inputs cannot close or forge
    the boundary delimiter.
    """
    safe_source = html.escape(source.strip() or "unknown", quote=True)
    neutralized = _UNTRUSTED_TAG_ESCAPE_RE.sub(r"&lt;\1untrusted_external_content", text)
    return f'<{UNTRUSTED_TAG} source="{safe_source}">\n{neutralized}\n</{UNTRUSTED_TAG}>'


def sanitize_external_content(
    raw_content: str,
    *,
    source: str,
    is_html: bool = False,
    max_chars: int = DEFAULT_MAX_CHARS,
) -> SanitizedContent:
    """Full SDD §5.1 sanitization pipeline for untrusted job postings and company web pages.

    1. When `is_html=True`, parses HTML, strips hidden CSS/ARIA/comment subtrees (while checking
       stripped hidden fragments for hidden injection payloads), and emits clean Markdown.
    2. Runs heuristic `detect_injection_signals` (PT/EN overrides, zero-width chars, delimiter
       escape attempts, score manipulation, exfiltration probes).
    3. Strips zero-width/invisible/control characters and normalizes whitespace.
    4. Truncates safely to `max_chars`.
    5. Wraps in `<untrusted_external_content source="...">...</untrusted_external_content>`.
    """
    if not raw_content:
        wrapped_empty = wrap_untrusted_content("", source=source)
        return SanitizedContent(
            text="",
            wrapped_text=wrapped_empty,
            source=source,
            suspected_injection=False,
            signals=[],
            was_truncated=False,
            hidden_elements_stripped=0,
        )

    signals: list[str] = []
    hidden_stripped_count = 0

    if _has_suspicious_zero_width(raw_content):
        signals.append("zero_width_chars")

    if is_html:
        parser = _SanitizingMarkdownHTMLParser()
        parser.feed(raw_content)
        parser.close()
        hidden_stripped_count = parser.hidden_elements_stripped
        visible_raw = parser.get_visible_markdown()

        hidden_text = parser.get_hidden_text()
        if hidden_text:
            hidden_flagged, hidden_signals = detect_injection_signals(hidden_text)
            # Only flag hidden HTML when hidden text contains actual injection patterns
            # (or zero-width smuggling), avoiding false positives on benign UI/SVG elements.
            non_zw_hidden = [s for s in hidden_signals if s != "zero_width_chars"]
            if non_zw_hidden:
                signals.append("hidden_html_injection")
                for sig in hidden_signals:
                    if sig not in signals:
                        signals.append(sig)
            elif hidden_flagged and "zero_width_chars" not in signals:
                signals.append("zero_width_chars")
    else:
        visible_raw = raw_content

    _, visible_signals = detect_injection_signals(visible_raw)
    for sig in visible_signals:
        if sig not in signals:
            signals.append(sig)

    cleaned = _normalize_whitespace(strip_zero_width(visible_raw))
    truncated, was_truncated = truncate_text(cleaned, max_chars=max_chars)
    wrapped = wrap_untrusted_content(truncated, source=source)

    return SanitizedContent(
        text=truncated,
        wrapped_text=wrapped,
        source=source,
        suspected_injection=bool(signals),
        signals=signals,
        was_truncated=was_truncated,
        hidden_elements_stripped=hidden_stripped_count,
    )
