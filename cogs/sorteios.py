"""Sorteios com botão, prazo e nível mínimo."""
import logging
import random
import re
from datetime import datetime, timedelta, timezone

import discord
from discord import app_commands
from discord.ext import commands, tasks

from shared.supabase_client import buscar_tudo
from utils import embeds
from utils.checks import is_admin_or_poinmod

logger = logging.getLogger(__name__)

_DURACAO = re.compile(r"(\d{1,5})\s*(m|h|d)", re.I)
_MINUTOS = {"m": 1, "h": 60, "d": 1440}
_sorteador = random.SystemRandom()


def ler_duracao(texto: str) -> timedelta | None:
    """'30m', '2h', '1d 12h'. Entre 1 minuto e 60 dias."""
    if _DURACAO.sub("", texto).strip():
        return None
    minutos = sum(int(n) * _MINUTOS[u.lower()] for n, u in _DURACAO.findall(texto))
    return timedelta(minutes=minutos) if 1 <= minutos <= 60 * 1440 else None


def sortear(participantes: list[str], quantos: int, fora: set[str] = frozenset()) -> list[str]:
    validos = [p for p in participantes if p not in fora]
    return _sorteador.sample(validos, min(quantos, len(validos)))


def montar_embed(s: dict, ganhadores: list[str] | None = None, total: int = 0) -> discord.Embed:
    fim = int(datetime.fromisoformat(s["ends_at"]).timestamp())
    linhas = [f"**{s['prize']}**", ""]
    if ganhadores is None:
        linhas.append(f"⏰ Termina <t:{fim}:R>")
    else:
        linhas.append(f"🏆 {' '.join(f'<@{g}>' for g in ganhadores) or 'Ninguém pôde ganhar'}")
        linhas.append(f"👥 {total} participante(s) · encerrado <t:{fim}:R>")
    linhas.append(f"🎁 {s['winners']} ganhador(es)")
    if s["min_level"]:
        linhas.append(f"📊 Nível mínimo: **{s['min_level']}**")
    linhas.append(f"👤 Criado por <@{s['host_id']}>")
    return embeds.info("\n".join(linhas), title="🎉 Sorteio" if ganhadores is None else "🎉 Sorteio encerrado")


