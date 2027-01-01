# cogs/moderation/protecao.py
"""Denúncias por reação e anti-nuke. A configuração fica em guild_settings.protecao."""
from __future__ import annotations

import logging
import time
from collections import OrderedDict, defaultdict, deque
from datetime import timedelta

import discord
from discord import app_commands, ui
from discord.ext import commands

from shared.protecoes import EMOJIS_COMUNS, canal_publico
from utils import embeds
from utils.checks import is_admin_or_poinmod
from utils.emojis_app import texto_original, trocar

logger = logging.getLogger(__name__)

_DESTRUTIVAS = {"channel_delete", "role_delete", "ban", "kick", "webhook_create"}
_JANELA = 60  # segundos
_ABERTA = "Nova Denúncia"
_SEM_PING = discord.AllowedMentions.none()


def _mesmo_emoji(a: str, b: str) -> bool:
    return a.replace("\ufe0f", "") == b.replace("\ufe0f", "")


async def _enviar(canal, **kwargs):
    with texto_original():  # o conteúdo é de usuário
        return await canal.send(allowed_mentions=_SEM_PING, **kwargs)


class BotaoDenuncia(ui.DynamicItem[ui.Button], template=r"denuncia:(?P<acao>\w+):(?P<canal>\d+):(?P<msg>\d+):(?P<autor>\d+)"):
    ACOES = {  # ação -> (rótulo, estilo, permissão exigida)
        "apagar": ("Apagar mensagem", discord.ButtonStyle.secondary, "manage_messages"),
        "silenciar": ("Silenciar 1h", discord.ButtonStyle.danger, "moderate_members"),
        "advertir": ("Advertir", discord.ButtonStyle.primary, "manage_messages"),
        "ignorar": ("Ignorar", discord.ButtonStyle.secondary, "manage_messages"),
        # quem pode é a staff do tribunal, não uma permissão do Discord
        "tribunal": ("Abrir caso no Tribunal", discord.ButtonStyle.success, None),
    }

    def __init__(self, acao: str, canal: int, msg: int, autor: int) -> None:
        rotulo, estilo, _ = self.ACOES[acao]
        super().__init__(ui.Button(label=rotulo, style=estilo, custom_id=f"denuncia:{acao}:{canal}:{msg}:{autor}"))
        self.acao, self.canal, self.msg, self.autor = acao, canal, msg, autor

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(match["acao"], int(match["canal"]), int(match["msg"]), int(match["autor"]))

    async def callback(self, interaction: discord.Interaction) -> None:
        cog = interaction.client.get_cog("Protecao")
        if cog:
            await cog.resolver(interaction, self)


