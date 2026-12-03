import json
from pathlib import Path
import re

from monitoring.shared.theme_manager import list_editor_color_keys, resolve_theme


def test_dark_theme_uses_marine_interaction_tokens():
    theme = resolve_theme("dark")

    assert theme.colors["interaction_hover_bg"] == "#173B63"
    assert theme.colors["interaction_hover_bg"] == theme.colors["control_hover_bg"]
    assert theme.colors["interaction_hover_bg"] == theme.colors["nav_active_bg"]
    assert theme.colors["interaction_selected_bg"] == theme.colors["tree_select_bg"]


def test_theme_overrides_are_scoped_by_theme():
    overrides = json.dumps(
        {
            "light": {"interaction_hover_bg": "#c7f9ff"},
            "dark": {"interaction_hover_bg": "#22d3ee"},
        }
    )

    light = resolve_theme("light", overrides)
    dark = resolve_theme("dark", overrides)

    assert light.colors["interaction_hover_bg"] == "#c7f9ff"
    assert dark.colors["interaction_hover_bg"] == "#22d3ee"
    assert dark.colors["control_hover_bg"] == "#22d3ee"


def test_editor_keys_expose_colors_only():
    keys = set(list_editor_color_keys())

    assert "interaction_hover_bg" in keys
    assert "interaction_selected_bg" in keys
    assert "box_shadow" not in keys
    assert "button_radius" not in keys


def test_css_fallback_and_server_palette_agree_before_configuration_loads():
    css = (Path(__file__).parents[1] / "web" / "app.css").read_text(encoding="utf-8")
    keys = {
        "app_bg": "bg", "surface_bg": "surface", "panel_bg": "panel",
        "text_primary": "text", "text_secondary": "text-secondary", "text_muted": "muted",
        "accent_primary": "accent", "control_bg": "control-bg", "control_fg": "control-fg",
        "control_border": "control-border", "tree_bg": "tree-bg", "tree_fg": "tree-fg",
        "tree_heading_bg": "tree-heading-bg", "tree_heading_fg": "tree-heading-fg",
    }
    for theme, selector in (("light", ":root"), ("dark", ':root[data-ui-theme="dark"]')):
        block = re.search(re.escape(selector) + r"\s*\{([^}]+)\}", css).group(1)
        colors = resolve_theme(theme).colors
        for key, token in keys.items():
            fallback = re.search(r"--" + re.escape(token) + r":\s*(#[\da-fA-F]+);", block).group(1)
            assert fallback.lower() == colors[key].lower(), (theme, key)


def test_default_text_and_interaction_contrasts_remain_readable():
    def luminance(color):
        rgb = [int(color[index:index + 2], 16) / 255 for index in (1, 3, 5)]
        linear = [value / 12.92 if value <= 0.04045 else ((value + 0.055) / 1.055) ** 2.4 for value in rgb]
        return sum(value * weight for value, weight in zip(linear, (0.2126, 0.7152, 0.0722)))

    for theme in ("light", "dark"):
        colors = resolve_theme(theme).colors
        for foreground, background in (
            ("text_primary", "panel_bg"), ("text_secondary", "panel_bg"),
            ("text_muted", "panel_bg"), ("control_fg", "control_bg"),
            ("interaction_hover_fg", "interaction_hover_bg"),
            ("interaction_selected_fg", "interaction_selected_bg"),
            ("success_fg", "success_bg"),
        ):
            first, second = sorted((luminance(colors[foreground]), luminance(colors[background])))
            assert (second + 0.05) / (first + 0.05) >= 4.5, (theme, foreground, background)


def test_legacy_overrides_remain_valid_and_invalid_values_are_ignored():
    theme = resolve_theme("light", json.dumps({"accent_primary": "#663399", "panel_bg": "url(secret)", "font_body": "other"}))
    assert theme.colors["accent_primary"] == "#663399"
    assert theme.colors["button_global_bg"] == "#663399"
    assert theme.colors["panel_bg"] == resolve_theme("light").colors["panel_bg"]
    assert "font_body" not in theme.colors
