# cogs/utility/help.py
"""Central de ajuda — design moderno com navegação por botões e UI rica."""
import logging

import discord
from discord import app_commands, ui
from discord.ext import commands

from utils import embeds, components as comp
from shared.command_utils import contar_comandos_folha, OWNER_ONLY
from shared.cache import TTLCache

logger = logging.getLogger(__name__)

_cmd_count_cache = TTLCache(ttl=60, max_size=10)

_MAX_TEXT_LEN = 3800


def _truncate(content: str, limit: int = _MAX_TEXT_LEN) -> str:
    """Trunca texto pra caber no limite do TextDisplay."""
    if len(content) <= limit:
        return content
    extra = len(content) - limit + 50
    return content[: limit - 50] + f"\n\n*... (+{extra} chars truncados)*"


def _cached_count(bot) -> int:
    """Retorna total de comandos (cache 60s)."""
    cached = _cmd_count_cache.get("total")
    if cached is not None:
        return cached
    try:
        total = contar_comandos_folha(bot.tree, exclude=OWNER_ONLY)
    except Exception:
        total = 0
    _cmd_count_cache.set("total", total)
    return total


CATEGORIAS = {
    "inicio":  {"nome": "Início", "emoji": "🏠", "cor": 0x5865F2, "desc": "Visão geral e estatísticas"},
    "mod":     {"nome": "Moderação", "emoji": "🛡️", "cor": 0xED4245, "desc": "Ferramentas de segurança e castigos"},
    "xp":      {"nome": "Níveis & XP", "emoji": "📊", "cor": 0x5865F2, "desc": "Rankings, perfis e progressão"},
    "config":  {"nome": "Configuração", "emoji": "⚙️", "cor": 0xFEE75C, "desc": "Ajustes do servidor e canais"},
    "economy": {"nome": "Economia", "emoji": "💰", "cor": 0x2ECC71, "desc": "Moedas, loja e itens"},
    "util":    {"nome": "Utilidades", "emoji": "🛠️", "cor": 0x57F287, "desc": "Comandos úteis e informativos"},
    "prem":    {"nome": "Premium", "emoji": "💎", "cor": 0xEB459E, "desc": "Recursos exclusivos e personalizados"},
    "fun":     {"nome": "Diversão", "emoji": "🎉", "cor": 0xF08742, "desc": "Memes, interações e sorteios"},
}

