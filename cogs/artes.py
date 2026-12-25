"""/arte: qualquer membro envia, a direção avalia (aprovar torna Artista) e publica packs."""
from __future__ import annotations

import asyncio
import logging

import discord
from discord import app_commands
from discord.ext import commands

from utils import artes

logger = logging.getLogger(__name__)
_CATS = [app_commands.Choice(name=c, value=c) for c in artes.CATEGORIAS]


def _avalia(user, bot) -> bool:
    return user.id == bot.owner_id or artes.tem_cargo(user, artes.CARGO_DIRETOR)


async def _exigir(interaction: discord.Interaction, ok: bool, msg: str) -> bool:
    if not ok:
        await interaction.response.send_message(msg, ephemeral=True)
    return ok


async def _dm(bot, user_id: str, texto: str) -> None:
    try:
        user = bot.get_user(int(user_id)) or await bot.fetch_user(int(user_id))
        await user.send(texto)
    except discord.HTTPException:
        pass  # DM fechada


async def _tornar_artista(interaction: discord.Interaction, user_id: str) -> str:
    """Arte aprovada dá o cargo ao autor. Devolve o aviso para quem avaliou ("" se já era Artista)."""
    guild = interaction.guild
    cargo = discord.utils.get(guild.roles, name=artes.CARGO_ARTISTA)
    try:
        membro = guild.get_member(int(user_id)) or await guild.fetch_member(int(user_id))
        if cargo is None:
            return f"O cargo {artes.CARGO_ARTISTA} não existe, então não foi entregue."
        if cargo in membro.roles:
            return ""
        await membro.add_roles(cargo, reason=f"arte aprovada por {interaction.user}")
    except discord.HTTPException:
        return "Não consegui dar o cargo de Artista (a pessoa saiu ou falta permissão)."
    return f"{membro.mention} agora tem o cargo {artes.CARGO_ARTISTA}."


async def _fechar(interaction: discord.Interaction, texto: str, cor: discord.Color) -> None:
    embed = interaction.message.embeds[0]
    embed.color = cor
    embed.set_footer(text=texto)
    await interaction.edit_original_response(embed=embed, view=None)


async def _arquivar(interaction: discord.Interaction, tag: str) -> None:
    """Marca o post do fórum com o resultado e arquiva."""
    post = interaction.channel
    if not isinstance(post, discord.Thread) or not isinstance(post.parent, discord.ForumChannel):
        return
    try:
        await post.edit(applied_tags=[t for t in post.parent.available_tags if t.name == tag], archived=True)
    except discord.HTTPException:
        logger.warning("[artes] não consegui marcar o post %s", post.id, exc_info=True)


class Aprovar(discord.ui.DynamicItem[discord.ui.Select], template=r"arte:ok:(?P<id>\d+)"):
    def __init__(self, arte_id: int):
        self.arte_id = arte_id
        super().__init__(discord.ui.Select(
            custom_id=f"arte:ok:{arte_id}", placeholder="Aprovar na categoria…",
            options=[discord.SelectOption(label=c, value=c) for c in artes.CATEGORIAS],
        ))

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(int(match["id"]))

    async def callback(self, interaction: discord.Interaction):
        if not await _exigir(interaction, _avalia(interaction.user, interaction.client), "Só a Direção de Arte avalia."):
            return
        await interaction.response.defer()
        categoria = self.item.values[0]
        arte = await asyncio.to_thread(
            artes.mudar_status, interaction.client.supabase, self.arte_id, "pendente", "aprovada",
            categoria=categoria, revisor_id=str(interaction.user.id))
        if not arte:
            return await interaction.followup.send("Essa arte já foi avaliada.", ephemeral=True)
        await _fechar(interaction, f"Aprovada em {categoria} por {interaction.user.display_name}", discord.Color.green())
        aviso = await _tornar_artista(interaction, arte["artista_id"])
        if aviso:
            await interaction.followup.send(aviso, ephemeral=True)
        await _arquivar(interaction, artes.TAG_APROVADA)
        await _dm(interaction.client, arte["artista_id"],
                  f"🎉 Sua arte **{arte['titulo']}** foi aprovada! Ela entra no próximo pack de {categoria}, "
                  "com o seu crédito.")


class Motivo(discord.ui.Modal, title="Recusar arte"):
    motivo = discord.ui.TextInput(label="Motivo (o artista recebe)", style=discord.TextStyle.paragraph, max_length=300)

    def __init__(self, arte_id: int):
        super().__init__()
        self.arte_id = arte_id

    async def on_submit(self, interaction: discord.Interaction):
        await interaction.response.defer()
        sb = interaction.client.supabase
        arte = await asyncio.to_thread(
            artes.mudar_status, sb, self.arte_id, "pendente", "recusada",
            motivo=self.motivo.value, revisor_id=str(interaction.user.id))
        if not arte:
            return await interaction.followup.send("Essa arte já foi avaliada.", ephemeral=True)
        await _fechar(interaction, f"Recusada por {interaction.user.display_name}: {self.motivo.value}", discord.Color.red())
        await asyncio.to_thread(artes.apagar_arquivo, sb, arte["caminho"])
        await _arquivar(interaction, artes.TAG_RECUSADA)
        await _dm(interaction.client, arte["artista_id"],
                  f"Sua arte **{arte['titulo']}** não foi aprovada desta vez. Motivo: {self.motivo.value}")


