"""Tkinter menu construction and input bindings."""
import json
from pathlib import Path
from tkinter import Menu, StringVar, BooleanVar

from .collage_state import (
    FIVE_PHOTO_LAYOUT, FOUR_PHOTO_LAYOUT, NINE_PHOTO_GRID,
    SIX_PHOTO_GRID, THREE_PHOTO_LAYOUT, TWO_PHOTO_SPLIT,
)

HELP_MENU_FONT = ("bold testament", 20)


def read_version():
    """Read the build version from the source tree, including installs without Git."""
    try:
        version = (Path(__file__).resolve().parent.parent / 'VERSION').read_text(
            encoding='ascii').strip()
    except (OSError, UnicodeError):
        version = ''
    return f'v{version}' if version else 'Version unavailable'


def getAnimationMenu(self, menu, resetRestartTS):
    if self.animationMenu is None:
        self.animationMenu=Menu(menu,font=("bold testament", 20),postcommand=resetRestartTS)
        self.animationMenu.add_command(command=self.toggleAnimation,
                                       underline=0)
        self.animationMenu.add_command(label="Step Forward",
                                       command=self.next,
                                       underline=5,
                                       accelerator="SPC")
        self.animationMenu.add_command(label="Step Backward",
                                       command=self.prior,
                                       underline=5,
                                       accelerator="DEL")
        self.animationMenu.add_command(label="Goto Begining",
                                       command=self.home)
        self.animationMenu.add_command(label="Got End",
                                       command=self.end)
        self.animationMenu.add_command(command=self.queryViewDuration,
                                       underline=0)
        force_menu = Menu(self.animationMenu, tearoff=False, font=("bold testament", 20))
        force_menu.add_command(label="Two-Photo Split",
                               command=lambda: self.forceCollage(layout=TWO_PHOTO_SPLIT))
        force_menu.add_command(label="Three-Photo Layout",
                               command=lambda: self.forceCollage(layout=THREE_PHOTO_LAYOUT))
        force_menu.add_command(label="Four Photos",
                               command=lambda: self.forceCollage(layout=FOUR_PHOTO_LAYOUT))
        force_menu.add_command(label="Five Photos",
                               command=lambda: self.forceCollage(layout=FIVE_PHOTO_LAYOUT))
        force_menu.add_command(label="Six-Photo Grid",
                               command=lambda: self.forceCollage(layout=SIX_PHOTO_GRID))
        force_menu.add_command(label="Nine-Photo Grid",
                               command=lambda: self.forceCollage(layout=NINE_PHOTO_GRID))
        force_menu.add_command(label="Random Collage", command=self.forceCollage)
        self.animationMenu.add_cascade(label="Force Collage", menu=force_menu)
        self.animationMenu.add_command(command=self.toggleCollage)
        self.setAllowCollage(self.allowCollage)
        self.setViewDuration(self.viewDuration)
        self.setAnimation(self.animate)
    return self.animationMenu


def getRepeatsMenu(self, menu, resetRestartTS):
    if self.repeatsMenu is None:
        self.repeatsMenu=Menu(menu,font=("bold testament", 20),postcommand=resetRestartTS)
        self.repeatsMenu.add_command(command=self.queryBrightnessNight,
                                     underline=0)
        self.repeatsMenu.add_command(command=self.queryRepeatsNight,
                                     underline=0)
        self.repeatsMenu.add_command(command=self.queryRepeatsWeekday,
                                     underline=0)
        self.repeatsMenu.add_command(command=self.toggleHomeToday,
                                     underline=0)
        self.setBrightnessNight(self.brightnessNight)
        self.setRepeatsNight(self.repeatsNight)
        self.setRepeatsWeekday(self.repeatsWeekday)
        self.setHomeToday(self.homeToday)
    return self.repeatsMenu


def getImageMenu(self, menu, resetRestartTS):
    if self.imageMenu is None:
        self.imageMenu=Menu(menu, font=("bold testament", 20),postcommand=resetRestartTS)
        self.imageMenu.add_command(label="Do Not Show",
                                   command=self.queryToggleShown,
                                   accelerator="X")
        self.imageMenu.add_separator()
        self.imageMenu.add_command(label="Rotate 90",
                                   command=self.rotateM90,
                                   underline=7)
        self.imageMenu.add_command(label="Rotate -90",
                                   command=self.rotate90,
                                   underline=7)
        self.imageMenu.add_command(label="Rotate 180",
                                   command=self.rotate180,
                                   underline=8)
        self.imageMenu.add_separator()
        self.imageMenu.add_command(label="Review Do Not Show Images",
                                   command=self.reviewDoNotShowImages)
        self.imageMenu.add_command(label="Review Text-Only Photos",
                                   command=self.reviewTextOnlyPhotos)
        self.imageMenu.add_command(label="Keep in Slideshow",
                                   command=self.keepTextPhoto)
    return self.imageMenu


