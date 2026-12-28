"""OPENBLAS_NUM_THREADS: which value wins, and that run() puts it before numpy loads."""

import json
import logging
import os
import subprocess
import sys
import textwrap

import pytest

from nonoha_engine import arguments, openblas_num_threads
from nonoha_engine.openblas_num_threads import Choice, choose
from nonoha_engine.runtime_config import RuntimeConfig


def test_argument_wins_over_everything():
    assert choose(3, 2, {"OPENBLAS_NUM_THREADS": "4"}) == Choice(3, "argument")


def test_runtime_config_wins_over_environment():
    assert choose(None, 2, {"OPENBLAS_NUM_THREADS": "4"}) == Choice(2, "RuntimeConfig")


@pytest.mark.parametrize("name", openblas_num_threads.PERSON_VARIABLES)
def test_environment_wins_over_default(name):
    assert choose(None, None, {name: "4"}) == Choice(4, "environment")


def test_environment_in_openblas_order():
    environ = {"OMP_NUM_THREADS": "2", "GOTO_NUM_THREADS": "3", "OPENBLAS_NUM_THREADS": "4"}
    assert choose(None, None, environ) == Choice(4, "environment")
    del environ["OPENBLAS_NUM_THREADS"]
    assert choose(None, None, environ) == Choice(3, "environment")


def test_default_is_one():
    assert choose(None, None, {}) == Choice(1, "default")


def test_environment_that_is_no_count_falls_back_to_one():
    assert choose(None, None, {"OPENBLAS_NUM_THREADS": "all"}) == Choice(1, "default", refused=("OPENBLAS_NUM_THREADS", "all"))


def test_runtime_config_below_one_is_refused():
    with pytest.raises(ValueError):
        choose(None, 0, {})


@pytest.mark.parametrize("text", ["0", "-1", "two", "1.5"])
def test_argument_refuses_what_is_no_count(text, capsys):
    with pytest.raises(SystemExit):
        arguments.parse(RuntimeConfig(), "test", ["--openblas-num-threads", text])
    assert "--openblas-num-threads" in capsys.readouterr().err


def test_argument_takes_a_count():
    assert arguments.parse(RuntimeConfig(), "test", ["--openblas-num-threads", "2"]).openblas_num_threads == 2
    assert arguments.parse(RuntimeConfig(), "test", []).openblas_num_threads is None


def _clear(monkeypatch):
    for name in openblas_num_threads.PERSON_VARIABLES:
        monkeypatch.delenv(name, raising=False)


def test_put_writes_the_default(monkeypatch):
    _clear(monkeypatch)
    assert openblas_num_threads.put(None, None).count == 1
    assert os.environ["OPENBLAS_NUM_THREADS"] == "1"


def test_put_keeps_what_the_person_set(monkeypatch):
    _clear(monkeypatch)
    monkeypatch.setenv("GOTO_NUM_THREADS", "3")
    assert openblas_num_threads.put(None, None).source == "environment"
    assert "OPENBLAS_NUM_THREADS" not in os.environ


def test_argument_overrides_what_the_person_set(monkeypatch):
    _clear(monkeypatch)
    monkeypatch.setenv("OMP_NUM_THREADS", "4")
    openblas_num_threads.put(2, None)
    assert os.environ["OPENBLAS_NUM_THREADS"] == "2"
    # OpenMP's own variable is the person's and stays
    assert os.environ["OMP_NUM_THREADS"] == "4"


def test_numpy_loaded_first_is_warned(monkeypatch, caplog):
    _clear(monkeypatch)
    import numpy  # noqa: F401  (this test process has numpy already)
    choice = openblas_num_threads.put(None, None)
    assert choice.late
    with caplog.at_level(logging.INFO):
        openblas_num_threads.log(choice)
    assert "OPENBLAS_NUM_THREADS=1 (default)" in caplog.text
    assert "numpy was loaded before" in caplog.text


