# Relatório: Portfólio v1.1

Data: 2026-12-01.

Esta entrega fecha os três pontos da revisão do Portfólio v1.

**O que não foi feito:**
- nada foi publicado;
- nenhum treino, `final-freeze` ou `final-score` rodou nos dados IBM originais;
- o índice, os modelos e a avaliação congelada estão intactos (seção 5).

## Resumo

| Ponto | Situação | Evidência |
|---|---|---|
| 1. Etapa manual na reprodução completa | **Corrigido e testado.** `train-baseline` gera o `verification.json` depois de recarregar o pipeline e conferir tudo; o `final-freeze` exige o arquivo e confere seu conteúdo | 13 testes novos; os testes deixaram de escrever o arquivo à mão |
| 2. Evidências versionáveis | **Feito.** `configs/hgb_hi_small_v1.json` e `reports/benchmark-v1/summary.json` | 2 testes novos; os originais congelados não mudaram |
| 3. Ajustes editoriais | **Feito.** Features, avaliação temporal, contagens do exercício, escopo do `Decimal` e captura de Alerts | Seção 3 |

Suíte completa: **215 testes passando** no projeto. Numa cópia limpa sem arquivos IBM: **210 passando e
5 pulados**. Os 5 pulados são as integrações opcionais.

## 1. Etapa manual eliminada: `verification.json`

**A lacuna.** O `final-freeze` lia `baseline_logreg/verification.json`, mas nenhum comando produzia esse arquivo:
- **na execução original**, ele foi escrito por uma verificação avulsa, fora dos comandos;
- **nos testes**, a fixture `world` de `test_final_eval.py` o escrevia manualmente, só com três campos.

Por isso, reproduzir o fluxo do zero parava no passo 6 sem explicação.

**A correção** (`src/fni/baseline.py`):
- `run_baseline` apaga qualquer `verification.json` anterior antes de gravar artefatos novos. Uma verificação
  antiga não sobrevive a um modelo novo.
- Depois de gravar pipeline, escores e `results.json`, o `run_baseline` chama a nova função `verify_baseline`.
  Ela recarrega o `pipeline.joblib` persistido, pontua de novo a validação lida da tabela (com o hash conferido)
  e exige:
  - escores em `float32`, idênticos bit a bit aos salvos no CSV (o formato `%.10g` reproduz `float32` exatamente);
  - linhas salvas iguais às linhas da validação, na mesma ordem e na mesma quantidade (também a de `results.json`);
  - os dois limiares (primário e secundário F1) exatamente representáveis em `float32`;
  - as decisões nos dois limiares iguais às dos escores salvos, com contagens de alertas, TP e FP iguais às
    registradas em `results.json`;
  - os SHA-256 de pipeline, escores e `results.json` gravados no arquivo.
- Só então o `verification.json` é publicado, de forma atômica, com `status: VERIFIED…`. Qualquer divergência
  gera `VerificationError` e **nenhum arquivo é escrito**.
- A CLI `train-baseline` inclui o arquivo na proteção contra colisão e mostra o resultado.

**O `final-freeze`** (`src/fni/final_eval.py`) ganhou três checagens:
- status `VERIFIED`;
- hash de `results.json` igual ao registrado na verificação;
- limiares primário e F1 da verificação iguais aos de `results.json`.

Sem o arquivo, o `freeze` falha.

**Testes.** Todos usam tabelas pequenas em diretórios temporários:

| Teste | O que prova |
|---|---|
| `test_train_baseline_publishes_a_verified_verification` | O arquivo é gerado pelo fluxo; hashes, `dtype`, linhas e as duas decisões batem |
| `test_divergence_blocks_the_verification` (5 casos) | Escore alterado, linhas trocadas, F1 registrado divergente, limiar não representável em `float32` e pipeline com intercepto alterado são recusados, sem arquivo e sem temporário |
| `test_run_baseline_does_not_publish_when_reload_diverges` | Um recarregamento que diverge dentro do próprio `run_baseline` bloqueia a publicação |
| `test_stale_verification_from_a_previous_run_is_removed` | A verificação de uma execução anterior some quando a nova falha |
| `test_cli_train_baseline_writes_verification` | O comando da CLI produz o arquivo |
| `test_freeze_refuses_without_the_baseline_verification` | Sem o arquivo, o `freeze` não roda |
| `test_freeze_refuses_an_incoherent_baseline_verification` (3 casos) | Status, hash e limiar F1 divergentes bloqueiam o `freeze`, e nenhum manifesto é criado |

A fixture `world` passou a **consumir** o arquivo produzido por `run_baseline` e confere que ele está
`VERIFIED`. Os testes de `freeze` e `score` usam esse fluxo real.

**Conferência por mutação** (cópias do código com a checagem desligada):
- sem a recusa no `verify_baseline`: 6 testes falham;
- sem as checagens novas do `freeze`: 3 testes falham.

