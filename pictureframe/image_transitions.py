"""Picture transition geometry and canvas rendering."""
import secrets
from contextlib import ExitStack, closing
from tkinter import CENTER, NW, N, NE, E, SE, S, SW, W, PhotoImage, TclError
from PIL import Image, ImageTk
from .image_processing import close_temporary

PUSH_LEFT, PUSH_RIGHT = 17, 18
CROSSFADE = 19
WIPE_RIGHT, WIPE_LEFT = 20, 21
WIPE_DOWN, WIPE_UP, WIPE_CENTER_OUT, WIPE_EDGES_IN = 22, 23, 24, 25
_WIPE_KINDS = (WIPE_RIGHT, WIPE_LEFT, WIPE_DOWN, WIPE_UP,
               WIPE_CENTER_OUT, WIPE_EDGES_IN)
_MAX_FADE_FRAMES = 24
_MAX_WIPE_FRAMES = 60
_MAX_SCENE_DURATION_MS = 1000
_OUTGOING = 'transition-outgoing'
_INCOMING = 'transition-incoming'
_BACKDROP = 'transition-backdrop'


def retain_outgoing(display, images):
    """Keep the visible Tk photos alive across replacement of the PIL sources."""
    clear_outgoing(display)
    items = [(info['canvasID'], info['canvas']) for info in images
             if 'canvasID' in info and 'canvas' in info]
    if items:
        display._transition_outgoing = items, display.canvas.cget('background')
        # A complete collage keeps its existing transitions. For a single
        # photo, borrow the source of the pixels actually shown by Tk.
        if len(images) == 1 and 'canvasSource' in images[0]:
            display._transition_fade_source = images[0]['canvasSource']
    return bool(items)


def clear_outgoing(display):
    outgoing = vars(display).pop('_transition_outgoing', None)
    vars(display).pop('_transition_push', None)
    vars(display).pop('_transition_wipe', None)
    vars(display).pop('_transition_fade_source', None)
    _clear_fade(display)
    if outgoing is not None:
        items, _ = outgoing
        try:
            display.canvas.delete(_BACKDROP, *(item for item, _ in items))
        except TclError:
            pass  # The canvas can already be gone during shutdown.


def _clear_fade(display):
    fade = vars(display).pop('_transition_fade', None)
    if fade is not None:
        before, after, _, _ = fade
        before.close()
        after.close()
    return fade is not None


def cancel_scene_transition(display):
    """Let the next paint replace an interrupted scene transition."""
    pushed = vars(display).pop('_transition_push', None) is not None
    wiped = vars(display).pop('_transition_wipe', None) is not None
    faded = _clear_fade(display)
    if pushed or wiped or faded:
        _finish_transition(display)


def _finish_transition(display):
    display.idToDelete = display.transitionId
    display.transitionId = 0


def _start_push(display, canvas, image, canvas_size, steps, direction):
    width, height = canvas_size
    items, background = display._transition_outgoing
    distance = direction * width
    old_background = canvas.create_rectangle(
        0, 0, width, height, fill=background, width=0,
        tags=(_OUTGOING, _BACKDROP))
    canvas.tag_lower(old_background)
    for item, _ in items:
        canvas.addtag_withtag(_OUTGOING, item)
    canvas.create_rectangle(
        distance, 0, distance + width, height, fill=canvas.cget('background'),
        width=0, tags=(_INCOMING, _BACKDROP))
    display.transitionImage = _photo(image)
    display.transitionId = canvas.create_image(
        distance + width / 2, height / 2, image=display.transitionImage,
        anchor=CENTER, tags=(_INCOMING,))
    display._transition_push = canvas_size, steps, distance


def _push_transition(display, canvas, canvas_size, steps):
    initial_size, remaining, distance = display._transition_push
    if canvas_size != initial_size:
        cancel_scene_transition(display)
        return
    # Compute positions from the integer step count. Integer pixel movement
    # keeps both backdrops adjacent, including on odd canvas widths.
    remaining -= 1
    offset = round(distance * remaining / steps) - round(distance * (remaining + 1) / steps)
    canvas.move(_OUTGOING, offset, 0)
    canvas.move(_INCOMING, offset, 0)
    if remaining == 0:
        cancel_scene_transition(display)
    else:
        display._transition_push = initial_size, remaining, distance


