"""Filtros conservadores e classificação neural local, sem paráfrase."""
import re
from collections import Counter
from .neural import discard_reasons, torch_model

NOISE = re.compile(r"^(?:publicidade|advertisement|anúncios?|continua após a publicidade|continue lendo|leia também|inscreva-se na newsletter|aceitar todos os cookies|todos os direitos reservados)[.!:\s]*$", re.I)
PAGE = re.compile(r"^(?:página|page)\s+\d+(?:\s+(?:de|of)\s+\d+)?$", re.I)
LINK = re.compile(r"https?://[^\s<>]+|www\.[^\s<>]+", re.I)
SECRET = re.compile(r"(?P<label>\b(?:minha senha|meu token|chave privada|chave de api|código de verificação|senha do wi-fi|senha da conta|senha do banco|chave pix|meu endereço(?: residencial| completo| de casa)?|meu nome completo|minha data de nascimento)\s*(?:é\b|:|=)\s*)[^\n]+", re.I)


def _documentary(category):
    return category in {"article", "other", "educational"}


def clean_contents(items, *, neural=True, privacy=True, batch_size=128, check_cancel=None):
    """Limpa um grupo de registros, agrupando linhas curtas de fontes distintas."""
    prepared = []
    if neural:
        torch_model()
    for text, category in items:
        if check_cancel:
            check_cancel()
        counts = Counter()
        lines = []
        if category is None:  # Registro previamente limpo na biblioteca.
            prepared.append((text, category, None, counts))
            continue
        documentary = _documentary(category)
        for line in text.split("\n"):
            if documentary and (NOISE.fullmatch(line) or PAGE.fullmatch(line) or LINK.fullmatch(line)):
                counts["ruido_documental"] += 1
                continue
            if privacy:
                line, n = SECRET.subn(lambda m: m.group("label") + "[DADO_PRIVADO]", line)
                if n:
                    counts["credenciais_ou_dados"] += n
            lines.append(line)
        prepared.append((text, category, lines, counts))

    candidates = (line for _, category, lines, _ in prepared
                  if lines is not None and (_documentary(category) or privacy)
                  for line in lines)
    reasons = iter(discard_reasons(candidates, batch_size=batch_size)) if neural else iter(())
    for original, category, lines, counts in prepared:
        if check_cancel:
            check_cancel()
        if lines is None:
            yield original, {}
            continue
        documentary = _documentary(category)
        retained = []
        for line in lines:
            if check_cancel:
                check_cancel()
            reason = next(reasons) if neural and (documentary or privacy) else None
            if documentary and reason == "ruido_neural":
                counts["ruido_neural"] += 1
                continue
            if privacy and reason == "privacidade_neural":
                counts["alerta_privacidade_neural"] += 1
            retained.append(line)
        cleaned = "\n".join(retained)
        if documentary:
            paragraphs = re.split(r"\n\s*\n", cleaned)
            unique = []
            for paragraph in paragraphs:
                if unique and len(paragraph.strip()) >= 40 and paragraph == unique[-1]:
                    counts["paragrafos_duplicados"] += 1
                    continue
                unique.append(paragraph)
            cleaned = "\n\n".join(unique)
        yield cleaned.strip(), dict(counts)


def clean_content(text, category, *, neural=True, privacy=True):
    return next(clean_contents([(text, category)], neural=neural, privacy=privacy))
