"""Avaliação não destrutiva de qualidade; sinais, não uma nota de aprovação."""
import re
from collections import Counter
from .neural import discard_reasons
from .privacy import MASK, has_unresolved_context

WORD = re.compile(r"\w+", re.UNICODE)
MOJIBAKE = re.compile(r"[\ufffd]|(?:Ã[©£§¡³ºµ]|Â[\xa0©®])")


def assess(text, *, neural=True, batch_size=128, check_cancel=None, device="cpu"):
    flags = set()
    words = WORD.findall(text)
    visible = sum(not c.isspace() for c in text)
    alnum = sum(c.isalnum() for c in text)
    useful = re.sub(MASK, "", text)
    if has_unresolved_context(text):
        flags.add("contexto_privado_nao_resolvido")
    if not any(c.isalnum() for c in useful):
        flags.add("sem_conteudo_alfanumerico")
    if MOJIBAKE.search(text):
        flags.add("possivel_codificacao_danificada")
    if visible >= 40 and alnum / visible < 0.35:
        flags.add("muitos_simbolos")
    if len(words) >= 30:
        frequencies = Counter(w.casefold() for w in words)
        if frequencies.most_common(1)[0][1] / len(words) >= 0.45:
            flags.add("repeticao_excessiva")
    if neural:
        for reason in discard_reasons(text.splitlines(), batch_size=batch_size, device=device):
            if check_cancel:
                check_cancel()
            if reason == "ruido_neural":
                flags.add("possivel_ruido_neural")
            elif reason == "privacidade_neural":
                flags.add("possivel_dado_privado_neural")
    return {"words": len(words), "characters": len(text), "flags": sorted(flags)}


def new_summary():
    return {"reviewed": 0, "flagged": 0, "unflagged": 0, "words": 0,
            "characters": 0, "flags": {}}


def accumulate(summary, result):
    summary["reviewed"] += 1
    summary["flagged" if result["flags"] else "unflagged"] += 1
    for field in ("words", "characters"):
        summary[field] += result[field]
    for flag in result["flags"]:
        summary["flags"][flag] = summary["flags"].get(flag, 0) + 1
