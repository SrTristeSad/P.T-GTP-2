# P.T-GTP-2 — v2 (alpha)

Plataforma de preparação de datasets para modelos de linguagem. O Studio web é a interface principal: o motor Python/PyTorch executa no servidor, e o navegador acompanha as tarefas. A interface desktop permanece como alternativa opcional.

## Studio web — VPS primeiro

### Instalação inicial (Debian/Ubuntu com systemd)

A partir da raiz do repositório, em uma VPS Linux com Python 3.10+:

```sh
sudo bash deploy/install-vps.sh
```

O instalador cria um usuário de serviço dedicado, instala o runtime CPU e o extra server (sem PySide6), configura os serviços ptgtp-api e ptgtp-worker, gera uma senha aleatória e cria o armazenamento privado em /var/lib/ptgtp. A aplicação escuta apenas em 127.0.0.1:8765. Não abre portas públicas, não configura domínio/TLS e não instala Docker. Para uma instalação existente, use o procedimento de atualização abaixo.

Para primeiro acesso, faça um túnel SSH a partir do seu computador (substitua USUARIO e HOST pelos seus dados):

```sh
ssh -L 8765:127.0.0.1:8765 USUARIO@HOST
```

Abra http://127.0.0.1:8765 no navegador. O usuário é admin. Consulte a senha no servidor com sudo cat /etc/ptgtp/server.env e guarde-a em local seguro. Para publicar com um domínio, configure um proxy reverso HTTPS apontando para 127.0.0.1:8765; nunca exponha a autenticação HTTP Basic diretamente pela internet sem TLS. Limite requisições no proxy (uploads de até 64 MiB, conforme o uso) e aplique limites de tentativas de autenticação.

```sh
sudo systemctl status ptgtp-api ptgtp-worker
sudo journalctl -u ptgtp-api -u ptgtp-worker
```

### Atualizar sem perder dados

Obtenha o código da versão desejada e, na raiz do repositório, execute:

```sh
sudo bash deploy/update-vps.sh
```

O atualizador prepara um ambiente Python separado em /opt/ptgtp/releases e testa os imports, os assets web e o classificador CPU antes de interromper a instalação atual. Depois interrompe a admissão de novas tarefas, verifica a fila e recusa a atualização caso existam tarefas pendentes ou em execução. Com os serviços parados, cria um backup privado compactado em /opt/ptgtp/backups, contendo documentos, datasets, SQLite e configuração (inclusive senha). Não altere os arquivos por SSH durante o backup.

Os serviços passam a apontar para a nova release por arquivos de configuração systemd. Novas tarefas ficam bloqueadas durante o diagnóstico da atualização. Se a verificação falhar, o script tenta restaurar a configuração anterior dos serviços e reiniciá-los; não restaura automaticamente o banco nem sobrescreve dados. As alterações de esquema desta etapa são aditivas. Releases antigas e backups permanecem em disco: monitore espaço livre e mantenha uma cópia externa protegida. O backup das novas atualizações usa o formato ZIP portátil descrito abaixo. A restauração exige ação explícita do administrador; não há rollback automático após uma atualização já concluída.

O script foi projetado para a instalação padrão Debian/Ubuntu, com runtime CPU. Instalações personalizadas e runtimes GPU exigem revisão manual. Uma interrupção forçada (ex.: queda da VPS) pode deixar o marcador /var/lib/ptgtp/.maintenance e arquivos auxiliares; confirme o estado dos serviços e da atualização antes de removê-lo manualmente.

### Backups pelo painel web

Na seção **Backups do servidor**, confirme que o arquivo inclui documentos privados e a senha administrativa, e clique em Criar backup. O worker cria e verifica o ZIP independentemente do navegador. A fila de preparação de datasets deve estar vazia; nenhuma tarefa em execução é interrompida. O painel permanece acessível para consultas e downloads; alterações de documentos, uploads e novas tarefas são recusados enquanto o backup estiver pendente ou em execução. As operações de escrita da API são serializadas por um lock compartilhado com o worker.

O backup aparece com os estados na fila, criando/verificando, disponível ou falhou. É possível cancelar uma solicitação ainda na fila, baixar uma cópia disponível e excluir backups concluídos ou registros de falha. Uma compactação já em execução não pode ser cancelada pelo painel. O limite é de 20 registros; remova antigos conforme necessário. Os ZIPs ficam em /var/lib/ptgtp/backups e o painel de armazenamento contabiliza essa área. Backups antigos não são apagados automaticamente. Uma interrupção do worker marca o backup como falha e limpa temporários próprios na reinicialização.

