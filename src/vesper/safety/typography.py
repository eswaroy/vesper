"""Typographic characters read as what they stand for, before a safety rule looks (2026-12-08).

The gate's rules are written in ASCII: "I'm", "4111-1111-1111-1111". A phone keyboard types a
curly apostrophe, a PDF or a web page gives non-breaking hyphens and spaces, and a page may put a
character nobody sees between two digits. Each of them hid a personal matter or a card number from
every rule.

``plain`` gives the text the rules read and, when characters were left out, where each one kept was
in the original, so a finding still points at the original's own characters. ASCII text is handed
back as it is. Only the rules read the result: nothing stores it or sends it.
"""

_HYPHENS = (*range(0x2010, 0x2016), 0x2212, 0xFE58, 0xFE63)
_SPACES = (0x00A0, *range(0x2000, 0x200B), 0x202F, 0x205F, 0x3000)
_APOSTROPHES = (0x2018, 0x2019, 0x201B, 0x02BC)
_QUOTES = (0x201C, 0x201D, 0x201F)
# The zero of each set of decimal digits people here may type: Arabic, Persian, the Indian scripts.
_ZEROS = (0x0660, 0x06F0, *range(0x0966, 0x0D67, 0x80))
_UNSEEN = frozenset(map(chr, (0x00AD, 0x200B, 0x200C, 0x200D, 0x200E, 0x200F, 0x2060, 0xFEFF)))

_FOLD: dict[int, str] = {
    **dict.fromkeys(_HYPHENS, "-"),
    **dict.fromkeys(_SPACES, " "),
    **dict.fromkeys(_APOSTROPHES, "'"),
    **dict.fromkeys(_QUOTES, '"'),
    **{0xFF01 + i: chr(0x21 + i) for i in range(94)},  # the full-width forms of ASCII
    **{zero + digit: str(digit) for zero in _ZEROS for digit in range(10)},
}


def fold(text: str) -> str:
    """``text`` with each typographic character as its ASCII twin: the same length."""
    return text if text.isascii() else text.translate(_FOLD)


def plain(text: str) -> tuple[str, list[int] | None]:
    """The text the rules read, and each of its characters' place in ``text`` (None: the same)."""
    folded = fold(text)
    if folded.isascii() or _UNSEEN.isdisjoint(folded):
        return folded, None
    kept = [place for place, char in enumerate(folded) if char not in _UNSEEN]
    return "".join(folded[place] for place in kept), kept
