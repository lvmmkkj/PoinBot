"""Builders de embed — visual limpo e fofo do Poin."""
from __future__ import annotations

from datetime import datetime, timezone

import discord
from discord import ui

# Cores da marca Poin
CLEAN = 0x5865F2      # Azul (padrão do Discord)
SUCCESS = 0x57F287    # Verde
ERROR = 0xED4245      # Vermelho
WARN = 0xFEE75C       # Amarelo
NEUTRAL = 0x2B2D31    # Cinza escuro
PREMIUM = 0xEB459E    # Rosa
HONEY = 0xFEE75C      # Dourado
PRIMARY = 0xF08742    # Laranja Poin (Cor da marca)

# Emojis próprios do Poin (os mesmos de bootstrap._registrar_emojis); não funcionam em rodapé
CORRECT = "<:poin_correct:1548061433521119343>"
INCORRECT = "<:poin_incorrect:1548061392647487488>"
WARNING = "<:poin_warning:1548062626460868609>"
STAR = "<:poin_star:1553782200049336401>"
GEM = "<:poin_gem:1553782198178553908>"
STREAK = "<:poin_streak:1553782201940840518>"

DEFAULT_FOOTER = "🦦 Poin • A lontra mais fofa do Discord"


def _safe_color(color: int | None) -> int:
    """Garante uma cor válida (evita `discord.Embed(color=None)` crashar)."""
    if color is None or not isinstance(color, int):
        return PRIMARY
    # Discord só aceita 0x000000..0xFFFFFF
    return max(0, min(0xFFFFFF, color))


def base(
    title: str = "",
    description: str = "",
    *,
    color: int = PRIMARY,
    footer_text: str | None = None,
) -> discord.Embed:
    """Embed padrão do Poin (com footer fofo)."""
    emb = discord.Embed(
        title=title or None,
        description=description or None,
        color=_safe_color(color),
    )
    emb.set_footer(text=footer_text or DEFAULT_FOOTER)
    emb.timestamp = datetime.now(timezone.utc)
    return emb


def success(description: str, *, title: str = f"{CORRECT} Sucesso!") -> discord.Embed:
    return base(title, description, color=SUCCESS)


def error(description: str, *, title: str = f"{INCORRECT} Ops... Algo deu errado") -> discord.Embed:
    return base(title, description, color=ERROR)


def warn(description: str, *, title: str = f"{WARNING} Atenção") -> discord.Embed:
    return base(title, description, color=WARN)


def info(description: str, *, title: str = "") -> discord.Embed:
    return base(title, description, color=PRIMARY)


def premium(description: str, *, title: str = f"{GEM} Premium") -> discord.Embed:
    return base(title, description, color=PREMIUM)


# ============================================================
# Atalhos pra Components V2 (LayoutView + Container + TextDisplay)
# ============================================================
def modern(
    content: str,
    *,
    accent: int = PRIMARY,
    accessory: ui.Item | None = None,
    timeout: float | None = None,
) -> ui.LayoutView:
    """Cria um LayoutView com um Container + TextDisplay (+ acessório opcional).

    Uso:
        view = embeds.modern("## Olá!", accessory=comp.thumb(avatar_url))
        await interaction.response.send_message(view=view)
    """
    c = ui.Container(accent_color=_safe_color(accent))
    if accessory:
        c.add_item(ui.Section(ui.TextDisplay(content), accessory=accessory))
    else:
        c.add_item(ui.TextDisplay(content))

    v = ui.LayoutView(timeout=timeout)
    v.add_item(c)
    return v


def modern_success(content: str, *, accessory=None, timeout: float | None = None) -> ui.LayoutView:
    return modern(content, accent=SUCCESS, accessory=accessory, timeout=timeout)


def modern_error(content: str, *, accessory=None, timeout: float | None = None) -> ui.LayoutView:
    return modern(content, accent=ERROR, accessory=accessory, timeout=timeout)


def modern_warn(content: str, *, accessory=None, timeout: float | None = None) -> ui.LayoutView:
    return modern(content, accent=WARN, accessory=accessory, timeout=timeout)


__all__ = [
    "CLEAN", "SUCCESS", "ERROR", "WARN", "NEUTRAL", "PREMIUM", "HONEY", "PRIMARY",
    "DEFAULT_FOOTER",
    "base", "success", "error", "warn", "info", "premium",
    "modern", "modern_success", "modern_error", "modern_warn",
]