"""
Shared logging configuration for all entry points.

All processes (main.py, run_alloter.py, run_agent1.py, run_agent2.py) call
`setup_logging()` once at startup so every module's logger writes to the same
log file with consistent formatting.

Rotation policy:
- Daily at midnight (time-based).
- Also rotates when the file reaches `log_max_bytes` (size-based).
- Multiple size rotations on the same day are distinguished by a counter:
      logs/app.log.2026-03-31
      logs/app.log.2026-03-31.1
      logs/app.log.2026-03-31.2  ...
"""

import logging
import logging.handlers
import os
import sys
import time


class SizeAndTimeRotatingFileHandler(logging.handlers.TimedRotatingFileHandler):
    """
    Rotates daily at midnight OR when the file exceeds `max_bytes`.
    Whichever condition is met first triggers the rollover.
    Same-day size rotations receive an incrementing numeric suffix.
    """

    def __init__(self, filename: str, max_bytes: int = 5 * 1024 * 1024, **kwargs):
        super().__init__(filename, **kwargs)
        self.max_bytes = max_bytes
        self._size_triggered = False

    def shouldRollover(self, record: logging.LogRecord) -> bool:  # type: ignore[override]
        if self.stream and self.max_bytes > 0:
            self.stream.seek(0, 2)  # seek to end
            if self.stream.tell() >= self.max_bytes:
                self._size_triggered = True
                return True
        self._size_triggered = False
        return super().shouldRollover(record)

    def doRollover(self) -> None:
        if self.stream:
            self.stream.close()
            self.stream = None

        current_time = int(time.time())
        # Compute the timed suffix for the file being closed
        t = self.rolloverAt - self.interval
        dfn = self.rotation_filename(
            self.baseFilename + "." + time.strftime(self.suffix, time.localtime(t))
        )

        # If the same-day name already exists (prior size rotation), add a counter
        if os.path.exists(dfn):
            counter = 1
            while os.path.exists(f"{dfn}.{counter}"):
                counter += 1
            dfn = f"{dfn}.{counter}"

        self.rotate(self.baseFilename, dfn)

        if self.backupCount > 0:
            for s in self.getFilesToDelete():
                os.remove(s)

        if not self.delay:
            self.stream = self._open()

        # Advance rollover clock only for time-based rotation.
        # For size-based rotation keep rolloverAt at the next midnight.
        if not self._size_triggered:
            new_rollover_at = self.computeRollover(current_time)
            while new_rollover_at <= current_time:
                new_rollover_at += self.interval
            self.rolloverAt = new_rollover_at


def setup_logging() -> None:
    """Configure the root logger. Call exactly once at process startup."""
    from app.config import get_settings  # local import avoids circular import at module load

    settings = get_settings()
    log_level = getattr(logging, settings.log_level.upper(), logging.INFO)
    fmt = "%(asctime)s | %(levelname)-8s | %(name)s | %(message)s"
    formatter = logging.Formatter(fmt)

    handlers: list[logging.Handler] = [logging.StreamHandler(sys.stdout)]

    if settings.log_file:
        log_dir = os.path.dirname(settings.log_file)
        if log_dir:
            os.makedirs(log_dir, exist_ok=True)
        file_handler = SizeAndTimeRotatingFileHandler(
            filename=settings.log_file,
            max_bytes=settings.log_max_bytes,
            when="midnight",
            interval=1,
            backupCount=settings.log_backup_count,
            encoding="utf-8",
        )
        file_handler.setFormatter(formatter)
        handlers.append(file_handler)

    logging.basicConfig(level=log_level, format=fmt, handlers=handlers)
