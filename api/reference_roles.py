"""Keep reference roles attached to resolved image IDs across staged requests."""


def remember_references(lock: dict, args: dict) -> None:
    lock["refs"] = list(args.get("refs") or [])
    modes = args.get("ref_modes", [])
    # Structure controls can switch the provider route. Require them explicitly on each call.
    if isinstance(modes, list):
        lock["roles"] = tuple(
            (ref, mode) for ref, mode in zip(lock["refs"], modes)
            if isinstance(ref, str) and mode in ("style", "composition")
        )


def restore_references(args: dict, lock: dict, *, append: bool) -> None:
    """Restore the locked order. A supplied role overrides the original for this call only."""
    supplied = args.get("refs") or []
    refs = list(lock["refs"] or [])
    if append:
        for ref in supplied:
            if str(ref) not in refs:
                refs.append(str(ref))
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
    roles.update(zip(supplied, modes))
    # Keep surplus values outside the matched slots for browser validation.
    args["ref_modes"] = [roles.get(ref, "content") for ref in refs] + modes[len(supplied):]
