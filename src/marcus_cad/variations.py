from __future__ import annotations

from copy import deepcopy
from typing import Any


class VariationError(ValueError):
    pass


EXACT_RELATIONAL_MODIFIERS = {"ON", "HO", "DON"}
EXACT_RELATIONAL_VARIATIONS = {"HAY", "HAZE", "HOAX"}


def _index(players: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    return {str(player["label"]): player for player in players}


def swap_horizontal_positions(
    players: list[dict[str, Any]], first: str, second: str
) -> list[dict[str, Any]]:
    result = deepcopy(players)
    indexed = _index(result)
    if first not in indexed or second not in indexed:
        raise VariationError(f"Required players are missing: {first}, {second}")

    # Only horizontal coordinates are exchanged; every other field belongs
    # to the named player, including LOS eligibility and depth.
    geometry_fields = ("svg_x", "x")
    a = indexed[first]
    b = indexed[second]
    for field in geometry_fields:
        if field in a or field in b:
            a_value = a.get(field)
            b_value = b.get(field)
            a[field] = b_value
            b[field] = a_value
    return result


def apply_modifier(
    players: list[dict[str, Any]], modifier: str
) -> list[dict[str, Any]]:
    """Change LOS status only, leaving all coordinates untouched."""
    name = modifier.upper().strip()
    result = deepcopy(players)
    indexed = _index(result)

    if name == "ON":
        if "Y" not in indexed:
            raise VariationError("ON requires Y")
        indexed["Y"]["los_status"] = "ON"
        return result

    if name == "HO":
        if "H" not in indexed:
            raise VariationError("HO requires H")
        indexed["H"]["los_status"] = "ON"
        return result

    if name == "DON":
        missing = [label for label in ("Y", "H") if label not in indexed]
        if missing:
            raise VariationError(f"DON requires: {', '.join(missing)}")
        indexed["Y"]["los_status"] = "ON"
        indexed["H"]["los_status"] = "ON"
        return result

    raise VariationError(f"{name} is not a formation modifier")


def apply_variation(
    players: list[dict[str, Any]], variation: str
) -> list[dict[str, Any]]:
    """Apply only source-supported positional variations."""
    name = variation.upper().strip()
    if name == "HAY":
        return swap_horizontal_positions(players, "H", "Y")

    if name == "HAZE":
        return swap_horizontal_positions(players, "H", "Z")

    if name == "HOAX":
        return swap_horizontal_positions(players, "H", "X")

    raise VariationError(
        f"{name} requires approved exact geometry before executable application"
    )