**O guia** (`docs/REPRODUCING.md`) descreve no passo 4 o que o `train-baseline` grava e verifica, e no passo 6
o que o `final-freeze` confere.

**Transparência.** O `verification.json` congelado da execução original foi preservado como está. Ele tem o
formato antigo, sem `status` e sem `thresholds`, e não passaria nas checagens novas do `freeze`. Isso não afeta
nada: o `freeze` e a avaliação originais já foram executados e não serão repetidos. O arquivo segue batendo com
o hash registrado no manifesto de congelamento.

## 2. Evidências versionáveis

**`configs/hgb_hi_small_v1.json`**
- É uma cópia idêntica byte a byte de `outputs/ibm-hi-small/hgb/config.json`. O original não foi movido nem
  alterado, porque o manifesto de congelamento e os resultados do HGB registram o caminho e o hash dele.
- Os testes do HGB e da avaliação final agora leem essa cópia. A fixture `tests/fixtures/hgb_config_frozen.json`
  do Portfólio v1 foi removida, para haver uma única cópia versionada.
- Um teste de integração confere que a cópia continua igual ao original quando ele existe.
- `docs/REPRODUCING.md` (passo 5) instrui, para execuções novas,
  `cp configs/hgb_hi_small_v1.json outputs/ibm-hi-small/hgb/config.json`. O guia explica que o `final-freeze`
  lê o arquivo nesse caminho e que o config registra o hash da tabela `d84d7fb3…`.

**`reports/benchmark-v1/summary.json`** (11 KB)

É gerado por `scripts/make_benchmark_summary.py`, que lê só os JSON agregados congelados e confere antes os
vínculos entre eles (as mesmas 29 checagens do explorador). Contém:
- **identificação:** dataset sintético, licença, hash do arquivo original e número de linhas;
- **as 27 features**, com descrição e o hash da tabela;
- **partições:** limites, contagens e uso;
- **candidatos:** parâmetros, grades com AP de validação, regras de seleção e `dtype`;
- **limiares** em hex, com operador e definição;
- **validação:** AP, IC, diferença pareada e quatro pontos de operação;
- **teste:** AP, bootstrap, diferença pareada e quatro pontos de operação;
- **limitações**;
- **o SHA-256 de cada uma das 7 fontes**.

O script se recusa a gravar se o texto tiver caminho absoluto ou o identificador por linha `source_line`.
Testes:
- `test_summary_is_aggregate_and_free_of_local_paths` roda sempre: sem caminhos, sem dados por linha, nenhuma
  lista com mais de 40 itens e caminhos de fonte relativos;
- `test_summary_equals_a_fresh_build_from_the_frozen_sources` é uma integração: reconstruído a partir dos
  originais, o resumo fica igual ao arquivo.

**Referências atualizadas:**
- O README aponta para o resumo e para o config na seção de resultados, no guia do repositório e na nota de
  desenvolvimento.
- O texto do LinkedIn liga cada número ao resumo.
- O REPRODUCING lista os dois arquivos entre os publicáveis e marca os JSON brutos de `outputs/` como
  opcionais, porque o resumo carrega os números e os hashes deles.
- `docs/DECISIONS.md` ganhou D47 (verificação gerada pelo fluxo) e D48 (evidências versionáveis); a D46 foi
  atualizada.

## 3. Ajustes editoriais

| Ajuste | Onde | O que mudou |
|---|---|---|
| 27 features | README (diagrama e nova linha "Features"), walkthrough (etapa 4), LinkedIn, `summary.json` | Descritas como atributos da própria transação + atributos históricos das contas e do par, calculados apenas com minutos anteriores |
| "Only unbiased estimate" | README | Substituído por: o teste é um período posterior **reservado aos candidatos congelados**, pontuado uma vez depois do congelamento, sem nenhuma escolha baseada nele |
| Contagens do exercício 1 | walkthrough | O CSV tem **364 registros**. A ingestão aceita **358 e rejeita 6** (8 motivos, porque um registro pode ter mais de um). Isso é separado do caminho de modelagem: o `sort-file` não posiciona 1 registro (timestamp inválido) e o `build-features` rejeita 5 dos 363, restando 358. Os números foram conferidos em `ingestion_report.json`, `sort.json` e no manifesto das features |
| Escopo do `Decimal` | walkthrough, seção 6 | Garantia limitada à validação das linhas (`ingest.py`, reutilizada pelo `build-features`) e aos resumos do relatório HTML (`analysis.py`). Não vale para as features (`log10` em float), os modelos ou os totais por moeda do explorador (soma em float, arredondada, só para exibição). Moedas nunca são somadas entre si |
| Captura de Alerts | `docs/screenshots/explorer_02_alerts.jpg` + `index.html` | Antes, a largura máxima da página (1.280 px) cortava a tabela (1.304 px) em qualquer janela. Subi o limite para 1.440 px e refiz a captura em 1.600 × 1.000 px, em modo claro, com **todas as colunas visíveis**, incluindo escore e decisões da logística. Telas mais estreitas continuam com rolagem horizontal da tabela |

