# Fraud Network Investigator: explorador local v1

Data: 2026-11-30 · Dados: **IBM AML-Data HI-Small** (sintéticos, simulador da IBM, CDLA-Sharing-1.0)
Entrega: demonstração local para revisão, em modo **somente leitura** sobre os resultados congelados.

> Nada foi treinado, congelado ou pontuado de novo. `final-freeze` e `final-score` **não** foram executados.
> Os artefatos e o marcador da avaliação final seguem intactos: `test_results.json` `74dfab68…`,
> `freeze_manifest.json` `ced5d90b…` (conferido com `.sha256`) e marcador `completed`, com os horários
> originais de 14:00–14:04.

---

## 1. Documentação consolidada

- **Correção sobre o `final-freeze`:** ele **percorre o CSV inteiro para calcular o hash**, e as linhas de teste são lidas pelo parser e descartadas em seguida. **Só a validação é retida**, para reproduzir os escores. O teste nunca foi guardado, transformado, pontuado nem usado para ajuste.
  - Corrigido em `ML_PROTOCOL.md` §11.15 (com nota de correção), `DECISIONS.md` D43, `README.md`, `final_eval.py` (docstring e comentário) e na ajuda da CLI.
  - Também ganhou uma **errata** no `RELATORIO_AVALIACAO_FINAL.md`, sem alterar nenhum número.
- **Tabela inicial do README:** substituída por um quadro de estado atual (dados, features, modelos, avaliação e interface já implementados). Duas linhas separam os limites:
  - **grafo em memória**, usado na visualização: validado até 300 mil transferências, cerca de 2,2 KB por transferência;
  - **pipeline de modelagem em streaming**: medido nos 5,08M de linhas.

## 2. Arquitetura (registrada antes da implementação em `docs/EXPLORER.md`)

- **Servidor:** HTTP da biblioteca padrão, só em 127.0.0.1.
- **Índice:** **SQLite somente leitura**, com uma página HTML única em JavaScript puro e Plotly local.
- **Dependências:** nenhuma nova.

```
sorted CSV + line map + feature table ──► fni explorer-index (1 passada; hashes conferidos) ──► explorer.sqlite (1,8 GB)
test_scores/*.npy  (escores e decisões congelados)  ──┘     validação: escores salvos + limiares hex congelados
fni explorer ──► /api/overview  /api/alerts  /api/case/<source_line>  ──► index.html (Overview · Alerts · Case details)
```

**Memória limitada:**
- Nenhum NetworkX global e nenhum carregamento dos 5M de linhas no servidor.
- O contexto sai de consultas indexadas em `tx(src, minute)` e `tx(dst, minute)`.
- Cada caso gera um `MultiDiGraph` pequeno, só para o desenho, com orçamento de nós e de arestas.

**Separação entre os três tipos de informação:**
- **Decisão do modelo:** escores salvos e as quatro decisões congeladas (primária e secundária, para cada modelo).
- **Contexto observado:** transferências anteriores das contas envolvidas.
- **Rótulo do simulador:** fica numa tabela própria, `labels`. Toda conexão fora do modo de revelação recebe um **autorizador SQLite que proíbe ler `labels`**. Até `COUNT(*)` e `JOIN` são negados, como os testes mostram.
- Por isso, listagem, ordenação, filtros e seleção de contexto **não têm como** usar rótulos. A revelação é explícita, retrospectiva e exibida num painel separado.

**Índice reprodutível:**
- O construtor confere os SHA-256 dos insumos contra os manifestos (CSV ordenado, mapa de linhas, tabela de features, arrays do teste, escores da validação).
- Ele exige que as decisões salvas do teste sejam iguais à regra congelada aplicada aos escores salvos.
- Ele exige que as decisões da validação, refeitas com os limiares hex congelados, reproduzam as contagens congeladas: 5.077 / 1.810 / 5.077 / 790.
- Exige ainda `source_line` idêntico linha a linha entre os três arquivos.
- A publicação é atômica.

**Regras do contexto de um evento no minuto *m*:**
- Inclui só transferências com `minute < m` envolvendo o pagador ou o recebedor (salto 1), mais a própria transação, destacada. **Outras transferências do mesmo minuto ficam de fora.**
- A seleção é por recência (minuto decrescente, depois `source_line` decrescente), determinística e sem rótulos.
- Orçamentos ajustáveis: `max_edges` e `max_nodes`. Com 2 saltos, o salto 1 usa no máximo 2/3 das arestas.
- A **contagem exata** do histórico de salto 1 é calculada, então as omissões são informadas.
- Direção, autotransferências e repetições aparecem como uma aresta por `source_line`.
- Os resumos de valores são **por moeda**, sem nunca somar moedas diferentes.

