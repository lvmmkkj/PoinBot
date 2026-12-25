# cogs/premium.py
"""Sistema de premium via Mercado Pago (Pagamento Único)."""
import logging
import os
import time
import urllib.parse
import uuid
from datetime import datetime, timezone

import aiohttp
import discord
from discord import app_commands
from discord.ext import commands

from utils.checks import is_admin_or_poinmod
from shared.constants import PREMIUM_PRICE
from shared.cache import xp_cooldowns
from shared.shop_service import ler_data
from shared.supabase_client import vitalicio

logger = logging.getLogger(__name__)


def _disable_non_link_children(view: discord.ui.View) -> None:
    for child in view.children:
        if isinstance(child, discord.ui.Button) and child.style != discord.ButtonStyle.link:
            try:
                child.disabled = True
            except Exception:
                pass


class PremiumView(discord.ui.View):
    def __init__(self, bot, external_ref, guild_id, user_id,
                  init_point, criado_em=None, lang=None):
        super().__init__(timeout=1800)
        self.bot = bot
        self.external_ref = external_ref
        self.guild_id = guild_id
        self.user_id = user_id
        self.criado_em = criado_em or time.time()
        self.mp_token = os.getenv("MP_ACCESS_TOKEN")

        self.add_item(discord.ui.Button(
            label="Pagar no navegador",
            style=discord.ButtonStyle.link,
            url=init_point,
            emoji="<:y_site:1585486273995481158>",
        ))

        self.verify_btn = discord.ui.Button(
            label="Verificar pagamento",
            style=discord.ButtonStyle.green,
            emoji="🔄",
            custom_id="premium_verify",
        )
        self.verify_btn.callback = self._verify_callback
        self.add_item(self.verify_btn)

    async def _verify_callback(self, interaction: discord.Interaction):
        if str(interaction.user.id) != str(self.user_id):
            return await interaction.response.send_message(
                "<:negative:1566274395603738634> Este botão é de outra pessoa. Use `/premium comprar` pra gerar o seu.",
                ephemeral=True,
            )

        await interaction.response.defer(ephemeral=True)

        chave_rl = f"mpv:{self.external_ref}:{self.user_id}"
        agora = time.time()
        if agora - xp_cooldowns.get(chave_rl, 0) < 8:
            return await interaction.followup.send(
                "<:y_tempo:1585488774459039787> Calma aí! Aguarde alguns segundos antes de verificar de novo.",
                ephemeral=True,
            )
        xp_cooldowns.set(chave_rl, agora)

        # O webhook do Mercado Pago pode ter ativado o premium antes do clique
        try:
            if vitalicio(await self.bot.db.get_premium_status(str(self.guild_id))):
                _disable_non_link_children(self)
                try:
                    if interaction.message:
                        await interaction.message.edit(view=self)
                except discord.HTTPException:
                    pass
                return await interaction.followup.send(
                    "<:y_festa:1585488798400122950> **Pagamento confirmado!** O Premium deste servidor já está ativo.",
                    ephemeral=True,
                )
        except Exception as e:
            logger.warning("[PREMIUM] checagem prévia falhou guild=%s: %s", self.guild_id, e)

        payment_info = await self._buscar_pagamento()
        if not payment_info:
            return await interaction.followup.send(
                "<:y_tempo:1585488774459039787> **Pagamento não identificado.**\n\n"
                "> Aguarde alguns segundos e clique em **Verificar pagamento** novamente.\n"
                "> Se já pagou, confirme que o pagamento foi feito **por este link**.",
                ephemeral=True,
            )

        payment_id = str(payment_info.get("id"))
        try:
            await self._registrar_pagamento(payment_id, payment_info)
        except Exception as e:
            logger.exception(
                "[PREMIUM] registrar_pagamento falhou payment=%s: %s",
                payment_id, e,
            )
            return await interaction.followup.send(
                "<:warning:1566274393787731978> Este pagamento já foi usado ou houve um erro ao registrá-lo.\n"
                "> Se acha que é engano, contate o suporte.",
                ephemeral=True,
            )

        try:
            if vitalicio(await self.bot.db.get_premium_status(self.guild_id)):
                return await interaction.followup.send(
                    "<:warning:1566274393787731978> Este servidor já possui Premium Vitalício ativo!",
                    ephemeral=True,
                )

            await self.bot.db.set_premium(self.guild_id, {
                "status": True,
                "user_id": self.user_id,
                "payment_id": payment_id,
            })
        except Exception as e:
            logger.exception(
                "[PREMIUM] set_premium falhou guild=%s payment=%s: %s",
                self.guild_id, payment_id, e,
            )
            # Libera o registro para o botão poder tentar de novo com o mesmo pagamento
            try:
                await self.bot.db._run(
                    lambda: self.bot.supabase.table("premium_payments")
                    .delete().eq("payment_id", payment_id).execute()
                )
            except Exception as e2:
                logger.exception("[PREMIUM] não liberou o pagamento %s: %s", payment_id, e2)
            return await interaction.followup.send(
                "<:negative:1566274395603738634> Não foi possível ativar o premium agora.\n"
                "> Seu pagamento está salvo: clique em **Verificar pagamento** de novo em instantes. "
                f"Se continuar, contate o suporte com o ID `{payment_id}`.",
                ephemeral=True,
            )

        _disable_non_link_children(self)
        try:
            if interaction.message:
                await interaction.message.edit(view=self)
        except Exception:
            pass

        desc = (
            f"**Servidor:** {interaction.guild.name}\n"
            f"O Premium é **Vitalício** e já está ativo!\n\n"
            f"💡 Use `/painel` para configurar os recursos premium!"
        )
        emb = discord.Embed(
            title="<:y_festa:1585488798400122950> Premium Ativado!",
            description=desc,
            color=0x57F287,
        )
        await interaction.followup.send(embed=emb, ephemeral=True)

        try:
            user = await self.bot.fetch_user(int(self.user_id))
            desc_dm = (
                f"**Servidor:** {interaction.guild.name}\n"
                f"O Premium é **Vitalício**!\n\n"
                f"💡 Use `/painel` para configurar os recursos premium!"
            )
            await user.send(embed=discord.Embed(
                title="<:y_festa:1585488798400122950> Premium Ativado (Vitalício)!",
                description=desc_dm,
                color=0x57F287,
            ))
        except Exception as e:
            logger.info("[PREMIUM DM] falhou user=%s: %s", self.user_id, e)

    async def _buscar_pagamento(self):
        headers = {"Authorization": f"Bearer {self.mp_token}"}
        try:
            async with aiohttp.ClientSession() as session:
                url = (
                    f"https://api.mercadopago.com/v1/payments/search"
                    f"?sort=date_created&criteria=desc&limit=200"
                    f"&external_reference={self.external_ref}"
                )
                async with session.get(
                    url, headers=headers,
                    timeout=aiohttp.ClientTimeout(total=10),
                ) as r:
                    if r.status != 200:
                        return None
                    data = await r.json()

            for p in data.get("results", []):
                if p.get("status") != "approved":
                    continue
                try:
                    if float(p.get("transaction_amount") or 0) + 0.01 < float(PREMIUM_PRICE):
                        continue
                except (TypeError, ValueError):
                    continue
                ext_match = (
                    str(p.get("external_reference") or "") == str(self.external_ref)
                )
                meta = p.get("metadata") or {}
                add_info = p.get("additional_info") or {}
                merged = {**add_info, **meta}
                meta_match = (
                    str(merged.get("guild_id") or "") == str(self.guild_id)
                )

                if not (ext_match or meta_match):
                    continue

                date_created = p.get("date_created")
                if date_created:
                    try:
                        dt_pag = datetime.fromisoformat(
                            str(date_created).replace("Z", "+00:00")
                        )
                        if dt_pag.timestamp() < (self.criado_em - 30):
                            continue
                    except Exception:
                        pass

                payment_id = str(p.get("id"))
                if await self._pagamento_ja_usado(payment_id):
                    continue
                return p
        except Exception as e:
            logger.exception("[PREMIUM MP verify] erro ao buscar pagamento: %s", e)
        return None

    async def _pagamento_ja_usado(self, payment_id: str) -> bool:
        """Retorna True se o pagamento já foi usado.

        Em caso de erro de DB, retorna False (libera o pagamento) para
        não bloquear o usuário permanentemente por um erro transitório.
        """
        try:
            res = await self.bot.db._run(
                lambda: self.bot.supabase.table("premium_payments")
                .select("payment_id").eq("payment_id", payment_id).execute()
            )
            return bool(res.data)
        except Exception as e:
            logger.warning(
                "[PREMIUM MP verify] erro ao checar duplicata payment=%s: %s",
                payment_id, e,
            )
            return False

    async def _registrar_pagamento(self, payment_id: str, payment_info: dict) -> None:
        amount = payment_info.get("transaction_amount")
        await self.bot.db._run(
            lambda: self.bot.supabase.table("premium_payments").insert({
                "payment_id": payment_id,
                "guild_id": str(self.guild_id),
                "user_id": str(self.user_id),
                "amount": float(amount) if amount is not None else None,
                "external_reference": self.external_ref,
                "created_at": datetime.now(timezone.utc).isoformat(),
            }).execute(),
        )


