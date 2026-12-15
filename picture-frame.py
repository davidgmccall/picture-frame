#! /usr/bin/env python3

import os
import re
import socket
import sys


def help_requested(arguments):
    return any(re.match("^-*h(e(l(p)?)?)?.*$", arg) for arg in arguments)


def show_help():
    print("picture-frame.py [help] [--nopushover] [--no-auto-restart] [--no-deploy]")
    sys.exit()


# Select a host-local bytecode cache before importing application modules.
# The environment carries the selected prefix across os.exec* restarts.
if __name__ == "__main__":
    if help_requested(sys.argv[1:]):
        show_help()
    sys.pycache_prefix = os.path.abspath(sys.pycache_prefix or os.path.join(
        os.path.expanduser("~"), ".cache", "picture-frame", "pycache", socket.gethostname()))
    os.environ["PYTHONPYCACHEPREFIX"] = sys.pycache_prefix

import gc
from contextlib import closing, ExitStack, nullcontext
import json
from urllib.parse import parse_qs, urlsplit
from io import BytesIO
from datetime import datetime, timedelta
import picturesDB5
from pictureframe import push_notifications
import secrets
import signal
import time
import openweather as weather_service
from pictureframe.picture_messaging import send_picture
import threading
from queue import SimpleQueue, Empty
from tkinter import (ACTIVE, BOTH, BOTTOM, BooleanVar, CENTER, Canvas,
                     DISABLED, Frame, HORIZONTAL, LEFT, Label, Menu,
                     PanedWindow, RIGHT, TOP, Tk, YES)
import tkinter.font as tkFont
from tkinter.messagebox import showinfo
from tkdialogs import AboutDialog, ConfirmDialog, NumberDialog, TwoNumberDialog
from pictureframe.display_utils import (
    sizeof_fmt, imageHash, toAmPm, ambient_brightness, clock_brightness,
)
from pytz import timezone
from pictureframe import web_server
from PIL import Image, ImageTk, ImageEnhance
from pictureframe import photo_selection, photo_queries
from pictureframe import debug_overlay, face_zoom, image_processing
from pictureframe import image_transitions
from pictureframe import display_presentation
from pictureframe import gui_menus
from pictureframe import application_lifecycle
from pictureframe.source_watch import SourceWatch


from pictureframe.optional_hardware import (
    append_pi_module_path, load_environment_backend, create_sensor,
)

append_pi_module_path(__file__)

from pictureframe.configuration import ConfigurationError, load_frame_settings, resolve_frame_paths

add_lux, add_temp, update_enviro_display, LuxTemp = load_environment_backend()
from unbuflogger import UnbufferedLogger, startEnd
from pictureframe.diagnostics import (
    ExceptionReporter, RuntimeHealthMonitor, WorkerHealthMonitor, publish_startup_settings,
)

os.environ['TZ'] = "America/Denver"
time.tzset()

HOSTNAME = socket.gethostname()

try:
    settings, TEXT_RECIPIENTS, TEXT_DEFAULT_RECIPIENT = load_frame_settings(__file__, HOSTNAME)
except ConfigurationError as exc:
    sys.exit(str(exc))

START_DATE         = datetime.now()
APP_VERSION        = gui_menus.read_version()

ALLOW_COLLAGE          = settings["ALLOW_COLLAGE"]
ALSO_STDOUT            = settings["ALSO_STDOUT"]
ANIMATION_DURATION     = settings["ANIMATION_DURATION"] # ms
BORDER_COLOR_DAY       = settings["BORDER_COLOR_DAY"]
BORDER_COLOR_EVENING   = settings["BORDER_COLOR_EVENING"]
BORDER_COLOR_NIGHT     = settings["BORDER_COLOR_NIGHT"]
BRIGHTNESS_DAY         = settings["BRIGHTNESS_DAY"]
BRIGHTNESS_EVENING     = settings["BRIGHTNESS_EVENING"]
BRIGHTNESS_NIGHT       = settings["BRIGHTNESS_NIGHT"]
BRIGHTNESS_NIGHT_START = settings["BRIGHTNESS_NIGHT_START"]
BRIGHTNESS_NIGHT_END   = settings["BRIGHTNESS_NIGHT_END"]
COLOR_BACKGROUND       = settings["COLOR_BACKGROUND"]
DEBUG                  = settings["DEBUG"]
DEFAULT_HOME_TODAY     = settings["DEFAULT_HOME_TODAY"]
IMPORT_DIR             = settings["IMPORT_DIR"]
INFO_PANE_WIDTH        = settings["INFO_PANE_WIDTH"]
FRAME_DB               = settings["FRAME_DB"]
FACE_ZOOM              = settings.get("FACE_ZOOM", False)
ICON_DIR               = settings["ICON_DIR"]
INSIDE_TEMP_SIZE       = settings["INSIDE_TEMP_SIZE"]
LOCAL_DIR              = settings["LOCAL_DIR"]
LOG_CLEAR_ON_START     = settings["LOG_CLEAR_ON_START"]
LOG_FILE               = settings["LOG_FILE"]
LUX_EVENING            = settings["LUX_EVENING"]
LUX_NIGHT              = settings["LUX_NIGHT"]
NEW_IMAGE_STEPS        = settings["NEW_IMAGE_STEPS"]
PAD_Y                  = settings["PAD_Y"]
WEATHER_REBOOT_LIMIT   = settings["REBOOT_COUNT"]
REPEATS_NIGHT_END      = settings["REPEATS_NIGHT_END"]
REPEATS_NIGHT_START    = settings["REPEATS_NIGHT_START"]
REPEATS_WEEKDAY_END    = settings["REPEATS_WEEKDAY_END"]
REPEATS_WEEKDAY_START  = settings["REPEATS_WEEKDAY_START"]
SHOW_TIME              = settings["SHOW_TIME"]
STARTEND               = settings["STARTEND"]
TEMP_FILE              = settings["TEMPERATURE_FILE"]
TEXT_COLOR_DAY         = settings["TEXT_COLOR_DAY"]
TEXT_COLOR_EVENING     = settings["TEXT_COLOR_EVENING"]
TEXT_COLOR_NIGHT       = settings["TEXT_COLOR_NIGHT"]
THUMBNAIL              = settings["THUMBNAIL"]
TRACE                  = settings["TRACE"]
VIEW_DURATION          = settings["VIEW_DURATION"]      # s
WAIT_SECS              = settings["WAIT_SECS"]
WEB_DIR                = settings["WEB_DIR"]
MMS_DIR                = settings["MMS_DIR"]
IMGBB_API_KEY          = settings["IMGBB_API_KEY"]
TWILIO_ACCOUNT_SID     = settings["TWILIO_ACCOUNT_SID"]
TWILIO_AUTH_TOKEN      = settings["TWILIO_AUTH_TOKEN"]
TWILIO_MSG_SVC_ID      = settings["TWILIO_MSG_SVC_ID"]
CLICKSEND_USERNAME     = settings["CLICKSEND_USERNAME"]
CLICKSEND_PASSWORD     = settings["CLICKSEND_PASSWORD"]

LOG_FILE, TEMP_FILE = resolve_frame_paths(LOG_FILE, TEMP_FILE)

from pictureframe.collage_state import NO_COLLAGE, THREE_COLLAGE, advance_slot

START_WEBSERVER    = (WEB_DIR and os.path.exists(WEB_DIR))


lux_temp = create_sensor(LuxTemp, TEMP_FILE)


logger=None


def printEvent(e):
    logger.debug("keysym=%s, keycode=%s, e.keycode=%s", str(e.keysym),str(e.keycode),str(e.char))


_exception_reporter = ExceptionReporter(deduplicate=True, repeat_interval=300)
_runtime_health = RuntimeHealthMonitor()
_worker_health = WorkerHealthMonitor()


def logException(e, additional=None, pushOver=True):
    _exception_reporter.report(e, logger=logger, hostname=HOSTNAME,
                               filename=__file__, additional=additional,
                               notify=pushOver)


# decorator to reset the count down timer
def resetTS(func):
    def resetTSInner(self, *args, **kwargs):
        self.resetRestartTS()
        return func(self, *args, **kwargs)
    return resetTSInner

# decorator to stop the animation
def stopAnimation(func):
    def stopAnimationInner(self, *args, **kwargs):
        self.setAnimation(False)
        self.cancelCollage()
        return func(self, *args, **kwargs)
    return stopAnimationInner


def remainingSecs(start,now):
    try:
        if start:
            return str(int(WAIT_SECS-(now-start)))
    except Exception as e:
        logException(e,f"WAIT_SECS={WAIT_SECS}:now={now}:start={start}")
    return "0"


