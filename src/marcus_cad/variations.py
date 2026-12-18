from __future__ import annotations

from copy import deepcopy
from typing import Any


class VariationError(ValueError):
    pass


EXACT_RELATIONAL_MODIFIERS = {"ON", "HO", "DON"}
EXACT_RELATIONAL_VARIATIONS = {"HAY", "HAZE", "HOAX", "HIDE"}
EXECUTABLE_OPERATIONS = {"SWAP_HORIZONTAL_POSITIONS", "ALIGN_OFF_BALL_TO_TACKLE"}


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



def align_off_ball_to_tackle(
    players: list[dict[str, Any]], execution: dict[str, Any],
    *, x_units_per_yard: float, y_units_per_yard: float,
) -> list[dict[str, Any]]:
    """Resolve a stored tackle-relative rule without changing LOS status."""
    result = deepcopy(players)
    indexed = _index(result)
    name = execution["player"]
    if not all(n in indexed for n in (name, "C", "LT", "RT")):
        raise VariationError(f"{name} tackle alignment requires Center and both tackles")
    player, center = indexed[name], indexed["C"]
    if player["x"] == center["x"]:
        raise VariationError(f"{name} has no defined formation side")
    side = 1 if player["x"] > center["x"] else -1
    tackles = [indexed[n] for n in ("LT", "RT")
               if side * (indexed[n]["x"] - center["x"]) > 0]
    if len(tackles) != 1:
        raise VariationError("Tackle alignment requires exactly one same-side tackle")
    tackle = tackles[0]
    if execution["requires_off_los"] and (
        player.get("los_status") not in (None, "OFF", "OFF_LOS")
        or player["y"] <= tackle["y"]
    ):
        raise VariationError("HIDE requires H off the LOS; cannot apply an on-LOS modifier")
    player["x"] = tackle["x"] + side * execution["outside_yards"] * x_units_per_yard
    player["y"] = tackle["y"] + execution["behind_yards"] * y_units_per_yard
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
