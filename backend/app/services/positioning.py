import math
from typing import TypedDict


class PageSize(TypedDict):
    page: int
    width: float
    height: float
    rotation: int


class SourceBox(TypedDict):
    l: float
    t: float
    r: float
    b: float
    coord_origin: str


class HighlightBox(TypedDict):
    page: int
    x: float
    y: float
    w: float
    h: float
    l: float
    t: float
    r: float
    b: float
    coord_origin: str
    source_boxes: list[SourceBox]


def _value(value: object, key: str) -> object | None:
    if isinstance(value, dict):
        return value.get(key)
    return getattr(value, key, None)


def _origin_name(value: object | None) -> str:
    origin = getattr(value, "value", value)
    return str(origin or "").upper()


def normalize_bbox(bbox: object, page_size: PageSize) -> HighlightBox | None:
    width = page_size["width"]
    height = page_size["height"]
    if not math.isfinite(width) or not math.isfinite(height) or width <= 0 or height <= 0:
        return None

    try:
        left, top, right, bottom = (
            float(_value(bbox, key)) for key in ("l", "t", "r", "b")
        )
    except (TypeError, ValueError):
        return None
    if not all(math.isfinite(value) for value in (left, top, right, bottom)):
        return None

    origin = _origin_name(_value(bbox, "coord_origin"))
    if origin == "BOTTOMLEFT":
        y1 = height - max(top, bottom)
        y2 = height - min(top, bottom)
    elif origin == "TOPLEFT":
        y1, y2 = min(top, bottom), max(top, bottom)
    else:
        return None

    x1, x2 = min(left, right), max(left, right)
    x1, x2 = max(0.0, x1), min(width, x2)
    y1, y2 = max(0.0, y1), min(height, y2)
    if x2 <= x1 or y2 <= y1:
        return None

    x, y = x1 / width, y1 / height
    w, h = (x2 - x1) / width, (y2 - y1) / height
    rotation = page_size["rotation"] % 360
    if rotation == 90:
        x, y, w, h = 1.0 - y - h, x, h, w
    elif rotation == 180:
        x, y = 1.0 - x - w, 1.0 - y - h
    elif rotation == 270:
        x, y, w, h = y, 1.0 - x - w, h, w
    elif rotation != 0:
        return None

    source_box: SourceBox = {
        "l": left,
        "t": top,
        "r": right,
        "b": bottom,
        "coord_origin": origin,
    }
    return {
        "page": page_size["page"],
        "x": _clamp(x),
        "y": _clamp(y),
        "w": _clamp(w),
        "h": _clamp(h),
        "l": left,
        "t": top,
        "r": right,
        "b": bottom,
        "coord_origin": origin,
        "source_boxes": [source_box],
    }


def merge_adjacent_highlights(
    highlights: list[HighlightBox], vertical_gap: float = 0.004
) -> list[HighlightBox]:
    merged = [dict(box, source_boxes=list(box["source_boxes"])) for box in highlights]
    changed = True
    while changed:
        changed = False
        merged.sort(key=lambda box: (box["page"], box["y"], box["x"]))
        result: list[HighlightBox] = []
        while merged:
            current = merged.pop(0)
            match_index = next(
                (
                    index
                    for index, other in enumerate(merged)
                    if _can_merge(current, other, vertical_gap)
                ),
                None,
            )
            if match_index is None:
                result.append(current)
                continue
            current = _merge_pair(current, merged.pop(match_index))
            merged.append(current)
            changed = True
        merged = result
    return merged


def _can_merge(first: HighlightBox, second: HighlightBox, vertical_gap: float) -> bool:
    if first["page"] != second["page"] or first["coord_origin"] != second["coord_origin"]:
        return False
    horizontal_overlap = min(first["x"] + first["w"], second["x"] + second["w"]) - max(
        first["x"], second["x"]
    )
    if horizontal_overlap <= 0:
        return False
    gap = max(
        0.0,
        max(first["y"], second["y"])
        - min(first["y"] + first["h"], second["y"] + second["h"]),
    )
    return gap <= vertical_gap


def _merge_pair(first: HighlightBox, second: HighlightBox) -> HighlightBox:
    x1 = min(first["x"], second["x"])
    y1 = min(first["y"], second["y"])
    x2 = max(first["x"] + first["w"], second["x"] + second["w"])
    y2 = max(first["y"] + first["h"], second["y"] + second["h"])
    origin = first["coord_origin"]
    if origin == "BOTTOMLEFT":
        raw_top = max(first["t"], second["t"])
        raw_bottom = min(first["b"], second["b"])
    else:
        raw_top = min(first["t"], second["t"])
        raw_bottom = max(first["b"], second["b"])
    return {
        "page": first["page"],
        "x": x1,
        "y": y1,
        "w": x2 - x1,
        "h": y2 - y1,
        "l": min(first["l"], second["l"]),
        "t": raw_top,
        "r": max(first["r"], second["r"]),
        "b": raw_bottom,
        "coord_origin": origin,
        "source_boxes": first["source_boxes"] + second["source_boxes"],
    }


def _clamp(value: float) -> float:
    return min(1.0, max(0.0, value))
