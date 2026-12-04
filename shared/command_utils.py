"""Helpers para contar/resumir comandos da CommandTree.

Motivo: `bot.tree.get_commands()` retorna só os comandos de *topo* —
cada grupo (ex: `/perfil` com 9 subcomandos) conta como **1 único item**.
Isso faz o número no site/`/botinfo`/`/ajuda` ficar errado.

Uso:
    from shared.command_utils import contar_comandos, resumo_comandos, OWNER_ONLY
    total = contar_comandos(bot.tree, exclude=OWNER_ONLY)
"""
from __future__ import annotations

from discord import app_commands


# Comandos owner-only que não devem aparecer pro público
OWNER_ONLY: set[str] = {"dev"}


def _conta_um(cmd, exclude: set[str]) -> int:
    """Conta 1 + todos os subcomandos de um comando/grupo."""
    qname = getattr(cmd, "qualified_name", None)
    if qname and qname in exclude:
        return 0

    if isinstance(cmd, app_commands.Group):
        return 1 + sum(_conta_um(c, exclude) for c in cmd.commands)
    return 1


def _conta_folhas(cmd, exclude: set[str]) -> int:
    """Só folhas: não conta o grupo em si, só os subcomandos."""
    qname = getattr(cmd, "qualified_name", None)
    if qname and qname in exclude:
        return 0

    if isinstance(cmd, app_commands.Group):
        return sum(_conta_folhas(c, exclude) for c in cmd.commands)
    return 1


def contar_comandos(
    tree: app_commands.CommandTree,
    exclude: set[str] | None = None,
) -> int:
    """Total de comandos, incluindo subcomandos de grupos.

    Conta o grupo em si + cada subcomando (ex: `/perfil` = 10 itens).

    `exclude` aceita qualified_names (ex: {"dev"} ou {"dev.darbadge"}).
    Grupos excluídos não são recursados.
    """
    exclude = exclude or set()
    return sum(_conta_um(c, exclude) for c in tree.get_commands())


def contar_comandos_folha(
    tree: app_commands.CommandTree,
    exclude: set[str] | None = None,
) -> int:
    """Total de comandos *utilizáveis* — só as folhas.

    É o número que o usuário "vê" no Discord (ex: `/perfil` com 9
    subcomandos = 9, sem contar o container).
    """
    exclude = exclude or set()
    return sum(_conta_folhas(c, exclude) for c in tree.get_commands())


def listar_comandos_folha(
    tree: app_commands.CommandTree,
    exclude: set[str] | None = None,
) -> list[str]:
    """Retorna a lista de `qualified_name` de todas as folhas (útil pra debug/DBL)."""
    exclude = exclude or set()
    out: list[str] = []

    def _walk(cmd):
        qname = getattr(cmd, "qualified_name", None)
        if qname and qname in exclude:
            return
        if isinstance(cmd, app_commands.Group):
            for c in cmd.commands:
                _walk(c)
        else:
            out.append(qname or "?")

    for c in tree.get_commands():
        _walk(c)
    return out


def resumo_comandos(
    tree: app_commands.CommandTree,
    exclude: set[str] | None = None,
) -> str:
    """Resumo legível: `75 comandos (39 diretos + 36 em 8 grupos)`."""
    exclude = exclude or set()
    diretos = 0
    subs = 0
    grupos = 0

    for c in tree.get_commands():
        qname = getattr(c, "qualified_name", None)
        if qname and qname in exclude:
            continue
        if isinstance(c, app_commands.Group):
            # ─── FIX: só conta grupo se ele tem pelo menos 1 folha visível ───
            n_folhas = _conta_folhas(c, exclude)
            if n_folhas > 0:
                grupos += 1
                subs += n_folhas
        else:
            diretos += 1

    total = diretos + subs
    if grupos:
        return f"{total} comandos ({diretos} diretos + {subs} em {grupos} grupos)"
    return f"{total} comandos"