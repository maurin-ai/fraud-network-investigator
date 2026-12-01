# Fraud Network Investigator: correções da base e baseline logística

Data: 2026-11-30 · Dados: **IBM AML-Data HI-Small** (sintéticos, simulador da IBM, CDLA-Sharing-1.0)
Protocolo: `docs/ML_PROTOCOL.md` §11 (revisão exploratória) e §11.13 (detalhes fixados antes do primeiro ajuste)

> **Apenas treino e validação foram usados.** A partição de teste não foi guardada, transformada
> nem pontuada: as linhas de teste e da cauda são descartadas dentro de cada bloco de leitura do CSV.
> Os números abaixo são de **validação**. A mesma validação serviu para escolher C, então eles **não**
> são uma estimativa final de desempenho. Os escores **não** são probabilidades calibradas.

---

## 1. Correções da base e testes

| # | Problema reproduzido pelo revisor | Correção | Teste de regressão |
|---|---|---|---|
| A | Autotransferência aumentava `out_cp`/`in_cp` | `_update` só conta uma contraparte nova quando `s != d`. As contagens da transferência (`out_tx`/`in_tx`) e do par continuam incluindo a autotransferência | `test_self_transfer_is_not_a_counterparty`: duas autotransferências de 1:A seguidas de 1:A→2:B. Verificado que o teste **falha** com a correção revertida |
| B | `features_command` não verificava o hash do CSV ordenado efetivamente lido | Um leitor com hash (`_HashingReader`) calcula o SHA-256 **dos bytes lidos** do CSV ordenado e do mapa de linhas. Os dois são comparados com o manifesto da ordenação, que agora registra hash, bytes e linhas do mapa. Se não baterem, nada é publicado | `test_features_manifest_records_hashes_actually_read`, `test_tampered_inputs_are_refused_and_nothing_published` (CSV e mapa adulterados) |
| C | `zip(mapr, reader)` truncava em silêncio | Um laço explícito recusa: arquivos de tamanhos diferentes, `sorted_line` diferente da linha real do CSV, linha de origem repetida, linha vazia e quebra de ordem cronológica. A tabela é escrita num temporário e só é renomeada após todas as verificações. `sort-file` e os manifestos também passaram a ser atômicos | `test_build_refuses_inconsistent_files` com 5 casos (mapa menor, mapa maior, desalinhado, fora de ordem, origem duplicada). Em todos, uma tabela antiga **sobrevive intacta** e nenhum temporário fica para trás |

Suíte completa: **78 testes passaram, 0 falharam.** São os 64 anteriores mais 9 de regressão da base e 5 da baseline:
- o carregador nunca guarda teste ou cauda e separa o aquecimento;
- o carregador recusa um hash errado;
- o pré-processamento lida com categoria desconhecida e com valores ausentes;
- a regra do limiar trata empates e o operador corretamente;
- o fluxo completo roda numa tabela pequena.

## 2. Tabela corrigida e contagens usadas

| Artefato | SHA-256 |
|---|---|
| Original `HI-Small_Trans.csv` | `b19d39f515523373f991b689c07e11e7b0b95c17a2c27a87d91584ae16c5b040` |
| Ordenado `hi-small_sorted_trans.csv` (regenerado, **idêntico** ao anterior) | `d3717620cce35edd233a8ba42f8e76036d8c870f57599772b7aad78d19324d83` |
| Mapa `hi-small_sorted_trans.linemap.csv` | `a02da4635a759037a307271bd990e493514303c26534cf67e543d2db66f0fd04` |
| **Tabela corrigida `hi-small_features_v1_1.csv`** (687.368.354 bytes) | **`d84d7fb3a1d33e1c6b8ffd538227e3195013ab994001053f1bd5f48d2dcf518a`** |
| Tabela antiga v1 (removida; manifesto guardado) | `410896b3…236640` |

- **Integridade:** tamanhos iguais, linhas alinhadas, ordem cronológica e linhas de origem únicas. Nenhuma linha de origem ficou fora do mapa.
- **Efeito da correção A:** mudou **86,4 %** das linhas, e apenas nas 4 colunas de contrapartes. Há 591 mil autotransferências.
- **Contagens por partição:** idênticas às da entrega anterior.

| Partição | Linhas | Rótulo 1 | Uso nesta entrega |
|---|---:|---:|---|
| aquecimento (01/09) | 1.114.921 | 322 | só histórico; fora do ajuste |
| treino-ajuste | 1.931.603 | 1.975 | ajuste de todo o pré-processamento e dos modelos |
| validação | 1.015.295 | 1.082 | escolha de C, limiar e resultados |
| teste | 1.015.418 | 1.143 | **descartado na leitura; sem escores** |
| cauda | 1.108 | 655 | descartada na leitura |

