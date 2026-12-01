# Relatório: Explorador v1.1 (correções da revisão)

Data: 2026-11-30.

Esta entrega corrige os três problemas apontados na revisão independente do Explorador v1.

Restrições respeitadas:
- Nenhum treino foi executado, nem `final-freeze` ou `final-score`.
- O índice existente **não foi reconstruído**. O mesmo arquivo foi verificado contra as novas regras, apenas em modo de leitura.
- A partição de teste não foi pontuada de novo: só os arrays já salvos foram lidos.

## Resumo

| # | Problema | Situação | Evidência |
|---|---|---|---|
| 1 | A proteção de arquivos só existia na CLI, valia só contra `DEFAULT_PATHS` e não cobria `test_scores/` | **Implementado e testado** | 18 regressões de proteção |
| 2 | O índice não estava vinculado ao congelamento, e as decisões F1 do teste não eram conferidas | **Implementado e testado** | 12 regressões de vínculo; 29 checagens passam nos artefatos reais |
| 3 | `max_edges=-1&max_nodes=1` retornava 200 | **Implementado e testado** | 68 regressões de limites; servidor real devolve 400 |

Suíte completa: **199 testes passando**. Eram 100 antes; 99 são novos em `tests/test_explorer_v1_1.py`.

Um teste da v1 foi ajustado (`test_pagination`). Ele exigia que `page_size=10000` fosse reduzido em silêncio para 200. Agora o valor é **rejeitado**, como a revisão pede.

## 1. Proteção completa dos arquivos

**Onde fica a proteção.** A função `protect_outputs` (`src/fni/explorer/index.py`) é a primeira coisa que `build_index` executa. Ela roda antes de qualquer criação, remoção ou escrita, inclusive antes do `unlink` do temporário. A CLI deixou de ter uma checagem própria, mais estreita, e passou a depender desta.

**Saídas verificadas.** São todos os caminhos que a construção pode tocar:
- o índice e o sidecar `<índice>.json`;
- os temporários `.<índice>.tmp` e `.<índice>.json.tmp`;
- os journals do SQLite do temporário (`-journal`, `-wal`, `-shm`).

**Entradas protegidas:**
- todos os insumos (`DEFAULT_PATHS`, agora com o marcador);
- todos os artefatos citados em `freeze_manifest.artifact_paths` e a tabela congelada;
- todos os arquivos da pasta `final_eval/`, incluindo `test_scores/*.npy`, `freeze_manifest.json.sha256` e `score_run.log`;
- as **pastas** que guardam artefatos congelados: `test_scores/`, `final_eval/`, `models/logreg_v1/`, `models/hgb_v1/lr0.1_it800/` e as pastas de resultados. Uma saída nova dentro delas também é recusada. A pasta de dados `data/interim/ibm/` fica de fora, porque ela abriga o índice por padrão.

**Aliases.** A verificação reaproveita `safety.assert_no_collision`, que cobre:
- caminhos com `..`;
- symlinks, tanto de arquivo quanto de pasta;
- hard links;
- variações de maiúsculas e minúsculas no APFS.

**Sidecar atômico.** Antes, o `.json` era escrito depois do `rename`. Agora os dois arquivos ficam completos antes de qualquer `rename`.

**Regressões.** Todas rodam numa fixture de seis transações dentro de um diretório temporário, nunca no projeto real.
- Os três destinos citados na revisão são recusados pela CLI (exit 2) e pela chamada direta de `build_index`.
- Também são recusados:
  - um arquivo novo em `test_scores/`;
  - um arquivo novo ao lado do pipeline HGB;
  - `--out .../test_results`, cujo sidecar seria `test_results.json`;
  - o marcador, o `.sha256`, `hgb/results.json`, o manifesto de ordenação e o alias com `..`.
- Symlink, hard link e pasta-alias via symlink são recusados.
- Também são recusados os casos em que o **temporário**, o temporário do sidecar ou o sidecar seriam hard links de arquivos congelados. O hard link não é apagado.
- Em todos os casos, o hash de **todos os arquivos** da fixture é idêntico antes e depois.

No projeto real, rodei **só a função de checagem**, que apenas lê. Ela recusa os três destinos e aceita o destino padrão. Nenhum `build_index` foi executado contra esses destinos.

