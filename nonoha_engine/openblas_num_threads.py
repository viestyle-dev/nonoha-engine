"""OPENBLAS_NUM_THREADS: one unless the start says otherwise.

The numpy and scipy wheels for Linux (Raspberry Pi included) and Windows
carry OpenBLAS; the macOS wheels use Accelerate. OpenBLAS starts one thread
per core and hands even a small matrix product (3x32 by 32x3000) to all of
them; between the engine's blocks they spin. A graph that multiplies small
matrices every 50 ms then fills every core for no speed (measured on the
OpenBLAS wheels: CPU over wall 8.5 for that product, 1.0 with one thread).

What the engine does is only this: before numpy, scipy and the plugins load,
run() puts OPENBLAS_NUM_THREADS. Every OpenBLAS that loads afterwards reads
it, whichever library carries it. The engine does not look for libraries
and does not call into them, so it cannot promise the count:
- a library that loaded OpenBLAS before run() (a src/main.py importing
  numpy first) keeps the count it read then; the log warns when numpy was
  loaded already (other libraries are not looked at);
- an OpenBLAS that reads no environment, or another BLAS (Accelerate, MKL),
  is not reached.
Who needs the count for sure puts OPENBLAS_NUM_THREADS in the OS
environment, or RuntimeConfig.openblas_num_threads in src/main.py.

Order: --openblas-num-threads, then RuntimeConfig.openblas_num_threads, then
what the person set in the OS environment (OPENBLAS_NUM_THREADS,
GOTO_NUM_THREADS, OMP_NUM_THREADS, the order OpenBLAS reads them), then 1.
A .env does not take part: it is read after numpy has loaded.
"""

import logging
import os
import sys
from collections.abc import Mapping
from dataclasses import dataclass

logger = logging.getLogger(__name__)

NAME = "OPENBLAS_NUM_THREADS"
# The variables OpenBLAS reads at load, in its own order of precedence
PERSON_VARIABLES = (NAME, "GOTO_NUM_THREADS", "OMP_NUM_THREADS")
DEFAULT_COUNT = 1


def parse_count(text: str) -> int:
    """A thread count: a whole number of 1 or more."""
    try:
        count = int(text)
    except ValueError:
        raise ValueError(f"not a whole number: {text!r}") from None
    if count < 1:
        raise ValueError(f"must be 1 or more: {count}")
    return count


@dataclass(frozen=True)
class Choice:
    count: int
    # "argument", "RuntimeConfig", "environment" or "default"
    source: str
    # The variable and value the person had set but that is no count (then 1)
    refused: tuple[str, str] | None = None
    # numpy had loaded before the count was put: its OpenBLAS may keep its own
    late: bool = False


def choose(argument: int | None, configured: int | None, environ: Mapping[str, str]) -> Choice:
    if argument is not None:
        return Choice(argument, "argument")
    if configured is not None:
        return Choice(parse_count(str(configured)), "RuntimeConfig")
    for name in PERSON_VARIABLES:
        if name in environ:
            try:
                return Choice(parse_count(environ[name]), "environment")
            except ValueError:
                return Choice(DEFAULT_COUNT, "default", refused=(name, environ[name]))
    return Choice(DEFAULT_COUNT, "default")


def put(argument: int | None, configured: int | None) -> Choice:
    """Before numpy loads: decide the count and put OPENBLAS_NUM_THREADS.

    A count the person set in the environment is left as it is. Logging is
    not set up yet; log() says the result once it is.
    """
    choice = choose(argument, configured, os.environ)
    if choice.source != "environment":
        os.environ[NAME] = str(choice.count)
    if "numpy" in sys.modules:
        choice = Choice(choice.count, choice.source, choice.refused, late=True)
    return choice


def log(choice: Choice) -> None:
    if choice.refused is not None:
        name, value = choice.refused
        logger.warning(f"{name}={value!r} in the environment is not a whole number of 1 or more; {NAME} put to {DEFAULT_COUNT}")
    logger.info(f"{NAME}={choice.count} ({choice.source})")
    if choice.late:
        logger.warning(
            f"numpy was loaded before the engine put {NAME}; its OpenBLAS may keep the count it read then "
            f"(import numpy after nonoha_engine.run() starts, or set {NAME} in the OS environment)"
        )
