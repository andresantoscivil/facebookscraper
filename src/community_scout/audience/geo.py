from __future__ import annotations

import re

US_STATES = {
    "AL": "Alabama",
    "AK": "Alaska",
    "AZ": "Arizona",
    "AR": "Arkansas",
    "CA": "California",
    "CO": "Colorado",
    "CT": "Connecticut",
    "DE": "Delaware",
    "FL": "Florida",
    "GA": "Georgia",
    "HI": "Hawaii",
    "ID": "Idaho",
    "IL": "Illinois",
    "IN": "Indiana",
    "IA": "Iowa",
    "KS": "Kansas",
    "KY": "Kentucky",
    "LA": "Louisiana",
    "ME": "Maine",
    "MD": "Maryland",
    "MA": "Massachusetts",
    "MI": "Michigan",
    "MN": "Minnesota",
    "MS": "Mississippi",
    "MO": "Missouri",
    "MT": "Montana",
    "NE": "Nebraska",
    "NV": "Nevada",
    "NH": "New Hampshire",
    "NJ": "New Jersey",
    "NM": "New Mexico",
    "NY": "New York",
    "NC": "North Carolina",
    "ND": "North Dakota",
    "OH": "Ohio",
    "OK": "Oklahoma",
    "OR": "Oregon",
    "PA": "Pennsylvania",
    "RI": "Rhode Island",
    "SC": "South Carolina",
    "SD": "South Dakota",
    "TN": "Tennessee",
    "TX": "Texas",
    "UT": "Utah",
    "VT": "Vermont",
    "VA": "Virginia",
    "WA": "Washington",
    "WV": "West Virginia",
    "WI": "Wisconsin",
    "WY": "Wyoming",
}

# Names that collide with common words or other countries' places are only trusted in a
# "City, ST" form or with a US qualifier.
_AMBIGUOUS = {"georgia", "washington", "indiana", "maine"}

_STATE_NAME = re.compile(
    r"\b(" + "|".join(re.escape(n.lower()) for n in US_STATES.values()) + r")\b"
)
_CITY_STATE = re.compile(r",\s*(" + "|".join(US_STATES) + r")\b")


def us_state_mentions(text: str, raw_text: str | None = None) -> list[str]:
    """Return US states mentioned in `text` (lowercase) or as ', ST' in `raw_text`."""
    found = {m.group(1) for m in _STATE_NAME.finditer(text) if m.group(1) not in _AMBIGUOUS}
    if raw_text:
        found.update(US_STATES[m.group(1)].lower() for m in _CITY_STATE.finditer(raw_text))
    return sorted(found)


def contains_term(text: str, term: str) -> bool:
    """Whole-word, case-insensitive match of `term` (which may contain spaces) in `text`."""
    pattern = r"(?<![a-z0-9])" + re.escape(term.lower()) + r"(?![a-z0-9])"
    return re.search(pattern, text) is not None
