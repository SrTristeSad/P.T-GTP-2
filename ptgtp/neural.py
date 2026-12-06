"""MLP local do ELIZA Studio, adaptado para o P.T-GTP-2."""
import json
import math
import re
import unicodedata
from functools import lru_cache
from pathlib import Path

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

def predict(text, model=None):
    m=load_model() if model is None else model
    ids=features(text)
    h=[math.tanh(b+sum(row[i] for i in ids)) for row,b in zip(m['w1'],m['b1'])]
    z=[b+sum(a*v for a,v in zip(row,h)) for row,b in zip(m['w2'],m['b2'])]
    peak=max(z);e=[math.exp(v-peak) for v in z];s=sum(e)
    return dict(zip(LABELS,(v/s for v in e)))

def discard_reason(text):
    # Evaluate short independent lines, not whole chapters.
    if not 3<=len(text.split())<=45 or len(text)>400:return None
    try:p=predict(text)
    except (OSError,ValueError,KeyError,TypeError) as exc:
        raise ValueError('Modelo neural indisponível ou inválido.') from exc
    # Neural removal of noise needs independent lexical corroboration.
    # Private removal needs a first-person disclosure/credential cue.
    if p['noise']>=.90 and re.search(r'\b(?:clique|assine|cadastre|cookies|newsletter|patrocinado|assinantes|notificações|promoções|ofertas|desbloqueie|compartilhe|siga)\b',text,re.I):
        return 'ruido_neural'
    if p['private']>=.90 and re.search(r'\b(?:meu|minha|meus|minhas)\b',text,re.I) and re.search(r'\b(?:senha|cpf|rg|pix|token|credencial|endereço|telefone|celular|conta|cartão|passaporte|código)\b',text,re.I):
        return 'privacidade_neural'
    return None
