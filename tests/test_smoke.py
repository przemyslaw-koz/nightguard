"""Smoke tests for Milestone 0 — import safety without GUI or network."""

from __future__ import annotations


def test_nightguard_package_imports() -> None:
    """Package import must not open a window, connect to a network, or need secrets."""
    import nightguard

    assert nightguard.__version__


def test_ui_module_imports_without_starting_app() -> None:
    """UI module import must not start the event loop or create a window."""
    import nightguard.ui as ui

    assert callable(ui.create_app)
    assert callable(ui.run)


def test_main_module_imports_without_launching() -> None:
    """Entry module import must not launch the GUI."""
    import main as main_module

    assert callable(main_module.main)
