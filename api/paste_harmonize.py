"""Match a masked edit to the source lighting while keeping the edit's gradients."""

import logging

import numpy as np


log = logging.getLogger("comfyart.wavespeed")

# Bound both the crop arrays and the sparse solve. Large or edge-touching selections use the regular paste.
MAX_CROP_PIXELS = 512 * 512
MAX_SELECTED_PIXELS = 50_000


def match_surroundings(source: np.ndarray, edit: np.ndarray, selected: np.ndarray) -> tuple[np.ndarray, str]:
    if selected.size > MAX_CROP_PIXELS:
        return edit, "crop_too_large"
    if source.shape != edit.shape or not selected.any():
        return edit, "invalid_selection"
    if selected[0].any() or selected[-1].any() or selected[:, 0].any() or selected[:, -1].any():
        return edit, "touches_crop_edge"
    if np.count_nonzero(selected) > MAX_SELECTED_PIXELS:
        return edit, "selection_too_large"
    try:
        from scipy.sparse import coo_matrix
        from scipy.sparse.linalg import splu
    except ImportError:
        log.debug("Masked paste harmonization requires SciPy", exc_info=True)
        return edit, "scipy_unavailable"

    rows, cols = selected.nonzero()
    indices = np.arange(rows.size)
    index_map = np.full(selected.shape, -1, dtype=np.int32)
    index_map[rows, cols] = indices
    matrix_rows = [indices]
    matrix_cols = [indices]
    matrix_values = [np.full(rows.size, 4.0)]
    boundary_offset = source.astype(np.float64) - edit
    rhs = np.zeros((rows.size, 3))
    for dy, dx in ((-1, 0), (1, 0), (0, -1), (0, 1)):
        neighbors = index_map[rows + dy, cols + dx]
        interior = neighbors >= 0
        matrix_rows.append(indices[interior])
        matrix_cols.append(neighbors[interior])
        matrix_values.append(np.full(interior.sum(), -1.0))
        boundary = ~interior
        rhs[boundary] += boundary_offset[rows[boundary] + dy, cols[boundary] + dx]

    # Extend the source-to-edit boundary color offsets inward with a discrete harmonic solve.
    system = coo_matrix((np.concatenate(matrix_values), (np.concatenate(matrix_rows), np.concatenate(matrix_cols))),
                        shape=(rows.size, rows.size)).tocsc()
    try:
        correction = splu(system).solve(rhs)
    except RuntimeError:
        log.exception("Masked paste harmonization solver failed; using regular paste")
        return edit, "solver_failed"
    if not np.isfinite(correction).all():
        log.warning("Masked paste harmonization produced non-finite colors; using regular paste")
        return edit, "solver_failed"
    matched = edit.copy()
    matched[rows, cols] = np.clip(np.rint(edit[rows, cols] + correction), 0, 255).astype(np.uint8)
    return matched, "applied"