O formato é o mesmo dos comandos administrativos. O backup web gera uma configuração portátil com a senha atual da API, porta e reserva mínima quando definidas no ambiente da API; não lê arquivos root nem copia configurações personalizadas do systemd. O arquivo privado de solicitação contém temporariamente essa configuração e é removido após conclusão, falha, cancelamento ou recuperação. O ZIP não é criptografado. Transfira-o por HTTPS ou SSH e armazene-o de forma protegida. Os backups web anteriores e o histórico específico de backups não são incluídos dentro de um novo arquivo. Os documentos e o histórico de datasets são incluídos. Alterações externas por SSH durante o backup não são protegidas pelo lock: não modifique os dados nessa janela.

A restauração e a troca de serviços continuam restritas aos comandos administrativos, sem permissões de root na API. O backup administrativo, atualizador e restaurador recusam manutenção enquanto houver um backup web ativo.

### Backup portátil e migração entre VPS

O backup inclui originais, biblioteca, datasets de saída, tokenizers registrados, histórico SQLite e configuração padrão de acesso (inclusive senha). Não inclui temporários, arquivos ocultos, ambientes Python, releases, backups anteriores, certificados, proxy reverso ou configurações personalizadas do systemd. Aguarde a fila terminar antes do backup; tarefas pendentes ou em execução impedem a operação. Os serviços são parados temporariamente e reiniciados ao finalizar.

```sh
sudo bash deploy/backup-vps.sh /root/ptgtp-backup.zip
sudo python3 deploy/backup_data.py verify /root/ptgtp-backup.zip
```

O ZIP contém manifesto SHA-256, tamanhos, diretórios e uma cópia consistente do SQLite (inclusive dados já confirmados em WAL). A verificação confere estrutura, limites e hashes; não é uma assinatura de autenticidade nem criptografia. O arquivo tem permissão 0600 e contém informações privadas. Guarde uma cópia externa protegida, transfira somente por canal seguro e considere criptografia de backup. Nunca restaure um arquivo de origem desconhecida.

Na VPS de destino, instale primeiro uma versão compatível do Studio, transfira o ZIP por SSH/SFTP e execute:

```sh
sudo bash deploy/restore-vps.sh /root/ptgtp-backup.zip --replace
```

A opção --replace confirma a substituição dos dados e da senha atuais. A restauração verifica integridade e espaço disponível em uma área separada, rejeita caminhos externos, links simbólicos e tipos especiais, verifica o SQLite, normaliza a configuração e restaura permissões do usuário de serviço. O histórico e os resultados são preservados; sinais de atividade do worker são regenerados. O destino também precisa estar sem tarefas ativas. A instalação anterior e sua configuração ficam em /var/lib/ptgtp.previous-* e /etc/ptgtp/server.env.previous-*; se a inicialização ou o diagnóstico falhar, o script tenta retornar à instalação anterior. Não exclua as cópias até conferir a recuperação e os downloads.

Esta primeira versão suporta a instalação padrão Debian/Ubuntu com configuração simples: PTGTP_DATA_DIR=/var/lib/ptgtp, senha ASCII no formato gerado pelo instalador, e valores numéricos opcionais de porta e reserva. Outras variáveis ou senhas personalizadas fora do formato portátil exigem tratamento manual. Ajustes em proxy, domínio, TLS, GPU e systemd precisam ser reaplicados no destino. O formato antigo .tar.gz do atualizador não é aceito pelo restaurador ZIP; preserve esses arquivos e migre manualmente se necessário. Não há agendamento automático nem restauração pela interface web; a criação, download e exclusão de backups web estão disponíveis no painel. Uma queda abrupta durante a troca de diretórios pode exigir recuperação manual. Planeje espaço para manter simultaneamente o backup, a instalação anterior e os dados restaurados.

### Limites operacionais e consistência

O Studio limita os corpos JSON da API a 16 MiB, inclusive requisições segmentadas sem Content-Length. Uploads de documentos continuam limitados a 64 MiB e tokenizers a 32 MiB; os endpoints mantêm as verificações incrementais. O servidor Uvicorn limita a concorrência a 32 e o keep-alive ocioso a 5 segundos. Esses limites são medidas preventivas, não quotas de memória nem proteção integral contra negação de serviço: configure também limites e timeouts no proxy reverso. Erros de validação não devolvem os dados brutos enviados pelo usuário.

O motor recusa exportações sem registros úteis, remove saídas criadas pela execução se houver falha no encerramento ou no callback de progresso e aplica ao relatório neural de qualidade o mesmo dispositivo selecionado para a preparação. O relatório e o dataset continuam sendo publicados apenas quando a tarefa termina com sucesso.

