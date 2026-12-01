# Fraud Network Investigator: relatório da Entrega 1.1

Data: 2026-11-28 · Versão: `fni 0.1.1` · Pasta: `Claude-Code-Lab/fraud-network-investigator/`
Escopo: correções da revisão e preparação de dados para ML. **Nenhum modelo foi treinado
e nenhum desempenho de detecção é anunciado.** O trabalho parou aqui para nova revisão.

Legenda: ✅ implementado e coberto por teste automatizado · 🟡 implementado e verificado
manualmente · 📄 apenas documentado ou especificado · ⏳ pendente.

---

## 1. Correções

| # | Problema da revisão | Correção | Estado | Arquivos |
|---|---|---|---|---|
| 1 | `ingest` sobrescrevia um CSV de entrada chamado `rejected_rows.csv` quando `--out` apontava para a pasta dele | Novo `safety.assert_no_collision`. Cada comando (`ingest`, `demo`, `split`) lista **todas** as saídas planejadas e compara com a entrada **antes de criar pastas ou escrever**. A comparação usa o caminho resolvido (`..`, caminhos relativos, pasta via symlink) e `os.path.samefile` (hard link, symlink, nome com outra caixa no APFS). Também recusa escrever através de um symlink de saída. Em caso de colisão: mensagem clara, código de saída 2, nada é escrito | ✅ | `src/fni/safety.py`, `pipeline.py`, `split.py`, `__main__.py` |
| 2 | Arquivo só com cabeçalho ou com todas as linhas rejeitadas causava `KeyError` e índices inexistentes | `summarize` devolve a estrutura completa (`date_range: null`, listas vazias). `choose_focus` não indexa listas vazias. O HTML mostra "No valid transactions: there is nothing to draw" e os relatórios de ingestão e de rejeitados são gerados normalmente | ✅ | `analysis.py`, `pipeline.py`, `visualize.py` |
| 3 | `requires-python >=3.11`, mas NetworkX 3.7 e NumPy 2.5.5 exigem `>=3.12` | `requires-python = ">=3.12,!=3.14.1"`: os metadados do NetworkX 3.7 também excluem a 3.14.1. README e `requirements.txt` foram alinhados. Um teste compara a faixa do projeto com a `Requires-Python` instalada de cada dependência | ✅ | `pyproject.toml`, `requirements.txt`, `README.md` |
| 4a | Transferência com rótulo 1 que é autotransferência contava duas vezes | Contagem de transferências **incidentes**: a autotransferência conta uma vez | ✅ | `graph.py` (`build_graph`) |
| 4b | Hover de contrapartes: `succ \| pred - {n}` era interpretado como `succ \| (pred - {n})` | Função única `counterparties(g, n) = (succ ∪ pred) − {n}`, usada no HTML | ✅ | `graph.py`, `visualize.py` |
| 5 | Não havia orçamento de arestas na visualização | `neighborhood(..., max_edges)` e a opção `--max-edges` (padrão 60). Ordem de seleção: salto da ponta mais próxima, salto da ponta mais distante, timestamp, `tx_id`. É **determinística e não olha rótulos**. Contas que ficam sem aresta desenhada saem da visão. O grafo original não é alterado. O título da visão e o `run_manifest.json` mostram quantas contas e transferências foram omitidas | ✅ e 🟡 (conferido no navegador) | `graph.py`, `visualize.py`, `pipeline.py` |

Reprodução do caso do revisor, depois da correção:

```
$ cp data/synthetic/fni-synthetic-v1_trans.csv $D/rejected_rows.csv
$ python -m fni ingest $D/rejected_rows.csv --out $D
error: Output $D/rejected_rows.csv would overwrite input $D/rejected_rows.csv. Choose another --out directory. Source data is never written to.
exit=2      # SHA-256 antes = depois = ff88b853…9619082; nenhum arquivo novo na pasta
```