class Display():
    showZoomPoint = False
    showFaceBox = False
    _debugOverlayVisible = False

    def _clearDebugOverlay(self):
        if self._debugOverlayVisible:
            self.canvas.delete(debug_overlay.TAG)
            self._debugOverlayVisible = False

    def _refreshDebugOverlay(self):
        self._clearDebugOverlay()
        if (self.showZoomPoint or self.showFaceBox) and (
                self.transitionId == 0 and self.haveCurrentImage()):
            images = self.currentImages if self.collage["count"] >= 0 else self.currentImages[-1:]
            for info in images:
                if debug_overlay.draw(self.canvas, info,
                                      zoom=self.showZoomPoint, faces=self.showFaceBox):
                    self._debugOverlayVisible = True

    def setDebugOverlay(self, zoom, faces):
        self.showZoomPoint = zoom
        self.showFaceBox = faces
        self._refreshDebugOverlay()

    def writeToWebServer(self, msg=None):
        try:
            return web_server.write_message(getattr(self.webServerProcess, 'stdin', None), msg)
        except Exception as e:
            logException(e)
            return False

    def resetRestartTS(self, e=None):
        self.restartTS = time.time()
        self.writeToWebServer(f"i:start={int(self.restartTS)}\n")

    def showAbout(self):
        self.resetRestartTS()
        dialog = getattr(self, "_about_dialog", None)
        if dialog is not None and dialog.winfo_exists():
            dialog.lift()
            return
        started = START_DATE.strftime("%b %-d, %Y at %I:%M:%S %p")
        uptime = str(datetime.now() - START_DATE).split(".", 1)[0]
        version = APP_VERSION.removeprefix("Version ")
        self._about_dialog = AboutDialog(
            self.root, f"Version: {version}\n\nStarted on {started}\nUp for {uptime}",
            font=gui_menus.HELP_MENU_FONT)

    def __init__(self,
                 rootPassed,
                 w=400, h=400,
                 px=10, py=10,
                 animate=True,
                 webServerProcess=None):

        self._initializeRuntime(w, h, animate, webServerProcess)
        self._configureRoot(rootPassed)
        self._initializeWeatherState()
        self._buildDisplayWidgets(rootPassed)
        self._finishInitialization(animate)

    def _initializeRuntime(self, w, h, animate, webServerProcess):
        """Initialize application state before constructing widgets."""
        self.varLock = threading.RLock()
        self.guiRequests = SimpleQueue()
        self.brightnessNight = [ BRIGHTNESS_NIGHT_START, BRIGHTNESS_NIGHT_END ]
        self.repeatsNight    = [ REPEATS_NIGHT_START, REPEATS_NIGHT_END ]
        self.repeatsWeekday  = [ REPEATS_WEEKDAY_START, REPEATS_WEEKDAY_END ]
        self.homeToday       = DEFAULT_HOME_TODAY

        self.webServerProcessRestartCount = 0
        self.firstCheckWebServer = True
        self.webCheckLock = threading.Lock()
        self.weatherRebootCount = WEATHER_REBOOT_LIMIT
        self.lastInsideTemp = 0
        self.rootMenuShown = None
        self.rootMenu = None
        self.rootEmptyMenu = None

        self.currentImageData   = None
        self.showingThisDay     = False
        self.nextImageData      = None
        self.nextShowingThisDay = False

        (self.width, self.height) = w, h
        self.job=None
        self._catalog_busy_since = None
        self._catalog_busy_alerted = False
        self.menuJob=None
        self.sendTextJob=None
        self.insideTempExceptionCount = 0
        self.brightnessExceptionCount = 0
        self.lastBrightness=BRIGHTNESS_DAY
        self.lastTextColor=TEXT_COLOR_DAY
        self.lastBorderColor=BORDER_COLOR_DAY
        self.lastSaved = None
        self.currentImages = []

        self.collage = NO_COLLAGE.copy()
        self.allowCollage = bool(ALLOW_COLLAGE)
        self.webServerProcess = webServerProcess

        self.threadQuit = False
        picturesDB5.THREAD_QUIT = False
        self.workerStopEvent = threading.Event()
        self.imageThreadEvent = threading.Event()
        self.imageThreadEvent.set()
        self.imageThread = None
        self.exportThread = None
        self.webCheckThread = None

        self.idToDelete = None
        self.animationMenu = None
        self.repeatsMenu = None
        self.imageMenu = None
        self.textMenu = None
        self.lastTextNumber = TEXT_RECIPIENTS.get(TEXT_DEFAULT_RECIPIENT)
        self.lastTextName = TEXT_DEFAULT_RECIPIENT
        self.viewDuration=VIEW_DURATION # seconds
        self.viewStartTS=0
        self.transitionId=0
        self.transitionImage=None
        self.restartTS=None
        self.paintCount=-2
        self.showTime = SHOW_TIME
        self.configuredAnimationDuration = ANIMATION_DURATION # milliseconds
        self.animationDuration = self.configuredAnimationDuration
        self.animate = animate

    def _configureRoot(self, rootPassed):
        self.root = rootPassed
        self.root.title('Picture Frame')
        self.root.geometry("%dx%d+%d+%d" % (self.root.winfo_screenwidth(),
                                            self.root.winfo_screenheight()-50,
                                            self.root.winfo_rootx(),
                                            self.root.winfo_rooty()+50))

    def _initializeWeatherState(self):
        self.lastWeatherGet = time.time() -  24 * 60 * 60
        self.insideTempFloat= -1
        self.insideTempStr = "0.0"
        self.outsideTemp = 0
        self.minTemp = 0
        self.maxTemp = 0
        self.forecast = ""
        self.forecastIcon = None
        self.forecastIconBytes = None
        self.sunriseIcon = None
        self.sunsetIcon = None
        self.sunrise = None
        self.sunset = None
        self.imageNameFrame = None
        self.imageNameLabel = None
        self.textFrame = None
        self.textLabel = None
        self.people = {}
        self.groups = {}

        self.transitionSX = 0
        self.transitionSY = 0
        self.transitionSC = 0

    def _buildDisplayWidgets(self, rootPassed):
        pw = PanedWindow(rootPassed, orient=HORIZONTAL, background="black")
        self.screen = pw
        pw.pack(fill=BOTH, expand=YES)

        self.editFrame=Frame(pw,
                             border=0,
                             background="black",
                             highlightbackground=self.lastBorderColor,
                             highlightcolor=self.lastBorderColor,
                             highlightthickness=4,
                             cursor='none')

        self.canvas = Canvas(self.editFrame,
                             border=0,
                             highlightthickness=0,
                             width=.9*self.width,
                             height=self.height,
                             background="#000000")
        self.canvas.pack(side=TOP, fill=BOTH, expand=YES)

        # Keep photo status badges above the canvas without taking space from it.
        self.photoStatus = Frame(self.editFrame, background="black")

        self.canvas.update_idletasks()

        self.dateTimeFrame=Frame(pw,
                                 background="black",
                                 highlightbackground=self.lastBorderColor,
                                 highlightcolor=self.lastBorderColor,
                                 highlightthickness=4,
                                 cursor='none')
        topFrame = Frame(self.dateTimeFrame,
                         background="black")
        topFrame.pack(side=TOP,pady=PAD_Y,padx=8)
        self.timeLabel = Label(topFrame,
                               background="black",
                               foreground=self.lastTextColor,
                               font=("bold testament", 62),
                               text="00:00 ap")
        self.timeLabel.pack(side=TOP)

        self.sunriseIcon = self._brightnessIcon(self._solarIconPath("sunrise-6.gif"), 1.0)
        self.sunriseLabel = Label(topFrame,
                                  background="black",
                                  foreground=self.lastTextColor,
                                  font=("bold testament", 20),
                                  text="00:00 ap",
                                  image=self.sunriseIcon,
                                  compound=LEFT)
        self.sunriseLabel.pack(side=LEFT)

        self.sunsetIcon = self._brightnessIcon(self._solarIconPath("sunset-6.gif"), 1.0)
        self.sunsetLabel = Label(topFrame,
                                 background="black",
                                 foreground=self.lastTextColor,
                                 font=("bold testament", 20),
                                 text="00:00 ap",
                                 image=self.sunsetIcon,
                                 compound=RIGHT)
        self.sunsetLabel.pack(side=RIGHT)

        centerFrame = Frame(self.dateTimeFrame,
                            background="black")
        centerFrame.pack(anchor=CENTER)
        self.dayLabel = Label(centerFrame,
                              background="black",
                              foreground=self.lastTextColor,
                              font=("bold testament", 46),
                              text="Xxxxxxday")
        self.dayLabel.pack(side=TOP)
        self.dateLabel = Label(centerFrame,
                               background="black",
                               foreground=self.lastTextColor,
                               font=("bold testament", 46),
                               text="Xxx 00 0000")
        self.dateLabel.pack(side=BOTTOM)
        f=tkFont.nametofont("TkDefaultFont")
        f.configure(weight='bold',size='46')

        bottomFrame = Frame(self.dateTimeFrame,
                            background="black")
        bottomFrame.pack(side=BOTTOM,pady=PAD_Y)

        if lux_temp.valid:
            insideFrame = Frame(bottomFrame,
                                background="black")
            insideFrame.pack(pady=(0,PAD_Y*1.5))
            self.insideTempLabel = Label(insideFrame,
                                         background="black",
                                         foreground=self.lastTextColor,
                                         font=("bold testament", INSIDE_TEMP_SIZE),
                                         text="00.0"+u"\u00B0")
            self.insideTempLabel.pack(side=RIGHT, padx=5)
            self.inLabel = Label(insideFrame,
                                 background="black",
                                 foreground=self.lastTextColor,
                                 font=("bold testament", int(INSIDE_TEMP_SIZE/2)),
                                 text="in")
            self.inLabel.pack(side=RIGHT, padx=5)

        self.minMaxLabel = Label(bottomFrame,
                                 background="black",
                                 foreground=self.lastTextColor,
                                 font=("bold testament", 20),
                                 text="00.0"+u"\u00B0"+"/00.0"+u"\u00B0")
        self.minMaxLabel.pack(fill=BOTH, expand=YES)
        outsideFrame = Frame(bottomFrame,
                             background="black")
        outsideFrame.pack(fill=BOTH, expand=YES)

        self.outsideTempLabel = Label(outsideFrame,
                                      background="black",
                                      foreground=self.lastTextColor,
                                      font=("bold testament", 62),
                                      text="00.0"+u"\u00B0")
        self.outsideTempLabel.pack(side=RIGHT, padx=10)
        self.outLabel = Label(outsideFrame,
                              background="black",
                              foreground=self.lastTextColor,
                              font=("bold testament", 20),
                              text="out")
        self.outLabel.pack(side=LEFT, padx=10)


        self.forecastLabel = Label(bottomFrame,
                                   background="black",
                                   foreground=self.lastTextColor,
                                   font=("bold testament", 30),
                                   text="Xxxxxxxx")
        self.forecastLabel.pack(fill=BOTH, expand=YES)
        self.forecastLabelIcon = Label(bottomFrame,
                                       background="black",
                                       foreground=self.lastTextColor,
                                       text="icon")
        self.forecastLabelIcon.pack(fill=BOTH, expand=YES)

        # Measure the entire panel, including its nested labels, icons and padding.
        self.dateTimeFrame.update_idletasks()
        minimum = int(INFO_PANE_WIDTH) if INFO_PANE_WIDTH is not None else 200
        self.dateTimeFrameWidth = max(minimum, self.dateTimeFrame.winfo_reqwidth())
        pw.add(self.editFrame, stretch="always")
        pw.add(self.dateTimeFrame, stretch="never", width=self.dateTimeFrameWidth,
               minsize=self.dateTimeFrameWidth, hide=not self.showTime)

    def _finishInitialization(self, animate):
        self.writeToWebServer(f"b:running={animate}\n")
        self.writeToWebServer("b:showState=True\n")
        self.writeToWebServer(f"s:imageHash={self.getLastSavedHash()}\n")
        self.writeToWebServer(f"i:index={self.getCurrentImageIndex()}\n")
        self.writeToWebServer(f"i:length={self.get_num_displayed()}\n")

        signal.signal(signal.SIGTERM, self.quit)
        signal.signal(signal.SIGINT, self.quit)
        signal.signal(signal.SIGQUIT, self.quit)

        self.copyNextToCurrentData()

    def startWorkers(self):
        """Start workers only after the display and menus are ready."""
        if self.threadQuit:
            return
        if self.imageThread is None:
            self.imageThread = application_lifecycle.start_worker("determineNextImage", self.determineNextImage)
        if self.exportThread is None:
            self.exportThread = application_lifecycle.start_worker("exportDB", self.exportDB)
        from pictureframe.sync_worker import start_application_worker
        start_application_worker(self, settings, HOSTNAME, FRAME_DB, logger)

    def haveCurrentImage(self):
        return len(self.currentImages)>0 and self.currentImages[-1]["original"] is not None

    def _imageField(self, field, index):
        try:
            return self.currentImages[index][field]
        except Exception as e:
            logException(e,f"index={index},size={len(self.currentImages)}")
            return None

    def currentImage(self,index=-1):
        return self._imageField("original", index)

    def currentResizedImage(self,index=-1):
        return self._imageField("resized", index)

    def getCurrentImageSize(self,index=-1):
        try:
            return self.currentImages[index]["original"].size
        except Exception as e:
            logException(e,f"index={index},size={len(self.currentImages)}", pushOver=False)
        return (0,0)

    def resizeCurrentImage(self,w,h,index=-1, *, crop=None):
        info = self.currentImages[index]
        size = int(w), int(h)
        if info["resized"].size != size or info.get("faceCrop") != crop or min(size) <= 10:
            if crop is None:
                resized = image_processing.resize_for_display(info["original"], w, h)
            else:
                resized = info["original"].resize(size, Image.Resampling.BILINEAR, box=crop)
            if resized is not info["resized"]:
                image_transitions.clear_prepared(self)
                info.pop("canvasSource", None)
            info["resized"] = resized
            info["faceCrop"] = crop

    _forceCollage = False
    _threePhotoRequest = None
    _threePhotoRows = None
    _retryThreePhotoStart = False

    def setAllowCollage(self, allowed):
        """Control future automatic collages without interrupting the current one."""
        self.allowCollage = allowed
        if self.animationMenu is not None:
            self.animationMenu.entryconfigure(8, label=f"Allow Collage: {'Yes' if allowed else 'No'}")

    def toggleCollage(self):
        self.setAllowCollage(not self.allowCollage)

    def forceCollage(self, *, layout=True):
        """Request a one-off collage, even when automatic collages are disabled."""
        self.cancelCollage()
        self.setAnimation(True)
        self._forceCollage = layout
        self.viewStartTS = 0
        logger.info("Collage requested manually")

    def cancelCollage(self):
        self._clearDebugOverlay()
        image_transitions.clear_prepared(self)
        with self.varLock:
            self._forceCollage = False
            self._threePhotoRequest = self._threePhotoRows = None
            self._retryThreePhotoStart = False
            was_active = self.collage.get("count", -1) >= 0
            self.collage = NO_COLLAGE.copy()
        if was_active:
            logger.info("Collage cancelled")
        if self.currentImages:
            lastInfo = self.currentImages[-1]
            self._removeCanvasImages(self.currentImages, "Unable to remove collage canvas image",
                                     keep_last=True)
            self.currentImages = [ lastInfo ]

    def _removeCanvasImages(self, images, message, *, keep_last=False):
        """Delete canvas items independently, preserving the final ID when requested."""
        last = images[-1] if keep_last else None
        for info in images:
            try:
                display_presentation.remove_photo_date_badge(self.canvas, info)
                if not keep_last or info["canvasID"] != last["canvasID"]:
                    self.canvas.delete(info["canvasID"])
            except Exception:
                logger.debug(message)

    def createCanvasImages(self,x,y,w,h):
        try:
            display_presentation.render_canvas_images(
                x, y, w, h, collage=self.collage, images=self.currentImages,
                resize=self.setImage, publish=self._updateCanvasImage,
                report_exception=logException, log_error=logger.error)
            self._refreshDebugOverlay()
        except Exception as e:
            logException(e)

    def _updateCanvasImage(self, i, xx, yy, anchor, *, clip=None):
        info = self.currentImages[i]
        display_presentation.publish_canvas_image(
            self.canvas, info, xx, yy, anchor, ImageTk.PhotoImage, clip=clip)
        if info.get("dateText"):
            display_presentation.place_photo_date_badge(self.canvas, info, info["dateText"])

    def addCurrentImage(self,image):
        image_transitions.clear_prepared(self)
        self.currentImages.append({"original": image, "resized": image})
        try:
            if self.setImage(self.canvas.winfo_width(),self.canvas.winfo_height()) is False:
                raise RuntimeError("Image preparation failed")
        except Exception:
            self.currentImages.pop()
            raise

    def cleanAddCurrentImage(self,image):
        previous = self.currentImages
        self.currentImages = []
        try:
            self.addCurrentImage(image)
        except Exception:
            self.currentImages = previous
            raise
        self._clearDebugOverlay()
        if self.animate and self.collage['count'] < 0 and image_transitions.retain_outgoing(self, previous):
            for info in previous:
                display_presentation.remove_photo_date_badge(self.canvas, info)
        else:
            self._removeCanvasImages(previous, "Unable to remove previous canvas image")
        with self.varLock:
            self.showingThisDay = False

    def replaceCurrentImage(self,image):
        self._clearDebugOverlay()
        image_transitions.clear_prepared(self)
        if self.haveCurrentImage():
            info = self.currentImages[-1]
            info.pop("canvasSource", None)
            info.pop("debugFaceBounds", None)
            info.pop("faceBounds", None)
            info["original"] = image
            info["resized"] = image
            self.setImage(self.canvas.winfo_width(),self.canvas.winfo_height())
        else:
            self.addCurrentImage(image)

    def checkWebServer(self):
        if self.threadQuit or not START_WEBSERVER or not self.webCheckLock.acquire(blocking=False):
            return
        try:
            self.webCheckThread = application_lifecycle.start_worker("checkWebServer", self._runWebCheck)
        except BaseException:
            self.webCheckLock.release()
            raise

    def _runWebCheck(self):
        try:
            if not self.threadQuit:
                self.checkWebServerFunc()
        finally:
            self.webCheckLock.release()

    def checkWebServerFunc(self):
        if START_WEBSERVER:
            try:
                healthy = web_server.server_healthy()
            except Exception:
                healthy = False
            if self.threadQuit:
                return
            if healthy:
                self.webServerProcessRestartCount = 0
            elif self.webServerProcessRestartCount <= 3:
                logger.info("restarting webserver")
                self.webServerProcessRestartCount += 1
                if not self.writeToWebServer("restart\n"):
                    logger.warning("Webserver restart request could not be delivered; communication pipe unavailable")
            else:
                try:
                    push_notifications.push_message(f"{HOSTNAME} frame webserver having problems restarting")
                finally:
                    self._dispatchGui(self.reboot)

    def setInsideTemp(self):
        now = time.time()
        if lux_temp.valid and self.lastInsideTemp + 60 < now :
            try:
                tempFloat = lux_temp.get_temperature_fahrenheit()
                if self.insideTempFloat < 0:
                    self.insideTempFloat = tempFloat
                self.insideTempFloat = ( self.insideTempFloat + tempFloat ) / 2
                add_temp(self.insideTempFloat)
                self.insideTempStr = "{0:.1f}".format(self.insideTempFloat)
                self.insideTempLabel['text'] = str(self.insideTempStr)+u"\u00B0"
                self.lastInsideTemp = now
                self.insideTempExceptionCount = 0
            except Exception as e:
                self.insideTempExceptionCount += 1
                if self.insideTempExceptionCount == 3 :
                    logException(e)

    @resetTS
    def importDB(self):
        from pictureframe.sync_interlock import legacy_access
        with legacy_access() as allowed:
            if not allowed:
                return
            try:
                importDB = os.path.join(IMPORT_DIR,HOSTNAME+os.path.basename(FRAME_DB))
                if os.path.exists(importDB):
                    picturesDB5.restore_catalog(importDB,FRAME_DB)
            except Exception as e:
                logException(e)

    @resetTS
    def exportDB(self):
        from pictureframe.sync_interlock import legacy_access
        with legacy_access() as allowed:
            if not allowed:
                return
            try:
                exportDB = os.path.join(IMPORT_DIR,HOSTNAME+os.path.basename(FRAME_DB))
                picturesDB5.copy(FRAME_DB,exportDB)
            except Exception as e:
                logException(e)

    def _stop_display(self, message, *, command=None, quit_gui=True):
        # Check authorization before changing worker or GUI state. Do not hold
        # the display lock while waiting for sudo. Recheck under the lock below.
        if command and (self.threadQuit or not application_lifecycle.run_power_command(
                command, logException, authorize=True)):
            return False
        with self.varLock:
            if self.threadQuit:
                return False
            application_lifecycle.stop_workers(self, picturesDB5)
        cleanup_failed = self._releaseDisplayResources(message, quit_gui)
        if not quit_gui and cleanup_failed:
            logger.error("Restart cancelled: worker or web server cleanup incomplete")
            try:
                application_lifecycle.cancel_poll(self)
            finally:
                self.root.quit()
            return False
        if command:
            return application_lifecycle.run_power_command(command, logException)
        return True

    def _releaseDisplayResources(self, message, quit_gui):
        """Attempt every cleanup action and report critical failures."""
        # Release local resources before potentially slow external notifications.
        actions = [(False, lambda: image_transitions.clear_prepared(self)),
                   (False, lambda: image_transitions.clear_outgoing(self))]
        if quit_gui:
            actions.extend(((False, lambda: application_lifecycle.cancel_poll(self)),
                            (False, self.root.quit)))
        from pictureframe.sync_worker import stop_application_worker
        actions.append((False, lambda: stop_application_worker(self)))
        actions.append((True, lambda: application_lifecycle.join_workers(self)))
        actions.append((True, lambda: picturesDB5.join_import_workers()))
        if START_WEBSERVER:
            actions.append((False, lambda: self.writeToWebServer("shutdown\n")))
        actions.append((True, lambda: application_lifecycle.terminate_server(self.webServerProcess)))
        actions.append((False, lambda: push_notifications.push_message(
            message if quit_gui or not cleanup_failed else
            f"{HOSTNAME} frame display restart cancelled: cleanup incomplete")))
        cleanup_failed = False
        for critical, action in actions:
            try:
                if action() is False and critical:
                    cleanup_failed = True
            except Exception as e:
                if critical:
                    cleanup_failed = True
                logException(e)
        return cleanup_failed

    def quit(self, signum=0, frame=None):
        self._stop_display(f"{HOSTNAME} frame display quitting: signum={signum} frame={frame}")

    def restart(self, signum=0, frame=None):
        if not self._stop_display(f"{HOSTNAME} frame display restarting", quit_gui=False):
            return
        argv = [sys.executable, os.path.abspath(__file__), *sys.argv[1:]]
        logger.info("____________restarting___________%s", argv)
        try:
            # Replace this process with the current interpreter and entry point.
            os.execvp(sys.executable, argv)  # nosec B606
        except OSError as e:
            # Workers have already stopped; do not leave a frozen GUI behind.
            logException(e)
            try:
                application_lifecycle.cancel_poll(self)
            finally:
                self.root.quit()

    def reboot(self, signum=0, frame=None):
        self._stop_display(f"{HOSTNAME} frame display rebooting",
                           command=("/sbin/reboot", "--no-wall", "now"))

    def shutdown(self, signum=0, frame=None):
        self._stop_display(f"{HOSTNAME} frame display shutting down",
                           command=("/sbin/shutdown", "--no-wall", "now"))

    def _growInfoPane(self):
        """Allow wider content without shifting the sash for shorter labels."""
        width = self.dateTimeFrame.winfo_reqwidth()
        if width > self.dateTimeFrameWidth:
            self.dateTimeFrameWidth = width
            self.screen.paneconfig(self.dateTimeFrame, width=width, minsize=width)

    def toggleTimeDisplay(self):
        if not self.showTime:
            # Geometry requests from hidden children settle at idle time.
            self.dateTimeFrame.update_idletasks()
            self._growInfoPane()
        self.showTime = not self.showTime
        self.screen.paneconfig(self.dateTimeFrame, hide=not self.showTime)

    @startEnd
    def redraw(self):
        if self.transitionId > 0:
            self.transition()
        elif self.stepAnimation():
            self.paint()

    @staticmethod
    def _setLabelText(label, text):
        display_presentation.set_label_text(label, text)

    @startEnd
    def paint(self):
        image_transitions.clear_prepared(self)
        if self.animate:
            self.paintCount += 2

        sc     = self.canvas
        width  = float(sc.winfo_width()+self.paintCount)
        height = float(sc.winfo_height()+self.paintCount)

        if width>10 and height>10 and self.haveCurrentImage():
            image_transitions.cancel_scene_transition(self)
            self.createCanvasImages((width-self.paintCount)/2,
                                    (height-self.paintCount)/2,
                                    width, height)
            image_transitions.clear_outgoing(self)

            if self.idToDelete is not None:
                sc.delete(self.idToDelete)
                self.idToDelete = None
                self.transitionImage = None
                self.animationDuration = self.configuredAnimationDuration

            sc.update_idletasks()

        # The previous paint's text changes have now propagated through Tk.
        # Avoid flushing the idle queue or moving the sash on every animation step.
        if self.showTime:
            self._growInfoPane()

        self._paintInformation()

    def _paintInformation(self):
        """Refresh labels without unnecessary Tk writes."""
        # update time/etc
        self._setLabelText(self.timeLabel, re.sub("^0","",time.strftime("%I:%M%p")).lower())
        self._setLabelText(self.dayLabel, time.strftime("%A"))
        self._setLabelText(self.dateLabel, re.sub(" 0"," ",time.strftime("%b %d %Y")))
        self.setInsideTemp()
        self._setLabelText(self.outsideTempLabel, str(self.outsideTemp)+u"\u00B0")
        self._setLabelText(self.forecastLabel, self.forecast)
        if (self.forecastIcon is not None and
                str(self.forecastLabelIcon['image']) != str(self.forecastIcon)):
            self.forecastLabelIcon['image'] = self.forecastIcon
        self._setLabelText(self.minMaxLabel, str(self.minTemp)+u"\u00B0"+"/"+str(self.maxTemp)+u"\u00B0")
        if self.sunrise is not None:
            self._setLabelText(self.sunriseLabel, re.sub("^0","",
                                               time.strftime("%I:%M%p",self.sunrise)).lower())
        if self.sunset is not None:
            self._setLabelText(self.sunsetLabel, re.sub("^0","",time.strftime("%I:%M%p",self.sunset)).lower())

    @staticmethod
    def _solarIconPath(filename):
        override = os.path.join(ICON_DIR, filename)
        if os.path.isfile(override):
            return override
        return os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets", filename)

    @staticmethod
    def _brightnessIcon(path, brightness):
        with Image.open(path) as source:
            with source.convert("RGBA") as rgba:
                if brightness == 1.0:
                    return ImageTk.PhotoImage(rgba)
                with ImageEnhance.Brightness(rgba).enhance(brightness) as adjusted:
                    return ImageTk.PhotoImage(adjusted)

    def _updateBrightnessWidgets(self, brightness, textColor, borderColor):
        self.sunsetIcon = self._brightnessIcon(self._solarIconPath("sunset-6.gif"), brightness)
        self.sunsetLabel['image'] = self.sunsetIcon

        self.sunriseIcon = self._brightnessIcon(self._solarIconPath("sunrise-6.gif"), brightness)
        self.sunriseLabel['image'] = self.sunriseIcon

        if self.forecastIconBytes is not None:
            with BytesIO(self.forecastIconBytes) as stream:
                self.forecastIcon = self._brightnessIcon(stream, brightness)
            self.forecastLabelIcon['image'] = self.forecastIcon

        for attrName in vars(self):
            if re.match(".*Label.*",attrName):
                self._configureBrightnessWidget(attrName, foreground=textColor)
            if re.match(".*Frame$",attrName):
                self._configureBrightnessWidget(
                    attrName, highlightbackground=borderColor,
                    highlightcolor=borderColor)

    def _configureBrightnessWidget(self, attrName, **options):
        attr = getattr(self, attrName)
        if attr:
            try:
                attr.config(**options)
            except Exception as e:
                logException(e, f"attr={attrName}")

    def _clockBrightness(self, day, evening, night):
        nowTuple = timezone("UTC").localize(datetime.now()).timetuple()
        if self.sunset is not None and self.animate:
            return clock_brightness(nowTuple, self.sunset, self.brightnessNight,
                                    day, evening, night)
        return day

    def _selectBrightness(self, day, evening, night):
        if lux_temp.valid:
            lux = lux_temp.get_lux()
            add_lux(lux)
            return ambient_brightness(lux, LUX_NIGHT, LUX_EVENING,
                                      day, evening, night)
        return self._clockBrightness(day, evening, night)

    def getBrightness(self):
        day = (BRIGHTNESS_DAY, TEXT_COLOR_DAY, BORDER_COLOR_DAY)
        night = (BRIGHTNESS_NIGHT, TEXT_COLOR_NIGHT, BORDER_COLOR_NIGHT)
        evening = (BRIGHTNESS_EVENING, TEXT_COLOR_EVENING, BORDER_COLOR_EVENING)

        try:
            brightness, textColor, borderColor = self._selectBrightness(day, evening, night)

            if ( self.showTime and (brightness != self.lastBrightness or
                 self.lastTextColor != textColor or
                 self.lastBorderColor != borderColor or
                 not self.animate) ):

                self._updateBrightnessWidgets(brightness, textColor, borderColor)

        except Exception as e:
            self.brightnessExceptionCount += 1
            if self.brightnessExceptionCount > 3 :
                logException(e)
            brightness, textColor, borderColor = day


        self.lastBrightness  = brightness
        self.lastTextColor   = textColor
        self.lastBorderColor = borderColor

        return self.lastBrightness

    def processQueue(self):
        # Drain a bounded batch so rapid web commands do not wait for
        # separate GUI polling cycles, especially while animation is paused.
        for _ in range(8):
            if self.threadQuit:
                break
            try:
                func = web_server.read_message(getattr(self.webServerProcess, 'stdout', None))
                if not func:
                    break
                self.webServerProcessRestartCount = 0
                command_id, _, func = func.rpartition("\t")
                logger.info("Web command %s executing %s", command_id, func.split("?", 1)[0])
                try:
                    self._dispatchWebCommand(func)
                except Exception:
                    logger.error("Web command %s dispatch failed", command_id)
                    raise
                logger.info("Web command %s dispatch returned", command_id)
            except Exception as e:
                logException(e)
                break

        try:
            error = web_server.read_message(getattr(self.webServerProcess, 'stderr', None))
            if error:
                logger.error(error)
        except Exception as e:
            logException(e)

    def _dispatchWebCommand(self, func):
        commands = {
            "/stop": ("setAnimation", (False,)),
            "/noop": ("setAnimation", (False,)),
            "/first": ("home", ()),
            "/previous": ("prior", ()),
            "/next": ("next", ()),
            "/last": ("end", ()),
            "/r90": ("rotateM90", ()),
            "/rm90": ("rotate90", ()),
            "/r180": ("rotate180", ()),
            "/importDB": ("importDB", ()),
            "/exportDB": ("exportDB", ()),
            "/review": ("reviewDoNotShowImages", ()),
            "/reboot": ("reboot", ()),
            "/shutdown": ("shutdown", ()),
        }
        if func in commands:
            method, args = commands[func]
            getattr(self, method)(*args)
        elif func == "/start":
            if picturesDB5.is_in_review() and not picturesDB5.is_in_text_review():
                self.reviewDoNotShowImages()
            self.setAnimation(True)
        elif func in ("/doNotShow", "/show"):
            logger.info("From web server: %s", func)
            self.toggleShow()
        elif func == "/restart":
            push_notifications.push_message(f"{HOSTNAME} frame display queue restart")
            self.restart()
        elif func.startswith("/selectGroup"):
            grp = parse_qs(urlsplit(func).query).get('group', [''])[0]
            self.people["Any"]["var"].set(grp)
            self.assignGroup()
        elif func.startswith("/selectPerson"):
            per = parse_qs(urlsplit(func).query).get('person', [''])[0]
            self.people[per]["var"].set(True)
            self.assign_people()

    @startEnd
    def _refreshWeather(self, now):
        """Refresh weather when due and handle retrieval failures."""
        try:
            if self.showTime and (self.lastWeatherGet is None or now - self.lastWeatherGet > 15 * 60):
                update_enviro_display()
                self.lastWeatherGet=time.time()
                weather = weather_service.fetch_weather(
                    api_key=settings["WEATHER_API_KEY"],
                    latitude=settings["WEATHER_LATITUDE"],
                    longitude=settings["WEATHER_LONGITUDE"],
                    units=settings["WEATHER_UNITS"])
                self.outsideTemp = weather.outside_temp
                self.minTemp = weather.min_temp
                self.maxTemp = weather.max_temp
                self.forecast = weather.description
                self.sunrise = weather.sunrise
                self.sunset = weather.sunset
                png = weather_service.fetch_icon(weather.icon)
                brightness = self.getBrightness()
                if png != self.forecastIconBytes or self.forecastIcon is None:
                    with BytesIO(png) as stream:
                        self.forecastIcon = self._brightnessIcon(stream, brightness)
                    self.forecastIconBytes = png
                if not self.firstCheckWebServer:
                    self.checkWebServer()
                self.firstCheckWebServer = False
                # Cache the weather icon on disk.
                weather_service.save_icon(ICON_DIR + weather.icon + ".png", png)
                self.weatherRebootCount = WEATHER_REBOOT_LIMIT
        except Exception as e:
            logException(e, additional="Weather refresh failed", pushOver=False)
            if self.weatherRebootCount == 0 :
                # Reboot after repeated weather failures; connectivity may be lost.
                try:
                    push_notifications.push_message(f"{HOSTNAME} Too many errors trying to get weather information")
                except Exception:
                    logger.warning("Unable to send weather failure notification")
                finally:
                    self.reboot()
            self.weatherRebootCount -= 1


    def _resumeAfterInactivity(self, now):
        """Restore normal display operation after the inactivity timeout."""
        if self.restartTS is not None and (now-self.restartTS) > WAIT_SECS:
            dialog = getattr(self, "_about_dialog", None)
            if dialog is not None and dialog.winfo_exists():
                dialog.destroy()
            self._about_dialog = None

            if not self.animate and self.openImage():
                self.paint()
                self.setAnimation(True)

            if picturesDB5.is_in_review() and not picturesDB5.is_in_text_review():
                self.reviewDoNotShowImages()

            self.setMenu(False)


    def _dispatchGui(self, callback, *, wait=False):
        """Queue GUI work without calling Tcl from a worker thread."""
        if self.threadQuit:
            return False
        if threading.current_thread() is threading.main_thread():
            callback()
            return True
        done = threading.Event()
        errors = []
        def run():
            try:
                callback()
            except Exception as exc:
                errors.append(exc)
                if not wait:
                    logException(exc)
            finally:
                done.set()
        self.guiRequests.put(run)
        if wait:
            while not done.wait(0.1):
                if self.threadQuit:
                    return False
            if errors:
                raise errors[0]
        return True

    def _drainGuiRequests(self):
        requests = getattr(self, "guiRequests", None)
        if requests is None:
            return
        # Bound each batch so queued work cannot monopolize the Tk event loop.
        for _ in range(32):
            if self.threadQuit:
                break
            try:
                callback = requests.get_nowait()
            except Empty:
                break
            callback()

    def poll(self):
        if self.threadQuit:
            return
        token = picturesDB5.display_handles_catalog_locks.set(True)
        try:
            if self.job is not None:
                self.root.after_cancel(self.job)
                self.job=None

            self._drainGuiRequests()
            if self.threadQuit:
                return
            self.processQueue()
            if self.threadQuit:
                return

            self._pollDisplayUpdates()
            if self._catalog_busy_since is not None:
                picturesDB5.check_catalog_readable(FRAME_DB)
                logger.info("Photo catalog is available again. Slideshow updates resumed.")
                self._catalog_busy_since = None
                self._catalog_busy_alerted = False

        except Exception as e:
            if picturesDB5.is_catalog_locked(e):
                self._reportCatalogLock(e)
            else:
                logException(e)
        finally:
            picturesDB5.display_handles_catalog_locks.reset(token)
            if not self.threadQuit:
                try:
                    self.job = self.root.after(self.animationDuration+1, self.poll)
                except Exception as e:
                    logException(e)

    def _reportCatalogLock(self, error):
        now = time.monotonic()
        if self._catalog_busy_since is None:
            self._catalog_busy_since = now
            logger.warning("Photo catalog is temporarily busy. The slideshow will retry automatically.")
        elif now - self._catalog_busy_since >= 30 and not self._catalog_busy_alerted:
            self._catalog_busy_alerted = True
            logException(error, additional="Photo catalog still busy after 30 seconds")

    def _catalogDisplayAction(self, action):
        """Let independent display work proceed when one catalog action is busy."""
        try:
            return action()
        except Exception as error:
            if not picturesDB5.is_catalog_locked(error):
                raise
            self._reportCatalogLock(error)
            return None

    def _pollDisplayUpdates(self):
        if self.animate:
            self._catalogDisplayAction(self.redraw)

        now = time.time()
        if self.imageNameFrame and self.imageNameLabel:
            self._catalogDisplayAction(
                lambda: self._setLabelText(self.imageNameLabel, self.getCurrentImageText()))

        _runtime_health.sample(logger)
        _worker_health.sample(getattr(self, "imageThread", None), logger)
        _worker_health.sample_progress(self.imageThreadEvent.is_set(), logger)
        self._refreshWeather(now)
        self._resumeAfterInactivity(now)

    @startEnd
    def transition(self):
        self._clearDebugOverlay()
        image_transitions.transition(self, steps=NEW_IMAGE_STEPS,
                                   view_duration=VIEW_DURATION,
                                   log_exception=logException)

    def _advanceCollage(self):
        """Prepare the next collage slot, restoring state if loading fails."""
        with self.varLock:
            previous_collage = self.collage.copy()
            previous_force = self._forceCollage
            if self._retryThreePhotoStart:
                self.collage = THREE_COLLAGE.copy()
                self._forceCollage = False
            else:
                self.collage, self._forceCollage = advance_slot(
                    self.collage, self._forceCollage, self.allowCollage,
                    secrets.randbelow, logger.info)

        try:
            loaded = self.getNextImage()
        except Exception as error:
            if not picturesDB5.is_catalog_locked(error):
                raise
            self._reportCatalogLock(error)
            loaded = False
        if loaded is False:
            if self._threePhotoRows == []:
                self.cancelCollage()
                self.viewStartTS = time.time()
                return False
            with self.varLock:
                # The worker still owes us the first slot. Keep the same
                # random choice while the display retries the load.
                self._retryThreePhotoStart = (
                    isinstance(previous_force, bool) and previous_collage['count'] <= 0
                    and self.collage == THREE_COLLAGE
                )
                self.collage = previous_collage
                self._forceCollage = previous_force
            logger.info("Image unavailable; retrying without advancing collage")
            return False
        self._retryThreePhotoStart = False
        return True

    @startEnd
    def stepAnimation(self):
        elapsed = time.time() - self.viewStartTS
        imageAvailable = self.haveCurrentImage()
        # Keep the current image until its viewing interval has elapsed.
        if imageAvailable and elapsed <= self.viewDuration:
            return True

        # Do not consume a collage slot while the next image is pending.
        if self.imageThreadEvent.is_set():
            return True
        if not self._advanceCollage():
            return True

        count = self.collage['count']
        self.viewDuration = 1 if count > 0 else VIEW_DURATION
        if count < 0:
            self.transition()
            return False
        return True

    @startEnd
    def setImage(self,width,height,index=-1, *, face_viewport=None):
        try:
            (imageWidth, imageHeight)=self.getCurrentImageSize(index)
            size = image_processing.fit_size(imageWidth, imageHeight, width, height)
            if size is not None:
                if face_viewport is None:
                    self.resizeCurrentImage(*size, index)
                else:
                    visible, crop = face_zoom.face_crop(
                        (imageWidth, imageHeight), size, face_viewport, self.currentImages[index]["faceBounds"],
                    )
                    self.resizeCurrentImage(*visible, index, crop=crop)
        except Exception as e:
            logException(e,f"setImage(width={width},height={height},index={index}) of size=#{len(self.currentImages)}")
            return False
        return True

    def isHomeToday(self, nowDT = None):
        # always use the shorter after time
        # when showing this day
        if self.isShowingThisDay() :
            return False

        if nowDT is None:
            nowDT = datetime.now()

        home = self.homeToday
        if home:
            return home
        return photo_selection.home_repeat_window(nowDT, self.repeatsNight, self.repeatsWeekday)

    def showCurrentImage(self):
        if not self.openImage():
            return False
        if not self.animate:
            self.paint()

        self.writeToWebServer(f"b:showState={self.isCurrentImageShown()}\n")
        try:
            self.writeToWebServer(f"i:index={self.getCurrentImageIndex()}\n")
            self.writeToWebServer(f"i:length={self.get_num_displayed()}\n")
        except Exception as error:
            if not picturesDB5.is_catalog_locked(error):
                raise
            # The image is already accepted; a stale count must not undo it.
            self._reportCatalogLock(error)
        return True

    def getNextImage(self):
        if self.threadQuit:
            return False
        if self.imageThreadEvent.is_set():
            return False

        count = self.collage['count']
        if self.collage['numImages'] == 3 and count >= 0:
            return self._loadNextThreePhotoSlot(count)

        self.copyNextToCurrentData()
        self.imageThreadEvent.set()

        # At the end of a collage, wait for a fresh image so the last
        # collage image is not repeated as a single image.
        if self.collage["count"] == -1 and self.collage["numImages"] != 1:
            deadline = time.monotonic() + 1.0
            while self.imageThreadEvent.is_set() and not self.threadQuit:
                if time.monotonic() >= deadline:
                    logger.warning("Next image selection delayed; displaying prepared image")
                    break
                self._drainGuiRequests()
                time.sleep(0.1)

        if self.threadQuit:
            return False
        loaded = self.showCurrentImage()
        self.paintCount = -2
        return loaded

    def _loadNextThreePhotoSlot(self, count):
        with self.varLock:
            if self._threePhotoRows is None:
                self._threePhotoRequest = (object(), count + 1)
                self.imageThreadEvent.set()
                return False
            if not self._threePhotoRows:
                return False
            row = self._threePhotoRows[0]
        previous = self.getCurrentImageData()
        previous_anniversary = self.isShowingThisDay()
        self.setCurrentImageData(row, False)
        try:
            self.update_last_shown_ts(datetime.now())
        except Exception as error:
            if picturesDB5.is_catalog_locked(error):
                self.setCurrentImageData(previous, previous_anniversary)
            raise
        if not self.showCurrentImage():
            with self.varLock:
                self._threePhotoRows = None
            return False
        self.paintCount = -2
        with self.varLock:
            self._threePhotoRows.pop(0)
            if count == 0:
                self._threePhotoRows = None
                self.imageThreadEvent.set()
        return True

    def _prepareThreePhotoRows(self, request, older):
        unavailable = set(self._unavailablePaths())
        rows = picturesDB5.get_older_than(FRAME_DB, older)

        def orientation_for(row):
            dimensions = (row['width'], row['height']) if 'width' in row.keys() else None
            return photo_selection.displayed_orientation(
                os.path.join(LOCAL_DIR, row['path']), row['rotation'], dimensions,
                manual_mirror=row['rotation_mirror'] if 'rotation_mirror' in row.keys() else None)

        def eligible():
            for row in rows:
                if self._threePhotoRequest is not request or self.threadQuit:
                    break
                if row['path'] not in unavailable:
                    yield row
        chosen = photo_selection.choose_three_photo_rows(
            eligible(), orientation_for, request[1], _worker_health.heartbeat)
        with self.varLock:
            if self._threePhotoRequest is request:
                self._threePhotoRequest = None
                self._threePhotoRows = chosen
                self.imageThreadEvent.clear()

    def _selectAnniversaryImage(self, now, older):
        return photo_selection.select_anniversary(now, older, picturesDB5.get_this_day, FRAME_DB)

    def _resetPeopleGroup(self):
        self.people["Any"]["var"].set("Any")
        self.assignGroup()

    def _selectRegularImage(self, older):
        row, name = picturesDB5.choose_older_than(FRAME_DB, older, photo_selection.regular_offset)
        if row is None:
            try:
                if not self._dispatchGui(self._resetPeopleGroup, wait=True):
                    return row, name
                row, name = picturesDB5.choose_older_than(FRAME_DB, older, photo_selection.regular_offset)
            except Exception as e:
                logException(e)
        return row, name

    def _anniversaryCollageActive(self):
        """Read image and collage state together under the shared lock."""
        with self.varLock:
            return (self.isShowingThisDay() and self.collage['numImages'] > 1
                    and self.collage['count'] >= 0)

    def determineNextImage(self):
        retry_delay = 0.1
        while True:
            self.imageThreadEvent.wait()
            if self.threadQuit:
                break
            _worker_health.heartbeat()
            now = datetime.now()
            older = now - timedelta(hours=3)
            token = picturesDB5.display_handles_catalog_locks.set(True)
            try:
                with self.varLock:
                    request = self._threePhotoRequest
                if request is not None:
                    self._prepareThreePhotoRows(request, older)
                    retry_delay = 0.1
                    continue
                chosen, showingThisDay = self._chooseNextImage(now, older)
                with self.varLock:
                    if self.threadQuit:
                        break
                    if chosen:
                        self.setNextImageData(chosen, showingThisDay)
                        self.imageThreadEvent.clear()
                if chosen:
                    retry_delay = 0.1
                    continue
            except Exception as e:
                if picturesDB5.is_catalog_locked(e):
                    self._dispatchGui(lambda error=e: self._reportCatalogLock(error))
                else:
                    logException(e)
            finally:
                picturesDB5.display_handles_catalog_locks.reset(token)
            # Back off on empty selections and errors, but wake immediately on shutdown.
            if self.workerStopEvent.wait(retry_delay):
                break
            retry_delay = min(retry_delay * 2, 2.0)

    def _chooseNextImage(self, now, older):
        chance = secrets.randbelow(100)
        chosen = None
        showingThisDay = False
        if self._anniversaryCollageActive() or chance < 15:
            chosen = self._selectAnniversaryImage(now, older)
            if chosen:
                showingThisDay = True
        if not chosen:
            chosen, _ = self._selectRegularImage(older)
        return chosen, showingThisDay

    def setNextImageData(self, row, showingThisDay):
        with self.varLock:
            self.nextImageData      = row
            self.nextShowingThisDay = showingThisDay

    def setCurrentImageData(self,row,showingThisDay):
        with self.varLock:
            self.currentImageData = row
            self.showingThisDay   = showingThisDay

    def copyNextToCurrentData(self):
        with self.varLock:
            previous = getattr(self, "currentImageData", None)
            previous_anniversary = getattr(self, "showingThisDay", False)
            self.currentImageData = self.nextImageData
            self.showingThisDay   = self.nextShowingThisDay
        try:
            self.update_last_shown_ts(datetime.now())
        except Exception as error:
            if picturesDB5.is_catalog_locked(error):
                self.setCurrentImageData(previous, previous_anniversary)
            raise

    def update_last_shown_ts(self,now):
        row = self.getCurrentImageData()
        if row:
            updated = picturesDB5.update_last_shown_ts(FRAME_DB, row["id"], now)
            with self.varLock:
                if self.currentImageData is row:
                    self.currentImageData = updated

    def getCurrentImageData(self):
        with self.varLock:
            return self.currentImageData

    def getLastSavedHash(self):
        with self.varLock:
            return imageHash(self.lastSaved)

    def _currentImageField(self, field, default):
        ci = self.getCurrentImageData()
        return ci[field] if ci else default

    def getCurrentImageId(self):
        return self._currentImageField("id", "")

    def getCurrentImagePath(self):
        return self._currentImageField("path", "")

    def _unavailablePaths(self):
        cache = getattr(self, "_failed_images", None)
        return () if cache is None else tuple(os.path.relpath(name, LOCAL_DIR) for name in cache.unavailable())

    def getCurrentImageIndex(self):
        ci = self.getCurrentImageData()
        if ci:
            return picturesDB5.get_shown_index(FRAME_DB, ci, self._unavailablePaths())
        return 0

    def get_num_displayed(self):
        return picturesDB5.get_num_displayed(FRAME_DB, self._unavailablePaths())

    def isShowingThisDay(self):
        with self.varLock:
            return self.showingThisDay

    def isCurrentImageShown(self):
        return self._currentImageField("show", True)

    def getCurrentImageRotation(self):
        return self._currentImageField("rotation", 0)

    def getCurrentImageText(self):
        path = self.getCurrentImagePath()
        index = self.getCurrentImageIndex()
        numDisplayed = self.get_num_displayed()
        info = self.currentImages[-1] if self.currentImages else {}
        angle = display_presentation.photo_orientation_text(
            self.getCurrentImageRotation(), info.get("exifOrientation"), info.get("manualMirror", False))
        shown = "✓" if self.isCurrentImageShown() else "∅"
        font=tkFont.Font(weight="bold", size=20)
        text=f" {angle} {shown} {index} of {numDisplayed}: {LOCAL_DIR}{path}   ({remainingSecs(self.restartTS,time.time())}) "
        sc     = self.canvas
        width  = float(sc.winfo_width())
        return display_presentation.shorten_label(text, width, font.measure)

    def _syncPhotoStatus(self):
        if self.photoStatus.pack_slaves():
            self.photoStatus.place(relx=.5, rely=1, anchor="s")
        else:
            self.photoStatus.place_forget()

    def addShowingDayYear(self, ymdc, anniversary):
        self.currentImages[-1]["dateText"] = display_presentation.photo_date_text(
            ymdc, anniversary, datetime.now().date())

        if self.textFrame:
            self.textFrame.destroy()
            self.textLabel = None
            self.textFrame = None


    def _prepareRotatedPicture(self, original, filename, rotation, brightness):
        image = image_processing.prepare_picture(
            original, brightness,
            lambda e: logException(e, filename, pushOver=False))
        if rotation != 0:
            with closing(image):
                return image.rotate(rotation, expand=True)
        return image

    def _rememberUnavailable(self, filename, path, signature, reason):
        """Keep the immediate cache and persist the host-local failure."""
        self._failed_images.add(filename, signature)
        from pictureframe import local_availability
        try:
            local_availability.record_failure(FRAME_DB, LOCAL_DIR, path, signature, reason)
        except (OSError, ValueError) as exc:
            logger.warning("Unable to persist local photo availability: %s", exc)

    def _availableImageSignature(self, filename, path):
        """Return a fresh signature, or None for an unavailable or cached bad image."""
        if not hasattr(self, '_failed_images'):
            self._failed_images = image_processing.FailedImages()
        try:
            signature = self._failed_images.signature(filename)
        except FileNotFoundError:
            self._rememberUnavailable(filename, path, None, "missing")
            logger.warning("Image unavailable: %s", filename)
            # Local absence is not deletion evidence. Persist availability
            # above and leave catalog metadata for reviewed cleanup.
            logger.info("Retained missing image metadata: %s", filename)
            return None
        except OSError as exc:
            self._rememberUnavailable(filename, path, None, "unreadable")
            logger.warning("Image unavailable: %s (%s)", filename, exc)
            return None
        if self._failed_images.contains(filename, signature):
            return None
        return signature

    def _acceptPreparedPicture(self, origImage):
        """Transfer ownership to the display, or close a rejected image."""
        try:
            if (self.collage['count'] < 0 or
                self.collage['count'] == self.collage['numImages'] - 1):
                self.cleanAddCurrentImage(origImage)
            else:
                self.addCurrentImage(origImage)
        except Exception:
            origImage.close()
            raise

    def _publishPreparedWebPicture(self, webImage, imageData, web_resources):
        """Encode before publishing, releasing a separately owned web image promptly."""
        try:
            try:
                w, h = image_processing.save_web_picture(
                    webImage, WEB_DIR+"cur.tmp", THUMBNAIL)
            finally:
                web_resources.close()
            s = sizeof_fmt(os.path.getsize(WEB_DIR+"cur.tmp"))
            os.replace(WEB_DIR+"cur.tmp", WEB_DIR+"cur.png")
            self.writeToWebServer(f"i:imageWidth={w}\n")
            self.writeToWebServer(f"i:imageHeight={h}\n")
            self.writeToWebServer(f"s:imageFileSize={s}\n")
            self.lastSaved = imageData
            self.writeToWebServer(f"s:imageHash={self.getLastSavedHash()}\n")
        except Exception as e:
            logException(e)

    def _loadPictureForDisplay(self, imageData, filename, signature):
        """Decode once, accept the display image, then prepare and publish the web image."""
        # Record the factor actually used without calling getBrightness twice.
        display_brightness = None

        def displayBrightness():
            nonlocal display_brightness
            display_brightness = self.getBrightness()
            return display_brightness

        rotate = imageData['rotation']
        manual_mirror = imageData['rotation_mirror'] if 'rotation_mirror' in imageData.keys() else None
        needs_web = START_WEBSERVER and imageData != self.lastSaved
        with ExitStack() as web_resources:
            with ExitStack() as source_resources:
                try:
                    raw = source_resources.enter_context(
                        closing(image_processing._open_decoded(filename)))
                    exif_orientation = 1
                    if manual_mirror:
                        mirrored = raw.transpose(Image.Transpose.FLIP_LEFT_RIGHT)
                        source_resources.close()
                        raw = source_resources.enter_context(closing(mirrored))
                    elif rotate == 0 and manual_mirror is None:
                        exif_orientation = image_processing.apply_exif_orientation(raw)
                    origImage = self._prepareRotatedPicture(
                        raw, filename, rotate, displayBrightness)
                except image_processing.ImageDecodeError as exc:
                    self._rememberUnavailable(filename, imageData["path"], signature, "decode_failed")
                    logger.warning("Image unavailable: %s (%s)", filename, exc)
                    return False
                # Retain the decoded source only when a distinct web image
                # is required. Otherwise release it before display resizing.
                if not needs_web or display_brightness == 1:
                    source_resources.close()
                self._acceptPreparedPicture(origImage)
                self.currentImages[-1]["displayBrightness"] = display_brightness
                self.currentImages[-1]["exifOrientation"] = exif_orientation
                self.currentImages[-1]["manualMirror"] = bool(manual_mirror)
                bounds = face_zoom.cached_face_bounds(imageData, signature)
                self.currentImages[-1]["debugFaceBounds"] = bounds
                if FACE_ZOOM and self.collage["count"] < 0:
                    self.currentImages[-1]["faceBounds"] = bounds


                webImage = None
                if needs_web:
                    try:
                        # Prepare a neutral image from the same decoded
                        # source only after the display accepts its image.
                        webImage = origImage if display_brightness == 1 else (
                            web_resources.enter_context(closing(
                                self._prepareRotatedPicture(raw, filename, rotate, lambda: 1))))
                    except Exception as e:
                        logException(e)
            # The raw source is released before encoding the PNG.
            if webImage is not None:
                self._publishPreparedWebPicture(webImage, imageData, web_resources)
        return True

    def _updatePicturePresentation(self, imageData, filename, anniversary):
        """Refresh nonessential presentation state after accepting the image."""
        if COLOR_BACKGROUND:
            try:
                self.canvas.configure(bg=image_processing.background_color(self.currentImage()))
            except Exception as e:
                logException(e, filename)

        self.viewStartTS=time.time()
        try:
            self.addShowingDayYear(imageData, anniversary)
        except Exception as e:
            logException(e, filename)

        if self.collage["count"] >= 0:
            logger.info("Collage loaded: %s/%s images", len(self.currentImages), self.collage["numImages"])

    @resetTS
    @startEnd
    def openImage(self):
        filename="*UNSET*"
        try:
            imageData=self.getCurrentImageData()
            if not imageData:
                return False
            filename=os.path.join(LOCAL_DIR,imageData["path"])
            signature = self._availableImageSignature(filename, imageData["path"])
            if signature is None:
                return False
            anniversary = self.isShowingThisDay()
            if not self._loadPictureForDisplay(imageData, filename, signature):
                return False
            self._updatePicturePresentation(imageData, filename, anniversary)
            return True
        except Exception as e:
            logException(e,filename)
            return False

    @stopAnimation
    def showMenu(self):
        self.setMenu(True)

    def hideMenu(self):
        self.setMenu(False)
        self.setAnimation(True)

    def setMenu(self,show=True):
        if getattr(self, "rootMenuShown", None) != show:
            self.root.config(menu=self.rootMenu if show else self.rootEmptyMenu)
            self.rootMenuShown = show

    def toggleMenu(self):
        self.setMenu(not self.rootMenuShown)

    @stopAnimation
    def queryToggleShown(self):
        logger.debug("queryToggleShown")
        result = ConfirmDialog(self.root, "Toggle Showing Image?", "Toggle Showing Image?", on_error=logException)
        logger.debug(f"queryToggleShown: result.oked={result.oked}")
        if result.oked:
            logger.debug("queryToggleShown: Yes")
            self.toggleShow()
        else:
            logger.debug("queryToggleShown: No")

    @stopAnimation
    def toggleShow(self):
        logger.debug("toggleShow")
        row = self.getCurrentImageData()
        sync = picturesDB5.metadata_sync_settings(settings, HOSTNAME, FRAME_DB)
        if sync is None:
            updated = picturesDB5.update_show(FRAME_DB, row["id"], not row["show"])
            self._applyImageUpdate(updated)
        else:
            updated = picturesDB5.update_show(FRAME_DB, row["id"], not row["show"], sync_settings=sync)
            self._applyImageUpdate(updated, publish_legacy=False)
        self.writeToWebServer(f"b:showState={updated['show']}\n")

    @resetTS
    def reviewDoNotShowImages(self):
        picturesDB5.toggle_review()
        self.home()

    @resetTS
    @stopAnimation
    def reviewTextOnlyPhotos(self):
        picturesDB5.toggle_review(photo_queries.TEXT_REVIEW)
        if picturesDB5.is_in_text_review():
            self._showTextReviewPhoto()
        else:
            self.home()

    @resetTS
    def keepTextPhoto(self):
        row = self.getCurrentImageData()
        if picturesDB5.is_in_text_review() and row is not None:
            sync = picturesDB5.metadata_sync_settings(settings, HOSTNAME, FRAME_DB)
            if sync is not None and settings.get("SYNC_TEXT_KEEPS", True):
                kept = picturesDB5.keep_text_photo(FRAME_DB, row["id"], sync_settings=sync)
            else:
                kept = picturesDB5.keep_text_photo(FRAME_DB, row["id"])
            if sync is None and kept is not None and IMPORT_DIR and settings.get("SYNC_TEXT_KEEPS", True):
                picturesDB5.update_import_dbs(
                    IMPORT_DIR, os.path.splitext(os.path.basename(FRAME_DB)), kept, keep_only=True
                )
            self._showTextReviewPhoto()
        else:
            showinfo("Keep in Slideshow", "Open Review Text-Only Photos to choose a photo.", parent=self.root)

    def _showTextReviewPhoto(self):
        if not self._navigate("home") and getattr(self, "_catalog_busy_since", None) is None:
            showinfo("Review Text-Only Photos", "No more text-only photos to review.", parent=self.root)

    def _setRotation(self, rotation, mirrored):
        row = self.getCurrentImageData()
        sync = picturesDB5.metadata_sync_settings(settings, HOSTNAME, FRAME_DB)
        if sync is None:
            updated = picturesDB5.update_manual_rotation(FRAME_DB, row["id"], rotation, mirrored)
            self._applyImageUpdate(updated)
        else:
            updated = picturesDB5.update_manual_rotation(FRAME_DB, row["id"], rotation, mirrored, sync_settings=sync)
            self._applyImageUpdate(updated, publish_legacy=False)

    def _applyImageUpdate(self, updated, *, publish_legacy=True):
        with self.varLock:
            self.currentImageData = updated
        self.showCurrentImage()
        if publish_legacy:
            picturesDB5.update_import_dbs(IMPORT_DIR,
                                         os.path.splitext(os.path.basename(FRAME_DB)), updated)

    def _rotateBy(self, degrees):
        rotation = self.currentImageData["rotation"]
        mirrored = self.currentImageData["rotation_mirror"] if "rotation_mirror" in self.currentImageData.keys() else None
        if rotation == 0 and mirrored is None and self.currentImages:
            orientation = self.currentImages[-1].get("exifOrientation", 1)
            rotation, mirrored = image_processing.EXIF_ROTATIONS[orientation]
        self._setRotation((rotation + degrees + 90) % 360 - 90, bool(mirrored))

    @stopAnimation
    def rotate90(self):
        self._rotateBy(90)

    @stopAnimation
    def rotateM90(self):
        self._rotateBy(-90)

    @stopAnimation
    def rotate180(self):
        self._rotateBy(180)

    def _navigate(self, direction):
        """Manual navigation is nonblocking; do not replay user commands."""
        token = picturesDB5.display_handles_catalog_locks.set(True)
        try:
            return self._navigate_catalog(direction)
        except Exception as error:
            if not picturesDB5.is_catalog_locked(error):
                raise
            self._reportCatalogLock(error)
            return False
        finally:
            picturesDB5.display_handles_catalog_locks.reset(token)

    def _navigate_catalog(self, direction):
        cur = self.getCurrentImageData()
        if cur is None and direction in ("prior", "next"):
            logger.debug("%s: no current picture", direction)
            return
        row = getattr(picturesDB5, direction)(FRAME_DB, cur)
        if row is None:
            logger.debug("%s: no matching picture", direction)
            return
        previous_anniversary = self.isShowingThisDay()
        endpoints = {"home": "prior", "end": "next"}
        if picturesDB5.is_in_text_review() is True:
            endpoints = {"home": "next", "end": "prior"}
        step = endpoints.get(direction, direction)
        visited = set()
        while row is not None and row["id"] not in visited:
            visited.add(row["id"])
            logger.debug("%s: row=%s", direction, row["id"])
            self.setCurrentImageData(row, False)
            if self.showCurrentImage():
                return True
            self.setCurrentImageData(cur, previous_anniversary)
            row = getattr(picturesDB5, step)(FRAME_DB, row)

    @stopAnimation
    def prior(self):
        self._navigate("prior")

    @stopAnimation
    def next(self):
        self._navigate("next")

    @stopAnimation
    def home(self):
        self._navigate("home")

    @stopAnimation
    def end(self):
        self._navigate("end")

    @stopAnimation
    def setViewDuration(self,viewDuration):
        self.viewDuration = viewDuration

        if self.animationMenu is not None:
            self.animationMenu.entryconfigure(6,
                                              label="Duration: %d s"%self.viewDuration)

    def _updateTimeRangeLabel(self, index, title, values):
        if self.repeatsMenu is not None:
            self.repeatsMenu.entryconfigure(
                index, label=f"{title}: {toAmPm(values[0])} to {toAmPm(values[1])}")

    @stopAnimation
    def setBrightnessNight(self,brightnessNight):
        self.brightnessNight = brightnessNight
        self._updateTimeRangeLabel(1, "Brightness", brightnessNight)

    @stopAnimation
    def setRepeatsNight(self,repeatsNight):
        self.repeatsNight = repeatsNight
        self._updateTimeRangeLabel(2, "Nights", repeatsNight)

    @stopAnimation
    def setRepeatsWeekday(self,repeatsWeekday):
        self.repeatsWeekday = repeatsWeekday
        self._updateTimeRangeLabel(3, "Weekdays", repeatsWeekday)

    @stopAnimation
    def toggleHomeToday(self):
        self.setHomeToday(not self.homeToday)

    @stopAnimation
    def setHomeToday(self,homeToday):
        self.homeToday=homeToday
        if self.repeatsMenu is not None:
            self.repeatsMenu.entryconfigure(
                4, label="Not Home Today" if self.homeToday else "Home Today")

    @stopAnimation
    def setAnimationDuration(self,animationDuration):
        self.configuredAnimationDuration = animationDuration
        self.animationDuration = animationDuration

    @resetTS
    def toggleAnimation(self):
        self.setAnimation(not self.animate)

    @resetTS
    def setAnimation(self,animate):
        if animate and picturesDB5.is_in_text_review():
            picturesDB5.toggle_review(photo_queries.TEXT_REVIEW)
            self._navigate("home")
        if not self.animate and animate and not self.isCurrentImageShown():
            self.getNextImage()
        self.animate=animate
        if not animate:
            image_transitions.clear_prepared(self)
            image_transitions.cancel_scene_transition(self)
        self.writeToWebServer(f"b:running={animate}\n")
        self.getBrightness()
        if self.animationMenu is not None:
            self._updateAnimationMenu()
        self._updateAnimationStatusPanels()

    def _updateAnimationMenu(self):
        if self.animate:
            self.setMenu(False)
            self.animationDuration = self.configuredAnimationDuration
            self.animationMenu.entryconfigure(1, label="Stop")
            self.animationMenu.entryconfigure(2, state=DISABLED)
            self.animationMenu.entryconfigure(3, state=DISABLED)
        else:
            self.animationDuration = 500
            self.animationMenu.entryconfigure(1, label="Start")
            self.animationMenu.entryconfigure(2, state=ACTIVE)
            self.animationMenu.entryconfigure(3, state=ACTIVE)
            if self.transitionId != 0:
                self.idToDelete = self.transitionId
                self.transitionId = 0
            self.paint()

    def _updateAnimationStatusPanels(self):
        if not self.animate:
            if not self.imageNameFrame:
                self.imageNameFrame, self.imageNameLabel = self._createStatusPanel(
                    self.getCurrentImageText(), BOTTOM)
        else:
            if self.imageNameFrame:
                self.imageNameFrame.destroy()
                self.imageNameLabel = None
                self.imageNameFrame = None
                self._syncPhotoStatus()

            if self.textFrame:
                self.textFrame.destroy()
                self.textLabel = None
                self.textFrame = None


    @stopAnimation
    def queryViewDuration(self):
        dialog=NumberDialog(self.root,
                            self.viewDuration,
                            title="Set Image Display Duration/Speed in Seconds",
                            from_=1,to_=30, on_error=logException)
        if dialog.value is not None:
            self.setViewDuration(dialog.value)

    def _queryTimeRange(self, values, title, setter):
        dialog = TwoNumberDialog(self.root, values[0], values[1],
                                 title=title, from_=1, to_=24, on_error=logException)
        if dialog.value1 is not None and dialog.value2 is not None:
            setter([dialog.value1, dialog.value2])

    @stopAnimation
    def queryBrightnessNight(self):
        self._queryTimeRange(self.brightnessNight,
                             "Set Times for Night Time Brightness", self.setBrightnessNight)

    @stopAnimation
    def queryRepeatsNight(self):
        self._queryTimeRange(self.repeatsNight,
                             "Set Times to Allow Night Time Repeats", self.setRepeatsNight)

    @stopAnimation
    def queryRepeatsWeekday(self):
        self._queryTimeRange(self.repeatsWeekday,
                             "Set Times to Allow Weekday Time Repeats", self.setRepeatsWeekday)

    def getAnimationMenu(self, menu):
        return gui_menus.getAnimationMenu(self, menu, self.resetRestartTS)

    def getRepeatsMenu(self, menu):
        return gui_menus.getRepeatsMenu(self, menu, self.resetRestartTS)

    def getImageMenu(self, menu):
        return gui_menus.getImageMenu(self, menu, self.resetRestartTS)

    def getTextMenu(self, menu):
        return gui_menus.getTextMenu(self, menu, self.resetRestartTS, TEXT_RECIPIENTS)

    def _createStatusPanel(self, text, side):
        parent = self.photoStatus if side == BOTTOM else self.editFrame
        panel = Frame(parent,
                      background="black",
                      highlightbackground=self.lastBorderColor,
                      highlightcolor=self.lastBorderColor,
                      highlightthickness=4)
        if side == BOTTOM:
            panel.pack(side=BOTTOM)
        else:
            panel.place(relx=.5, rely=0, anchor="n")
        label = Label(panel,
                      background="black",
                      foreground=self.lastTextColor,
                      font=("bold testament", 20),
                      text=text)
        label.pack(side=BOTTOM)
        if side == BOTTOM:
            self._syncPhotoStatus()
        return panel, label

    def _setTextStatus(self, text):
        if not self.textFrame:
            self.textFrame, self.textLabel = self._createStatusPanel(text, TOP)
        else:
            self.textLabel["text"] = text

    def sendText(self,number,name):
        try :
            self._setTextStatus(f"Preparing text to {name} at {number}")

            title = self.currentImages[-1].get("dateText", "")
            logger.info("sendText: title={}".format(title))

            fileName = self.saveCanvasAsImage()
            logger.info("sendText: filename={}".format(fileName))


            provider = send_picture(fileName, number, title, logger=logger,
                                    imgbb_api_key=IMGBB_API_KEY,
                                    twilio_account_sid=TWILIO_ACCOUNT_SID,
                                    twilio_auth_token=TWILIO_AUTH_TOKEN,
                                    twilio_msg_svc_id=TWILIO_MSG_SVC_ID,
                                    clicksend_username=CLICKSEND_USERNAME,
                                    clicksend_password=CLICKSEND_PASSWORD,
                                    )

            self.lastTextNumber = number
            self.lastTextName   = name

            self._setTextStatus(f"Sending text to {name} at {number} {provider}")

            logger.info("sendText: {}".format(self.textLabel["text"]))

        except Exception as e:
            logException(e)

    def saveCanvasAsImage(self):
        fileName=MMS_DIR+"cur.jpg"
        if self.collage['count']  >= 0:
            if self._debugOverlayVisible:
                self.canvas.itemconfigure(debug_overlay.TAG, state="hidden")
            try:
                self.canvas.postscript(file = MMS_DIR+"cur.eps")
            finally:
                if self._debugOverlayVisible:
                    self.canvas.itemconfigure(debug_overlay.TAG, state="normal")
            with Image.open(MMS_DIR+"cur.eps") as jpg:
                jpg.thumbnail((500,500))
                jpg.save(fileName)
        else:
            try:
                image_processing.save_mms_picture(self.currentImage(), fileName)
            except Exception as e:
                logException(e)

        return fileName

    def getGroupNames(self):
        return [g for g in self.groups.keys()]

    def getPeopleNames(self):
        return [p for p,v in self.people.items() if isinstance(v["var"],BooleanVar) ]

    def getPeopleMenu(self, menu):
        return gui_menus.getPeopleMenu(self, menu, lambda: picturesDB5.get_groups(FRAME_DB), lambda: picturesDB5.get_people(FRAME_DB), self.writeToWebServer)

    def _publishPeopleSelection(self, pList):
        picturesDB5.assign_people(pList)
        self.writeToWebServer(f"s:selectedGroup={self.people['Any']['var'].get()}\n")
        self.writeToWebServer(f"a:selectedPeople={json.dumps(pList)}\n")

    def _markPersonMenu(self, person, marker):
        """Replace the selection marker without changing the person's label."""
        text = self.peopleMenu.entrycget(person["menuIndex"], "label")
        self.peopleMenu.entryconfigure(person["menuIndex"], label=marker+text[1:])

    def assignGroup(self):
        for v in self.people.values():
            if isinstance(v["var"],BooleanVar):
                v["var"].set(False)
                self._markPersonMenu(v, " ")

        if self.people["Any"]["var"].get() in self.groups:
            for p in self.groups[self.people["Any"]["var"].get()]:
                v = self.people[p]
                v["var"].set(True)
                self._markPersonMenu(v, "∙")


        pList = [p for p,v in self.people.items() if isinstance(v["var"],BooleanVar) and v["var"].get() ]
        self._publishPeopleSelection(pList)

    def assign_people(self):
        self.people["Any"]['var'].set("Other")
        pList = []
        for p,v in self.people.items():
            if isinstance(v["var"],BooleanVar) and v['var'].get():
                self._markPersonMenu(v, "∙")
                pList.append(p)

        self._publishPeopleSelection(pList)


