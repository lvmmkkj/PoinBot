"""Definições de conquistas do Poin (por servidor)."""

# (id, emoji, nome, descrição, campo, meta)
# campo: level | message_count | voice_horas | streak | wins | prestige | podio
CONQUISTAS = [
    ("nivel_5", "🌱", "Primeiros Passos", "Chegue ao nível 5", "level", 5),
    ("nivel_10", "🌿", "Em Crescimento", "Chegue ao nível 10", "level", 10),
    ("nivel_25", "🌳", "Veterano", "Chegue ao nível 25", "level", 25),
    ("nivel_50", "🏔️", "Lenda Local", "Chegue ao nível 50", "level", 50),
    ("nivel_100", "👑", "Imortal", "Chegue ao nível 100", "level", 100),
    ("msg_100", "💬", "Tagarela", "Envie 100 mensagens", "message_count", 100),
    ("msg_1000", "🗨️", "Falante", "Envie 1.000 mensagens", "message_count", 1000),
    ("msg_10000", "📢", "Megafone", "Envie 10.000 mensagens", "message_count", 10000),
    ("msg_50000", "📡", "Antena Humana", "Envie 50.000 mensagens", "message_count", 50000),
    ("call_1", "🎧", "Primeira Call", "Fique 1 hora em call", "voice_horas", 1),
    ("call_10", "🎙️", "Frequentador", "Fique 10 horas em call", "voice_horas", 10),
    ("call_100", "📻", "Morador da Call", "Fique 100 horas em call", "voice_horas", 100),
    ("call_500", "🛋️", "Mobília da Call", "Fique 500 horas em call", "voice_horas", 500),
    ("streak_7", "🔥", "Semana Ativa", "Mantenha 7 dias de sequência", "streak", 7),
    ("streak_30", "☄️", "Mês de Fogo", "Mantenha 30 dias de sequência", "streak", 30),
    ("streak_100", "🌋", "Inabalável", "Mantenha 100 dias de sequência", "streak", 100),
    ("jogos_10", "🎮", "Jogador", "Vença 10 mini-games", "wins", 10),
    ("jogos_100", "🕹️", "Campeão dos Jogos", "Vença 100 mini-games", "wins", 100),
    ("podio", "🏁", "Pódio da Temporada", "Termine uma temporada no top 3", "podio", 1),
    ("prestigio_1", "⭐", "Prestígio", "Suba de prestígio 1 vez", "prestige", 1),
    ("prestigio_5", "🌟", "Prestígio Alto", "Suba de prestígio 5 vezes", "prestige", 5),
]

POR_ID = {c[0]: c for c in CONQUISTAS}


def valor_campo(row: dict, campo: str) -> int:
    if campo == "voice_horas":
        return int(row.get("voice_seconds") or 0) // 3600
    return int(row.get(campo) or 0)


def atingidas(row: dict) -> set[str]:
    """IDs de conquistas que os dados de `row` já cumprem."""
    return {c[0] for c in CONQUISTAS if valor_campo(row, c[4]) >= c[5]}
