# cogs/shop.py
"""Loja da economia: cargos (permanentes ou temporários), limites, promoções e avisos."""
import logging
import re

import discord
from discord import app_commands, ui
from discord.ext import commands, tasks

from shared.shop_service import (
    ShopService, fmt_duracao, ler_data, preco_atual, promocao_ativa,
)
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

        if not items:
            return await interaction.followup.send(
                embed=embeds.info("A loja está vazia no momento.", title="🛒 Loja Vazia"),
                ephemeral=True,
            )

        balance = await self.econ.get_balance(interaction.user.id, interaction.guild_id)
        cfg = await self.econ.get_config(interaction.guild_id)
        sym = cfg.get("currency_symbol", "💰")

        items.sort(key=preco_atual)
        items_by_id = {str(i["id"]): i for i in items}
        options = []
        promocoes = 0
        for item in items[:25]:
            preco = preco_atual(item)
            em_promo = promocao_ativa(item)
            promocoes += em_promo
            label = f"{item.get('name') or 'Item'} — {preco:,} {sym}"
            if em_promo:
                label += f" (era {_int(item.get('price'), 0):,})"
            detalhes = _detalhes_item(item) or ["Ilimitado"]
            descricao = str(item.get("description") or "").strip()[:50]
            texto = " · ".join(([descricao] if descricao else []) + detalhes)
            options.append(discord.SelectOption(
                label=label[:100],
                value=str(item["id"]),
                description=texto[:100],
                emoji=_safe_emoji(item.get("icon")) or "<:y_caixa:1585488828825731133>",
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
            await self._comprar(select_interaction, item, sym)

        select.callback = _buy_callback

        cabecalho = (
            f"## 🛒 Loja do Servidor\n"
            f"Seu saldo atual é **{balance:,}** {sym}.\n"
            f"Escolha um item no menu abaixo para comprar."
        )
        if promocoes:
            cabecalho += f"\n🏷️ **{promocoes}** item(ns) em promoção agora."

        c = comp.container(accent=embeds.PRIMARY)
        c.add_item(comp.section(
            cabecalho,
            accessory=comp.thumb(
                interaction.guild.icon.url if interaction.guild.icon
                else interaction.user.display_avatar.url
            ),
        ))
        c.add_item(comp.separator())
        c.add_item(comp.text(
            "-# Os itens comprados vão para o seu inventário (/inventario). "
            "Cargos temporários saem sozinhos quando o tempo acaba."
        ))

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
                opcao.emoji = "<:y_caixa:1585488828825731133>"
        await interaction.followup.send(view=view)

    async def _comprar(self, inter: discord.Interaction, item: dict, sym: str):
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
            elif err == "limit_reached":
                msg = f"Você já comprou este item o máximo de vezes permitido ({res.get('limit')})."
            elif err == "insufficient_balance" and res.get("price") is not None:
                msg = f"Você não tem moedas suficientes. O item custa **{int(res['price']):,}** {sym}."
            else:
                msg = ERROS_COMPRA.get(err, "Ocorreu um erro.")
            return await inter.followup.send(embed=embeds.error(f"<:y_ban_x:1585486248389247067> {msg}"), ephemeral=True)

        expira = res.get("expires_at")
        aviso_cargo = ""
        falhou_cargo = False
        role_id = _int(item.get("role_id"), 0)
        if role_id and inter.guild:
            role = inter.guild.get_role(role_id)
            membro = inter.user
            if role is None:
                falhou_cargo = True
                aviso_cargo = "\n<:y_aviso:1585488768666705960> O cargo deste item não existe mais. Avise a staff do servidor."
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
                            "\n<:y_aviso:1585488768666705960> Não consegui entregar o cargo deste item (meu cargo precisa "
                            "estar acima dele). Avise a staff do servidor."
                        )

        # Cargo não entregue (apagado ou acima do bot): devolve as moedas
        if falhou_cargo:
            saldo = await self.service.undo_purchase(inter.user.id, inter.guild_id, int(item["id"]))
            if saldo is not None:
                return await inter.followup.send(embed=embeds.error(
                    "<:y_ban_x:1585486248389247067> Não consegui entregar o cargo, então a compra foi cancelada e as moedas "
                    f"voltaram. Saldo: **{saldo:,}** {sym}. Avise a staff do servidor."
                ), ephemeral=True)

        await self._avisar_staff(inter, item, res, sym)

        new_balance = int(res.get("new_balance", 0))
        preco = int(res.get("price") or 0)
        c = comp.container(accent=embeds.SUCCESS)
        c.add_item(comp.text("## <:y_acesso_total:1585486243397902376> Compra Realizada!"))
        c.add_item(comp.section(
            f"Você comprou **{item.get('name') or 'Item'}** por **{preco:,}** {sym}.{aviso_cargo}\n\n"
            f"*Saldo atual:* **{new_balance:,}** {sym}",
            accessory=comp.thumb(inter.user.display_avatar.url),
        ))
        view_sucesso = ui.LayoutView(timeout=None)
        view_sucesso.add_item(c)
        await inter.followup.send(view=view_sucesso, ephemeral=True)

    async def _avisar_staff(self, inter: discord.Interaction, item: dict, res: dict, sym: str):
        canal_id = _int(res.get("notify_channel_id") or item.get("notify_channel_id"), 0)
        if not canal_id or not inter.guild:
            return
        canal = inter.guild.get_channel(canal_id)
        if not isinstance(canal, discord.abc.Messageable):
            return
        try:
            await canal.send(
                f"🛒 {inter.user.mention} comprou **{item.get('icon') or '<:y_caixa:1585488828825731133>'} {item.get('name') or 'Item'}** "
                f"por **{int(res.get('price') or 0):,}** {sym}.",
                allowed_mentions=discord.AllowedMentions.none(),
            )
        except discord.HTTPException as e:
            logger.warning(
                "Cog: Shop | aviso de compra | Guild: %s | Canal: %s | %s",
                inter.guild_id, canal_id, e,
            )

    @app_commands.command(name="inventario", description="[Todos] Veja os itens que você comprou.")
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

        agora = discord.utils.utcnow()
        for entry in inv[:10]:
            item = entry.get("shop_items") or {}
            comprado = _ts(entry.get("bought_at"), "d") or "data desconhecida"
            nome = item.get("name") or entry.get("item_name") or "Item"
            linha = f"**{item.get('icon') or '<:y_caixa:1585488828825731133>'} {nome}**\n> Comprado em {comprado}"
            expira = ler_data(entry.get("expires_at"))
            if expira:
                if entry.get("role_removed_at") or expira <= agora:
                    linha += " · expirou"
                else:
                    linha += f" · expira {_ts(entry['expires_at'])}"
            c.add_item(comp.text(linha))

        view = ui.LayoutView(timeout=None)
        view.add_item(c)
        await interaction.followup.send(view=view, ephemeral=True)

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