def getTextMenu(self, menu, resetRestartTS, recipients):
    if self.textMenu is None:
        self.textMenu=Menu(menu, font=("bold testament", 20),postcommand=resetRestartTS)
        for name, number in recipients.items():
            self.textMenu.add_command(label=name,
                                      command=lambda n=number, label=name: self.sendText(n, label))
    return self.textMenu


def getPeopleMenu(self, menu, group_rows, people_rows, writeToWebServer):
    sv=StringVar()
    self.people = { "Any": {"var": sv, "menuIndex": None } }
    self.peopleMenu = Menu(menu,font=("bold testament", 20))
    self.peopleMenu.add_radiobutton(label="Any",
                                value="Any",
                                variable=self.people["Any"]["var"],
                                command=self.assignGroup)

    self.groups = {}
    for row in group_rows():
        if row[0] not in self.groups:
            self.groups[row[0]] = {row[1]}
            self.people[row[0]] = { "var": sv, "menuIndex": None }
            self.peopleMenu.add_radiobutton(label=row[0],
                                        value=row[0],
                                        variable=self.people[row[0]]["var"],
                                        command=self.assignGroup)
        else:
            self.groups[row[0]].add(row[1])

    self.people["Any"]["var"].set("Any")

    firstLetter = ""
    menuFirstLetter = ""
    people_letter_menu = Menu(self.peopleMenu,font=("bold testament", 20))
    mCount = 3
    pCount = 0
    for p in people_rows():
        cap = " ".join([w.capitalize() for w in p[0].split(" ")])
        if cap[0] != firstLetter :
            if pCount % 3 == 0 and menuFirstLetter:
                self.peopleMenu.add_cascade(label=f'  {menuFirstLetter}⋯{firstLetter}',
                                            menu=people_letter_menu)
                people_letter_menu = Menu(self.peopleMenu,font=("bold testament", 20))
                menuFirstLetter = ""
                mCount += 1

            pCount += 1

        firstLetter = cap[0]
        if menuFirstLetter == "":
            menuFirstLetter = firstLetter

        self.people[p[0]] = { "var": BooleanVar(), "menuIndex": mCount }
        people_letter_menu.add_checkbutton(label=cap,
                                           onvalue=1, offvalue=0,
                                           variable=self.people[p[0]]["var"],
                                           command=self.assign_people)

    self.peopleMenu.add_cascade(label=f'  {menuFirstLetter}⋯{firstLetter}',
                                menu=people_letter_menu)

    writeToWebServer(f"a:groupNames={json.dumps(self.getGroupNames())}\n")
    writeToWebServer(f"a:peopleNames={json.dumps(self.getPeopleNames())}\n")

    return self.peopleMenu


def rootMouseCancelMenu(event=None,display=None):
    if display.menuJob is not None:
        display.root.after_cancel(display.menuJob)
        display.menuJob = None

def rootMouseReleased(event=None,display=None):
    rootMouseCancelMenu(event,display)

def rootMouseSendText(event=None,display=None):
    if not display.lastTextNumber:
        return
    rootMouseCancelMenu(event,display)
    display.setAnimation(True)
    display.setMenu(False)
    def sendText():
        display.sendText(display.lastTextNumber,display.lastTextName)
        display.sendTextJob = None
        display.setAnimation(True)
        display.setMenu(False)
    if display.sendTextJob is not None:
        display.root.after_cancel(display.sendTextJob)
        display.sendTextJob = None
    display.sendTextJob = display.root.after(500,sendText)

def rootMouseTriple(event=None,display=None):
    rootMouseSendText(event,display)

def rootMouseDouble(event=None,display=None):
    rootMouseSendText(event,display)

def rootMousePressed(event, display, resetRestartTS):
    if (event is None or event.y <= 40):
        return

    def toggleMenuAnimation():
        resetRestartTS()
        display.toggleMenu()
        display.toggleAnimation()
        display.menuJob = None
    rootMouseCancelMenu(event,display)
    if display.sendTextJob is None:
        display.menuJob = display.root.after(1500,toggleMenuAnimation)



