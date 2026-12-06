# P.T-GTP-2 — v2 (alpha)

Preparação local de datasets para modelos de linguagem, sem remover pontuação, maiúsculas ou palavras gramaticais.

## Instalação

Python 3.10 ou superior. Não use o instalador legado.

```sh
python -m venv .venv
# Linux/macOS: source .venv/bin/activate
# Windows PowerShell: .venv\Scripts\Activate.ps1
python -m pip install .
```

## Uso

```sh
ptgtp entrada_txt datasets/treino.jsonl
ptgtp conversa.txt datasets/chat.jsonl --whatsapp
ptgtp dados.csv datasets/textos.jsonl --field mensagem
python -m unittest discover -s tests -v
```

TXT, JSON, JSONL e CSV em UTF-8. JSON aceita uma lista ou objeto com campo textual (padrão: text). O modo WhatsApp trata mensagens individuais, não pares de diálogo. O resultado contém registros com campo text e um relatório de contagens no terminal.

A saída não pode existir previamente nem ficar dentro da pasta de entrada. Os originais não são alterados.

O mascaramento de e-mails, CPF, telefones e URLs é heurístico e ativado por padrão; não garante anonimização completa (nomes, endereços e outras informações ainda podem aparecer). Revise dados antes de compartilhar ou treinar. Use apenas dados autorizados. Não publique datasets pessoais no Git.

A deduplicação é exata após normalização e mascaramento. A tokenização específica de modelos, divisão treino/validação, PDF/DOCX, análise neural e interface gráfica são etapas futuras. Os scripts históricos permanecem para referência, mas não são recomendados.

