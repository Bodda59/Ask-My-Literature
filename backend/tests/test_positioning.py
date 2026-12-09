from types import SimpleNamespace

from app.services.positioning import (
    PageSize,
    merge_adjacent_highlights,
    normalize_bbox,
)


PAGE: PageSize = {"page": 4, "width": 100.0, "height": 200.0, "rotation": 0}


def test_normalize_bbox_converts_bottom_left_origin_to_top_left_fractions():
    bbox = SimpleNamespace(l=10, t=160, r=50, b=100, coord_origin="BOTTOMLEFT")

    highlight = normalize_bbox(bbox, PAGE)

    assert highlight is not None
    assert (highlight["x"], highlight["y"], highlight["w"], highlight["h"]) == (
        0.1,
        0.2,
        0.4,
        0.3,
    )
    assert highlight["source_boxes"] == [
        {"l": 10, "t": 160, "r": 50, "b": 100, "coord_origin": "BOTTOMLEFT"}
    ]


def test_normalize_bbox_keeps_top_left_origin_and_handles_page_rotation():
    bbox = SimpleNamespace(l=10, t=40, r=50, b=100, coord_origin="TOPLEFT")
    page: PageSize = {**PAGE, "rotation": 90}

    highlight = normalize_bbox(bbox, page)

    assert highlight is not None
    assert (highlight["x"], highlight["y"], highlight["w"], highlight["h"]) == (
        0.5,
        0.1,
        0.3,
        0.4,
    )


def test_merge_adjacent_highlights_preserves_page_and_source_boxes():
    first = normalize_bbox(
        SimpleNamespace(l=10, t=160, r=50, b=140, coord_origin="BOTTOMLEFT"),
        PAGE,
    )
    adjacent = normalize_bbox(
        SimpleNamespace(l=12, t=140, r=48, b=120, coord_origin="BOTTOMLEFT"),
        PAGE,
    )
    other_column = normalize_bbox(
        SimpleNamespace(l=60, t=140, r=90, b=120, coord_origin="BOTTOMLEFT"),
        PAGE,
    )
    next_page = normalize_bbox(
        SimpleNamespace(l=10, t=160, r=50, b=140, coord_origin="BOTTOMLEFT"),
        {**PAGE, "page": 5},
    )
    assert first and adjacent and other_column and next_page

    merged = merge_adjacent_highlights([first, adjacent, other_column, next_page])

    assert len(merged) == 3
    combined = next(box for box in merged if len(box["source_boxes"]) == 2)
    assert combined["page"] == 4
    assert combined["source_boxes"][0]["l"] == 10
    assert combined["source_boxes"][1]["l"] == 12