### Diagnóstico do servidor

```sh
sudo python3 deploy/check-vps.py
```

O diagnóstico usa a autenticação local sem mostrar a senha e confirma API, banco, versão e último sinal do worker. Um heartbeat antigo durante uma extração longa não prova que o worker morreu; consulte os logs e o progresso antes de reiniciar. A verificação inicial e a atualização utilizam o mesmo diagnóstico.

### Como usar

Navegue pelas pastas da área inputs do servidor, crie subpastas, envie arquivos individuais (até 64 MiB cada) ou salve texto com título, origem e categoria. A seleção é restrita à área de entrada; não permite navegar por arquivos arbitrários da VPS. Para usar arquivos existentes na VPS, copie-os para /var/lib/ptgtp/inputs usando a administração do servidor e permissões do usuário ptgtp. O original é mantido; a biblioteca web permite preparar uma versão limpa convencional ou deixar a limpeza neural para a tarefa de exportação.

Escolha uma pasta inteira (incluindo subpastas) ou marque os arquivos que deseja preparar. A interface web oferece limpeza PyTorch, mascaramento, WhatsApp, deduplicação aproximada, relatório de qualidade e divisão treino/validação. A saída pode ser JSONL de texto ou JSONL tokenizado. O worker independente processa uma tarefa por vez, e a fila SQLite mantém as tarefas pendentes após reinicialização. Uma tarefa interrompida durante o processamento é marcada como falha quando o worker reinicia; não há retomada de progresso parcial. Cancelamento é cooperativo. Resultados só ficam disponíveis após conclusão e exigem autenticação.

### Biblioteca web de textos

Na área de entrada, abra **Biblioteca de textos** para listar os registros da pasta atual (50 por página), filtrar por título ou categoria na página exibida, criar e abrir documentos. Informe título, categoria, origem opcional e cole o conteúdo ou importe TXT/Markdown UTF-8 de até 2 MiB. PDF, DOCX, HTML e outros formatos continuam disponíveis como arquivos de entrada para processamento pelo worker, sem edição direta nessa versão.

- **Visualizar limpeza**: aplica os filtros convencionais e o mascaramento de dados pessoais, mostrando registros e contagens sem gravar arquivos.
- **Limpar e salvar**: recalcula a mesma limpeza e grava original e registros limpos no mesmo documento. O motor não repete a classificação contextual nesses registros pré-limpos.
- **Salvar original**: grava somente o conteúdo original e os metadados; a tarefa de exportação poderá aplicar PyTorch conforme sua configuração. Ao editar um documento pré-limpo e salvar somente o original, a versão limpa antiga é descartada para evitar inconsistência.
- **Abrir / editar / excluir**: a edição permanece vinculada ao caminho do documento aberto, mesmo quando a pasta exibida muda. A exclusão exige confirmação. O servidor compara a revisão SHA-256 e recusa alterações ou exclusões de documentos associados a tarefas pendentes ou em execução; a admissão de tarefas e as alterações da biblioteca são serializadas pelo SQLite.

A prévia é convencional por decisão de arquitetura: não carrega outro runtime PyTorch no processo HTTP da VPS. A limpeza neural permanece no worker. O editor aceita até 2 MiB de texto UTF-8 e registros serializados de até 16 MiB; não há OCR, prévia neural assíncrona ou edição de documentos externos nesta etapa. O original continua armazenado sem criptografia, e o mascaramento não garante anonimização. A proteção da fila vale para as alterações via API; mudanças externas por SSH não são bloqueadas.

### Hardware e formato de saída

Na seção recolhível **Hardware e formato de saída**, escolha o dispositivo neural informado pelo worker e o tamanho do lote (1–4096 linhas, padrão 128). O instalador e atualizador padrão usam CPU. CUDA/ROCm, Intel XPU e MPS só são oferecidos se detectados no runtime do worker; instalações com GPU exigem runtime e drivers adequados. Se o heartbeat estiver antigo ou o worker não estiver ativo, apenas a opção CPU padrão é apresentada pela API; isso não comprova que o processamento esteja disponível. O motor verifica novamente o dispositivo antes da execução e não troca automaticamente para CPU. A detecção acontece ao iniciar o worker; reinicie-o após alterações de hardware/runtime, sem tarefas ativas.

