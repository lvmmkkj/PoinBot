# cogs/economy.py
"""Comandos da economia + moedas por nível e por tempo em call."""
import asyncio
import logging

import discord
from discord import app_commands, ui
from discord.ext import commands, tasks

from shared.mensagens import comuns
from shared.economy_service import (
    EconomyService, frase_trabalho, multiplicador, taxa_pagamento,
)
from utils import components as comp, embeds

logger = logging.getLogger(__name__)

ERRO_GENERICO = "Não foi possível concluir agora. Tente novamente em instantes."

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


def _fmt_mult(mult: float) -> str:
    return f"{mult:g}x".replace(".", ",")


class EconomyCog(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.db = bot.db
        self.service = EconomyService(bot)
        # (guild_id, user_id) -> moedas de call ainda não pagas
        self._voz_pendente: dict[tuple[str, str], int] = {}
        self.pagar_voz.start()

    def cog_unload(self):
        self.pagar_voz.cancel()

    # ═══════════════════════════════════════════════════════
    # Comandos
    # ═══════════════════════════════════════════════════════
    @app_commands.command(name="saldo", description="[Todos] Verifica o seu saldo (ou o de outro membro).")
    @app_commands.guild_only()
    @app_commands.describe(membro="Membro para consultar (padrão: você)")
    async def saldo(self, interaction: discord.Interaction, membro: discord.Member | None = None):
        alvo = membro or interaction.user
        if alvo.bot:
            return await interaction.response.send_message(
                embed=embeds.error("Bots não têm carteira. <:y_poin:1585486269125886153>"), ephemeral=True,
            )
        await interaction.response.defer(ephemeral=True)
        try:
            carteira = await self.service.get_wallet(alvo.id, interaction.guild_id)
            bal = int(carteira.get("balance") or 0)
            cfg = await self.service.get_config(interaction.guild_id)
            sym = cfg.get("currency_symbol", "💰")

            proprio = alvo.id == interaction.user.id
            titulo = "Seu Saldo" if proprio else f"Saldo de {alvo.display_name}"
            sujeito = "Você tem" if proprio else f"{alvo.mention} tem"
            texto = f"## 💳 {titulo}\n{sujeito} **{bal:,}** {sym} na carteira."
            texto += f"\n🏦 No banco: **{int(carteira.get('bank') or 0):,}** {sym}"

            streak = int(carteira.get("daily_streak") or 0)
            if streak > 1:
                texto += f"\n<:y_fogo:1585488804310032395> Sequência do daily: **{streak} dias**"
            mult = multiplicador(cfg, alvo)
            if mult > 1:
                texto += f"\n⚡ Multiplicador por cargo: **{_fmt_mult(mult)}**"

            c = comp.container(accent=embeds.PRIMARY)
            c.add_item(comp.section(texto, accessory=comp.thumb(alvo.display_avatar.url)))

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

    @app_commands.command(name="daily", description="[Todos] Resgatar sua recompensa diária.")
    @app_commands.guild_only()
    async def daily(self, interaction: discord.Interaction):
        await interaction.response.defer()
        try:
            res = await self.service.claim(
                interaction.user.id, interaction.guild_id, "daily", interaction.user,
            )
            cfg = await self.service.get_config(interaction.guild_id)
            sym = cfg.get("currency_symbol", "💰")

            if not res.get("ok"):
                if not res.get("remaining_seconds"):
                    logger.error("[economy/daily] claim falhou: %s", res.get("error"))
                    return await interaction.followup.send(
                        embed=embeds.error(ERRO_GENERICO), ephemeral=True,
                    )
                rem = int(res.get("remaining_seconds", 0))
                streak = int(res.get("streak") or 0)
                extra = f"\n<:y_fogo:1585488804310032395> Sua sequência está em **{streak} dias**. Não perca!" if streak > 1 else ""
                return await interaction.followup.send(
                    embed=embeds.warn(
                        f"Você já pegou o seu daily.\n<:y_tempo:1585488774459039787> Volte <t:{int(discord.utils.utcnow().timestamp()) + rem}:R> "
                        f"(em **{_fmt_espera(rem)}**).{extra}",
                        title="<:y_tempo:1585488774459039787> Calma aí!"
                    ),
                    ephemeral=True
                )

            streak = int(res.get("streak") or 1)
            bonus = int(res.get("bonus") or 0)
            mult = float(res.get("mult") or 1)

            texto = (
                f"Você cuidou das lontras e ganhou:\n\n"
                f"**+ {int(res.get('amount', 0)):,}** {sym}\n"
            )
            if mult > 1:
                texto += f"> ⚡ Multiplicador do seu cargo: **{_fmt_mult(mult)}**\n"
            if bonus > 0:
                texto += f"> <:y_fogo:1585488804310032395> Bônus de sequência ({streak} dias, +{int(res.get('bonus_pct') or 0)}%): +{bonus:,} {sym}\n"
            elif streak == 1 and int(cfg.get("daily_streak_pct") or 0) > 0:
                texto += "> <:y_fogo:1585488804310032395> Volte amanhã para começar uma sequência e ganhar bônus.\n"

            texto += f"\n*Saldo atual:* **{int(res.get('new_balance', 0)):,}** {sym}"

            c = comp.container(accent=embeds.SUCCESS)
            c.add_item(comp.text("## <:y_moeda:1585488807715803316> Recompensa Diária Resgatada!"))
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

    @app_commands.command(name="trabalhar", description="[Todos] Trabalhe para ganhar moedas.")
    @app_commands.guild_only()
    async def trabalhar(self, interaction: discord.Interaction):
        await interaction.response.defer()
        try:
            res = await self.service.claim(
                interaction.user.id, interaction.guild_id, "work", interaction.user,
            )
            cfg = await self.service.get_config(interaction.guild_id)
            sym = cfg.get("currency_symbol", "💰")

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

            self.bot.dispatch("poin_work", interaction.user, interaction.channel)
            valor = int(res.get("amount", 0))
            mult = float(res.get("mult") or 1)
            frase = frase_trabalho(cfg, f"**{valor:,}** {sym}", comuns(interaction.user, interaction.guild))
            texto = frase
            if mult > 1:
                texto += f"\n> ⚡ Multiplicador do seu cargo: **{_fmt_mult(mult)}**"
            texto += f"\n\n*Saldo atual:* **{int(res.get('new_balance', 0)):,}** {sym}"

            c = comp.container(accent=embeds.SUCCESS)
            c.add_item(comp.text("## 💼 Trabalho Concluído!"))
            c.add_item(comp.section(texto, accessory=comp.thumb(interaction.user.display_avatar.url)))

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

    @app_commands.command(name="pagar", description="[Todos] Transfira moedas para outro membro.")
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
        sym = cfg.get("currency_symbol", "💰")
        pct = taxa_pagamento(cfg)

        async with _pay_lock(gid, interaction.user.id):
            bal = await self.service.get_balance(interaction.user.id, gid)
            if bal < valor:
                return await interaction.followup.send(
                    embed=embeds.error(
                        f"Saldo insuficiente. Você tem **{bal:,}** {sym} e tentou enviar **{valor:,}** {sym}."
                    ),
                    ephemeral=True,
                )

            taxa = int(valor * pct / 100)
            if pct > 0:
                taxa = max(1, taxa)
            valor_recebido = valor - taxa
            meta = {"to": str(membro.id), "from": str(interaction.user.id), "fee": taxa}

            new_bal_sender, erro = await self.service.transfer(
                interaction.user.id, membro.id, gid, valor, valor_recebido, meta,
            )
            if erro:
                return await interaction.followup.send(embed=embeds.error(erro), ephemeral=True)

        linha_taxa = f"**Taxa ({pct}%):** `{taxa:,}` {sym}\n" if taxa else ""
        c = comp.container(accent=embeds.SUCCESS)
        c.add_item(comp.section(
            f"## 💸 Transferência Realizada\n"
            f"{interaction.user.mention} enviou **{valor:,}** {sym} para {membro.mention}.\n\n"
            f"{linha_taxa}"
            f"**Valor recebido:** `{valor_recebido:,}` {sym}\n\n"
            f"*Seu novo saldo:* **{new_bal_sender:,}** {sym}",
            accessory=comp.thumb(membro.display_avatar.url)
        ))
        view = ui.LayoutView()
        view.add_item(c)
        await interaction.followup.send(view=view)

    banco = app_commands.Group(name="banco", description="Guarde moedas onde ninguém rouba.", guild_only=True)

    async def _mover(self, interaction: discord.Interaction, valor: int | None, depositar: bool):
        await interaction.response.defer(ephemeral=True)
        uid, gid = interaction.user.id, interaction.guild_id
        carteira = await self.service.get_wallet(uid, gid)
        disponivel = int(carteira.get("balance" if depositar else "bank") or 0)
        valor = valor or disponivel  # vazio = tudo
        if valor <= 0 or valor > disponivel:
            onde = "na carteira" if depositar else "no banco"
            return await interaction.followup.send(
                embed=embeds.error(f"Você tem **{disponivel:,}** {onde}."), ephemeral=True,
            )
        res = await self.service.mover_banco(uid, gid, valor if depositar else -valor)
        if not res.get("ok"):
            return await interaction.followup.send(embed=embeds.error(ERRO_GENERICO), ephemeral=True)
        sym = (await self.service.get_config(gid)).get("currency_symbol", "💰")
        await interaction.followup.send(embed=embeds.success(
            f"{'Depositado' if depositar else 'Sacado'}: **{valor:,}** {sym}\n"
            f"Carteira: **{int(res['balance']):,}** {sym} · Banco: **{int(res['bank']):,}** {sym}",
        ), ephemeral=True)

    @banco.command(name="depositar", description="[Todos] Guarda moedas no banco.")
    @app_commands.describe(valor="Quanto guardar (vazio = tudo)")
    async def depositar(self, interaction: discord.Interaction, valor: app_commands.Range[int, 1] | None = None):
        await self._mover(interaction, valor, True)

    @banco.command(name="sacar", description="[Todos] Tira moedas do banco.")
    @app_commands.describe(valor="Quanto sacar (vazio = tudo)")
    async def sacar(self, interaction: discord.Interaction, valor: app_commands.Range[int, 1] | None = None):
        await self._mover(interaction, valor, False)

    @app_commands.command(name="roubar", description="[Todos] Tente roubar a carteira de alguém. Se falhar, paga multa.")
    @app_commands.guild_only()
    @app_commands.describe(membro="De quem roubar")
    async def roubar(self, interaction: discord.Interaction, membro: discord.Member):
        if membro.bot or membro.id == interaction.user.id:
            return await interaction.response.send_message(
                embed=embeds.error("Escolha outro membro (não pode ser você nem um bot)."), ephemeral=True,
            )
        cfg = await self.service.get_config(interaction.guild_id)
        if not cfg.get("rob_enabled"):
            return await interaction.response.send_message(
                embed=embeds.error("O roubo está desligado neste servidor."), ephemeral=True,
            )
        await interaction.response.defer()
        res = await self.service.roubar(interaction.user.id, membro.id, interaction.guild_id)
        sym = cfg.get("currency_symbol", "💰")
        if not res.get("ok"):
            erro = {
                "ladrao_pobre": f"Você precisa de pelo menos **{res.get('min')}** {sym} na carteira.",
                "alvo_pobre": "Essa pessoa não tem o bastante na carteira para valer o risco.",
                "protegido": "Essa pessoa acabou de ser roubada. Deixe ela respirar.",
                "espera": f"A polícia está de olho. Tente em **{_fmt_espera(res.get('segundos', 0))}**.",
            }.get(res.get("error"), ERRO_GENERICO)
            return await interaction.followup.send(embed=embeds.error(erro), ephemeral=True)
        valor = int(res["valor"])
        if res.get("sucesso"):
            texto = f"## 🦹 Roubo bem-sucedido\n{interaction.user.mention} levou **{valor:,}** {sym} de {membro.mention}."
        else:
            texto = f"## 🚓 Pego no flagra\n{interaction.user.mention} tentou roubar {membro.mention} e pagou **{valor:,}** {sym} de multa."
        c = comp.container(accent=embeds.SUCCESS if res.get("sucesso") else embeds.ERROR)
        c.add_item(comp.text(texto))
        view = ui.LayoutView()
        view.add_item(c)
        await interaction.followup.send(view=view, allowed_mentions=discord.AllowedMentions.none())

    # ═══════════════════════════════════════════════════════
    # Moedas ao subir de nível
    # ═══════════════════════════════════════════════════════
    @commands.Cog.listener()
    async def on_poin_level_up(
        self, guild: discord.Guild, member: discord.Member,
        channel, novo_nivel: int, settings: dict,
    ):
        try:
            cfg = await self.service.get_config(guild.id)
            por_nivel = int(cfg.get("level_up_coins") or 0)
            if por_nivel <= 0 or member.bot:
                return
            valor = int(por_nivel * int(novo_nivel) * multiplicador(cfg, member))
            if valor > 0:
                await self.service.add_balance(
                    member.id, guild.id, valor, "level_up", {"level": int(novo_nivel)},
                )
        except Exception as e:
            logger.exception(
                "Cog: Economy | level_up | Guild: %s | User: %s | %s",
                guild.id, member.id, e,
            )

    # ═══════════════════════════════════════════════════════
    # Moedas por tempo em call (acumula e paga a cada 5 min)
    # ═══════════════════════════════════════════════════════
    @commands.Cog.listener()
    async def on_poin_voice_tick(self, rows: list[dict], members_map: dict):
        configs: dict[str, dict] = {}
        for row in rows:
            gid, uid = str(row.get("guild_id")), str(row.get("user_id"))
            if gid not in configs:
                configs[gid] = await self.service.get_config(gid)
            cfg = configs[gid]
            por_minuto = int(cfg.get("voice_coins_per_minute") or 0)
            if por_minuto <= 0:
                continue
            valor = int(por_minuto * multiplicador(cfg, members_map.get((gid, uid))))
            if valor > 0:
                chave = (gid, uid)
                self._voz_pendente[chave] = self._voz_pendente.get(chave, 0) + valor

    @tasks.loop(minutes=5)
    async def pagar_voz(self):
        await self._pagar_voz_pendente()

    async def _pagar_voz_pendente(self):
        if not self._voz_pendente:
            return
        pendente, self._voz_pendente = self._voz_pendente, {}
        for (gid, uid), valor in pendente.items():
            ok = await self.service.add_balance(uid, gid, valor, "voice", {"source": "call"})
            if ok is None:
                logger.warning("[economy/voz] falhou user=%s guild=%s valor=%s", uid, gid, valor)

    @pagar_voz.before_loop
    async def _antes_voz(self):
        await self.bot.wait_until_ready()

    @pagar_voz.after_loop
    async def _depois_voz(self):
        # Ao descarregar o cog, paga o que ficou acumulado
        if self.pagar_voz.is_being_cancelled():
            try:
                await self._pagar_voz_pendente()
            except Exception as e:
                logger.warning("[economy/voz] pagamento final falhou: %s", e)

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
