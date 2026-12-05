"""NightGuard application entry point."""

from __future__ import annotations

import argparse

from nightguard.ui import run


def main(argv: list[str] | None = None) -> None:
    """Launch the NightGuard desktop application."""
    parser = argparse.ArgumentParser(description="NightGuard glucose monitor")
    parser.add_argument(
        "--simulate",
        action="store_true",
        help="Launch isolated simulation mode (no MongoDB, no keyring).",
    )
    args = parser.parse_args(argv)
    run(simulation=args.simulate)


if __name__ == "__main__":
    main()
