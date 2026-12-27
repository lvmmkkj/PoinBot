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
        ("banir", "[Mod] Bane um membro do servidor", "🛡️"),
        ("desbanir", "[Mod] Desbane um usuário por ID", "🔓"),
        ("expulsar", "[Mod] Expulsa um membro", "👢"),
        ("silenciar", "[Mod] Aplica timeout temporário", "🔇"),
        ("desilenciar", "[Mod] Remove o timeout do membro", "🔊"),
        ("advertir", "[Mod] Aplica uma advertência formal", "⚠️"),
        ("advertencias", "[Todos] Mostra o histórico de warns", "📋"),
        ("rep", "[Todos] Dá reputação a alguém ou mostra o ranking", "⭐"),
        ("remover-infracao", "[Mod] Remove uma infração pelo número do caso", "🗑️"),
        ("caso", "[Mod] Detalhes de um caso de moderação", "📋"),
        ("denuncias ativar", "[Admin] Liga as denúncias por reação, com o emoji que quiser", "🚨"),
        ("denuncias desativar", "[Admin] Desliga as denúncias por reação", "🚨"),
        ("antinuke ativar", "[Admin] Quarentena para quem apagar ou banir em massa (só o dono)", "🛡️"),
        ("antinuke desativar", "[Admin] Desliga o anti-nuke (só o dono)", "🛡️"),
        ("antinuke confiavel", "[Admin] Libera um membro ou bot de confiança (só o dono)", "🛡️"),
        ("antinuke liberar", "[Admin] Devolve os cargos de quem caiu na quarentena (só o dono)", "🛡️"),
        ("limpar", "[Mod] Apaga mensagens em massa", "🧹"),
        ("canal", "[Mod] Bloqueia, desbloqueia ou ativa modo lento", "🔒"),
        ("historico-staff", "[Mod] Punições aplicadas por um membro da equipe", "📜"),
        ("banir-massa", "[Mod] Bane vários membros de uma vez", "🔨"),
        ("expulsar-massa", "[Mod] Expulsa vários membros de uma vez", "👢"),
        ("silenciar-massa", "[Mod] Silencia vários membros de uma vez", "🔇"),
        ("cargo-massa", "[Mod] Dá ou tira um cargo de vários membros", "🏷️"),
        ("denunciar", "[Staff] Abre um caso no tribunal da staff", "⚖️"),
        ("config tribunal", "[Admin] Painel do tribunal: fórum, cargos e motivos", "🏛️"),
    ],
    "xp": [
        ("perfil ver", "[Todos] Exibe o perfil completo em embed", "👤"),
        ("rank", "[Todos] Gera o card visual de rank em PNG", "🖼️"),
        ("perfil editar", "[Todos] Bio, insígnias, cor, fonte, fundo e moldura do card", "📝"),
        ("ranking", "[Todos] Ranking de XP do servidor (chat, voz, semanal, temporada)", "🏆"),
        ("conquistas", "[Todos] Suas conquistas (ou de alguém) e o progresso de cada uma", "🎖️"),
        ("retrospectiva", "[Todos] Seu ano no servidor em uma imagem (dezembro e janeiro)", "🎆"),
        ("xp definir-nivel", "[Admin] Coloca um membro em um nível exato", "🎚️"),
        ("xp adicionar", "[Admin] Dá XP a um membro", "➕"),
        ("xp remover", "[Admin] Tira XP de um membro", "➖"),
        ("xp resetar", "[Admin] Reseta XP de membro/geral", "🔄"),
        ("xp importar", "[Admin] Traz os níveis do MEE6 ou de um arquivo", "📥"),
        ("prestigio", "[Todos] Recomece do nível 0 em troca de um emblema permanente", "⭐"),
        ("represa", "[Todos] A represa que o servidor inteiro constrói junto na semana", "🦫"),
    ],
    "config": [
        ("painel", "[Admin] Painel interativo de configuração", "🎛️"),
        ("dashboard", "[Todos] Link do painel web", "🌐"),
        ("config xp", "[Admin] XP por mensagem e tempo de espera", "📊"),
        ("config anuncio", "[Admin] Canal, texto e visual do aviso de level up", "📢"),
        ("config autorole", "[Admin] Define, remove ou mostra o cargo de entrada", "🤖"),
        ("config listanegra", "[Admin] Painel para bloquear XP em cargos e canais", "🚫"),
        ("config travas", "[Admin] Bloqueia ou libera comandos por canal e por cargo", "🎛️"),
        ("config temporada", "[Admin] Cargo para o top 3 de cada temporada", "🏁"),
        ("config prestigio", "[Admin] Nível para subir de prestígio (0 desliga)", "⭐"),
        ("config destaques", "[Admin] Canal que recebe as mensagens com muitas ⭐", "🌟"),
        ("config represa", "[Admin] Meta de XP do servidor inteiro, com prêmio para todos", "🦫"),
        ("config vitrine", "[Admin] Mostra ou esconde o servidor no site", "🪟"),
        ("config logs", "[Admin] Configura canais de auditoria de logs", "📋"),
        ("setup", "[Admin] Configuração guiada do bot em 1 clique", "⚡"),
    ],
    "economy": [
        ("saldo", "[Todos] Verifica seu saldo atual", "💳"),
        ("daily", "[Todos] Resgata sua recompensa diária", "📅"),
        ("trabalhar", "[Todos] Trabalhe para ganhar moedas", "💼"),
        ("missoes", "[Todos] Suas missões do dia e da semana, que valem moedas e XP", "🎯"),
        ("banco depositar", "[Todos] Guarda moedas onde ninguém rouba", "🏦"),
        ("banco sacar", "[Todos] Tira moedas do banco", "🏦"),
        ("roubar", "[Todos] Tente roubar a carteira de alguém", "🦹"),
        ("pagar", "[Todos] Transfira moedas para outro membro", "💸"),
        ("loja", "[Todos] Abre a loja de itens do servidor", "🛒"),
        ("inventario", "[Todos] Veja os itens que você comprou", "🎒"),
    ],
    "util": [
        ("ajuda", "[Todos] Abre a central de ajuda interativa", "❓"),
        ("botinfo", "[Todos] Informações técnicas e status", "🤖"),
        ("usuario", "[Todos] Informações detalhadas de um usuário", "👤"),
        ("servidor", "[Todos] Informações do servidor atual", "🏰"),
        ("avatar", "[Todos] Mostra o avatar em alta resolução", "🖼️"),
        ("emoji", "[Todos] Detalhes de um emoji personalizado", "😀"),
        ("votar", "[Todos] Ajude o bot votando nas plataformas", "❤️"),
        ("afk", "[Todos] Define o seu status como ausente", "💤"),
        ("bug", "[Todos] Reporta um bug diretamente à equipe", "🐛"),
    ],
    "fun": [
        ("sorteio criar", "[Admin] Sorteio com prévia, regras e chance extra por cargo", "🎉"),
        ("sorteio lista", "[Todos] Sorteios abertos agora", "🎉"),
        ("sorteio gerenciar", "[Admin] Encerra, cancela, muda o prazo ou sorteia de novo", "🔁"),
        ("aura", "[Todos] Mede a aura de hoje", "✨"),
        ("mog", "[Todos] Duelo de aura contra alguém", "🗿"),
        ("medidor", "[Todos] Sigma, rizz, gado, NPC e mais", "📏"),
        ("ship", "[Todos] Compatibilidade entre duas pessoas", "💗"),
        ("f", "[Todos] Aperte F para prestar respeito", "🫡"),
        ("interagir", "[Todos] Abrace, cutuque ou pague um café", "🤗"),
        ("sorte", "[Todos] Bola 8, dado, moeda ou escolher", "🎲"),
        ("quiz", "[Todos] Pergunta de conhecimentos gerais (dá XP)", "🧠"),
        ("forca", "[Todos] Jogo da forca no chat (dá XP)", "🪢"),
        ("adivinhar", "[Todos] Adivinhe o número de 1 a 100 (dá XP)", "🔢"),
    ],
    "prem": [
        ("premium status", "[Todos] Verifica o estado da assinatura", "📊"),
        ("premium comprar", "[Admin] Gera o pagamento para ativar o Premium", "💳"),
        ("config multiplicador", "[Admin · Premium] Multiplicador global de XP", "🌟"),
        ("config voz", "[Admin · Premium] Ganho de XP por tempo em call", "🎙️"),
        ("config boost cargo", "[Admin · Premium] Multiplicador de XP por cargo (0 remove)", "🛡️"),
        ("config boost canal", "[Admin · Premium] Multiplicador de XP por canal (0 remove)", "📝"),
    ],
}

