# cogs/leveling/voice.py
import logging
import random
import time

import discord
from discord.ext import commands, tasks

from shared.cache import xp_cooldowns

logger = logging.getLogger(__name__)


def _parse_min_users(raw) -> int:
    """Parseia min_users. Aceita int, string com dígitos, etc. Mínimo 1."""
    if isinstance(raw, int):
        return max(1, raw)
    digits = "".join(filter(str.isdigit, str(raw or "")))
    return int(digits) if digits else 1


def _parse_cooldown(raw, default: int = 60) -> int:
    """Parseia cooldown em segundos (o painel aceita de 10 a 3600)."""
    try:
        return max(10, int(raw))
    except (TypeError, ValueError):
        return default


def _xp_inteiro(valor: float) -> int:
    """O banco só aceita XP inteiro: 1.5 vira 1 ou 2 por sorteio (1.5 na média)."""
    return int(valor) + (random.random() < valor % 1)


def _parse_bool(raw, default: bool = True) -> bool:
    if raw is None:
        return default
    if isinstance(raw, bool):
        return raw
    return str(raw).strip().lower() in ("1", "true", "yes", "on")


class VoiceXP(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.db = bot.db
        self.voice_loop.start()

    def cog_unload(self):
        self.voice_loop.cancel()

    # ═══════════════════════════════════════════════════════
    # Loop principal (1 min)
    # ═══════════════════════════════════════════════════════
    @tasks.loop(minutes=1.0)
    async def voice_loop(self):
        # 1. Busca configs ativas
        try:
            res = await self.db._run(
                lambda: self.bot.supabase.table("guild_settings")
                .select(
                    "guild_id, voice_multiplier, voice_min_users, "
                    "voice_cooldown, blacklisted_roles, "
                    "blacklisted_voice_channels, voice_ignore_muted, "
                    "voice_ignore_bots"
                )
                .eq("voice_enabled", True).execute()
            )
            guilds_ativas = {r["guild_id"]: r for r in (res.data or [])}
        except Exception as e:
            logger.exception("[VOICE LOOP] erro ao buscar settings: %s", e)
            return

        if not guilds_ativas:
            return

        # 2. Coleta XP por guild
        rows: list[dict] = []      # quem ganha XP agora
        presentes: list[dict] = []  # todos os que contam tempo e moedas neste minuto
        members_map: dict[tuple[str, str], discord.Member] = {}
        channels_map: dict[tuple[str, str], discord.abc.GuildChannel] = {}

        agora = time.time()

        for guild in self.bot.guilds:
            try:
                self._collect_guild_rows(
                    guild, guilds_ativas, agora,
                    rows, presentes, members_map, channels_map,
                )
            except Exception as e:
                logger.exception(
                    "[VOICE LOOP] erro na guild %s: %s", guild.id, e,
                )
                continue

        if not presentes:
            return

        # 3. Bulk increment
        level_ups = []
        try:
            level_ups = await self.db.bulk_increment_voice(rows)
        except Exception as e:
            logger.exception("[VOICE LOOP] erro bulk increment: %s", e)

        # Economia: moedas por minuto em call (EconomyCog acumula e paga)
        self.bot.dispatch("poin_voice_tick", presentes, members_map)

        # 4. Track voice seconds
        try:
            gids: dict[str, list[str]] = {}
            for row in presentes:
                gids.setdefault(row["guild_id"], []).append(row["user_id"])

            for gid, uids in gids.items():
                await self.db._run(
                    lambda g=gid, users=uids: self.bot.supabase.rpc(
                        "increment_voice_seconds",
                        {"p_guild_id": g, "p_user_ids": users, "p_seconds": 60},
                    ).execute()
                )
        except Exception as e:
            logger.warning("[voice] track seconds: %s", e)

        # 5. Analytics
        try:
            gid_counter: dict[str, int] = {}
            for row in presentes:
                gid_counter[row["guild_id"]] = gid_counter.get(row["guild_id"], 0) + 1

            for gid, count in gid_counter.items():
                await self.db._run(
                    lambda g=gid, c=count: self.bot.supabase.rpc(
                        "track_guild_activity",
                        {"p_guild_id": g, "p_field": "voice_minutes", "p_amount": c},
                    ).execute()
                )
        except Exception as e:
            logger.warning("[analytics] track voice: %s", e)

        # 6. Processa level ups
        configs_cache: dict[str, dict] = {}

        for item in level_ups:
            gid = item.get("guild_id")
            uid = item.get("user_id")
            novo_nivel = item.get("new_level")

            if not gid or not uid:
                continue
            if novo_nivel is None:
                continue

            try:
                novo_nivel = int(novo_nivel)
            except (TypeError, ValueError):
                continue

            try:
                await self.db.increment_global_xp(uid, 5)
            except Exception as e:
                logger.warning("[global_xp] erro voz user=%s: %s", uid, e)

            try:
                guild = self.bot.get_guild(int(gid))
            except (TypeError, ValueError):
                guild = None

            if not guild:
                continue

            member = members_map.get((gid, uid))
            channel = channels_map.get((gid, uid))
            if not member or not channel:
                continue

            if gid not in configs_cache:
                try:
                    configs_cache[gid] = await self.db.get_guild_settings(gid)
                except Exception:
                    configs_cache[gid] = {}

            self.bot.dispatch(
                "poin_level_up", guild, member, channel,
                novo_nivel, configs_cache[gid],
            )

    # ═══════════════════════════════════════════════════════
    # Helper: coleta rows de uma guild
    # ═══════════════════════════════════════════════════════
    def _collect_guild_rows(
        self,
        guild: discord.Guild,
        guilds_ativas: dict,
        agora: float,
        rows: list[dict],
        presentes_rows: list[dict],
        members_map: dict,
        channels_map: dict,
    ):
        guild_id = str(guild.id)
        settings = guilds_ativas.get(guild_id)
        if not settings:
            return

        try:
            xp_por_min = float(settings.get("voice_multiplier") or 1.0)
        except (ValueError, TypeError):
            xp_por_min = 1.0

        min_users = _parse_min_users(settings.get("voice_min_users"))
        cooldown = _parse_cooldown(settings.get("voice_cooldown"), 60)
        ignore_muted = _parse_bool(settings.get("voice_ignore_muted"), True)
        ignore_bots = _parse_bool(settings.get("voice_ignore_bots"), True)

        bl_role_ids = {str(r) for r in (settings.get("blacklisted_roles") or [])}
        bl_voice_ids = {
            str(c) for c in (settings.get("blacklisted_voice_channels") or [])
        }

        afk_id = guild.afk_channel.id if guild.afk_channel else None

        for channel in (*guild.voice_channels, *guild.stage_channels):
            if str(channel.id) in bl_voice_ids or channel.id == afk_id:
                continue

            membros = []
            presentes = 0  # quem conta para o mínimo de usuários na call
            for m in channel.members:
                if not m.voice:
                    continue
                mutado = (
                    m.voice.self_mute or m.voice.self_deaf
                    or m.voice.mute or m.voice.deaf
                )
                if m.bot:
                    # Bots nunca ganham XP; "ignorar bots" só decide se contam no mínimo
                    if not ignore_bots:
                        presentes += 1
                    continue
                if ignore_muted and mutado:
                    continue
                presentes += 1
                membros.append(m)

            if presentes < min_users:
                continue

            for member in membros:
                user_role_ids = {str(r.id) for r in member.roles}
                if user_role_ids & bl_role_ids:
                    continue

                uid = str(member.id)
                presentes_rows.append({"guild_id": guild_id, "user_id": uid})
                members_map[(guild_id, uid)] = member
                channels_map[(guild_id, uid)] = channel

                # 5s de folga: o loop de 60s oscila um pouco e perderia minutos inteiros
                chave = f"vxc:{guild_id}:{uid}"
                if agora - xp_cooldowns.get(chave, 0) < cooldown - 5:
                    continue
                xp_cooldowns.set(chave, agora)

                xp = _xp_inteiro(xp_por_min)
                if xp > 0:
                    rows.append({
                        "guild_id": guild_id, "user_id": uid, "exp": xp, "voice_exp": xp,
                    })

    @voice_loop.before_loop
    async def before_voice(self):
        await self.bot.wait_until_ready()


async def setup(bot):
    await bot.add_cog(VoiceXP(bot))