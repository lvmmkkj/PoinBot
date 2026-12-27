"""Builders de embed — visual limpo e fofo do Poin."""
from __future__ import annotations

from datetime import datetime, timezone

import discord
from discord import ui

from utils.emojis_app import trocar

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
CORRECT = "<:positive:1566274397466009691>"
INCORRECT = "<:negative:1566274395603738634>"
WARNING = "<:warning:1566274393787731978>"
STAR = "<:y_parceiro:1585486266441662474>"
GEM = "<:y_gema:1585488812648173610>"
STREAK = "<:y_fogo:1585488804310032395>"

# Poin com o símbolo de cada retorno (miniatura grande); ?v muda quando a arte muda
_POIN = "https://poin.yngs.dev/static/img/otters/{}.png?v=2"
_BANNER = "https://poin.yngs.dev/static/img/banners/{}.webp"


def poin(pose: str) -> str:
    """URL do Poin em uma pose (ver static/img/otters)."""
    return _POIN.format(pose)


def banner(nome: str) -> str:
    """URL de um banner de comando (ver static/img/banners)."""
    return _BANNER.format(nome)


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
    return base(title, description, color=SUCCESS).set_thumbnail(url=poin("positive"))


def error(description: str, *, title: str = f"{INCORRECT} Ops... Algo deu errado") -> discord.Embed:
    return base(title, description, color=ERROR).set_thumbnail(url=poin("negative"))


def warn(description: str, *, title: str = f"{WARNING} Atenção") -> discord.Embed:
    return base(title, description, color=WARN).set_thumbnail(url=poin("warning"))


def info(description: str, *, title: str = "") -> discord.Embed:
    return base(title, description, color=PRIMARY)


def premium(description: str, *, title: str = f"{GEM} Premium") -> discord.Embed:
    return base(title, description, color=PREMIUM).set_thumbnail(url=poin("premium"))


def destaque(texto) -> str:
    """Bloco que salta aos olhos (motivo, conteúdo de mensagem)."""
    return "```\n" + str(texto).replace("```", "ʼʼʼ") + "\n```"


def log(titulo: str, cor: int, linhas=(), *, autor=None, thumb: str | None = None) -> discord.Embed:
    """Embed de log: uma linha `ícone Rótulo: valor` por campo e quem fez a ação no rodapé.

    Os ícones já saem trocados aqui porque o envio usa `texto_original()` (o conteúdo é de usuário).
    """
    corpo, motivos = [], []
    for ic, rotulo, valor in linhas:
        if valor in (None, ""):
            continue
        if rotulo.startswith("Motivo"):  # vai no fim, em bloco, para não sumir no meio dos campos
            motivos.append(f"{trocar(ic)} **{rotulo}:**\n{destaque(str(valor)[:1000])}")
        else:
            corpo.append(f"{trocar(ic)} **{rotulo}:** {valor}")
    emb = discord.Embed(
        title=titulo, color=cor, timestamp=datetime.now(timezone.utc),
        description="\n".join(corpo + motivos)[:4096] or None,
    )
    if thumb:
        emb.set_thumbnail(url=thumb)
    if autor is not None and getattr(autor, "name", None):
        avatar = getattr(autor, "display_avatar", None)
        emb.set_footer(text=f"@{autor.name}", icon_url=avatar.url if avatar else None)
    return emb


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
    return modern(content, accent=SUCCESS, accessory=accessory or ui.Thumbnail(poin("positive")), timeout=timeout)


def modern_error(content: str, *, accessory=None, timeout: float | None = None) -> ui.LayoutView:
    return modern(content, accent=ERROR, accessory=accessory or ui.Thumbnail(poin("negative")), timeout=timeout)


def modern_warn(content: str, *, accessory=None, timeout: float | None = None) -> ui.LayoutView:
    return modern(content, accent=WARN, accessory=accessory or ui.Thumbnail(poin("warning")), timeout=timeout)


__all__ = [
    "CLEAN", "SUCCESS", "ERROR", "WARN", "NEUTRAL", "PREMIUM", "HONEY", "PRIMARY",
    "DEFAULT_FOOTER", "poin", "banner",
    "base", "success", "error", "warn", "info", "premium",
    "modern", "modern_success", "modern_error", "modern_warn",
]