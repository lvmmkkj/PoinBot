# cogs/shop.py
"""Loja da economia: cargos (permanentes ou temporários), limites, promoções e avisos."""
import logging
import re

import discord
from discord import app_commands, ui
from discord.ext import commands, tasks

from cogs.shop_telas import VitrineLoja, abrir_inventario
from shared import mensagens as msgs
from shared.shop_service import (
    ShopService, fmt_duracao, ler_data, preco_atual, promocao_ativa,
)
from shared.economy_service import EconomyService
from shared.emoji import emoji_valido
from shared.protecoes import permissoes_graves
from utils import components as comp, embeds

logger = logging.getLogger(__name__)


def _safe_emoji(raw) -> discord.PartialEmoji | None:
    """Converte o ícone do item em emoji válido. Texto qualquer vira None.

    Um único ícone inválido fazia o Discord rejeitar o menu inteiro da loja.
    """
    texto = str(raw or "").strip()
    if not emoji_valido(texto):
        return None
    return discord.PartialEmoji.from_str(texto)


def _int(value, default: int) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _ts(valor, estilo: str = "R") -> str:
    dt = ler_data(valor)
    return f"<t:{int(dt.timestamp())}:{estilo}>" if dt else ""


def _detalhes_item(item: dict) -> list[str]:
    """Regras do item em frases curtas (para o menu e a mensagem da compra)."""
    partes = []
    stock = _int(item.get("stock"), -1)
    if stock == 0:
        partes.append("Esgotado")
    elif stock > 0:
        partes.append(f"{stock} em estoque")
    duracao = fmt_duracao(item.get("duration_hours"))
    if duracao:
        partes.append(f"Dura {duracao}")
    if item.get("usable"):
        partes.append("Usável")
    if item.get("required_role_id") or item.get("required_item_id"):
        partes.append("Tem requisito")
    nivel = _int(item.get("min_level"), 0)
    if nivel > 0:
        partes.append(f"Nível {nivel}+")
    limite = _int(item.get("per_user_limit"), 0)
    if limite > 0:
        partes.append(f"Máx. {limite} por pessoa")
    return partes


ERROS_COMPRA = {
    "insufficient_balance": "Você não tem moedas suficientes.",
    "out_of_stock": "Este item está esgotado.",
    "not_found": "Este item não existe mais.",
}