COMANDOS = {
    "mod": [
        ("banir", "Bane um membro do servidor", "🛡️"),
        ("desbanir", "Desbane um usuário por ID", "🔓"),
        ("expulsar", "Expulsa um membro", "👢"),
        ("silenciar", "Aplica timeout temporário", "🔇"),
        ("desilenciar", "Remove o timeout do membro", "🔊"),
        ("advertir", "Aplica uma advertência formal", "⚠️"),
        ("advertencias", "Mostra o histórico de warns", "📋"),
        ("remover-infracao", "Remove uma infração pelo ID", "🗑️"),
        ("limpar", "Apaga mensagens em massa", "🧹"),
        ("canal", "Bloqueia, desbloqueia ou ativa modo lento", "🔒"),
        ("historico-staff", "Punições aplicadas por um membro da equipe", "📜"),
        ("massa", "Bane, expulsa, silencia ou dá cargo a vários de uma vez", "🔨"),
        ("denunciar", "Abre um caso no tribunal da staff", "⚖️"),
        ("tribunal", "[Admin] Painel do tribunal: fórum, cargos e motivos", "🏛️"),
    ],
    "xp": [
        ("perfil ver", "Exibe o perfil completo em embed", "👤"),
        ("perfil rank", "Gera o card visual de rank em PNG", "🖼️"),
        ("perfil bio", "Altera a biografia do perfil", "📝"),
        ("perfil badge", "Seleciona insígnias ativas", "🏅"),
        ("perfil resetar", "Volta o visual do card para o padrão", "♻️"),
        ("perfil site", "Links para editar o perfil pelo site", "✏️"),
        ("ranking", "Ranking de XP do servidor (chat, voz, semanal, temporada)", "🏆"),
        ("conquistas", "Suas conquistas (ou de alguém) e o progresso de cada uma", "🎖️"),
        ("xp definir-nivel", "[Admin] Coloca um membro em um nível exato", "🎚️"),
        ("xp adicionar", "[Admin] Dá XP a um membro", "➕"),
        ("xp remover", "[Admin] Tira XP de um membro", "➖"),
        ("xp resetar", "[Admin] Reseta XP de membro/geral", "🔄"),
        ("xp importar", "[Admin] Traz os níveis do MEE6 ou de um arquivo", "📥"),
        ("prestigio", "Recomece do nível 0 em troca de um emblema permanente", "⭐"),
        ("represa", "A represa que o servidor inteiro constrói junto na semana", "🦫"),
    ],
    "config": [
        ("painel", "Painel interativo de configuração", "🎛️"),
        ("niveis xp", "XP mínimo e máximo por mensagem", "📊"),
        ("niveis cooldown", "Tempo entre mensagens que dão XP", "⏱️"),
        ("niveis canal", "Canal dos anúncios de level up", "📢"),
        ("niveis mensagem", "Título e mensagem do level up", "💬"),
        ("niveis visual", "Estilo, cor e imagem do level up", "🎨"),
        ("autorole", "Define, remove ou mostra o cargo de entrada", "🤖"),
        ("listanegra", "Painel para bloquear XP em cargos e canais", "🚫"),
        ("travas painel", "Painel visual de bloqueios de comandos", "🎛️"),
        ("travas adicionar", "Bloqueia comando num canal específico", "🚫"),
        ("travas remover", "Desbloqueia comando num canal", "✅"),
        ("travas listar", "Lista comandos bloqueados", "📋"),
        ("travas limpar", "Remove todos os bloqueios de um canal", "🧹"),
        ("travas ignorar-admins", "Alterna bypass de admins/PoinMod", "🔓"),
        ("travas modo", "Alterna entre blacklist e whitelist num canal", "🔁"),
        ("travas cargo adicionar", "Bloqueia ou libera comandos para um cargo", "🎭"),
        ("travas cargo remover", "Tira comandos da lista de um cargo", "➖"),
        ("travas cargo modo", "Blacklist ou whitelist para um cargo", "🔀"),
        ("travas cargo limpar", "Remove todas as travas de um cargo", "🧹"),
        ("config ver", "Mostra todas as configurações ativas", "📋"),
        ("config temporada", "[Admin] Cargo para o top 3 de cada temporada", "🏁"),
        ("config prestigio", "[Admin] Nível para subir de prestígio (0 desliga)", "⭐"),
        ("config destaques", "[Admin] Canal que recebe as mensagens com muitas ⭐", "🌟"),
        ("config represa", "[Admin] Meta de XP do servidor inteiro, com prêmio para todos", "🦫"),
        ("config resetar", "Volta todas as configurações ao padrão", "⚠️"),
        ("logs", "Configura canais de auditoria de logs", "📋"),
        ("setup", "Configuração guiada do bot em 1 clique", "⚡"),
    ],
    "economy": [
        ("saldo", "Verifica seu saldo atual", "💳"),
        ("daily", "Resgata sua recompensa diária", "📅"),
        ("trabalhar", "Trabalhe para ganhar moedas", "💼"),
        ("missoes", "Suas missões do dia e da semana, que valem moedas e XP", "🎯"),
        ("pagar", "Transfira moedas para outro membro", "💸"),
        ("loja", "Abre a loja de itens do servidor", "🛒"),
        ("inventario", "Veja os itens que você comprou", "🎒"),
    ],
    "util": [
        ("ajuda", "Abre a central de ajuda interativa", "❓"),
        ("info bot", "Informações técnicas e status", "🤖"),
        ("info usuario", "Informações detalhadas de um usuário", "👤"),
        ("info servidor", "Informações do servidor atual", "🏰"),
        ("info avatar", "Mostra o avatar em alta resolução", "🖼️"),
        ("info emoji", "Detalhes de um emoji personalizado", "😀"),
        ("info suporte", "Link para o servidor de suporte", "🛠️"),
        ("info convite", "Link para convidar o bot", "➕"),
        ("info votar", "Ajude o bot votando nas plataformas", "❤️"),
        ("afk", "Define o seu status como ausente", "💤"),
        ("bug", "Reporta um bug diretamente à equipe", "🐛"),
        ("testar-entrada", "[Admin] Simula mensagem de boas-vindas", "🧪"),
    ],
    "fun": [
        ("sorteio criar", "[Admin] Sorteio com botão, prazo e nível mínimo", "🎉"),
        ("sorteio encerrar", "[Admin] Encerra um sorteio agora", "🏁"),
        ("sorteio refazer", "[Admin] Sorteia novos ganhadores", "🔁"),
        ("aura", "Mede a aura de hoje", "✨"),
        ("mog", "Duelo de aura contra alguém", "🗿"),
        ("medidor", "Sigma, rizz, gado, NPC e mais", "📏"),
        ("ship", "Compatibilidade entre duas pessoas", "💗"),
        ("f", "Aperte F para prestar respeito", "🫡"),
        ("interagir", "Abrace, cutuque ou pague um café", "🤗"),
        ("sorte", "Bola 8, dado, moeda ou escolher", "🎲"),
        ("jogo quiz", "Pergunta de conhecimentos gerais (dá XP)", "🧠"),
        ("jogo forca", "Jogo da forca no chat (dá XP)", "🪢"),
        ("jogo adivinhar", "Adivinhe o número de 1 a 100 (dá XP)", "🔢"),
    ],
    "prem": [
        ("premium status", "Verifica o estado da assinatura", "📊"),
        ("premium comprar", "Gera o pagamento para ativar o Premium", "💳"),
        ("niveis multiplicador", "Multiplicador global de XP", "🌟"),
        ("niveis voz", "Ganho de XP por tempo em call", "🎙️"),
        ("boost cargo", "Multiplicador de XP por cargo", "🛡️"),
        ("boost canal", "Multiplicador de XP por canal", "📝"),
        ("boost remover-cargo", "Remove o boost de cargo", "🗑️"),
        ("boost remover-canal", "Remove o boost de canal", "🗑️"),
        ("perfil cor", "Define a cor em HEX do card", "🎨"),
        ("perfil fonte", "Altera a fonte tipográfica do card", "✍️"),
        ("perfil moldura", "Escolhe a moldura especial do avatar", "🖼️"),
        ("perfil opacidade", "Ajusta a transparência do fundo", "🌫️"),
        ("perfil plano-de-fundo", "Define imagem ou URL de fundo", "🌄"),
    ],
}

