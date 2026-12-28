"""nonoha engine: ``run(RuntimeConfig(...))`` starts it.

Importing this package loads no numpy. run() reads the arguments, puts
OPENBLAS_NUM_THREADS, and only then imports the server, which loads numpy,
scipy and the plugins (openblas_num_threads.py says why).
"""

import asyncio
import logging
import sys

from . import arguments, openblas_num_threads
from .runtime_config import RuntimeConfig

__version__ = "1.4.0"

logger = logging.getLogger(__name__)


def _utf8_stdio() -> None:
    """The engine reads and writes UTF-8 on its standard streams.

    Python 3.11 uses the locale's encoding when a stream is a pipe (cp1252,
    cp932 on Windows): a host reading the output as UTF-8 would see garbled
    text, and print() could fail on a character the code page lacks. A
    stream that is missing (a windowed build) or cannot be reconfigured is
    left alone.
    """
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(encoding="utf-8", errors="backslashreplace")


def run(runtime_config: RuntimeConfig):
    _utf8_stdio()
    args = arguments.parse(runtime_config, __version__)
    # Before numpy, scipy and the plugins load
    openblas = openblas_num_threads.put(args.openblas_num_threads, runtime_config.openblas_num_threads)

    from . import server

    loop = asyncio.get_event_loop()

    try:
        # asyncio.run(main()) # <- 終了時に非同期のfinalize()がすべて実行されない.
        loop.run_until_complete(server.main(runtime_config, args, openblas))
    except KeyboardInterrupt:
        logger.info("run() - KeyboardInterrupt")

    logger.info("run() - Exit")
