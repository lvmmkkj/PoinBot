"""Conquistas automáticas: nível, mensagens, call, sequência e mini-games."""
import logging
from datetime import datetime, timedelta, timezone

import discord
from discord import app_commands
from discord.ext import commands, tasks

from shared import mensagens as msgs
from shared.conquistas import CONQUISTAS, POR_ID, atingidas, valor_campo
from shared.supabase_client import buscar_tudo
from utils import embeds

logger = logging.getLogger(__name__)


class BotaoConquistas(discord.ui.DynamicItem[discord.ui.Button], template=r"conq:(?P<uid>\d+)"):
    """Botão "Conquistas" do /perfil ver. Continua funcionando depois de reiniciar o bot."""

    def __init__(self, uid: int, label: str = "Conquistas") -> None:
        super().__init__(discord.ui.Button(
            label=label, emoji="<:y_trofeu:1585488801344528384>", style=discord.ButtonStyle.secondary, custom_id=f"conq:{uid}",
        ))
        self.uid = uid

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(int(match["uid"]))

    async def callback(self, interaction: discord.Interaction) -> None:
        cog = interaction.client.get_cog("Conquistas")
        membro = interaction.guild.get_member(self.uid) if interaction.guild else None
        if cog is None or membro is None:
            return await interaction.response.send_message(
                embed=embeds.error("Não consegui abrir as conquistas desse membro."), ephemeral=True,
            )
        await interaction.response.defer(ephemeral=True, thinking=True)
        await interaction.followup.send(embed=await cog.montar_embed(interaction.guild_id, membro), ephemeral=True)


