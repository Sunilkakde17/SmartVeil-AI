import os
import time

import cv2
from PySide6.QtCore import QThread, Signal, QMutex
from PySide6.QtGui import QImage


class CameraWorker(QThread):
    """Reads an RTSP stream, optionally runs AI, and emits frames to the GUI.

    Reconnects automatically when the stream drops.
    """

    frame_ready = Signal(QImage, str, bool, list)
    disconnected = Signal(str)

    RECONNECT_DELAY = 5.0      # seconds between reconnect attempts
    AI_DETECT_EVERY = 5        # run YOLO on every Nth frame

    def __init__(self, name: str, url: str, transport: str = "tcp",
                 max_fps: int = 15):
        super().__init__()
        self.name = name
        self.url = url
        self.transport = transport if transport in ("tcp", "udp") else "tcp"
        self._max_fps = max(1, int(max_fps))
        self._min_interval = 1.0 / self._max_fps
        self._running = False
        self._cap = None
        self._mutex = QMutex()
        self._latest_frame = None
        self._ai_enabled = False
        self._ai_processor = None
        self._ai_counter = 0

    # ------------------------------------------------------------------ run
    def _open(self) -> bool:
        # Must be set before VideoCapture is created
        os.environ["OPENCV_FFMPEG_CAPTURE_OPTIONS"] = f"rtsp_transport;{self.transport}"
        self._cap = cv2.VideoCapture(self.url, cv2.CAP_FFMPEG)
        self._cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
        self._cap.set(cv2.CAP_PROP_OPEN_TIMEOUT_MSEC, 3000)
        self._cap.set(cv2.CAP_PROP_READ_TIMEOUT_MSEC, 3000)
        return self._cap.isOpened()

    def _sleep_interruptible(self, seconds: float):
        end = time.monotonic() + seconds
        while self._running and time.monotonic() < end:
            time.sleep(0.1)

    def run(self):
        self._running = True
        while self._running:
            if self._open():
                self._read_loop()
            self._cleanup()
            if not self._running:
                break
            self.disconnected.emit(self.name)
            self._sleep_interruptible(self.RECONNECT_DELAY)
        self._cleanup()

    def _read_loop(self):
        last_emit = 0.0
        while self._running and self._cap is not None and self._cap.isOpened():
            try:
                ret, frame = self._cap.read()
            except Exception:
                return
            if not ret or frame is None:
                return

            self._mutex.lock()
            self._latest_frame = frame
            self._mutex.unlock()

            motion = False
            detections = []
            display = frame

            processor = self._ai_processor
            if self._ai_enabled and processor is not None:
                run_det = (self._ai_counter % self.AI_DETECT_EVERY == 0)
                display, motion, detections = processor.process(frame, run_detection=run_det)
            self._ai_counter += 1

            now = time.monotonic()
            if now - last_emit >= self._min_interval:
                rgb = cv2.cvtColor(display, cv2.COLOR_BGR2RGB)
                h, w, ch = rgb.shape
                qimg = QImage(rgb.data, w, h, ch * w, QImage.Format.Format_RGB888)
                self.frame_ready.emit(qimg.copy(), self.name, motion, detections)
                last_emit = now
            else:
                time.sleep(0.001)

    # ------------------------------------------------------------------ AI
    def enable_ai(self, motion: bool = True, detection: bool = False):
        from app.ai_processor import AIProcessor
        self._ai_processor = AIProcessor(enable_motion=motion, enable_detection=detection)
        self._ai_enabled = True
        self._ai_counter = 0

    def disable_ai(self):
        self._ai_enabled = False
        self._ai_processor = None

    def get_ai_status(self) -> bool:
        return self._ai_enabled

    # ------------------------------------------------------------- helpers
    def get_latest_frame(self):
        self._mutex.lock()
        frame = self._latest_frame.copy() if self._latest_frame is not None else None
        self._mutex.unlock()
        return frame

    def request_stop(self):
        """Ask the thread to finish without blocking (call stop() afterwards)."""
        self._running = False

    def stop(self):
        self._running = False
        if self.isRunning():
            self.wait(5000)
        self._cleanup()

    def _cleanup(self):
        if self._cap is not None:
            self._cap.release()
            self._cap = None
