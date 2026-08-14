import flet as ft

from page.workspace import SQLWorkspace


@ft.component
def Router():
    return ft.Router(
        [
            ft.Route(index=True, component=SQLWorkspace),
        ]
    )
