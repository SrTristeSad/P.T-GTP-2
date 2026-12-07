# P.T-GTP-2 — v2 (alpha)

Preparação local de datasets para modelos de linguagem, sem remover pontuação, maiúsculas ou palavras gramaticais.

## Studio — aplicativo gráfico

A interface desktop é o modo recomendado de uso. Selecione arquivos ou pastas, configure a limpeza, escolha o destino e clique em **Preparar dataset**. O processamento roda em segundo plano dentro do aplicativo, com progresso por arquivo, cancelamento cooperativo e relatório de resultados. Não há envio dos textos para servidores.

### Biblioteca de textos e pasta de entrada

Escolha uma pasta de entrada local (o Studio lembra essa configuração). Na aba principal **Biblioteca de textos**, cole conteúdo ou clique em **Escolher arquivo** (TXT, Markdown, HTML, PDF ou DOCX, até 2 MiB de arquivo e texto extraído), informe título, categoria e origem opcional. **Visualizar limpeza** mostra a prévia; **Limpar e salvar texto** grava o original e os registros limpos no mesmo arquivo local. A lista e os contadores são atualizados após salvar. Pesquise por título ou categoria; selecione **Abrir / revisar** para editar um documento e salvar no mesmo arquivo. **Excluir documento** exige confirmação e não remove arquivos externos. Uma edição não sobrescreve uma revisão externa detectada antes do salvamento. O PDF precisa ter camada textual. A aba **Preparar dataset** concentra as configurações de exportação. Cada texto vira um arquivo independente, sem criar uma pasta por documento. É possível importar arquivos individuais adicionais sem movê-los.

Ao preparar o dataset, o Studio lê os arquivos suportados da pasta escolhida (inclusive subpastas) e os arquivos adicionais. A categoria WhatsApp aplica o parser automaticamente durante a limpeza; as demais preservam a estrutura textual. A exportação usa a versão limpa quando disponível, sem reaplicar o parser de WhatsApp. A opção de desativar mascaramento na exportação não desfaz o mascaramento já salvo na biblioteca. Para TXT externos, o modo WhatsApp continua opcional. Título, origem e categoria ficam nos originais e não são incluídos no JSONL de treinamento. Os originais podem conter dados pessoais: mantenha a pasta privada e escolha uma saída fora dela.

### Preparação neural local

A biblioteca executa o classificador MLP com PyTorch: 384 entradas, 24 neurônios ocultos e 3 classes, com 9.315 parâmetros. Os pesos iniciais foram preservados da versão anterior e estão incluídos no pacote. A inferência usa float32, modo de avaliação e inferência sem gradientes. CPU é o padrão; dispositivos GPU podem ser selecionados quando disponíveis. Não requer GPU nem conexão à internet após a instalação. A inferência agrupa até 128 linhas por lote por padrão; o motor de limpeza agrupa até 32 registros por vez dentro de cada arquivo. A opção **Limpeza inteligente com PyTorch** na aba Preparar dataset está ativada por padrão; escolha a categoria dos arquivos externos, enquanto os registros da biblioteca mantêm sua categoria original. Registros já limpos não passam novamente pela classificação contextual. O relatório mostra remoções e alertas; suspeitas de privacidade não são excluídas automaticamente. Não houve novo treinamento.

Os filtros removem linhas reconhecidas de publicidade, navegação, paginação e parágrafos adjacentes duplicados apenas nas categorias documentais. A classificação neural precisa de um sinal lexical adicional para remover ruído. Ficção, diálogos e documentação técnica não recebem essa remoção. Credenciais explícitas são mascaradas pelo detector de privacidade compartilhado; suspeitas neurais de privacidade sem identificação precisa do trecho geram alertas, não exclusão automática.

A caixa **Usar análise neural local** permite desativar a classificação. O original é mantido; a exportação usa a versão limpa salva na biblioteca. Arquivos externos podem receber a limpeza avançada ou apenas filtros básicos. A CLI exige --advanced para habilitá-la. O classificador não é um LLM, não corrige gramática, não garante anonimização nem possui métricas de precisão validadas neste projeto.

### Privacidade contextual

O detector local é compartilhado pela biblioteca e pela exportação. Além de e-mail, telefone, CPF e URLs, reconhece RG, CEP, CNPJ, data de nascimento, números de cartão com checksum válido quando rotulados, nomes completos e endereços em contextos explícitos e credenciais identificadas por rótulos. Os valores são substituídos por marcadores de tipo, preservando o rótulo e a pontuação externa quando reconhecida. Não são removidos nomes de personagens ou datas narrativas apenas por aparecerem no texto.

Menções pessoais sem trecho identificável geram alertas contextuais no relatório de qualidade. O classificador PyTorch existente continua contribuindo com alertas de privacidade; ele não é um modelo de reconhecimento de entidades nem localiza trechos por conta própria. O novo detector é baseado em padrões e contexto explícito, não em treinamento de um novo modelo. Pode gerar falsos positivos ou deixar dados passar, especialmente nomes sem rótulo, endereços incompletos, credenciais sem delimitadores ou frases ambíguas. Não garante anonimização. Os originais na biblioteca permanecem sem criptografia.