class ShopCog(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.db = bot.db
        self.service = ShopService(bot)
        self.econ = EconomyService(bot)
        self.retirar_cargos.start()

    def cog_unload(self):
        self.retirar_cargos.cancel()

    @app_commands.command(name="loja", description="[Todos] Abre a loja de itens do servidor.")
    @app_commands.guild_only()
    async def loja(self, interaction: discord.Interaction):
        await interaction.response.defer()

        try:
            items = await self.service.get_items(interaction.guild_id)
        except Exception as e:
            logger.exception(
                "Cog: Shop | /loja | get_items | Guild: %s | %s",
                interaction.guild_id, e,
            )
            return await interaction.followup.send(
                embed=embeds.error("Erro ao carregar a loja."), ephemeral=True,
            )

        items = [i for i in items if i.get("listed", True)]
        if not items:
            return await interaction.followup.send(
                embed=embeds.info("A loja está vazia no momento.", title="🛒 Loja Vazia"),
                ephemeral=True,
            )

        balance = await self.econ.get_balance(interaction.user.id, interaction.guild_id)
        cfg = await self.econ.get_config(interaction.guild_id)
        sym = cfg.get("currency_symbol", "💰")

        items.sort(key=preco_atual)
        await VitrineLoja(self, interaction, items, balance, sym).enviar()

    async def _comprar(self, inter: discord.Interaction, item: dict, sym: str):
        exigido = _int(item.get("required_role_id"), 0)
        if exigido and not any(r.id == exigido for r in getattr(inter.user, "roles", [])):
            return await inter.followup.send(
                embed=embeds.error(f"Este item pede o cargo <@&{exigido}>."), ephemeral=True,
            )
        try:
            res = await self.service.buy_item(inter.user.id, inter.guild_id, int(item["id"]))
        except Exception as e:
            logger.exception(
                "Cog: Shop | compra | User: %s | Item: %s | %s",
                inter.user.id, item.get("id"), e,
            )
            return await inter.followup.send(
                embed=embeds.error("Erro ao processar compra."), ephemeral=True,
            )

        if not res.get("ok"):
            err = res.get("error")
            if err == "level_too_low":
                msg = (f"Este item pede nível **{res.get('min_level')}**. "
                       f"Você está no nível **{res.get('level', 0)}**.")
            elif err == "missing_item":
                msg = f"Para comprar, você precisa ter o item **{res.get('item')}**."
            elif err == "limit_reached":
                msg = f"Você já comprou este item o máximo de vezes permitido ({res.get('limit')})."
            elif err == "insufficient_balance" and res.get("price") is not None:
                msg = f"Você não tem moedas suficientes. O item custa **{int(res['price']):,}** {sym}."
            else:
                msg = ERROS_COMPRA.get(err, "Ocorreu um erro.")
            return await inter.followup.send(embed=embeds.error(f"<:negative:1566274395603738634> {msg}"), ephemeral=True)

        expira = res.get("expires_at")
        aviso_cargo = ""
        falhou_cargo = False
        role_id = _int(item.get("role_id"), 0)
        if role_id and inter.guild:
            role = inter.guild.get_role(role_id)
            membro = inter.user
            if role is None:
                falhou_cargo = True
                aviso_cargo = "\n<:warning:1566274393787731978> O cargo deste item não existe mais. Avise a staff do servidor."
            elif permissoes_graves(role):  # o cargo pode ter ganhado poder depois de o item ser criado
                falhou_cargo, role = True, None
            if role and isinstance(membro, discord.Member):
                if role in membro.roles:
                    if expira and res.get("renewed"):
                        aviso_cargo = f"\n<:y_tempo:1585488774459039787> Tempo somado: o cargo {role.mention} agora vale até {_ts(expira, 'f')}."
                    elif expira:
                        # Cargo dado antes pela staff: não some quando a compra vencer
                        try:
                            await self.service.keep_role_on_expiry(inter.user.id, inter.guild_id, int(item["id"]))
                        except Exception as e:
                            logger.warning("Cog: Shop | keep_role | %s", e)
                        aviso_cargo = f"\nVocê já tinha o cargo {role.mention}, então ele continua com você."
                else:
                    try:
                        await membro.add_roles(role, reason="Compra na loja")
                        aviso_cargo = f"\n<:y_presente:1585488794344493178> Você recebeu o cargo {role.mention}!"
                        if expira:
                            aviso_cargo += f"\n<:y_tempo:1585488774459039787> Ele sai {_ts(expira)} ({_ts(expira, 'f')})."
                    except discord.HTTPException as e:
                        falhou_cargo = True
                        logger.warning(
                            "Cog: Shop | add_roles | Role: %s | User: %s | %s",
                            role.id, membro.id, e,
                        )
                        aviso_cargo = (
                            "\n<:warning:1566274393787731978> Não consegui entregar o cargo deste item (meu cargo precisa "
                            "estar acima dele). Avise a staff do servidor."
                        )

        # Cargo não entregue (apagado ou acima do bot): devolve as moedas
        if falhou_cargo:
            saldo = await self.service.undo_purchase(inter.user.id, inter.guild_id, int(item["id"]))
            if saldo is not None:
                return await inter.followup.send(embed=embeds.error(
                    "<:negative:1566274395603738634> Não consegui entregar o cargo, então a compra foi cancelada e as moedas "
                    f"voltaram. Saldo: **{saldo:,}** {sym}. Avise a staff do servidor."
                ), ephemeral=True)

        await self._avisar_staff(inter, item, res, sym)

        new_balance = int(res.get("new_balance", 0))
        preco = int(res.get("price") or 0)
        frase = await msgs.texto(
            self.bot.db, inter.guild.id, "loja", usuario=inter.user.mention,
            item=item.get("name") or "Item", preco=f"{preco:,} {sym}", servidor=inter.guild.name,
        ) or f"Você comprou **{item.get('name') or 'Item'}** por **{preco:,}** {sym}."
        c = comp.container(accent=embeds.SUCCESS)
        c.add_item(comp.text("## <:positive:1566274397466009691> Compra Realizada!"))
        c.add_item(comp.section(
            f"{frase}{aviso_cargo}\n\n"
            f"*Saldo atual:* **{new_balance:,}** {sym}",
            accessory=comp.thumb(inter.user.display_avatar.url),
        ))
        view_sucesso = ui.LayoutView(timeout=None)
        view_sucesso.add_item(c)
        await inter.followup.send(view=view_sucesso, ephemeral=True)

    async def _avisar_staff(self, inter: discord.Interaction, item: dict, res: dict, sym: str, acao: str = "comprou"):
        canal_id = _int(res.get("notify_channel_id") or item.get("notify_channel_id"), 0)
        if not canal_id or not inter.guild:
            return
        canal = inter.guild.get_channel(canal_id)
        if not isinstance(canal, discord.abc.Messageable):
            return
        try:
            await canal.send(
                f"🛒 {inter.user.mention} {acao} **{item.get('icon') or '<:y_caixa:1585488828825731133>'} {item.get('name') or 'Item'}** "
                + (f" por **{int(res.get('price') or 0):,}** {sym}." if acao == "comprou" else "."),
                allowed_mentions=discord.AllowedMentions.none(),
            )
        except discord.HTTPException as e:
            logger.warning(
                "Cog: Shop | aviso de compra | Guild: %s | Canal: %s | %s",
                inter.guild_id, canal_id, e,
            )

    @app_commands.command(name="inventario", description="[Todos] Veja, use, venda ou presenteie seus itens.")
    @app_commands.guild_only()
    async def inventario(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        await abrir_inventario(self, interaction)

    # ═══════════════════════════════════════════════════════
    # Cargos temporários vencidos
    # ═══════════════════════════════════════════════════════
    @tasks.loop(minutes=5)
    async def retirar_cargos(self):
        vencidos = await self.service.get_expired_roles()
        for entry in vencidos:
            try:
                await self._retirar(entry)
            except Exception as e:
                logger.warning(
                    "Cog: Shop | retirar cargo | Inv: %s | %s", entry.get("id"), e,
                )

    async def _retirar(self, entry: dict):
        role_id = _int(entry.get("role_id"), 0)
        guild = self.bot.get_guild(_int(entry.get("guild_id"), 0))
        if guild and guild.unavailable:  # sem a lista de cargos: tenta na próxima volta
            return
        if role_id and guild and not await self.service.has_active_role(
            entry["user_id"], entry["guild_id"], entry["role_id"],
        ):
            role = guild.get_role(role_id)
            membro = guild.get_member(_int(entry.get("user_id"), 0))
            if role and membro and role in membro.roles:
                try:
                    await membro.remove_roles(role, reason="Cargo temporário da loja expirou")
                except discord.Forbidden:
                    logger.warning(
                        "Cog: Shop | sem permissão para tirar cargo %s em %s", role_id, guild.id,
                    )
        # Sem servidor (bot saiu) ou sem cargo: marca para não tentar de novo
        await self.service.mark_role_removed(entry["id"])

    @retirar_cargos.before_loop
    async def _antes_retirar(self):
        await self.bot.wait_until_ready()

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
    await bot.add_cog(ShopCog(bot))
