# bot/docs_data.py
"""Documentação oficial do Poin — PT-BR."""

DOCS_DB = {
    "inicio": {
        "title": "Documentação Oficial",
        "icon": "🦦",
        "content": """
Bem-vindo à documentação oficial do **Poin**, a lontra mais inteligente e fofinha do Discord.

O Poin foi desenvolvido para transformar a sua comunidade em um ambiente altamente engajado, contando com um sistema robusto de níveis, economia dinâmica, rastreamento de voz, AutoMod inteligente e ferramentas administrativas modernas.

### 🚀 Começando Rápido

Se você acabou de adicionar o bot, siga estes passos para configurar tudo em menos de 2 minutos:

1. **Adicione o bot:** Certifique-se de que o cargo do **Poin** está no topo da hierarquia do seu servidor.
2. **Configure os Logs:** Use o comando `/logs` para criar canais de auditoria (moderação, mensagens, membros).
3. **Painel de Controle:** Use `/painel` no Discord ou acesse o novo **Dashboard Web** no nosso site para ajustar XP, economia, AutoMod e muito mais.

> **💡 Dica de Ouro:** O Poin é 100% baseado em *Slash Commands* (`/`). Digite `/` no chat do seu servidor para ver todos os comandos disponíveis.
        """,
    },
    "primeiros-passos": {
        "title": "Primeiros Passos",
        "icon": "⚡",
        "content": """
Para que o bot funcione perfeitamente no seu servidor, siga este guia básico de configuração.

### 1. Permissões Essenciais
O Poin precisa de permissões para gerenciar cargos, enviar mensagens e moderar membros. O ideal é dar a permissão de **Administrador** (já inclusa no link de convite) ou garantir que o cargo do bot esteja acima dos cargos dos membros.

### 2. Configuração Inicial Rápida
Recomendamos que você faça a configuração inicial usando o nosso assistente automático:
- Digite `/setup` no chat. O bot vai criar cargos de nível, canais de log e configurar o básico para você.
- Ou use o painel interativo `/painel` para ajustar cada detalhe manualmente.

### 3. Canais de Log
Mantenha seu servidor seguro e auditável configurando os logs. Use `/logs` e defina onde o bot enviará avisos de:

- Punições (Bans, Kicks, Warnings).
- Mensagens apagadas e editadas.
- Entradas e saídas de membros.
- Ações do AutoMod.
        """,
    },
    "moderacao": {
        "title": "Moderação & AutoMod",
        "icon": "🛡️",
        "content": """
Mantenha a ordem no servidor com comandos rápidos e eficientes. O Poin respeita rigorosamente a hierarquia de cargos: **você não pode punir alguém com cargo maior ou igual ao seu.**

### AutoMod
O Poin conta com um sistema automático de segurança para proteger seu servidor contra links maliciosos, spam e phishing. Você pode configurar as regras de punição automáticas diretamente pelo **Dashboard Web** (aba AutoMod).

---

### /banir e /desbanir
Bane permanentemente um membro do servidor ou remove o banimento de um usuário pelo ID.

| Argumento | Tipo | Obrigatório | Descrição |
| :--- | :--- | :---: | :--- |
| `membro/user_id` | Membro/Texto | ✅ | O alvo da punição ou o ID do banido. |
| `motivo` | Texto | ❌ | Motivo registrado nos logs. |

---

### /expulsar
Expulsa um membro do servidor (ele pode voltar por convite).

| Argumento | Tipo | Obrigatório | Descrição |
| :--- | :--- | :---: | :--- |
| `membro` | Membro | ✅ | Quem será expulso. |
| `motivo` | Texto | ❌ | Motivo registrado nos logs. |

---

### /silenciar e /desilenciar
Aplica ou remove um timeout (castigo temporário). O membro não pode falar, reagir ou entrar em calls.

| Argumento | Tipo | Obrigatório | Descrição |
| :--- | :--- | :---: | :--- |
| `membro` | Membro | ✅ | Quem será silenciado/liberado. |
| `minutos` | Número | ✅ | Duração do castigo (Máx: 40320 min). |
| `motivo` | Texto | ❌ | Motivo do castigo. |

---

### /advertir e /advertencias
Aplica uma advertência formal (warn) e envia uma DM ao membro, ou mostra o histórico de advertências de um usuário.

| Argumento | Tipo | Obrigatório | Descrição |
| :--- | :--- | :---: | :--- |
| `membro` | Membro | ✅ | O alvo da advertência/consulta. |
| `motivo` | Texto | ✅ | Descrição clara do ocorrido (Apenas para /advertir). |

---

### /remover-infracao
Remove uma infração (Warn, Kick, Ban) do banco de dados usando o ID numérico dela.

| Argumento | Tipo | Obrigatório | Descrição |
| :--- | :--- | :---: | :--- |
| `id_infracao` | Número | ✅ | O ID da infração mostrada no histórico. |

---

### /limpar
Apaga mensagens do canal em massa. Pode filtrar por autor.

| Argumento | Tipo | Obrigatório | Descrição |
| :--- | :--- | :---: | :--- |
| `quantidade` | Número | ✅ | De 1 a 100 mensagens. |
| `usuario` | Membro | ❌ | Se informado, apaga só as mensagens deste usuário. |

---

### /canal
Ações no canal atual.

| Argumento | Tipo | Obrigatório | Descrição |
| :--- | :--- | :---: | :--- |
| `acao` | Escolha | ✅ | Bloquear, Desbloquear ou Modo lento. |
| `segundos` | Número | ❌ | Só para Modo lento. 0 desliga, máx 21600 (6h). |

---

### 🚨 Ações em Massa
Punições aplicadas a vários usuários de uma só vez (requer IDs separados por vírgula).

- **/massa** `acao:` `membros:` `motivo:` `minutos:` `cargo:` — Banir, Expulsar, Silenciar, Dar cargo ou Tirar cargo de vários membros.

---

### ⚖️ Tribunal
Denúncias decididas no voto pela staff. Configure em **Painel → Tribunal**.

- **/denunciar** `membro:` `motivo:` `provas:` `detalhes:` — Abre um tópico no fórum para a staff votar em Punir ou Absolver.
- Ao atingir os votos do motivo, o Poin aplica a punição e fecha o tópico. Sem decisão no prazo, o caso expira.
- Com o tribunal ativo, `/banir`, `/expulsar`, `/silenciar`, `/advertir` e `/massa` ficam liberados só para cargos superiores.

---

### /historico-staff
Mostra o histórico de ações de moderação que um staff aplicou.

| Argumento | Tipo | Obrigatório | Descrição |
| :--- | :--- | :---: | :--- |
| `staff` | Membro | ✅ | O moderador a ser auditado. |

        """,
    },
    "economia": {
        "title": "Economia & Loja",
        "icon": "💰",
        "content": """
O Poin possui um sistema de economia completo para recompensar a atividade e o engajamento dos seus membros!

### /saldo
Verifica quantas moedas você tem no servidor, a sua sequência do daily e o multiplicador do seu cargo.

### /daily
Resgata a recompensa diária. Quem resgata vários dias seguidos ganha um bônus que cresce a cada dia (por padrão +10% por dia, até +100%). Se pular um dia, a sequência volta para 1.

### /trabalhar
Trabalha e ganha um valor sorteado entre o mínimo e o máximo que o servidor definiu. As frases do trabalho também podem ser personalizadas.

### /missoes
Mostra as suas 3 missões do dia e as 2 da semana (que valem 5x), com o progresso. Elas contam sozinhas (mensagens que valem XP, respostas, mini-games, trabalho e tempo em call) e pagam moedas e 50 XP na hora. As do dia trocam à meia-noite e as da semana, na segunda-feira, no horário de Brasília. O servidor define as moedas por missão em Economia, no painel do site (vêm desligadas; coloque um valor para ligar).

### /pagar
Transfere moedas para outro membro. O servidor define a taxa (padrão 5%; pode ser 0).

| Argumento | Tipo | Obrigatório | Descrição |
| :--- | :--- | :---: | :--- |
| `membro` | Membro | ✅ | Quem vai receber. |
| `valor` | Número | ✅ | Quantidade de moedas a enviar. |

### Moedas pela atividade
O servidor pode dar moedas ao subir de nível (valor × nível alcançado) e por minuto em call (segue as regras do XP por voz). Cargos podem ter multiplicador: quem tem o cargo ganha mais em tudo isso. Se a pessoa tiver mais de um, vale o maior.

---

### 🛒 Loja do Servidor
Os administradores montam a loja pelo **Dashboard Web**. Cada item pode:

- entregar um cargo para sempre ou por um tempo (o bot tira sozinho quando vence; comprar de novo soma o tempo);
- pedir um nível mínimo;
- ter limite de compras por pessoa e estoque;
- entrar em promoção com data de início e fim;
- avisar a staff num canal quando alguém compra (bom para itens entregues à mão).

- **/loja** — Abre o menu da loja.
- **/inventario** — Mostra o que você comprou e quando cada cargo temporário vence.

---

### Painel da economia
No **Dashboard Web**, em Economia & Loja:

- **Ganhos:** valores do daily, trabalho, taxa, moedas por nível e por call, multiplicadores.
- **Membros:** busca, saldo de cada um, dar ou tirar moedas com motivo e zerar a economia.
- **Extrato:** gráfico de moedas que entraram e saíram nos últimos 30 dias e todas as transações, com filtro por membro e tipo.

### Página pública
O servidor pode publicar a economia em `poin.yngs.dev/servidor/<id>/economia`, com o ranking de quem tem mais moedas e os itens da loja. Cada membro escolhe se mostra a própria carteira no perfil público.
""",
    },
    "niveis-xp": {
        "title": "Níveis, XP & Perfil",
        "icon": "📊",
        "content": """
O coração do Poin. Recompense seus membros por participarem ativamente do servidor.

### /perfil ver
Mostra o perfil completo de um membro em formato de embed (nível, XP, ranking, badges).

### /perfil rank
Gera o card visual do seu rank em formato de imagem (PNG) altamente personalizável.

> **💎 Premium:** Se você é o comprador do Premium no servidor, o card usa suas cores, fonte, moldura e fundo personalizados automaticamente. Para alterar, use os comandos abaixo (ou o Dashboard Web).

### Comandos de Personalização (Premium)
- `/perfil bio` — Altera sua biografia.
- `/perfil badge` — Escolhe até 3 insígnias para exibir.
- `/perfil cor` — Altera a cor principal do card (ex: `#FF5733`).
- `/perfil fonte` — Altera a fonte do texto no card.
- `/perfil moldura` — Adiciona uma moldura estilizada no avatar.
- `/perfil opacidade` — Muda a transparência do plano de fundo.
- `/perfil plano-de-fundo` — Define uma imagem de fundo (galeria ou URL própria).
- `/perfil resetar` — Volta cor, fundo, opacidade, fonte e moldura para o padrão (bio e insígnias ficam).
- `/perfil site` — Links para editar o card e o perfil global pelo site.

> Toda mudança visual mostra uma **prévia do card** com os botões **Salvar** e **Cancelar**: nada muda até você confirmar.
> O **perfil global** (página pública com links, URL personalizada, fonte, animação e cursor) é editado só pelo site.

---

### /conquistas
Mostra as conquistas de um membro neste servidor: as desbloqueadas (✅) e o progresso das que faltam. Elas são ganhas automaticamente por nível, mensagens, horas em call, dias de sequência e vitórias em mini-games, e o Poin avisa no chat quando alguém desbloqueia uma. Também aparecem na página pública do perfil.

| Argumento | Tipo | Obrigatório | Descrição |
| :--- | :--- | :---: | :--- |
| `membro` | Usuário | ❌ | De quem ver (padrão: você) |

---

### /prestigio
No nível definido pelo servidor (`/config prestigio`), a pessoa volta ao nível 0 e ganha um emblema ⭐ permanente, que aparece no ranking. Moedas, conquistas, cargos e XP da temporada continuam.

### /ranking
Mostra o ranking dos membros mais ativos do servidor (Top 10).

| Argumento | Tipo | Obrigatório | Descrição |
| :--- | :--- | :---: | :--- |
| `tipo` | Escolha | ❌ | Chat · Voz (Premium) · Semanal · Temporada · Global |

**Temporada** soma o XP ganho no mês e zera no dia 1º (o nível não muda). O Poin guarda o top 3 e anuncia os campeões no canal de level up, se o servidor tiver um definido.

---

### ⚙️ Comandos de Administração (XP)
Estes comandos pertencem ao grupo `/xp` e exigem permissão de Admin ou PoinMod.

- **/xp definir-nivel** `membro:` `nivel:` — Define manualmente o nível exato de um membro e ajusta o XP para o começo desse nível.
- **/xp adicionar** e **/xp remover** `membro:` `quantidade:` — Dá ou tira XP de um membro.
- **/xp resetar** `membro:` `confirmar:` — Reseta o XP de um membro. Se deixar o membro vazio e colocar `confirmar:True`, reseta o servidor **inteiro** (irreversível).
- **/xp importar** `arquivo:` — Traz os níveis de outro bot. Sem arquivo, lê o ranking do MEE6, que precisa estar público. Para outros bots, envie um CSV ou JSON com `user_id` e `level`. Mostra uma prévia, e ninguém perde XP.

---

### 🌐 Perfil Público (Bio-link)
Compartilhe seu perfil com o mundo! Através do **Dashboard Web**, você pode gerar o seu link exclusivo (ex: `poin.yngs.dev/perfil/seu-nome`) e personalizar sua página pública com suas cores e conquistas. *(Exclusivo para o comprador do Premium no servidor)*.
        """,
    },
    "configuracoes": {
        "title": "Configurações & Web",
        "icon": "⚙️",
        "content": """
Aqui você encontra como configurar todos os recursos do **Poin**.

### 🎛️ Dashboard Web
A forma mais moderna e visual de configurar o bot! Acesse o site para gerenciar seus servidores. Pelo Dashboard, você pode:
- Criar a **Embed de Level Up** (com autor, thumbnail, imagem, fields, etc).
- Editar o **Perfil Público** (exclusivo Premium).
- Ver **Gráficos** de atividade, economia e níveis.
- Configurar o **AutoMod**, Logs e a **Loja de Economia**.

---

### /painel
O painel interativo no Discord. Ele abre um menu com botões onde você pode alterar as configurações básicas de XP, cooldowns, cargos de nível, multiplicadores e sistema de voz.

### /setup
Cria automaticamente cargos padrão, canais de logs e configurações base para o seu servidor. Ideal para quem está começando.

### /logs
Configure os canais de auditoria do servidor. Você pode separar os logs por categoria:
- 🛡️ Moderação · ✏️ Mensagens · 👥 Membros · ⚙️ Servidor · 📊 Níveis · 🔊 Voz

### /niveis xp e /niveis cooldown
- `/niveis xp` `minimo:` `maximo:` — Define a quantidade de XP dada por mensagem.
- `/niveis cooldown` `segundos:` — Tempo de espera entre mensagens que dão XP.

### /niveis visual
Configura o visual do anúncio de level up.
- `estilo:` Escolha entre Moderno (Components V2), Embed Clássico ou Texto Puro.
- `cor:` Define a cor em HEX.
- `imagem:` URL de uma imagem de fundo (banner).
- `mostrar_avatar:` Se deve mostrar o avatar do usuário no anúncio.

### /niveis mensagem
Abre um Modal para você digitar o **Título** e a **Mensagem** customizada do level up (variáveis: `{mention}`, `{username}`, `{display_name}`, `{level}`, `{xp}`, `{server}`, `{membros}`, `{avatar}`). Autor, thumbnail, rodapé e campos ficam em `/painel` → Mensagens.

### /autorole
Define o cargo automático que todos ganham ao entrar.
- `/autorole acao:Definir cargo:@Cargo` · `acao:Remover` · `acao:Ver`

### /listanegra
Abre o painel visual para bloquear XP para membros com cargos específicos (ex: @Muted, @Bot) ou em canais específicos.

### /travas
Bloqueie ou libere comandos por **canal** e por **cargo**, cada um em blacklist (bloqueia os listados) ou whitelist (só os listados). Gerencie pelo `/travas painel`, pelo site (Painel → Travas) ou por subcomandos como `/travas adicionar` e `/travas cargo adicionar`. Um cargo em whitelist libera os comandos listados até em canais travados. O cargo PoinMod é o escolhido no painel (Moderação) ou qualquer cargo chamado "PoinMod".

### /config temporada, /config prestigio e /config destaques
Também ficam no painel do site, em **XP & Níveis**.
- **temporada** `cargo:` — Cargo que passa para o top 3 a cada temporada.
- **prestigio** `nivel:` — Nível para usar `/prestigio` (0 desliga).
- **destaques** `canal:` `minimo:` — Mensagens com muitas ⭐ vão para o canal e rendem 50 XP ao autor. Mensagens de canais restritos ficam de fora.

### /sorteio
Sorteios com botão, prazo e nível mínimo: `/sorteio criar`, `/sorteio encerrar` e `/sorteio refazer`.

### /config ver e /config resetar
Mostram ou resetam toda a configuração atual do servidor (XP, cooldown, boosters, etc). Ação irreversível.
        """,
    },
    "utilidades": {
        "title": "Utilidades",
        "icon": "🛠️",
        "content": """
Comandos gerais para consultar informações e facilitar o dia a dia.

> **Nota:** Todos os comandos de informação agora estão agrupados sob o comando `/info`.

### /info bot
Mostra informações técnicas do bot (ping, uptime, servidores, memória).

### /info usuario
Mostra informações detalhadas de um usuário (ID, datas, cargos, nível, XP).

### /info servidor
Mostra informações do servidor atual (dono, criação, boosts, canais, emojis).

### /info avatar
Mostra o avatar de um usuário em alta resolução (1024x1024) com link de download.

### /info emoji
Mostra detalhes e link de download de um emoji customizado.

### /info suporte e /info convite
Receba o link do servidor oficial de suporte ou o link para adicionar o Poin em outros servidores.

### /info votar
Recebe o link para votar no bot no top.gg e ganhar recompensas.

---

### /ajuda
Abre a central de ajuda interativa no Discord com menus e botões.
Se você quiser ajuda específica, use `/ajuda comando: banir`.

### /afk
Marca você como ausente. O bot responderá automaticamente se te marcarem.
- `/afk motivo: Estudando` ou `/afk todos_os_servidores: True`

### /bug
Reporta um bug direto para a equipe de desenvolvimento.

### 💬 Assistente na DM
Mande uma mensagem no privado do Poin para **enviar uma sugestão**, **reportar um bug** ou pegar o convite do servidor de suporte, o link para adicionar o bot e o site.

### /testar-entrada
**[Admin]** Simula a mensagem de boas-vindas no canal atual para você testar como ela fica.
        """,
    },
    "diversao": {
        "title": "Diversão",
        "icon": "🎉",
        "content": """
Um extra para animar o chat. Só os mini-games (`/jogo`) dão XP; o resto não mexe em XP nem moedas.

### Memes
- **/aura** `membro:` — A aura do dia, de -1.000 a +10.000.
- **/mog** `membro:` — Duelo de aura: quem está mogando quem.
- **/medidor** `tipo:` `membro:` — Sigma, rizz, gado, NPC, sorte, preguiça ou fofura.
- **/ship** `pessoa:` `outra:` — Compatibilidade entre duas pessoas.
- **/f** `motivo:` — Aperte F para prestar respeito.

### Interações
- **/interagir** `acao:` `membro:` — Abraçar, fazer cafuné, high five, cutucar, morder, dar um tapa, dançar ou pagar um café. Quem recebe pode retribuir.

### Sorteios
- **/sorte** `jogo:` Bola 8, Dado, Moeda ou Escolher

### Mini-games (dão XP)
- **/jogo quiz** — Pergunta de conhecimentos gerais com 4 opções. Acertou, ganha XP.
- **/jogo forca** — Forca no chat: digite letras até descobrir a palavra.
- **/jogo adivinhar** — Adivinhe o número de 1 a 100 em até 7 tentativas.

Cada vitória conta para as conquistas de mini-games (veja com `/conquistas`).

---

### Controle da moderação
Para desligar todos os comandos de diversão (inclusive os mini-games) em um canal, use `/travas adicionar` e informe `diversao` no campo do comando. Para bloquear só um, informe o nome dele (ex: `ship` ou `jogo forca`). Também dá para travar por cargo com `/travas cargo adicionar` ou pela página **Travas** do painel. Por padrão, administradores e PoinMod ignoram as travas (`/travas ignorar-admins`).

O texto digitado em `/f`, `/sorte` (Bola 8 e Escolher) respeita as palavras proibidas do AutoMod, e links e menções são removidos.
        """,
    },
    "premium": {
        "title": "Premium",
        "icon": "👑",
        "content": """
O Premium desbloqueia o potencial máximo do seu servidor. Ao assinar, você ajuda a manter o bot online e garante vantagens para a sua comunidade e para você.

### Vantagens Exclusivas

| Recurso | Grátis | Premium |
| :--- | :---: | :---: |
| Sistema de XP por texto | ✅ | ✅ |
| Cargos por Nível | ✅ | ✅ |
| **XP por Voz** (Servidor) | ❌ | ✅ |
| **Multiplicadores** (Servidor) | ❌ | ✅ |
| **Ranking de Voz** (Servidor) | ❌ | ✅ |
| **Personalização de Perfil** (Comprador) | ❌ | ✅ |
| **Perfil Público / Bio-link** (Comprador) | ❌ | ✅ |

> **⚠️ Importante:** Os recursos de *XP por Voz, Multiplicadores e Ranking* são aplicados para **todos os membros do servidor**. Já os recursos de *Personalização de Perfil e Perfil Público* são exclusivos para o **comprador do Premium**.

### Comandos Premium

- **/premium status** — Verifica o status do Premium no servidor.
- **/premium comprar** — Gera o link/QR Code de pagamento do Mercado Pago (Pagamento Único e Vitalício).

### Multiplicadores (Para todos os membros)

- `/niveis multiplicador` `valor:` — Multiplica TODO o XP do servidor (ex: `2.0`).
- `/boost cargo` `cargo:` `valor:` — Membros com o cargo específico ganham mais XP.
- `/boost canal` `canal:` `valor:` — Mensagens em um canal específico valem mais XP.
- Para remover: use `/boost remover-cargo` ou `/boost remover-canal`.

### Sistema de Voz (Para todos os membros)

- `/niveis voz` `ativado:True` — Ativa o rastreamento de XP em canais de voz.
- `/niveis voz` `multiplicador:5` `min_usuarios:3` — 5 XP por minuto, apenas se tiver 3+ pessoas na call.

> 💳 **R$ 15,00 (Pagamento Único e Vitalício por servidor)** · Ative via `/premium comprar` ou pelo [site](/premium).
        """,
    },
}