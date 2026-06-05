"""
service.py — BackupDaemon Windows Service

Runs as a Windows Service so it receives SERVICE_CONTROL_PRESHUTDOWN,
giving the backup time to finish before Windows tears down networking.

Install:   python service.py install
Start:     python service.py start
Stop:      python service.py stop
Remove:    python service.py remove
Debug:     python service.py debug   (runs in console, Ctrl-C to stop)

Requires:  pip install pywin32
           After install, also run: python Scripts/pywin32_postinstall.py -install
"""

import logging
import sys
import threading
import os
from pathlib import Path

import win32serviceutil
import win32service
import win32event
import servicemanager

# Import the backup logic from daemon.py
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, SCRIPT_DIR)
from daemon import _load_config, _setup_logging, run_shutdown, run_startup


# How long (ms) we ask Windows to wait for us during preshutdown.
# 3 minutes is generous — most backups will be KB/MB of save files.
PRESHUTDOWN_TIMEOUT_MS = 3 * 60 * 1000

CONFIG_PATH = Path(__file__).parent / "config.toml"


class BackupDaemonService(win32serviceutil.ServiceFramework):
    _svc_name_         = "BackupDaemon"
    _svc_display_name_ = "BackupDaemon — Personal Backup Service"
    _svc_description_  = (
        "Backs up configured directories to a Samba share at shutdown. "
        "Drains queued backups at startup."
    )

    def __init__(self, args):
        win32serviceutil.ServiceFramework.__init__(self, args)
        # Event used to signal the service loop to exit
        self._stop_event = win32event.CreateEvent(None, 0, 0, None)
        self._backup_thread: threading.Thread | None = None

    # ------------------------------------------------------------------ #
    #  Service lifecycle
    # ------------------------------------------------------------------ #

    def GetAcceptedControls(self):
        # Accept both stop and preshutdown so we get the early warning
        result = win32serviceutil.ServiceFramework.GetAcceptedControls(self)
        result |= win32service.SERVICE_ACCEPT_PRESHUTDOWN
        return result

    def SvcDoStop(self):
        self.ReportServiceStatus(win32service.SERVICE_STOP_PENDING)
        win32event.SetEvent(self._stop_event)

    def SvcOtherEx(self, control, event_type, data):
        if control == win32service.SERVICE_CONTROL_PRESHUTDOWN:
            self._handle_preshutdown()
        else:
            win32serviceutil.ServiceFramework.SvcOtherEx(
                self, control, event_type, data
            )

    # ------------------------------------------------------------------ #
    #  Preshutdown — the core of why this is a service
    # ------------------------------------------------------------------ #

    def _handle_preshutdown(self):
        logger = logging.getLogger(__name__)
        logger.info("Preshutdown signal received — starting backup")

        # Tell Windows we need time. It won't proceed until we report
        # SERVICE_STOPPED or the timeout expires, whichever comes first.
        self.ReportServiceStatus(
            win32service.SERVICE_STOP_PENDING,
            waitHint=PRESHUTDOWN_TIMEOUT_MS,
        )

        try:
            config = _load_config(CONFIG_PATH)
            run_shutdown(config, logger)
            logger.info("Preshutdown backup complete — releasing shutdown")
        except Exception as e:
            logger.error("Preshutdown backup failed: %s", e)
        finally:
            # Always release shutdown even if backup errored — don't trap
            # the user on the shutdown screen indefinitely
            # self.ReportServiceStatus(win32service.SERVICE_STOPPED)
            win32event.SetEvent(self._stop_event)

    # ------------------------------------------------------------------ #
    #  Main service loop
    # ------------------------------------------------------------------ #

    def SvcRun(self):
        config = _load_config(CONFIG_PATH)
        _setup_logging(config.get("log_file"))
        logger = logging.getLogger(__name__)

        self.ReportServiceStatus(win32service.SERVICE_RUNNING)
        logger.info("BackupDaemon service started")

        # Run startup queue drain in a background thread so we don't
        # block the service from reporting RUNNING to the SCM
        self._backup_thread = threading.Thread(
            target=self._run_startup, args=(config, logger), daemon=True
        )
        self._backup_thread.start()

        # Idle until stop/preshutdown signal
        win32event.WaitForSingleObject(self._stop_event, win32event.INFINITE)
        logger.info("BackupDaemon service stopped")

    def _run_startup(self, config: dict, logger: logging.Logger) -> None:
        try:
            run_startup(config, logger)
        except Exception as e:
            logger.error("Startup queue drain failed: %s", e)


# ------------------------------------------------------------------ #
#  Entry point
# ------------------------------------------------------------------ #

if __name__ == "__main__":
    if len(sys.argv) == 1:
        # Called by SCM directly — hand off to servicemanager
        servicemanager.Initialize()
        servicemanager.PrepareToHostSingle(BackupDaemonService)
        servicemanager.StartServiceCtrlDispatcher()
    else:
        # Called from command line: install / start / stop / remove / debug
        win32serviceutil.HandleCommandLine(BackupDaemonService)