"""Station codes renamed by Indian Railways. stations.json and RailRadar use the current codes; a ticket or a user
may still write the old one."""

from __future__ import annotations

import re

# old code -> current code (stations renamed; the data pipeline's stations.json has only the current codes)
RENAMED = {
    "ALD": "PRYJ",  # Allahabad Junction -> Prayagraj Junction
    "MGS": "DDU",  # Mughal Sarai -> Pt. Deen Dayal Upadhyaya Junction
    "HBJ": "RKMP",  # Habibganj -> Rani Kamlapati
    "JHS": "VGLJ",  # Jhansi -> Virangana Lakshmibai Jhansi
}
_CODE_RE = re.compile(r"\b(" + "|".join(RENAMED) + r")\b")


def current_code(code: str) -> str:
    return RENAMED.get(code.upper(), code.upper())


def rename_in_text(text: str) -> str:
    """Old codes written in capitals become current ones (a word like "ald" in lower case is left alone)."""
    return _CODE_RE.sub(lambda m: RENAMED[m.group(1)], text)
