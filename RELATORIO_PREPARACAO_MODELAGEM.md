# Fraud Network Investigator: preparação da base de modelagem (IBM HI-Small)

Data: 2026-11-30 · Versão: `fni 0.1.1` · Pasta: `Claude-Code-Lab/fraud-network-investigator/`
Ponto de partida: `~/Downloads/Relatorio_Validacao_IBM_HI_Small.md` e os artefatos dele.
A validação completa **não** foi repetida: o perfil e as medições dela foram importados para
`outputs/ibm-hi-small/`.

> **Nenhum modelo foi treinado e nenhum escore foi calculado. Não há desempenho de detecção a anunciar.**
> Os dados são do **IBM AML-Data HI-Small** (sintéticos, do simulador da IBM). Não são o
> pequeno conjunto sintético próprio (FNI), que continua restrito a testes e demonstração.

Legenda: ✅ implementado, executado e testado · 📄 especificado ou documentado · ⏳ próxima entrega.

---

## 1. Documentação atualizada (item 1 da tarefa)

| Tema | Mudança | Onde |
|---|---|---|
| Ordem do arquivo | A fonte **não** está em ordem temporal. A ordenação externa mediu **2.418.736 inversões adjacentes** (cerca de 48 % dos pares vizinhos) e um salto máximo de 12.156 min para trás. A métrica antiga do perfil (5.073.685) conta linhas abaixo do máximo já visto, não inversões. Agora o perfil também informa `adjacent_inversions` ✅ | `DATA_SOURCE.md` §6, `profile.py`, D31 |
| `--limit` | Documentado como **prefixo físico**: não é janela temporal nem amostra aleatória. O texto antigo ("files are time-ordered") foi corrigido no README, em `HI_SMALL_SETUP.md`, em `ingest.py` e em `analysis.py` | idem |
| Duplicatas | No perfil em streaming, 9 era só um limite inferior. Depois da ordenação, as duplicatas ficam no mesmo lote de minuto e a contagem passa a ser **exata: 9** | `DATA_SOURCE.md` §6 |
| `Amount Received` | **Continua pendente.** O teste empírico deu 97,76 % contra 97,81 %, sem poder de decisão, e as razões recebido/pago por par de moedas variam muito (US Dollar → Euro, de 0,67 a 1,00). Não há conversão, e os valores nunca são somados entre moedas | `DATA_SOURCE.md` §6, D30 |
| Cauda | O Kaggle diz que tudo depois do período principal é lavagem. **Observado:** 655 de 1.108 (59 %) | `DATA_SOURCE.md`, `ML_PROTOCOL.md` |
| Políticas aprovadas | D24: manter duplicatas com aviso. D25: aceitar zero com aviso (0 casos no HI-Small). D26: alvo por transação | `DECISIONS.md` |

## 2. Base temporal de modelagem (item 2 da tarefa) ✅

**Tabela de modelagem separada do grafo de visualização**, sem NetworkX, com memória limitada:

1. `fni sort-file`: ordenação **em disco**, em 11 blocos de 500 mil linhas, seguida de merge k-way. As linhas são copiadas sem alteração. Gera um mapa linha ordenada → linha de origem e um manifesto com os SHA-256.
2. `fni build-features`: lê o arquivo ordenado **um minuto por vez**. As features de todas as linhas de um minuto são calculadas com o estado anterior a esse minuto; só depois o estado é atualizado com o minuto inteiro. O estado ocupa poucos bytes por conta (arrays int64) e há um dicionário de pares já vistos.
3. São 27 features:
   - da própria transação: log dos valores, as duas moedas, formato, se é entre moedas, autotransferência ou mesmo banco, hora e dia da semana;
   - do histórico estritamente anterior do pagador, do recebedor, do par e do par reverso: contagens, contrapartes distintas, minutos desde a última atividade e desde a primeira aparição, e indicador de conta nova.
4. O alvo fica numa coluna própria, `target_is_laundering`, que o código das features nunca lê.

Os testes novos (`tests/test_modeling.py`, 6 testes) verificam:
- a ordenação é estável e as linhas saem idênticas;
- linhas do mesmo minuto não se enxergam;
- as features não mudam quando se acrescentam ou alteram linhas futuras;
- as features são **idênticas com todos os rótulos invertidos**;
- as partições usam minutos completos e a cauda;
- os comandos se recusam a sobrescrever as entradas.

**Total: 64 testes, todos passaram.**