def populate_and_bind(root, rootMenu, prog, resetRestartTS, printEvent, version):
    root.bind("<ButtonRelease>", lambda e:rootMouseReleased(e,prog))
    root.bind("<ButtonPress>", lambda e:rootMousePressed(e,prog,resetRestartTS))
    root.bind("<Double-1>", lambda e:rootMouseDouble(e,prog))
    root.bind("<Triple-1>", lambda e:rootMouseTriple(e,prog))

    filemenu=Menu(rootMenu,font=("bold testament", 20),postcommand=resetRestartTS)
    rootMenu.add_cascade(label="File",menu=filemenu)
    filemenu.add_command(label="Toggle Time",
                         command=prog.toggleTimeDisplay)
    filemenu.add_separator()
    filemenu.add_command(label="Import",
                         command=prog.importDB)
    filemenu.add_command(label="Export",
                         command=prog.exportDB)
    filemenu.add_separator()
    filemenu.add_command(label="Restart",
                         command=prog.restart)
    filemenu.add_command(label="Exit",
                         command=prog.quit,
                         accelerator="CTRL-Q")
    filemenu.add_separator()
    filemenu.add_command(label="Reboot",
                         command=prog.reboot)
    filemenu.add_separator()
    filemenu.add_command(label="Shutdown",
                         command=prog.shutdown)

    rootMenu.add_cascade(label="Animation", menu=prog.getAnimationMenu(rootMenu))

    rootMenu.add_cascade(label="Image", menu=prog.getImageMenu(rootMenu))

    rootMenu.add_cascade(label="Schedule", menu=prog.getRepeatsMenu(rootMenu))

    rootMenu.add_cascade(label="People", menu=prog.getPeopleMenu(rootMenu))

    rootMenu.add_cascade(label="Send Text", menu=prog.getTextMenu(rootMenu))

    debugmenu=Menu(rootMenu,font=HELP_MENU_FONT,postcommand=resetRestartTS)
    rootMenu.add_cascade(label="Debug", menu=debugmenu)
    zoom = BooleanVar(master=root, value=False)
    faces = BooleanVar(master=root, value=False)

    def update_debug():
        prog.setDebugOverlay(zoom.get(), faces.get())

    debugmenu.add_checkbutton(label="Show Zoom Point", variable=zoom, command=update_debug)
    debugmenu.add_checkbutton(label="Show Face Box", variable=faces, command=update_debug)

    helpmenu=Menu(rootMenu,font=HELP_MENU_FONT,postcommand=resetRestartTS)
    rootMenu.add_cascade(label="Help",menu=helpmenu)
    helpmenu.add_command(label="Press and hold", accelerator="Toggle menus and slideshow")
    helpmenu.add_command(label="Double or triple tap", accelerator="Send photo to the selected recipient")
    helpmenu.add_separator()
    helpmenu.add_command(label="About Picture Frame", accelerator=version,
                         command=prog.showAbout)

    root.bind("<space>",     lambda _ : prog.next())
    root.bind("f",           lambda _ : prog.next())
    root.bind("F",           lambda _ : prog.next())
    root.bind("1",           lambda _ : prog.home())
    root.bind("0",           lambda _ : prog.home())
    root.bind("<Home>",      lambda _ : prog.home())
    root.bind("<greater>",   lambda _ : prog.home())
    root.bind("<less>",      lambda _ : prog.end())
    root.bind("<End>",       lambda _ : prog.end())
    root.bind("b",           lambda _ : prog.prior())
    root.bind("B",           lambda _ : prog.prior())
    root.bind("<BackSpace>", lambda _ : prog.prior())
    root.bind("<Delete>",    lambda _ : prog.prior())
    root.bind("s",           lambda _ : prog.toggleAnimation())
    root.bind("S",           lambda _ : prog.toggleAnimation())
    root.bind("d",           lambda _ : prog.queryViewDuration())
    root.bind("D",           lambda _ : prog.queryViewDuration())
    root.bind("<Control-q>", lambda _ : prog.quit())
    root.bind("<Control-Q>", lambda _ : prog.quit())
    root.bind("<Escape>",    lambda _ : prog.quit())
    root.bind("<Right>",     lambda _ : prog.setAnimation(True))
    root.bind("<Prior>",     lambda _ : prog.prior())
    root.bind("p",           lambda _ : prog.prior())
    root.bind("P",           lambda _ : prog.prior())
    root.bind("<Next>",      lambda _ : prog.next())
    root.bind("n",           lambda _ : prog.next())
    root.bind("N",           lambda _ : prog.next())
    root.bind("9",           lambda _ : prog.rotateM90())
    root.bind("-",           lambda _ : prog.rotate90())
    root.bind("8",           lambda _ : prog.rotate180())
    root.bind("x",           lambda _ : prog.queryToggleShown())
    root.bind("X",           lambda _ : prog.queryToggleShown())
    root.bind("m",           lambda _ : prog.showMenu())
    root.bind("M",           lambda _ : prog.showMenu())
    root.bind("<F1>",        lambda _ : prog.showMenu())
    root.bind("<Key>",       lambda e : printEvent(e))

    root.protocol("WM_DELETE_WINDOW", prog.quit)
