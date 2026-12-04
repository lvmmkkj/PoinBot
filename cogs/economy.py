# cogs/economy.py
"""Comandos da economia — sem listeners (LevelingCore já cuida de XP/conquistas)."""
import asyncio
import logging

import discord
from discord import app_commands, ui
from discord.ext import commands

from shared.economy_service import EconomyService
from utils import components as comp, embeds

logger = logging.getLogger(__name__)

ERRO_GENERICO = "Não foi possível concluir agora. Tente novamente em instantes."
TAXA_TRANSFERENCIA = 0.05

# Um lock por (servidor, usuário): impede que dois /pagar simultâneos
# passem na checagem de saldo antes do débito (gasto duplo).
_pay_locks: dict[tuple[int, int], asyncio.Lock] = {}


def _pay_lock(guild_id: int, user_id: int) -> asyncio.Lock:
    key = (guild_id, user_id)
    lock = _pay_locks.get(key)
    if lock is None:
        if len(_pay_locks) > 5_000:  # limpeza simples dos locks livres
            for k in [k for k, v in _pay_locks.items() if not v.locked()]:
                _pay_locks.pop(k, None)
        lock = _pay_locks[key] = asyncio.Lock()
    return lock


def _fmt_espera(segundos: int) -> str:
    segundos = max(0, int(segundos))
    h, resto = divmod(segundos, 3600)
    m, s = divmod(resto, 60)
    if h:
        return f"{h}h {m}m"
    if m:
        return f"{m}m {s}s"
    return f"{s}s"


