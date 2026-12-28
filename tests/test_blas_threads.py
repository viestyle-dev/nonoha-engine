"""OpenBLAS thread count: which value wins, and that it reaches OpenBLAS."""

import argparse
import ctypes
import logging
import pathlib

import pytest

import nonoha_engine
from nonoha_engine import blas_threads


@pytest.fixture(autouse=True)
def _keep_person_value(monkeypatch):
    # put_default_before_numpy() writes the module's record; each test gets its own
    monkeypatch.setattr(blas_threads, "_person_value", None)


def test_argument_wins_over_everything():
    assert blas_threads.choose(3, 2, "4") == blas_threads.Choice(3, "argument")


def test_runtime_config_wins_over_environment():
    assert blas_threads.choose(None, 2, "4") == blas_threads.Choice(2, "RuntimeConfig")


def test_environment_wins_over_default():
    assert blas_threads.choose(None, None, "4") == blas_threads.Choice(4, "environment")


def test_default_is_one():
    assert blas_threads.choose(None, None, None) == blas_threads.Choice(1, "default")


def test_environment_that_is_no_count_falls_back_to_one(caplog):
    with caplog.at_level(logging.WARNING):
        assert blas_threads.choose(None, None, "all") == blas_threads.Choice(1, "default")
    assert "'all'" in caplog.text


def test_runtime_config_below_one_is_refused():
    with pytest.raises(ValueError):
        blas_threads.choose(None, 0, None)


@pytest.mark.parametrize("text", ["0", "-1", "two", "1.5"])
def test_argument_refuses_what_is_no_count(text):
    with pytest.raises(argparse.ArgumentTypeError):
        nonoha_engine._blas_thread_count(text)


def test_argument_takes_a_count():
    assert nonoha_engine._blas_thread_count("2") == 2


def test_default_put_when_the_person_set_none(monkeypatch):
    for name in blas_threads.PERSON_VARIABLES:
        monkeypatch.delenv(name, raising=False)
    blas_threads.put_default_before_numpy()
    import os
    assert os.environ["OPENBLAS_NUM_THREADS"] == "1"
    assert blas_threads.person_value() is None


@pytest.mark.parametrize("name", blas_threads.PERSON_VARIABLES)
def test_count_the_person_set_is_kept(monkeypatch, name):
    for other in blas_threads.PERSON_VARIABLES:
        monkeypatch.delenv(other, raising=False)
    monkeypatch.setenv(name, "3")
    blas_threads.put_default_before_numpy()
    import os
    assert blas_threads.person_value() == "3"
    if name != "OPENBLAS_NUM_THREADS":
        # Not overridden by the engine's default
        assert "OPENBLAS_NUM_THREADS" not in os.environ


def test_nothing_to_set_without_openblas(monkeypatch, caplog):
    # macOS wheels (Accelerate): no OpenBLAS next to numpy or scipy
    monkeypatch.setattr(blas_threads, "library_paths", lambda: [])
    with caplog.at_level(logging.INFO):
        choice = blas_threads.apply_and_log(None, None)
    assert choice.count == 1
    assert "no OpenBLAS" in caplog.text


def test_library_that_cannot_be_opened_is_reported(tmp_path, caplog):
    missing = tmp_path / "libscipy_openblas_missing.so"
    with caplog.at_level(logging.WARNING):
        assert blas_threads.apply(1, [missing]) == []
    assert missing.name in caplog.text


def _getter(path: pathlib.Path):
    library = ctypes.CDLL(str(path))
    for name in ("scipy_openblas_get_num_threads64_", "scipy_openblas_get_num_threads",
                 "openblas_get_num_threads64_", "openblas_get_num_threads"):
        getter = getattr(library, name, None)
        if getter is not None:
            return getter
    raise AssertionError(f"{path.name}: no get_num_threads")


def test_count_reaches_every_openblas_the_wheels_carry():
    # On Linux and Windows the numpy and scipy wheels carry OpenBLAS: each
    # must take the count (a wheel that renames its functions fails here).
    # macOS wheels carry none, and the list is empty.
    paths = blas_threads.library_paths()
    assert sorted(blas_threads.apply(2, paths)) == sorted(p.name for p in paths)
    assert [_getter(p)() for p in paths] == [2] * len(paths)
    blas_threads.apply(1, paths)
    assert [_getter(p)() for p in paths] == [1] * len(paths)
