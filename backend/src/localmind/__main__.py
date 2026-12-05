"""Process entry point: `python -m localmind` or the `localmind` console script.

Uvicorn is started programmatically with an app object (no import strings, no reload) so the
same entry point works inside a PyInstaller bundle. The installed app starts through
`localmind.desktop.launcher`, which runs this server as a child process.
"""

import multiprocessing

import uvicorn

from localmind.core.config import Settings, get_settings
from localmind.core.logging import configure_logging
from localmind.main import create_app


def run_server(settings: Settings) -> int:
    configure_logging(settings.log_level, settings.log_file)
    app = create_app(settings)
    server = uvicorn.Server(
        uvicorn.Config(
            app,
            host=settings.host,
            port=settings.port,
            log_level=settings.log_level.lower(),
            timeout_graceful_shutdown=10,
            log_config=None if settings.log_file else uvicorn.config.LOGGING_CONFIG,
        )
    )
    # POST /system/shutdown asks this server to stop (Quit in the app, the Stop shortcut).
    app.state.server = server
    server.run()
    return 0


def main() -> None:
    # Lets document-processing child processes start inside a frozen (PyInstaller) build;
    # does nothing otherwise.
    multiprocessing.freeze_support()
    run_server(get_settings())


if __name__ == "__main__":
    main()
