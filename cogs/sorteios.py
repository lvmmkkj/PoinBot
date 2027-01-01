"""Sorteios com botão, prazo, regras para entrar e chance extra por cargo."""
import asyncio
import logging
import random
import re
from datetime import datetime, timedelta, timezone

import discord
from discord import app_commands
from discord.ext import commands, tasks

from shared import mensagens as msgs
from shared.supabase_client import buscar_tudo
from utils import embeds
from utils.checks import is_admin_or_poinmod
from utils.imagem_url import checar_imagem_url

logger = logging.getLogger(__name__)

_DURACAO = re.compile(r"(\d{1,5})\s*(m|h|d)", re.I)
_MINUTOS = {"m": 1, "h": 60, "d": 1440}
_sorteador = random.SystemRandom()
DURACAO_INVALIDA = "Duração inválida. Use, por exemplo, `30m`, `2h` ou `1d 12h` (até 60 dias)."
MAX_ABERTOS = 20


def ler_duracao(texto: str) -> timedelta | None:
    """'30m', '2h', '1d 12h'. Entre 1 minuto e 60 dias."""
    if _DURACAO.sub("", texto).strip():
        return None
    minutos = sum(int(n) * _MINUTOS[u.lower()] for n, u in _DURACAO.findall(texto))
    return timedelta(minutes=minutos) if 1 <= minutos <= 60 * 1440 else None


def _opcoes(s: dict) -> dict:
    return s.get("options") or {}


def _cargos(ids: list[str]) -> str:
    return " ".join(f"<@&{i}>" for i in ids)


def sortear(pesos: dict[str, int], quantos: int, fora: set[str] = frozenset()) -> list[str]:
    """Sorteio sem repetição. Peso 3 = três vezes mais chance que peso 1."""
    chaves = {p: _sorteador.random() ** (1 / peso) for p, peso in pesos.items() if p not in fora}
    return sorted(chaves, key=chaves.get, reverse=True)[:quantos]


def impedimento(s: dict, membro: discord.Member, dados: dict) -> str | None:
    """Motivo para a pessoa não poder entrar, ou None."""
    o = _opcoes(s)
    if o.get("cargos") and not _tem_cargo(membro, o["cargos"]):
        return f"Este sorteio é só para quem tem {_cargos(o['cargos'])}."
    nivel = int(dados.get("level") or 0)
    if nivel < s["min_level"] and not dados.get("prestige"):
        return f"Você precisa do nível **{s['min_level']}** e está no **{nivel}**."
    semana = int(dados.get("weekly_exp") or 0)
    if semana < o.get("xp_semana", 0):
        return f"Você precisa de **{o['xp_semana']}** de XP nesta semana e tem **{semana}**."
    if o.get("dias"):
        dias = (datetime.now(timezone.utc) - membro.joined_at).days if membro.joined_at else 0
        if dias < o["dias"]:
            return f"Você precisa estar no servidor há **{o['dias']}** dia(s) e está há **{dias}**."
    return None


def _tem_cargo(membro: discord.Member, ids: list[str]) -> bool:
    return any(str(r.id) in ids for r in membro.roles)


def cabecalho(s: dict) -> str:
    return "🎊 **SORTEIO FINALIZADO** 🎊" if s.get("ended") else "🎊 **SORTEIO** 🎊"


def montar_embed(s: dict, ganhadores: list[str] | None = None, total: int = 0) -> discord.Embed:
    o = _opcoes(s)
    quando = datetime.fromisoformat(s["ends_at"])
    fim = int(quando.timestamp())
    linhas = []
    if o.get("descricao"):
        linhas += [o["descricao"], ""]
    if ganhadores is None:
        linhas.append(f"Vencedores: **{s['winners']}**")
        linhas.append(f"Organizado por: <@{s['host_id']}>")
        linhas.append(f"Termina <t:{fim}:R> (<t:{fim}:f>)")
        regras = []
        if o.get("cargos"):
            regras.append(f"ter {_cargos(o['cargos'])}")
        if s["min_level"]:
            regras.append(f"nível **{s['min_level']}**")
        if o.get("xp_semana"):
            regras.append(f"**{o['xp_semana']}** de XP na semana")
        if o.get("dias"):
            regras.append(f"**{o['dias']}** dia(s) no servidor")
        if regras:
            linhas.append(f"<:y_cadeado:1585488777357295759> Para entrar: {' · '.join(regras)}")
        if o.get("bonus_cargos"):
            linhas.append(f"🍀 {_cargos(o['bonus_cargos'])} com **{o.get('chances', 2)}x** mais chance")
    else:
        rotulo = "Vencedor" if len(ganhadores) == 1 else "Vencedores"
        linhas.append(f"{rotulo}: {' '.join(f'<@{g}>' for g in ganhadores) or 'ninguém pôde ganhar'}")
        linhas.append(f"Organizado por: <@{s['host_id']}>")
        linhas.append(f"Participantes: **{total}**")
    embed = discord.Embed(
        title=str(s["prize"])[:256], description="\n".join(linhas),
        color=embeds.PRIMARY if ganhadores is None else embeds.ERROR, timestamp=quando,
    )
    embed.set_footer(text="Termina em" if ganhadores is None else "Terminado em")
    if o.get("imagem"):
        embed.set_image(url=o["imagem"])
    return embed


