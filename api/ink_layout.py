"""Position rasterized type using its visible, half-open pixel bounds."""


def align_left_ink(bounds: tuple[int, int, int, int], column: tuple[int, int], em: int) -> int:
    """Horizontal correction for a left-anchored run, in whole pixels.

    Keep normal side bearings for optical alignment. A large initial space
    (common with full-width opening punctuation) reads as an indent. Remove
    it, or any overhang, only when the visible run fits the column.
    """
    left, _, right, _ = bounds
    start, end = column
    if right - left > end - start:
        return 0
    bearing = left - start
    if bearing < 0 or bearing > em / 8 or right > end:
        return -bearing
    return 0
