import flet as ft

from page.app import App
from core.duck_manager import get_manager
from core.i18n import set_language, t
from core.meta_store import get_meta_store


def main(page: ft.Page):
    meta = get_meta_store()
    set_language(meta.get_setting("lang", "zh") or "zh")
    theme = meta.get_setting("theme_mode", "system") or "system"
    page.title = t("app.title")
    page.theme_mode = ft.ThemeMode[theme.upper()]
    page.render(App)


if __name__ == "__main__":
    try:
        ft.run(main)
    finally:
        get_manager().close()
        get_meta_store().close()
