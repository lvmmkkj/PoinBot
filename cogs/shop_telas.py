"""Telas da loja: vitrine com páginas e categorias, e inventário com usar, vender e presentear."""
from __future__ import annotations

import logging
import re

import discord
from discord import ui

from shared.economy_service import taxa_pagamento
from shared.protecoes import permissoes_graves
from shared.shop_service import ler_data, preco_atual, promocao_ativa
from utils import components as comp
from utils import embeds

logger = logging.getLogger(__name__)

POR_PAGINA = 25  # limite do menu do Discord
CAIXA = "<:y_caixa:1585488828825731133>"


def pagina_de(itens: list, pagina: int, categoria: str | None = None) -> tuple[list, int, int]:
    """(itens da página, página ajustada, total de páginas)."""
    if categoria:
        itens = [i for i in itens if i.get("category") == categoria]
    total = max(1, -(-len(itens) // POR_PAGINA))
    pagina = max(0, min(pagina, total - 1))
    return itens[pagina * POR_PAGINA:(pagina + 1) * POR_PAGINA], pagina, total


def da_para_mexer(entrada: dict) -> bool:
    """Item guardado que ainda pode ser usado, vendido ou presenteado (cargo da compra não entra)."""
    return bool(entrada.get("shop_items")) and not entrada.get("used_at") and not entrada.get("role_id")


class VitrineLoja:
    def __init__(self, cog, inter: discord.Interaction, itens: list, saldo: int, sym: str):
        self.cog, self.inter, self.itens, self.saldo, self.sym = cog, inter, itens, saldo, sym
        self.pagina, self.categoria = 0, None
        self.sem_icone: set[str] = set()

    async def enviar(self):
        # Ícone que o Discord recusar (emoji de outro servidor) é trocado, um por vez
        for _ in range(POR_PAGINA):
            view, ids = self.montar()
            try:
                return await self.inter.followup.send(view=view)
            except discord.HTTPException as e:
                if not self._trocar_icone(e, ids):
                    raise

    def _trocar_icone(self, erro: discord.HTTPException, ids: list[str]) -> bool:
        recusado = re.search(r"options\.(\d+)\.emoji", str(erro))
        if erro.code != 50035 or not recusado or int(recusado[1]) >= len(ids):
            return False
        logger.warning("[loja] ícone recusado guild=%s item=%s", self.inter.guild_id, ids[int(recusado[1])])
        self.sem_icone.add(ids[int(recusado[1])])
        return True

    def montar(self) -> tuple[ui.LayoutView, list[str]]:
        from cogs.shop import _detalhes_item, _int, _safe_emoji

        visiveis, self.pagina, total = pagina_de(self.itens, self.pagina, self.categoria)
        opcoes = []
        for item in visiveis:
            preco = preco_atual(item)
            nome = f"{item.get('name') or 'Item'} — {preco:,} {self.sym}"
            if promocao_ativa(item):
                nome += f" (era {_int(item.get('price'), 0):,})"
            descricao = str(item.get("description") or "").strip()[:50]
            texto = " · ".join(([descricao] if descricao else []) + (_detalhes_item(item) or ["Ilimitado"]))
            iid = str(item["id"])
            icone = None if iid in self.sem_icone else _safe_emoji(item.get("icon"))
            opcoes.append(discord.SelectOption(label=nome[:100], value=iid, description=texto[:100],
                                               emoji=icone or CAIXA))

        promocoes = sum(promocao_ativa(i) for i in self.itens)
        cabecalho = (f"## 🛒 Loja do Servidor\nSeu saldo atual é **{self.saldo:,}** {self.sym}.\n"
                     "Escolha um item no menu abaixo para comprar.")
        if promocoes:
            cabecalho += f"\n🏷️ **{promocoes}** item(ns) em promoção agora."
        if total > 1:
            cabecalho += f"\n-# Página {self.pagina + 1} de {total}"

        c = comp.container(accent=embeds.PRIMARY)
        guild = self.inter.guild
        if not self.pagina:
            c.add_item(comp.gallery(embeds.banner("loja")))
        c.add_item(comp.section(cabecalho, accessory=comp.thumb(
            guild.icon.url if guild.icon else self.inter.user.display_avatar.url)))
        c.add_item(comp.separator())
        c.add_item(comp.text("-# Use, venda ou presenteie o que comprar em /inventario."))
        view = ui.LayoutView(timeout=180)
        view.add_item(c)

        categorias = sorted({i["category"] for i in self.itens if i.get("category")})
        if categorias:
            filtro = ui.Select(placeholder="Filtrar por categoria...", options=[
                discord.SelectOption(label="Todas as categorias", value="*", default=not self.categoria),
                *(discord.SelectOption(label=n[:100], value=n[:100], default=n == self.categoria)
                  for n in categorias[:24]),
            ])

            async def _filtrar(i: discord.Interaction):
                self.categoria = None if filtro.values[0] == "*" else filtro.values[0]
                self.pagina = 0
                await self._redesenhar(i)

            filtro.callback = _filtrar
            view.add_item(ui.ActionRow(filtro))

        menu = ui.Select(placeholder="Selecione um item para comprar...", options=opcoes)

        async def _comprar(i: discord.Interaction):
            item = next((x for x in self.itens if str(x["id"]) == menu.values[0]), None)
            if not item:
                return await i.response.send_message(embed=embeds.error("Item não encontrado."), ephemeral=True)
            # Compra + entrega de cargo podem passar de 3s: confirma a interação antes
            await i.response.defer(ephemeral=True, thinking=True)
            await self.cog._comprar(i, item, self.sym)

        menu.callback = _comprar
        view.add_item(ui.ActionRow(menu))

        if total > 1:
            botoes = []
            for rotulo, passo in (("◀ Anterior", -1), ("Próxima ▶", 1)):
                botao = ui.Button(label=rotulo, disabled=not 0 <= self.pagina + passo < total)

                async def _virar(i: discord.Interaction, passo=passo):
                    self.pagina += passo
                    await self._redesenhar(i)

                botao.callback = _virar
                botoes.append(botao)
            view.add_item(ui.ActionRow(*botoes))
        return view, [o.value for o in opcoes]

    async def _redesenhar(self, i: discord.Interaction):
        for _ in range(POR_PAGINA):
            view, ids = self.montar()
            try:
                return await i.response.edit_message(view=view)
            except discord.HTTPException as e:
                if not self._trocar_icone(e, ids):
                    raise


def _tela(texto: str, *linhas: ui.ActionRow) -> ui.LayoutView:
    c = comp.container(accent=embeds.PRIMARY)
    c.add_item(comp.text(texto))
    view = ui.LayoutView(timeout=180)
    view.add_item(c)
    for linha in linhas:
        view.add_item(linha)
    return view


async def abrir_inventario(cog, inter: discord.Interaction):
    from cogs.shop import _safe_emoji, _ts

    inv = await cog.service.get_inventory(inter.user.id, inter.guild_id)
    agora = discord.utils.utcnow()
    grupos: dict[int, list[dict]] = {}
    linhas = []
    for e in inv:
        item = e.get("shop_items") or {}
        if da_para_mexer(e):
            grupos.setdefault(e["item_id"], []).append(e)
            continue
        if e.get("used_at") and not e.get("role_id"):
            continue  # consumido ou vendido
        linha = f"**{item.get('icon') or CAIXA} {item.get('name') or e.get('item_name') or 'Item'}**"
        expira = ler_data(e.get("expires_at"))
        if expira:
            vencido = e.get("role_removed_at") or expira <= agora
            linha += " · expirou" if vencido else f" · expira {_ts(e['expires_at'])}"
        linhas.append(linha)

    guardados = [
        f"**{g[0]['shop_items'].get('icon') or CAIXA} {g[0]['shop_items'].get('name') or 'Item'}** ×{len(g)}"
        for g in grupos.values()
    ]
    if not guardados and not linhas:
        return await inter.followup.send(embed=embeds.info("Seu inventário está vazio."), ephemeral=True)

    texto = "## 🎒 Seu Inventário\n" + "\n".join((guardados + linhas)[:30])
    componentes = []
    if grupos:
        menu = ui.Select(placeholder="Usar, vender ou presentear...", options=[
            discord.SelectOption(
                label=f"{g[0]['shop_items'].get('name') or 'Item'} ×{len(g)}"[:100], value=str(item_id),
                emoji=_safe_emoji(g[0]["shop_items"].get("icon")) or CAIXA,
            ) for item_id, g in list(grupos.items())[:POR_PAGINA]
        ])

        async def _escolher(i: discord.Interaction):
            await _abrir_item(cog, i, grupos[int(menu.values[0])][0])

        menu.callback = _escolher
        componentes.append(ui.ActionRow(menu))
    try:
        await inter.followup.send(view=_tela(texto[:3900], *componentes), ephemeral=True)
    except discord.HTTPException as e:
        if e.code != 50035 or not componentes:
            raise
        for o in menu.options:  # algum emoji de outro servidor
            o.emoji = CAIXA
        await inter.followup.send(view=_tela(texto[:3900], *componentes), ephemeral=True)


async def _abrir_item(cog, inter: discord.Interaction, entrada: dict):
    item = entrada["shop_items"]
    nome = item.get("name") or "Item"
    gid, uid, inv_id = inter.guild_id, inter.user.id, entrada["id"]
    botoes = []

    if item.get("usable"):
        usar = ui.Button(label="Usar", style=discord.ButtonStyle.success)

        async def _usar(i: discord.Interaction):
            await i.response.defer(ephemeral=True, thinking=True)
            await i.followup.send(await usar_item(cog, i, entrada), ephemeral=True,
                                  allowed_mentions=discord.AllowedMentions.none())

        usar.callback = _usar
        botoes.append(usar)

    if item.get("sell_price") is not None:
        valor = min(int(item["sell_price"]), int(entrada.get("price_paid") or 0))
        vender = ui.Button(label=f"Vender por {valor:,}", style=discord.ButtonStyle.danger)

        async def _vender(i: discord.Interaction):
            await i.response.defer(ephemeral=True, thinking=True)
            res = await cog.service.sell_item(uid, gid, inv_id)
            msg = (f"Você vendeu **{nome}** por **{res['value']:,}**. Saldo: **{res['new_balance']:,}**."
                   if res.get("ok") else "Não deu para vender: o item não está mais disponível.")
            await i.followup.send(msg, ephemeral=True)

        vender.callback = _vender
        botoes.append(vender)

    membros = ui.UserSelect(placeholder="Presentear ou vender para alguém...")

    async def _escolheu(i: discord.Interaction):
        alvo = membros.values[0]
        if alvo.bot or alvo.id == uid or not isinstance(alvo, discord.Member):
            return await i.response.send_message("Escolha outro membro do servidor.", ephemeral=True)

        dar = ui.Button(label="Presentear", style=discord.ButtonStyle.success)
        vender_a = ui.Button(label="Vender")

        async def _dar(j: discord.Interaction):
            await j.response.defer(ephemeral=True, thinking=True)
            ok = await cog.service.gift_item(uid, alvo.id, gid, inv_id)
            await j.followup.send(
                f"🎁 Você deu **{nome}** para {alvo.mention}." if ok else "Não deu para presentear este item.",
                ephemeral=True, allowed_mentions=discord.AllowedMentions.none())

        async def _preco(j: discord.Interaction):
            await j.response.send_modal(ModalPreco(cog, entrada, alvo))

        dar.callback, vender_a.callback = _dar, _preco
        await i.response.send_message(
            view=_tela(f"**{nome}** para {alvo.mention}:", ui.ActionRow(dar, vender_a)),
            ephemeral=True, allowed_mentions=discord.AllowedMentions.none())

    membros.callback = _escolheu
    linhas = ([ui.ActionRow(*botoes)] if botoes else []) + [ui.ActionRow(membros)]
    descricao = item.get("description") or ""
    await inter.response.send_message(view=_tela(f"### {nome}\n{descricao}", *linhas), ephemeral=True)


class ModalPreco(ui.Modal, title="Vender para um membro"):
    valor = ui.TextInput(label="Preço em moedas", max_length=10)

    def __init__(self, cog, entrada: dict, comprador: discord.Member):
        super().__init__()
        self.cog, self.entrada, self.comprador = cog, entrada, comprador

    async def on_submit(self, inter: discord.Interaction):
        texto = self.valor.value.strip().replace(".", "")
        if not texto.isdecimal() or not 1 <= int(texto) <= 1_000_000_000:
            return await inter.response.send_message("Preço inválido.", ephemeral=True)
        oferta = Oferta(self.cog, self.entrada, inter.user, self.comprador, int(texto))
        try:
            oferta.mensagem = await inter.channel.send(
                view=oferta, allowed_mentions=discord.AllowedMentions(users=[self.comprador]))
        except discord.HTTPException:
            return await inter.response.send_message("Não consigo mandar a oferta neste canal.", ephemeral=True)
        await inter.response.send_message("Oferta enviada. Vale por 5 minutos.", ephemeral=True)


class Oferta(ui.LayoutView):
    """Proposta pública de venda: só quem foi chamado aceita."""

    def __init__(self, cog, entrada: dict, vendedor, comprador, preco: int):
        super().__init__(timeout=300)
        self.cog, self.entrada, self.vendedor, self.comprador, self.preco = cog, entrada, vendedor, comprador, preco
        self.mensagem, self.fechada = None, False
        self.nome = entrada["shop_items"].get("name") or "Item"
        aceitar = ui.Button(label="Aceitar", style=discord.ButtonStyle.success)
        recusar = ui.Button(label="Recusar", style=discord.ButtonStyle.secondary)
        aceitar.callback, recusar.callback = self.aceitar, self.recusar
        self._montar(f"{comprador.mention}, {vendedor.mention} quer te vender **{self.nome}** por **{preco:,}** moedas.",
                     ui.ActionRow(aceitar, recusar))

    def _montar(self, texto: str, linha: ui.ActionRow | None = None):
        self.clear_items()
        c = comp.container(accent=embeds.PRIMARY)
        c.add_item(comp.text(texto))
        self.add_item(c)
        if linha:
            self.add_item(linha)

    async def interaction_check(self, inter: discord.Interaction) -> bool:
        if inter.user.id == self.comprador.id and not self.fechada:
            return True
        await inter.response.send_message("Essa oferta não é para você.", ephemeral=True)
        return False

    async def aceitar(self, inter: discord.Interaction):
        self.fechada = True  # trava o clique duplo; o banco também confere
        await inter.response.defer()  # o banco pode passar dos 3s do Discord
        cfg = await self.cog.econ.get_config(inter.guild_id)
        pct = taxa_pagamento(cfg)
        taxa = max(1, int(self.preco * pct / 100)) if pct else 0
        res = await self.cog.service.trade_item(
            self.vendedor.id, self.comprador.id, inter.guild_id, self.entrada["id"], self.preco, self.preco - taxa)
        if res.get("error") == "insufficient_balance":
            self.fechada = False
            return await inter.followup.send("Você não tem moedas suficientes.", ephemeral=True)
        texto = (f"✅ {self.comprador.mention} comprou **{self.nome}** de {self.vendedor.mention} "
                 f"por **{self.preco:,}** moedas." + (f" Taxa: {taxa:,}." if taxa else "")
                 if res.get("ok") else "Essa oferta não vale mais: o item não está disponível.")
        await self._encerrar(inter, texto)

    async def recusar(self, inter: discord.Interaction):
        await self._encerrar(inter, f"❌ {self.comprador.mention} recusou **{self.nome}**.")

    async def _encerrar(self, inter: discord.Interaction, texto: str):
        self.fechada = True
        self._montar(texto)
        self.stop()
        editar = inter.edit_original_response if inter.response.is_done() else inter.response.edit_message
        await editar(view=self, allowed_mentions=discord.AllowedMentions.none())

    async def on_timeout(self):
        if self.mensagem and not self.fechada:
            self._montar(f"A oferta de **{self.nome}** expirou.")
            try:
                await self.mensagem.edit(view=self)
            except discord.HTTPException:
                pass


async def usar_item(cog, inter: discord.Interaction, entrada: dict) -> str:
    item = entrada["shop_items"]
    nome = item.get("name") or "Item"
    role = None
    # Confere o cargo ANTES de gastar o item
    if item.get("use_role_id"):
        role = inter.guild.get_role(int(item["use_role_id"]))
        me = inter.guild.me
        if not role or not me.guild_permissions.manage_roles or role >= me.top_role or role.managed:
            return "Não consigo entregar o cargo deste item. Avise a staff. O item continua com você."

    res = await cog.service.use_item(inter.user.id, inter.guild_id, entrada["id"])
    if not res.get("ok"):
        return "Não deu para usar: o item não está mais disponível."

    partes = [f"Você usou **{nome}**."]
    if res.get("message"):
        partes.append(res["message"])
    if res.get("coins"):
        partes.append(f"Você ganhou **{res['coins']:,}** moedas!")
    if res.get("xp"):
        try:
            ganho = await cog.db.increment_xp(str(inter.guild_id), str(inter.user.id),
                                              exp=res["xp"], weekly_exp=res["xp"])
            partes.append(f"Você ganhou **{res['xp']:,}** de XP!")
            if ganho["leveled_up"]:
                cog.bot.dispatch("poin_level_up", inter.guild, inter.user, inter.channel, ganho["level"],
                                 await cog.db.get_guild_settings(str(inter.guild_id)))
        except Exception as e:
            logger.exception("[loja] xp de uso item=%s user=%s: %s", item.get("id"), inter.user.id, e)
            partes.append("Não consegui creditar o XP. Avise a staff.")
    if role and permissoes_graves(role):
        partes.append("Este cargo tem permissão de administração, então não entrego. Avise a staff.")
    elif role:
        try:
            if role in inter.user.roles and res.get("expires_at") and not res.get("renewed"):
                # já tinha o cargo por fora: o vencimento não deve tirá-lo
                await cog.service.mark_role_removed(entrada["id"])
            else:
                await inter.user.add_roles(role, reason="Item usado na loja")
                partes.append(f"Você recebeu o cargo {role.mention}!")
        except discord.HTTPException as e:
            logger.warning("[loja] cargo de uso role=%s user=%s: %s", role.id, inter.user.id, e)
            partes.append("Não consegui entregar o cargo. Avise a staff.")
    await cog._avisar_staff(inter, item, {}, "", acao="usou")
    return "\n".join(partes)
