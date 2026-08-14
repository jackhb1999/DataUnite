import flet as ft


@ft.component
def App():
    from page.router import Router

    return ft.SafeArea(
        content=Router(),
        expand=True,
    )
