"""Agrupa os comandos de barra depois que os cogs carregam (tabela em shared.travas.RENOMEADOS)."""
from discord import app_commands

from shared.travas import RENOMEADOS

GRUPOS = {
    "diversao": "Brincadeiras: aura, ship, sorte e mais.",
    "dev premium": "[Dev] Premium dos servidores.",
    "dev badge": "[Dev] Insígnias.",
    "dev feature": "[Dev] Recursos por servidor.",
    "config boost": "[Admin · Premium] Multiplicadores por cargo e canal.",
}


def _achar(tree: app_commands.CommandTree, partes: list[str]):
    cmd = tree.get_command(partes[0])
    for parte in partes[1:]:
        cmd = cmd.get_command(parte) if isinstance(cmd, app_commands.Group) else None
    return cmd


def _grupo(tree: app_commands.CommandTree, partes: list[str]) -> app_commands.Group:
    existente = _achar(tree, partes)
    if existente:
        return existente
    pai = _grupo(tree, partes[:-1]) if len(partes) > 1 else None
    grupo = app_commands.Group(name=partes[-1], description=GRUPOS[" ".join(partes)], guild_only=True, parent=pai)
    if pai is None:
        tree.add_command(grupo)
    return grupo


def organizar(bot) -> None:
    """Idempotente: chame de novo após recarregar um cog. Guarda o que moveu para repor nos grupos recriados."""
    movidos = bot.__dict__.setdefault("_comandos_movidos", {})
    for antigo, novo in RENOMEADOS.items():
        partes = antigo.split()
        cmd = _achar(bot.tree, partes)
        if cmd is not None:
            dono = _achar(bot.tree, partes[:-1]) if len(partes) > 1 else bot.tree
            dono.remove_command(partes[-1])
            movidos[novo] = cmd
    for novo, cmd in movidos.items():
        *caminho, nome = novo.split()
        cmd.name = nome
        if caminho:
            _grupo(bot.tree, caminho).add_command(cmd, override=True)
        else:
            cmd.parent = None
            bot.tree.add_command(cmd, override=True)
    for nome in ("niveis", "boost"):
        grupo = bot.tree.get_command(nome)
        if isinstance(grupo, app_commands.Group) and not grupo.commands:
            bot.tree.remove_command(nome)
