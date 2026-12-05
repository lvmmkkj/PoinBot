<p align="center">
  <img src="static/img/otters/wave.png" width="120" alt="PoinBot">
</p>

<h1 align="center">PoinBot</h1>

<p align="center">
  Bot brasileiro para Discord com níveis, economia, moderação e logs, mais um painel web completo.
</p>

<p align="center">
  <a href="https://poinbot.discloud.dev">Site</a> ·
  <a href="https://poinbot.discloud.dev/comandos">Comandos</a> ·
  <a href="https://poinbot.discloud.dev/docs">Documentação</a>
</p>

---

## Recursos

- **Níveis & XP**: XP por mensagem e por tempo em call, cargos de recompensa por nível, anúncios de level up personalizáveis, card de rank e ranking global.
- **Economia & Loja**: `/daily`, `/trabalhar`, transferências entre membros e loja com itens que entregam cargos.
- **Moderação**: ban, kick, castigo, advertências com histórico e escalonamento automático.
- **AutoMod**: filtros de links, convites, phishing, spam, flood, caps, zalgo e palavras proibidas (inclusive regex).
- **Logs**: mensagens apagadas/editadas, entradas e saídas, cargos, canais, moderação e ghost pings.
- **Utilidades**: AFK, cargo automático na entrada, mensagens de boas-vindas e perfis personalizáveis com página pública.
- **Painel web**: configuração completa pelo navegador com login via Discord.
- **Premium**: pagamento único por servidor via Mercado Pago (Pix).

## Stack

| Parte | Tecnologia |
|---|---|
| Bot | Python 3.11+, [discord.py](https://github.com/Rapptz/discord.py) 2.7 (slash commands + Components V2) |
| Site / painel | Flask + Waitress, Jinja2, CSS e JS puros |
| Banco de dados | [Supabase](https://supabase.com) (PostgreSQL + funções RPC) |
| Imagens | Pillow (cards de rank e perfil) |
| Hospedagem | [Discloud](https://discloud.com) |

## Estrutura

```
main.py              # ponto de entrada: sobe o bot e o servidor web
bot/                 # núcleo: bootstrap, rotas web, OAuth, API interna, erros
cogs/                # comandos e eventos, separados por área
  commands/          #   perfil, ranking, administração de XP
  config/            #   /setup, painel, logs, cargo automático, bloqueios
  leveling/          #   XP por chat e voz, recompensas
  moderation/        #   moderação e AutoMod
  utility/           #   AFK, ajuda, informações
shared/              # constantes e acesso ao banco
utils/               # checks, helpers e geração de imagens
templates/           # páginas do site e do painel
static/              # CSS, JS e imagens
scripts/             # migração SQL, checagem do banco e preflight
```

## Rodando localmente

1. Crie uma aplicação em <https://discord.com/developers/applications>, ative o bot e copie o token, o Client ID e o Client Secret.
2. Crie um projeto no Supabase e rode `scripts/migrate.sql` no SQL Editor.
3. Instale as dependências:

   ```bash
   python -m venv .venv
   .venv\Scripts\activate        # Linux/macOS: source .venv/bin/activate
   pip install -r requirements.txt
   ```

4. Copie `.env.example` para `.env` e preencha as variáveis (cada uma está comentada no arquivo).
5. Verifique a configuração e inicie:

   ```bash
   python scripts/preflight.py
   python main.py
   ```

O site sobe em `http://localhost:8080` (porta definida por `PORT`). Para o login com Discord funcionar localmente, adicione `http://localhost:8080/auth/discord/callback` aos redirects da aplicação e use esse valor em `DISCORD_REDIRECT_URI`.

## Observações

- **Fontes e decorações**: as fontes proprietárias usadas nos cards e as decorações de avatar não estão no repositório. Sem elas, os cards usam fontes livres de fallback e as decorações simplesmente não aparecem.
- **Segredos**: nunca envie o `.env`. Webhooks de pagamento e de votos são validados por assinatura; configure os segredos correspondentes antes de expor o site.

## Licença

Todos os direitos reservados. O código está público para consulta e aprendizado; para reutilizá-lo, entre em contato pelo servidor de suporte.
