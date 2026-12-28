"""The start's command line, read before numpy loads.

run() reads it first: --openblas-num-threads has to be known before the
server (and with it numpy) is imported. Nothing here imports numpy.
"""

import argparse

from . import openblas_num_threads
from .runtime_config import RuntimeConfig


def _count(text: str) -> int:
    try:
        return openblas_num_threads.parse_count(text)
    except ValueError as e:
        raise argparse.ArgumentTypeError(str(e)) from None


def parse(runtime_config: RuntimeConfig, version: str, argv: list[str] | None = None) -> argparse.Namespace:
    """The start's arguments (argv None: sys.argv); --help and --version exit here."""
    parser = argparse.ArgumentParser(
        description=f"nonoha engine v{version}",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )

    parser.add_argument(
        "--version",
        action="version",
        version=f"nonoha-engine {version}",
        help="Show version information",
    )

    parser.add_argument(
        "--host",
        type=str,
        default=runtime_config.default_host,
        help="Bind socket to this host (0.0.0.0 for external access, 127.0.0.1 for local only)",
    )

    parser.add_argument(
        "--port",
        type=int,
        default=runtime_config.default_port,
        help="Port number to listen for connections",
    )

    parser.add_argument(
        "--vnf",
        type=str,
        default=None,
        help="VNF file path",
        dest="vnf_file_path",
    )

    parser.add_argument(
        "--plugins",
        type=str,
        default=None,
        help="Path to the plugins directory",
        dest="plugins_path",
    )

    parser.add_argument(
        "--editor-html",
        type=str,
        default=None,
        help="Path to the editor_html directory (overrides auto-detection from engine root)",
        dest="editor_html_path",
    )

    parser.add_argument(
        "--log-level",
        type=str,
        default="INFO",
        choices=["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"],
        help="Set the logging level",
        dest="log_level",
    )

    parser.add_argument(
        "--debug-save-log",
        action="store_true",
        help="Save logs to file automatically for debugging (logs/nonoha_engine_YYYYMMDD_HHMMSS_PID.log)",
        dest="debug_save_log",
    )

    parser.add_argument(
        "--readonly",
        action="store_true",
        help="Read-only mode: changes are not persisted to disk",
    )

    parser.add_argument(
        "--on-graph-error",
        choices=["stop", "continue"],
        default="stop",
        dest="on_graph_error",
        help="When a graph of the startup list cannot be loaded: 'stop' ends the start, "
        "'continue' starts the engine without that graph (GET /node-flow/flow says why it is missing)",
    )

    parser.add_argument(
        "--inspector",
        choices=["on", "off"],
        default=None,
        help="Inspector WebSocket endpoint for live port sampling (default: on unless the build turned it off)",
    )

    parser.add_argument(
        "--allow-host",
        action="append",
        default=[],
        metavar="NAME",
        help="Accept this Host name (tunnels, VPN or company DNS names; a leading dot also allows subdomains, e.g. .ngrok-free.app). Repeatable",
        dest="allow_hosts",
    )

    parser.add_argument(
        "--allow-origin",
        action="append",
        default=[],
        metavar="ORIGIN",
        help="Accept requests from pages at this origin (e.g. https://dash.example.com). Repeatable",
        dest="allow_origins",
    )

    parser.add_argument(
        "--env-file",
        type=str,
        default=None,
        metavar="PATH",
        help="The .env file with this deployment's environment values (default: the per-user folder of RuntimeConfig.app_id, else none)",
        dest="env_file",
    )

    parser.add_argument(
        "--anonymous-level",
        choices=("none", "interact", "use", "full"),
        default=None,
        help="What a client without a token may do (never more than the program allows; default: what it allows)",
        dest="anonymous_level",
    )

    parser.add_argument(
        "--access-file",
        type=str,
        default=None,
        metavar="PATH",
        help="The token list (default: the per-user folder of RuntimeConfig.app_id, else none)",
        dest="access_file",
    )

    parser.add_argument(
        "--openblas-num-threads",
        type=_count,
        default=None,
        metavar="N",
        help="OPENBLAS_NUM_THREADS put before numpy, scipy and the plugins load (Linux and Windows wheels carry OpenBLAS; "
        "a library loaded before the start keeps its own count). "
        "Default: RuntimeConfig.openblas_num_threads, else OPENBLAS_NUM_THREADS / GOTO_NUM_THREADS / OMP_NUM_THREADS, else 1",
        dest="openblas_num_threads",
    )

    subparsers = parser.add_subparsers(dest="subparser")

    access_parser = subparsers.add_parser(
        "access",
        help="Change the token list while no engine runs with it (a running engine: its API)",
    )
    access_commands = access_parser.add_subparsers(dest="access_command", required=True)
    issue_parser = access_commands.add_parser("issue", help="Issue a token; its value is shown this once")
    issue_parser.add_argument("name")
    issue_parser.add_argument("--level", choices=("interact", "use", "full"), required=True)
    issue_parser.add_argument("--json", action="store_true")
    list_parser = access_commands.add_parser("list", help="The tokens (never their values)")
    list_parser.add_argument("--json", action="store_true")
    revoke_parser = access_commands.add_parser("revoke", help="Revoke a token by its id")
    revoke_parser.add_argument("token_id")
    anonymous_parser = access_commands.add_parser("anonymous", help="What a client without a token may do")
    anonymous_parser.add_argument("level", choices=("none", "interact", "use", "full"))

    encrypt_parser = subparsers.add_parser(
        "encrypt-graphs",
        help="Encrypt every graph file of a flow folder in place (the key is read from stdin)",
    )
    encrypt_parser.add_argument("vnf_file_path", metavar="VNF", help="The flow folder (.vnf)")

    catalog_parser = subparsers.add_parser(
        "catalog",
        help="Write node catalog as JSON to a file",
    )
    catalog_parser.add_argument(
        "-o",
        "--output",
        required=True,
        help="Output file path for JSON catalog",
    )

    return parser.parse_args(argv)