class Protecao(commands.Cog):
    denuncias = app_commands.Group(name="denuncias", description="[Admin] Denúncias por reação.", guild_only=True)
    antinuke = app_commands.Group(
        name="antinuke", description="[Admin] Proteção contra destruição do servidor (só o dono).", guild_only=True,
    )

    def __init__(self, bot):
        self.bot = bot
        self.db = bot.db
        self._relatos: OrderedDict[int, dict] = OrderedDict()  # mensagem denunciada -> relatório
        self._ultima: dict[tuple[int, int], float] = {}
        self._acoes: defaultdict[tuple[int, int], deque] = defaultdict(deque)
        self._resolvendo: set[int] = set()

    async def cog_load(self):
        self.bot.add_dynamic_items(BotaoDenuncia)

    def cog_unload(self):
        self.bot.remove_dynamic_items(BotaoDenuncia)

    async def _config(self, guild_id: int, nome: str) -> dict:
        try:
            cfg = await self.db.get_guild_settings(str(guild_id))
        except Exception as e:
            logger.warning("[protecao] config %s: %s", guild_id, e)
            return {}
        return dict((cfg.get("protecao") or {}).get(nome) or {})

    async def _salvar(self, guild_id: int, nome: str, dados: dict) -> None:
        cfg = await self.db.get_guild_settings(str(guild_id), use_cache=False)
        protecao = {**(cfg.get("protecao") or {}), nome: dados}
        await self.db.upsert_guild_settings(str(guild_id), {"protecao": protecao})

    # ═══════════════════════════════════════════════════════
    # Denúncias
    # ═══════════════════════════════════════════════════════
    @denuncias.command(name="ativar", description="[Admin] Liga as denúncias por reação.")
    @app_commands.describe(canal="Onde os relatórios chegam (só a equipe deve ver)", emoji="Emoji que denuncia (padrão: 🚩)")
    @app_commands.check(is_admin_or_poinmod)
    async def denuncias_ativar(self, interaction: discord.Interaction, canal: discord.TextChannel, emoji: str = "🚩"):
        emoji = emoji.strip()
        if emoji.replace("\ufe0f", "") in EMOJIS_COMUNS:
            return await interaction.response.send_message(embed=embeds.error(
                f"{emoji} é usado no dia a dia: cada reação viraria denúncia. Escolha outro, como 🚩 ou 🚨."
            ), ephemeral=True)
        perms = canal.permissions_for(interaction.guild.me)
        if not (perms.view_channel and perms.send_messages and perms.embed_links):
            return await interaction.response.send_message(
                embed=embeds.error(f"Preciso ver, enviar mensagens e inserir links em {canal.mention}."), ephemeral=True,
            )
        await interaction.response.defer(ephemeral=True)
        # reagir é o teste de que o emoji existe e o bot consegue usar
        try:
            teste = await canal.send(embed=embeds.info(f"Denúncias ligadas: reaja com {emoji} em uma mensagem para denunciar."))
            await teste.add_reaction(emoji)
        except discord.HTTPException:
            return await interaction.followup.send(
                embed=embeds.error("Não consegui usar esse emoji. Use um emoji comum ou um deste servidor."), ephemeral=True,
            )
        await self._salvar(interaction.guild.id, "denuncias", {"canal": str(canal.id), "emoji": emoji})
        aviso = "" if interaction.guild.me.guild_permissions.manage_messages else (
            "\n⚠️ Sem **Gerenciar mensagens** não consigo tirar a reação (quem denunciou fica visível) nem apagar."
        )
        if canal_publico(canal):
            aviso += f"\n⚠️ **Todo mundo vê {canal.mention}.** Deixe o canal só para a equipe."
        await interaction.followup.send(embed=embeds.success(f"Reaja com {emoji} para denunciar.{aviso}"), ephemeral=True)

    @denuncias.command(name="desativar", description="[Admin] Desliga as denúncias por reação.")
    @app_commands.check(is_admin_or_poinmod)
    async def denuncias_desativar(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        await self._salvar(interaction.guild.id, "denuncias", {})
        await interaction.followup.send(embed=embeds.success("Denúncias desligadas."), ephemeral=True)

    @commands.Cog.listener()
    async def on_raw_reaction_add(self, payload: discord.RawReactionActionEvent):
        quem = payload.member
        if not payload.guild_id or quem is None or quem.bot:
            return
        cfg = await self._config(payload.guild_id, "denuncias")
        if not cfg.get("canal") or not _mesmo_emoji(str(payload.emoji), cfg["emoji"]):
            return
        guild = quem.guild
        origem = guild.get_channel_or_thread(payload.channel_id)
        destino = guild.get_channel(int(cfg["canal"]))
        if not origem or not destino or origem.id == destino.id:
            return
        try:
            msg = await origem.fetch_message(payload.message_id)
        except discord.HTTPException:
            return
        try:
            await msg.remove_reaction(payload.emoji, quem)  # denúncia é anônima para o denunciado
        except discord.HTTPException:
            pass
        if msg.author.id in (quem.id, self.bot.user.id):
            return

        if relato := self._relatos.get(msg.id):
            if quem.id in relato["quem"]:
                return
            relato["quem"].append(quem.id)
            if relato["msg"]:
                emb = relato["msg"].embeds[0]
                emb.set_field_at(0, name=emb.fields[0].name, value=" ".join(f"<@{u}>" for u in relato["quem"][:40]))
                try:
                    with texto_original():
                        relato["msg"] = await relato["msg"].edit(embed=emb)
                except discord.HTTPException:
                    pass
            return

        agora, chave = time.monotonic(), (guild.id, quem.id)
        if agora - self._ultima.get(chave, -30.0) < 30:  # evita metralhar o canal da equipe
            return
        self._ultima[chave] = agora
        # entra antes do envio: duas reações juntas não geram dois relatórios
        relato = self._relatos[msg.id] = {"quem": [quem.id], "msg": None}
        while len(self._relatos) > 500:
            self._relatos.popitem(last=False)

        autor = msg.author
        entrou = getattr(autor, "joined_at", None)
        emb = embeds.log(_ABERTA, embeds.ERROR, [
            ("👤", "Usuário", f"@{autor.name} ({autor.mention})"),
            ("🆔", "ID", f"`{autor.id}`"),
            ("📅", "Criado", f"<t:{int(autor.created_at.timestamp())}:R>"),
            ("📥", "Entrou", f"<t:{int(entrou.timestamp())}:R>" if entrou else None),
            ("📝", "Motivo", "Mensagem reportada por reação"),
            ("💬", "Mensagem", f"[ir até a mensagem]({msg.jump_url}) em {origem.mention}"),
        ], thumb=autor.display_avatar.url)
        conteudo = msg.content[:2500] or "*Sem texto*"
        anexos = " ".join(f"[anexo]({a.url})" for a in msg.attachments[:5])
        emb.description += "\n\n" + "\n".join(f"> {linha}" for linha in f"{conteudo}\n{anexos}".strip().splitlines())
        emb.description = emb.description[:4096]
        emb.add_field(name=f"{trocar('👥')} Reportado por", value=quem.mention, inline=False)

        view = await self._botoes_denuncia(guild.id, origem.id, msg.id, autor.id)
        try:
            relato["msg"] = await _enviar(destino, embed=emb, view=view)
        except discord.HTTPException as e:
            self._relatos.pop(msg.id, None)
            logger.warning("[protecao] relatório %s: %s", guild.id, e)

    async def _botoes_denuncia(self, guild_id: int, canal: int, msg: int, autor: int, sem: str = "") -> ui.View:
        tribunal = self.bot.get_cog("TribunalCog")
        ligado = False
        if tribunal:
            try:
                ligado = (await tribunal._cfg(guild_id))["enabled"]
            except Exception as e:  # o relatório sai mesmo sem o banco
                logger.warning("[protecao] tribunal %s: %s", guild_id, e)
        view = ui.View(timeout=None)
        for acao in BotaoDenuncia.ACOES:
            if acao != sem and (acao != "tribunal" or ligado):
                view.add_item(BotaoDenuncia(acao, canal, msg, autor))
        return view

    async def _escolher_motivo(self, interaction: discord.Interaction, botao: BotaoDenuncia) -> None:
        async def recusar(texto: str):
            await interaction.response.send_message(embed=embeds.error(texto), ephemeral=True)

        tribunal = self.bot.get_cog("TribunalCog")
        if not tribunal:
            return await recusar("O Tribunal está indisponível agora.")
        cfg = await tribunal._cfg(interaction.guild.id)
        if not cfg["enabled"]:
            return await recusar("O tribunal não está ativado neste servidor.")
        if not tribunal._e_staff(interaction.user, cfg):
            return await recusar("Apenas a staff pode abrir casos.")
        relatorio = interaction.message
        select = ui.Select(placeholder="Motivo do caso", options=[
            discord.SelectOption(label=r["label"][:100], value=r["id"]) for r in cfg["reasons"][:25]
        ])

        async def escolhido(i: discord.Interaction):
            await self._abrir_caso(i, botao, relatorio, select.values[0])

        select.callback = escolhido
        view = ui.View(timeout=120)
        view.add_item(select)
        await interaction.response.send_message("Qual o motivo?", view=view, ephemeral=True)

    async def _abrir_caso(self, interaction: discord.Interaction, botao: BotaoDenuncia,
                          relatorio: discord.Message, motivo: str) -> None:
        async def recusar(texto: str):
            await interaction.response.send_message(embed=embeds.error(texto), ephemeral=True)

        if relatorio.id in self._resolvendo:
            return await recusar("Outra pessoa já está resolvendo esta denúncia.")
        self._resolvendo.add(relatorio.id)
        try:
            # o menu pode ter ficado aberto enquanto outra pessoa resolvia
            relatorio = await relatorio.channel.fetch_message(relatorio.id)
            if relatorio.embeds[0].title != _ABERTA:
                return await recusar("Outra pessoa já resolveu esta denúncia.")
            alvo = interaction.guild.get_member(botao.autor)
            if not alvo:
                return await recusar("Esse usuário não está mais no servidor.")
            link = f"https://discord.com/channels/{interaction.guild.id}/{botao.canal}/{botao.msg}"
            # o texto vai junto: a mensagem pode ser apagada antes da votação
            detalhes = f"{link}\n{relatorio.embeds[0].description}"[:900]
            aberto = await self.bot.get_cog("TribunalCog").abrir_caso(interaction, alvo, motivo, detalhes=detalhes)
            if not aberto:
                return
            numero, topico = aberto
            emb = relatorio.embeds[0]
            emb.title = f"Denúncia Resolvida: Caso #{numero}"
            emb.color = embeds.SUCCESS
            emb.add_field(name="Tribunal", value=topico.mention, inline=False)
            emb.set_footer(text=f"@{interaction.user.name}", icon_url=interaction.user.display_avatar.url)
            with texto_original():
                await relatorio.edit(embed=emb, view=None)
            self._relatos.pop(botao.msg, None)
        except discord.HTTPException as e:
            logger.warning("[protecao] abrir caso %s: %s", interaction.guild.id, e)
        finally:
            self._resolvendo.discard(relatorio.id)

    async def resolver(self, interaction: discord.Interaction, botao: BotaoDenuncia) -> None:
        async def recusar(texto: str):
            await interaction.followup.send(embed=embeds.error(texto), ephemeral=True)

        if botao.acao == "tribunal":
            return await self._escolher_motivo(interaction, botao)
        await interaction.response.defer()
        guild, mod = interaction.guild, interaction.user
        rotulo, _, permissao = BotaoDenuncia.ACOES[botao.acao]
        if not getattr(mod.guild_permissions, permissao):
            return await recusar("Você não tem permissão para isso.")
        relatorio = interaction.message
        if relatorio.id in self._resolvendo or relatorio.embeds[0].title != _ABERTA:
            return await recusar("Outra pessoa já resolveu esta denúncia.")
        self._resolvendo.add(relatorio.id)
        try:
            if botao.acao == "apagar":
                canal = guild.get_channel_or_thread(botao.canal)
                if not canal or not canal.permissions_for(mod).manage_messages:
                    return await recusar("Você não pode apagar mensagens naquele canal.")
                if logs := self.bot.get_cog("LoggingCog"):
                    logs.marcar_apagada(botao.msg, mod)
                try:
                    await canal.get_partial_message(botao.msg).delete()
                except discord.NotFound:
                    return await recusar("A mensagem já não existe.")
                except discord.HTTPException:
                    # não apagou: se outra pessoa apagar depois, o log não pode culpar este moderador
                    if logs:
                        logs.desmarcar_apagada(botao.msg)
                    raise
                # a denúncia segue aberta (dá para punir), mas fica marcada
                emb = relatorio.embeds[0]
                emb.add_field(name=f"{trocar('🗑️')} Mensagem apagada por", value=mod.mention, inline=False)
                view = await self._botoes_denuncia(guild.id, botao.canal, botao.msg, botao.autor, sem="apagar")
                with texto_original():
                    await interaction.edit_original_response(embed=emb, view=view)
                return await interaction.followup.send(embed=embeds.success("Mensagem apagada."), ephemeral=True)

            if botao.acao != "ignorar":
                moderacao = self.bot.get_cog("ModeracaoCog")
                alvo = guild.get_member(botao.autor)
                if not moderacao or not alvo:
                    return await recusar("Esse usuário não está mais no servidor.")
                silenciar = botao.acao == "silenciar"
                # as mesmas travas dos comandos: hierarquia e tribunal
                if erro := moderacao._checar_alvo(interaction, alvo, botao.acao, bot_age=silenciar):
                    return await recusar(erro)
                tribunal = self.bot.get_cog("TribunalCog")
                if tribunal and not await tribunal.pode_punir_direto(mod):
                    return await recusar("Com o tribunal ativo, só cargos superiores punem direto.")
                if silenciar:
                    if alvo.guild_permissions.administrator:
                        return await recusar("Administradores não podem receber castigo.")
                    await alvo.timeout(timedelta(hours=1), reason=f"{mod}: denúncia")
                caso = await moderacao._registrar_infracao(
                    str(guild.id), str(alvo.id), str(mod.id), "TIMEOUT" if silenciar else "WARN",
                    "Denúncia por reação", minutos=60 if silenciar else None,
                )
                if caso is None and not silenciar:
                    return await recusar("Não foi possível registrar a advertência.")
                await moderacao._avisar_dm(
                    alvo, guild, "Você foi silenciado(a)" if silenciar else "Advertência recebida", "Denúncia da comunidade",
                    acao="TIMEOUT" if silenciar else "WARN",
                )
                if not silenciar and (automod := self.bot.get_cog("AutoMod")):
                    await automod._check_escalation(guild, alvo, await automod._get_config(str(guild.id)))

            emb = relatorio.embeds[0]
            ignorada = botao.acao == "ignorar"
            emb.title = "Denúncia Ignorada" if ignorada else f"Denúncia Resolvida: {rotulo}"
            emb.color = embeds.NEUTRAL if ignorada else embeds.SUCCESS
            emb.set_footer(text=f"@{mod.name}", icon_url=mod.display_avatar.url)
            emb.timestamp = discord.utils.utcnow()
            with texto_original():
                await interaction.edit_original_response(embed=emb, view=None)
            self._relatos.pop(botao.msg, None)
        except discord.HTTPException as e:
            logger.warning("[protecao] resolver %s: %s", guild.id, e)
            await recusar("O Discord recusou a ação. Confira minhas permissões.")
        finally:
            self._resolvendo.discard(relatorio.id)

    # ═══════════════════════════════════════════════════════
    # Anti-nuke
    # ═══════════════════════════════════════════════════════
    async def _so_dono(self, interaction: discord.Interaction) -> bool:
        # administrador comprometido é justamente a ameaça: só o dono mexe
        if interaction.user.id == interaction.guild.owner_id:
            await interaction.response.defer(ephemeral=True)
            return True
        await interaction.response.send_message(embed=embeds.error("Só o dono do servidor pode usar."), ephemeral=True)
        return False

    @antinuke.command(name="ativar", description="[Admin] Coloca em quarentena quem apagar ou banir em massa. (só o dono)")
    @app_commands.describe(canal="Onde avisar", limite="Ações destrutivas por minuto antes de agir (padrão: 5)")
    @app_commands.check(is_admin_or_poinmod)
    async def antinuke_ativar(
        self, interaction: discord.Interaction, canal: discord.TextChannel,
        limite: app_commands.Range[int, 2, 30] = 5,
    ):
        if not await self._so_dono(interaction):
            return
        cfg = await self._config(interaction.guild.id, "antinuke")
        await self._salvar(interaction.guild.id, "antinuke", {**cfg, "on": True, "canal": str(canal.id), "limite": limite})
        eu = interaction.guild.me.guild_permissions
        faltam = [n for n, tem in (("Gerenciar cargos", eu.manage_roles), ("Expulsar membros", eu.kick_members),
                                   ("Ver registro de auditoria", eu.view_audit_log)) if not tem]
        texto = (f"Ligado: {limite} ações destrutivas em 1 minuto tiram os cargos de quem fez.\n"
                 "Coloque meu cargo **acima** dos cargos da equipe e libere bots de confiança com `/antinuke confiavel`.")
        if faltam:
            texto += f"\n⚠️ Faltam permissões: {', '.join(faltam)}."
        await interaction.followup.send(embed=embeds.success(texto), ephemeral=True)

    @antinuke.command(name="desativar", description="[Admin] Desliga o anti-nuke. (só o dono)")
    @app_commands.check(is_admin_or_poinmod)
    async def antinuke_desativar(self, interaction: discord.Interaction):
        if not await self._so_dono(interaction):
            return
        cfg = await self._config(interaction.guild.id, "antinuke")
        await self._salvar(interaction.guild.id, "antinuke", {**cfg, "on": False})
        await interaction.followup.send(embed=embeds.success("Anti-nuke desligado."), ephemeral=True)

    @antinuke.command(name="confiavel", description="[Admin] Libera (ou volta a vigiar) um membro ou bot. (só o dono)")
    @app_commands.check(is_admin_or_poinmod)
    async def antinuke_confiavel(self, interaction: discord.Interaction, usuario: discord.User):
        if not await self._so_dono(interaction):
            return
        cfg = await self._config(interaction.guild.id, "antinuke")
        lista = set(cfg.get("confiaveis") or [])
        lista ^= {str(usuario.id)}
        await self._salvar(interaction.guild.id, "antinuke", {**cfg, "confiaveis": sorted(lista)})
        estado = "agora é de confiança" if str(usuario.id) in lista else "voltou a ser vigiado"
        await interaction.followup.send(embed=embeds.success(f"{usuario.mention} {estado}."), ephemeral=True)

    @antinuke.command(name="liberar", description="[Admin] Tira da quarentena e devolve os cargos. (só o dono)")
    @app_commands.check(is_admin_or_poinmod)
    async def antinuke_liberar(self, interaction: discord.Interaction, membro: discord.Member):
        if not await self._so_dono(interaction):
            return
        cfg = await self._config(interaction.guild.id, "antinuke")
        quarentena = dict(cfg.get("quarentena") or {})
        cargos = [r for i in quarentena.get(str(membro.id), []) if (r := interaction.guild.get_role(int(i)))]
        if not cargos:
            return await interaction.followup.send(embed=embeds.error("Não há cargos guardados para esse membro."), ephemeral=True)
        try:
            await membro.add_roles(*cargos, reason="Anti-nuke: liberado pelo dono")
        except discord.HTTPException:
            return await interaction.followup.send(
                embed=embeds.error("Não consegui devolver. Confira a posição do meu cargo."), ephemeral=True,
            )
        del quarentena[str(membro.id)]
        await self._salvar(interaction.guild.id, "antinuke", {**cfg, "quarentena": quarentena})
        self._acoes.pop((interaction.guild.id, membro.id), None)
        await interaction.followup.send(embed=embeds.success(
            f"Cargos devolvidos: {' '.join(r.mention for r in cargos)}"), ephemeral=True)

    @commands.Cog.listener()
    async def on_audit_log_entry_create(self, entry: discord.AuditLogEntry):
        if entry.action.name not in _DESTRUTIVAS:
            return
        guild, uid = entry.guild, entry.user_id
        cfg = await self._config(guild.id, "antinuke")
        if not cfg.get("on") or uid in (None, self.bot.user.id, guild.owner_id) or str(uid) in cfg.get("confiaveis", []):
            return
        fila, agora = self._acoes[(guild.id, uid)], time.monotonic()
        fila.append(agora)
        while agora - fila[0] > _JANELA:
            fila.popleft()
        if len(fila) != cfg.get("limite", 5):  # age uma vez por rajada
            return
        await self._conter(guild, uid, cfg)

    async def _conter(self, guild: discord.Guild, uid: int, cfg: dict) -> None:
        membro = guild.get_member(uid)
        tirados, ficaram, resultado = [], [], "Não está mais no servidor"
        if membro:
            try:
                if membro.bot:  # o cargo de um bot não sai: só expulsando
                    await membro.kick(reason="Anti-nuke: ações destrutivas em massa")
                    resultado = "Bot expulso"
                else:
                    for cargo in membro.roles[1:]:
                        (tirados if cargo.is_assignable() else ficaram).append(cargo)
                    if tirados:
                        await membro.remove_roles(*tirados, reason="Anti-nuke: quarentena", atomic=False)
                    resultado = "Em quarentena" if not ficaram else "Quarentena incompleta"
            except discord.HTTPException as e:
                logger.warning("[antinuke] %s %s: %s", guild.id, uid, e)
                ficaram, tirados, resultado = ficaram + tirados, [], "Falhou: confira minhas permissões"
        if tirados:
            guardados = dict(cfg.get("quarentena") or {})
            guardados[str(uid)] = sorted({*guardados.get(str(uid), []), *(str(r.id) for r in tirados)})
            try:
                await self._salvar(guild.id, "antinuke", {**cfg, "quarentena": guardados})
            except Exception as e:
                logger.error("[antinuke] cargos de %s não guardados %s: %s", uid, [r.id for r in tirados], e)

        canal = guild.get_channel(int(cfg.get("canal") or 0))
        if not canal:
            return
        emb = embeds.log("Anti-Nuke Acionado", embeds.ERROR, [
            ("👤", "Usuário", f"<@{uid}>"), ("🆔", "ID", f"`{uid}`"),
            ("🚨", "Motivo", f"{cfg.get('limite', 5)} ações destrutivas em menos de 1 minuto"),
            ("🛡️", "Resultado", resultado),
            ("➖", "Cargos retirados", " ".join(r.mention for r in tirados[:40])),
            ("❌", "Não consegui retirar", " ".join(r.mention for r in ficaram[:40])),
        ], thumb=membro.display_avatar.url if membro else None)
        try:
            with texto_original():  # o ping do dono é intencional
                await canal.send(f"<@{guild.owner_id}>", embed=emb,
                                 allowed_mentions=discord.AllowedMentions(users=[discord.Object(guild.owner_id)]))
        except discord.HTTPException as e:
            logger.warning("[antinuke] aviso %s: %s", guild.id, e)


async def setup(bot):
    await bot.add_cog(Protecao(bot))