## 2. Vínculo do índice com o experimento congelado

A função `check_frozen_bindings` roda antes de qualquer linha ser lida e exige igualdade de hash entre os itens abaixo. São 29 checagens no projeto real.

**Tabela:**
- saída do manifesto de features = `freeze_manifest.table.sha256` = `test_results.table_sha256_as_read` = tabela do marcador.

**Manifesto de features:**
- arquivo do manifesto = `table.manifest_sha256` = `artifact_sha256.table_manifest`;
- o manifesto deriva deste CSV ordenado e deste line map (os mesmos hashes do manifesto de ordenação).

**Cadeia de manifestos:**
- `test_results.manifest_sha256` = hash do `freeze_manifest.json` = sidecar `.sha256`;
- o marcador tem `stage=completed`, aponta para este manifesto (`manifest_sha256`) e para estes resultados (`results_sha256`).

**Limiares:**
- os quatro limiares em hex, o dtype e o operador `>=` coincidem entre o manifesto congelado e os resultados do teste.

**Depois da leitura em streaming:**
- o hash das features efetivamente lidas = tabela congelada.

**Decisões do teste:**
- as **quatro** decisões salvas, incluindo as duas secundárias F1, são iguais à regra congelada aplicada aos scores salvos;
- as somas batem com os `alerts` de `test_results.operating_points`;
- os arrays têm o comprimento de `rows.test`.

**Preservação de índice válido.** Qualquer falha acontece antes do `os.replace`. O índice e o sidecar existentes ficam intactos, e os temporários são removidos.

**Regressões.** Cada uma constrói um índice válido, altera um artefato e confere: a construção é recusada com a mensagem certa, o hash do índice e o do sidecar não mudam, e não sobra temporário. Casos:
- o caso da revisão: features e manifesto alterados de forma coerente entre si, mas divergentes do congelamento;
- o congelamento aponta para outra tabela, com a cadeia de hashes refeita;
- os resultados apontam para outro manifesto;
- o marcador aponta para outros resultados;
- o marcador não está `completed`;
- o limiar F1 do HGB diverge entre o manifesto e os resultados;
- cada uma das quatro decisões invertida, com os hashes refeitos (só a regra congelada detecta);
- as features alteradas sem atualizar os manifestos (detectado pelo hash da leitura);
- a CLI devolve exit 2 e não publica.

**Projeto real.** As 29 checagens passam e as quatro decisões batem: teste 10542 / 3963 / 6457 / 744; validação 5077 / 1810 / 5077 / 790. O `meta` do índice existente registra as features lidas `d84d7fb3…`, o manifesto `ced5d90b…` e os resultados `74dfab68…`, todos iguais aos congelados. As somas das quatro colunas de decisão no SQLite também batem. Por isso o índice foi preservado sem reconstrução. Ele ainda não traz o novo campo `frozen_bindings` no `meta`; esse campo só aparece numa reconstrução futura.

## 3. Limites das consultas

**Regras** (`api.LIMITS`):
- `hops`: 1 ou 2.
- `max_edges`: 0 a 200. Conta **só o histórico anterior**; a transação destacada é desenhada além desse limite.
- `max_nodes`: 2 a 80. Conta **todas** as contas desenhadas, incluindo pagador e recebedor, então as contas da transação sempre cabem. Um self-transfer usa uma só.
- `bool`, `float` e texto são recusados na API.

**Camada HTTP:**
- aceita só dígitos decimais, sem sinal, espaço, expoente ou ponto;
- valida a faixa e devolve **400 antes de chamar `api.case`**;
- `reveal_labels` só aceita `0` ou `1`;
- `source_line` inválido devolve 400; inexistente devolve 404;
- paginação fora da faixa (`page` < 1, `page_size` fora de 1 a 200) devolve 400.

**Camada de consulta:** `api.case` valida antes de abrir o banco, e `api.context` valida de novo.

**Regressões:**
- 12 entradas inválidas na API. O teste troca `api.connect` por uma função que falha, o que prova que a recusa vem antes de qualquer consulta.
- 16 query strings inválidas no HTTP, com `_history` e `_count_history` trocados por funções que falham. O resultado é 400, não 500, o que prova que o histórico não foi consultado.
- 24 combinações válidas de orçamento confirmam três coisas: as arestas de histórico nunca passam de `max_edges`, as contas nunca passam de `max_nodes`, e pagador, recebedor e o evento estão sempre presentes.
- 6 casos de paginação inválida.

