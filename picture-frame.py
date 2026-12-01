#! /usr/bin/env python3

import gc
from contextlib import nullcontext
import json
from urllib.parse import parse_qs, urlsplit
from io import BytesIO
from datetime import datetime, timedelta
import math
import os
import picturesDB5
from pictureframe import push_notifications
import secrets
import re
import signal
import socket
import sys
# Required for fixed maintenance commands without a shell.
import subprocess  # nosec B404
import time
import openweather as weather_service
from pictureframe.picture_messaging import send_picture
import threading
from queue import SimpleQueue, Empty
from tkinter import (ACTIVE, BOTH, BOTTOM, BooleanVar, CENTER, Canvas,
                     DISABLED, Frame, HORIZONTAL, LEFT, Label, Menu, NE, NW,
                     PanedWindow, RIGHT, SE, SW, TOP, Tk, YES)
import tkinter.font as tkFont
from tkdialogs import ConfirmDialog, NumberDialog, TwoNumberDialog
from pictureframe.display_utils import sizeof_fmt, imageHash, toAmPm
from pytz import timezone
from pictureframe import web_server
from PIL import Image, ImageTk, ImageEnhance
from pictureframe import photo_selection
from pictureframe import image_processing
from pictureframe import image_transitions
from pictureframe import gui_menus
from pictureframe import application_lifecycle
from pictureframe.source_watch import SourceWatch
from pictureframe.log_paths import fallback_log_path


pi_dir=os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)),"..","pi"))
sys.path.append(pi_dir)

from pictureframe.configuration import ConfigurationError, FRAME_REQUIRED, load_config, messaging_recipients
from pictureframe.optional_hardware import load_optional, create_sensor, noop

add_lux, add_temp, update_enviro_display = load_optional(
    "enviro_display", "add_lux", "add_temp", "update_enviro_display")
add_lux = add_lux or noop
add_temp = add_temp or noop
update_enviro_display = update_enviro_display or noop
LuxTemp, = load_optional("lux_temp", "LuxTemp")
from unbuflogger import UnbufferedLogger, startEnd
from pictureframe.diagnostics import ExceptionReporter, RuntimeHealthMonitor, WorkerHealthMonitor, log_config_value

os.environ['TZ'] = "America/Denver"
time.tzset()

HOSTNAME = socket.gethostname()

try:
    config = load_config(__file__, HOSTNAME, FRAME_REQUIRED)
    TEXT_RECIPIENTS, TEXT_DEFAULT_RECIPIENT = messaging_recipients(config[HOSTNAME])
except ConfigurationError as exc:
    sys.exit(str(exc))

START_DATE         = datetime.now()

settings = config[HOSTNAME]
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

if LOG_FILE and not os.path.exists(os.path.dirname(LOG_FILE)):
    LOG_FILE = fallback_log_path("picture-frame.log")

if TEMP_FILE and not os.path.exists(TEMP_FILE):
    TEMP_FILE = None

from pictureframe.collage_state import NO_COLLAGE, advance_slot

START_WEBSERVER    = (WEB_DIR and os.path.exists(WEB_DIR))


lux_temp = create_sensor(LuxTemp, TEMP_FILE)


frameReadFromWebServer = None
frameReadErrorFromWebServer = None
frameSendToWebServer = None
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


