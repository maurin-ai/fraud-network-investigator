# Fraud Network Investigator: relatório da Entrega 1

Data: 2026-11-27 · Pasta: `Claude-Code-Lab/fraud-network-investigator/`
Escopo: ingestão, validação, análise descritiva, rede de transações e demonstração em HTML.
**Nenhum modelo foi treinado.** O trabalho parou aqui para revisão.

Legenda usada abaixo:
* ✅ **implementado e testado**: coberto por testes automatizados ou verificado executando.
* 🟡 **implementado, verificado só manualmente**
* ⏳ **apenas planejado**

---

## 1. O que foi implementado e onde

| Item | Estado | Arquivo(s) |
|---|---|---|
| Mapeamento explícito do esquema IBM, por **posição**: o cabeçalho repete `Account`, e o texto do cabeçalho é conferido | ✅ | `src/fni/schema.py` |
| Carregador CSV com caminho via linha de comando, validação de timestamp, valores (`Decimal`, finitos, ≥ 0), campos obrigatórios e rótulo | ✅ | `src/fni/ingest.py` |
| Conta = `banco:conta`, com o banco como texto para preservar zeros à esquerda | ✅ | `ingest.py` (`account_key`) |
| Valor e moeda sempre juntos; lado pago e lado recebido separados | ✅ | `ingest.py`, `analysis.py` |
| Relatório de aceitos/rejeitados/motivos/avisos e CSV de rejeitados com o número da linha de origem | ✅ | `ingestion_report.json`, `rejected_rows.csv` |
| Fonte intacta (só leitura) e SHA-256 registrado | ✅ | `ingest.py`, teste `test_source_file_is_not_modified` |
| Análise: transações, contas, bancos, intervalo de datas, valores **por moeda**, rótulos, formatos, contas mais conectadas e mais ativas, limitações | ✅ | `src/fni/analysis.py`, `summary.json` |
| Grafo `MultiDiGraph`, com uma aresta por transferência, chave `tx_id`, direção preservada | ✅ | `src/fni/graph.py` |
| Agregação **explícita e opcional** por par e por moeda | ✅ | `graph.py` (`aggregate_pairs`) |
| Vizinhança (ego network) com saltos, direção e limite de nós | ✅ | `graph.py` (`neighborhood`) |
| HTML interativo autocontido (funciona offline) com resumo, várias visões de rede, relatório de ingestão, limitações e procedência | 🟡 (aberto e inspecionado no navegador) | `src/fni/visualize.py`, `outputs/demo-synthetic/network.html` |
| Rótulos exibidos como "dataset label, not prediction", com aviso de que um padrão não é prova | ✅ (teste confere o texto) e 🟡 (visual) | `visualize.py` |
| Procedência em **todos** os resultados (nome do dataset, caminho, SHA-256, horário, versão) | ✅ | `src/fni/pipeline.py` |
| Conjunto sintético determinístico, identificado como "NOT IBM data" | ✅ | `src/fni/synthetic.py`, `data/synthetic/` |
| CLI: `generate-synthetic`, `ingest`, `demo` | ✅ (executada) | `src/fni/__main__.py` |
| Benchmark de tempo e memória | ✅ (executado) | `scripts/benchmark.py`, `docs/BENCHMARK.md` |
| Documentação: README (inglês), fonte e licença, decisões | ✅ | `README.md`, `docs/DATA_SOURCE.md`, `docs/DECISIONS.md` |
| Leitura de `*_accounts.csv` e `*_Patterns.txt` da IBM | ⏳ | n/a |
| Backend colunar (Polars/pyarrow) para arquivos com milhões de linhas | ⏳ | n/a |
| Treinamento e comparação de modelos | ⏳ (próxima entrega) | n/a |

Artefatos de exemplo gerados:
* `outputs/demo-synthetic/`: execução padrão.
* `outputs/demo-synthetic-focus/`: execução com `--focus` em uma conta com aluguel repetido (arestas paralelas) e na conta `F00SHARED` nos bancos 900 e 903.
* `outputs/ingest-synthetic/`: somente validação.

## 2. Comandos executados e resultados

```bash
python3 -m venv .venv
.venv/bin/pip install networkx plotly pytest numpy      # versões fixadas em requirements*.txt
export PYTHONPATH=src
.venv/bin/python -m fni generate-synthetic
.venv/bin/python -m fni demo
.venv/bin/python -m fni demo --out outputs/demo-synthetic-focus --focus 904:FEE6F2606 --focus 900:F00SHARED --focus 903:F00SHARED
.venv/bin/python -m fni ingest data/synthetic/fni-synthetic-v1_trans.csv --out outputs/ingest-synthetic
.venv/bin/python -m pytest -v
.venv/bin/python scripts/benchmark.py 1000 10000 100000 300000
```