O carregador confirmou o SHA-256 da tabela sobre os bytes lidos e registrou o descarte de 1.015.418 linhas de teste e 1.108 da cauda.

## 3. Modelo e pré-processamento

- **Entradas:** exatamente as 27 colunas de `FEATURES`, que viram 64 colunas para o modelo.
- **Pré-processamento** (ajustado só no treino-ajuste):
  - moedas e formato: one-hot com `handle_unknown="ignore"`, em que uma categoria desconhecida vira um vetor de zeros;
  - contagens e "minutos desde": `log1p`, depois imputação pela mediana com indicador de ausência, depois padronização;
  - demais numéricas: imputação com indicador e padronização.
- **`LogisticRegression`:**
  - parâmetros: `class_weight="balanced"`, `solver="lbfgs"`, `max_iter=1000`, `tol=1e-4`;
  - penalidade L2: no sklearn 1.9, `l1_ratio=0.0` e o argumento `penalty` aparece como "deprecated";
  - seed `20261130`;
  - versões: sklearn 1.9.1, numpy 2.5.5, pandas 3.1.1, Python 3.14.0; BLAS OpenMP com 10 threads.

## 4. Resultados na validação

**Average Precision (escolha de C):**

| Modelo | AP na validação | Iterações | Convergiu | Tempo de ajuste |
|---|---:|---:|---|---:|
| Referência constante (taxa do treino-ajuste) | **0,00107** (= taxa de positivos da validação) | n/a | n/a | n/a |
| LR, C = 0,01 | 0,0980 | 75 | sim, sem avisos | 2,5 s |
| LR, C = 0,1 | 0,0985 | 84 | sim, sem avisos | 2,9 s |
| **LR, C = 1 (escolhido)** | **0,0992** | 82 | sim, sem avisos | 3,3 s |

- **Regra de escolha:** maior AP na validação; em caso de empate, o menor C.
- **IC 95 % do AP do escolhido**, por bootstrap estratificado (1.000 reamostragens, seed fixa): **[0,086; 0,114]**.
- As diferenças entre os três C (≤ 0,0012) ficam **bem dentro do intervalo**. A escolha seguiu a regra, mas os três valores de C são praticamente indistinguíveis.
- O AP fica cerca de 93 vezes acima da referência, mas ainda é baixo em termos absolutos.

**Ponto operacional (meta de 0,5 % de alertas, calibrada só com escores da validação):**

| Item | Valor |
|---|---|
| Regra | alerta se **escore ≥ t**; t é o k-ésimo maior escore da validação, com k = ⌈0,005·n⌉ = 5.077; todo empate em t gera alerta |
| Limiar t (escore `decision_function`, float32) | 4.209056854248047 (hex `0x1.0d61300000000p+2`) |
| Empates em t | **1** (só a própria linha do limiar); 0 alertas extras |
| Alertas | 5.077, **taxa obtida 0,50005 %** |
| TP / FP / TN / FN | **417 / 4.660 / 1.009.553 / 665** |
| Precisão / recall | **8,2 % / 38,5 %** |
| Falsos positivos por mil transações | 4,59 |

O limiar fica salvo como valor exato. Em dados futuros, ele é aplicado sem recalcular o quantil, comparando em float32. Os escores são log-odds de um modelo com classes balanceadas, **não probabilidades**.

**Ponto secundário (limiar que maximiza o F1 na validação):** t = 4,98; F1 = 0,161; precisão 12,9 %; recall 21,5 %; alertas 0,18 %; TP/FP/TN/FN = 233 / 1.577 / 1.012.636 / 849.

**Análises secundárias do protocolo** (mesmo C = 1, só AP na validação, **não** usadas para escolha):

| Variante | AP na validação |
|---|---:|
| Principal: treino-ajuste, sem 01/09 | 0,0992 |
| Ajuste com todo o treino, incluindo 01/09 (§11.4) | 0,0969 |
| Sem `hour` e `day_of_week` (§11.5) | 0,1003 |

As duas variações também ficam dentro do intervalo de confiança: nem o aquecimento nem as features de calendário mudam o resultado de forma detectável.

## 5. Tempo, memória e convergência

Uma execução, em processo separado (`scripts/measure.py`). Log em `outputs/ibm-hi-small/measurements_modeling.jsonl`.

