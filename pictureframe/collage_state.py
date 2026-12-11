"""Collage slot selection, independent of rendering and image loading."""

NO_COLLAGE         = { 'count': -1, 'scale': 1,   'numImages': 1 }
TWO_PHOTO_SPLIT    = 'two-photo split'
TWO_COLLAGE        = { 'count': 1,  'scale': 0.5, 'numImages': 2 }
THREE_PHOTO_LAYOUT = 'three-photo layout'
THREE_COLLAGE      = { 'count': 2,  'scale': 0.5, 'numImages': 3 }
FOUR_PHOTO_LAYOUT  = 'four-photo layout'
FOUR_COLLAGE       = { 'count': 3,  'scale': 0.5, 'numImages': 4 }
FIVE_PHOTO_LAYOUT  = 'five-photo layout'
FIVE_COLLAGE       = { 'count': 4,  'scale': 0.4, 'numImages': 5 }

SIX_PHOTO_GRID     = 'six-photo grid'
SIX_COLLAGE        = { 'count': 5,  'scale': 1/3, 'numImages': 6 }
NINE_PHOTO_GRID    = 'nine-photo grid'
NINE_COLLAGE       = { 'count': 8,  'scale': 1/3, 'numImages': 9 }


MANUAL_LAYOUTS = {
    TWO_PHOTO_SPLIT: TWO_COLLAGE,
    THREE_PHOTO_LAYOUT: THREE_COLLAGE,
    FOUR_PHOTO_LAYOUT: FOUR_COLLAGE,
    FIVE_PHOTO_LAYOUT: FIVE_COLLAGE,
    SIX_PHOTO_GRID: SIX_COLLAGE,
    NINE_PHOTO_GRID: NINE_COLLAGE,
}
# Keep random and automatic selection unchanged until larger layouts are verified on hardware.
RANDOM_COLLAGE_LAYOUTS = (TWO_COLLAGE, THREE_COLLAGE, FOUR_COLLAGE, FIVE_COLLAGE)
AUTOMATIC_LAYOUTS = (NO_COLLAGE, NO_COLLAGE, TWO_COLLAGE, THREE_COLLAGE, FOUR_COLLAGE, FIVE_COLLAGE)


def advance_slot(state, forced, allowed, randbelow, log):
    """Advance one slot; caller owns synchronization and rollback."""
    if state['count'] > 0 or (state['count'] == 0 and not allowed):
        state['count'] -= 1
    elif forced or allowed:
        if forced in MANUAL_LAYOUTS:
            state = MANUAL_LAYOUTS[forced].copy()
        elif not forced:
            state = AUTOMATIC_LAYOUTS[randbelow(len(AUTOMATIC_LAYOUTS))].copy()
        else:
            state = RANDOM_COLLAGE_LAYOUTS[randbelow(len(RANDOM_COLLAGE_LAYOUTS))].copy()
        if state['count'] >= 0:
            log("Collage selected: %s images (%s)", state['numImages'],
                "manual" if forced else "automatic")
        forced = False
    return state, forced
