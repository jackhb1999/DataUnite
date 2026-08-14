import flet as ft

from page.app import App
from core.duck_manager import get_manager
from core.meta_store import get_meta_store


def main(page: ft.Page):
    page.title = "DataUnite - 跨库 SQL 查询"
    page.theme_mode = ft.ThemeMode.SYSTEM
    page.render(App)


if __name__ == "__main__":
    try:
        ft.run(main)
    finally:
        get_manager().close()
        get_meta_store().close()
