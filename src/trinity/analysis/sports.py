"""Group provider activity types into the sports a triathlete plans in.

The activity store keeps the provider's own type in lower case ("virtualride",
"openwaterswim"), because race detection and power corrections match on it. Any
total per sport has to group those types first: counting only "bike" leaves a
winter of trainer rides out of bike fitness.
"""

from __future__ import annotations

_FAMILIES = {
    "swim": {"swim", "openwaterswim"},
    "bike": {"bike", "ride", "virtualride", "ebikeride", "gravelride", "mountainbikeride"},
    "run": {"run", "virtualrun", "trailrun", "treadmill"},
    "strength": {"weighttraining", "workout", "yoga"},
}
_BY_TYPE = {t: family for family, types in _FAMILIES.items() for t in types}


def sport_family(sport: object) -> str:
    """"swim", "bike", "run", "strength" or "other" for a stored or provider type."""
    return _BY_TYPE.get(str(sport or "").lower(), "other")