def _scene(canvas, size, background, image, position):
    """Flatten a photo and its letterbox to the canvas's opaque RGB scene."""
    color = tuple(channel // 257 for channel in canvas.winfo_rgb(background))
    with ExitStack() as cleanup:
        scene = cleanup.enter_context(closing(Image.new('RGB', size, color)))
        scene.paste(image, position, image if image.mode == 'RGBA' else None)
        cleanup.pop_all()
        return scene


def _incoming_scene(canvas, size, image):
    width, height = size
    return _scene(canvas, size, canvas.cget('background'), image,
                  ((width + 1) // 2 - image.width // 2,
                   (height + 1) // 2 - image.height // 2))


def _start_crossfade(display, canvas, image, size, steps, view_duration):
    items, background = display._transition_outgoing
    old_bounds = canvas.bbox(items[0][0])
    frames = min(steps, _MAX_FADE_FRAMES)
    duration = min(int(view_duration * 50), _MAX_SCENE_DURATION_MS)
    display.animationDuration = max(1, duration // frames)
    with ExitStack() as cleanup:
        before = cleanup.enter_context(closing(_scene(
            canvas, size, background, display._transition_fade_source, old_bounds[:2])))
        after = cleanup.enter_context(closing(_incoming_scene(canvas, size, image)))
        display.transitionImage = _photo(before)
        display.transitionId = canvas.create_image(
            0, 0, image=display.transitionImage, anchor=NW)
        clear_outgoing(display)
        display._transition_fade = before, after, 0, frames
        cleanup.pop_all()


def _crossfade_transition(display, canvas_size):
    before, after, frame, frames = display._transition_fade
    if before.size != canvas_size:
        cancel_scene_transition(display)
        return
    frame += 1
    if frame == frames:
        display.transitionImage.paste(after)
        cancel_scene_transition(display)
    else:
        with closing(Image.blend(before, after, frame / frames)) as blend:
            display.transitionImage.paste(blend)
        display._transition_fade = before, after, frame, frames


def _start_wipe(display, canvas, image, size, steps, view_duration, kind):
    width, height = size
    _, background = display._transition_outgoing
    extent = height if kind in (WIPE_DOWN, WIPE_UP) else width
    if kind in (WIPE_CENTER_OUT, WIPE_EDGES_IN):
        # At least one side must expose a pixel on every tick.
        extent = (extent + 1) // 2
    frames = min(steps, extent, _MAX_WIPE_FRAMES)
    display.animationDuration = max(1, min(int(view_duration * 50), _MAX_SCENE_DURATION_MS) // frames)
    with closing(_incoming_scene(canvas, size, image)) as scene:
        incoming = _photo(scene)
    backdrop = canvas.create_rectangle(0, 0, width, height, fill=background,
                                       width=0, tags=(_BACKDROP,))
    canvas.tag_lower(backdrop)
    display.transitionImage = PhotoImage(master=canvas, width=width, height=height)
    display.transitionId = canvas.create_image(0, 0, image=display.transitionImage, anchor=NW)
    display._transition_wipe = size, incoming, 0, frames, kind


def _wipe_regions(kind, size, frame, frames):
    """Yield nonempty newly exposed pixel rectangles (exclusive right/bottom)."""
    width, height = size
    vertical = kind in (WIPE_DOWN, WIPE_UP)
    extent = height if vertical else width
    previous = (frame - 1) * extent // frames
    current = frame * extent // frames
    if kind in (WIPE_LEFT, WIPE_UP):
        bands = ((extent - current, extent - previous),)
    elif kind == WIPE_CENTER_OUT:
        middle = extent // 2
        left = middle - frame * middle // frames
        old_left = middle - (frame - 1) * middle // frames
        right = middle + frame * (extent - middle) // frames
        old_right = middle + (frame - 1) * (extent - middle) // frames
        bands = ((left, old_left), (old_right, right))
    elif kind == WIPE_EDGES_IN:
        middle = extent // 2
        left = frame * middle // frames
        old_left = (frame - 1) * middle // frames
        right = extent - frame * (extent - middle) // frames
        old_right = extent - (frame - 1) * (extent - middle) // frames
        bands = ((old_left, left), (right, old_right))
    else:
        bands = ((previous, current),)
    for lo, hi in bands:
        if lo < hi:
            yield (0, lo, width, hi) if vertical else (lo, 0, hi, height)


def _wipe_transition(display, canvas_size):
    size, incoming, frame, frames, kind = display._transition_wipe
    if size != canvas_size:
        cancel_scene_transition(display)
        return
    frame += 1
    # Copy only newly revealed pixels; the incoming/outgoing scenes stay fixed.
    target = display.transitionImage
    for left, top, right, bottom in _wipe_regions(kind, size, frame, frames):
        target.tk.call(str(target), 'copy', str(incoming), '-from',
                       left, top, right, bottom, '-to', left, top)
    if frame == frames:
        cancel_scene_transition(display)
    else:
        display._transition_wipe = size, incoming, frame, frames, kind


def transition_geometry(kind, width, height, image_width, image_height, steps):
    """Return anchor, initial coordinates, increments and scaling flag."""
    points = ((0, 0), (width/2, 0), (width, 0), (width, height/2),
              (width, height), (width/2, height), (0, height), (0, height/2))
    if 0 <= kind < 8:
        x, y = points[kind]
        return CENTER, x, y, (width/2-x)/steps, (height/2-y)/steps, 0
    if kind == 8:
        anchor, x, y = CENTER, width/2, height/2
    elif 9 <= kind <= 16:
        anchor = (NW, N, NE, E, SE, S, SW, W)[kind-9]
        x, y = points[kind-9]
    else:
        raise ValueError(f"Unknown transition: {kind}")
    return anchor, x, y, image_width/steps, image_height/steps, 1


def clear_prepared(display):
    """Release the transition-owned RGB copy, never the borrowed source."""
    cached = vars(display).pop('_transition_prepared', None)
    if cached is not None and cached[2] is not None:
        cached[2].close()


def _prepared_source(display, image, canvas_size):
    # Display images are replaced, not mutated in place. Remember the negative
    # opacity result too, so transparent images are scanned only once.
    cached = vars(display).get('_transition_prepared')
    if cached is not None and cached[0] is image and cached[1] == canvas_size:
        return cached[2]
    clear_prepared(display)
    rgb = None
    if image.mode == 'RGBA':
        with closing(image.getchannel('A')) as alpha:
            opaque = alpha.getextrema() == (255, 255)
        if opaque:
            rgb = image.convert('RGB')
    display._transition_prepared = (image, canvas_size, rgb)
    return rgb


def _photo(image, size=None, prepared=None):
    """Convert to Tk pixels, releasing only a locally owned resize."""
    if size is None or size == image.size:
        return ImageTk.PhotoImage(image)
    if prepared is not None:
        with closing(prepared.resize(size, Image.Resampling.BILINEAR)) as resized:
            with closing(resized.convert('RGBA')) as rgba:
                return ImageTk.PhotoImage(rgba)
    resized = image.resize(size, Image.Resampling.BILINEAR)
    try:
        return ImageTk.PhotoImage(resized)
    finally:
        close_temporary(resized, image)


def _start_transition(display, canvas, image, canvas_size, image_size, steps,
                      view_duration):
    clear_prepared(display)
    width, height = canvas_size
    w, h = image_size
    state = vars(display)
    limit = CROSSFADE if '_transition_outgoing' in state else PUSH_LEFT
    kind = secrets.randbelow(WIPE_EDGES_IN + 1 if '_transition_fade_source' in state else limit)
    display.animationDuration = max(1, int(view_duration * 50 / steps))
    if kind == CROSSFADE:
        _start_crossfade(display, canvas, image, canvas_size, steps, view_duration)
        return
    if kind in _WIPE_KINDS:
        _start_wipe(display, canvas, image, canvas_size, steps, view_duration, kind)
        return
    if kind in (PUSH_LEFT, PUSH_RIGHT):
        _start_push(display, canvas, image, canvas_size, steps,
                    1 if kind == PUSH_LEFT else -1)
        return
    clear_outgoing(display)
    (anchor, x, y, display.transitionSX, display.transitionSY,
     display.transitionSC) = transition_geometry(kind, width, height, w, h, steps)
    size = None
    if display.transitionSC:
        dimensions = int(display.transitionSX), int(display.transitionSY)
        if min(dimensions) > 0:
            size = dimensions
    prepared = _prepared_source(display, image, canvas_size) if display.transitionSC else None
    display.transitionImage = _photo(image, size, prepared)
    display.transitionId = canvas.create_image(x, y, image=display.transitionImage,
                                              anchor=anchor)


def _grow_transition(display, canvas, image, canvas_size):
    width, height = canvas_size
    # Completion uses the previous photo dimensions, not the new resize.
    w = display.transitionImage.width()
    h = display.transitionImage.height()
    dimensions = int(w + display.transitionSX), int(h + display.transitionSY)
    size = dimensions if min(dimensions) > 10 else None
    prepared = _prepared_source(display, image, canvas_size)
    photo = _photo(image, size, prepared)
    canvas.itemconfig(display.transitionId, image=photo)
    display.transitionImage = photo
    if w >= width or h >= height:
        display.idToDelete = display.transitionId
        display.transitionId = 0
        clear_prepared(display)


def _reached_center(position, increment, midpoint):
    return ((increment > 0 and position >= midpoint) or
            (increment < 0 and position <= midpoint))


def _slide_transition(display, canvas, canvas_size):
    width, height = canvas_size
    canvas.move(display.transitionId, display.transitionSX, display.transitionSY)
    x, y = canvas.coords(display.transitionId)
    if (_reached_center(x, display.transitionSX, width / 2) or
            _reached_center(y, display.transitionSY, height / 2) or
            x < 0 or y < 0 or y > height or x > width):
        display.idToDelete = display.transitionId
        display.transitionId = 0


def transition(self, *, steps, view_duration, log_exception):
    try:
        canvas = self.canvas
        canvas_size = canvas.winfo_width(), canvas.winfo_height()
        if not self.haveCurrentImage():
            clear_prepared(self)
            cancel_scene_transition(self)
            clear_outgoing(self)
            return
        image = self.currentResizedImage()
        w, h = image.size
        if self.transitionId == 0:
            _start_transition(self, canvas, image, canvas_size, (w, h), steps,
                              view_duration)
        elif '_transition_push' in vars(self):
            _push_transition(self, canvas, canvas_size, steps)
        elif '_transition_fade' in vars(self):
            _crossfade_transition(self, canvas_size)
        elif '_transition_wipe' in vars(self):
            _wipe_transition(self, canvas_size)
        elif self.transitionSC:
            _grow_transition(self, canvas, image, canvas_size)
        else:
            _slide_transition(self, canvas, canvas_size)
        canvas.update_idletasks()
    except Exception as e:
        clear_prepared(self)
        clear_outgoing(self)
        self.idToDelete = self.transitionId
        self.transitionId = 0
        log_exception(e)