def writeToWebServer(msg=None):
    try:
        return web_server.write_message(frameSendToWebServer, msg)
    except Exception as e:
        logException(e)
        return False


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
    def resetRestartTS(self, e=None):
        self.restartTS = time.time()
        writeToWebServer(f"i:start={int(self.restartTS)}\n")

    def uptime(self):
        if self.helpMenu:
            started = "Started on " + START_DATE.strftime("%b %-d") + ": "
            duration = "Up for " + str(datetime.now() - START_DATE)
            self.helpMenu.entryconfigure(9, label=started, accelerator=duration)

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
        self.helpMenu = None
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
        self.showingDayFrame = None
        self.showingDayLabel = None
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
        self.editFrame.pack(side=TOP, fill=BOTH, expand=YES)

        self.canvas = Canvas(self.editFrame,
                             border=0,
                             highlightthickness=0,
                             width=.9*self.width,
                             height=self.height,
                             background="#000000")
        self.canvas.pack(side=TOP, fill=BOTH, expand=YES)

        self.canvas.update_idletasks()

        self.dateTimeFrame=Frame(pw,
                                 background="black",
                                 highlightbackground=self.lastBorderColor,
                                 highlightcolor=self.lastBorderColor,
                                 highlightthickness=4,
                                 cursor='none')
        self.dateTimeFrame.pack(side=RIGHT)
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

        width=f.measure(self.dateLabel['text'])+20
        self.editFrameWidth = rootPassed.winfo_screenwidth()-width
        self.dateTimeFrameWidth = width
        if self.showTime:
            if INFO_PANE_WIDTH is not None:
                minsize = int(INFO_PANE_WIDTH)
            else:
                minsize = 200
            pw.add(self.editFrame, width=self.editFrameWidth)
            pw.add(self.dateTimeFrame, width=self.dateTimeFrameWidth, minsize=minsize)
        else:
            pw.add(self.editFrame, width=self.editFrameWidth + self.dateTimeFrameWidth)
            pw.add(self.dateTimeFrame, width=0, minsize=0)

    def _finishInitialization(self, animate):
        writeToWebServer(f"b:running={animate}\n")
        writeToWebServer(f"b:showState=True\n")
        writeToWebServer(f"s:imageHash={self.getLastSavedHash()}\n")
        writeToWebServer(f"i:index={self.getCurrentImageIndex()}\n")
        writeToWebServer(f"i:length={self.get_num_displayed()}\n")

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

    def resizeCurrentImage(self,w,h,index=-1):
        info = self.currentImages[index]
        size = int(w), int(h)
        if info["resized"].size != size or min(size) <= 10:
            resized = image_processing.resize_for_display(info["original"], w, h)
            if resized is not info["resized"]:
                info.pop("canvasSource", None)
            info["resized"] = resized

    _forceCollage = False

    def forceCollage(self):
        """Request a one-off collage, even when automatic collages are disabled."""
        self.cancelCollage()
        self.setAnimation(True)
        self._forceCollage = True
        self.viewStartTS = 0
        logger.info("Collage requested manually")

    def cancelCollage(self):
        with self.varLock:
            self._forceCollage = False
            was_active = self.collage.get("count", -1) >= 0
            self.collage = NO_COLLAGE.copy()
        if was_active:
            logger.info("Collage cancelled")
        if self.currentImages:
            lastInfo = self.currentImages[-1]
            for info in self.currentImages:
                try:
                    if info["canvasID"] != lastInfo["canvasID"]:
                        self.canvas.delete(info["canvasID"])
                except Exception:
                    logger.debug("Unable to remove collage canvas image")
            self.currentImages = [ lastInfo ]

    def createCanvasImages(self,x,y,w,h):
        try:
            # x,y is always the center of the screen
            xx=x
            yy=y
            lastIndex=-2
            if self.collage['count'] == 0:
                lastIndex=-self.collage['numImages']-1
            for i in range(-1,lastIndex,-1):
                if abs(i) > len(self.currentImages):
                    continue
                anchor=CENTER
                if self.collage['count'] < 0:
                    noErrors=self.setImage(w,h,i)
                else:  # Active slots belong to the four- or five-image layout.
                    scale = self.collage['scale']
                    noErrors=self.setImage(w*scale,h*scale,i)
                    slot = self.collage['count'] - i - 1
                    if self.collage['numImages'] == 4:
                        anchor = (NE, NW, SW, SE)[slot]
                    else:
                        xx, yy, anchor = (
                            (0, 0, NW), (2*x, 0, NE),
                            (2*x, 2*y, SE), (0, 2*y, SW),
                            (x, y, CENTER),
                        )[slot]
                if noErrors:
                    try:
                        info = self.currentImages[i]
                        source = info["resized"]
                        item = info.get("canvasID")
                        reuse = item is not None and info.get("canvasSource") is source
                        if reuse:
                            photo = info["canvas"]
                        else:
                            photo = ImageTk.PhotoImage(source)
                        if item is None:
                            info["canvasID"] = self.canvas.create_image(
                                xx, yy, image=photo, anchor=anchor)
                        else:
                            self.canvas.coords(item, xx, yy)
                            if not reuse or info.get("canvasAnchor") != anchor:
                                self.canvas.itemconfig(item, image=photo, anchor=anchor)
                            # Preserve the stacking order of the previous recreate path.
                            self.canvas.tag_raise(item)
                        info["canvas"] = photo
                        info["canvasSource"] = source
                        info["canvasAnchor"] = anchor
                    except  Exception as e:
                        logException(e, f"createCanvasImages: currentImages[{i}] of #{len(self.currentImages)}")
                        break
                else:
                    logger.error("createCanvasImages: currentImages[{}] of #{}".format(i,len(self.currentImages)))
                    break
        except  Exception as e:
            logException(e)

    def addCurrentImage(self,image):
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
        for info in previous:
            try:
                self.canvas.delete(info["canvasID"])
            except Exception:
                logger.debug("Unable to remove previous canvas image")
        with self.varLock:
            self.showingThisDay = False

    def replaceCurrentImage(self,image):
        if self.haveCurrentImage():
            info = self.currentImages[-1]
            info.pop("canvasSource", None)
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
                if not writeToWebServer("restart\n"):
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
        try:
            importDB = os.path.join(IMPORT_DIR,HOSTNAME+os.path.basename(FRAME_DB))
            if os.path.exists(importDB):
                picturesDB5.copy(importDB,FRAME_DB)
        except Exception as e:
            logException(e)

    @resetTS
    def exportDB(self):
        try:
            exportDB = os.path.join(IMPORT_DIR,HOSTNAME+os.path.basename(FRAME_DB))
            picturesDB5.copy(FRAME_DB,exportDB)
        except Exception as e:
            logException(e)

    def _stop_display(self, message, *, command=None, quit_gui=True):
        with self.varLock:
            if self.threadQuit:
                return False
            application_lifecycle.stop_workers(self, picturesDB5)
        # Release local resources before potentially slow external notifications.
        actions = []
        if quit_gui:
            actions.extend(((False, lambda: application_lifecycle.cancel_poll(self)),
                            (False, self.root.quit)))
        actions.append((True, lambda: application_lifecycle.join_workers(self)))
        actions.append((True, lambda: picturesDB5.join_import_workers()))
        if START_WEBSERVER:
            actions.append((False, lambda: writeToWebServer("shutdown\n")))
        actions.append((True, lambda: application_lifecycle.terminate_server(self.webServerProcess)))
        actions.append((False, lambda: push_notifications.push_message(
            message if quit_gui or not cleanup_failed else
            f"{HOSTNAME} frame display restart cancelled: cleanup incomplete")))
        if command:
            # Internal callers supply fixed absolute reboot/shutdown arguments.
            actions.append((False, lambda: subprocess.run(command, check=True)))  # nosec B603
        cleanup_failed = False
        for critical, action in actions:
            try:
                if action() is False and critical:
                    cleanup_failed = True
            except Exception as e:
                if critical:
                    cleanup_failed = True
                logException(e)
        if not quit_gui and cleanup_failed:
            logger.error("Restart cancelled: worker or web server cleanup incomplete")
            try:
                application_lifecycle.cancel_poll(self)
            finally:
                self.root.quit()
            return False
        return True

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
                           command=("/usr/bin/sudo", "/sbin/reboot", "--no-wall", "now"))

    def shutdown(self, signum=0, frame=None):
        self._stop_display(f"{HOSTNAME} frame display shutting down",
                           command=("/usr/bin/sudo", "/sbin/shutdown", "--no-wall", "now"))

    def toggleTimeDisplay(self):
        if not self.showTime:
            self.screen.paneconfig(self.editFrame, width=self.editFrameWidth)
            self.screen.paneconfig(self.dateTimeFrame, width=self.dateTimeFrameWidth, minsize=200)
            self.showTime=True
        else:
            self.screen.paneconfig(self.editFrame, width=self.
                                   editFrameWidth + self.dateTimeFrameWidth)
            self.screen.paneconfig(self.dateTimeFrame, width=0, minsize=0)
            self.showTime=False

    @startEnd
    def redraw(self):
        if self.transitionId > 0:
            self.transition()
        elif self.stepAnimation():
            self.paint()

    @staticmethod
    def _setLabelText(label, text):
        if str(label["text"]) != text:
            label["text"] = text

    @startEnd
    def paint(self):
        if self.animate:
            self.paintCount += 2

        sc     = self.canvas
        width  = float(sc.winfo_width()+self.paintCount)
        height = float(sc.winfo_height()+self.paintCount)

        if width>10 and height>10 and self.haveCurrentImage():
            self.createCanvasImages((width-self.paintCount)/2,
                                    (height-self.paintCount)/2,
                                    width, height)

            if self.idToDelete is not None:
                sc.delete(self.idToDelete)
                self.idToDelete = None
                self.transitionImage = None
                self.animationDuration = self.configuredAnimationDuration

            sc.update_idletasks()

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
                attr = getattr(self,attrName)
                if attr:
                    try:
                        attr.config(foreground=textColor)
                    except Exception as e:
                        logException(e,f"attr={attrName}")

            if re.match(".*Frame$",attrName):
                attr = getattr(self,attrName)
                if attr:
                    try:
                        attr.config(highlightbackground=borderColor,
                                    highlightcolor=borderColor)
                    except Exception as e:
                        logException(e,f"attr={attrName}")

    def getBrightness(self):
        day = (BRIGHTNESS_DAY, TEXT_COLOR_DAY, BORDER_COLOR_DAY)
        night = (BRIGHTNESS_NIGHT, TEXT_COLOR_NIGHT, BORDER_COLOR_NIGHT)
        evening = (BRIGHTNESS_EVENING, TEXT_COLOR_EVENING, BORDER_COLOR_EVENING)
        brightness, textColor, borderColor = day

        try:
            if lux_temp.valid :
                lux=lux_temp.get_lux()
                add_lux(lux)

                if lux <= LUX_NIGHT :
                    brightness, textColor, borderColor = night
                elif lux <= LUX_EVENING :
                    brightness, textColor, borderColor = evening
            else:
                nowTuple = timezone("UTC").localize(datetime.now()).timetuple()

                if self.sunset is not None and self.animate:
                    if ( nowTuple.tm_hour >= self.brightnessNight[0] or
                         nowTuple.tm_hour <= self.brightnessNight[1] ):
                        brightness, textColor, borderColor = night
                    elif ( nowTuple.tm_hour > self.sunset.tm_hour or
                           ( nowTuple.tm_hour == self.sunset.tm_hour and
                             nowTuple.tm_min >= self.sunset.tm_min ) ):
                        brightness, textColor, borderColor = evening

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
                func = web_server.read_message(frameReadFromWebServer)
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
            error = web_server.read_message(frameReadErrorFromWebServer)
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
            if picturesDB5.is_in_review():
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
            if not self.animate and self.openImage():
                self.paint()
                self.setAnimation(True)

            if picturesDB5.is_in_review():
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

            if self.animate :
                self.redraw()

            now = time.time()
            if self.imageNameFrame and self.imageNameLabel:
                self._setLabelText(self.imageNameLabel, self.getCurrentImageText())

            _runtime_health.sample(logger)
            _worker_health.sample(getattr(self, "imageThread", None), logger)
            _worker_health.sample_progress(self.imageThreadEvent.is_set(), logger)
            self._refreshWeather(now)
            self._resumeAfterInactivity(now)

        except Exception as e:
            logException(e)
        finally:
            if not self.threadQuit:
                try:
                    self.job = self.root.after(self.animationDuration+1, self.poll)
                except Exception as e:
                    logException(e)

    @startEnd
    def transition(self):
        image_transitions.transition(self, steps=NEW_IMAGE_STEPS,
                                   view_duration=VIEW_DURATION,
                                   log_exception=logException)

    def _advanceCollage(self):
        """Prepare the next collage slot, restoring state if loading fails."""
        with self.varLock:
            previous_collage = self.collage.copy()
            previous_force = self._forceCollage
            self.collage, self._forceCollage = advance_slot(
                self.collage, self._forceCollage, ALLOW_COLLAGE,
                self.isShowingThisDay, secrets.randbelow, logger.info)

        if self.getNextImage() is False:
            with self.varLock:
                self.collage = previous_collage
                self._forceCollage = previous_force
            logger.info("Image unavailable; retrying without advancing collage")
            return False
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
    def setImage(self,width,height,index=-1):
        try:
            (imageWidth, imageHeight)=self.getCurrentImageSize(index)
            size = image_processing.fit_size(imageWidth, imageHeight, width, height)
            if size is not None:
                self.resizeCurrentImage(*size, index)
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

        return ( self.homeToday or
                 ( ( nowDT.weekday() > 4  and ( nowDT.hour < self.repeatsNight[0] and
                                                nowDT.hour >= self.repeatsNight[1])) or
                   ( nowDT.weekday() <= 4 and ( ( nowDT.hour >= self.repeatsNight[1]   and
                                                  nowDT.hour <= self.repeatsWeekday[0] ) or
                                                ( nowDT.hour >= self.repeatsWeekday[1] and
                                                  nowDT.hour < self.repeatsNight[0]  ) ) ) ) )

    def showCurrentImage(self):
        if not self.openImage():
            return False
        if not self.animate:
            self.paint()

        writeToWebServer(f"b:showState={self.isCurrentImageShown()}\n")
        writeToWebServer(f"i:index={self.getCurrentImageIndex()}\n")
        writeToWebServer(f"i:length={self.get_num_displayed()}\n")
        return True

    def getNextImage(self):
        if self.threadQuit:
            return False
        if self.imageThreadEvent.is_set():
            return False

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
            try:
                chance = secrets.randbelow(100)
                chosen = None
                showingThisDay = False
                if self._anniversaryCollageActive() or chance < 15:
                    chosen = self._selectAnniversaryImage(now, older)
                    if chosen:
                        showingThisDay = True
                if not chosen:
                    chosen, _ = self._selectRegularImage(older)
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
                logException(e)
            # Back off on empty selections and errors, but wake immediately on shutdown.
            if self.workerStopEvent.wait(retry_delay):
                break
            retry_delay = min(retry_delay * 2, 2.0)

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
            self.currentImageData = self.nextImageData
            self.showingThisDay   = self.nextShowingThisDay
        self.update_last_shown_ts(datetime.now())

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
        angle = f"∡{self.getCurrentImageRotation()}"
        shown = "✓" if self.isCurrentImageShown() else "∅"
        font=tkFont.Font(weight="bold", size=20)
        text=f" {angle} {shown} {index} of {numDisplayed}: {LOCAL_DIR}{path}   ({remainingSecs(self.restartTS,time.time())}) "
        sc     = self.canvas
        width  = float(sc.winfo_width())
        length = font.measure(text)
        tries=len(text)/4
        while tries>0 and length > width:
            half=len(text)//2
            text=text[:half-2]+"⋯"+text[half+3:]
            length = font.measure(text)
            tries -= 1
        return text

    def addShowingDayYear(self,ymdc):
        text="{0:04d}/{1:02d}/{2:02d}".format(ymdc["year"],
                                              ymdc["month"],
                                              ymdc["day"])
        if self.isShowingThisDay():
            text = f"⋳ {text} ⋻"  # ₸

        if not self.showingDayFrame:
            self.showingDayFrame=Frame(self.screen,
                                       background="black",
                                       highlightbackground=self.lastBorderColor,
                                       highlightcolor=self.lastBorderColor,
                                       highlightthickness=4)
            self.showingDayFrame.pack(side=BOTTOM)
            self.showingDayLabel = Label(self.showingDayFrame,
                                         background="black",
                                         foreground=self.lastTextColor,
                                         font=("bold testament", 20),
                                         text=text)
            self.showingDayLabel.pack(side=LEFT)
        else:
            self.showingDayLabel['text'] = text

        if self.textFrame:
            self.textFrame.destroy()
            self.textLabel = None
            self.textFrame = None


    @resetTS
    @startEnd
    def openImage(self):
        filename="*UNSET*"
        try:
            imageData=self.getCurrentImageData()
            if not imageData:
                return False
            filename=os.path.join(LOCAL_DIR,imageData["path"])
            if not hasattr(self, '_failed_images'):
                self._failed_images = image_processing.FailedImages()
            try:
                signature = self._failed_images.signature(filename)
            except FileNotFoundError:
                self._failed_images.add(filename, None)
                logger.warning("Image unavailable: %s", filename)
                # Require the containing directory to be accessible before
                # deleting metadata (a disconnected photo tree is not deletion).
                if os.path.isdir(os.path.dirname(filename)):
                    picturesDB5.remove_missing_picture(FRAME_DB, imageData["path"])
                    logger.info("Removed missing image from database: %s", filename)
                return False
            except OSError as exc:
                logger.warning("Image unavailable: %s (%s)", filename, exc)
                return False
            if self._failed_images.contains(filename, signature):
                return False
            try:
                origImage = image_processing.load_picture(
                    filename, self.getBrightness,
                    lambda e: logException(e, filename, pushOver=False))
            except image_processing.ImageDecodeError as exc:
                self._failed_images.add(filename, signature)
                logger.warning("Image unavailable: %s (%s)", filename, exc)
                return False
            rotate = imageData['rotation']
            if rotate != 0:
                try:
                    rotated = origImage.rotate(rotate, expand=True)
                finally:
                    origImage.close()
                origImage = rotated
            try:
                if (self.collage['count'] < 0 or
                    self.collage['count'] == self.collage['numImages'] - 1):
                    self.cleanAddCurrentImage(origImage)
                else:
                    self.addCurrentImage(origImage)
            except Exception:
                origImage.close()
                raise

            if START_WEBSERVER:
                try:
                    if imageData != self.lastSaved :
                        w, h = image_processing.save_web_picture(
                            self.currentImage(), WEB_DIR+"cur.tmp", THUMBNAIL)
                        s = sizeof_fmt(os.path.getsize(WEB_DIR+"cur.tmp"))
                        os.replace(WEB_DIR+"cur.tmp", WEB_DIR+"cur.png")
                        writeToWebServer(f"i:imageWidth={w}\n")
                        writeToWebServer(f"i:imageHeight={h}\n")
                        writeToWebServer(f"s:imageFileSize={s}\n")
                        self.lastSaved = imageData
                        writeToWebServer(f"s:imageHash={self.getLastSavedHash()}\n")
                except Exception as e:
                    logException(e)

            if COLOR_BACKGROUND:
                try:
                    self.canvas.configure(bg=image_processing.background_color(self.currentImage()))
                except Exception as e:
                    logException(e, filename)

            self.viewStartTS=time.time()
            try:
                self.addShowingDayYear(imageData)
            except Exception as e:
                logException(e, filename)

            if self.collage["count"] >= 0:
                logger.info("Collage loaded: %s/%s images", len(self.currentImages), self.collage["numImages"])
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
        updated = picturesDB5.update_show(FRAME_DB, row["id"], not row["show"])
        self._applyImageUpdate(updated)
        writeToWebServer(f"b:showState={updated['show']}\n")

    @resetTS
    def reviewDoNotShowImages(self):
        picturesDB5.toggle_review()
        self.home()

    def _setRotation(self, rotation):
        row = self.getCurrentImageData()
        updated = picturesDB5.update_rotation(FRAME_DB, row["id"], rotation)
        self._applyImageUpdate(updated)

    def _applyImageUpdate(self, updated):
        with self.varLock:
            self.currentImageData = updated
        self.showCurrentImage()
        picturesDB5.update_import_dbs(IMPORT_DIR,
                                     os.path.splitext(os.path.basename(FRAME_DB)), updated)

    def _rotateBy(self, degrees):
        rotation = self.currentImageData["rotation"]
        self._setRotation((rotation + degrees + 90) % 360 - 90)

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
        cur = self.getCurrentImageData()
        if cur is None and direction in ("prior", "next"):
            logger.debug("%s: no current picture", direction)
            return
        row = getattr(picturesDB5, direction)(FRAME_DB, cur)
        if row is None:
            logger.debug("%s: no matching picture", direction)
            return
        previous_anniversary = self.isShowingThisDay()
        step = {"home": "prior", "end": "next"}.get(direction, direction)
        visited = set()
        while row is not None and row["id"] not in visited:
            visited.add(row["id"])
            logger.debug("%s: row=%s", direction, row["id"])
            self.setCurrentImageData(row, False)
            if self.showCurrentImage():
                return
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
        if not self.animate and animate and not self.isCurrentImageShown():
            self.getNextImage()
        self.animate=animate
        writeToWebServer(f"b:running={animate}\n")
        self.getBrightness()
        if self.animationMenu is not None:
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

        if not self.animate:
            if not self.imageNameFrame:
                self.imageNameFrame, self.imageNameLabel = self._createStatusPanel(
                    self.getCurrentImageText(), BOTTOM)
        else:
            if self.imageNameFrame:
                self.imageNameFrame.destroy()
                self.imageNameLabel = None
                self.imageNameFrame = None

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
        panel = Frame(self.screen,
                      background="black",
                      highlightbackground=self.lastBorderColor,
                      highlightcolor=self.lastBorderColor,
                      highlightthickness=4)
        panel.pack(side=side)
        label = Label(panel,
                      background="black",
                      foreground=self.lastTextColor,
                      font=("bold testament", 20),
                      text=text)
        label.pack(side=BOTTOM)
        return panel, label

    def _setTextStatus(self, text):
        if not self.textFrame:
            self.textFrame, self.textLabel = self._createStatusPanel(text, TOP)
        else:
            self.textLabel["text"] = text

    def sendText(self,number,name):
        try :
            self._setTextStatus(f"Preparing text to {name} at {number}")

            title    = self.showingDayLabel['text']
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
            self.canvas.postscript(file = MMS_DIR+"cur.eps")
            with Image.open(WEB_DIR+"cur.eps") as jpg:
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
        return gui_menus.getPeopleMenu(self, menu, lambda: picturesDB5.get_groups(FRAME_DB), lambda: picturesDB5.get_people(FRAME_DB), writeToWebServer)

    def _publishPeopleSelection(self, pList):
        picturesDB5.assign_people(pList)
        writeToWebServer(f"s:selectedGroup={self.people['Any']['var'].get()}\n")
        writeToWebServer(f"a:selectedPeople={json.dumps(pList)}\n")

    def assignGroup(self):

        for v in self.people.values():
            if isinstance(v["var"],BooleanVar):
                v["var"].set(False)
                text = self.peopleMenu.entrycget(v["menuIndex"], "label")
                self.peopleMenu.entryconfigure(v["menuIndex"], label=" "+text[1:])

        if self.people["Any"]["var"].get() in self.groups:
            for p in self.groups[self.people["Any"]["var"].get()]:
                v = self.people[p]
                v["var"].set(True)
                text = self.peopleMenu.entrycget(v["menuIndex"], "label")
                self.peopleMenu.entryconfigure(v["menuIndex"], label="∙"+text[1:])


        pList = [p for p,v in self.people.items() if isinstance(v["var"],BooleanVar) and v["var"].get() ]
        self._publishPeopleSelection(pList)

    def assign_people(self):
        self.people["Any"]['var'].set("Other")
        pList = []
        for p,v in self.people.items():
            if isinstance(v["var"],BooleanVar) and v['var'].get():
                text = self.peopleMenu.entrycget(v["menuIndex"], "label")
                self.peopleMenu.entryconfigure(v["menuIndex"], label="∙"+text[1:])
                pList.append(p)

        self._publishPeopleSelection(pList)

