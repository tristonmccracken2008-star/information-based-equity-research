"""HTML -> text and sentence splitting tuned for SEC filings."""
from __future__ import annotations

import html as _html
import re

_SCRIPT = re.compile(r"(?is)<(script|style|ix:header)[^>]*>.*?</\1>")
_HIDDEN = re.compile(r'(?is)<div[^>]*display:\s*none[^>]*>.*?</div>')
_BLOCK = re.compile(r"(?i)<br\s*/?>|</p>|</div>|</tr>|</h\d>|</li>|</td>|</title>")
_TAG = re.compile(r"(?s)<[^>]+>")
_SPACES = re.compile(r"[ \t\r\f\v]+")
_BLANKS = re.compile(r"\n\s*\n+")


def html_to_text(s: str) -> str:
    s = _SCRIPT.sub(" ", s)
    s = _HIDDEN.sub(" ", s)
    s = _BLOCK.sub("\n", s)
    s = _TAG.sub(" ", s)
    s = _html.unescape(s).replace("\xa0", " ").replace("\u200b", "")
    s = _SPACES.sub(" ", s)
    s = _BLANKS.sub("\n", s)
    return s.strip()


_ABBREV = ["Inc", "Co", "Corp", "Ltd", "No", "Nos", "Mr", "Ms", "Mrs", "Dr", "St", "N.A", "U.S", "L.L.C", "L.P",
           "a.m", "p.m", "e.g", "i.e", "etc", "vs", "approx", "Jan", "Feb", "Mar", "Apr", "Jun", "Jul", "Aug",
           "Sep", "Sept", "Oct", "Nov", "Dec", "Sec", "Rule", "Exh", "Ex", "Pub", "Corp", "Bros", "Jr", "Sr"]
_ABBR_RE = re.compile(r"\b(" + "|".join(re.escape(a) for a in _ABBREV) + r")\.\s", re.I)
_SPLIT = re.compile(r"(?<=[.!?;])\s+(?=[\"“(]?[A-Z0-9(])")


def split_sentences(text: str, min_len: int = 25, max_len: int = 1200) -> list[str]:
    out: list[str] = []
    for para in text.split("\n"):
        para = para.strip()
        if not para:
            continue
        protected = _ABBR_RE.sub(lambda m: m.group(1) + "<DOT> ", para)
        for s in _SPLIT.split(protected):
            s = s.replace("<DOT>", ".").strip()
            if len(s) < min_len:
                continue
            while len(s) > max_len:
                cut = s.rfind(", ", 0, max_len)
                cut = cut if cut > max_len // 2 else max_len
                out.append(s[:cut + 1].strip())
                s = s[cut + 1:].strip()
            if len(s) >= min_len:
                out.append(s)
    return out


_ITEM = re.compile(r"\bItem\s+(\d\.\d{2})\b", re.I)


def find_8k_items(text: str) -> list[str]:
    return sorted(set(_ITEM.findall(text[:60000])))