class BotaoSorteio(discord.ui.DynamicItem[discord.ui.Button], template=r"sorteio:(?P<id>\d+)"):
    """Continua funcionando depois de reiniciar o bot."""

    def __init__(self, sorteio_id: int) -> None:
        super().__init__(discord.ui.Button(
            label="Participar", emoji="🎉", style=discord.ButtonStyle.primary, custom_id=f"sorteio:{sorteio_id}",
        ))
        self.sorteio_id = sorteio_id

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(int(match["id"]))

    async def callback(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer(ephemeral=True, thinking=True)
        cog = interaction.client.get_cog("Sorteios")
        try:
            embed = await cog.participar(self.sorteio_id, interaction.user)
        except Exception as e:
            logger.exception("[sorteios] participar %s: %s", self.sorteio_id, e)
            embed = embeds.error("Não foi possível concluir agora. Tente novamente em instantes.")
        await interaction.followup.send(embed=embed, ephemeral=True)


class Sorteios(commands.Cog):
    grupo = app_commands.Group(name="sorteio", description="[Admin] Sorteios com botão e nível mínimo.", guild_only=True)

    def __init__(self, bot):
        self.bot = bot
        self.db = bot.db
        self.encerrar_vencidos.start()

    async def cog_load(self):
        self.bot.add_dynamic_items(BotaoSorteio)

    def cog_unload(self):
        self.encerrar_vencidos.cancel()
        self.bot.remove_dynamic_items(BotaoSorteio)

    def _t(self, nome: str = "giveaways"):
        return self.bot.supabase.table(nome)

    async def _buscar(self, sorteio_id: int, gid: str) -> dict | None:
        res = await self.db._run(lambda: self._t().select("*").eq("id", sorteio_id).eq("guild_id", gid).execute())
        return res.data[0] if res.data else None

    async def participar(self, sorteio_id: int, membro: discord.Member) -> discord.Embed:
        gid, uid = str(membro.guild.id), str(membro.id)
        s = await self._buscar(sorteio_id, gid)
        if not s or s["ended"] or datetime.fromisoformat(s["ends_at"]) <= datetime.now(timezone.utc):
            return embeds.warn("Este sorteio já terminou.")
        if s["min_level"]:
            dados = await self.db.get_user_level(gid, uid) or {}
            nivel = int(dados.get("level") or 0)
            if nivel < s["min_level"] and not dados.get("prestige"):
                return embeds.warn(f"Você precisa do nível **{s['min_level']}** e está no **{nivel}**.")
        saiu = await self.db._run(
            lambda: self._t("giveaway_entries").delete().eq("giveaway_id", sorteio_id).eq("user_id", uid).execute()
        )
        if saiu.data:
            return embeds.info("Você saiu do sorteio. Clique de novo para voltar.")
        await self.db._run(
            lambda: self._t("giveaway_entries").upsert({"giveaway_id": sorteio_id, "user_id": uid}).execute()
        )
        return embeds.success("Você está participando. Boa sorte! 🍀\nClique de novo se quiser sair.")

    async def _participantes(self, s: dict, guild: discord.Guild) -> list[str]:
        """Só quem ainda está no servidor."""
        linhas = await self.db._run(lambda: buscar_tudo(
            lambda: self._t("giveaway_entries").select("user_id").eq("giveaway_id", s["id"]).order("user_id")
        ))
        return [r["user_id"] for r in linhas if guild.get_member(int(r["user_id"]))]

    async def encerrar(self, s: dict) -> bool:
        guild = self.bot.get_guild(int(s["guild_id"]))
        if guild is None or guild.unavailable:
            return False
        participantes = await self._participantes(s, guild)
        ganhadores = sortear(participantes, s["winners"])
        agora = datetime.now(timezone.utc).isoformat()
        # O filtro ended=false garante um único sorteio, mesmo com encerrar manual ao mesmo tempo
        res = await self.db._run(
            lambda: self._t().update({"ended": True, "winner_ids": ganhadores, "ends_at": min(s["ends_at"], agora)})
            .eq("id", s["id"]).eq("ended", False).execute()
        )
        if not res.data:
            return False
        s = res.data[0]
        canal = guild.get_channel_or_thread(int(s["channel_id"]))
        if canal is None:
            return True
        if s["message_id"]:
            try:
                await canal.get_partial_message(int(s["message_id"])).edit(
                    embed=montar_embed(s, ganhadores, len(participantes)), view=None,
                )
            except discord.HTTPException:
                pass
        await self._anunciar(canal, s, ganhadores)
        return True

    async def _anunciar(self, canal, s: dict, ganhadores: list[str]) -> None:
        texto = (
            f"🎉 Parabéns {' '.join(f'<@{g}>' for g in ganhadores)}! {'Ganhou' if len(ganhadores) == 1 else 'Ganharam'} **{s['prize']}**."
            if ganhadores else f"O sorteio de **{s['prize']}** terminou sem participantes."
        )
        try:
            await canal.send(texto, allowed_mentions=discord.AllowedMentions(users=[discord.Object(int(g)) for g in ganhadores]))
        except discord.HTTPException as e:
            logger.warning("[sorteios] anúncio %s: %s", s["id"], e)

    @tasks.loop(seconds=30)
    async def encerrar_vencidos(self):
        try:
            res = await self.db._run(
                lambda: self._t().select("*").eq("ended", False)
                .lte("ends_at", datetime.now(timezone.utc).isoformat()).order("ends_at").limit(200).execute()
            )
        except Exception as e:
            return logger.warning("[sorteios] busca: %s", e)
        for s in res.data or []:
            try:
                await self.encerrar(s)
            except Exception as e:
                logger.warning("[sorteios] encerrar %s: %s", s["id"], e)

    @encerrar_vencidos.before_loop
    async def _antes(self):
        await self.bot.wait_until_ready()

    # ─── Comandos ───
    @grupo.command(name="criar", description="[Admin] Cria um sorteio neste canal.")
    @app_commands.describe(
        premio="O que será sorteado", duracao="Ex.: 30m, 2h, 1d 12h",
        ganhadores="Quantas pessoas ganham (padrão 1)", nivel_minimo="Nível para participar (padrão 0)",
    )
    @app_commands.check(is_admin_or_poinmod)
    async def criar(
        self, interaction: discord.Interaction, premio: app_commands.Range[str, 1, 200], duracao: str,
        ganhadores: app_commands.Range[int, 1, 20] = 1, nivel_minimo: app_commands.Range[int, 0, 4000] = 0,
    ):
        prazo = ler_duracao(duracao)
        if prazo is None:
            return await interaction.response.send_message(
                embed=embeds.error("Duração inválida. Use, por exemplo, `30m`, `2h` ou `1d 12h` (até 60 dias)."), ephemeral=True,
            )
        p = interaction.channel.permissions_for(interaction.guild.me)
        envia = p.send_messages_in_threads if isinstance(interaction.channel, discord.Thread) else p.send_messages
        if not (p.view_channel and envia and p.embed_links):
            return await interaction.response.send_message(embed=embeds.error(
                "Preciso de **Ver Canal**, **Enviar Mensagens** e **Inserir Links** neste canal.",
            ), ephemeral=True)
        await interaction.response.defer(ephemeral=True)
        res = await self.db._run(lambda: self._t().insert({
            "guild_id": str(interaction.guild_id), "channel_id": str(interaction.channel_id),
            "host_id": str(interaction.user.id), "prize": premio, "winners": ganhadores,
            "min_level": nivel_minimo, "ends_at": (datetime.now(timezone.utc) + prazo).isoformat(),
        }).execute())
        s = res.data[0]
        view = discord.ui.View(timeout=None)
        view.add_item(BotaoSorteio(s["id"]))
        try:
            msg = await interaction.channel.send(embed=montar_embed(s), view=view)
        except discord.HTTPException:
            await self.db._run(lambda: self._t().delete().eq("id", s["id"]).execute())
            raise
        await self.db._run(lambda: self._t().update({"message_id": str(msg.id)}).eq("id", s["id"]).execute())
        await interaction.followup.send(embed=embeds.success("Sorteio criado."), ephemeral=True)

    async def _opcoes(self, interaction: discord.Interaction, atual: str, encerrados: bool):
        res = await self.db._run(
            lambda: self._t().select("id, prize").eq("guild_id", str(interaction.guild_id))
            .eq("ended", encerrados).order("id", desc=True).limit(50).execute()
        )
        return [
            app_commands.Choice(name=f"#{s['id']} {s['prize']}"[:100], value=s["id"])
            for s in res.data or [] if atual.lower() in f"#{s['id']} {s['prize']}".lower()
        ][:25]

    @grupo.command(name="encerrar", description="[Admin] Encerra um sorteio agora e escolhe os ganhadores.")
    @app_commands.describe(sorteio="Qual sorteio")
    @app_commands.check(is_admin_or_poinmod)
    async def encerrar_cmd(self, interaction: discord.Interaction, sorteio: int):
        await interaction.response.defer(ephemeral=True)
        s = await self._buscar(sorteio, str(interaction.guild_id))
        ok = bool(s) and not s["ended"] and await self.encerrar(s)
        await interaction.followup.send(
            embed=embeds.success("Sorteio encerrado.") if ok else embeds.error("Não achei esse sorteio aberto."), ephemeral=True,
        )

    @encerrar_cmd.autocomplete("sorteio")
    async def _abertos(self, interaction: discord.Interaction, atual: str):
        return await self._opcoes(interaction, atual, encerrados=False)

    @grupo.command(name="refazer", description="[Admin] Sorteia novos ganhadores, sem repetir os anteriores.")
    @app_commands.describe(sorteio="Qual sorteio encerrado", ganhadores="Quantos novos ganhadores (padrão 1)")
    @app_commands.check(is_admin_or_poinmod)
    async def refazer(self, interaction: discord.Interaction, sorteio: int, ganhadores: app_commands.Range[int, 1, 20] = 1):
        await interaction.response.defer(ephemeral=True)
        s = await self._buscar(sorteio, str(interaction.guild_id))
        if not s or not s["ended"]:
            return await interaction.followup.send(embed=embeds.error("Não achei esse sorteio encerrado."), ephemeral=True)
        novos = sortear(await self._participantes(s, interaction.guild), ganhadores, set(s["winner_ids"]))
        if not novos:
            return await interaction.followup.send(embed=embeds.warn("Não sobrou ninguém para sortear."), ephemeral=True)
        await self.db._run(
            lambda: self._t().update({"winner_ids": s["winner_ids"] + novos}).eq("id", s["id"]).execute()
        )
        canal = interaction.guild.get_channel_or_thread(int(s["channel_id"])) or interaction.channel
        await self._anunciar(canal, s, novos)
        await interaction.followup.send(embed=embeds.success("Novos ganhadores sorteados."), ephemeral=True)

    @refazer.autocomplete("sorteio")
    async def _encerrados(self, interaction: discord.Interaction, atual: str):
        return await self._opcoes(interaction, atual, encerrados=True)

    async def cog_app_command_error(self, interaction: discord.Interaction, error: app_commands.AppCommandError):
        original = getattr(error, "original", error)
        if isinstance(original, app_commands.CheckFailure):
            texto = "Você não tem permissão para usar este comando."
        else:
            texto = "Não foi possível concluir agora. Tente novamente em instantes."
            logger.error("[sorteios] user=%s", interaction.user.id, exc_info=original)
        try:
            envio = interaction.followup.send if interaction.response.is_done() else interaction.response.send_message
            await envio(embed=embeds.error(texto), ephemeral=True)
        except discord.HTTPException:
            pass


async def setup(bot):
    await bot.add_cog(Sorteios(bot))
