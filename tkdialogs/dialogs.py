"""Tkinter dialogs for the picture frame."""

import logging
from tkinter import (Toplevel, Frame, Button, Label, Entry, IntVar, Scale,
                     LEFT, ACTIVE, END, HORIZONTAL)

_logger = logging.getLogger(__name__)

class Dialog(Toplevel):
    def __init__(self,parent,title=None,text=None, *, on_error=None):
        super().__init__(parent)
        self._on_error = on_error
        self.transient(parent)

        self.oked = False

        if title:
            self.title(title)

        self.parent = parent

        self.text = text

        body = Frame(self)

        self.initial_focus = self.body(body)
        body.pack(padx=5, pady=5)

        self.buttonbox()

        try:
            self.wait_visibility()
            self.grab_set()
        except Exception as e:
            if self._on_error is not None:
                self._on_error(e)
            else:
                _logger.exception("Dialog setup failed")

        if not self.initial_focus:
            self.initial_focus = self

        self.protocol("WM_DELETE_WINDOW", self.cancel)

        self.geometry("%dx%d+%d+%d" % (parent.winfo_screenwidth()-50,
                                       parent.winfo_screenheight()-50,
                                       parent.winfo_rootx()+50,
                                       parent.winfo_rooty()+50))

        self.initial_focus.focus_set()

        self.wait_window(self)

    def body(self, master):
        # create dialog body. return widget that should have initial focus
        # Override in subclasses.
        pass

    def buttonbox(self):
        # add standard button box. override if different
        box = Frame(self)

        w = Button(box, text="OK", width=10, command=self.ok, default=ACTIVE)
        w.pack(side=LEFT, padx=5, pady=5)
        w = Button(box, text="Cancel", width=10, command=self.cancel)
        w.pack(side=LEFT, padx=5, pady=5)

        self.bind("<Return>", self.ok)
        self.bind("<Escape>", self.cancel)

        box.pack()

    def ok(self,event=None):
        if not self.validate():
            self.initial_focus.focus_set() # put focus back
            return

        self.withdraw()
        self.update_idletasks()
        self.apply()
        self.cancel()

    def cancel(self,event=None):
        self.parent.focus_set()
        self.destroy()

    # command hooks
    def validate(self):
        return 1 # override

    def apply(self):
        self.oked = True

class AboutDialog(Toplevel):
    """Show build information without blocking the slideshow event loop."""

    def __init__(self, parent, text, *, font):
        super().__init__(parent)
        self.transient(parent)
        self.title("About Picture Frame")
        self.resizable(False, False)
        Label(self, text=text, font=font, justify=LEFT).pack(padx=16, pady=12)
        button = Button(self, text="OK", font=font, padx=12, pady=4, default=ACTIVE,
                        command=self.destroy)
        button.pack(pady=(0, 12))
        self.bind("<Return>", lambda event: self.destroy())
        self.bind("<Escape>", lambda event: self.destroy())
        button.focus_set()


class ConfirmDialog(Dialog):
    def __init__(self,parent,title=None,text=None, *, on_error=None):
        super().__init__(parent,title,text,on_error=on_error)

    def body(self,master):
        if self.text is not None:
            Label(master, text=self.text).grid(row=0)
        else:
            Label(master, text="Question?").grid(row=0)
        return None

class TextDialog(Dialog):
    def __init__(self,parent,title=None,text=None, *, on_error=None):
        super().__init__(parent,title,text,on_error=on_error)

    def body(self,master):
        Label(master, text="Text:").grid(row=0)
        self.entry = Entry(master)
        self.entry.grid(row=0,column=1)
        if self.text is not None:
            self.entry.delete(0, END)
            self.entry.insert(0, self.text)
        return self.entry

    def apply(self):
        super().apply()
        self.text = self.entry.get()

class NumberDialog(Dialog):
    def __init__(self,
                 parent,
                 value,
                 title=None,
                 label="Duration/\nSpeed:",
                 from_=None,
                 to_=None, *, on_error=None):
        self.valueVar = IntVar()
        self.valueVar.set(value)
        self.value = value
        self.label = label
        self.from_ = from_
        if self.from_ is None:
            self.from_ = 1
        self.to_ = to_
        if self.to_ is None:
            self.to_ = 2000
        super().__init__(parent,title,on_error=on_error)

    def body(self,master):
        Label(master, text=self.label).grid(row=0)
        self.scale = Scale(master,
                           variable=self.valueVar,
                           from_=self.from_,
                           to=self.to_,
                           length=self.parent.winfo_width()*2/3,
                           orient=HORIZONTAL)
        self.scale.grid(row=0,column=1)

        return self.scale

    def apply(self):
        super().apply()
        self.value = self.scale.get()

class TwoNumberDialog(Dialog):
    def __init__(self,
                 parent,
                 value1,
                 value2,
                 title=None,
                 label1="Start Hour Range:",
                 label2="End Hour Range:",
                 from_=None,
                 to_=None, *, on_error=None):
        self.valueVar1 = IntVar()
        self.valueVar1.set(value1)
        self.valueVar2 = IntVar()
        self.valueVar2.set(value2)
        self.value1 = value1
        self.value2 = value2
        self.label1 = label1
        self.label2 = label2
        self.from_ = from_
        if self.from_ is None:
            self.from_ = 1
        self.to_ = to_
        if self.to_ is None:
            self.to_ = 2000
        super().__init__(parent,title,on_error=on_error)

    def body(self,master):
        Label(master, text=self.label1).grid(row=0)
        self.scale1 = Scale(master,
                            variable=self.valueVar1,
                            from_=self.from_,
                            to=self.to_,
                            length=self.parent.winfo_width()*2/3,
                            orient=HORIZONTAL)
        self.scale1.grid(row=0,column=1)

        Label(master, text=self.label2).grid(row=1)
        self.scale2 = Scale(master,
                            variable=self.valueVar2,
                            from_=self.from_,
                            to=self.to_,
                            length=self.parent.winfo_width()*2/3,
                            orient=HORIZONTAL)
        self.scale2.grid(row=1,column=1)
        return self.scale1

    def apply(self):
        super().apply()
        self.value1 = self.scale1.get()
        self.value2 = self.scale2.get()