class EconomyCog(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.db = bot.db
        self.service = EconomyService(bot)

    @app_commands.command(name="saldo", description="Verifica o seu saldo (ou o de outro membro).")
    @app_commands.guild_only()
    @app_commands.describe(membro="Membro para consultar (padrão: você)")
    async def saldo(self, interaction: discord.Interaction, membro: discord.Member | None = None):
        alvo = membro or interaction.user
        if alvo.bot:
            return await interaction.response.send_message(
                embed=embeds.error("Bots não têm carteira. 🦦"), ephemeral=True,
            )
        await interaction.response.defer(ephemeral=True)
        try:
            bal = await self.service.get_balance(alvo.id, interaction.guild_id)
            cfg = await self.service.get_config(interaction.guild_id)
            sym = cfg.get("currency_symbol", "🪙")

            titulo = "Seu Saldo" if alvo.id == interaction.user.id else f"Saldo de {alvo.display_name}"
            sujeito = "Você tem" if alvo.id == interaction.user.id else f"{alvo.mention} tem"
            c = comp.container(accent=embeds.PRIMARY)
            c.add_item(comp.section(
                f"## 💳 {titulo}\n{sujeito} **{bal:,}** {sym} neste servidor.",
                accessory=comp.thumb(alvo.display_avatar.url)
            ))

            view = ui.LayoutView(timeout=None)
            view.add_item(c)
            await interaction.followup.send(view=view, ephemeral=True)
        except Exception as e:
            logger.exception(
                "Cog: Economy | Cmd: /saldo | User: %s | %s",
                interaction.user.id, e,
            )
            await interaction.followup.send(
                embed=embeds.error(ERRO_GENERICO), ephemeral=True,
            )

    @app_commands.command(name="daily", description="Resgatar sua recompensa diária.")
    @app_commands.guild_only()
    async def daily(self, interaction: discord.Interaction):
        await interaction.response.defer()
        try:
            res = await self.service.claim(interaction.user.id, interaction.guild_id, "daily")
            cfg = await self.service.get_config(interaction.guild_id)
            sym = cfg.get("currency_symbol", "🪙")

            if not res.get("ok"):
                if not res.get("remaining_seconds"):
                    logger.error("[economy/daily] claim falhou: %s", res.get("error"))
                    return await interaction.followup.send(
                        embed=embeds.error(ERRO_GENERICO), ephemeral=True,
                    )
                rem = int(res.get("remaining_seconds", 0))
                return await interaction.followup.send(
                    embed=embeds.warn(
                        f"Você já pegou o seu daily.\n⏳ Volte <t:{int(discord.utils.utcnow().timestamp()) + rem}:R> "
                        f"(em **{_fmt_espera(rem)}**).",
                        title="⏳ Calma aí!"
                    ),
                    ephemeral=True
                )

            gid = str(interaction.guild.id)
            uid = str(interaction.user.id)
            bonus_pct = 0.0
            streak = 0
            try:
                dados = await self.db.get_user_level(gid, uid)
                streak = int(dados.get("streak", 0)) if dados else 0
                bonus_pct = min(0.50, (streak // 7) * 0.10)
            except Exception as e:
                logger.warning("[economy/daily] erro streak: %s", e)

            bonus_valor = int(res.get('amount', 0) * bonus_pct)

            if bonus_valor > 0:
                new_bal = await self.service.add_balance(
                    uid, gid, bonus_valor, "daily_streak_bonus",
                )
                if new_bal is None:
                    logger.warning(
                        "[economy/daily] bônus de streak falhou para user=%s guild=%s",
                        uid, gid,
                    )
                else:
                    res['amount'] += bonus_valor
                    res['new_balance'] = int(res.get('new_balance', 0)) + bonus_valor

            c = comp.container(accent=embeds.SUCCESS)
            c.add_item(comp.text("## 🪙 Recompensa Diária Resgatada!"))

            texto = (
                f"Você cuidou das lontras e ganhou:\n\n"
                f"**+ {int(res.get('amount', 0)):,}** {sym}\n"
            )

            if bonus_valor > 0 and res.get('new_balance'):
                texto += f"> 🔥 **Bônus de Streak ({streak} dias):** +{bonus_valor:,} {sym}\n"
                texto += "> *(A cada 7 dias seguidos, você ganha +10% de bônus!)*\n"

            texto += (
                f"\n*Saldo atual:* **{int(res.get('new_balance', 0)):,}** {sym}\n"
                f"*Volte amanhã para pegar mais!*"
            )

            c.add_item(comp.section(texto, accessory=comp.thumb(interaction.user.display_avatar.url)))

            view = ui.LayoutView()
            view.add_item(c)
            await interaction.followup.send(view=view)
        except Exception as e:
            logger.exception(
                "Cog: Economy | Cmd: /daily | User: %s | %s",
                interaction.user.id, e,
            )
            await interaction.followup.send(
                embed=embeds.error(ERRO_GENERICO), ephemeral=True,
            )

    @app_commands.command(name="trabalhar", description="Trabalhe para ganhar moedas.")
    @app_commands.guild_only()
    async def trabalhar(self, interaction: discord.Interaction):
        await interaction.response.defer()
        try:
            res = await self.service.claim(interaction.user.id, interaction.guild_id, "work")
            cfg = await self.service.get_config(interaction.guild_id)
            sym = cfg.get("currency_symbol", "🪙")

            if not res.get("ok"):
                if not res.get("remaining_seconds"):
                    logger.error("[economy/trabalhar] claim falhou: %s", res.get("error"))
                    return await interaction.followup.send(
                        embed=embeds.error(ERRO_GENERICO), ephemeral=True,
                    )
                rem = int(res.get("remaining_seconds", 0))
                return await interaction.followup.send(
                    embed=embeds.warn(
                        f"Você está cansado(a).\n😴 Descanse e volte "
                        f"<t:{int(discord.utils.utcnow().timestamp()) + rem}:R> (em **{_fmt_espera(rem)}**).",
                        title="😴 Cansado..."
                    ),
                    ephemeral=True
                )

            c = comp.container(accent=embeds.SUCCESS)
            c.add_item(comp.text("## 💼 Trabalho Concluído!"))
            c.add_item(comp.section(
                f"Você trabalhou duro e ganhou:\n\n"
                f"**+ {int(res.get('amount', 0))}** {sym}\n\n"
                f"*Saldo atual:* **{int(res.get('new_balance', 0)):,}** {sym}",
                accessory=comp.thumb(interaction.user.display_avatar.url)
            ))

            view = ui.LayoutView()
            view.add_item(c)
            await interaction.followup.send(view=view)
        except Exception as e:
            logger.exception(
                "Cog: Economy | Cmd: /trabalhar | User: %s | %s",
                interaction.user.id, e,
            )
            await interaction.followup.send(
                embed=embeds.error(ERRO_GENERICO), ephemeral=True,
            )

    @app_commands.command(name="pagar", description="Transfira moedas para outro membro (taxa de 5%).")
    @app_commands.guild_only()
    @app_commands.describe(membro="Quem vai receber", valor="Quantidade de moedas (mínimo 2)")
    @app_commands.checks.cooldown(3, 15.0)
    async def pagar(
        self, interaction: discord.Interaction, membro: discord.Member,
        valor: app_commands.Range[int, 2, 1_000_000_000],
    ):
        if membro.bot or membro.id == interaction.user.id:
            return await interaction.response.send_message(
                embed=embeds.error("Escolha outro membro (não pode ser você nem um bot)."),
                ephemeral=True,
            )

        await interaction.response.defer()
        gid = interaction.guild.id
        cfg = await self.service.get_config(interaction.guild_id)
        sym = cfg.get("currency_symbol", "🪙")

        async with _pay_lock(gid, interaction.user.id):
            bal = await self.service.get_balance(interaction.user.id, gid)
            if bal < valor:
                return await interaction.followup.send(
                    embed=embeds.error(
                        f"Saldo insuficiente. Você tem **{bal:,}** {sym} e tentou enviar **{valor:,}** {sym}."
                    ),
                    ephemeral=True,
                )

            taxa = max(1, int(valor * TAXA_TRANSFERENCIA))
            valor_recebido = valor - taxa
            meta = {"to": str(membro.id), "from": str(interaction.user.id), "fee": taxa}

            new_bal_sender = await self.service.add_balance(
                interaction.user.id, gid, -valor, "pay_out", meta,
            )
            if new_bal_sender is None:
                return await interaction.followup.send(
                    embed=embeds.error("Falha ao debitar o valor. Nada foi cobrado; tente novamente."),
                    ephemeral=True,
                )
            if new_bal_sender < 0:
                # Defesa extra caso a RPC não impeça saldo negativo
                await self.service.add_balance(interaction.user.id, gid, valor, "pay_refund", meta)
                return await interaction.followup.send(
                    embed=embeds.error("Saldo insuficiente."), ephemeral=True,
                )

            new_bal_receiver = await self.service.add_balance(
                membro.id, gid, valor_recebido, "pay_in", meta,
            )
            if new_bal_receiver is None:
                refund_bal = await self.service.add_balance(
                    interaction.user.id, gid, valor, "pay_refund", meta,
                )
                logger.error(
                    "Cog: Economy | /pagar | Refund user=%s -> %s (refund_ok=%s)",
                    interaction.user.id, membro.id, refund_bal is not None,
                )
                return await interaction.followup.send(
                    embed=embeds.error("Falha ao transferir. Seu saldo foi restaurado."),
                    ephemeral=True,
                )

        c = comp.container(accent=embeds.SUCCESS)
        c.add_item(comp.section(
            f"## 💸 Transferência Realizada\n"
            f"{interaction.user.mention} enviou **{valor:,}** {sym} para {membro.mention}.\n\n"
            f"**Taxa da Lontra (5%):** `{taxa:,}` {sym}\n"
            f"**Valor recebido:** `{valor_recebido:,}` {sym}\n\n"
            f"*Seu novo saldo:* **{new_bal_sender:,}** {sym}",
            accessory=comp.thumb(membro.display_avatar.url)
        ))
        view = ui.LayoutView()
        view.add_item(c)
        await interaction.followup.send(view=view)

    async def cog_app_command_error(self, interaction: discord.Interaction, error: app_commands.AppCommandError):
        original = getattr(error, "original", error)

        async def _avisar(texto: str):
            try:
                if interaction.response.is_done():
                    await interaction.followup.send(embed=embeds.error(texto), ephemeral=True)
                else:
                    await interaction.response.send_message(embed=embeds.error(texto), ephemeral=True)
            except discord.HTTPException:
                pass

        if isinstance(original, (app_commands.CheckFailure, app_commands.MissingPermissions)):
            return await _avisar("Você não tem permissão para usar este comando.")
        if isinstance(original, app_commands.CommandOnCooldown):
            return await _avisar(f"Comando em cooldown. Tente em {original.retry_after:.1f}s.")

        # Erro inesperado: bot/errors.py registra e reporta ao canal de bugs
        await _avisar("Ocorreu um erro interno. A equipe já foi notificada.")


async def setup(bot):
    await bot.add_cog(EconomyCog(bot))