Observações:
* Nos exemplos sintéticos, os números não mudaram com a correção 4a, porque as 3 autotransferências do conjunto têm rótulo 0. Os testes usam um caso com rótulo 1.
* A regra antiga do `demo` ("a pasta de saída deve ser diferente da pasta da entrada") foi trocada pela verificação exata de colisão. Agora é permitido gravar na mesma pasta quando os nomes não colidem, o que é coberto por teste.
* Um arquivo de 0 bytes, sem cabeçalho, continua sendo erro (código 2), porque não há esquema para verificar. A pasta de saída vazia pode chegar a ser criada nesse caso.

## 2. Preparação para machine learning

* Unidade de previsão: **transação**.
* `docs/ML_PROTOCOL.md` 📄 cobre todos os pontos pedidos:
  - divisão cronológica sem separar timestamps iguais;
  - relatório por partição;
  - duplicatas entre partições;
  - features só com informação anterior a *t*, com eventos no mesmo minuto processados em lote, sem ordem inventada;
  - preprocessamento ajustado só no treino;
  - rótulos e atributos derivados deles proibidos como features;
  - métricas: PR-AUC, precisão, recall, falsos positivos e matriz de confusão;
  - limiar escolhido na validação e teste usado uma única vez;
  - comportamento quando falta uma classe numa partição.
* `python -m fni split` ✅ implementa a divisão e o relatório (sem treino):
  `outputs/split-synthetic/split_report.json` e `split_assignments.csv` (só `tx_id`, linha e partição, sem rótulos).

Resultado no conjunto sintético (**somente para teste e demonstração**):

| Partição | Transações | Rótulo 1 | Período | Ambas as classes? |
|---|---:|---:|---|---|
| treino | 251 | 21 | 2022-09-01 00:49 → 2022-09-10 17:24 | sim |
| validação | 54 | 4 | 2022-09-10 19:08 → 2022-09-12 22:19 | sim (mas só 4 positivos) |
| teste | 53 | **0** | 2022-09-12 23:22 → 2022-09-14 23:27 | **não** |

`status: insufficient_for_evaluation`. Também: 0 timestamps compartilhados entre partições, 0 duplicatas exatas atravessando partições e 1 transferência repetida (o aluguel) com ocorrências em partições diferentes.
A diferença para a divisão do revisor (250/54/54) é de 1 registro: dois eventos no mesmo minuto da fronteira treino/validação ficam juntos no treino. É a regra pedida.

## 3. Documentação

* `docs/BENCHMARK.md`:
  - separa **medido** de **extrapolado**;
  - remove a margem de ±10–20 %, que nunca foi medida, e declara que cada tamanho rodou uma vez;
  - explica que 30 nós não limitam as arestas;
  - explica que leitura colunar não elimina os outros custos de memória (objetos por linha, `Decimal`, conjunto de duplicatas, dicionários de atividade, atributos por aresta no NetworkX);
  - trata qualquer volume acima de 300 mil transferências como **não validado**. A recomendação agora é no máximo 300 mil por execução.
* `docs/HI_SMALL_SETUP.md`: como baixar **só** `HI-Small_Trans.csv`, pelo navegador (ícone de download do arquivo) ou pelo Kaggle CLI com `-f HI-Small_Trans.csv`, e os primeiros comandos (`--limit 1000` para checar o esquema e depois `--limit 300000`).
  **Pendência ⏳:** o arquivo não está no projeto (`data/raw/ibm/` não existe). O download exige a sua conta Kaggle.
* `README.md`: versões de Python, comandos `split` e `--max-edges`, proteção de entrada, saídas novas.
  `docs/DECISIONS.md`: decisões D17 a D23. `docs/DATA_SOURCE.md` aponta para o guia do HI-Small.
* Nova captura: `docs/screenshots/04_edge_budget_omissions.jpg`. Mostra o título "showing 7 of 14 accounts and 6 of 13 transfers" e a linha "Not drawn: 7 account(s) and 7 transfer(s)".

## 4. Testes

