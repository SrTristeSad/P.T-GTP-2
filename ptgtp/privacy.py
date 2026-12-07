"""Detecção local de dados pessoais com padrões estruturais e contexto explícito."""
import re
from collections import Counter

FLAGS = re.IGNORECASE
MASK = r"\[(?:EMAIL|CPF|PHONE|URL|DADO_PRIVADO|RG|CEP|CNPJ|CARD|BIRTH_DATE|NAME|ADDRESS)\]"
EMAIL = re.compile(r"[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}")
URL = re.compile(r"(?:https?://|www\.)[^\s<>\[\]]+", FLAGS)
CPF_FORMAT = re.compile(r"(?<!\w)\d{3}\.\d{3}\.\d{3}-\d{2}(?!\w)")
CPF_BARE = re.compile(r"(?<!\w)\d{11}(?!\w)")
PHONE_FORMAT = re.compile(r"(?<!\w)(?:\+55[ \t-]*)?(?:\(\d{2}\)[ \t-]*|\d{2}[ \t-]+)9?\d{4}[ \t-]?\d{4}(?!\w)")
PHONE_BARE = re.compile(r"(?<!\w)[1-9]\d(?:9\d{8}|[2-5]\d{7})(?!\w)")
CNPJ_FORMAT = re.compile(r"(?<!\w)\d{2}\.\d{3}\.\d{3}/\d{4}-\d{2}(?!\w)")
# Campos reconhecidos por rótulo; o rótulo e a pontuação externa são preservados.
FIELDS = (
    ("CPF", r"\bcpf[ \t]*(?::|=|é\b)?[ \t]*", r"\d{3}\.?\d{3}\.?\d{3}-?\d{2}(?!\d)"),
    ("CNPJ", r"\bcnpj[ \t]*(?::|=|é\b)?[ \t]*", r"\d{2}\.?\d{3}\.?\d{3}/?\d{4}-?\d{2}(?!\d)"),
    ("PHONE", r"\b(?:telefone|celular|whatsapp|fone)[ \t]*(?::|=|é\b)[ \t]*", r"(?:\+55[ \t-]*)?(?:\(\d{2}\)|\d{2})?[ \t-]*9?\d{4}[ \t-]?\d{4}(?!\d)"),
    ("RG", r"\brg[ \t]*(?::|=|é\b)[ \t]*", r"\d{1,2}\.?\d{3}\.?\d{3}-?[\dXx](?!\w)"),
    ("CEP", r"\bcep[ \t]*(?::|=|é\b)?[ \t]*", r"\d{5}-?\d{3}(?!\d)"),
    ("BIRTH_DATE", r"\b(?:data de nascimento|nascimento|nasci em)[ \t]*(?::|=|é\b)?[ \t]*", r"\d{1,2}[/.-]\d{1,2}[/.-]\d{2,4}(?!\d)"),
    ("DADO_PRIVADO", r"\b(?:minha senha|meu token|chave privada|chave de api|código de verificação|senha do wi-fi|senha da conta|senha do banco|chave pix)[ \t]*(?::|=|é\b)[ \t]*", r"""(?:"[^"\n]+"|'[^'\n]+'|[^\s,;!\?\[\]]+)"""),
)
NAME = re.compile(
    r"(?P<prefix>(?i:\b(?:meu nome completo|nome completo|nome do titular)[ \t]*(?::|=|é\b)[ \t]*))"
    r"(?P<value>[A-ZÀ-ÖØ-Þ][a-zà-öø-ÿ]+(?:[ \t]+(?:(?:da|de|do|das|dos|e)[ \t]+)?[A-ZÀ-ÖØ-Þ][a-zà-öø-ÿ]+){1,5})"
)
ADDRESS = re.compile(
    r"(?P<prefix>\b(?:meu endereço(?: residencial| completo| de casa)?|endereço residencial|endereço completo|resido em|moro em)[ \t]*(?::|=|é\b)?[ \t]*)"
    r"(?P<value>(?:rua|avenida|av\.|travessa|alameda|estrada|praça)[ \t]+[^\n;!?]{2,100}?[ \t]*,?[ \t]+(?:n[º°o.]?[ \t]*)?\d{1,6}(?!\d))",
    FLAGS,
)
CONTEXT_CUE = re.compile(r"\b(?:meu|minha)[ \t]+(?:endereço|nome completo|senha|token|cpf|rg|telefone|celular|cartão|conta|data de nascimento)\b|\b(?:moro|resido)[ \t]+em\b", FLAGS)


def _cpf_valid(value):
    if len(set(value)) == 1:
        return False
    nums = [int(n) for n in value]
    for size in (9, 10):
        digit = (sum(n * weight for n, weight in zip(nums[:size], range(size + 1, 1, -1))) * 10) % 11
        if (0 if digit == 10 else digit) != nums[size]:
            return False
    return True


def _card_valid(value):
    digits = [int(c) for c in value if c.isdigit() and c.isascii()]
    if not 13 <= len(digits) <= 19 or len(set(digits)) < 2:
        return False
    total = 0
    for i, d in enumerate(reversed(digits)):
        total += (d * 2 - 9 if d > 4 else d * 2) if i % 2 else d
    return total % 10 == 0


CARD = re.compile(r"(?P<prefix>\b(?:número do cartão|cartão de crédito|cartão de débito)[ \t]*(?::|=|é\b)[ \t]*)(?P<value>\d(?:[ \t-]?\d){12,18})(?!\d)", FLAGS)


def redact(text):
    counts = Counter()

    def apply(pattern, label, *, field=False, valid=None):
        nonlocal text
        def replace(match):
            value = match.group("value") if field else match.group()
            if valid and not valid(value):
                return match.group()
            if label == "URL":
                # Evita absorver pontuação que termina a frase.
                trimmed = value.rstrip(".,;:!?)")
                suffix = value[len(trimmed):]
            elif label == "DADO_PRIVADO" and not value.startswith(("'", '"')):
                trimmed = value.rstrip(".")
                suffix = value[len(trimmed):]
            else:
                suffix = ""
            counts[label] += 1
            return (match.group("prefix") if field else "") + f"[{label}]" + suffix
        text = pattern.sub(replace, text)

    # URLs inteiras antes de campos: parâmetros podem conter identificadores.
    apply(URL, "URL")
    # Credenciais e campos explícitos precedem as heurísticas genéricas.
    for label, prefix, value in FIELDS:
        apply(re.compile(f"(?P<prefix>{prefix})(?P<value>{value})", FLAGS), label, field=True)
    apply(CARD, "CARD", field=True, valid=_card_valid)
    apply(NAME, "NAME", field=True)
    apply(ADDRESS, "ADDRESS", field=True)
    apply(EMAIL, "EMAIL")
    apply(CNPJ_FORMAT, "CNPJ")
    apply(CPF_FORMAT, "CPF")
    apply(PHONE_FORMAT, "PHONE")
    apply(CPF_BARE, "CPF", valid=_cpf_valid)
    apply(PHONE_BARE, "PHONE")
    return text, dict(counts)


def has_unresolved_context(text):
    """Sinaliza menções sensíveis que ainda não têm um marcador na mesma frase."""
    for line in re.split(r"[\n;!?]", text):
        cues = list(CONTEXT_CUE.finditer(line))
        for i, cue in enumerate(cues):
            end = cues[i + 1].start() if i + 1 < len(cues) else len(line)
            if not re.search(MASK, line[cue.end():end]):
                return True
    return False
