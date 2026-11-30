#! /usr/bin/env python3

import gc
import os
import re
import sys
import threading
import logging
import inspect
from functools import wraps
from logging.handlers import RotatingFileHandler
import psutil

STARTEND = False
logger = None

# decorator to log start/end of function call
def startEnd(func):
    @wraps(func)
    def startEndInner(*args, **kwargs):
        if STARTEND and logger is not None:
            logger.startFunc(func.__name__)
        retVal=func(*args, **kwargs)
        if STARTEND and logger is not None:
            logger.endFunc(func.__name__)
        return retVal

    return startEndInner

def write_flush(args,w=sys.stdout.write):
    try:
        w(args)
        sys.stdout.flush()
    except (OSError, ValueError):
        return

class AppFilter(logging.Filter):
    def filter(self, record):
        tries=0
        frame = inspect.currentframe().f_back.f_back
        func="????"
        fn="??"
        ln="-1"
        stepOut=False
        while frame and tries < 10:
            func=frame.f_code.co_name
            ln=frame.f_lineno
            fn=frame.f_code.co_filename
            if func == "debug":
                record.levelname = "DEBUG"
            if func in ("startFunc", "endFunc"):
                b="_"
                s=">"
                e="<"
                mtries=0
                mainFrame=frame.f_back.f_back
                while mainFrame and mtries<10:
                    mainFrame = mainFrame.f_back
                    mtries+=1
                    b+="_"
                    s+=">"
                    e+="<"
                if func == "startFunc":
                    func=frame.f_back.f_code.co_name
                    if record.msg != "":
                        func=record.msg
                    record.msg="%s%s%s"%(b,func,s)
                if func == "endFunc":
                    func=frame.f_back.f_code.co_name
                    if record.msg != "":
                        func=record.msg
                    record.msg="%s%s%s"%(b,func,e)
            if ( fn == __file__ and
                 re.match('^(info|warning|error|debug|exception|critical|print).*$',func) ):
                frame = frame.f_back
                stepOut = True
            elif ( fn != __file__ and stepOut ) :
                break
            else:
                frame = frame.f_back
            tries+=1
        record.funcName = func
        record.pathname = fn
        record.filename = os.path.basename(fn)
        record.lineno   = ln
        record.tid      = threading.get_ident() % 1000
        return True

class UnbufferedLogger():
    logger = None
    log_handler = None

    def __init__(self,logFile,
                 DEBUG=False,
                 TRACE=False,
                 ALSO_STDOUT=False,
                 START_END=False,
                 CLEAR_ON_START=False):
        global STARTEND, logger

        if CLEAR_ON_START and os.path.exists(logFile):
            os.remove(logFile)

        STARTEND = START_END
        self.TRACE=TRACE
        log_formatter = logging.Formatter('%(asctime)s %(levelname)9s ' +
                                          '%(tid)3s %(funcName)20s#%(lineno)04d: %(message)s')

        self.log_handler = RotatingFileHandler(logFile, mode='a', maxBytes=5*1024*1024,
                                               backupCount=2, encoding=None, delay=0)
        self.log_handler.setFormatter(log_formatter)

        self.logger = logging.getLogger(__name__)

        self.logger.addFilter(AppFilter())

        self.logger.setLevel(logging.INFO)
        self.log_handler.setLevel(logging.INFO)
        if DEBUG:
            self.logger.setLevel(logging.DEBUG)
            self.log_handler.setLevel(logging.DEBUG)

        self.logger.addHandler(self.log_handler)
        logger = self
        if ALSO_STDOUT:
            self.logger.addHandler(logging.StreamHandler(sys.stdout))

    def flush(self):
        [ h.flush() for h in self.logger.handlers ]

    def info(self, message, *args, **kwargs):
        if self.TRACE:
            kwargs['stack_info'] = True
        self.logger.info(message, *args, **kwargs)
        self.flush()

    def warning(self, message, *args, **kwargs):
        if self.TRACE:
            kwargs['stack_info'] = True
        self.logger.warning(message, *args, **kwargs)
        self.flush()

    def error(self, message, *args, **kwargs):
        if self.TRACE:
            kwargs['stack_info'] = True
        self.logger.error(message, *args, **kwargs)
        self.flush()

    def debug(self, message, *args, **kwargs):
        if self.TRACE:
            kwargs['stack_info'] = True
        self.logger.debug(message, *args, **kwargs)
        self.flush()

    def exception(self, message, *args, **kwargs):
        if self.TRACE:
            kwargs['stack_info'] = True
        self.logger.exception(message, *args,**kwargs)
        self.flush()

    def critical(self, message, *args, **kwargs):
        if self.TRACE:
            kwargs['stack_info'] = True
        self.logger.critical(message, *args,**kwargs)
        self.flush()

    def startFunc(self, message, *args,**kwargs):
        if self.TRACE:
            kwargs['stack_info'] = True
        self.logger.debug(message, *args,**kwargs)
        self.flush()

    def endFunc(self, message, *args,**kwargs):
        if self.TRACE:
            kwargs['stack_info'] = True
        self.logger.debug(message, *args,**kwargs)
        self.flush()

    def machineInfo(self, image_count=0):
        vm = psutil.virtual_memory()
        freq = psutil.cpu_freq()
        freq = freq.current if freq else 0
        self.logger.info("memTot: %.3fGB, memAvl: %.3fGB, used: %.2f%%, "+
                         "swap: %d%%, load: %s, #cpus: %d, freq: %dMhz, "+
                         "imFiles: #%d",
                         (vm.total/1024**3), (vm.available/1024**3), vm.percent,
                         psutil.swap_memory().percent, os.getloadavg(),
                         psutil.cpu_count(), freq, image_count)
        if os.path.exists('/proc/net/wireless'):
            with open('/proc/net/wireless', 'r') as myfile:
                for line in myfile:
                    self.logger.info(line.rstrip())
        gc.collect()
        self.log_handler.flush()

class StreamToLogger(object):
    """
    Fake file-like stream object that redirects writes to a logger instance.
    """
    def __init__(self, logger, log_level=logging.INFO):
        self.logger = logger
        self.log_level = log_level

    def write(self, buf):
        for line in buf.rstrip().splitlines():
            self.logger.log(self.log_level, line.rstrip())
