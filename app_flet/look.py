"""Colours and small pieces that every screen uses. The colours are those of report.html, so both look like one thing.

A status is never told by colour alone: a sign and a word always stand next to it.
"""

import flet as ft

BLUE = "#257de0"
GOOD, WARNING, CRITICAL, MUTED = "#0aac23", "#fbb315", "#dc3c3d", "#8a8a8a"
STATUS = {"OK": (GOOD, ft.Icons.CHECK), "NOTE": (WARNING, ft.Icons.PRIORITY_HIGH), "FAIL": (CRITICAL, ft.Icons.CLOSE),
          "NOT_CHECKED": (MUTED, ft.Icons.REMOVE)}
WORDS = {"OK": "OK", "NOTE": "NOTE", "FAIL": "FAIL", "NOT_CHECKED": "Not checked"}
SOFT = ft.Colors.ON_SURFACE_VARIANT
WIDE, TALL = 600, 480       # from this size on, the menu stands at the side. A phone on its side has it at the bottom
TOUCH = 48                  # a finger needs this much, in dp. Material Design and Android's own checks ask for it


def themes() -> tuple[ft.Theme, ft.Theme]:
    light = ft.ColorScheme(primary=BLUE, on_primary="#ffffff", surface="#f6f6f4", on_surface="#191919",
                           on_surface_variant="#5f5f5f", surface_container_low="#ffffff", outline_variant="#e2e2df",
                           secondary_container="#dbe9fa", on_secondary_container="#0d3a6e", error=CRITICAL)
    dark = ft.ColorScheme(primary="#6bacf5", on_primary="#0b1c2e", surface="#111111", on_surface="#efefef",
                          on_surface_variant="#a6a6a6", surface_container_low="#191919", outline_variant="#323232",
                          secondary_container="#1c3757", on_secondary_container="#cfe3fb", error="#f07172")
    # On a desktop Flutter makes everything smaller by itself. But there are laptops that people touch.
    size = {"use_material3": True, "visual_density": ft.VisualDensity.STANDARD,
            "material_tap_target_size": ft.MaterialTapTargetSize.PADDED}
    return ft.Theme(color_scheme=light, **size), ft.Theme(color_scheme=dark, **size)


def title(text: str) -> ft.Text:
    return ft.Text(text, size=26, weight=ft.FontWeight.W_600)


def head(text: str) -> ft.Text:
    return ft.Text(text, size=17, weight=ft.FontWeight.W_600)


def soft(text: str, size: int = 14, **more) -> ft.Text:
    return ft.Text(text, size=size, color=SOFT, **more)


def card(*controls: ft.Control, spacing: int = 10, **more) -> ft.Container:
    return ft.Container(content=ft.Column(list(controls), spacing=spacing, tight=True), padding=20, border_radius=12,
                        bgcolor=ft.Colors.SURFACE_CONTAINER_LOW,
                        border=ft.Border.all(1, ft.Colors.OUTLINE_VARIANT), **more)


def sign(status: str, size: int = 22) -> ft.Container:
    colour, icon = STATUS[status]
    return ft.Container(content=ft.Icon(icon, size=size * 0.68, color="#ffffff" if status == "FAIL" else "#191919"),
                        width=size, height=size, border_radius=size / 2, bgcolor=colour,
                        alignment=ft.Alignment.CENTER)


def badge(text: str, status: str | None = None, tooltip: str | None = None) -> ft.Container:
    parts = [sign(status, 18)] if status else []
    return ft.Container(content=ft.Row([*parts, ft.Text(text, size=13, weight=ft.FontWeight.W_500)], spacing=8,
                                       tight=True),
                        padding=ft.Padding.symmetric(vertical=6, horizontal=12), border_radius=20, tooltip=tooltip,
                        border=ft.Border.all(1, ft.Colors.OUTLINE_VARIANT))


def value(metric: dict) -> str:
    """`wrong_products 0` in words that fit into a table."""
    told, unit = metric["value"], metric.get("unit") or ""
    if told is None or isinstance(told, bool):
        told = {True: "yes", False: "no", None: "–"}[told]
    after = "" if metric["value"] is None or unit in ("", "count", "ratio", "bool", "text") else f" {unit}"
    return f"{metric['name'].replace('_', ' ')} {told}{after}"