### Relatório de qualidade

Na aba **Preparar dataset**, a opção **Gerar relatório de qualidade** está habilitada por padrão. É criado um arquivo `<nome>.qualidade.jsonl` ao lado do dataset. A análise é feita sobre os registros aceitos após limpeza e deduplicação; não elimina textos por conta própria. Cada alerta indica a partição e a linha (começando em 1), o número de palavras, caracteres e indicadores detectados. A última linha contém o resumo geral. O relatório não copia o texto nem caminhos de origem.

Os indicadores incluem possíveis problemas de codificação, excesso de símbolos, repetição de palavras, ausência de conteúdo alfanumérico e sinais neurais de ruído ou privacidade. Uma frase curta ou informal não recebe penalidade pelo tamanho. A análise neural acompanha a opção de limpeza avançada; sem ela, somente os indicadores convencionais são usados. Não existe nota de qualidade calibrada nem garantia de que um registro sem alertas seja adequado para treinamento. O classificador utiliza os pesos iniciais existentes, não um novo modelo treinado.

A CLI aceita `--quality-report datasets/qualidade.jsonl`. O relatório, assim como o dataset, não sobrescreve arquivos existentes e é removido caso a preparação seja cancelada ou falhe.

### Perfis de exportação e tokenização

Na aba **Preparar dataset**, clique no botão de perfil para escolher:

- **JSONL de texto (universal)**: formato padrão, com um campo `text` por registro limpo.
- **JSONL tokenizado (input_ids)**: selecione o arquivo `tokenizer.json` local do modelo de destino e o limite de tokens por sequência (padrão 2048). A saída contém `input_ids` e `attention_mask` sem padding, sem truncamento e sem inserção automática de tokens especiais. Os registros são divididos em sequências, sem misturar fontes ou partições. Pode haver sequências curtas; o pipeline de treino deve cuidar de BOS/EOS, labels, padding e eventuais limites específicos do modelo.

A tokenização usa a biblioteca Hugging Face Tokenizers e não baixa modelos nem executa código remoto. O arquivo selecionado é excluído da lista de documentos de entrada. GPT-2, Llama, Qwen e outras famílias podem usar o perfil tokenizado se houver um tokenizer.json compatível; não há presets de arquitetura nem suporte direto a arquivos SentencePiece .model isolados.

Um manifesto `<nome>.manifest.json` acompanha a exportação tokenizada, registrando SHA-256 do tokenizer, limite por sequência e contagens de tokens e sequências por partição. O relatório de qualidade aponta o intervalo de linhas exportadas por registro. Manifestos existentes não são sobrescritos; falhas e cancelamentos removem saídas parciais criadas pela execução. Os IDs dependem do tokenizer escolhido e não são intercambiáveis entre vocabulários.

Para uso programático, instale o extra `.[tokenization]`. Exemplo:

```sh
ptgtp entrada_txt datasets/treino.jsonl --profile tokens --tokenizer modelo/tokenizer.json --max-tokens 1024
```

### Dispositivo de processamento

Clique em **Processamento: CPU** no topo da janela para detectar dispositivos disponíveis no PyTorch instalado e selecionar o hardware e o número de linhas por lote (1–4096, padrão 128). A configuração vale para a biblioteca e a preparação do dataset. O runtime é validado com uma operação do próprio modelo antes da primeira inferência. Se o dispositivo escolhido não estiver disponível ou falhar, a operação é interrompida com mensagem de erro; o Studio não seleciona CPU automaticamente. MPS com fallback explícito habilitado no ambiente não é oferecido.

Backends: CPU, CUDA/ROCm (interface cuda), Intel XPU e Apple Metal/MPS. A disponibilidade depende do build do PyTorch, drivers, sistema e hardware compatíveis. Para GPUs, instale o runtime apropriado seguindo as instruções oficiais em https://pytorch.org/get-started/locally/ antes de instalar o extra desktop. Intel XPU não significa suporte universal a toda placa integrada. DirectML não foi integrado. O pacote Windows do workflow continua utilizando PyTorch CPU; não inclui runtimes GPU adicionais.

O classificador é pequeno, portanto a CPU pode ser mais rápida que a GPU devido à transferência dos tensores. A tokenização, leitura de arquivos, extração, regras e SQLite continuam na CPU. Não foram feitos benchmarks de GPU. A seleção controla apenas a inferência neural, não treinamento de modelos. A CLI aceita `--device cuda:0`, `--device xpu:0` ou `--device mps` com `--advanced`.

### Grandes datasets e memória