PAIS: dict[str, str] = {
    "perfil": "Veja, personalize e compartilhe o seu perfil e card de rank.",
    "premium": "Gerencie o Premium do servidor (ativar, renovar, estado).",
    "boost": "Aplique multiplicadores de XP personalizados por cargo ou canal.",
    "listanegra": "Bloqueie a obtenção de XP em cargos e canais específicos.",
    "travas": "Bloqueie ou libere comandos por canal e por cargo (blacklist/whitelist).",
    "xp": "Gerencie o nível e o XP dos membros manualmente.",
    "niveis": "Configure como o servidor ganha XP e como o level up aparece.",
    "config": "Veja ou volte ao padrão todas as configurações do servidor.",
    "info": "Consulte informações detalhadas e links úteis.",
}

DETALHES: dict[str, dict] = {
    "banir": {
        "resumo": "Bane permanentemente um membro do servidor.",
        "explicacao": "Remove o membro e impede novas entradas até que seja desbanido. Respeita estritamente a hierarquia de cargos.",
        "args": [
            {"nome": "membro", "tipo": "Membro", "obrigatorio": True, "desc": "O usuário a ser banido."},
            {"nome": "motivo", "tipo": "Texto", "obrigatorio": False, "desc": "Motivo guardado no registro de auditoria."},
        ],
        "exemplos": [
            {"cmd": "/banir @Usuario Spam contínuo", "desc": "Bane por spam com motivo."},
        ],
        "notas": "Requer a permissão de **Banir Membros**.",
    },
    "massa": {
        "resumo": "Aplica uma ação em vários membros de uma vez.",
        "explicacao": "Escolha a ação e informe os IDs separados por vírgula. O bot pede confirmação antes de aplicar.",
        "args": [
            {"nome": "acao", "tipo": "Escolha", "obrigatorio": True, "desc": "Banir, Expulsar, Silenciar, Dar cargo ou Tirar cargo."},
            {"nome": "membros", "tipo": "Texto", "obrigatorio": True, "desc": "IDs separados por vírgula."},
            {"nome": "motivo", "tipo": "Texto", "obrigatorio": False, "desc": "Motivo aplicado a todos."},
            {"nome": "minutos", "tipo": "Número", "obrigatorio": False, "desc": "Duração, só para Silenciar."},
            {"nome": "cargo", "tipo": "Cargo", "obrigatorio": False, "desc": "Só para Dar ou Tirar cargo."},
        ],
        "exemplos": [
            {"cmd": "/massa acao:Banir membros:123456789,987654321 motivo:Raid", "desc": "Bane dois usuários de uma vez."},
            {"cmd": "/massa acao:Dar cargo membros:123,456 cargo:@Membro", "desc": "Dá o cargo @Membro aos usuários."},
        ],
        "notas": "Cada ação exige a permissão correspondente. Limite de 100 membros por vez.",
    },
    "tribunal": {
        "resumo": "[Admin] Configura o tribunal da staff.",
        "explicacao": "Abre um painel para ligar o tribunal, escolher o fórum dos casos, os cargos que votam, o prazo e os motivos. Dá para fazer o mesmo no site, em Tribunal.",
        "args": [],
        "exemplos": [{"cmd": "/tribunal", "desc": "Abre o painel."}],
    },
    "denunciar": {
        "resumo": "Abre um caso no tribunal para a staff votar.",
        "explicacao": "O caso vira um tópico no fórum configurado. Ao atingir os votos do motivo, o Poin aplica a punição.",
        "args": [
            {"nome": "membro", "tipo": "Membro", "obrigatorio": True, "desc": "Quem está sendo denunciado."},
            {"nome": "motivo", "tipo": "Escolha", "obrigatorio": True, "desc": "Motivos definidos no painel."},
            {"nome": "provas", "tipo": "Arquivo", "obrigatorio": False, "desc": "Print ou arquivo."},
            {"nome": "detalhes", "tipo": "Texto", "obrigatorio": False, "desc": "Contexto do ocorrido."},
        ],
        "exemplos": [
            {"cmd": "/denunciar membro:@Fulano motivo:Ofensa a membros", "desc": "Abre o caso para votação."},
        ],
        "notas": "Configure em Painel → Tribunal. Só a staff pode abrir casos e votar.",
    },
    "perfil ver": {
        "resumo": "Exibe o perfil completo de um membro em embed.",
        "explicacao": "Mostra nível, XP, ranking, semanal, badges e moldura.",
        "args": [
            {"nome": "membro", "tipo": "Membro", "obrigatorio": False, "desc": "Se vazio, mostra o seu próprio."},
        ],
        "exemplos": [
            {"cmd": "/perfil ver @Amigo", "desc": "Espia o perfil de outro membro."},
        ],
    },
    "perfil rank": {
        "resumo": "Gera o card visual de rank em PNG.",
        "explicacao": "Imagem 930x280 com avatar, nome, bio, badges, nível, XP, ranking atual e ranking semanal.",
        "args": [
            {"nome": "membro", "tipo": "Membro", "obrigatorio": False, "desc": "Se vazio, gera o seu."},
        ],
        "exemplos": [{"cmd": "/perfil rank", "desc": "Gera seu card de rank."}],
        "notas": "Se você tem **Premium**, o card usa suas cores, fonte e fundo personalizados automaticamente.",
    },
    "perfil resetar": {
        "resumo": "Volta o visual do seu card para o padrão.",
        "explicacao": "Mostra uma prévia do card com cor, fundo, opacidade, fonte e moldura padrão. Só muda se você clicar em **Salvar**. Bio e insígnias continuam iguais.",
        "args": [],
        "exemplos": [{"cmd": "/perfil resetar", "desc": "Mostra a prévia do card padrão para confirmar."}],
    },
    "perfil site": {
        "resumo": "Links para editar o perfil pelo site.",
        "explicacao": "Abre o editor do card deste servidor (com prévia ao vivo) e o editor do perfil global, a sua página pública com links, URL personalizada e efeitos.",
        "args": [],
        "exemplos": [{"cmd": "/perfil site", "desc": "Recebe os links dos editores."}],
    },
    "xp importar": {
        "resumo": "[Admin] Traz os níveis de outro bot para o Poin.",
        "explicacao": "Sem arquivo, lê o ranking do MEE6 deste servidor, que precisa estar **público** no painel do MEE6. Para outros bots, envie um arquivo CSV ou JSON com as colunas `user_id` e `level`. Você vê uma prévia antes de confirmar, e ninguém perde XP.",
        "args": [
            {"nome": "arquivo", "tipo": "Arquivo", "obrigatorio": False, "desc": "CSV ou JSON (vazio = MEE6)."},
        ],
        "exemplos": [{"cmd": "/xp importar", "desc": "Importa do MEE6."}],
    },
    "prestigio": {
        "resumo": "Recomeça do nível 0 e ganha um emblema ⭐ permanente.",
        "explicacao": "Precisa ser ligado pelo servidor com `/config prestigio`. Seu nível e XP voltam a zero; moedas, conquistas, cargos e XP da temporada continuam. O prestígio aparece no `/ranking`.",
        "args": [],
        "exemplos": [{"cmd": "/prestigio", "desc": "Mostra quanto falta ou pede a confirmação."}],
    },
    "represa": {
        "resumo": "Mostra a represa que o servidor constrói junto.",
        "explicacao": "Todo XP de chat, jogos e missões da semana vira tora. Se o servidor encher a meta, a represa sobe um andar e quem ajudou com 100 XP ou mais ganha moedas; se não encher, ela perde um andar. Um admin liga com `/config represa`.",
        "args": [],
        "exemplos": [{"cmd": "/represa", "desc": "Progresso, quem mais ajudou e quando termina."}],
    },
    "config represa": {
        "resumo": "[Admin] Liga a Represa da Lontra e define o prêmio.",
        "explicacao": "O prêmio é pago a cada pessoa que ajudou quando a meta da semana enche. 0 desliga.",
        "args": [{"nome": "premio", "tipo": "Número", "obrigatorio": True, "desc": "Moedas por pessoa, de 0 a 100.000."}],
        "exemplos": [{"cmd": "/config represa premio:500", "desc": "500 moedas para cada um que ajudar."}],
    },
    "config destaques": {
        "resumo": "[Admin] Liga o mural de mensagens com muitas ⭐.",
        "explicacao": "A mensagem que chegar ao mínimo de ⭐ é copiada para o canal escolhido e o autor ganha 50 XP. Estrela do próprio autor e de bots não conta. Mensagens de canais restritos não vão para o mural.",
        "args": [
            {"nome": "canal", "tipo": "Canal", "obrigatorio": False, "desc": "Vazio desliga."},
            {"nome": "minimo", "tipo": "Número", "obrigatorio": False, "desc": "Quantas ⭐ (padrão 5)."},
        ],
        "exemplos": [{"cmd": "/config destaques canal:#destaques minimo:5", "desc": "Liga com 5 estrelas."}],
    },
    "sorteio criar": {
        "resumo": "[Admin] Cria um sorteio no canal atual.",
        "explicacao": "As pessoas entram pelo botão e o Poin escolhe os ganhadores no fim do prazo. Use `/sorteio encerrar` para terminar antes e `/sorteio refazer` para sortear de novo.",
        "args": [
            {"nome": "premio", "tipo": "Texto", "obrigatorio": True, "desc": "O que será sorteado."},
            {"nome": "duracao", "tipo": "Texto", "obrigatorio": True, "desc": "Ex.: 30m, 2h, 1d 12h."},
            {"nome": "ganhadores", "tipo": "Número", "obrigatorio": False, "desc": "Padrão 1, até 20."},
            {"nome": "nivel_minimo", "tipo": "Número", "obrigatorio": False, "desc": "Nível para participar."},
        ],
        "exemplos": [{"cmd": "/sorteio criar premio:Nitro duracao:2d nivel_minimo:10", "desc": "Sorteio de 2 dias para nível 10+."}],
    },
    "missoes": {
        "resumo": "Mostra as suas missões do dia e da semana.",
        "explicacao": "Precisa ser ligado pelo servidor, em Economia no painel do site. Você recebe 3 missões por dia e 2 por semana (que valem 5x), como enviar mensagens, vencer mini-games ou ficar em call. O progresso conta sozinho e a recompensa (moedas e XP) cai na hora. Mensagens só contam quando valem XP, então mandar muitas seguidas não adianta. As do dia trocam à meia-noite e as da semana, na segunda-feira, no horário de Brasília.",
        "args": [],
        "exemplos": [{"cmd": "/missoes", "desc": "Vê as missões e o progresso."}],
    },
    "conquistas": {
        "resumo": "Mostra as conquistas de um membro neste servidor.",
        "explicacao": "Lista todas as conquistas: as desbloqueadas com ✅ e as bloqueadas com o progresso (ex: `340/1000`). Elas são ganhas sozinhas por nível, mensagens, horas em call, sequência de dias e vitórias em mini-games, e o Poin avisa no chat quando você desbloqueia uma.",
        "args": [
            {"nome": "membro", "tipo": "Usuário", "obrigatorio": False, "desc": "De quem ver (padrão: você)"},
        ],
        "exemplos": [
            {"cmd": "/conquistas", "desc": "Vê as suas conquistas."},
            {"cmd": "/conquistas membro:@amigo", "desc": "Vê as conquistas de outra pessoa."},
        ],
    },
    "ranking": {
        "resumo": "Mostra o ranking de XP do servidor (Top 10).",
        "explicacao": "Design de pódio com medalhas 🥇🥈🥉 + posições do 4º ao 10º. Você pode alternar entre **Chat**, **Voz**, **Semanal**, **Temporada** e **Global**. A temporada soma o XP do mês e zera no dia 1º; o top 3 fica registrado.",
        "args": [
            {"nome": "tipo", "tipo": "Escolha", "obrigatorio": False, "desc": "chat · voz · semanal · temporada · global"},
        ],
        "exemplos": [
            {"cmd": "/ranking tipo: Voz", "desc": "Ranking de quem mais fala em call (Premium)."},
            {"cmd": "/ranking tipo: Global", "desc": "Ranking global do site."},
        ],
    },
    "xp definir-nivel": {
        "resumo": "[Admin] Define o nível de um membro.",
        "explicacao": "O XP também é ajustado, para o começo do nível escolhido. Não conta para a temporada.",
        "args": [
            {"nome": "membro", "tipo": "Membro", "obrigatorio": True, "desc": "Quem vai receber o nível."},
            {"nome": "nivel", "tipo": "Número", "obrigatorio": True, "desc": "Novo nível."},
        ],
        "exemplos": [{"cmd": "/xp definir-nivel membro:@Usuario nivel:50", "desc": "Coloca o usuário no nível 50."}],
    },
    "saldo": {
        "resumo": "Verifica seu saldo atual de moedas.",
        "explicacao": "Mostra quantas moedas você tem no servidor, sua sequência do daily e o multiplicador do seu cargo.",
        "args": [],
        "exemplos": [{"cmd": "/saldo", "desc": "Vê o seu saldo."}],
    },
    "daily": {
        "resumo": "Resgata sua recompensa diária.",
        "explicacao": "Resgata moedas uma vez por período (24h por padrão). Dias seguidos aumentam o bônus de sequência; pular um dia reinicia a contagem.",
        "args": [],
        "exemplos": [{"cmd": "/daily", "desc": "Pega a recompensa de hoje."}],
    },
    "loja": {
        "resumo": "Abre a loja de itens do servidor.",
        "explicacao": "Exibe um menu com os itens disponíveis. Itens podem entregar cargos (permanentes ou temporários), pedir nível mínimo, ter limite por pessoa e estar em promoção.",
        "args": [],
        "exemplos": [{"cmd": "/loja", "desc": "Abre a loja."}],
    },
    "painel": {
        "resumo": "[Admin] Abre o painel interativo completo.",
        "explicacao": "Menu com botões que cobre **tudo**: XP, cooldowns, cargos, multiplicadores, voz e blacklists. É a forma mais fácil de configurar o bot.",
        "args": [],
        "exemplos": [{"cmd": "/painel", "desc": "Abre o painel privado de configurações."}],
        "notas": "Requer ser **Admin** ou **PoinMod**.",
    },
    "setup": {
        "resumo": "[Admin] Aplica configuração padrão em um clique.",
        "explicacao": "Cria cargos de nível, canais #level-up e #poin-logs, ativa ranking semanal e configura recompensas. Idempotente: reaproveita o que já existe.",
        "args": [],
        "exemplos": [{"cmd": "/setup", "desc": "Abre o preview e aplica o padrão."}],
        "notas": "Requer ser **Admin** ou **PoinMod**.",
    },
    "travas": {
        "resumo": "[Admin] Bloqueia comandos em canais específicos.",
        "explicacao": "Controla onde cada comando do bot pode ou não ser usado. Tem um **painel visual** com menu de canais, botões pra adicionar/remover bloqueios e confirmação pra operações destrutivas.",
        "args": [],
        "exemplos": [
            {"cmd": "/travas painel", "desc": "Abre o painel visual de bloqueios."},
            {"cmd": "/travas adicionar canal:#geral comando:banir", "desc": "Bloqueia `/banir` no canal."},
            {"cmd": "/travas adicionar canal:#só-leitura comando:*", "desc": "Bloqueia TUDO."},
            {"cmd": "/travas cargo adicionar cargo:@Membro comando:diversao", "desc": "Bloqueia a diversão para o cargo."},
            {"cmd": "/travas cargo modo cargo:@VIP modo:whitelist", "desc": "Cargo passa a usar só os comandos liberados (e eles valem até em canais travados)."},
        ],
    },
    "ajuda": {
        "resumo": "Central de ajuda interativa do bot.",
        "explicacao": "Permite navegar por categorias e consultar comandos de forma limpa e organizada.",
        "args": [
            {"nome": "comando", "tipo": "Texto", "obrigatorio": False, "desc": "Consulta pormenorizada de um comando."},
        ],
        "exemplos": [
            {"cmd": "/ajuda", "desc": "Abre o menu principal."},
            {"cmd": "/ajuda banir", "desc": "Mostra a ajuda de /banir."},
        ],
    },
    "info usuario": {
        "resumo": "Informações detalhadas de um usuário.",
        "explicacao": "ID, datas, boost, cargos e — se estiver no servidor — nível, XP e progresso.",
        "args": [
            {"nome": "membro", "tipo": "Membro", "obrigatorio": False, "desc": "Se vazio, mostra as suas infos."},
        ],
        "exemplos": [{"cmd": "/info usuario @Usuario", "desc": "Vê infos do usuário."}],
    },
    "aura": {
        "resumo": "Mede a aura de hoje.",
        "explicacao": "Vai de -1.000 a +10.000 e muda uma vez por dia. É só brincadeira: não mexe em XP nem em moedas.",
        "args": [
            {"nome": "membro", "tipo": "Membro", "obrigatorio": False, "desc": "Se vazio, mede a sua."},
        ],
        "exemplos": [{"cmd": "/aura @Amigo", "desc": "Mede a aura de alguém."}],
        "notas": "Para desligar a diversão em um canal: `/travas adicionar` com o comando `diversao`.",
    },
    "afk": {
        "resumo": "Marca você como ausente.",
        "explicacao": "Quando alguém te marcar, o bot responde automaticamente avisando que você está AFK.",
        "args": [
            {"nome": "motivo", "tipo": "Texto", "obrigatorio": False, "desc": "Motivo da ausência."},
            {"nome": "todos_os_servidores", "tipo": "Booleano", "obrigatorio": False, "desc": "Aplicar em todos os servidores."},
        ],
        "exemplos": [
            {"cmd": "/afk Estudando", "desc": "AFK nesse servidor."},
            {"cmd": "/afk todos_os_servidores:True", "desc": "AFK global."},
        ],
    },
    "premium comprar": {
        "resumo": "[Admin] Gera faturamento para ativação Premium.",
        "explicacao": "Cria uma ordem de pagamento via Mercado Pago com chave Pix imediata.",
        "args": [],
        "exemplos": [{"cmd": "/premium comprar", "desc": "Gera o QR Code de assinatura."}],
        "notas": "💳 Custo único de **R$ 15,00**. Ativação vitalícia automática após confirmação.",
    },
    "niveis voz": {
        "resumo": "[Premium] Configura o sistema de XP por voz.",
        "explicacao": "Ativa/desativa XP por tempo em call, define quanto XP por minuto e quantos usuários mínimo na call pra contar.",
        "args": [
            {"nome": "ativado", "tipo": "Booleano", "obrigatorio": False, "desc": "Liga/desliga o XP por voz."},
            {"nome": "multiplicador", "tipo": "Número", "obrigatorio": False, "desc": "XP por minuto."},
            {"nome": "min_usuarios", "tipo": "Número", "obrigatorio": False, "desc": "Mínimo de pessoas na call."},
        ],
        "exemplos": [
            {"cmd": "/niveis voz ativado:True multiplicador:5 min_usuarios:3", "desc": "5 XP/min a partir de 3 pessoas."},
        ],
        "notas": "Exige **Premium** ativo.",
    },
}


