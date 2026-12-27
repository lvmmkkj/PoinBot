"""GIFs do /interagir (nekos.best), separados à mão pelo casal que aparece na cena.

Só entra GIF em que dá para reconhecer quem está ali; a API não informa isso e mistura tudo.
"""
import random

_BASE = "https://nekos.best/api/v2"

# ação: (categoria, homem+mulher, mulher+mulher, homem+homem)
_GIFS = {
    "abracar": ("hug",
        "7d850fb2-5346-4323-b0d2-9d2bf025fd12 77ddc5f7-d8b8-44e9-9aee-a88532c4b051 6298d90b-5f62-4007-80e5-436646e7b1f7 "
        "a0fc88c6-a820-40b9-aa46-3ee273430ccc 47e30b67-b979-4dd5-9b06-720e5118f088 6729fa94-442a-4f75-bfae-4ab5ad644d39 "
        "2c898eb2-71a0-4cf2-a79c-176510764d80 58dbf5cc-ce66-43e3-b766-bcd1e30a37c8",
        "54243578-3314-414e-9e49-6f3f15872041 ad10b45c-5db2-4392-a40c-5b459749dfe6 63af9168-20da-42f8-a3f3-0299743f513c "
        "586f02c9-0a19-4f51-951f-341836ea2f86 b79d54c4-5f10-4ae5-b125-448628c616f8 b88337e8-2f63-4744-b7d7-f87ecf764ee0",
        "ce254d50-af8f-4b3a-acce-f62aa8b08227"),
    "cafune": ("pat",
        "4d358d31-771b-4079-97f9-efb27e830100 1a35a642-82c2-44b4-b179-8513a598fd87 9178cdf7-a94b-45f4-a99f-9d05c50b1f9e "
        "dda755a6-43e1-41d1-85bd-2dd2582f8b96",
        "c4ff0caa-30c4-4a78-b345-0f6241bcad41 2c99b415-49fa-4e5c-8835-57a840e95730 b9346ef0-c2f2-41e2-ba5a-926e64820db8",
        ""),
    "highfive": ("highfive",
        "204b3ce5-25e8-47ca-98d0-995d18247df1 34128265-2435-4b77-88a5-faef97d93269 2064e32c-d3e6-44a6-9789-4501666a2193 "
        "1086551d-a74d-4ff4-a3e9-643783ee2ec6 677d8f5b-44f3-4813-8574-b63c6316be95",
        "d64db3fa-3754-4bce-8e5b-1cbe9c5071c6 335a1017-e2f3-4476-9cfb-b087c7767613 4fab0d0a-9f9c-495d-b792-66d100191ca0",
        "8f8e0bef-35ce-4625-bf0c-888b134e1f0a 04825fb0-9e88-47a6-a4a6-0ca476c75101 fd896b88-d900-44b4-bfc5-6c0682395670 "
        "3cbf943f-0c34-4f7d-849b-5146a3cf166e 40a1c117-1d48-447a-a519-d60c4bfce2a9 291a8d52-13b4-4d67-bfc7-8e62891688ad"),
    "cutucar": ("poke",
        "94eafdbd-53ee-4455-a66d-5f3cecd0bfad 66947369-a46c-47cf-9df8-7c251eade111 7894e228-0399-4af3-a052-32f8e7d75cc7 "
        "047685b4-079d-4be4-8a88-c554ca4505d3 4cab0091-4056-4991-a8c9-c505dee0badc 00180bac-2e91-4d03-aed4-2140160e2f61",
        "64a953b1-180d-49d8-94ef-2fbde6818a81 03f0e51e-fc34-45e6-8a45-1e9a196e4658",
        ""),
    "morder": ("bite",
        "e8ab85de-20a4-4200-aff9-a961594dc5ce 8eff9300-558a-45a7-9567-366e91dd0b86",
        "b7c32bea-3d63-4881-b386-880d53d56862 fff040c2-40fa-4672-8514-9120929a3c26",
        "48ec2f3c-6488-4505-b4fa-e3d702dd2913"),
    "tapa": ("slap",
        "ba438394-0f02-4d41-8caf-8fcd560888b8 52955ed4-f41c-4515-8cc7-6d0a4db6b717 c3f1a858-7a38-492e-8a55-9e819ac6a886 "
        "0ab9558a-e9ac-4fd6-92a1-c66c804c8e5d",
        "6f36f10a-bd8d-4a48-a072-d32bb480d767 4ff69414-f382-461b-a706-bdf2a569eef9",
        ""),
    "dancar": ("dance",
        "1ddd4502-a500-4ccf-a216-ad5a8d255e4c 5304c19a-dbb5-4a68-a88e-c5f9705ab67e 842e63de-33c2-436d-9002-6e3bf7906286",
        "6a484481-16a9-45fe-882c-2633254ba300 2cc51c2d-745c-4e6e-866d-80d01f31712e fe1e4db8-68ff-4d66-be9b-572daad1a475",
        "2fa17d31-404a-4d50-b092-4448d403a59e"),
    "cafe": ("feed",
        "516af7aa-1e5a-4398-b136-b3114ff4e8ea c55219a3-eea0-46e1-9812-c2d6cb5b9ad4",
        "f40b59f3-66ef-4d52-b88c-d107779de644 cc028612-ef54-44b0-b475-50023a78db57 56d07f89-f433-4bf4-98c9-aa5efbe7dbe4 "
        "ef51dbc1-b93b-47d8-8fa4-0c22e9068ef4",
        ""),
}


def escolher_gif(acao: str, a: str | None = None, b: str | None = None) -> str | None:
    """Os dois com gênero: só GIF daquele casal (sem GIF é melhor que GIF errado). Senão, qualquer um."""
    if acao not in _GIFS:
        return None
    categoria, hm, mm, hh = _GIFS[acao]
    if a and b:
        pool = {"mm": mm, "hh": hh}.get(a + b, hm).split()
    else:
        pool = f"{hm} {mm} {hh}".split()
    return f"{_BASE}/{categoria}/{random.choice(pool)}.gif" if pool else None
