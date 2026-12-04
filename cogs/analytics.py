# cogs/analytics.py
import logging
from datetime import datetime, timezone, timedelta

import discord
from discord.ext import commands, tasks

logger = logging.getLogger(__name__)


class AnalyticsCog(commands.Cog):
    RECONCILE_DAYS = 7
    MAX_ROWS = 10_000

    def __init__(self, bot):
        self.bot = bot
        self.db = bot.db
        self.reconcile_loop.start()

    def cog_unload(self):
        self.reconcile_loop.cancel()

    @tasks.loop(hours=24)
    async def reconcile_loop(self):
        try:
            desde = (datetime.now(timezone.utc).date()
                     - timedelta(days=self.RECONCILE_DAYS))
            logger.info("[Analytics] Reconciliando desde %s...", desde.isoformat())

            def _q():
                return self.bot.supabase.table("economy_transactions") \
                    .select("guild_id, amount, created_at") \
                    .gte("created_at", desde.isoformat()) \
                    .gt("amount", 0) \
                    .limit(self.MAX_ROWS) \
                    .execute()

            res = await self.db._run(_q)
            rows = res.data or []

            if not rows:
                return

            agg: dict[tuple[str, str], int] = {}
            for r in rows:
                gid = str(r.get("guild_id") or "")
                if not gid:
                    continue
                created = str(r.get("created_at") or "")
                if len(created) < 10:
                    continue
                dia = created[:10]
                chave = (gid, dia)
                agg[chave] = agg.get(chave, 0) + int(r.get("amount", 0) or 0)

            if not agg:
                return

            payload = [
                {"guild_id": gid, "date": dia, "coins_earned": total}
                for (gid, dia), total in agg.items()
            ]

            try:
                await self.db._run(
                    lambda: self.bot.supabase.table("guild_analytics")
                    .upsert(payload, on_conflict="guild_id,date")
                    .execute()
                )
                logger.info("[Analytics] %s linhas reconciliadas.", len(payload))
            except Exception as e:
                logger.exception("[Analytics] bulk upsert falhou: %s", e)

        except Exception as e:
            logger.exception("[Analytics] erro no reconcile_loop: %s", e)

    @reconcile_loop.before_loop
    async def before_loop(self):
        await self.bot.wait_until_ready()


async def setup(bot):
    await bot.add_cog(AnalyticsCog(bot))