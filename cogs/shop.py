# cogs/shop.py
"""Loja da economia — entrega de cargo correta e erros logados."""
import logging
import re
from datetime import datetime

import discord
from discord import app_commands, ui
from discord.ext import commands

from shared.shop_service import ShopService
from shared.economy_service import EconomyService
from shared.emoji import emoji_valido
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


class ShopCog(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.db = bot.db
        self.service = ShopService(bot)
        self.econ = EconomyService(bot)

    @app_commands.command(name="loja", description="Abre a loja de itens do servidor.")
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

        if not items:
            return await interaction.followup.send(
                embed=embeds.info("A loja está vazia no momento.", title="🛒 Loja Vazia"),
                ephemeral=True,
            )

        balance = await self.econ.get_balance(interaction.user.id, interaction.guild_id)
        cfg = await self.econ.get_config(interaction.guild_id)
        sym = cfg.get("currency_symbol", "🪙")

        items_by_id = {str(i["id"]): i for i in items}
        options = []
        for item in items[:25]:
            stock = _int(item.get("stock"), -1)
            if stock == 0:
                stock_txt = "❌ ESGOTADO"
            elif stock < 0:
                stock_txt = "Ilimitado"
            else:
                stock_txt = f"{stock} em estoque"

            preco = _int(item.get("price"), 0)
            label = f"{item.get('name') or 'Item'} — {preco:,} {sym}"
            descricao = str(item.get("description") or "").strip()[:60]
            options.append(discord.SelectOption(
                label=label[:100],
                value=str(item["id"]),
                description=(f"{descricao} | {stock_txt}" if descricao else stock_txt)[:100],
                emoji=_safe_emoji(item.get("icon")) or "📦",
            ))

        select = discord.ui.Select(placeholder="Selecione um item para comprar...", options=options)

        async def _buy_callback(select_interaction: discord.Interaction):
            item_id = select.values[0]
            item = items_by_id.get(item_id)
            if not item:
                return await select_interaction.response.send_message(
                    embed=embeds.error("Item não encontrado."), ephemeral=True,
                )
            # Compra + entrega de cargo podem passar de 3s: confirma a interação antes
            await select_interaction.response.defer(ephemeral=True, thinking=True)

            try:
                res = await self.service.buy_item(
                    select_interaction.user.id,
                    select_interaction.guild_id,
                    int(item_id),
                )
            except Exception as e:
                logger.exception(
                    "Cog: Shop | _buy_callback | User: %s | Item: %s | %s",
                    select_interaction.user.id, item_id, e,
                )
                return await select_interaction.followup.send(
                    embed=embeds.error("Erro ao processar compra."), ephemeral=True,
                )

            if not res.get("ok"):
                err = res.get("error")
                msg = (
                    "❌ Você não tem moedas suficientes!" if err == "insufficient_balance"
                    else "❌ Este item está esgotado!" if err == "out_of_stock"
                    else "❌ Ocorreu um erro."
                )
                return await select_interaction.followup.send(
                    embed=embeds.error(msg), ephemeral=True,
                )

            aviso_cargo = ""
            role_id = _int(item.get("role_id"), 0)
            if role_id and select_interaction.guild:
                role = select_interaction.guild.get_role(role_id)
                membro = select_interaction.user
                if role and isinstance(membro, discord.Member) and role not in membro.roles:
                    try:
                        await membro.add_roles(role, reason="Compra na loja")
                        aviso_cargo = f"\n🎁 Você recebeu o cargo {role.mention}!"
                    except discord.HTTPException as e:
                        logger.warning(
                            "Cog: Shop | add_roles | Role: %s | User: %s | %s",
                            role.id, membro.id, e,
                        )
                        aviso_cargo = (
                            "\n⚠️ Não consegui entregar o cargo deste item (meu cargo precisa "
                            "estar acima dele). Avise a staff do servidor."
                        )

            new_balance = int(res.get("new_balance", 0))
            c = comp.container(accent=embeds.SUCCESS)
            c.add_item(comp.text("## ✅ Compra Realizada!"))
            c.add_item(comp.section(
                f"Você comprou **{item.get('name') or 'Item'}**!{aviso_cargo}\n\n"
                f"*Saldo atual:* **{new_balance:,}** {sym}",
                accessory=comp.thumb(select_interaction.user.display_avatar.url),
            ))
            view_sucesso = ui.LayoutView(timeout=None)
            view_sucesso.add_item(c)
            await select_interaction.followup.send(view=view_sucesso, ephemeral=True)

        select.callback = _buy_callback

        c = comp.container(accent=embeds.PRIMARY)
        c.add_item(comp.section(
            f"## 🛒 Loja do Servidor\n"
            f"Seu saldo atual é **{balance:,}** {sym}.\n"
            f"Escolha um item no menu abaixo para comprar.",
            accessory=comp.thumb(
                interaction.guild.icon.url if interaction.guild.icon
                else interaction.user.display_avatar.url
            ),
        ))
        c.add_item(comp.separator())
        c.add_item(comp.text("-# Os itens comprados vão para o seu inventário. Alguns entregam cargos automaticamente."))

        view = ui.LayoutView(timeout=180)
        view.add_item(c)
        view.add_item(ui.ActionRow(select))
        # Se algum ícone passar na validação e o Discord recusar (ex.: emoji
        # personalizado de outro servidor), troca só o ícone apontado no erro.
        for _ in options:
            try:
                return await interaction.followup.send(view=view)
            except discord.HTTPException as e:
                recusado = re.search(r"options\.(\d+)\.emoji", str(e))
                if e.code != 50035 or not recusado or int(recusado[1]) >= len(options):
                    raise
                opcao = options[int(recusado[1])]
                logger.warning(
                    "Cog: Shop | /loja | ícone recusado | Guild: %s | Item: %s",
                    interaction.guild_id, opcao.value,
                )
                opcao.emoji = "📦"
        await interaction.followup.send(view=view)

    @app_commands.command(name="inventario", description="Veja os itens que você comprou.")
    @app_commands.guild_only()
    async def inventario(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        try:
            inv = await self.service.get_inventory(interaction.user.id, interaction.guild_id)
        except Exception as e:
            logger.exception(
                "Cog: Shop | /inventario | User: %s | %s",
                interaction.user.id, e,
            )
            return await interaction.followup.send(
                embed=embeds.error("Erro ao carregar inventário."), ephemeral=True,
            )

        if not inv:
            return await interaction.followup.send(
                embed=embeds.info("Seu inventário está vazio."), ephemeral=True,
            )

        c = comp.container(accent=embeds.PRIMARY)
        c.add_item(comp.text("## 🎒 Seu Inventário"))

        if len(inv) > 10:
            c.add_item(comp.text(f"-# Mostrando os 10 itens mais recentes de {len(inv)}."))

        for entry in inv[:10]:
            item = entry.get("shop_items") or {}
            try:
                dt = datetime.fromisoformat(entry["bought_at"].replace("Z", "+00:00"))
                date_txt = f"<t:{int(dt.timestamp())}:d>"
            except Exception:
                date_txt = "Data desconhecida"

            c.add_item(comp.text(
                f"**{item.get('icon', '📦')} {item.get('name', 'Item')}**\n> Comprado em {date_txt}"
            ))

        view = ui.LayoutView(timeout=None)
        view.add_item(c)
        await interaction.followup.send(view=view, ephemeral=True)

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