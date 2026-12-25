"""Árvore de comandos agrupada: sobrevive a recarregar cogs, e as travas antigas continuam valendo."""
import asyncio
import unittest
from unittest.mock import AsyncMock, MagicMock

import discord
from discord.ext import commands

from bot.bootstrap import EXTENSIONS, LevelBot
from bot.organizar import organizar
from shared.travas import avaliar, nomes_do_comando


def nomes(bot):
    def folhas(c):
        return [f for s in c.commands for f in folhas(s)] if isinstance(c, discord.app_commands.Group) else [c.qualified_name]
    return sorted(f for c in bot.tree.get_commands() for f in folhas(c))


async def main():
    bot = commands.Bot(command_prefix="!", intents=discord.Intents.all(), help_command=None)
    LevelBot._registrar_emojis(bot)
    bot.db = MagicMock()
    bot.supabase = MagicMock()
    for e in EXTENSIONS:
        await bot.load_extension(e)
    organizar(bot)
    antes = nomes(bot)
    for esperado in ("config xp", "config autorole", "config boost cargo", "ship", "conquistas", "banir-massa", "cargo-massa", "dev premium dar"):
        assert esperado in antes, esperado
    for e in ("cogs.config.quick", "cogs.config.joinrole", "cogs.owner", "cogs.fun", "cogs.commands.profile"):
        await bot.reload_extension(e)
        organizar(bot)
    assert nomes(bot) == antes, set(antes) ^ set(nomes(bot))
    for c in bot.tree.get_commands():
        c.to_dict(bot.tree)  # o que vai para o Discord na sincronização

    assert "niveis xp" in nomes_do_comando("config xp", "config")
    assert "aura" in nomes_do_comando("aura", "aura")
    trava = {"blocked_commands": {"1": ["niveis"]}}
    assert avaliar(trava, qualified="config xp", root="config", channel_ids=["1"], role_ids=[], is_staff=False)
    tudo = {"blocked_commands": {"1": ["*"]}}
    assert not avaliar(tudo, qualified="config travas", root="config", channel_ids=["1"], role_ids=[], is_staff=False)

    # embeds novas montam com o servidor vazio
    guild = MagicMock(icon=None)
    guild.name = "Teste"
    guild.get_role.return_value = None
    painel, logs = bot.get_cog("SettingsCog") or bot.get_cog("SettingsSlash"), bot.get_cog("LogsPanelCog")
    bot.db.get_guild_settings = AsyncMock(return_value={})
    bot.db.get_level_rewards = AsyncMock(return_value=[{"level_required": 5, "role_id": "1"}])
    bot.db.is_premium = AsyncMock(return_value=False)
    assert painel is not None and logs is not None, list(bot.cogs)
    painel.db = logs.db = bot.db
    for emb in (await painel.create_main_embed(guild), await painel.create_levels_embed(guild),
                await painel.create_messages_embed(guild), await logs.build_embed(guild),
                bot.get_cog("JoinRoleCog")._painel(guild, None, None)):
        assert emb.fields and len(emb) < 6000 and all(len(f.value) <= 1024 for f in emb.fields)
    from cogs.sorteios import ModalNovo
    ModalNovo(MagicMock())
    for n in list(bot.extensions):
        await bot.unload_extension(n)
    print("ok")


class Comandos(unittest.TestCase):
    def test_comandos(self):
        asyncio.run(main())


if __name__ == "__main__":
    unittest.main()