class Recusar(discord.ui.DynamicItem[discord.ui.Button], template=r"arte:no:(?P<id>\d+)"):
    def __init__(self, arte_id: int):
        self.arte_id = arte_id
        super().__init__(discord.ui.Button(label="Recusar", style=discord.ButtonStyle.danger, custom_id=f"arte:no:{arte_id}"))

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(int(match["id"]))

    async def callback(self, interaction: discord.Interaction):
        if await _exigir(interaction, _avalia(interaction.user, interaction.client), "Só a Direção de Arte avalia."):
            await interaction.response.send_modal(Motivo(self.arte_id))


@app_commands.guilds(discord.Object(id=artes.COMUNIDADE_ID))
class ArtesCog(commands.GroupCog, group_name="arte", group_description="Artes dos Artistas do Poin"):
    def __init__(self, bot):
        self.bot = bot

    async def cog_load(self):
        self.bot.add_dynamic_items(Aprovar, Recusar)

    @app_commands.command(description="Envie sua arte para avaliação (pode virar fundo de perfil)")
    @app_commands.describe(imagem="PNG, JPG ou WEBP, mínimo 800x300, até 8 MB", titulo="Nome da arte")
    @app_commands.choices(categoria=_CATS)
    @app_commands.checks.cooldown(1, 30)
    async def enviar(self, interaction: discord.Interaction, imagem: discord.Attachment,
                     titulo: app_commands.Range[str, 3, 60], categoria: str):
        artista = artes.tem_cargo(interaction.user, artes.CARGO_ARTISTA)
        canal = discord.utils.get(interaction.guild.forums, name=artes.CANAL_AVALIAR)
        if not await _exigir(interaction, canal is not None, f"O fórum #{artes.CANAL_AVALIAR} não existe."):
            return
        if not await _exigir(interaction, imagem.size <= artes.MAX_BYTES, "A imagem passa de 8 MB."):
            return
        await interaction.response.defer(ephemeral=True, thinking=True)
        if await asyncio.to_thread(artes.bloqueio, self.bot.supabase, str(interaction.user.id)):
            return await interaction.followup.send("Seu perfil está bloqueado para imagens.", ephemeral=True)
        try:
            jpeg = await asyncio.to_thread(artes.preparar_imagem, await imagem.read())
            arte = await asyncio.to_thread(
                artes.enviar, self.bot.supabase, str(interaction.user.id),
                interaction.user.display_name, titulo, categoria, jpeg,
                artes.MAX_PENDENTES if artista else artes.MAX_PENDENTES_CANDIDATO)
        except ValueError as e:
            return await interaction.followup.send(str(e), ephemeral=True)
        embed = discord.Embed(title=titulo, color=discord.Color.gold(),
                              description=f"De {interaction.user.mention} ({'Artista' if artista else '🆕 candidato a Artista'})\n"
                                          f"Categoria sugerida: **{categoria}**")
        embed.set_image(url=arte["url"])
        view = discord.ui.View(timeout=None)
        view.add_item(Aprovar(arte["id"]))
        view.add_item(Recusar(arte["id"]))
        try:
            await canal.create_thread(
                name=f"{titulo} · {interaction.user.display_name}"[:100], embed=embed, view=view,
                applied_tags=[t for t in canal.available_tags if t.name == artes.TAG_PENDENTE])
        except discord.HTTPException:
            await asyncio.to_thread(artes.mudar_status, self.bot.supabase, arte["id"], "pendente", "retirada")
            await asyncio.to_thread(artes.apagar_arquivo, self.bot.supabase, arte["caminho"])
            raise
        await interaction.followup.send(f"Arte **{titulo}** enviada para avaliação! 🎨", ephemeral=True)

    @app_commands.command(description="[Direção] Verifica um artista (dá o cargo)")
    async def verificar(self, interaction: discord.Interaction, membro: discord.Member):
        await self._cargo(interaction, membro, artes.CARGO_ARTISTA, True, _avalia(interaction.user, self.bot))

    @app_commands.command(name="remover-artista", description="[Direção] Tira a verificação de um artista")
    async def remover_artista(self, interaction: discord.Interaction, membro: discord.Member):
        await self._cargo(interaction, membro, artes.CARGO_ARTISTA, False, _avalia(interaction.user, self.bot))

    @app_commands.command(description="[Dev] Dá ou tira a Direção de Arte")
    async def diretor(self, interaction: discord.Interaction, membro: discord.Member, ativo: bool = True):
        await self._cargo(interaction, membro, artes.CARGO_DIRETOR, ativo, interaction.user.id == self.bot.owner_id)

    async def _cargo(self, interaction, membro, nome: str, dar: bool, permitido: bool):
        if not await _exigir(interaction, permitido, "Você não tem permissão para isso."):
            return
        cargo = discord.utils.get(interaction.guild.roles, name=nome)
        if not await _exigir(interaction, cargo is not None, f"O cargo **{nome}** não existe."):
            return
        acao = membro.add_roles if dar else membro.remove_roles
        await acao(cargo, reason=f"/arte por {interaction.user}")
        await interaction.response.send_message(
            f"{membro.mention} {'agora tem' if dar else 'não tem mais'} o cargo **{nome}**.", ephemeral=True)

    @app_commands.command(description="[Direção] Bloqueia o perfil de quem abusou (limpa imagem, bio e links)")
    async def bloquear(self, interaction: discord.Interaction, usuario: discord.User,
                       motivo: app_commands.Range[str, 3, 200]):
        if not await _exigir(interaction, _avalia(interaction.user, self.bot) and usuario.id != self.bot.owner_id,
                             "Você não tem permissão para isso."):
            return
        await interaction.response.defer(ephemeral=True, thinking=True)
        await asyncio.to_thread(artes.bloquear, self.bot.supabase, str(usuario.id), motivo, str(interaction.user.id))
        aviso = f"{usuario.mention} está bloqueado: perfil limpo e sem edição de imagem ou texto."
        membro = interaction.guild.get_member(usuario.id)
        cargo = discord.utils.get(interaction.guild.roles, name=artes.CARGO_ARTISTA)
        if membro and cargo in membro.roles:
            try:
                await membro.remove_roles(cargo, reason=f"bloqueio por {interaction.user}")
            except discord.HTTPException:
                aviso += " Não consegui tirar o cargo de Artista."
        await interaction.followup.send(aviso, ephemeral=True)
        await _dm(self.bot, str(usuario.id), f"Seu perfil no Poin foi bloqueado para imagens e textos. Motivo: {motivo}")

    @app_commands.command(description="[Direção] Libera o perfil de quem estava bloqueado")
    async def desbloquear(self, interaction: discord.Interaction, usuario: discord.User):
        if not await _exigir(interaction, _avalia(interaction.user, self.bot), "Você não tem permissão para isso."):
            return
        await interaction.response.defer(ephemeral=True, thinking=True)
        saiu = await asyncio.to_thread(artes.desbloquear, self.bot.supabase, str(usuario.id))
        await interaction.followup.send(
            f"{usuario.mention} foi desbloqueado. O que foi limpo não volta." if saiu else "Essa pessoa não estava bloqueada.",
            ephemeral=True)

    @app_commands.command(description="[Direção] Publica as artes aprovadas de uma categoria como um pack")
    @app_commands.choices(categoria=_CATS)
    async def publicar(self, interaction: discord.Interaction, categoria: str,
                       pack: app_commands.Range[str, 3, 60]):
        if not await _exigir(interaction, _avalia(interaction.user, self.bot), "Só a Direção de Arte publica."):
            return
        await interaction.response.defer(ephemeral=True, thinking=True)
        lista = await asyncio.to_thread(artes.publicar, self.bot.supabase, categoria, pack)
        if not lista:
            return await interaction.followup.send(f"Não há artes aprovadas em {categoria}.", ephemeral=True)
        canal = discord.utils.get(interaction.guild.text_channels, name=artes.CANAL_PACKS)
        aviso = f"Pack **{pack}** publicado com {len(lista)} arte(s)."
        if canal:
            embeds = []
            for a in lista[:10]:
                e = discord.Embed(title=a["titulo"], description=f"por <@{a['artista_id']}>", color=discord.Color.blurple())
                e.set_image(url=a["url"])
                embeds.append(e)
            try:
                await canal.send(f"🎨 **Novo pack de fundos: {pack}** ({categoria}, {len(lista)} artes)\n"
                                 "Use no editor de perfil: <https://poin.yngs.dev/meu-perfil>", embeds=embeds)
            except discord.HTTPException:
                aviso += f" Não consegui anunciar em #{artes.CANAL_PACKS}."
        await interaction.followup.send(aviso, ephemeral=True)

    @app_commands.command(description="[Direção] Tira da galeria uma arte publicada (pelo título)")
    async def retirar(self, interaction: discord.Interaction, titulo: str):
        if not await _exigir(interaction, _avalia(interaction.user, self.bot), "Só a Direção de Arte retira artes."):
            return
        await interaction.response.defer(ephemeral=True, thinking=True)

        def _retirar():
            res = self.bot.supabase.table("artes").update({"status": "retirada"}) \
                .eq("titulo", titulo).eq("status", "publicada").execute()
            for a in res.data or []:
                artes.apagar_arquivo(self.bot.supabase, a["caminho"])
            return len(res.data or [])

        n = await asyncio.to_thread(_retirar)
        await interaction.followup.send(f"{n} arte(s) retirada(s)." if n else "Nenhuma arte publicada com esse título.", ephemeral=True)


async def setup(bot):
    await bot.add_cog(ArtesCog(bot))
