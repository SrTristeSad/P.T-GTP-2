# P.T-GTP-2 — v2 (alpha)

Preparação local de datasets para modelos de linguagem, sem remover pontuação, maiúsculas ou palavras gramaticais.

## Instalação

Python 3.10 ou superior. Não use o instalador legado.

```sh
python -m venv .venv
# Linux/macOS: source .venv/bin/activate
# Windows PowerShell: .venv\Scripts\Activate.ps1
python -m pip install .
# Opcional: suporte PDF e DOCX
python -m pip install ".[documents]"
```

## Uso

```sh
ptgtp entrada_txt datasets/treino.jsonl
ptgtp conversa.txt datasets/chat.jsonl --whatsapp
ptgtp dados.csv datasets/textos.jsonl --field mensagem
ptgtp entrada_txt datasets/treino.jsonl --validation-output datasets/validacao.jsonl --validation-fraction 0.2 --seed 42
python -m unittest discover -s tests -v
```

TXT, JSON, JSONL, CSV e HTML em UTF-8; PDF e DOCX com o extra documents. O HTML não executa scripts nem carrega recursos externos. PDF digitalizado sem texto requer OCR externo. JSON aceita uma lista ou objeto com campo textual (padrão: text). O modo WhatsApp trata mensagens individuais, não pares de diálogo. O resultado contém registros com campo text e um relatório de contagens no terminal.

A saída não pode existir previamente nem ficar dentro da pasta de entrada. Os originais não são alterados.

O mascaramento de e-mails, CPF, telefones e URLs é heurístico e ativado por padrão; não garante anonimização completa (nomes, endereços e outras informações ainda podem aparecer). Revise dados antes de compartilhar ou treinar. Use apenas dados autorizados. Não publique datasets pessoais no Git.

A deduplicação é exata após normalização e mascaramento. A divisão opcional usa arquivos-fonte inteiros e uma semente reproduzível; duplicatas exatas são excluídas globalmente, com prioridade para treinamento. A fração é aproximada em número de arquivos, não tokens. Exige pelo menos dois arquivos com dados independentes; não detecta ainda trechos semelhantes em documentos diferentes. A tokenização específica de modelos, análise neural e interface gráfica são etapas futuras. Os scripts históricos permanecem para referência, mas não são recomendados.

