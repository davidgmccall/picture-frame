"""Picture transition geometry and canvas rendering."""
import secrets
from contextlib import closing
from tkinter import CENTER, NW, N, NE, E, SE, S, SW, W
from PIL import Image, ImageTk
from .image_processing import close_temporary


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
    kind = secrets.randbelow(17)
    (anchor, x, y, display.transitionSX, display.transitionSY,
     display.transitionSC) = transition_geometry(kind, width, height, w, h, steps)
    display.animationDuration = max(1, int(view_duration * 50 / steps))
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
            return
        image = self.currentResizedImage()
        w, h = image.size
        if self.transitionId == 0:
            _start_transition(self, canvas, image, canvas_size, (w, h), steps,
                              view_duration)
        elif self.transitionSC:
            _grow_transition(self, canvas, image, canvas_size)
        else:
            _slide_transition(self, canvas, canvas_size)
        canvas.update_idletasks()
    except Exception as e:
        clear_prepared(self)
        self.idToDelete = self.transitionId
        self.transitionId = 0
        log_exception(e)
