"""Canvas rendering and label presentation with caller-owned widget/image state."""
from tkinter import CENTER, NE, NW, SE, SW


def render_canvas_images(x, y, w, h, *, collage, images, resize, publish,
                         report_exception, log_error):
    """Render the current GUI-owned slots, stopping at the first failed slot."""
    # x,y is always the center of the screen
    xx=x
    yy=y
    lastIndex=-2
    if collage['count'] == 0:
        lastIndex=-collage['numImages']-1
    for i in range(-1,lastIndex,-1):
        if abs(i) > len(images):
            continue
        anchor=CENTER
        if collage['count'] < 0:
            noErrors=resize(w,h,i)
        else:  # Active slots belong to the four- or five-image layout.
            scale = collage['scale']
            noErrors=resize(w*scale,h*scale,i)
            slot = collage['count'] - i - 1
            if collage['numImages'] == 4:
                anchor = (NE, NW, SW, SE)[slot]
            else:
                xx, yy, anchor = (
                    (0, 0, NW), (2*x, 0, NE),
                    (2*x, 2*y, SE), (0, 2*y, SW),
                    (x, y, CENTER),
                )[slot]
        if noErrors:
            try:
                publish(i, xx, yy, anchor)
            except Exception as e:
                report_exception(e, f"createCanvasImages: currentImages[{i}] of #{len(images)}")
                break
        else:
            log_error("createCanvasImages: currentImages[{}] of #{}".format(i,len(images)))
            break


def publish_canvas_image(canvas, info, x, y, anchor, photo_factory):
    """Reuse a Tk image while its resized source is unchanged."""
    source = info["resized"]
    item = info.get("canvasID")
    reuse = item is not None and info.get("canvasSource") is source
    if reuse:
        photo = info["canvas"]
    else:
        photo = photo_factory(source)
    if item is None:
        info["canvasID"] = canvas.create_image(
            x, y, image=photo, anchor=anchor)
    else:
        canvas.coords(item, x, y)
        if not reuse or info.get("canvasAnchor") != anchor:
            canvas.itemconfig(item, image=photo, anchor=anchor)
        # Preserve the stacking order of the previous recreate path.
        canvas.tag_raise(item)
    info["canvas"] = photo
    info["canvasSource"] = source
    info["canvasAnchor"] = anchor


def set_label_text(label, text):
    if str(label["text"]) != text:
        label["text"] = text


def shorten_label(text, width, measure):
    """Keep the existing bounded middle-elision policy."""
    length = measure(text)
    tries=len(text)/4
    while tries>0 and length > width:
        half=len(text)//2
        text=text[:half-2]+"⋯"+text[half+3:]
        length = measure(text)
        tries -= 1
    return text