**Servidor real** (`/api/case/1928514`):

| Parâmetros | Resposta |
|---|---|
| `max_edges=-1&max_nodes=1` (caso da revisão) | **400** |
| `max_nodes=1` | 400 |
| `max_edges=201` | 400 |
| `hops=3` | 400 |
| `max_edges=+5` | 400 |
| `max_edges=0&max_nodes=2` | 200: só o evento, 2 contas |
| `source_line` inexistente | 404 |

**Interface.** Os controles agora se chamam **"Earlier transfers (max)"** e **"Accounts (max, incl. payer & payee)"**. Uma nota explica que o evento é desenhado além do limite de transferências. A contagem mostra, por exemplo: "Showing this transaction + 31 earlier transfers (limit 60) and 21 accounts (limit 30)". Conferi no navegador, sem erros no console.

## Os testes detectam os bugs?

Rodei os novos testes contra três cópias do código, cada uma com uma correção desligada:

| Cópia | Testes que falham |
|---|---|
| Sem proteção | 18 |
| Sem vínculo e só decisões primárias conferidas | 9 |
| Sem validação de limites na API | 21 |

Com a validação da API desligada, a camada HTTP continua recusando valores com sinal, pela checagem de dígitos. Isso mostra que as duas camadas funcionam de forma independente.

Não guardei uma cópia do código v1 original. Por isso as falhas foram reproduzidas por essas cópias com as correções desligadas, e não pelo código antigo literal.

## Hashes dos artefatos congelados

Calculei os hashes de 52 arquivos antes e depois da entrega: `final_eval/`, `models/`, `data/interim/ibm/`, `hgb/` e `baseline_logreg/`. São **idênticos**.

| Artefato | SHA-256 (prefixo) |
|---|---|
| `freeze_manifest.json` | `ced5d90b…` |
| `test_results.json` | `74dfab68…` |
| `TEST_SCORING.marker.json` (`stage=completed`) | `c8342bcd…` |
| `test_scores/score_hgb.npy` | `308edb90…` |
| `hi-small_features_v1_1.csv` | `d84d7fb3…` |
| `models/logreg_v1/validation_scores.csv` | `222731ff…` |
| `models/hgb_v1/lr0.1_it800/pipeline.joblib` | `095df2b1…` |
| `explorer.sqlite` (não reconstruído) | `cee912c5…` |

## Arquivos alterados

- `src/fni/explorer/index.py`: `output_files`, `protected_paths`, `protect_outputs`, `check_frozen_bindings`, checagem das quatro decisões e publicação atômica do sidecar.
- `src/fni/explorer/api.py`: `LIMITS` e `check_limit`; validação em `case`, `context` e `alerts`.
- `src/fni/explorer/server.py`: parser estrito de inteiros, 400 antes das consultas, 404 para caso inexistente.
- `src/fni/explorer/static/index.html`: rótulos e nota sobre os limites.
- `src/fni/__main__.py`: a CLI passa a depender da proteção de `build_index`.
- `tests/test_explorer_v1_1.py`: 99 testes novos. `tests/test_explorer.py`: ajuste de uma asserção.
- `docs/EXPLORER.md` (seção v1.1), `docs/DECISIONS.md` (D45) e `README.md`.

## Limitações e o que não foi feito

- **Pastas protegidas.** A pasta de dados (`data/interim/ibm/`) não é protegida como pasta, porque ela abriga o índice. Os arquivos dela são protegidos um a um. Um arquivo novo com nome inédito ali continua permitido.
- **Janela entre os dois `rename`.** Há uma janela mínima entre a publicação do índice e a do sidecar. Uma falha exatamente nesse ponto deixaria o sidecar anterior ao lado do índice novo.
- **Corrida de arquivos.** A proteção é uma checagem feita antes da escrita. Ela não protege contra outro processo trocando arquivos durante a construção.
- **Capturas antigas.** As capturas em `docs/screenshots/` são da v1 e não mostram os novos rótulos de limite.
- **Próximos passos.** Nada além das três correções foi feito: nenhum experimento novo nem GNN.