class CategoriaSelect(ui.Select):
    def __init__(self, current: str = "inicio"):
        opcoes = [
            discord.SelectOption(
                label=info["nome"],
                value=key,
                emoji=info["emoji"],
                description=info["desc"][:50],
                default=(key == current),
            )
            for key, info in CATEGORIAS.items()
        ]
        super().__init__(
            placeholder="📂 Selecione uma categoria de comandos...",
            options=opcoes, row=0,
        )

    async def callback(self, interaction: discord.Interaction):
        cog = interaction.client.get_cog("HelpCog")
        if cog is None:
            return await interaction.response.send_message(
                embed=embeds.error("Sistema de ajuda indisponível. Tente novamente."),
                ephemeral=True,
            )
        new_view = HelpView(cog, interaction, self.values[0])
        await interaction.response.edit_message(view=new_view)


class HelpView(ui.LayoutView):
    def __init__(self, cog, interaction: discord.Interaction, current: str = "inicio"):
        super().__init__(timeout=180)
        self.cog = cog
        self.author_id = interaction.user.id

        if current not in CATEGORIAS:
            current = "inicio"

        self.current = current

        self.add_item(cog.build_container(interaction, current))
        self.add_item(ui.ActionRow(CategoriaSelect(current)))

        b_support = ui.Button(
            label="Servidor de Suporte", emoji="🛠️",
            style=discord.ButtonStyle.link,
            url="https://discord.gg/gYxQ292WGW",
        )
        b_invite = ui.Button(
            label="Convidar Bot", emoji="➕",
            style=discord.ButtonStyle.link,
            url=(
                "https://discord.com/oauth2/authorize"
                "?client_id=1545972933669818450"
                "&permissions=8&scope=bot%20applications.commands"
            ),
        )
        self.add_item(ui.ActionRow(b_support, b_invite))

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.author_id:
            await interaction.response.send_message(
                "❌ Este menu interativo não pertence a você. "
                "Utilize `/ajuda` para abrir o seu próprio painel.",
                ephemeral=True,
            )
            return False
        return True