**51 passaram e 0 falharam (0,30 s).** São os 31 anteriores mais 20 novos em `tests/test_regressions_1_1.py`:

| Problema | Testes |
|---|---|
| Sobrescrita | `test_reported_reproduction_input_named_like_an_output` (para `ingest`, `demo` e `split`), `test_alias_via_dotdot_and_relative_path`, `…symlinked_directory`, `…hard_link`, `…output_symlink_to_input`, `…letter_case_on_case_insensitive_fs` (executou de fato: o APFS daqui não diferencia maiúsculas de minúsculas), `test_same_folder_without_name_clash_is_allowed` |
| Sem transações válidas | `test_no_valid_transactions_produces_clear_outputs` (só cabeçalho; todas rejeitadas) |
| Versões | `test_requires_python_is_not_wider_than_dependencies` |
| Rótulo 1 / contrapartes | `test_label1_self_transfer_counts_once`, `test_counterparties_exclude_self_after_union` |
| Orçamento de arestas | `test_edge_budget_limits_only_the_view`, `test_edge_budget_selection_ignores_labels`, `test_html_reports_omissions` |
| Divisão | `test_split_never_separates_equal_timestamps`, `test_split_flags_partition_without_both_classes`, `test_split_rejects_bad_fractions` |

**Verificação de que os testes pegam os bugs antigos (mutação manual):**
* Com `assert_no_collision` desativado, 8 testes de colisão falharam.
* Com a expressão antiga de contrapartes, o teste correspondente falhou.

## 5. Comandos executados

```bash
export PYTHONPATH=src
.venv/bin/python -m pytest -v                                  # 51 passed
.venv/bin/python -m fni generate-synthetic                     # SHA-256 inalterado: ff88b853…9619082
.venv/bin/python -m fni demo
.venv/bin/python -m fni demo --out outputs/demo-synthetic-focus --focus 904:FEE6F2606 --focus 900:F00SHARED --focus 903:F00SHARED
.venv/bin/python -m fni demo --out outputs/demo-synthetic-edge-budget --max-edges 6
.venv/bin/python -m fni ingest data/synthetic/fni-synthetic-v1_trans.csv --out outputs/ingest-synthetic
.venv/bin/python -m fni split  data/synthetic/fni-synthetic-v1_trans.csv --out outputs/split-synthetic
# casos de borda via CLI: reprodução do revisor (exit 2, arquivo intacto); só cabeçalho (exit 0, HTML
# "No valid transactions"); arquivo de 0 bytes (exit 2, "is empty")
```

O benchmark **não** foi executado de novo. Os números de `BENCHMARK.md` são da versão 0.1.0, e isso está declarado no documento.

## 6. Limitações restantes

* Nenhum dado IBM foi processado. O HI-Small está pendente do seu download.
* Acima de 300 mil transferências o comportamento não foi validado. A estrutura em memória (cerca de 2,2 KB por transferência, medido) precisa ser redesenhada antes de processar o HI-Small inteiro.
* O conjunto sintético não serve para treinar nem avaliar: o teste tem 0 positivos e a validação tem 4.
* A visão "label-1 groups" do HTML usa rótulos, de propósito, para exploração retrospectiva. Pelo protocolo, isso nunca vira feature.
* A política para duplicatas exatas (manter ou remover) e para valores zero ainda está pendente da sua decisão.
* Fora do projeto continua existindo `Claude-Code-Lab/.claude/launch.json`, criado na Entrega 1 para o preview. Pode ser apagado.

## 7. Próximo passo proposto (não iniciado)

1. Você baixa `HI-Small_Trans.csv` seguindo `docs/HI_SMALL_SETUP.md`.
2. Rodar `ingest --limit 1000` para conferir o esquema e depois `demo`/`split --limit 300000`. Verificar as classes por partição e a semântica de `Amount Received`.
3. Só depois da revisão: implementar as features conforme `ML_PROTOCOL.md` e treinar.
