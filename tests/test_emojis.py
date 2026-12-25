"""Os emojis dos embeds e das insígnias precisam ser os mesmos registrados no bot."""
from pathlib import Path

from bot.bootstrap import LevelBot
from cogs.commands import profile
from utils import embeds

bot = type("B", (), {})()
LevelBot._registrar_emojis(bot)
registrados = set(vars(bot).values())
for nome in ("CORRECT", "INCORRECT", "WARNING", "STAR", "GEM", "STREAK"):
    assert getattr(embeds, nome) in registrados, nome
fonte = Path(profile.__file__).read_text(encoding="utf-8")
for antigo in ("poin_staff", "poin_beta_user", "poin_premium", "poin_dev", "poin_star"):
    assert antigo not in fonte, antigo
assert not [e for e in registrados if "poin_" in e], "emojis poin_ foram apagados da aplicação"
print("ok")
