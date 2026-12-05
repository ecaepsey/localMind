import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path

# Log records must never include message content or credentials; log identifiers and sizes only.
LOG_FORMAT = "%(asctime)s %(levelname)s %(name)s: %(message)s"
# The installed app keeps a few small log files instead of growing one forever.
LOG_FILE_BYTES = 2 * 1024 * 1024
LOG_FILE_COUNT = 3


def configure_logging(level: str, log_file: Path | None = None) -> None:
    if log_file is None:
        logging.basicConfig(level=level.upper(), format=LOG_FORMAT)
        return
    log_file.parent.mkdir(parents=True, exist_ok=True)
    handler = RotatingFileHandler(
        log_file, maxBytes=LOG_FILE_BYTES, backupCount=LOG_FILE_COUNT, encoding="utf-8"
    )
    handler.setFormatter(logging.Formatter(LOG_FORMAT))
    logging.basicConfig(level=level.upper(), handlers=[handler], force=True)
