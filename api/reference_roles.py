"""Keep reference roles attached to resolved image IDs across staged requests."""


def incompatible_guides(args: dict) -> dict | None:
    """Structure control accepts maps only. Image edits cannot apply those maps."""
    from . import refprep

    refs, modes = args.get("refs"), args.get("ref_modes")
    if not isinstance(refs, list) or not isinstance(modes, list):
        return None
    guides = sum(isinstance(m, str) and (m in refprep.EXTRACTED or m in refprep.FILTERED or m in refprep.CLOUD_MAP)
                 for m in modes[:len(refs)])
    if guides and (args.get("base") or guides != len(refs)):
        return {"status": "error", "kind": "invalidReference", "submitted": False,
                "generation_succeeded": False,
                "error": "Structure guides require a structure mode for every reference and no base image. "
                         "To retain the product or style images, use ordinary reference modes only. "
                         "Do not drop required references."}
    return None


def _slots(refs):
    """Match each occurrence of an ID independently, even after a reorder."""
    counts = {}
    for ref in refs:
        key = str(ref)
        counts[key] = counts.get(key, 0) + 1
        yield key, counts[key]


def remember_references(lock: dict, args: dict) -> None:
    lock["refs"] = list(args.get("refs") or [])
    modes = args.get("ref_modes", [])
    # Structure controls can switch the provider route. Require them explicitly on each call.
    if isinstance(modes, list):
        lock["roles"] = tuple(
            (slot, mode) for slot, ref, mode in zip(_slots(lock["refs"]), lock["refs"], modes)
            if isinstance(ref, str) and mode in ("style", "composition")
        )


def restore_references(args: dict, lock: dict, *, append: bool) -> None:
    """Restore the locked order. A supplied role overrides the original for this call only."""
    supplied = args.get("refs") or []
    refs = list(lock["refs"] or [])
    if append:
        locked = set(_slots(refs))
        refs.extend(ref for ref, n in _slots(supplied) if (ref, n) not in locked)
    if not refs:
        args.pop("refs", None)
        args.pop("ref_modes", None)
        return
    args["refs"] = refs
    modes = args.get("ref_modes", [])
    if not isinstance(modes, list) or not all(isinstance(ref, str) for ref in supplied):
        return
    roles = dict(lock.get("roles", ()))
    if not roles and (not modes or refs == supplied):
        return
    roles.update(zip(_slots(supplied), modes))
    # Keep surplus values outside the matched slots for browser validation.
    args["ref_modes"] = [roles.get(slot, "content") for slot in _slots(refs)] + modes[len(supplied):]