**Testes: 31 passaram e 0 falharam (0,20 s).** Por requisito:

| Requisito | Testes |
|---|---|
| Mapeamento de contas e transações | `test_positional_mapping_keeps_sender_and_receiver_apart`, `test_bank_code_leading_zeros_preserved_and_part_of_identity`, `test_amount_and_currency_kept_separately_and_exact`, `test_unlabeled_variant_accepted_with_none_label` |
| Registros inválidos | `test_invalid_rows_rejected_with_reason` (12 casos), `test_unknown_header_is_refused`, `test_warnings_do_not_reject`, `test_duplicates_kept_and_counted`, `test_source_file_is_not_modified` |
| Direção e multiplicidade | `test_direction_preserved`, `test_multiplicity_preserved_one_edge_per_transaction`, `test_aggregation_is_explicit_and_per_currency`, `test_neighborhood_hops_direction_and_budget`, `test_summary_never_sums_across_currencies` |
| Reprodutibilidade do sintético | `test_same_seed_same_bytes`, `test_different_seed_different_data`, `test_committed_sample_matches_generator`, `test_ground_truth_lines_point_at_expected_rows` |
| Fluxo completo | `test_end_to_end_outputs_and_provenance` |

Resultado da demonstração com o conjunto sintético:
* 364 linhas lidas: **358 aceitas e 6 rejeitadas** (as 6 inválidas propositais: timestamp, valor negativo, valor não numérico, conta de destino ausente, rótulo inválido, número de colunas). 1 duplicata exata foi mantida e contada.
* 176 contas, 5 bancos, de 2022-09-01 00:49 a 2022-09-14 23:27.
* Rótulos do dataset: 333 com rótulo 0 e 25 com rótulo 1. 24 contas tocam ao menos uma transferência com rótulo 1.
* 5 transferências entre moedas diferentes e 3 autotransferências.
* Pago por moeda: US Dollar 264.414,65 (318 transf.), Euro 14.364,55 (40). As moedas não são somadas entre si.
* Conta com mais contrapartes: `904:FF0C26424` (13). É o "coletor" do fan-in seguido de fan-out, com rótulo 1.
  A terceira, `902:F614796C9` (10 contrapartes, todas de entrada), é o **comerciante legítimo** (rótulo 0). Isso ilustra que um mesmo formato de rede pode ser benigno.
* SHA-256 do CSV sintético: `ff88b853bde6093d7223c4e85044c92c48bcc38816e6a005989ecd03c9619082`.

Problemas encontrados e corrigidos durante a verificação:
1. Faltava `numpy`, exigido por `spring_layout`. Foi adicionado e documentado (D11).
2. A primeira visão de 2 saltos ao redor de um hub virou um emaranhado ilegível (vi isso na captura). Mudei o padrão para 1 salto em hubs e 2 em grupos com rótulo 1, deixei o fundo sintético mais esparso e limitei a 30 nós (D12).
3. O CSV de rejeitados juntava as células com vírgula, o que ficava ambíguo para `12,50`. Agora as células são gravadas como lista JSON.
4. Contagem da linha duplicada no arquivo de ground truth: corrigida antes da primeira execução e coberta por teste.

## 3. Fonte utilizada e situação do download

* **Fonte efetivamente usada: somente o conjunto sintético próprio "FNI synthetic v1 (NOT IBM data)".**
* IBM/AML-Data: o repositório GitHub contém apenas README e LICENSE. O código está sob Apache-2.0 e os **dados sob CDLA-Sharing-1.0**. Os dados ficam no Kaggle (`ealtman2019/ibm-transactions-for-anti-money-laundering-aml`, zip de 7,614 GB).
* Confirmei o esquema e a licença pelos metadados públicos do Kaggle (Croissant), sem login. **O download não foi feito:** a API do Kaggle respondeu 404 sem credenciais e o link Box antigo respondeu 404. As instruções exatas para baixar estão em `docs/DATA_SOURCE.md`.
* Inconsistência registrada: a descrição do Kaggle diz que `Amount Received` é "do From account", o que parece um erro de documentação. Tratei o recebido como o lado do destinatário. Isso **precisa ser verificado** nos arquivos reais.

## 4. Medições

