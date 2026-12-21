# cogs/leveling/core.py
import asyncio
import logging
import time
from datetime import datetime, timezone, timedelta

import discord
from discord.ext import commands, tasks

from shared.cache import xp_cooldowns, TTLCache
from utils.xp_math import (
    xp_por_mensagem,
    aplicar_multiplicadores,
    calcular_boosters,
)

logger = logging.getLogger(__name__)


# ─── Cache de boost de voto (5 min) ───
vote_boost_cache = TTLCache(ttl=300, max_size=50_000)

# ─── Locks por usuário (evita duplo XP em on_message concorrente) ───
# TTL 60s é suficiente: o processamento leva ~1-2s e o lock auto-expira
_user_locks: TTLCache = TTLCache(ttl=60, max_size=10_000)


def _get_user_lock(guild_id: str, user_id: str) -> asyncio.Lock:
    """Retorna (ou cria) um lock por usuário pra evitar duplo XP."""
    key = f"{guild_id}:{user_id}"
    lock = _user_locks.get(key)
    if lock is None:
        lock = asyncio.Lock()
        _user_locks.set(key, lock)
    return lock


class LevelingCore(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.db = bot.db
        self.reset_weekly_task.start()

    def cog_unload(self):
        self.reset_weekly_task.cancel()

    # ═══════════════════════════════════════════════════════
    # Helpers
    # ═══════════════════════════════════════════════════════
    def _bloqueado(
        self, config: dict, member: discord.Member, channel,
    ) -> bool:
        """Retorna True se o usuário/canal está bloqueado de ganhar XP."""
        canais = {str(channel.id)}
        parent_id = getattr(channel, "parent_id", None)
        if parent_id:  # tópicos/posts de fórum herdam o bloqueio do canal pai
            canais.add(str(parent_id))
        text_bl = {str(c) for c in (config.get("blacklisted_text_channels") or [])}
        if canais & text_bl:
            return True
        user_role_ids = {str(r.id) for r in member.roles}
        bl_roles = {str(r) for r in (config.get("blacklisted_roles") or [])}
        return bool(user_role_ids & bl_roles)

    async def _check_vote_boost(self, user_id: str) -> bool:
        """Retorna True se o usuário tem boost de voto ativo (1.5x)."""
        cached = vote_boost_cache.get(user_id)
        if cached is not None:
            return cached

        try:
            res = await self.db._run(
                lambda: self.bot.supabase.table("user_profiles")
                .select("vote_boost_until")
                .eq("user_id", user_id).eq("guild_id", "global").execute()
            )
        except Exception as e:
            logger.warning("[vote_boost] erro query user=%s: %s", user_id, e)
            vote_boost_cache.set(user_id, False)
            return False

        is_active = False
        if res.data and res.data[0].get("vote_boost_until"):
            try:
                dt = datetime.fromisoformat(
                    res.data[0]["vote_boost_until"].replace("Z", "+00:00")
                )
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=timezone.utc)
                is_active = datetime.now(timezone.utc) < dt
            except Exception as e:
                logger.warning("[vote_boost] parse erro user=%s: %s", user_id, e)

        vote_boost_cache.set(user_id, is_active)
        return is_active

    async def _update_streak(
        self, guild_id: str, user_id: str, user_data: dict | None,
    ) -> None:
        """Atualiza o streak diário do usuário (best-effort)."""
        try:
            last_at = user_data.get("last_streak_at") if user_data else None
            streak = int(user_data.get("streak") or 0) if user_data else 0

            now_dt = datetime.now(timezone.utc)
            today = now_dt.date()
            need_update = False

            if last_at:
                try:
                    last_date = datetime.fromisoformat(
                        str(last_at).replace("Z", "+00:00")
                    ).date()
                except Exception:
                    last_date = None

                if last_date == today:
                    return  # Já contou hoje
                elif last_date == today - timedelta(days=1):
                    streak += 1
                    need_update = True
                elif last_date is None or last_date < today - timedelta(days=1):
                    streak = 1
                    need_update = True
            else:
                streak = 1
                need_update = True

            if not need_update:
                return

            await self.db._run(
                lambda: self.bot.supabase.table("user_levels")
                .update({
                    "streak": streak,
                    "last_streak_at": now_dt.isoformat(),
                })
                .eq("guild_id", guild_id).eq("user_id", user_id).execute()
            )
        except Exception as e:
            logger.exception(
                "Streak update falhou (Guild: %s, User: %s): %s",
                guild_id, user_id, e,
            )

    # ═══════════════════════════════════════════════════════
    # Listener principal
    # ═══════════════════════════════════════════════════════
    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        if message.author.bot or not message.guild:
            return
        # Mensagens de sistema (fixou, boost, entrou...) e autores que já saíram
        if message.type not in (discord.MessageType.default, discord.MessageType.reply):
            return
        if not isinstance(message.author, discord.Member):
            return

        guild_id = str(message.guild.id)
        user_id = str(message.author.id)

        # ─── FIX: lock por usuário evita duplo XP em mensagens concorrentes ───
        lock = _get_user_lock(guild_id, user_id)
        async with lock:
            await self._process_message(message, guild_id, user_id)

    async def _process_message(
        self, message: discord.Message, guild_id: str, user_id: str,
    ):
        """Processa uma mensagem (já com lock adquirido)."""
        try:
            config = await self.db.get_guild_settings(guild_id)
        except Exception as e:
            logger.exception(
                "get_guild_settings falhou (Guild: %s): %s", guild_id, e,
            )
            return

        if self._bloqueado(config, message.author, message.channel):
            return

        try:
            cooldown = max(0, int(config.get("cooldown") or 60))
        except (TypeError, ValueError):
            cooldown = 60
        agora = time.time()
        chave = f"xpc:{guild_id}:{user_id}"

        if agora - xp_cooldowns.get(chave, 0) < cooldown:
            return

        # ─── Calcula XP (usa helper compartilhado) ───
        try:
            min_xp = int(config.get("min_xp") or 15)
            max_xp = int(config.get("max_xp") or 25)
        except (TypeError, ValueError):
            min_xp, max_xp = 15, 25
        base = xp_por_mensagem(min_xp, max_xp)

        mult = calcular_boosters(config, message.author, message.channel)
        ganho = aplicar_multiplicadores(base, global_mult=mult)

        if ganho <= 0:
            return

        # ─── 1) Award de XP (com retry para Errno 11) ───
        result = None
        for i in range(3):
            try:
                result = await self.db.increment_xp(
                    guild_id=guild_id, user_id=user_id,
                    exp=ganho, weekly_exp=ganho,
                )
                xp_cooldowns.set(chave, agora)
                break
            except Exception as e:
                err_str = str(e)
                if "[Errno 11]" in err_str and i < 2:
                    await asyncio.sleep(0.5)
                    continue

                # Cooldown de emergência de 5s pra não floodar o DB
                xp_cooldowns.set(chave, agora - (cooldown - 5))

                logger.exception(
                    "increment_xp falhou (Guild: %s, User: %s): %s",
                    guild_id, user_id, e,
                )
                return

        # ─── 2) Analytics + Global XP (em paralelo) ───
        async def _track_msg():
            try:
                await self.db._run(
                    lambda: self.bot.supabase.rpc("track_user_message", {
                        "p_guild_id": guild_id, "p_user_id": user_id,
                    }).execute()
                )
            except Exception as e:
                logger.warning("[track_user_message] erro user=%s: %s", user_id, e)

        async def _track_activity():
            try:
                await self.db._run(
                    lambda: self.bot.supabase.rpc("track_guild_activity", {
                        "p_guild_id": guild_id,
                        "p_field": "messages",
                        "p_amount": 1,
                    }).execute()
                )
            except Exception as e:
                logger.warning("[analytics] track msg guild=%s: %s", guild_id, e)

        async def _increment_global():
            try:
                is_boost = await self._check_vote_boost(user_id)
                mult_global = 1.5 if is_boost else 1.0
                xp_final_global = int(10 * mult_global)
                await self.db.increment_global_xp(user_id, xp_final_global)
            except Exception as e:
                logger.warning("[global_xp] erro chat user=%s: %s", user_id, e)

        await asyncio.gather(_track_msg(), _track_activity(), _increment_global())

        # ─── 3) Streak (SELECT + UPDATE condicional) ───
        user_data = None
        try:
            user_data = await self.db.get_user_level(guild_id, user_id)
        except Exception as e:
            logger.exception(
                "get_user_level falhou (Guild: %s, User: %s): %s",
                guild_id, user_id, e,
            )

        if user_data:
            await self._update_streak(guild_id, user_id, user_data)
            self.bot.dispatch("poin_stats", message, user_data)

        # ─── 4) Level up ───
        if result and result.get("leveled_up"):
            self.bot.dispatch(
                "poin_level_up",
                message.guild, message.author, message.channel,
                result["level"], config,
            )

    # ═══════════════════════════════════════════════════════
    # Reset semanal
    # ═══════════════════════════════════════════════════════
    @tasks.loop(hours=1)
    async def reset_weekly_task(self):
        agora = datetime.now(timezone.utc)
        inicio_semana = (agora - timedelta(days=agora.weekday())).replace(
            hour=0, minute=0, second=0, microsecond=0,
        )

        try:
            res = await self.db._run(
                lambda: self.bot.supabase.table("bot_state")
                .select("value").eq("key", "last_weekly_reset").execute()
            )
            ultimo_iso = res.data[0]["value"] if res.data else None
            ultimo = None
            if ultimo_iso:
                try:
                    ultimo = datetime.fromisoformat(
                        str(ultimo_iso).replace("Z", "+00:00")
                    )
                    if ultimo.tzinfo is None:
                        ultimo = ultimo.replace(tzinfo=timezone.utc)
                except Exception:
                    ultimo = None

            if ultimo and ultimo >= inicio_semana:
                return

            rpc = await self.db._run(
                lambda: self.bot.supabase.rpc("reset_weekly_xp").execute()
            )
            total = rpc.data if isinstance(rpc.data, int) else 0

            await self.db._run(
                lambda: self.bot.supabase.table("bot_state").upsert(
                    {"key": "last_weekly_reset", "value": agora.isoformat()},
                    on_conflict="key",
                ).execute()
            )

            logger.info(
                "[WEEKLY RESET] %s registros zerados (semana iniciada em %s)",
                total, inicio_semana.date(),
            )
        except Exception as e:
            logger.exception("[WEEKLY RESET] erro: %s", e)

    @reset_weekly_task.before_loop
    async def before_reset(self):
        await self.bot.wait_until_ready()


async def setup(bot):
    await bot.add_cog(LevelingCore(bot))