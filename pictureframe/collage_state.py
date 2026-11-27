"""Collage slot selection, independent of rendering and image loading."""

NO_COLLAGE         = { 'count': -1, 'scale': 1,   'numImages': 1 }
FOUR_COLLAGE       = { 'count': 3,  'scale': 0.5, 'numImages': 4 }
FIVE_COLLAGE       = { 'count': 4,  'scale': 0.4, 'numImages': 5 }


def advance_slot(state, forced, allowed, is_anniversary, randbelow, log):
    """Advance one slot; caller owns synchronization and rollback."""
    if state['count'] >= 0:
        state['count'] -= 1
    elif forced or (allowed and (is_anniversary() or randbelow(10) < 3)):
        state = (FOUR_COLLAGE if randbelow(10) < 5 else FIVE_COLLAGE).copy()
        log("Collage selected: %s images (%s)", state['numImages'],
            "manual" if forced else "automatic")
        forced = False
    return state, forced