def _log_frame_startup(webServerProcess):
    """Publish startup settings and adjust process priorities in order."""
    logger.info("____________starting___________")
    push_notifications.push_message(f"{HOSTNAME} frame display starting")

    publish_startup_settings(settings, os.environ, logger, HOSTNAME)
    application_lifecycle.log_startup_priorities(logger, HOSTNAME, webServerProcess)


def _run_frame_loop(root, prog, argv):
    """Run the GUI with optional source monitoring and report loop failures."""
    try:
        watch = (nullcontext() if "--no-auto-restart" in argv[1:] else
                 SourceWatch(root, os.path.dirname(os.path.abspath(__file__)),
                             logger, web_dir=WEB_DIR if START_WEBSERVER else None,
                             on_change=prog.restart))
        with watch:
            root.mainloop()
    except Exception as e:
        logException(e)


def frameMain(argv=None,webServerProcess=None):
    # Keep ownership of startup resources until Display construction succeeds.
    with ExitStack() as startup:
        startup.callback(application_lifecycle.cleanup_startup_resource, logException,
                         application_lifecycle.terminate_server, webServerProcess)
        prog = None
        global logger
        if argv is None:
            argv = sys.argv
        if help_requested(argv[1:]):
            show_help()
        push_notifications.configure(argv[1:])
        logger = UnbufferedLogger(LOG_FILE,DEBUG,TRACE,ALSO_STDOUT,STARTEND,LOG_CLEAR_ON_START)
        picturesDB5.logger     = logger
        picturesDB5.IMPORT_DIR = IMPORT_DIR
        picturesDB5.SKIP_TEXT_ONLY = bool(settings.get("SKIP_TEXT_ONLY", False))

        try:
            picturesDB5.Connection.configure_journal(settings, FRAME_DB)
            _log_frame_startup(webServerProcess)

            animate = True
            root=Tk()
            startup.callback(application_lifecycle.cleanup_startup_resource, logException, root.destroy)
            # Build geometry and menus before the window manager sees the window.
            root.withdraw()
            root.configure(background="black")
            w, h, px, py = application_lifecycle.initial_display_geometry(root)
            prog=Display(root,w,h,px,py,
                         animate=animate,
                         webServerProcess=webServerProcess)
            # Display now owns the process and GUI; its shutdown path handles them.
            startup.pop_all()

            signal.signal(signal.SIGTERM, prog.quit)
            signal.signal(signal.SIGINT,  prog.quit)
            signal.signal(signal.SIGQUIT, prog.quit)

            prog.rootEmptyMenu=Menu(root)
            prog.rootMenu=Menu(root,font=("bold testament", 20),postcommand=prog.resetRestartTS)

            prog.setMenu(False)
            gui_menus.populate_and_bind(root, prog.rootMenu, prog, prog.resetRestartTS,
                                         printEvent, APP_VERSION)

            prog.setAnimation(animate)

            application_lifecycle.show_fullscreen(prog, logger, logException)
            prog.startWorkers()
            prog.job = root.after(1500,prog.poll)

            _run_frame_loop(root, prog, argv)
        except Exception as e:
            # Release any unclaimed resources before reporting the startup error.
            startup.close()
            logException(e)
            try:
                print(e)
            except Exception as e:
                logException(e)
            if prog:
                prog.quit()
            sys.exit(1)

def main(argv=None):
    gc.enable()
    if argv is None:
        argv = sys.argv
    # Run before checking START_WEBSERVER: a missing managed directory must
    # fail safely, not silently turn this into a display-only launch.
    if not help_requested(argv[1:]):
        web_server.configure_access(settings)
        web_server.prepare_deployment(WEB_DIR, argv[1:])
        if START_WEBSERVER:
            webServerProcess = web_server.start_server(WEB_DIR)
            return frameMain(argv,webServerProcess)
    return frameMain(argv)

if __name__ == '__main__':
    sys.exit(main())