PAIS: dict[str, str] = {
    "perfil": "Veja, personalize e compartilhe o seu perfil e card de rank.",
    "premium": "Gerencie o Premium do servidor (ativar, renovar, estado).",
    "xp": "Gerencie o nível e o XP dos membros manualmente.",
    "config": "Configure XP, level up, logs, travas, lista negra e os extras.",
    "diversao": "Brincadeiras: aura, ship, medidor, sorte e mais.",
    "sorteio": "Crie sorteios com regras, chance extra por cargo e prévia, e gerencie os abertos.",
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
    "banir-massa": {
        "resumo": "Bane vários membros de uma vez.",
        "explicacao": "Informe os IDs separados por vírgula. O bot pede confirmação antes de aplicar.",
        "args": [
            {"nome": "membros", "tipo": "Texto", "obrigatorio": True, "desc": "IDs separados por vírgula."},
            {"nome": "motivo", "tipo": "Texto", "obrigatorio": False, "desc": "Motivo aplicado a todos."},
        ],
        "exemplos": [
            {"cmd": "/banir-massa membros:123456789,987654321 motivo:Raid", "desc": "Bane dois usuários."},
        ],
        "notas": "Requer a permissão de **Banir Membros**. Limite de 100 membros por vez.",
    },
    "expulsar-massa": {
        "resumo": "Expulsa vários membros de uma vez.",
        "explicacao": "Informe os IDs separados por vírgula. O bot pede confirmação antes de aplicar.",
        "args": [
            {"nome": "membros", "tipo": "Texto", "obrigatorio": True, "desc": "IDs separados por vírgula."},
            {"nome": "motivo", "tipo": "Texto", "obrigatorio": False, "desc": "Motivo aplicado a todos."},
        ],
        "exemplos": [
            {"cmd": "/expulsar-massa membros:123,456", "desc": "Expulsa dois membros."},
        ],
        "notas": "Requer a permissão de **Expulsar Membros**. Limite de 100 membros por vez.",
    },
    "silenciar-massa": {
        "resumo": "Silencia vários membros de uma vez.",
        "explicacao": "Informe os IDs separados por vírgula. O bot pede confirmação antes de aplicar.",
        "args": [
            {"nome": "membros", "tipo": "Texto", "obrigatorio": True, "desc": "IDs separados por vírgula."},
            {"nome": "minutos", "tipo": "Número", "obrigatorio": True, "desc": "Duração do castigo."},
            {"nome": "motivo", "tipo": "Texto", "obrigatorio": False, "desc": "Motivo aplicado a todos."},
        ],
        "exemplos": [
            {"cmd": "/silenciar-massa membros:123,456 minutos:60", "desc": "Silencia por 1 hora."},
        ],
        "notas": "Requer a permissão de **Moderar Membros**. Limite de 100 membros por vez.",
    },
    "cargo-massa": {
        "resumo": "Dá ou tira um cargo de vários membros.",
        "explicacao": "Informe os IDs separados por vírgula. O bot pede confirmação antes de aplicar.",
        "args": [
            {"nome": "acao", "tipo": "Escolha", "obrigatorio": True, "desc": "Dar ou Tirar."},
            {"nome": "cargo", "tipo": "Cargo", "obrigatorio": True, "desc": "Cargo."},
            {"nome": "membros", "tipo": "Texto", "obrigatorio": True, "desc": "IDs separados por vírgula."},
        ],
        "exemplos": [
            {"cmd": "/cargo-massa acao:Dar cargo:@Membro membros:123,456", "desc": "Dá o cargo aos dois."},
        ],
        "notas": "Requer a permissão de **Gerenciar Cargos**. Limite de 100 membros por vez.",
    },
    "config tribunal": {
        "resumo": "[Admin] Configura o tribunal da staff.",
        "explicacao": "Abre um painel para ligar o tribunal, escolher o fórum dos casos, os cargos que votam, o prazo e os motivos. Dá para fazer o mesmo no site, em Tribunal.",
        "args": [],
        "exemplos": [{"cmd": "/config tribunal", "desc": "Abre o painel."}],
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
    "rank": {
        "resumo": "Gera o card visual de rank em PNG.",
        "explicacao": "Imagem 930x280 com avatar, nome, bio, badges, nível, XP, ranking atual e ranking semanal.",
        "args": [
            {"nome": "membro", "tipo": "Membro", "obrigatorio": False, "desc": "Se vazio, gera o seu."},
        ],
        "exemplos": [{"cmd": "/rank", "desc": "Gera seu card de rank."}],
        "notas": "Se você tem **Premium**, o card usa suas cores, fonte e fundo personalizados automaticamente.",
    },
    "perfil editar": {
        "resumo": "Muda bio, insígnias e o visual do seu card.",
        "explicacao": "Abre um menu com bio, insígnias, cor, fonte, fundo, opacidade e moldura, além dos links para editar pelo site. Mudanças no visual mostram uma prévia e só valem depois de clicar em **Salvar**.",
        "args": [],
        "exemplos": [{"cmd": "/perfil editar", "desc": "Abre o menu de edição."}],
        "notas": "Cor, fonte, fundo, opacidade e moldura são de quem comprou o Premium do servidor.",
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
        "resumo": "Recomeça do nível 0 e ganha um emblema <:y_parceiro:1585486266441662474> permanente.",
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
    "config vitrine": {
        "resumo": "[Admin] Mostra ou esconde este servidor no site do Poin.",
        "explicacao": "Vale para Servidores em destaque e para o nome do servidor no ranking global. Só aparecem servidores com Comunidade ativada, na Descoberta ou com URL personalizada.",
        "args": [{"nome": "mostrar", "tipo": "Sim/Não", "obrigatorio": True, "desc": "Não = esconde."}],
        "exemplos": [{"cmd": "/config vitrine mostrar:False", "desc": "Esconde o servidor do site."}],
    },
    "config destaques": {
        "resumo": "[Admin] Liga o mural de mensagens com muitas <:y_parceiro:1585486266441662474>.",
        "explicacao": "A mensagem que chegar ao mínimo de <:y_parceiro:1585486266441662474> é copiada para o canal escolhido e o autor ganha 50 XP. Estrela do próprio autor e de bots não conta. Mensagens de canais restritos não vão para o mural.",
        "args": [
            {"nome": "canal", "tipo": "Canal", "obrigatorio": False, "desc": "Vazio desliga."},
            {"nome": "minimo", "tipo": "Número", "obrigatorio": False, "desc": "Quantas <:y_parceiro:1585486266441662474> (padrão 5)."},
        ],
        "exemplos": [{"cmd": "/config destaques canal:#destaques minimo:5", "desc": "Liga com 5 estrelas."}],
    },
    "sorteio criar": {
        "resumo": "[Admin] Cria um sorteio, com prévia antes de publicar.",
        "explicacao": "Abre um formulário com prêmio, duração, ganhadores, descrição e imagem. Depois aparece uma prévia só para você, onde dá para escolher o canal, os cargos que podem participar, cargos com mais chance, nível mínimo, XP da semana e dias no servidor. Se não precisar de nada disso, é só publicar.",
        "args": [],
        "exemplos": [{"cmd": "/sorteio criar", "desc": "Abre o formulário."}],
    },
    "sorteio gerenciar": {
        "resumo": "[Admin] Cuida dos sorteios abertos e encerrados.",
        "explicacao": "Escolha um sorteio no menu para encerrar agora, mudar o prazo, ver os participantes ou cancelar. Nos encerrados, dá para sortear de novo sem repetir quem já ganhou.",
        "args": [],
        "exemplos": [{"cmd": "/sorteio gerenciar", "desc": "Abre a lista de sorteios."}],
    },
    "missoes": {
        "resumo": "Mostra as suas missões do dia e da semana.",
        "explicacao": "Precisa ser ligado pelo servidor, em Economia no painel do site. Você recebe 3 missões por dia e 2 por semana (que valem 5x), como enviar mensagens, vencer mini-games ou ficar em call. O progresso conta sozinho e a recompensa (moedas e XP) cai na hora. Mensagens só contam quando valem XP, então mandar muitas seguidas não adianta. As do dia trocam à meia-noite e as da semana, na segunda-feira, no horário de Brasília.",
        "args": [],
        "exemplos": [{"cmd": "/missoes", "desc": "Vê as missões e o progresso."}],
    },
    "conquistas": {
        "resumo": "Mostra as conquistas de um membro neste servidor.",
        "explicacao": "Lista todas as conquistas: as desbloqueadas com <:positive:1566274397466009691> e as bloqueadas com o progresso (ex: `340/1000`). Elas são ganhas sozinhas por nível, mensagens, horas em call, sequência de dias e vitórias em mini-games, e o Poin avisa no chat quando você desbloqueia uma.",
        "args": [
            {"nome": "membro", "tipo": "Usuário", "obrigatorio": False, "desc": "De quem ver (padrão: você)"},
        ],
        "exemplos": [
            {"cmd": "/conquistas", "desc": "Vê as suas conquistas."},
            {"cmd": "/conquistas membro:@amigo", "desc": "Vê as conquistas de outra pessoa."},
        ],
    },
    "retrospectiva": {
        "resumo": "Mostra o seu ano neste servidor em uma imagem.",
        "explicacao": "Reúne mensagens, XP, nível, conquistas, mini-games vencidos e a sua posição no ranking. Abre em 1º de dezembro e fica até 31 de janeiro; na virada do ano, os números são guardados e não mudam mais.",
        "args": [
            {"nome": "membro", "tipo": "Usuário", "obrigatorio": False, "desc": "De quem ver (padrão: você)"},
        ],
        "exemplos": [
            {"cmd": "/retrospectiva", "desc": "Vê a sua retrospectiva."},
            {"cmd": "/retrospectiva membro:@amigo", "desc": "Vê a de outra pessoa."},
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
    "config travas": {
        "resumo": "[Admin] Bloqueia ou libera comandos por canal e por cargo.",
        "explicacao": "Abre um painel. Escolha um canal ou cargo, clique em **Adicionar** e escreva os comandos. Em blacklist, os listados ficam bloqueados; em whitelist, só os listados funcionam. Use `diversao` para todos os comandos de diversão e `*` para tudo.",
        "args": [
            {"nome": "canal", "tipo": "Canal", "obrigatorio": False, "desc": "Abre direto as travas do canal."},
            {"nome": "cargo", "tipo": "Cargo", "obrigatorio": False, "desc": "Abre direto as travas do cargo."},
        ],
        "exemplos": [
            {"cmd": "/config travas", "desc": "Abre o painel com todas as travas."},
            {"cmd": "/config travas canal:#geral", "desc": "Abre as travas do canal."},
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
    "usuario": {
        "resumo": "Informações detalhadas de um usuário.",
        "explicacao": "ID, datas, boost, cargos e — se estiver no servidor — nível, XP e progresso.",
        "args": [
            {"nome": "membro", "tipo": "Membro", "obrigatorio": False, "desc": "Se vazio, mostra as suas infos."},
        ],
        "exemplos": [{"cmd": "/usuario @Usuario", "desc": "Vê infos do usuário."}],
    },
    "aura": {
        "resumo": "Mede a aura de hoje.",
        "explicacao": "Vai de -1.000 a +10.000 e muda uma vez por dia. É só brincadeira: não mexe em XP nem em moedas.",
        "args": [
            {"nome": "membro", "tipo": "Membro", "obrigatorio": False, "desc": "Se vazio, mede a sua."},
        ],
        "exemplos": [{"cmd": "/aura @Amigo", "desc": "Mede a aura de alguém."}],
        "notas": "Para desligar a diversão em um canal: `/config travas`, escolha o canal e adicione `diversao`.",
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
        "explicacao": "Gera um link e um QR Code do Mercado Pago (Pix, cartão ou boleto). Depois de pagar, clique em **Verificar pagamento**.",
        "args": [],
        "exemplos": [{"cmd": "/premium comprar", "desc": "Gera o QR Code de assinatura."}],
        "notas": "💳 Custo único de **R$ 15,00**. Ativação vitalícia automática após confirmação.",
    },
    "config voz": {
        "resumo": "[Premium] Configura o sistema de XP por voz.",
        "explicacao": "Ativa/desativa XP por tempo em call, define quanto XP por minuto e quantos usuários mínimo na call pra contar.",
        "args": [
            {"nome": "ativado", "tipo": "Booleano", "obrigatorio": False, "desc": "Liga/desliga o XP por voz."},
            {"nome": "multiplicador", "tipo": "Número", "obrigatorio": False, "desc": "XP por minuto."},
            {"nome": "min_usuarios", "tipo": "Número", "obrigatorio": False, "desc": "Mínimo de pessoas na call."},
        ],
        "exemplos": [
            {"cmd": "/config voz ativado:True multiplicador:5 min_usuarios:3", "desc": "5 XP/min a partir de 3 pessoas."},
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
            label="Servidor de Suporte", emoji="<:y_suporte:1585486277640200262>",
            style=discord.ButtonStyle.link,
            url="https://discord.gg/snGDwy79Rs",
        )
        b_invite = ui.Button(
            label="Convidar Bot", emoji="<:y_helper:1585486256023011338>",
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
                "<:negative:1566274395603738634> Este menu interativo não pertence a você. "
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
            f"-# {total_cmd} comandos. Detalhes de um deles: `/ajuda comando`"
        ))
        c.add_item(comp.separator())

        if lista:
            formatados = [
                f"{emoji} **/{nome}** · {desc}"
                for nome, desc, emoji in lista
            ]
            c.add_item(comp.text(_truncate("\n".join(formatados))))

        if categoria == "prem":
            c.add_item(comp.separator())
            c.add_item(comp.text(
                "<:y_gema:1585488812648173610> **Quer desbloquear todo o potencial?**\n"
                "Ative o nível Premium no seu servidor executando `/premium comprar`."
            ))

        return c

    def _container_inicio(self, interaction: discord.Interaction) -> ui.Container:
        total = _cached_count(self.bot)

        c = comp.container(accent=embeds.CLEAN)
        secoes = "\n".join(
            f"{info['emoji']} **{info['nome']}** · {info['desc']} ({len(COMANDOS.get(key, []))})"
            for key, info in CATEGORIAS.items() if key != "inicio"
        )
        c.add_item(comp.text(
            f"## <:y_poin:1585486269125886153> Ajuda do Poin\nSão **{total}** comandos. Escolha uma categoria no menu abaixo.\n\n{secoes}"
        ))
        c.add_item(comp.text(
            "-# `[Todos]` qualquer pessoa · `[Mod]` moderação · `[Staff]` staff do tribunal · `[Admin]` admin ou PoinMod · `[Premium]` servidor Premium"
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
            f"<:y_docs:1585486252973625426> **Explicação:**\n{explicacao}\n\n"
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
            cont.add_item(comp.text("<:y_caixa:1585488828825731133> **Argumentos / Parâmetros**\n" + "\n".join(args_txt)))

        if det.get("exemplos"):
            exemplos = "\n".join(
                f"• `{e['cmd']}`\n  └ <:y_suporte:1585486277640200262> _{e['desc']}_" for e in det["exemplos"]
            )
            cont.add_item(comp.separator())
            cont.add_item(comp.text(f"💡 **Exemplos Práticos**\n{exemplos}"))

        if det.get("notas"):
            cont.add_item(comp.separator())
            cont.add_item(comp.text(f"<:warning:1566274393787731978> **Notas Importantes**\n{det['notas']}"))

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
        description="[Todos] Abre a central de ajuda interativa do Poin.",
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
                    f"<:negative:1566274395603738634> O comando `{chave[:100]}` especificado não foi encontrado "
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
            return await _avisar("<:negative:1566274395603738634> Você não tem permissão para usar este comando.")

        if isinstance(original, app_commands.CommandOnCooldown):
            return await _avisar(
                f"<:y_tempo:1585488774459039787> Comando em cooldown. Tente em {original.retry_after:.1f}s."
            )

        await _avisar("<:negative:1566274395603738634> Ocorreu um erro ao processar o comando de ajuda. "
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