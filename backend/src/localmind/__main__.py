"""Process entry point: `python -m localmind` or the `localmind` console script.

Uvicorn is started programmatically with an app object (no import strings, no reload) so the
same entry point works inside a PyInstaller bundle and under a Windows service wrapper.
"""

import multiprocessing

import uvicorn

from localmind.core.config import get_settings
from localmind.core.logging import configure_logging
from localmind.main import create_app


def main() -> None:
    # Lets document-processing child processes start inside a frozen (PyInstaller) build;
    # does nothing otherwise.
    multiprocessing.freeze_support()
    settings = get_settings()
    configure_logging(settings.log_level)
    uvicorn.run(
        create_app(settings),
        host=settings.host,
        port=settings.port,
        log_level=settings.log_level.lower(),
        timeout_graceful_shutdown=10,
    )


if __name__ == "__main__":
    main()
