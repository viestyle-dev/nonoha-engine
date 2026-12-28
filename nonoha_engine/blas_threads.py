"""How many threads OpenBLAS may use: one unless the start says otherwise.

The numpy and scipy wheels for Linux (Raspberry Pi included) and Windows
carry OpenBLAS; the macOS wheels use Accelerate. OpenBLAS starts one thread
per core and hands even a small matrix product (3x32 by 32x3000) to all of
them; between the engine's blocks they spin. A graph that multiplies small
matrices every 50 ms then fills every core for no speed (measured on the
OpenBLAS wheels: CPU over wall 8.5 for that product, 1.0 with one thread).

Order: --blas-threads, then RuntimeConfig.blas_threads, then what the person
set in the OS environment (OPENBLAS_NUM_THREADS, GOTO_NUM_THREADS,
OMP_NUM_THREADS), then 1. A .env does not take part: OpenBLAS reads the
environment when numpy loads, before the engine reads the .env.

Two steps:
- ``put_default_before_numpy()`` runs before numpy is imported and puts
  OPENBLAS_NUM_THREADS=1 when the person set none, so OpenBLAS starts with
  one thread (no half second of spinning threads at load).
- ``apply(count)`` runs after the arguments are read and hands the count to
  every OpenBLAS numpy and scipy carry, through OpenBLAS's own
  set_num_threads (ctypes; no new dependency). It finds the libraries next
  to the packages (numpy/.dylibs, numpy.libs and the same for scipy), where
  the wheels put them. A numpy built against the system's OpenBLAS is not
  found; the log line says "no OpenBLAS" then.

This leans on how the scipy-openblas wheels name their library and its
functions (libscipy_openblas*, scipy_openblas_set_num_threads[64_]); a wheel
that renames them is caught by tests/test_blas_threads.py.
"""

import ctypes
import glob
import importlib.util
import logging
import os
import pathlib
from dataclasses import dataclass

logger = logging.getLogger(__name__)

# The variables OpenBLAS reads at load, in its own order of precedence
PERSON_VARIABLES = ("OPENBLAS_NUM_THREADS", "GOTO_NUM_THREADS", "OMP_NUM_THREADS")
DEFAULT_COUNT = 1
_SETTERS = (
    "scipy_openblas_set_num_threads64_",
    "scipy_openblas_set_num_threads",
    "openblas_set_num_threads64_",
    "openblas_set_num_threads",
)

# What the person had set before the engine put its default (None: nothing)
_person_value: str | None = None


def put_default_before_numpy() -> None:
    """Before numpy loads: one thread unless the person set a count."""
    global _person_value
    for name in PERSON_VARIABLES:
        if name in os.environ:
            _person_value = os.environ[name]
            return
    _person_value = None
    os.environ["OPENBLAS_NUM_THREADS"] = str(DEFAULT_COUNT)


def parse_count(text: str) -> int:
    """A thread count: a whole number of 1 or more (argparse's type)."""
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


def choose(argument: int | None, configured: int | None, person_value: str | None) -> Choice:
    if argument is not None:
        return Choice(argument, "argument")
    if configured is not None:
        return Choice(parse_count(str(configured)), "RuntimeConfig")
    if person_value is not None:
        try:
            return Choice(parse_count(person_value), "environment")
        except ValueError:
            # OpenBLAS itself falls back to its own default here; the engine
            # holds to one thread and says why
            logger.warning(f"OpenBLAS thread count {person_value!r} in the environment is not a whole number of 1 or more; using {DEFAULT_COUNT}")
    return Choice(DEFAULT_COUNT, "default")


def person_value() -> str | None:
    return _person_value


def library_paths() -> list[pathlib.Path]:
    """OpenBLAS libraries the numpy and scipy wheels carry (not imported here)."""
    paths: list[pathlib.Path] = []
    for package in ("numpy", "scipy"):
        spec = importlib.util.find_spec(package)
        if spec is None or spec.origin is None:
            continue
        folder = pathlib.Path(spec.origin).parent
        for pattern in (str(folder / ".dylibs" / "*openblas*"), str(folder.parent / f"{package}.libs" / "*openblas*")):
            paths.extend(pathlib.Path(p) for p in sorted(glob.glob(pattern)))
    return paths


def apply(count: int, paths: list[pathlib.Path] | None = None) -> list[str]:
    """Hand the count to each OpenBLAS found; returns the library names set."""
    done: list[str] = []
    for path in library_paths() if paths is None else paths:
        try:
            library = ctypes.CDLL(str(path))
        except OSError as e:
            logger.warning(f"OpenBLAS {path.name} could not be opened: {e}")
            continue
        for name in _SETTERS:
            setter = getattr(library, name, None)
            if setter is None:
                continue
            setter.argtypes = [ctypes.c_int]
            setter.restype = None
            setter(count)
            done.append(path.name)
            break
        else:
            logger.warning(f"OpenBLAS {path.name} has no set_num_threads function this engine knows")
    return done


def apply_and_log(argument: int | None, configured: int | None) -> Choice:
    choice = choose(argument, configured, _person_value)
    if choice.source == "environment":
        # OpenBLAS already read it when numpy loaded; a numpy loaded before
        # the engine put its default read it too
        names = [path.name for path in library_paths()]
    else:
        names = apply(choice.count)
    if names:
        logger.info(f"OpenBLAS threads: {choice.count} ({choice.source}; {', '.join(names)})")
    else:
        logger.info(f"OpenBLAS threads: no OpenBLAS in numpy or scipy (nothing to set; {choice.count} from {choice.source})")
    return choice