### Partições: protocolo v2, exploratório

| Partição | Linhas | Rótulo 1 | Taxa | Período |
|---|---:|---:|---:|---|
| treino (todo) | 3.046.524 | 2.297 | 0,75 ‰ | 01/09 00:00 → 06/09 13:34 |
| ↳ aquecimento (01/09) | 1.114.921 | 322 | 0,29 ‰ | só alimenta o histórico |
| ↳ treino-ajuste | 1.931.603 | 1.975 | 1,02 ‰ | 02/09 → 06/09 13:34 |
| validação | 1.015.295 | 1.082 | 1,07 ‰ | 06/09 13:35 → 08/09 16:09 |
| teste | 1.015.418 | 1.143 | 1,13 ‰ | 08/09 16:10 → 10/09 23:59 |
| cauda (fora da avaliação) | 1.108 | 655 | 591 ‰ | 11/09 00:05 → 18/09 16:18 |

Cobertura histórica, calculada sem rótulos:

| Dia | Pagadores novos | Recebedores novos | Par já visto |
|---|---:|---:|---:|
| 01/09 | 32,7 % | 33,0 % | 38,5 % |
| 02/09 | 8,9 % | 0,9 % | 75,6 % |
| a partir de 03/09 | ≤ 0,3 % | ≤ 0,1 % | 89–98 % |

Por isso 01/09 é tratado como aquecimento.

- **Cauda:** fica numa partição separada, declarada no manifesto. Não entra no ajuste, no limiar nem nas métricas principais. Avaliar nela premiaria detectar o fim da simulação.
- **Raridade:** cerca de 1 positivo por mil transações. Validação e teste têm mais de 1.000 positivos cada, mas a avaliação ainda terá ruído amostral; por isso as métricas saem com as contagens e com intervalo de confiança por bootstrap.
- **Amostragem:** a base usa **todas** as linhas. Se o treino precisar, só negativos do treino-ajuste podem ser subamostrados.

### Recursos medidos

Uma execução por etapa, em processo separado (`scripts/measure.py`).

| Etapa | Tempo | Pico de RSS | Disco |
|---|---:|---:|---:|
| Perfil em streaming (da validação) | 39,6 s | 175 MiB | 1 MB |
| `sort-file` | 24,9 s | 187 MiB | 476 MB + mapa de 79 MB |
| `build-features` | 61,1 s | 297 MiB | 687 MB |

O orçamento declarado era de 2 GiB por etapa de preparação, e ficou abaixo de 300 MiB. Os arquivos estão em `data/raw/ibm/` (454 MB) e `data/interim/ibm/` (1,2 GB), ambos no `.gitignore`. O download original continua intacto em `~/Downloads`, com o mesmo SHA-256 `b19d39f5…6c5b040`.

### Estimativa para o treino (NÃO medida)

- O treino-ajuste tem 1,93M × 27 features, cerca de 0,21 GB em float32.
- Carregando com pandas e categorias, o pico deve ficar em **cerca de 1,5–3 GB**.
- A grade de 6 configurações de HistGradientBoosting deve levar **dezenas de minutos** em 10 núcleos. A regressão logística, cerca de um minuto por valor de C.
- O orçamento de treino é de 6 GiB. Se for ultrapassado, a saída é subamostrar negativos no treino-ajuste e informar isso.
- Dependências novas para a próxima entrega: scikit-learn, pandas e pyarrow.

Detalhes em `docs/MODELING_BASE.md`.

## 3. Protocolo revisado (item 3 da tarefa) 📄

`docs/ML_PROTOCOL.md` §11 é uma **revisão exploratória**, e não pré-registrada: foi escrita depois de ver o perfil, os volumes e as taxas por dia, mas **antes de qualquer modelo ou escore**.

- **§10 superado:**
  - a `w100k` teve 7 positivos, como previsto;
  - a `w300k` não foi executada, porque cobriria só uma fração do 01/09 (cerca de 11 mil linhas por minuto no início);
  - o streaming eliminou a restrição de memória.
