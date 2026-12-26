# Lista de convites permitidos: o código tem que ser igual, não só conter o texto
from cogs.moderation.automod import _convite_permitido

assert _convite_permitido("discord.gg/yngs", ["yngs"])
assert _convite_permitido("discord.gg/yngs", ["https://discord.gg/yngs/"])
assert _convite_permitido("discord.com/invite/yngs", ["discord.gg/YNGS".lower()])
assert not _convite_permitido("discord.gg/yngs-golpe", ["yngs"])
assert not _convite_permitido("discord.gg/outro", ["discord.gg"])
assert not _convite_permitido("discord.gg/yngs", [])
print("ok")