def test_refused_value_is_warned(caplog):
    with caplog.at_level(logging.WARNING):
        openblas_num_threads.log(Choice(1, "default", refused=("OMP_NUM_THREADS", "all")))
    assert "OMP_NUM_THREADS='all'" in caplog.text


def _python(code: str, *, environ: dict[str, str]) -> subprocess.CompletedProcess:
    env = {k: v for k, v in os.environ.items() if k not in openblas_num_threads.PERSON_VARIABLES}
    env.update(environ)
    return subprocess.run([sys.executable, "-c", textwrap.dedent(code)], check=False, env=env, capture_output=True, text=True, encoding="utf-8", timeout=120)


def test_importing_the_engine_loads_no_numpy():
    # src/main.py imports nonoha_engine and RuntimeConfig before run()
    done = _python(
        """
        import sys
        import nonoha_engine
        from nonoha_engine.runtime_config import RuntimeConfig
        print("numpy" in sys.modules)
        """,
        environ={},
    )
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip() == "False"


# run() as src/main.py calls it; the first import of numpy (the server's)
# reports what OPENBLAS_NUM_THREADS holds then, and stops the start there.
_RUN_UNTIL_NUMPY = """
    import importlib.abc, json, os, sys

    class AtNumpy(importlib.abc.MetaPathFinder):
        def find_spec(self, name, path=None, target=None):
            if name == "numpy":
                print(json.dumps(os.environ.get("OPENBLAS_NUM_THREADS")))
                sys.stdout.flush()
                os._exit(0)
            return None

    sys.meta_path.insert(0, AtNumpy())
    import nonoha_engine
    from nonoha_engine.runtime_config import RuntimeConfig
    sys.argv = ["main.py"] + ARGV
    nonoha_engine.run(RuntimeConfig(openblas_num_threads=CONFIGURED))
    print("numpy never loaded")
"""


@pytest.mark.parametrize(
    ("argv", "configured", "environ", "expected"),
    [
        ([], None, {}, "1"),
        (["--openblas-num-threads", "3"], 2, {"OPENBLAS_NUM_THREADS": "4"}, "3"),
        ([], 2, {"OPENBLAS_NUM_THREADS": "4"}, "2"),
        ([], None, {"OPENBLAS_NUM_THREADS": "4"}, "4"),
    ],
)
def test_run_puts_the_count_before_numpy_loads(argv, configured, environ, expected):
    code = _RUN_UNTIL_NUMPY.replace("ARGV", repr(argv)).replace("CONFIGURED", repr(configured))
    done = _python(code, environ=environ)
    assert done.returncode == 0, done.stderr
    assert json.loads(done.stdout.strip().splitlines()[0]) == expected


def test_small_products_do_not_fill_the_cores():
    # The engine's default reaching OpenBLAS: a small product every 5 ms (the
    # size of the pour sound's bubble sum) with the engine's start in front.
    # With OpenBLAS's own count its threads spin between the products and CPU
    # over wall rises above 1 (5 to 9 measured); with one thread it stays
    # well below. Accelerate (macOS) stays below either way.
    done = _python(
        """
        import json, sys, time
        sys.argv = ["main.py"]
        from nonoha_engine import arguments, openblas_num_threads
        from nonoha_engine.runtime_config import RuntimeConfig
        openblas_num_threads.put(arguments.parse(RuntimeConfig(), "test").openblas_num_threads, None)
        import numpy as np
        a = np.random.default_rng(0).standard_normal((3, 32))
        b = np.random.default_rng(1).standard_normal((32, 3000))
        for _ in range(20):
            a @ b
        wall, cpu = time.perf_counter(), time.process_time()
        for _ in range(200):
            a @ b
            time.sleep(0.005)
        print(json.dumps((time.process_time() - cpu) / (time.perf_counter() - wall)))
        """,
        environ={},
    )
    assert done.returncode == 0, done.stderr
    assert json.loads(done.stdout.strip()) < 1.0