- **Partição:** divisão cronológica 60/20/20 por minutos completos (recomendação da IBM), aquecimento em 01/09 e cauda separada.
- **Features:** só eventos anteriores ao minuto. O mesmo minuto é processado em lote. Rótulos e derivados ficam fora. Não há estatísticas globais nem conversão de moeda. `timestamp`, `minute_index` e `source_line` são só identificadores.
- **Pré-processamento:** ajustado só no treino-ajuste.
- **Modelos, nesta ordem:**
  - (0) referência constante;
  - (1) **baseline:** regressão logística balanceada, com C ∈ {0,01; 0,1; 1};
  - (2) **convencional:** HistGradientBoosting, sem early stopping, grade de ≤ 6 configurações.
  - A escolha é sempre por PR-AUC na validação. **GNN só depois de (1) e (2).**
- **Métricas:** PR-AUC com intervalo de 95 % por bootstrap, precisão, recall, falsos positivos (também por mil transações) e matriz de confusão.
- **Limiar fixado agora:** os 0,5 % de transações com maior escore **na validação**, aplicado sem mudança ao teste. Como ponto secundário, o limiar que maximiza o F1 na validação.
- **Teste:** usado **uma única vez**, com tudo congelado.
- **Análises secundárias:** treino sem o aquecimento e ablação de `day_of_week`/`hour`.

## 4. Plano concreto da próxima entrega (treinamento) ⏳

1. Instalar e fixar scikit-learn, pandas e pyarrow. Converter `hi-small_features_v1.csv` para Parquet e registrar o SHA-256.
2. Carregar por partição, ajustar o pré-processamento no treino-ajuste e registrar a memória com `scripts/measure.py`.
3. Rodar a referência e a baseline logística (C na validação), e depois a grade de HistGradientBoosting na validação.
4. Congelar o modelo e o limiar (orçamento de 0,5 %) e rodar o teste uma vez. Relatório com contagens, intervalos de confiança, análises secundárias e um resumo descritivo da cauda, separado.
5. Parar para revisão antes de qualquer GNN.

## 5. Arquivos

Novos:
- `src/fni/modeling.py`, `src/fni/modeling_cli.py`
- `tests/test_modeling.py`
- `docs/MODELING_BASE.md`
- `outputs/ibm-hi-small/measurements_modeling.jsonl`
- `outputs/ibm-hi-small/{profile/, measurements_validation_20261130.jsonl, source_validation_20261130.json}` (importados)

Alterados:
- `src/fni/__main__.py` (`sort-file`, `build-features`), `src/fni/profile.py` (`adjacent_inversions`), `src/fni/ingest.py` e `src/fni/analysis.py` (texto sobre `--limit`)
- `tests/test_profile_window.py`
- `README.md`, `docs/{DATA_SOURCE, ML_PROTOCOL, DECISIONS, BENCHMARK, HI_SMALL_SETUP}.md`

Dados (ignorados pelo Git):
- `data/raw/ibm/HI-Small_Trans.csv`
- `data/interim/ibm/hi-small_sorted_trans.{csv, linemap.csv, sort.json}`
- `data/interim/ibm/hi-small_features_v1.{csv, manifest.json}`

Comandos reproduzíveis:

```bash
cd fraud-network-investigator && export PYTHONPATH=src
cp -p ~/Downloads/HI-Small_Trans.csv data/raw/ibm/      # e conferir o SHA-256
.venv/bin/python scripts/measure.py --label sort --log outputs/ibm-hi-small/measurements_modeling.jsonl -- \
  .venv/bin/python -m fni sort-file data/raw/ibm/HI-Small_Trans.csv --out-csv data/interim/ibm/hi-small_sorted_trans.csv
.venv/bin/python scripts/measure.py --label features --log outputs/ibm-hi-small/measurements_modeling.jsonl -- \
  .venv/bin/python -m fni build-features data/interim/ibm/hi-small_sorted_trans.csv \
  --profile outputs/ibm-hi-small/profile --out-csv data/interim/ibm/hi-small_features_v1.csv
.venv/bin/python -m pytest -q                                # 64 passed
```

## 6. Limitações e decisões para o revisor

- O §11 foi decidido depois de ver os dados (volumes e taxas por dia). Está registrado como exploratório.
- Três escolhas podem ser revistas antes do treino: 60/20/20, aquecimento de um dia e orçamento de 0,5 %. Mudá-las **depois** de ver escores não é permitido.
- A semântica das moedas continua sem resolução.
- O histórico cobre no máximo cerca de 10 dias, e "conta nova" é relativo ao arquivo.
- O teste cai em 08–10/09 e inclui um sábado, com taxa de positivos maior. Há diferença de distribuição em relação ao treino.
- Tudo é saída do simulador da IBM.

**O trabalho está parado antes do treinamento, para revisão.**