**Como a captura foi feita.** O painel de navegador limitava as capturas a 800 px. Usei o Chrome headless
**fora do sandbox**, que bloqueava o socket de perfil do Chrome, com um perfil descartável na pasta temporária
e acessando só o explorador local.

Os dois diagramas Mermaid continuam renderizando sem erros (Mermaid 10.9.1), inclusive o rótulo novo das features.

## 4. Fluxo de reprodução corrigido

**Caminho A: sem IBM.** Conferido de novo nesta entrega numa cópia limpa, sem `data/raw`, `data/interim`,
`models` e `outputs/ibm-hi-small`:
- `demo` gerou os cinco arquivos de saída;
- `pytest`: **210 passaram e 5 foram pulados**.

**Caminho B: IBM HI-Small**, conforme `docs/REPRODUCING.md`:

| Passo | Comando | Grava ou verifica |
|---|---|---|
| 0 | conferir o SHA-256 do CSV | `b19d39f5…` |
| 1 | `profile` | contagens por minuto |
| 2 | `sort-file` | arquivo ordenado e line map |
| 3 | `build-features` | tabela de features |
| 4 | `train-baseline` | `results.json`, pipeline, escores de validação e **`verification.json` gerado e conferido pelo próprio comando** |
| 5 | `cp configs/hgb_hi_small_v1.json outputs/ibm-hi-small/hgb/config.json`, depois `scripts/run_hgb_grid.py` | grade e seleção do HGB |
| 6 | `final-freeze` | exige e confere o `verification.json` |
| 7 | `final-score` | teste pontuado uma vez |
| 8 | `explorer-index` e `explorer` | índice e explorador |

Os passos 1–3 foram reexecutados ontem, com saídas idênticas byte a byte. Os passos 4–8 **não** foram
executados nos dados IBM, conforme pedido. O fluxo 4 → 6 → 7 sem etapa manual está coberto pelos testes, com
tabelas pequenas (`test_final_eval.py`).

## 5. Integridade dos artefatos congelados

Verificado no final da entrega:
- **20 de 20** artefatos batem com os hashes dos manifestos: tabela, 11 artefatos do congelamento (incluindo o
  `verification.json` original) e 8 arrays do teste.
- As 29 checagens de vínculo passam:
  - manifesto `ced5d90b…`;
  - resultados `74dfab68…`;
  - marcador `c8342bcd…`, `stage=completed`.
- `explorer.sqlite` continua com o hash registrado (`cee912c5…`).
- Os arquivos de `models/` e `baseline_logreg/` mantêm a data de 30/11.
- `configs/hgb_hi_small_v1.json` é idêntico ao config congelado.

## 6. Lista final de arquivos preparados (não publicados)

**Novos nesta entrega:**
- `configs/hgb_hi_small_v1.json`
- `reports/benchmark-v1/summary.json`
- `scripts/make_benchmark_summary.py`
- `tests/test_benchmark_summary.py`
- `RELATORIO_PORTFOLIO_V1_1.md`

**Alterados:**
- `src/fni/baseline.py` (`verify_baseline`, `VerificationError`)
- `src/fni/final_eval.py` (3 checagens)
- `src/fni/__main__.py` (saída e proteção do `train-baseline`)
- `src/fni/explorer/static/index.html` (largura máxima de 1.440 px)
- `tests/test_baseline.py`, `tests/test_final_eval.py`, `tests/test_hgb.py`
- `README.md`, `docs/REPRODUCING.md`, `docs/PROJECT_WALKTHROUGH.md`, `docs/LINKEDIN_PROJECT.md`,
  `docs/DECISIONS.md`
- `docs/screenshots/explorer_02_alerts.jpg`

**Removido:**
- `tests/fixtures/hgb_config_frozen.json`, substituído pela cópia em `configs/`

**Conjunto publicável proposto** (detalhes em `docs/REPRODUCING.md`):
- `src/`, `tests/`, `scripts/`, `configs/`, `reports/`, `docs/` (com as capturas);
- `data/synthetic/` e os exemplos `outputs/*-synthetic*/`;
- `pyproject.toml`, `requirements*.txt`, `.gitignore`, `README.md` e `RELATORIO_*.md`.

**Fora do conjunto publicável:**
- `data/raw/`, `data/interim/` (incluindo o índice) e `models/`;
- `outputs/ibm-hi-small/` (escores e rótulos por linha, logs com caminhos locais);
- `.venv/` e `.impeccable/`.

## Pendências e decisões do autor

1. **Licença do código.** Ainda não há arquivo `LICENSE`.
2. **Link do repositório** no texto do LinkedIn, depois da publicação.
3. **Passos 4–8 numa máquina nova.** Ainda não foram executados de ponta a ponta nos dados IBM, de propósito.
   O `final-freeze` também compara os candidatos com as expectativas congeladas (C = 1, `lr0.1_it800` e os
   limiares). Uma execução nova que selecione outro candidato para ali, como previsto.
