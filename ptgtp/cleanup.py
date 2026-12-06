"""Filtros conservadores e classificação neural local, sem paráfrase."""
import re
from collections import Counter
from .neural import discard_reason, torch_model

NOISE = re.compile(r"^(?:publicidade|advertisement|anúncios?|continua após a publicidade|continue lendo|leia também|inscreva-se na newsletter|aceitar todos os cookies|todos os direitos reservados)[.!:\s]*$", re.I)
PAGE = re.compile(r"^(?:página|page)\s+\d+(?:\s+(?:de|of)\s+\d+)?$", re.I)
LINK = re.compile(r"https?://[^\s<>]+|www\.[^\s<>]+", re.I)
SECRET = re.compile(r"(?P<label>\b(?:minha senha|meu token|chave privada|chave de api|código de verificação|senha do wi-fi|senha da conta|senha do banco|chave pix|meu endereço(?: residencial| completo| de casa)?|meu nome completo|minha data de nascimento)\s*(?:é\b|:|=)\s*)[^\n]+", re.I)


def clean_content(text, category, *, neural=True, privacy=True):
    """Remove somente linhas de ruído em categorias documentais; preserva ficção e código."""
    counts = Counter()
    documentary = category in {"article", "other", "educational"}
    if neural:
        torch_model()
    lines = []
    for line in text.split("\n"):
        if documentary and (NOISE.fullmatch(line) or PAGE.fullmatch(line) or LINK.fullmatch(line)):
            counts["ruido_documental"] += 1
            continue
        if privacy:
            line, n = SECRET.subn(lambda m: m.group("label") + "[DADO_PRIVADO]", line)
            if n:
                counts["credenciais_ou_dados"] += n
        reason = discard_reason(line) if neural and (documentary or privacy) else None
        if documentary and reason == "ruido_neural":
            counts["ruido_neural"] += 1
            continue
        # Privacy classification without an exact span is a review signal, not deletion.
        if privacy and reason == "privacidade_neural":
            counts["alerta_privacidade_neural"] += 1
        lines.append(line)
    cleaned = "\n".join(lines)
    if documentary:
        paragraphs = re.split(r"\n\s*\n", cleaned)
        retained = []
        for paragraph in paragraphs:
            if retained and len(paragraph.strip()) >= 40 and paragraph == retained[-1]:
                counts["paragrafos_duplicados"] += 1
                continue
            retained.append(paragraph)
        cleaned = "\n\n".join(retained)
    return cleaned.strip(), dict(counts)
