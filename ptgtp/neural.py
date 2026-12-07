"""Classificador neural P.T-GTP-2, executado com PyTorch."""
import json
import re
import unicodedata
from functools import lru_cache
from pathlib import Path
from .hardware import resolve_device, DeviceError

LABELS=('useful','noise','private')
DIM=384
HIDDEN=24
MODEL=Path(__file__).with_name('preparation-model.json')

def features(text):
    # Stable hashed word unigrams/bigrams and structural indicators.
    s=''.join(c for c in unicodedata.normalize('NFD',text.casefold()) if not unicodedata.combining(c))
    words=re.findall(r'\w+',s)[:96]
    keys=['w:'+w for w in words]+['b:'+a+' '+b for a,b in zip(words,words[1:])]
    ids=set()
    for k in keys:
        h=2166136261
        for c in k:h=((h^ord(c))*16777619)&0xffffffff
        ids.add(h%(DIM-8))
    flags=(bool(re.search(r'\d',text)),bool(re.search(r'[:=]',text)),bool(re.search(r'@|https?://',text)),
           len(words)<5,len(words)>20,text.endswith('?'),text.endswith('!'),True)
    ids.update(DIM-8+i for i,v in enumerate(flags) if v)
    return sorted(ids)

@lru_cache(maxsize=1)
def load_model():
    m=json.loads(MODEL.read_text(encoding='utf-8'))
    if m.get('format')!='eliza-preparation-mlp-1' or m.get('labels')!=list(LABELS) or len(m['w1'])!=HIDDEN or len(m['b1'])!=HIDDEN or len(m['w2'])!=3 or len(m['b2'])!=3:
        raise ValueError('Modelo de preparação incompatível.')
    if any(len(r)!=DIM for r in m['w1']) or any(len(r)!=HIDDEN for r in m['w2']):raise ValueError('Dimensões inválidas.')
    return m

@lru_cache(maxsize=1)
def torch_model(device="cpu"):
    """Importação tardia: o processamento convencional não exige PyTorch."""
    try:
        import torch
        from torch import nn
    except (ImportError, OSError) as exc:
        raise DeviceError("PyTorch indisponível. Instale o extra neural ou desktop.") from exc

    target = resolve_device(device)
    weights = load_model()
    model = nn.Sequential(
        nn.Linear(DIM, HIDDEN),
        nn.Tanh(),
        nn.Linear(HIDDEN, len(LABELS)),
    ).to(device="cpu", dtype=torch.float32)
    with torch.no_grad():
        model[0].weight.copy_(torch.tensor(weights["w1"], dtype=torch.float32))
        model[0].bias.copy_(torch.tensor(weights["b1"], dtype=torch.float32))
        model[2].weight.copy_(torch.tensor(weights["w2"], dtype=torch.float32))
        model[2].bias.copy_(torch.tensor(weights["b2"], dtype=torch.float32))
    try:
        model = model.to(target)
        model.eval()
        with torch.inference_mode():
            probe = torch.zeros((1, DIM), dtype=torch.float32).to(target)
            torch.softmax(model(probe), dim=1).cpu()
    except (RuntimeError, NotImplementedError, OSError) as exc:
        raise DeviceError("Falha ao inicializar o modelo no dispositivo selecionado. Nenhuma troca automática para CPU.") from exc
    return model


def predict_many(texts, batch_size=128, *, device="cpu"):
    """Inferência em lotes, com memória limitada pelo tamanho do lote."""
    from itertools import islice

    if batch_size < 1:
        raise ValueError("Lote inválido")
    model = torch_model(device)
    target = next(model.parameters()).device
    import torch

    iterator = iter(texts)
    while batch := list(islice(iterator, batch_size)):
        x = torch.zeros((len(batch), DIM), dtype=torch.float32, device="cpu")
        for row, text in enumerate(batch):
            x[row, features(text)] = 1.0
        try:
            with torch.inference_mode():
                probabilities = torch.softmax(model(x.to(target)), dim=1).cpu().tolist()
        except (RuntimeError, NotImplementedError, OSError) as exc:
            raise DeviceError("Falha de inferência no dispositivo selecionado. Nenhuma troca automática para CPU.") from exc
        for values in probabilities:
            yield dict(zip(LABELS, values))


def predict(text, *, device="cpu"):
    return next(predict_many([text], device=device))


def _eligible(text):
    return 3 <= len(text.split()) <= 45 and len(text) <= 400


def _reason(text, p):
    # Neural removal of noise needs independent lexical corroboration.
    # Private removal needs a first-person disclosure/credential cue.
    if p['noise']>=.90 and re.search(r'\b(?:clique|assine|cadastre|cookies|newsletter|patrocinado|assinantes|notificações|promoções|ofertas|desbloqueie|compartilhe|siga)\b',text,re.I):
        return 'ruido_neural'
    if p['private']>=.90 and re.search(r'\b(?:meu|minha|meus|minhas)\b',text,re.I) and re.search(r'\b(?:senha|cpf|rg|pix|token|credencial|endereço|telefone|celular|conta|cartão|passaporte|código)\b',text,re.I):
        return 'privacidade_neural'
    return None

def discard_reasons(texts, batch_size=128, *, device="cpu"):
    """Retorna um resultado por linha, na ordem original."""
    from itertools import islice
    if not 1 <= batch_size <= 4096:
        raise ValueError("Tamanho de lote inválido")
    iterator = iter(texts)
    while batch := list(islice(iterator, batch_size)):
        eligible = [text for text in batch if _eligible(text)]
        predictions = iter(predict_many(eligible, batch_size=batch_size, device=device)) if eligible else iter(())
        for text in batch:
            yield _reason(text, next(predictions)) if _eligible(text) else None


def discard_reason(text, *, device="cpu"):
    return next(discard_reasons([text], device=device))