| Etapa | Tempo | Pico de RSS |
|---|---:|---:|
| `sort-file` (rerun atômico) | 24,7 s | 187 MiB |
| `build-features` v1.1 (com verificações) | 62,0 s | 288 MiB |
| `train-baseline`, total | **155,6 s** | **4.280 MiB** (orçamento: 6 GiB) |
| ↳ leitura e filtragem da tabela | 2,9 s | |
| ↳ pré-processamento | 3,0 s | |
| ↳ referência, grade de 3 C, limiar e bootstrap (1.000) | 132,4 s (quase todo o tempo é do bootstrap) | |
| ↳ análises secundárias | 15,8 s | |

- **Convergência:** nenhum `ConvergenceWarning`. Os avisos foram capturados com `warnings.catch_warnings` e a execução rodou com `-W default`.
- **Orçamento:** não foi preciso subamostrar nem mudar nada para respeitar os 6 GiB.

## 6. Pipeline salvo e verificação

- `models/logreg_v1/pipeline.joblib` (pré-processamento + LR; SHA-256 `a00f35a3…ec17d1`). Está no `.gitignore`.
- `models/logreg_v1/validation_scores.csv` (source_line, escore; SHA-256 `222731ff…377a0`).
- `outputs/ibm-hi-small/baseline_logreg/results.json`: parâmetros, versões, grade, limiar e métricas.
- `outputs/ibm-hi-small/baseline_logreg/verification.json`: recarregar o pipeline reproduz os escores da validação (diferença máxima de 5e-9, só pela formatação do CSV) e os **5.077 alertas** com o limiar em float32.

## 7. Comandos reproduzíveis

```bash
cd fraud-network-investigator && export PYTHONPATH=src
.venv/bin/pip install -r requirements-ml.txt        # scikit-learn 1.9.1, scipy 1.18.1, pandas 3.1.1, joblib 1.6.0
L=outputs/ibm-hi-small/measurements_modeling.jsonl
.venv/bin/python scripts/measure.py --label sort --log $L -- .venv/bin/python -m fni sort-file \
  data/raw/ibm/HI-Small_Trans.csv --out-csv data/interim/ibm/hi-small_sorted_trans.csv
.venv/bin/python scripts/measure.py --label features --log $L -- .venv/bin/python -m fni build-features \
  data/interim/ibm/hi-small_sorted_trans.csv --profile outputs/ibm-hi-small/profile \
  --out-csv data/interim/ibm/hi-small_features_v1_1.csv
.venv/bin/python scripts/measure.py --label baseline --log $L -- .venv/bin/python -W default -m fni train-baseline \
  --table data/interim/ibm/hi-small_features_v1_1.csv --manifest data/interim/ibm/hi-small_features_v1_1.manifest.json \
  --out outputs/ibm-hi-small/baseline_logreg --model-dir models/logreg_v1 --n-boot 1000
.venv/bin/python -m pytest -q                              # 78 passed
```

Observação: para instalar as dependências, precisei rodar o `pip` **fora do sandbox** do Claude Code. Lá dentro, o macOS bloqueia a verificação de certificados TLS. A verificação de certificados continuou ativa.

## 8. Documentação atualizada

- `ML_PROTOCOL.md`:
  - o status inicial agora diz o que está implementado;
  - a política de duplicatas aparece como aprovada (manter e sinalizar);
  - o §6 aponta para o teste que garante "rótulos fora das features";
  - o §5 descreve o tratamento real de categorias desconhecidas;
  - o §10.2 aparece como superado;
  - o §11.13 registra os detalhes da baseline, incluindo os escores em float32.
- `DECISIONS.md` D38–D41, `MODELING_BASE.md`, `README.md` (comando `train-baseline`), `requirements-ml.txt`, `pyproject.toml` (extra `ml`).

## 9. Limitações e próximos passos

- **Os resultados são de validação**, que também escolheu C e o limiar, e por isso são otimistas. O teste continua intocado.
- AP de cerca de 0,10 e precisão de 8 % no orçamento de 0,5 %: são cerca de 11 falsos positivos por acerto. É um piso de comparação, não um detector útil.
- Os escores de uma regressão balanceada não são probabilidades.
- O ajuste da escolha de C não é informativo, porque as diferenças ficam dentro do ruído.
- A semântica de `Amount Received` continua pendente. O histórico cobre só cerca de 10 dias, e tudo é saída do simulador da IBM.

**Próximo passo, que só começa após revisão:** grade de HistGradientBoosting na mesma base, com as mesmas regras (validação apenas). Depois, congelar os candidatos (LR C = 1 e o melhor HGB, com seus limiares) e fazer a **única** avaliação no teste.

**Parado após a baseline logística, para revisão.**