**Linguagem da interface:** os escores aparecem como "ranking scores (log-odds scale), not probabilities". As features e os formatos do grafo são apresentados como **contexto para investigação, não explicação** do escore, porque nenhuma atribuição foi calculada.

## 3. As três áreas

| Área | Conteúdo | Captura |
|---|---|---|
| **Overview** | Origem sintética e licença; divisão temporal com o uso de cada partição; AP de referência, logística e HGB (teste, com IC aproximado, e validação); **ponto PRIMÁRIO** (0,5 % da validação) e **SECUNDÁRIO** (F1 na validação), com limiares hex e métricas no teste; nota sobre a taxa de alertas no teste ter passado da meta | `docs/screenshots/explorer_01_overview.jpg` |
| **Alerts** | Lista paginada (validação ou teste), com ordenação por escore HGB, escore logístico ou tempo; filtros por decisão congelada, moeda de pagamento, formato e conta; colunas de data, contas, valores e moedas, escores e decisões. Sem rótulos | `docs/screenshots/explorer_02_alerts.jpg` |
| **Case details** | Transação com `source_line` rastreável até a linha do `HI-Small_Trans.csv`; painéis **1 Decisão do modelo** (com as 27 features e o aviso "not an explanation"), **2 Contexto observado** (grafo dirigido, omissões, resumo por moeda, tabela das arestas) e **3 Rótulo do simulador** (oculto; botão "Reveal label (retrospective)") | `explorer_03_case_label_hidden.jpg`, `explorer_04_case_context_hop1.jpg`, `explorer_05_case_context_hop2.jpg`, `explorer_06_case_label_revealed.jpg` |

**Conferido no navegador** (painel interno, temas claro e escuro, sem erros no console):
- a navegação entre as três áreas;
- o filtro "HGB primary alert" mais Euro (1.374 resultados);
- a paginação;
- abrir caso, redesenhar com 1 e 2 saltos;
- revelar e ocultar o rótulo. O contexto ficou idêntico com o rótulo oculto e revelado.

## 4. Recursos medidos

Uma execução por item. `scripts/measure.py` mede tempo e pico de RSS; o log está em `outputs/ibm-hi-small/measurements_modeling.jsonl`.

| Item | Resultado |
|---|---|
| `fni explorer-index` | **48,6 s, pico 657 MiB**. 5.078.345 transações, 2.030.713 pontuadas. Banco de 1,82 GB em `data/interim/ibm/` (fora do Git) |
| Camada de consulta (`scripts/explorer_bench.py`: 80 consultas de alertas e 120 de casos, com figura Plotly) | **pico 123 MiB**, em 25,8 s no total |
| Alertas (página 1 e página do meio; 4 ordenações × 5 filtros × 2 partições) | p50 217 ms, p95 641 ms, máx. 776 ms. O custo vem das páginas profundas com OFFSET |
| Caso, 1 salto (60 arestas / 30 nós) | p50 15 ms, p95 112 ms, máx. 272 ms |
| Caso, 2 saltos (200 arestas / 80 nós) | p50 31 ms, p95 112 ms, máx. 155 ms |
| Maior histórico do benchmark | conta com **133.386** transferências anteriores: desenhadas 43, omitidas 133.343 (informado na tela) |

A sessão interativa do servidor não deixou registro de pico de memória, porque foi encerrada com Ctrl+C. Por isso usei o benchmark, que exercita a mesma camada de consulta e a mesma figura que os endpoints usam.

## 5. Testes

**100 passaram.** São os 92 anteriores mais 8 de `tests/test_explorer.py`:

| Tema | Teste |
|---|---|
| Correspondência escores ↔ `source_line` ↔ transações | `test_real_scores_map_to_saved_arrays_and_source_lines`: 300 linhas de teste e 300 de validação, escores **iguais exatamente** aos arrays salvos e decisões iguais às congeladas. `test_real_rows_match_original_file_lines`: 200 linhas comparadas campo a campo com a linha correspondente do arquivo original da IBM |
| Sem futuro e sem o mesmo minuto | `test_context_is_strictly_earlier_and_keeps_direction_self_and_repeats`: exclui dois eventos do mesmo minuto e um futuro; preserva autotransferência, direção reversa e repetições; total exato. **Mutação verificada:** trocar `minute < m` por `minute <= m` faz o teste falhar |
| Independência dos rótulos | `test_selection_and_listing_never_depend_on_labels`: dois bancos que só diferem nos rótulos produzem alertas (todas as ordenações) e contextos idênticos. O autorizador nega `SELECT` direto, `COUNT(*)` e `JOIN` em `labels`. Revelar o rótulo não altera o contexto |
| Paginação | `test_pagination`: totais e número de páginas, última página parcial, nenhuma lacuna ou repetição entre páginas, limite de 200 linhas por página, filtro por decisão, recusa de partição não pontuada e de ordenação inválida |
| Limites do grafo | `test_limits_and_omission_counts`: orçamento de arestas e de nós, contagem de omitidas, ordem por recência e reserva para o salto 2 |
| Moedas | `test_summary_never_adds_currencies` |
| Servidor | `test_real_server_endpoints_and_labels_hidden_by_default`: endpoints respondem; rótulo oculto por padrão; histórico estritamente anterior; texto "not probabilities" presente |