class PremiumCommands(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.db = bot.db
        self.mp_token = os.getenv("MP_ACCESS_TOKEN")
        self.base_url = (os.getenv("BASE_URL") or "").rstrip("/")

    group = app_commands.Group(name="premium", description="Sistema premium")

    async def _criar_preferencia(self, gid: str, gname: str, uid: str) -> dict | None:
        ext_ref = f"poin_{gid}_{uuid.uuid4().hex[:12]}"

        payload = {
            "items": [{
                "title": f"Poin Premium — {gname} (Vitalício)",
                "quantity": 1,
                "unit_price": float(PREMIUM_PRICE),
                "currency_id": "BRL",
            }],
            "external_reference": ext_ref,
            "metadata": {
                "guild_id": gid, "guild_name": gname,
                "user_id": uid,
            },
            "back_urls": {
                "success": f"{self.base_url}/premium/sucesso?ref={ext_ref}" if self.base_url else "https://poin.yngs.dev",
                "failure": f"{self.base_url}/premium?erro=1" if self.base_url else "https://poin.yngs.dev",
                "pending": f"{self.base_url}/premium/sucesso?ref={ext_ref}" if self.base_url else "https://poin.yngs.dev",
            },
            "auto_return": "approved",
        }
        if self.base_url:
            payload["notification_url"] = f"{self.base_url}/webhook/mercadopago"

        headers = {
            "Authorization": f"Bearer {self.mp_token}",
            "Content-Type": "application/json",
        }

        try:
            async with aiohttp.ClientSession() as session:
                async with session.post(
                    "https://api.mercadopago.com/checkout/preferences",
                    json=payload, headers=headers,
                    timeout=aiohttp.ClientTimeout(total=15),
                ) as r:
                    if r.status != 201:
                        body = await r.text()
                        logger.error(
                            "[PREMIUM MP] status %s: %s", r.status, body[:300],
                        )
                        return None
                    data = await r.json()
        except Exception as e:
            logger.exception("[PREMIUM MP] erro ao criar preferência: %s", e)
            return None

        return {"init_point": data.get("init_point"), "external_ref": ext_ref}

    @group.command(
        name="comprar",
        description="[Admin] Gera o link de pagamento vitalício.",
    )
    @app_commands.check(is_admin_or_poinmod)
    @app_commands.checks.cooldown(1, 30.0, key=lambda i: i.guild_id)
    async def comprar(self, interaction: discord.Interaction):
        if not interaction.guild:
            return await interaction.response.send_message(
                "<:negative:1566274395603738634> Só em servidores.", ephemeral=True,
            )

        await interaction.response.defer(ephemeral=True)
        if vitalicio(await self.db.get_premium_status(str(interaction.guild.id))):
            return await interaction.followup.send(
                "<:positive:1566274397466009691> Este servidor já possui o **Premium Vitalício** ativo!",
                ephemeral=True,
            )

        gid, gname = str(interaction.guild.id), interaction.guild.name
        uid = str(interaction.user.id)

        resultado = await self._criar_preferencia(gid, gname, uid)
        if not resultado:
            return await interaction.followup.send(
                "<:negative:1566274395603738634> Erro ao gerar pagamento. Tente novamente.", ephemeral=True,
            )

        init_point = resultado["init_point"]
        encoded = urllib.parse.quote(init_point, safe="")
        qr_url = f"https://api.qrserver.com/v1/create-qr-code/?size=250x250&data={encoded}"

        emb = discord.Embed(
            title="<:y_parceiro:1585486266441662474> Poin Premium",
            description=(
                f"**Servidor:** {gname}\n"
                f"**Duração:** Vitalício\n"
                f"💳 **Valor:** R$ {f'{PREMIUM_PRICE:.2f}'.replace('.', ',')}\n\n"
                f"Após pagar, clique em **Verificar pagamento**."
            ),
            color=0x009EE3,
        )
        emb.set_image(url=qr_url)
        emb.set_footer(text="Pagamento via Mercado Pago · Pix, Cartão ou Boleto")

        view = PremiumView(
            self.bot, resultado["external_ref"], gid, uid, init_point,
            criado_em=time.time(),
        )
        await interaction.followup.send(embed=emb, view=view, ephemeral=True)

    @group.command(
        name="status",
        description="[Todos] Verifica o status premium do servidor.",
    )
    async def status(self, interaction: discord.Interaction):
        if not interaction.guild:
            return await interaction.response.send_message(
                "<:negative:1566274395603738634> Só em servidores.", ephemeral=True,
            )

        gid = str(interaction.guild.id)
        ativo = await self.db.is_premium(gid)
        if not ativo:
            emb = discord.Embed(
                title="<:y_gema:1585488812648173610> Premium Inativo",
                description=(
                    "Este servidor **não tem premium ativo**.\n\n"
                    "Ative com `/premium comprar` pra desbloquear:\n"
                    "• Multiplicadores de XP\n"
                    "• Sistema de XP por Voz\n"
                    "• Personalização de perfil\n"
                    "• Loja avançada: até 200 itens, categorias, requisitos e prêmios"
                ),
                color=0xED4245,
            )
            return await interaction.response.send_message(embed=emb, ephemeral=True)

        info = await self.db.get_premium_info(gid)
        comprador = info.get("user_id") if info else None
        expira = ler_data(info.get("expires_at")) if info else None
        tipo = f"Temporário, expira <t:{int(expira.timestamp())}:R>" if expira else "Vitalício"

        desc = (
            f"**Servidor:** {interaction.guild.name}\n"
            f"**Tipo:** {tipo}\n"
            + (f"**Comprador:** <@{comprador}>" if comprador else "")
        )
        emb = discord.Embed(
            title="<:y_gema:1585488812648173610> Premium Ativo",
            description=desc, color=0x57F287,
        )
        await interaction.response.send_message(embed=emb, ephemeral=True)

    async def cog_app_command_error(self, interaction, error):
        original = getattr(error, "original", error)

        async def _avisar(texto: str):
            try:
                if interaction.response.is_done():
                    await interaction.followup.send(texto, ephemeral=True)
                else:
                    await interaction.response.send_message(texto, ephemeral=True)
            except discord.HTTPException:
                pass

        if isinstance(original, app_commands.CheckFailure):
            return await _avisar(
                "<:negative:1566274395603738634> Eita, você **não tem permissão** pra isso, bb!\n"
                "> Só pra **Admins** ou quem tem o cargo **PoinMod** 💕"
            )

        if isinstance(original, app_commands.CommandOnCooldown):
            return await _avisar(
                f"<:y_tempo:1585488774459039787> Calma aí! Tente novamente em {original.retry_after:.1f}s."
            )

        await _avisar("<:negative:1566274395603738634> Ops! Algo deu errado... A equipe já foi notificada.")
        cmd = interaction.command.name if interaction.command else "?"
        logger.exception(
            "Cog: PremiumCommands | Cmd: /%s | User: %s | Guild: %s | %s",
            cmd,
            interaction.user.id,
            interaction.guild.id if interaction.guild else "DM",
            original,
        )


async def setup(bot):
    await bot.add_cog(PremiumCommands(bot))