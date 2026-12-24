"""Helpers para Components V2 (discord.py 2.6+)."""
from __future__ import annotations

import discord
from discord import ui

from . import embeds as _e


# ─── Fallback pra MediaGalleryItem (versões antigas usam ui.MediaGalleryItem) ───
_MediaGalleryItem = getattr(discord, "MediaGalleryItem", None) or getattr(ui, "MediaGalleryItem", None)


def layout(*items, timeout: float | None = None) -> ui.LayoutView:
    """Atalho pra criar um LayoutView com itens."""
    v = ui.LayoutView(timeout=timeout)
    for item in items:
        v.add_item(item)
    return v


def container(*items, accent: int = _e.PRIMARY) -> ui.Container:
    """Cria um Container com accent_color aplicado.

    Tenta o constructor (forma oficial) e cai pro setattr se o
    discord.py estiver numa versão onde `accent_color` ainda não é
    aceito como parâmetro.

    Se NENHUM dos dois funcionar, loga um aviso (não falha silenciosamente).
    """
    try:
        return ui.Container(*items, accent_color=accent)  # type: ignore[call-arg]
    except (TypeError, AttributeError):
        pass

    c = ui.Container()
    for it in items:
        c.add_item(it)

    applied = False
    for attr in ("accent_color", "accent_colour"):
        try:
            setattr(c, attr, accent)
            applied = True
            break
        except (AttributeError, TypeError):
            continue

    if not applied:
        print(
            f"[components.container] <:y_aviso:1585488768666705960> Não foi possível aplicar accent={accent:#08x} "
            f"(discord.py {discord.__version__}). Container sairá sem cor."
        )

    return c


def text(content: str) -> ui.TextDisplay:
    return ui.TextDisplay(content)


def separator(*, visible: bool = True) -> ui.Separator:
    return ui.Separator(visible=visible)


def section(text_content, accessory=None):
    """Section com TextDisplay + (opcional) acessório.

    Se não houver acessório, retorna só TextDisplay (evita Section vazio).
    """
    if accessory:
        return ui.Section(ui.TextDisplay(text_content), accessory=accessory)
    return ui.TextDisplay(text_content)


def section_button(text_content: str, button: ui.Button) -> ui.Section:
    """Atalho: Section com um botão como acessório (muito comum)."""
    return ui.Section(ui.TextDisplay(text_content), accessory=button)


def thumb(url: str, description: str = "Avatar") -> ui.Thumbnail:
    return ui.Thumbnail(media=url, description=description)


def button(
    label: str,
    *,
    style: discord.ButtonStyle = discord.ButtonStyle.secondary,
    emoji: str | None = None,
    url: str | None = None,
    disabled: bool = False,
    custom_id: str | None = None,
) -> ui.Button:
    """Cria um botão. Se `url` é passado, força `style=link`."""
    kwargs: dict = {"label": label, "disabled": disabled}
    if url:
        kwargs["style"] = discord.ButtonStyle.link
        kwargs["url"] = url
    else:
        kwargs["style"] = style
    if emoji:
        kwargs["emoji"] = emoji
    if custom_id:
        kwargs["custom_id"] = custom_id
    return ui.Button(**kwargs)


def link_button(label: str, url: str, emoji: str | None = None) -> ui.Button:
    """Atalho pra botão de link."""
    return button(label, url=url, emoji=emoji)


def row(*items) -> ui.ActionRow:
    """Cria uma ActionRow (linha de botões/select)."""
    return ui.ActionRow(*items)


def gallery(*urls: str) -> ui.MediaGallery:
    """MediaGallery exige MediaGalleryItem(media=url), não strings puras.

    Compatível com discord.py 2.4+ (usa fallback pra `ui.MediaGalleryItem`).
    """
    if _MediaGalleryItem is None:
        raise RuntimeError(
            f"MediaGalleryItem não encontrado em discord.py {discord.__version__}. "
            f"Atualize para >=2.5."
        )
    return ui.MediaGallery(*[_MediaGalleryItem(media=u) for u in urls])


__all__ = [
    "layout", "container", "text", "separator", "section", "section_button",
    "thumb", "button", "link_button", "row", "gallery",
]