class HelpCog(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    def build_container(self, interaction: discord.Interaction, categoria: str) -> ui.Container:
        if categoria not in CATEGORIAS:
            categoria = "inicio"

        info = CATEGORIAS[categoria]
        if categoria == "inicio":
            return self._container_inicio(interaction)

        lista = COMANDOS.get(categoria, [])
        total_cmd = len(lista)

        c = comp.container(accent=info["cor"])
        c.add_item(comp.text(
            f"## {info['emoji']} Categoria: {info['nome']}\n"
            f"*{info['desc']}* · **{total_cmd}** comandos disponíveis."
        ))
        c.add_item(comp.separator())

        if lista:
            formatados = [
                f"{emoji} **`/{nome}`**\n> └ {desc}"
                for nome, desc, emoji in lista
            ]
            c.add_item(comp.text(_truncate("\n".join(formatados))))

        if categoria == "prem":
            c.add_item(comp.separator())
            c.add_item(comp.text(
                "💎 **Quer desbloquear todo o potencial?**\n"
                "Ative o nível Premium no seu servidor executando `/premium comprar`."
            ))

        c.add_item(comp.separator())
        c.add_item(comp.text(
            "-# Utilize /ajuda `comando` para saber mais a respeito"
        ))
        return c

    def _container_inicio(self, interaction: discord.Interaction) -> ui.Container:
        total = _cached_count(self.bot)
        qtd_categorias = len([k for k in CATEGORIAS if k != "inicio"])

        c = comp.container(accent=embeds.CLEAN)
        c.add_item(comp.text(
            f"## 🦦 Central de Ajuda do Poin\n"
            f"Olá, **{interaction.user.display_name}**! Bem-vindo(a) ao painel de ajuda.\n"
            f"Utilize o seletor abaixo para explorar as minhas categorias.\n\n"
            f"📊 **Estatísticas:** `{total}` comandos ativos "
            f"distribuídos por `{qtd_categorias}` categorias."
        ))
        c.add_item(comp.separator())

        resumo_cats = []
        for key, info in CATEGORIAS.items():
            if key == "inicio":
                continue
            qtd = len(COMANDOS.get(key, []))
            resumo_cats.append(f"{info['emoji']} **{info['nome']}** (`{qtd} cmds`)")

        c.add_item(comp.text("**📂 Seções Disponíveis**\n" + " • ".join(resumo_cats)))
        c.add_item(comp.separator())
        c.add_item(comp.text(
            "💡 **Dicas úteis de navegação:**\n"
            "• Pode consultar os detalhes completos de qualquer comando "
            "escrevendo `/ajuda [nome_do_comando]`.\n"
            "• Precisa de assistência técnica dedicada? Acesse o nosso "
            "**Servidor de Suporte** através dos botões abaixo."
        ))

        c.add_item(comp.separator())
        c.add_item(comp.text(
            "-# Utilize /ajuda `comando` para saber mais a respeito"
        ))
        return c

    def build_detail_container(self, interaction, c, desc, emoji, cat, det) -> ui.Container:
        if cat not in CATEGORIAS:
            cat = "util"

        info_cat = CATEGORIAS[cat]
        resumo_oficial = det.get("resumo") or desc
        explicacao = det.get("explicacao") or f"Comando focado em {desc.lower()}."

        cont = comp.container(accent=info_cat["cor"])
        cont.add_item(comp.text(
            f"## {emoji} Detalhes do Comando: `/{c}`\n> *{resumo_oficial}*"
        ))
        cont.add_item(comp.separator())

        cont.add_item(comp.text(
            f"📖 **Explicação:**\n{explicacao}\n\n"
            f"📂 **Categoria:** {info_cat['emoji']} {info_cat['nome']}\n"
            f"⚡ **Sintaxe de Utilização:** `/{c}`"
        ))

        args = det.get("args", [])
        if args:
            args_txt = [
                f"• **`{arg['nome']}`** (*{arg['tipo']}* — "
                f"*{'Opcional' if not arg.get('obrigatorio') else 'Obrigatório'}*): "
                f"{arg['desc']}"
                for arg in args
            ]
            cont.add_item(comp.separator())
            cont.add_item(comp.text("📥 **Argumentos / Parâmetros**\n" + "\n".join(args_txt)))

        if det.get("exemplos"):
            exemplos = "\n".join(
                f"• `{e['cmd']}`\n  └ 💬 _{e['desc']}_" for e in det["exemplos"]
            )
            cont.add_item(comp.separator())
            cont.add_item(comp.text(f"💡 **Exemplos Práticos**\n{exemplos}"))

        if det.get("notas"):
            cont.add_item(comp.separator())
            cont.add_item(comp.text(f"⚠️ **Notas Importantes**\n{det['notas']}"))

        cont.add_item(comp.separator())
        cont.add_item(comp.text(
            "-# Utilize /ajuda `comando` para saber mais a respeito"
        ))
        return cont

    async def comando_autocomplete(self, interaction, current: str):
        todos = []
        for cat, itens in COMANDOS.items():
            for c, desc, emoji in itens:
                todos.append(
                    app_commands.Choice(
                        name=f"{emoji} /{c} — {desc[:35]}", value=c,
                    )
                )
        cur = current.lower().replace("/", "")
        return [ch for ch in todos if cur in ch.name.lower() or cur in ch.value.lower()][:25]

    @app_commands.command(
        name="ajuda",
        description="Abre a central de ajuda interativa do Poin.",
    )
    @app_commands.describe(
        comando="Consulte os detalhes pormenorizados de um comando específico",
    )
    @app_commands.autocomplete(comando=comando_autocomplete)
    async def ajuda(self, interaction: discord.Interaction, comando: str = None):
        if comando:
            chave = comando.lower().replace("/", "").strip()
            achado = None
            for cat, itens in COMANDOS.items():
                for c, desc, emoji in itens:
                    if c == chave or c.split()[0] == chave:
                        achado = (c, desc, emoji, cat)
                        break
                if achado:
                    break

            if not achado:
                return await interaction.response.send_message(
                    f"❌ O comando `{chave}` especificado não foi encontrado "
                    f"na base de dados.",
                    ephemeral=True,
                )

            c, desc, emoji, cat = achado
            det = DETALHES.get(c, {})
            container = self.build_detail_container(interaction, c, desc, emoji, cat, det)
            view = ui.LayoutView(timeout=None)
            view.add_item(container)
            return await interaction.response.send_message(view=view, ephemeral=True)

        view = HelpView(self, interaction, "inicio")
        await interaction.response.send_message(view=view, ephemeral=True)

    async def cog_app_command_error(
        self, interaction: discord.Interaction, error: app_commands.AppCommandError,
    ):
        original = getattr(error, "original", error)

        async def _avisar(texto: str):
            try:
                if interaction.response.is_done():
                    await interaction.followup.send(texto, ephemeral=True)
                else:
                    await interaction.response.send_message(texto, ephemeral=True)
            except discord.HTTPException:
                pass

        if isinstance(original, (app_commands.CheckFailure, app_commands.MissingPermissions)):
            return await _avisar("❌ Você não tem permissão para usar este comando.")

        if isinstance(original, app_commands.CommandOnCooldown):
            return await _avisar(
                f"⏳ Comando em cooldown. Tente em {original.retry_after:.1f}s."
            )

        await _avisar("❌ Ocorreu um erro ao processar o comando de ajuda. "
                      "A equipe já foi notificada.")
        cmd = interaction.command.name if interaction.command else "?"
        logger.exception(
            "Cog: HelpCog | Cmd: /%s | User: %s | Guild: %s | %s",
            cmd,
            interaction.user.id,
            interaction.guild.id if interaction.guild else "DM",
            original,
        )


async def setup(bot):
    await bot.add_cog(HelpCog(bot))