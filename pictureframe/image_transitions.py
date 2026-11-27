"""Picture transition geometry and canvas rendering."""
import secrets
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


def _photo(image, size=None):
    """Convert to Tk pixels, releasing only a locally owned resize."""
    if size is None or size == image.size:
        return ImageTk.PhotoImage(image)
    resized = image.resize(size, Image.Resampling.BILINEAR)
    try:
        return ImageTk.PhotoImage(resized)
    finally:
        close_temporary(resized, image)


def transition(self, *, steps, view_duration, log_exception):
    try:
        sc = self.canvas
        width  = sc.winfo_width()
        height = sc.winfo_height()
        if not self.haveCurrentImage():
            return
        image=self.currentResizedImage()
        (w,h) = image.size
        if self.transitionId == 0:
            transType=secrets.randbelow(17)
            anchor, x, y, self.transitionSX, self.transitionSY, self.transitionSC = transition_geometry(transType, width, height, w, h, steps)

            self.animationDuration = max(1,int(view_duration*50/steps))
            size = None
            if self.transitionSC:
                dimensions = int(self.transitionSX), int(self.transitionSY)
                if min(dimensions) > 0:
                    size = dimensions
            self.transitionImage = _photo(image, size)
            self.transitionId=sc.create_image(x,y,
                                              image=self.transitionImage,
                                              anchor=anchor)
        elif self.transitionSC:
            w = self.transitionImage.width()
            h = self.transitionImage.height()
            dimensions = int(w+self.transitionSX), int(h+self.transitionSY)
            size = dimensions if min(dimensions) > 10 else None
            photo = _photo(image, size)
            sc.itemconfig(self.transitionId,image=photo)
            self.transitionImage = photo
            if w >= width or h >= height:
                self.idToDelete = self.transitionId
                self.transitionId = 0
        else:
            # move transition image
            sc.move(self.transitionId,
                    self.transitionSX,
                    self.transitionSY)
            (x,y) = sc.coords(self.transitionId)
            if ((self.transitionSX >0 and x>=width/2) or
                    (self.transitionSX <0 and x<=width/2) or
                    (self.transitionSY >0 and y>=height/2) or
                    (self.transitionSY <0 and y<=height/2) or
                    x<0 or y<0 or y>height or x>width):
                self.idToDelete = self.transitionId
                self.transitionId = 0
        sc.update_idletasks()
    except Exception as e:
        self.idToDelete = self.transitionId
        self.transitionId = 0
        log_exception(e)