Método: um subprocesso novo para cada tamanho, `time.perf_counter` por etapa e pico de RSS via `resource.getrusage().ru_maxrss` (processo inteiro, com linha de base de cerca de 42 MiB). Máquina: Apple Silicon arm64, 10 núcleos, 16 GiB, macOS 26.5, Python 3.14.0, uma execução por tamanho.

| Transferências | Total | Pico RSS |
|---:|---:|---:|
| 1.058 | 0,11 s | 119 MiB |
| 10.058 | 0,21 s | 135 MiB |
| 100.058 | 1,37 s | 309 MiB |
| 300.058 | 4,31 s | 689 MiB |

O crescimento é aproximadamente linear: cerca de 2,2 KB de RSS e cerca de 14 µs por transferência. Por **extrapolação, sem medição**, 5 milhões de linhas (porte reportado do HI-Small) ocupariam cerca de 11 GB.
**Recomendação:** até cerca de 1 milhão de transferências por execução no design atual. Antes de usar o HI-Small completo, migrar a ingestão para formato colunar e medir de novo. Detalhes em `docs/BENCHMARK.md`.

## 5. Problemas, limitações e decisões pendentes

* Os dados IBM reais não foram processados. Tudo o que se afirma sobre eles vem de metadados e do README.
* As listas de moedas e formatos conhecidos são suposições, por isso geram aviso e não rejeição. Validar com os dados reais.
* O sintético tem padrões "limpos". Os padrões reais da IBM estão mais misturados com ruído.
* `--limit` pega as primeiras N linhas. Como os arquivos IBM são ordenados no tempo, isso **não** é uma amostra aleatória.
* O HTML tem cerca de 4,7 MB porque o Plotly vai embutido para funcionar offline.
* Para instalar as dependências, precisei rodar o `pip` fora do sandbox do Claude Code. Lá dentro, o macOS não permitia verificar certificados TLS. A verificação de certificados continuou ativa.
* Criei `Claude-Code-Lab/.claude/launch.json`, uma configuração do servidor de preview do navegador, fora da pasta do projeto. Pode ser apagado.
* **Decisões pendentes para o revisor:**
  1. Política de duplicatas exatas: manter (como está) ou deduplicar?
  2. Valores zero: hoje são aceitos com aviso. Devem ser rejeitados?
  3. Próximo passo de dados: baixar o HI-Small e trocar para Polars/pyarrow antes do treinamento?
  4. Unidade de previsão no ML: transação (rótulo nativo) ou conta (rótulo derivado)?

## 6. HTML de demonstração

* `outputs/demo-synthetic/network.html` (abrir no navegador; funciona offline)
* `outputs/demo-synthetic-focus/network.html`
* Capturas: `docs/screenshots/01_summary.jpg`, `02_cycle_label1.jpg` (ciclo A→B→C→D→A), `03_scatter_gather_label1.jpg`

## 7. Perguntas de compreensão e exercício

**Pergunta 1.** O cabeçalho IBM tem duas colunas chamadas `Account`. O que aconteceria
com a direção das arestas se o arquivo fosse lido com `csv.DictReader`? Que teste deste
projeto detectaria esse erro?

**Pergunta 2.** Por que o projeto usa `MultiDiGraph` em vez de `DiGraph`? Dê um exemplo
concreto do conjunto sintético (dica: aluguel repetido) em que `aggregate_pairs` perde
informação, e diga que informação é essa.

**Pergunta 3.** As contas `904:FF0C26424` (13 contrapartes) e `902:F614796C9`
(10 contrapartes, só entradas) são as mais conectadas. Só uma toca transferências com
rótulo 1. O que isso diz sobre usar "número de contrapartes" como único sinal de
suspeita? E por que o rótulo do dataset não é uma "previsão"?

**Exercício de código.** Em `src/fni/graph.py`, implemente:

```python
def fan_in_accounts(g, min_sources: int, window_hours: float) -> list[tuple[str, int]]:
    """Accounts that received transfers from at least `min_sources` DISTINCT
    senders inside some time window of `window_hours`. Return
    [(account, max_distinct_senders_in_any_window)] sorted by count desc, then name.
    Self-transfers do not count."""
```

Dicas: use `g.in_edges(node, data=True)` e o atributo `timestamp` (texto `YYYY-MM-DD HH:MM`,
converta com `datetime.fromisoformat`). Ordene por tempo e use uma janela deslizante
com dois ponteiros.
Escreva um teste em `tests/test_graph.py` que use o conjunto sintético e verifique que, com
`min_sources=5, window_hours=6`, o coletor do FAN-IN aparece.
Depois, explique se o comerciante benigno aparece com `window_hours=24*14`, e por quê.