class Conquistas(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.db = bot.db
        self._cache: dict[tuple[str, str], set[str]] = {}
        self._ultimo_scan = datetime.now(timezone.utc) - timedelta(minutes=15)
        # Quem ficou em call desde o último scan. O tempo de call não mexe no
        # updated_at de user_levels, então o scan por data não pegava esse pessoal.
        self._em_call: dict[str, set[str]] = {}
        self.scan_loop.start()

    async def cog_load(self):
        self.bot.add_dynamic_items(BotaoConquistas)

    def cog_unload(self):
        self.scan_loop.cancel()
        self.bot.remove_dynamic_items(BotaoConquistas)

    # ─── Banco ───
    async def _desbloqueadas(self, gid: str, uid: str) -> set[str]:
        chave = (gid, uid)
        if chave not in self._cache:
            res = await self.db._run(
                lambda: self.bot.supabase.table("user_achievements")
                .select("ach_id").eq("guild_id", gid).eq("user_id", uid).execute()
            )
            self._cache[chave] = {r["ach_id"] for r in (res.data or [])}
            if len(self._cache) > 20000:
                self._cache.clear()
                self._cache[chave] = {r["ach_id"] for r in (res.data or [])}
        return self._cache[chave]

    async def _wins(self, gid: str, uid: str) -> int:
        res = await self.db._run(
            lambda: self.bot.supabase.table("minigame_stats")
            .select("wins").eq("guild_id", gid).eq("user_id", uid).execute()
        )
        return int(res.data[0]["wins"]) if res.data else 0

    async def verificar(self, gid: str, uid: str, row: dict) -> list[tuple]:
        """Grava conquistas novas e devolve a lista delas."""
        gid, uid = str(gid), str(uid)
        ja = await self._desbloqueadas(gid, uid)
        novas = sorted(atingidas(row) - ja, key=lambda i: CONQUISTAS.index(POR_ID[i]))
        if not novas:
            return []
        await self.db._run(
            lambda: self.bot.supabase.table("user_achievements").upsert(
                [{"guild_id": gid, "user_id": uid, "ach_id": a} for a in novas],
                on_conflict="guild_id,user_id,ach_id", ignore_duplicates=True,
            ).execute()
        )
        ja.update(novas)
        return [POR_ID[a] for a in novas]

    async def _anunciar(self, canal, membro, novas):
        if not novas or canal is None:
            return
        linhas = "\n".join(f"{c[1]} **{c[2]}** — {c[3]}" for c in novas)
        linhas = await msgs.texto(
            self.bot.db, membro.guild.id, "conquista", usuario=membro.mention,
            conquista=", ".join(f"**{c[2]}**" for c in novas), servidor=membro.guild.name,
        ) or linhas
        try:
            await canal.send(
                content=membro.mention,
                embed=embeds.success(linhas, title="<:y_trofeu:1585488801344528384> Conquista desbloqueada!"),
                allowed_mentions=discord.AllowedMentions(users=[membro]),
            )
        except (discord.Forbidden, discord.HTTPException):
            pass

    # ─── Gatilhos ───
    @commands.Cog.listener()
    async def on_poin_stats(self, message: discord.Message, row: dict):
        try:
            novas = await self.verificar(message.guild.id, message.author.id, row)
            await self._anunciar(message.channel, message.author, novas)
        except Exception as e:
            logger.warning("[conquistas] msg user=%s: %s", message.author.id, e)

    @commands.Cog.listener()
    async def on_poin_minigame_win(self, guild, membro, canal, wins: int):
        try:
            novas = await self.verificar(guild.id, membro.id, {"wins": wins})
            await self._anunciar(canal, membro, novas)
        except Exception as e:
            logger.warning("[conquistas] minigame user=%s: %s", membro.id, e)

    @commands.Cog.listener()
    async def on_poin_voice_tick(self, rows: list[dict], members_map: dict):
        for row in rows:
            self._em_call.setdefault(str(row["guild_id"]), set()).add(str(row["user_id"]))

    @tasks.loop(minutes=10)
    async def scan_loop(self):
        """Confere conquistas de quem teve XP (por data) ou ficou em call desde o último scan."""
        desde = self._ultimo_scan.isoformat()
        agora = datetime.now(timezone.utc)
        em_call, self._em_call = self._em_call, {}
        campos = "guild_id,user_id,level,message_count,voice_seconds,streak"
        linhas: dict[tuple[str, str], dict] = {}
        try:
            # o Supabase corta em 1000 linhas por resposta: busca página por página
            recentes = await self.db._run(lambda: buscar_tudo(
                lambda: self.bot.supabase.table("user_levels").select(campos)
                .gt("updated_at", desde).order("updated_at").order("guild_id").order("user_id")
            ), timeout=300)
            for row in recentes:
                linhas[(str(row["guild_id"]), str(row["user_id"]))] = row
            for gid, uids in em_call.items():
                lista = sorted(uids)
                for i in range(0, len(lista), 200):
                    parte = lista[i:i + 200]
                    res = await self.db._run(
                        lambda g=gid, u=parte: self.bot.supabase.table("user_levels").select(campos)
                        .eq("guild_id", g).in_("user_id", u).execute()
                    )
                    for row in res.data or []:
                        linhas[(str(row["guild_id"]), str(row["user_id"]))] = row
            self._ultimo_scan = agora
        except Exception as e:
            logger.warning("[conquistas] scan: %s", e)
            # tenta o mesmo período e o mesmo pessoal de call no próximo scan
            for gid, uids in em_call.items():
                self._em_call.setdefault(gid, set()).update(uids)
        for row in linhas.values():
            try:
                await self.verificar(row["guild_id"], row["user_id"], row)
            except Exception as e:
                logger.warning("[conquistas] scan user=%s: %s", row.get("user_id"), e)

    @scan_loop.before_loop
    async def _antes(self):
        await self.bot.wait_until_ready()

    # ─── Comando ───
    @app_commands.command(name="conquistas", description="[Todos] Veja as conquistas suas (ou de alguém) neste servidor.")
    @app_commands.guild_only()
    @app_commands.describe(membro="De quem ver (padrão: você)")
    async def conquistas(self, interaction: discord.Interaction, membro: discord.Member | None = None):
        membro = membro or interaction.user
        await interaction.response.defer()
        await interaction.followup.send(embed=await self.montar_embed(interaction.guild_id, membro))

    async def contagem(self, gid, uid) -> tuple[int, int]:
        ja = await self._desbloqueadas(str(gid), str(uid))
        return len(ja), len(CONQUISTAS)

    async def montar_embed(self, gid, membro: discord.Member) -> discord.Embed:
        gid, uid = str(gid), str(membro.id)
        row = dict(await self.db.get_user_level(gid, uid) or {})
        row["wins"] = await self._wins(gid, uid)
        await self.verificar(gid, uid, row)
        ja = await self._desbloqueadas(gid, uid)

        linhas = []
        for cid, emoji, nome, desc, campo, meta in CONQUISTAS:
            if cid in ja:
                linhas.append(f"{emoji} **{nome}** — {desc} <:positive:1566274397466009691>")
            else:
                atual = min(valor_campo(row, campo), meta)
                linhas.append(f"<:y_cadeado:1585488777357295759> {nome} — {desc} `{atual}/{meta}`")

        e = embeds.info("\n".join(linhas), title=f"<:y_trofeu:1585488801344528384> Conquistas de {membro.display_name} — {len(ja)}/{len(CONQUISTAS)}")
        e.set_thumbnail(url=membro.display_avatar.url)
        return e


async def setup(bot):
    await bot.add_cog(Conquistas(bot))