A exportação lê JSONL, CSV, arrays JSON e TXT no modo WhatsApp incrementalmente. Os lotes de limpeza possuem até 32 registros e um alvo de 512 Ki caracteres; registros maiores são processados isoladamente. O limite de segurança por registro é 16 Mi caracteres (16.777.216), inclusive para documentos de texto isolados e elementos JSON serializados. O limite não é uma medida de memória RAM, e a biblioteca continua com seu limite de importação menor. Se um registro exceder o limite, divida a fonte previamente; não há truncamento automático. TXT/Markdown convencionais, PDF, HTML e DOCX continuam sendo tratados como registros inteiros. A extração de documentos e a tokenização de um registro ainda podem usar memória proporcional ao seu tamanho.

A deduplicação exata utiliza SHA-256 em um índice SQLite temporário em disco, em vez de acumular um dicionário em RAM. Os índices exato e aproximado usam alvo de cache de páginas de 8 MiB por conexão. O espaço temporário necessário cresce com a quantidade de registros; mantenha espaço livre no disco do diretório temporário do sistema. Os índices armazenam assinaturas e partições, não os textos, e são removidos no encerramento normal, falha tratada ou cancelamento. Interrupções forçadas podem deixar temporários. Não há garantia de uso máximo de RAM nem benchmark de escala completa nesta versão.

### Windows sem terminal

Acesse a aba Actions do repositório, workflow **Desktop Windows**, e baixe o artefato PT-GTP-2-Studio-Windows de uma execução bem-sucedida. Extraia o ZIP completo e abra P.T-GTP-2-Studio.exe. Mantenha os arquivos auxiliares junto ao executável. A compilação ainda precisa ser validada; o executável não é assinado digitalmente.

### Executar a partir do código

Em um ambiente Python 3.10 ou superior, instale o extra desktop uma vez:

```sh
python -m pip install torch --index-url https://download.pytorch.org/whl/cpu
python -m pip install ".[desktop]"
ptgtp-studio
```

No Windows, após instalar as dependências no Python associado, Studio.pyw também pode ser aberto com um duplo clique. A CLI permanece disponível para automação, sem ser necessária no uso gráfico.

## Instalação da CLI

Python 3.10 ou superior. Não use o instalador legado.

```sh
python -m venv .venv
# Linux/macOS: source .venv/bin/activate
# Windows PowerShell: .venv\Scripts\Activate.ps1
python -m pip install .
# Opcional: runtime neural para uso programático da biblioteca
python -m pip install ".[neural]"
# Opcional: suporte PDF e DOCX
python -m pip install ".[documents]"
```

## Uso

```sh
ptgtp entrada_txt datasets/treino.jsonl
ptgtp entrada_txt datasets/artigos.jsonl --advanced --category article --batch-size 128 --near-duplicates
ptgtp conversa.txt datasets/chat.jsonl --whatsapp
ptgtp dados.csv datasets/textos.jsonl --field mensagem
ptgtp entrada_txt datasets/treino.jsonl --validation-output datasets/validacao.jsonl --validation-fraction 0.2 --seed 42
python -m unittest discover -s tests -v
```

TXT, Markdown, JSON, JSONL, CSV e HTML em UTF-8; PDF e DOCX com o extra documents. O HTML não executa scripts nem carrega recursos externos. PDF digitalizado sem texto requer OCR externo. JSON aceita uma lista ou objeto com campo textual (padrão: text). O modo WhatsApp trata mensagens individuais, não pares de diálogo. O perfil padrão contém registros com campo text; o perfil tokenizado contém input_ids e attention_mask. A CLI exibe um relatório de contagens.

A saída não pode existir previamente nem ficar dentro da pasta de entrada. Os originais não são alterados.

O mascaramento de dados pessoais e credenciais é heurístico e ativado por padrão; não garante anonimização completa (nomes, endereços e outras informações ainda podem aparecer). Revise dados antes de compartilhar ou treinar. Use apenas dados autorizados. Não publique datasets pessoais no Git.

A deduplicação exata ocorre após normalização e mascaramento. Opcionalmente, marque **Remover textos quase idênticos** na aba Preparar dataset: um segundo índice SQLite temporário usa similaridade Jaccard de trigramas de palavras (limiar padrão 0,85), verifica candidatos e ignora textos com menos de 25 palavras ou 20 trigramas distintos. Diferenças em números ou contagens de negações explícitas impedem a correspondência. Os textos originais não são apagados; apenas a primeira versão equivalente é exportada. O relatório separa duplicatas exatas, aproximadas e ocorrências entre partições. A opção é desativada por padrão para preservar variantes intencionais. A divisão opcional usa arquivos-fonte inteiros e uma semente reproduzível; duplicatas exatas são excluídas globalmente, com prioridade para treinamento. A fração é aproximada em número de arquivos, não tokens. Exige pelo menos dois arquivos com dados independentes; a opção de quase duplicatas compara registros completos, não trechos arbitrários nem paráfrases semânticas. A prioridade é preservar as cópias de treino e excluir equivalentes encontrados na validação. Não garante ausência de vazamento semântico. O reconhecimento neural de entidades e o treinamento e a avaliação de um classificador de qualidade dedicado são etapas futuras. Os scripts históricos permanecem para referência, mas não são recomendados.