def _view_publica(sorteio_id: int, total: int = 0, encerrado: bool = False) -> discord.ui.View:
    view = discord.ui.View(timeout=None)
    botao = BotaoSorteio(sorteio_id, total)
    botao.item.disabled = encerrado
    view.add_item(botao)
    view.add_item(BotaoParticipantes(sorteio_id))
    return view


async def _lista_participantes(cog: "Sorteios", s: dict, interaction: discord.Interaction) -> None:
    pesos = await cog._participantes(s, interaction.guild)
    nomes = [f"<@{p}>" + (f" ({peso}x)" if peso > 1 else "") for p, peso in list(pesos.items())[:60]]
    texto = " · ".join(nomes) or "Ninguém ainda."
    if len(pesos) > 60:
        texto += f"\n…e mais {len(pesos) - 60}."
    await interaction.followup.send(
        embed=embeds.info(texto, title=f"<:y_usuario:1585488784206594089> {len(pesos)} concorrendo"), ephemeral=True,
    )


class BotaoParticipantes(discord.ui.DynamicItem[discord.ui.Button], template=r"sorteio-lista:(?P<id>\d+)"):
    def __init__(self, sorteio_id: int) -> None:
        super().__init__(discord.ui.Button(
            label="Participantes", emoji="👥", style=discord.ButtonStyle.secondary,
            custom_id=f"sorteio-lista:{sorteio_id}",
        ))
        self.sorteio_id = sorteio_id

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(int(match["id"]))

    async def callback(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer(ephemeral=True, thinking=True)
        cog = interaction.client.get_cog("Sorteios")
        try:
            s = await cog._buscar(self.sorteio_id, str(interaction.guild_id))
            if not s:
                return await _avisar(interaction, embeds.warn("Não achei esse sorteio."))
            await _lista_participantes(cog, s, interaction)
        except Exception as e:
            logger.exception("[sorteios] lista %s: %s", self.sorteio_id, e)
            await _avisar(interaction, embeds.error("Não foi possível listar agora. Tente novamente."))


class _ComErro:
    """Views e modais respondem com um aviso em vez de "a interação falhou"."""

    async def on_error(self, interaction: discord.Interaction, error: Exception, item=None) -> None:
        logger.error("[sorteios] user=%s", interaction.user.id, exc_info=error)
        await _avisar(interaction, embeds.error("Não foi possível concluir agora. Tente novamente em instantes."))


async def _avisar(interaction: discord.Interaction, embed: discord.Embed) -> None:
    try:
        envio = interaction.followup.send if interaction.response.is_done() else interaction.response.send_message
        await envio(embed=embed, ephemeral=True)
    except discord.HTTPException:
        pass


class BotaoSorteio(discord.ui.DynamicItem[discord.ui.Button], template=r"sorteio:(?P<id>\d+)"):
    """Continua funcionando depois de reiniciar o bot."""

    def __init__(self, sorteio_id: int, total: int = 0) -> None:
        super().__init__(discord.ui.Button(
            label=f"Participar ({total})" if total else "Participar", emoji="🎊",
            style=discord.ButtonStyle.primary, custom_id=f"sorteio:{sorteio_id}",
        ))
        self.sorteio_id = sorteio_id

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(int(match["id"]))

    async def callback(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer()
        cog = interaction.client.get_cog("Sorteios")
        try:
            embed, entrou, dentro = await cog.participar(self.sorteio_id, interaction.user)
        except Exception as e:
            logger.exception("[sorteios] participar %s: %s", self.sorteio_id, e)
            return await _avisar(interaction, embeds.error("Não foi possível concluir agora. Tente novamente em instantes."))
        extra = {"view": Sair(cog, self.sorteio_id)} if dentro else {}
        await interaction.followup.send(embed=embed, ephemeral=True, **extra)
        if entrou:
            try:
                await interaction.edit_original_response(view=_view_publica(self.sorteio_id, await cog.total(self.sorteio_id)))
            except Exception as e:
                logger.warning("[sorteios] contador %s: %s", self.sorteio_id, e)


class Sair(_ComErro, discord.ui.View):
    """Sair pede um segundo clique: assim ninguém sai sem querer."""

    def __init__(self, cog: "Sorteios", sorteio_id: int) -> None:
        super().__init__(timeout=300)
        self.cog, self.sorteio_id = cog, sorteio_id

    @discord.ui.button(label="Sair do sorteio", style=discord.ButtonStyle.secondary)
    async def sair(self, interaction: discord.Interaction, _: discord.ui.Button) -> None:
        await interaction.response.defer()
        saiu = await self.cog.sair(self.sorteio_id, interaction.user)
        await interaction.edit_original_response(
            embed=embeds.info("Você saiu do sorteio.") if saiu else embeds.warn("Este sorteio já terminou."), view=None,
        )


def _inteiro(campo: discord.ui.TextInput, minimo: int, maximo: int) -> int:
    texto = campo.value.strip() or str(minimo)
    if not texto.isdecimal() or not minimo <= int(texto) <= maximo:
        raise ValueError(f"**{campo.label}**: use um número de {minimo} a {maximo}.")
    return int(texto)


class ModalRegras(_ComErro, discord.ui.Modal, title="Regras do sorteio"):
    def __init__(self, rascunho: "Rascunho") -> None:
        super().__init__()
        self.rascunho = rascunho
        o = rascunho.s["options"]
        self.nivel = discord.ui.TextInput(label="Nível mínimo", default=str(rascunho.s["min_level"]), required=False, max_length=4)
        self.semana = discord.ui.TextInput(label="XP mínimo nesta semana", default=str(o.get("xp_semana", 0)), required=False, max_length=6)
        self.dias = discord.ui.TextInput(label="Dias no servidor", default=str(o.get("dias", 0)), required=False, max_length=4)
        self.chances = discord.ui.TextInput(label="Chances dos cargos com bônus", default=str(o.get("chances", 2)), required=False, max_length=2)
        for campo in (self.nivel, self.semana, self.dias, self.chances):
            self.add_item(campo)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        try:
            nivel, semana = _inteiro(self.nivel, 0, 4000), _inteiro(self.semana, 0, 100_000)
            dias, chances = _inteiro(self.dias, 0, 3650), _inteiro(self.chances, 2, 10)
        except ValueError as e:
            return await _avisar(interaction, embeds.error(str(e)))
        self.rascunho.s["min_level"] = nivel
        self.rascunho.s["options"].update(xp_semana=semana, dias=dias, chances=chances)
        await self.rascunho.atualizar(interaction)


class ModalTextos(_ComErro, discord.ui.Modal, title="Textos e prazo"):
    def __init__(self, rascunho: "Rascunho") -> None:
        super().__init__()
        self.rascunho = rascunho
        o = rascunho.s["options"]
        self.premio = discord.ui.TextInput(label="Prêmio", default=rascunho.s["prize"], max_length=200)
        self.duracao = discord.ui.TextInput(label="Duração", default=rascunho.duracao, placeholder="30m, 2h ou 1d 12h", max_length=30)
        self.descricao = discord.ui.TextInput(
            label="Descrição", style=discord.TextStyle.paragraph, default=o.get("descricao"), required=False, max_length=1000,
        )
        self.imagem = discord.ui.TextInput(label="Link da imagem", default=o.get("imagem"), placeholder="https://...", required=False, max_length=500)
        for campo in (self.premio, self.duracao, self.descricao, self.imagem):
            self.add_item(campo)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer()
        if ler_duracao(self.duracao.value) is None:
            return await _avisar(interaction, embeds.error(DURACAO_INVALIDA))
        imagem = self.imagem.value.strip()
        if imagem and (erro := await asyncio.to_thread(checar_imagem_url, imagem)):
            return await _avisar(interaction, embeds.error(erro))
        self.rascunho.duracao = self.duracao.value
        self.rascunho.s["prize"] = self.premio.value.strip() or self.rascunho.s["prize"]
        self.rascunho.s["options"].update(descricao=self.descricao.value.strip(), imagem=imagem)
        await self.rascunho.atualizar(interaction)


class ModalNovo(_ComErro, discord.ui.Modal, title="Novo sorteio"):
    premio = discord.ui.TextInput(label="Prêmio", placeholder="O que será sorteado", max_length=200)
    duracao = discord.ui.TextInput(label="Duração", placeholder="30m, 2h ou 1d 12h", max_length=30)
    ganhadores = discord.ui.TextInput(label="Quantos ganham (1 a 20)", default="1", max_length=2)
    descricao = discord.ui.TextInput(label="Descrição", style=discord.TextStyle.paragraph, required=False, max_length=1000)
    imagem = discord.ui.TextInput(label="Link da imagem", placeholder="https://...", required=False, max_length=500)

    def __init__(self, cog: "Sorteios") -> None:
        super().__init__()
        self.cog = cog

    async def on_submit(self, interaction: discord.Interaction) -> None:
        duracao, imagem = str(self.duracao).strip(), str(self.imagem).strip()
        if ler_duracao(duracao) is None:
            return await _avisar(interaction, embeds.error(DURACAO_INVALIDA))
        try:
            ganhadores = _inteiro(self.ganhadores, 1, 20)
        except ValueError:
            return await _avisar(interaction, embeds.error("Ganhadores precisa ser um número de 1 a 20."))
        if imagem and not imagem.startswith("https://"):
            return await _avisar(interaction, embeds.error("O link da imagem precisa começar com `https://`."))
        await interaction.response.defer(ephemeral=True)
        gid = str(interaction.guild_id)
        abertos = await self.cog.db._run(lambda: self.cog._t().select("id").eq("guild_id", gid).eq("ended", False).limit(MAX_ABERTOS).execute())
        if len(abertos.data or []) >= MAX_ABERTOS:
            return await interaction.followup.send(embed=embeds.warn(
                f"Já há {MAX_ABERTOS} sorteios abertos. Encerre algum em `/sorteio gerenciar`.",
            ), ephemeral=True)
        opcoes = {k: v for k, v in (("descricao", str(self.descricao).strip()), ("imagem", imagem)) if v}
        rascunho = Rascunho(self.cog, {
            "guild_id": gid, "host_id": str(interaction.user.id), "prize": str(self.premio).strip(),
            "winners": ganhadores, "min_level": 0, "options": opcoes,
        }, duracao, interaction.channel)
        await interaction.followup.send(embed=rascunho.embed(), view=rascunho, ephemeral=True)


class Rascunho(_ComErro, discord.ui.View):
    """Prévia do sorteio: tudo aqui já vem pronto, então dá para publicar direto."""

    def __init__(self, cog: "Sorteios", s: dict, duracao: str, canal) -> None:
        super().__init__(timeout=840)
        self.cog, self.s, self.duracao, self.canal = cog, s, duracao, canal
        self.publicando = False

    def embed(self) -> discord.Embed:
        self.s["ends_at"] = (datetime.now(timezone.utc) + ler_duracao(self.duracao)).isoformat()
        embed = montar_embed(self.s)
        embed.set_author(name="👀 Prévia do sorteio")
        embed.description += f"\n-# Vai para {self.canal.mention}. Os menus abaixo são extras: se quiser, só publique."
        return embed

    async def atualizar(self, interaction: discord.Interaction) -> None:
        if not interaction.response.is_done():
            await interaction.response.defer()
        await interaction.edit_original_response(embed=self.embed(), view=self)

    @discord.ui.select(cls=discord.ui.RoleSelect, placeholder="🔒 Só estes cargos participam", min_values=0, max_values=5, row=0)
    async def cargos(self, interaction: discord.Interaction, menu: discord.ui.RoleSelect) -> None:
        menu.default_values = menu.values
        self.s["options"]["cargos"] = [str(r.id) for r in menu.values]
        await self.atualizar(interaction)

    @discord.ui.select(cls=discord.ui.RoleSelect, placeholder="🍀 Cargos com mais chance", min_values=0, max_values=5, row=1)
    async def bonus(self, interaction: discord.Interaction, menu: discord.ui.RoleSelect) -> None:
        menu.default_values = menu.values
        self.s["options"]["bonus_cargos"] = [str(r.id) for r in menu.values]
        await self.atualizar(interaction)

    @discord.ui.select(
        cls=discord.ui.ChannelSelect, placeholder="📢 Publicar em outro canal", row=2,
        channel_types=[discord.ChannelType.text, discord.ChannelType.news],
    )
    async def escolher_canal(self, interaction: discord.Interaction, menu: discord.ui.ChannelSelect) -> None:
        canal = interaction.guild.get_channel(menu.values[0].id)
        if erro := _erro_canal(canal, interaction):
            return await _avisar(interaction, embeds.error(erro))
        menu.default_values = [canal]
        self.canal = canal
        await self.atualizar(interaction)

    @discord.ui.button(label="Publicar", emoji="<:y_festa:1585488798400122950>", style=discord.ButtonStyle.success, row=3)
    async def publicar(self, interaction: discord.Interaction, _: discord.ui.Button) -> None:
        if self.publicando:
            return await interaction.response.defer()
        if erro := _erro_canal(self.canal, interaction):
            return await _avisar(interaction, embeds.error(erro))
        self.publicando = True
        try:
            await interaction.response.defer()
            self.embed()  # o prazo conta a partir de agora
            link = await self.cog.publicar(self.s, self.canal, interaction.user)
        finally:
            self.publicando = False
        self.stop()
        await interaction.edit_original_response(embed=embeds.success(
            f"Sorteio publicado: {link}\nPara encerrar, mudar o prazo ou sortear de novo, use `/sorteio gerenciar`.",
        ), view=None)

    @discord.ui.button(label="Textos e prazo", emoji="<:y_editar:1585488781035708517>", style=discord.ButtonStyle.secondary, row=3)
    async def textos(self, interaction: discord.Interaction, _: discord.ui.Button) -> None:
        await interaction.response.send_modal(ModalTextos(self))

    @discord.ui.button(label="Regras", emoji="📏", style=discord.ButtonStyle.secondary, row=3)
    async def regras(self, interaction: discord.Interaction, _: discord.ui.Button) -> None:
        await interaction.response.send_modal(ModalRegras(self))

    @discord.ui.button(label="Descartar", style=discord.ButtonStyle.secondary, row=3)
    async def descartar(self, interaction: discord.Interaction, _: discord.ui.Button) -> None:
        self.stop()
        await interaction.response.edit_message(embed=embeds.info("Sorteio descartado."), view=None)


def _erro_canal(canal, interaction: discord.Interaction) -> str | None:
    if canal is None:
        return "Não achei esse canal."

    def pode(membro) -> bool:
        p = canal.permissions_for(membro)
        envia = p.send_messages_in_threads if isinstance(canal, discord.Thread) else p.send_messages
        return p.view_channel and envia

    if not pode(interaction.user):
        return f"Você não pode enviar mensagens em {canal.mention}."
    if not (pode(interaction.guild.me) and canal.permissions_for(interaction.guild.me).embed_links):
        return f"Preciso de **Ver Canal**, **Enviar Mensagens** e **Inserir Links** em {canal.mention}."
    return None


class ModalPrazo(_ComErro, discord.ui.Modal, title="Mudar o prazo"):
    duracao = discord.ui.TextInput(label="Termina daqui a", placeholder="30m, 2h ou 1d 12h", max_length=30)

    def __init__(self, painel: "Gerenciar") -> None:
        super().__init__()
        self.painel = painel

    async def on_submit(self, interaction: discord.Interaction) -> None:
        prazo = ler_duracao(self.duracao.value)
        if prazo is None:
            return await _avisar(interaction, embeds.error(DURACAO_INVALIDA))
        await interaction.response.defer()
        await self.painel.concluir(interaction, await self.painel.cog.mudar_prazo(self.painel.s, prazo, interaction.user))


class ModalRefazer(_ComErro, discord.ui.Modal, title="Sortear de novo"):
    quantos = discord.ui.TextInput(label="Novos ganhadores", default="1", max_length=2)

    def __init__(self, painel: "Gerenciar") -> None:
        super().__init__()
        self.painel = painel

    async def on_submit(self, interaction: discord.Interaction) -> None:
        try:
            quantos = _inteiro(self.quantos, 1, 20)
        except ValueError as e:
            return await _avisar(interaction, embeds.error(str(e)))
        await interaction.response.defer()
        if not await self.painel.cog.refazer(self.painel.s["id"], interaction.guild, quantos, interaction.user):
            return await _avisar(interaction, embeds.warn("Não sobrou ninguém para sortear."))
        await self.painel.concluir(interaction, True)


class Gerenciar(_ComErro, discord.ui.View):
    def __init__(self, cog: "Sorteios", sorteios: list[dict], s: dict) -> None:
        super().__init__(timeout=840)
        self.cog, self.s = cog, s
        self.escolher.options = [
            discord.SelectOption(
                label=x["prize"][:100], value=str(x["id"]), emoji="🏁" if x["ended"] else "<:y_festa:1585488798400122950>",
                description=f"#{x['id']} · {'encerrado' if x['ended'] else 'aberto'}", default=x["id"] == s["id"],
            ) for x in sorteios
        ]
        for botao in ((self.encerrar, self.prazo, self.cancelar) if s["ended"] else (self.refazer,)):
            self.remove_item(botao)

    async def concluir(self, interaction: discord.Interaction, ok: bool, sorteio_id: int | None = None) -> None:
        """Mostra o painel atualizado."""
        embed, view = await self.cog.painel(interaction.guild, sorteio_id or self.s["id"])
        await interaction.edit_original_response(embed=embed, view=view)
        if not ok:
            await _avisar(interaction, embeds.warn("Este sorteio já tinha terminado."))

    @discord.ui.select(placeholder="Escolha um sorteio", row=0)
    async def escolher(self, interaction: discord.Interaction, menu: discord.ui.Select) -> None:
        await interaction.response.defer()
        await self.concluir(interaction, True, int(menu.values[0]))

    @discord.ui.button(label="Encerrar agora", emoji="🏁", style=discord.ButtonStyle.primary, row=1)
    async def encerrar(self, interaction: discord.Interaction, _: discord.ui.Button) -> None:
        await interaction.response.defer()
        await self.concluir(interaction, await self.cog.encerrar(self.s, interaction.user))

    @discord.ui.button(label="Sortear de novo", emoji="🔁", style=discord.ButtonStyle.primary, row=1)
    async def refazer(self, interaction: discord.Interaction, _: discord.ui.Button) -> None:
        await interaction.response.send_modal(ModalRefazer(self))

    @discord.ui.button(label="Mudar prazo", emoji="<:y_tempo:1585488774459039787>", style=discord.ButtonStyle.secondary, row=1)
    async def prazo(self, interaction: discord.Interaction, _: discord.ui.Button) -> None:
        await interaction.response.send_modal(ModalPrazo(self))

    @discord.ui.button(label="Participantes", emoji="<:y_usuario:1585488784206594089>", style=discord.ButtonStyle.secondary, row=1)
    async def participantes(self, interaction: discord.Interaction, _: discord.ui.Button) -> None:
        await interaction.response.defer()
        await _lista_participantes(self.cog, self.s, interaction)

    @discord.ui.button(label="Cancelar sorteio", style=discord.ButtonStyle.danger, row=1)
    async def cancelar(self, interaction: discord.Interaction, botao: discord.ui.Button) -> None:
        if botao.label != "Confirmar cancelamento":
            botao.label = "Confirmar cancelamento"
            return await interaction.response.edit_message(view=self)
        await interaction.response.defer()
        await self.concluir(interaction, await self.cog.cancelar_sorteio(self.s, interaction.user))


class Sorteios(commands.Cog):
    grupo = app_commands.Group(name="sorteio", description="[Admin] Cria e gerencia sorteios.", guild_only=True)

    def __init__(self, bot):
        self.bot = bot
        self.db = bot.db
        self.encerrar_vencidos.start()

    async def cog_load(self):
        self.bot.add_dynamic_items(BotaoSorteio, BotaoParticipantes)

    def cog_unload(self):
        self.encerrar_vencidos.cancel()
        self.bot.remove_dynamic_items(BotaoSorteio, BotaoParticipantes)

    def _t(self, nome: str = "giveaways"):
        return self.bot.supabase.table(nome)

    async def _buscar(self, sorteio_id: int, gid: str) -> dict | None:
        res = await self.db._run(lambda: self._t().select("*").eq("id", sorteio_id).eq("guild_id", gid).execute())
        return res.data[0] if res.data else None

    async def total(self, sorteio_id: int) -> int:
        res = await self.db._run(
            lambda: self._t("giveaway_entries").select("user_id", count="exact").eq("giveaway_id", sorteio_id).limit(1).execute()
        )
        return res.count or 0

    async def participar(self, sorteio_id: int, membro: discord.Member) -> tuple[discord.Embed, bool, bool]:
        """(resposta, entrou agora, está dentro)."""
        gid, uid = str(membro.guild.id), str(membro.id)
        s = await self._buscar(sorteio_id, gid)
        if not s or s["ended"] or datetime.fromisoformat(s["ends_at"]) <= datetime.now(timezone.utc):
            return embeds.warn("Este sorteio já terminou."), False, False
        ja = await self.db._run(
            lambda: self._t("giveaway_entries").select("user_id").eq("giveaway_id", sorteio_id).eq("user_id", uid).execute()
        )
        if ja.data:
            return embeds.info("Você já está participando. Boa sorte! 🍀"), False, True
        if motivo := impedimento(s, membro, await self.db.get_user_level(gid, uid) or {}):
            return embeds.warn(motivo), False, False
        await self.db._run(
            lambda: self._t("giveaway_entries").upsert({"giveaway_id": sorteio_id, "user_id": uid}).execute()
        )
        texto = "Você está participando. Boa sorte! 🍀"
        if (peso := self._peso(s, membro)) > 1:
            texto += f"\nSeu cargo dá **{peso}x** mais chance."
        return embeds.success(texto), True, True

    async def sair(self, sorteio_id: int, membro: discord.Member) -> bool:
        s = await self._buscar(sorteio_id, str(membro.guild.id))
        if not s or s["ended"]:
            return False
        await self.db._run(
            lambda: self._t("giveaway_entries").delete().eq("giveaway_id", sorteio_id).eq("user_id", str(membro.id)).execute()
        )
        await self._editar_mensagem(s, view=_view_publica(sorteio_id, await self.total(sorteio_id)))
        return True

    @staticmethod
    def _peso(s: dict, membro: discord.Member) -> int:
        o = _opcoes(s)
        return int(o.get("chances") or 2) if o.get("bonus_cargos") and _tem_cargo(membro, o["bonus_cargos"]) else 1

    async def _participantes(self, s: dict, guild: discord.Guild) -> dict[str, int]:
        """{id: chances} de quem ainda está no servidor e com o cargo exigido."""
        linhas = await self.db._run(lambda: buscar_tudo(
            lambda: self._t("giveaway_entries").select("user_id").eq("giveaway_id", s["id"]).order("user_id")
        ))
        exigidos = _opcoes(s).get("cargos")
        membros = {r["user_id"]: guild.get_member(int(r["user_id"])) for r in linhas}
        return {uid: self._peso(s, m) for uid, m in membros.items() if m and (not exigidos or _tem_cargo(m, exigidos))}

    async def _editar_mensagem(self, s: dict, **campos) -> None:
        guild = self.bot.get_guild(int(s["guild_id"]))
        canal = guild and guild.get_channel_or_thread(int(s["channel_id"]))
        if not canal or not s["message_id"]:
            return
        try:
            await canal.get_partial_message(int(s["message_id"])).edit(**campos)
        except discord.HTTPException as e:
            logger.info("[sorteios] mensagem %s: %s", s["id"], e)

    async def publicar(self, s: dict, canal, autor=None) -> str:
        """Grava e envia. Devolve o link da mensagem."""
        novo = (await self.db._run(lambda: self._t().insert({**s, "channel_id": str(canal.id)}).execute())).data[0]
        try:
            msg = await canal.send(cabecalho(novo), embed=montar_embed(novo), view=_view_publica(novo["id"]))
        except discord.HTTPException:
            await self.db._run(lambda: self._t().delete().eq("id", novo["id"]).execute())
            raise
        await self.db._run(lambda: self._t().update({"message_id": str(msg.id)}).eq("id", novo["id"]).execute())
        self.bot.dispatch("poin_sorteio", canal.guild, "Sorteio Criado", {**novo, "message_id": str(msg.id)}, autor)
        return msg.jump_url

    def _avisar_log(self, titulo: str, s: dict, autor=None, ganhadores=None) -> None:
        if guild := self.bot.get_guild(int(s["guild_id"])):
            self.bot.dispatch("poin_sorteio", guild, titulo, s, autor, ganhadores)

    async def _mudar_aberto(self, s: dict, campos: dict) -> dict | None:
        """Só altera se ainda estiver aberto; devolve o registro novo."""
        res = await self.db._run(lambda: self._t().update(campos).eq("id", s["id"]).eq("ended", False).execute())
        return res.data[0] if res.data else None

    async def mudar_prazo(self, s: dict, prazo: timedelta, autor=None) -> bool:
        novo = await self._mudar_aberto(s, {"ends_at": (datetime.now(timezone.utc) + prazo).isoformat()})
        if novo:
            await self._editar_mensagem(novo, embed=montar_embed(novo))
            self._avisar_log("Prazo do Sorteio Atualizado", novo, autor)
        return bool(novo)

    async def cancelar_sorteio(self, s: dict, autor=None) -> bool:
        novo = await self._mudar_aberto(s, {"ended": True, "options": {**_opcoes(s), "cancelado": True}})
        if novo:
            await self._editar_mensagem(novo, content=None, embed=embeds.warn(f"### {novo['prize']}", title="Sorteio cancelado"), view=None)
            self._avisar_log("Sorteio Cancelado", novo, autor)
        return bool(novo)

    async def refazer(self, sorteio_id: int, guild: discord.Guild, quantos: int, autor=None) -> bool:
        s = await self._buscar(sorteio_id, str(guild.id))
        if not s or not s["ended"]:
            return False
        pesos = await self._participantes(s, guild)
        novos = sortear(pesos, quantos, set(s["winner_ids"]))
        if not novos:
            return False
        todos = s["winner_ids"] + novos
        await self.db._run(lambda: self._t().update({"winner_ids": todos}).eq("id", s["id"]).execute())
        await self._editar_mensagem(s, content=cabecalho(s), embed=montar_embed(s, todos, len(pesos)),
                                    view=_view_publica(s["id"], len(pesos), encerrado=True))
        canal = guild.get_channel_or_thread(int(s["channel_id"]))
        if canal:
            await self._anunciar(canal, s, novos)
        self._avisar_log("Novo Vencedor Sorteado", s, autor, novos)
        return True

    async def painel(self, guild: discord.Guild, sorteio_id: int | None = None) -> tuple[discord.Embed, Gerenciar | None]:
        res = await self.db._run(
            lambda: self._t().select("*").eq("guild_id", str(guild.id)).order("ended").order("id", desc=True).limit(40).execute()
        )
        lista = [s for s in res.data or [] if not _opcoes(s).get("cancelado")][:25]
        if not lista:
            return embeds.info("Nenhum sorteio por aqui. Crie um com `/sorteio criar`."), None
        s = next((x for x in lista if x["id"] == sorteio_id), lista[0])
        total = await self.total(s["id"])
        embed = montar_embed(s, s["winner_ids"] if s["ended"] else None, total)
        if not s["ended"]:
            embed.description += f"\n<:y_usuario:1585488784206594089> {total} participando"
        if s["message_id"]:
            embed.description += f"\n[Ir para a mensagem](https://discord.com/channels/{s['guild_id']}/{s['channel_id']}/{s['message_id']})"
        return embed, Gerenciar(self, lista, s)

    async def encerrar(self, s: dict, autor=None) -> bool:
        guild = self.bot.get_guild(int(s["guild_id"]))
        if guild is None or guild.unavailable:
            return False
        participantes = await self._participantes(s, guild)
        ganhadores = sortear(participantes, s["winners"])
        agora = datetime.now(timezone.utc).isoformat()
        # Só um caminho consegue encerrar, mesmo com o encerrar manual ao mesmo tempo
        novo = await self._mudar_aberto(s, {"ended": True, "winner_ids": ganhadores, "ends_at": min(s["ends_at"], agora)})
        if not novo:
            return False
        await self._editar_mensagem(novo, content=cabecalho(novo), embed=montar_embed(novo, ganhadores, len(participantes)),
                                    view=_view_publica(novo["id"], len(participantes), encerrado=True))
        canal = guild.get_channel_or_thread(int(novo["channel_id"]))
        if canal:
            await self._anunciar(canal, novo, ganhadores)
        self._avisar_log("Sorteio Finalizado", novo, autor, ganhadores)
        return True

    async def _anunciar(self, canal, s: dict, ganhadores: list[str]) -> None:
        texto = (
            f"<:y_festa:1585488798400122950> Parabéns {' '.join(f'<@{g}>' for g in ganhadores)}! {'Ganhou' if len(ganhadores) == 1 else 'Ganharam'} **{s['prize']}**."
            if ganhadores else f"O sorteio de **{s['prize']}** terminou sem participantes."
        )
        if ganhadores:
            texto = await msgs.texto(
                self.bot.db, canal.guild.id, "sorteio", **msgs.comuns(guild=canal.guild),
                ganhadores=" ".join(f"<@{g}>" for g in ganhadores), premio=s["prize"],
            ) or texto
        resposta = discord.MessageReference(
            message_id=int(s["message_id"]), channel_id=int(s["channel_id"]), fail_if_not_exists=False,
        ) if s["message_id"] else None
        try:
            await canal.send(
                texto, reference=resposta,
                allowed_mentions=discord.AllowedMentions(users=[discord.Object(int(g)) for g in ganhadores]),
            )
        except discord.HTTPException as e:
            logger.warning("[sorteios] anúncio %s: %s", s["id"], e)

    @tasks.loop(seconds=30)
    async def encerrar_vencidos(self):
        try:
            res = await self.db._run(
                lambda: self._t().select("*").eq("ended", False)
                .lte("ends_at", datetime.now(timezone.utc).isoformat()).order("ends_at").limit(200).execute()
            )
        except Exception as e:
            return logger.warning("[sorteios] busca: %s", e)
        for s in res.data or []:
            try:
                await self.encerrar(s)
            except Exception as e:
                logger.warning("[sorteios] encerrar %s: %s", s["id"], e)

    @encerrar_vencidos.before_loop
    async def _antes(self):
        await self.bot.wait_until_ready()

    # ─── Comandos ───
    @grupo.command(name="criar", description="[Admin] Abre um formulário e mostra a prévia antes de publicar.")
    @app_commands.check(is_admin_or_poinmod)
    async def criar(self, interaction: discord.Interaction):
        await interaction.response.send_modal(ModalNovo(self))

    @grupo.command(name="lista", description="[Todos] Sorteios abertos agora neste servidor.")
    async def lista(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        gid = str(interaction.guild_id)
        res = await self.db._run(lambda: self._t().select("*").eq("guild_id", gid).eq("ended", False).order("ends_at").limit(10).execute())
        linhas = []
        for s in res.data or []:
            link = f" · [entrar](https://discord.com/channels/{gid}/{s['channel_id']}/{s['message_id']})" if s.get("message_id") else ""
            fim = int(datetime.fromisoformat(s["ends_at"].replace("Z", "+00:00")).timestamp())
            linhas.append(f"**{s['prize'][:100]}**\nTermina <t:{fim}:R> · {s['winners']} ganhador(es){link}")
        await interaction.followup.send(embed=embeds.info(
            "\n\n".join(linhas) or "Nenhum sorteio aberto agora.", title="<:y_festa:1585488798400122950> Sorteios abertos",
        ), ephemeral=True)

    @grupo.command(name="gerenciar", description="[Admin] Encerra, cancela, muda o prazo ou sorteia de novo.")
    @app_commands.check(is_admin_or_poinmod)
    async def gerenciar(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        embed, view = await self.painel(interaction.guild)
        await interaction.followup.send(embed=embed, ephemeral=True, **({"view": view} if view else {}))

    async def cog_app_command_error(self, interaction: discord.Interaction, error: app_commands.AppCommandError):
        original = getattr(error, "original", error)
        if isinstance(original, app_commands.CheckFailure):
            texto = "Você não tem permissão para usar este comando."
        else:
            texto = "Não foi possível concluir agora. Tente novamente em instantes."
            logger.error("[sorteios] user=%s", interaction.user.id, exc_info=original)
        await _avisar(interaction, embeds.error(texto))


async def setup(bot):
    await bot.add_cog(Sorteios(bot))