def frameMain(argv=None,webServerProcess=None):
    prog = None
    global logger
    if argv is None:
        argv = sys.argv
    push_notifications.configure(argv[1:])
    logger = UnbufferedLogger(LOG_FILE,DEBUG,TRACE,ALSO_STDOUT,STARTEND,LOG_CLEAR_ON_START)
    picturesDB5.logger     = logger
    picturesDB5.IMPORT_DIR = IMPORT_DIR

    try:
        logger.info("____________starting___________")
        push_notifications.push_message(f"{HOSTNAME} frame display starting")

        for key in sorted(settings):
            value = settings[key]
            log_config_value(logger, HOSTNAME, key, value)
            os.environ[key.upper()] = str(value)
        logger.info("%s[%s] = '%s' (%s)",HOSTNAME,"PID",os.getpid(),type(os.getpid()))
        logger.info("%s[%s] = '%s' (%s)",HOSTNAME,"NICE",os.nice(10),type(os.nice(0)))
        if webServerProcess:
            logger.info("%s[%s] = '%s' (%s)",HOSTNAME,"WEBSERVERPID",
                        webServerProcess.pid,type(webServerProcess.pid))
            # Fixed executables and a PID from the child process; no shell.
            subprocess.run(("/usr/bin/sudo", "/usr/bin/renice", "-n", "-10",  # nosec B603
                            str(webServerProcess.pid)), stderr=subprocess.DEVNULL, check=False)

        animate = True
        if any(re.match("^-*h(e(l(p)?)?)?.*$", arg) for arg in argv[1:]):
            print("picture-frame.py [help] [--nopushover] [--no-auto-restart]")
            sys.exit()

        root=Tk()
        root.configure(background="black")
        screen_width = root.winfo_screenwidth()
        screen_height = root.winfo_screenheight()
        px = screen_width - 12
        py = screen_height - 12
        h = 2 * screen_height / 3
        w=math.ceil(float(h)*px/py)
        root.attributes("-topmost",True) #always on top
        root.attributes("-fullscreen", True) # fills the screen without title bar
        root.attributes("-zoomed", True) # fills the screen without title bar
        prog=Display(root,w,h,px,py,
                     animate=animate,
                     webServerProcess=webServerProcess)

        signal.signal(signal.SIGTERM, prog.quit)
        signal.signal(signal.SIGINT,  prog.quit)
        signal.signal(signal.SIGQUIT, prog.quit)

        prog.rootEmptyMenu=Menu(root)
        prog.rootMenu=Menu(root,font=("bold testament", 20),postcommand=prog.resetRestartTS)

        prog.setMenu(False)
        gui_menus.populate_and_bind(root, prog.rootMenu, prog, prog.resetRestartTS, prog.uptime,
                                     "", "", printEvent)

        prog.setAnimation(animate)

        prog.startWorkers()
        prog.job = root.after(1500,prog.poll)

        try:
            watch = (nullcontext() if "--no-auto-restart" in argv[1:] else
                     SourceWatch(root, os.path.dirname(os.path.abspath(__file__)),
                                 logger, web_dir=WEB_DIR if START_WEBSERVER else None,
                                 on_change=prog.restart))
            with watch:
                root.mainloop()
        except Exception as e:
            logException(e)
    except Exception as e:
        logException(e)
        try:
            print(e)
        except Exception as e:
            logException(e)
        if prog:
            prog.quit()
        sys.exit(1)

def main(argv=None):
    global frameReadFromWebServer
    global frameReadErrorFromWebServer
    global frameSendToWebServer

    gc.enable()

    if START_WEBSERVER:
        webServerProcess = web_server.start_server(WEB_DIR)
        frameSendToWebServer = webServerProcess.stdin
        frameReadFromWebServer = webServerProcess.stdout
        frameReadErrorFromWebServer = webServerProcess.stderr

        frameMain(argv,webServerProcess)
    else:
        frameMain(argv)

if __name__ == '__main__':
    sys.exit(main())