O perfil padrão continua sendo **JSONL de texto**. Para exportar IDs, escolha **JSONL tokenizado**, registre um tokenizer.json (até 32 MiB), selecione-o e informe o máximo de tokens por sequência. Os tokenizers ficam no diretório privado tokenizers, separado de inputs, com identificadores SHA-256. O registro valida o formato com Hugging Face Tokenizers; o worker verifica novamente o hash antes de processar. Arquivos idênticos compartilham o mesmo identificador. Não há download automático de modelos, treinamento, padding, truncamento ou tokens especiais. A tarefa concluída oferece download do manifesto e contagens de tokens e sequências. O treinamento ainda deve configurar BOS/EOS e padding conforme o modelo. A fila antiga sem essas opções mantém o perfil de texto e CPU.

O cabeçalho do painel indica o último sinal do worker; um sinal atrasado não prova que o processo morreu, especialmente durante extração demorada. A lista de tokenizers usa o prefixo do hash e tamanho; nomes amigáveis e exclusão ainda não estão disponíveis.

### Armazenamento da VPS

O painel **Armazenamento da VPS** exibe espaço total e livre do volume de dados, reserva mínima e tamanho lógico dos arquivos nas áreas inputs, outputs, tokenizers e scratch. A atualização é sob demanda; o inventário tem limites de tempo e quantidade e sinaliza quando a contagem é parcial. O tamanho lógico não corresponde necessariamente ao espaço físico ocupado; backups e releases em /opt/ptgtp não fazem parte das contagens por área. A API também informa espaço livre de volumes separados.

A lista paginada de resultados permite baixar ou excluir os arquivos de tarefas concluídas, inclusive antigas. A exclusão exige confirmação, mantém o histórico e as contagens da tarefa e não remove os documentos originais. Uma exclusão incompleta permanece marcada para nova tentativa. Tarefas pendentes ou em execução não podem ser excluídas. Downloads novos são recusados após o início da exclusão; no Linux, um download já aberto pode terminar antes que o espaço seja efetivamente liberado.

A reserva padrão é 256 MiB. A variável de ambiente PTGTP_MIN_FREE_MIB permite ajustar o limite (32 a 1048576 MiB); configure o mesmo valor nos dois serviços systemd, por exemplo usando systemctl edit ptgtp-api e systemctl edit ptgtp-worker com a seção [Service] e Environment=PTGTP_MIN_FREE_MIB=512. Reinicie os serviços quando não houver tarefas ativas. Não há quota global nem reserva garantida: outros processos, buffers de escrita e operações simultâneas podem consumir o espaço entre verificações.

O servidor verifica espaço antes de aceitar novos documentos, tokenizers e tarefas. O worker aguarda quando o volume de dados, resultados ou temporários fica abaixo do limite; durante uma tarefa verifica o espaço periodicamente nos pontos de cancelamento cooperativo. Se a reserva for atingida durante o processamento, a tarefa falha e tenta remover suas saídas parciais. Os índices temporários são gravados no diretório scratch da tarefa, removidos no encerramento e recuperados na reinicialização do worker sob lock exclusivo. Não remove automaticamente documentos de entrada, datasets concluídos, tokenizers, backups ou releases antigos. Uploads interrompidos abruptamente podem deixar temporários ocultos fora de scratch; revise manualmente com os serviços parados.

### Execução local (PC ou servidor de teste)

Instale Python 3.10+ e use um ambiente virtual:

```sh
python -m pip install ".[server]"
```

Configure as variáveis PTGTP_DATA_DIR (diretório privado absoluto) e PTGTP_ADMIN_PASSWORD (senha ASCII longa, pelo menos 24 caracteres, preferencialmente aleatória). Execute ptgtp-server e ptgtp-worker em dois processos com o mesmo diretório de dados. Abra http://127.0.0.1:8765. No Windows, as variáveis podem ser configuradas no PowerShell antes de iniciar os processos. O pacote não depende de interface gráfica.

### Limites desta versão

Instalação de administrador único, login HTTP Basic, sem contas multiusuário, quotas globais, rotação de senha pelo painel, exclusão geral de arquivos de entrada pelo painel ou backups periódicos automáticos. O atualizador cria backup antes da troca de versão. Não publique diretamente na internet sem HTTPS, controle de acesso e limites no proxy. Os documentos originais e resultados permanecem em disco sem criptografia; faça backups protegidos e monitore espaço livre. A seleção de fontes registra os caminhos existentes quando a tarefa é criada, não uma cópia imutável do conteúdo; não altere os arquivos pelo sistema operacional durante a preparação. O instalador, atualizador, serviços e interface web ainda precisam de validação em uma VPS real. A biblioteca web oferece revisão de registros próprios; a importação direta no editor de PDF/DOCX/HTML e a prévia neural assíncrona permanecem pendentes.

## Studio desktop — alternativa opcional

O aplicativo PySide6 permanece disponível para uso local.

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

