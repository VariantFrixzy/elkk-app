"""Snapping in the preview follows OBS."""
from elkapp.ui.preview import snap_offset

CANVAS = (1920, 1080)


def test_screen_edges():
    assert snap_offset((6, 500, 406, 700), CANVAS, [], 10) == (-6, 0)
    assert snap_offset((1515, 875, 1915, 1075), CANVAS, [], 10) == (5, 5)


def test_centre_is_left_alone():
    assert snap_offset((757, 437, 1157, 637), CANVAS, [], 10) == (0, 0)


def test_other_sources_edge_to_edge_only_when_beside():
    other = (500, 300, 900, 600)
    assert snap_offset((906, 350, 1106, 450), CANVAS, [other], 10) == (-6, 0)
    assert snap_offset((906, 800, 1106, 900), CANVAS, [other], 10) == (0, 0)      # nowhere near it vertically
    assert snap_offset((502, 350, 700, 450), CANVAS, [other], 10) == (0, 0)       # same-side edges do not snap in OBS


def test_screen_wins_over_a_source():
    assert snap_offset((4, 350, 204, 450), CANVAS, [(207, 300, 500, 600)], 10)[0] == -4