## 6. Como iniciar

```bash
cd fraud-network-investigator && export PYTHONPATH=src
.venv/bin/python -m fni explorer-index        # só na primeira vez (~49 s)
.venv/bin/python -m fni explorer              # abrir http://127.0.0.1:8800
```

## 7. Demonstração de dois minutos

| Tempo | O que fazer | O que observar |
|---|---|---|
| 0:00–0:25 | Abrir **Overview** | Os dados são sintéticos da IBM; a divisão é temporal (treino, validação, teste e cauda excluída); AP no teste de 0,073 (logística) e 0,422 (HGB); o ponto PRIMÁRIO alertou 1,0 % e 0,6 % no teste, acima da meta de 0,5 % calibrada na validação; o SECUNDÁRIO tem 60 % de precisão e 39 % de recall no HGB |
| 0:25–0:55 | **Alerts**: partição `test`, ordenar por escore HGB, filtro "HGB primary alert" e moeda "Euro", clicar Apply, avançar uma página | Os escores aparecem como escores, não probabilidades; as decisões são congeladas; a nota diz que não há rótulos na lista |
| 0:55–1:35 | Abrir uma linha, por exemplo `source_line 3162525` | A **linha 3.162.525 do arquivo original**; o painel 1 mostra os escores e as decisões dos dois modelos e as features, com o aviso "not an explanation"; o painel 2 mostra o grafo dirigido (laranja = esta transação), "107 earlier transfers in total, 47 not drawn" e o resumo por moeda. Trocar para *Hops = 2* e clicar Redraw |
| 1:35–2:00 | Clicar **Reveal label (retrospective)** | O rótulo aparece num painel separado, com a nota de que não foi usado pelo modelo, pela lista nem pelo contexto. O grafo continua idêntico. Clicar **Hide label** |

## 8. Arquivos

- **Novos:**
  - `src/fni/explorer/{__init__.py, index.py, api.py, graphview.py, server.py, static/index.html}`;
  - `scripts/explorer_bench.py`, `tests/test_explorer.py`, `docs/EXPLORER.md`, `docs/screenshots/explorer_0[1-6]_*.jpg`;
  - `outputs/ibm-hi-small/explorer_bench.json`;
  - `data/interim/ibm/explorer.sqlite` com `.json` (fora do Git).
- **Alterados:**
  - `src/fni/__main__.py`: comandos `explorer-index` e `explorer`; texto de ajuda do `final-freeze`;
  - `src/fni/final_eval.py`: só docstring e comentário;
  - `README.md`, `docs/ML_PROTOCOL.md`, `docs/DECISIONS.md` (D43 corrigida, D44 nova), `RELATORIO_AVALIACAO_FINAL.md` (errata).

## 9. Limitações

- É uma demonstração local para um único usuário: sem autenticação, sem gestão de casos e sem anotações.
- Alertas em páginas profundas podem levar até cerca de 0,8 s (paginação por OFFSET). Paginação por chave seria a melhoria natural.
- O índice ocupa 1,8 GB em disco e precisa ser reconstruído (cerca de 49 s) se os insumos mudarem. O construtor recusa insumos com hash divergente.
- Contexto:
  - o salto 2 é limitado a 3 transferências por conta, e seus totais não são contados;
  - o layout do grafo fica carregado com muitas transferências repetidas.
- O resumo por moeda cobre só as transferências desenhadas, não o histórico completo. A tela informa quantas ficaram de fora.
- **Nenhuma explicação do modelo foi calculada.** Features e formatos são contexto, não causa. Os escores não são probabilidades.
- A partição de teste aparece na lista porque a avaliação já terminou. Navegar por ela não muda nenhum modelo nem limiar, mas qualquer nova experiência precisa de uma revisão de protocolo e não pode escolher nada a partir do que for visto aqui.
- Tudo são dados de simulador.

**Entrega concluída para revisão.** O servidor de demonstração continua rodando localmente em http://127.0.0.1:8800.
