"""Minimal CustomTkinter UI for NightGuard (Milestone 0)."""

from __future__ import annotations

import customtkinter as ctk


class NightGuardApp(ctk.CTk):
    """Main application window with placeholder glucose display."""

    def __init__(self) -> None:
        super().__init__()

        self.title("NightGuard")
        self.geometry("420x480")
        self.minsize(360, 400)

        ctk.set_appearance_mode("dark")
        ctk.set_default_color_theme("dark-blue")

        self._build_layout()

    def _build_layout(self) -> None:
        container = ctk.CTkFrame(self, fg_color="transparent")
        container.pack(expand=True, fill="both", padx=24, pady=24)

        center = ctk.CTkFrame(container, fg_color="transparent")
        center.place(relx=0.5, rely=0.45, anchor="center")

        self.glucose_label = ctk.CTkLabel(
            center,
            text="---",
            font=ctk.CTkFont(size=72, weight="bold"),
        )
        self.glucose_label.pack()

        self.unit_label = ctk.CTkLabel(
            center,
            text="mg/dL",
            font=ctk.CTkFont(size=18),
        )
        self.unit_label.pack(pady=(4, 20))

        self.status_label = ctk.CTkLabel(
            center,
            text="Not connected",
            font=ctk.CTkFont(size=14),
            text_color=("gray40", "gray65"),
        )
        self.status_label.pack()

        self.footer_label = ctk.CTkLabel(
            container,
            text="NightGuard — Development build",
            font=ctk.CTkFont(size=11),
            text_color=("gray50", "gray55"),
        )
        self.footer_label.pack(side="bottom", pady=(0, 4))


def create_app() -> NightGuardApp:
    """Create the application window without starting the event loop."""
    return NightGuardApp()


def run() -> None:
    """Create the application and start the GUI event loop."""
    app = create_app()
    app.mainloop()
