# Fraud Network Investigator: avaliação final (partição de teste)

Data: 2026-11-30 · Dados: **IBM AML-Data HI-Small** (sintéticos, simulador da IBM, CDLA-Sharing-1.0)
Protocolo: `docs/ML_PROTOCOL.md` §11 (revisão exploratória), com §11.13–§11.15

> O teste foi pontuado **uma única vez**, com os candidatos e limiares congelados na validação.
> Não houve retreino, alteração de features, subamostragem nem recálculo de quantil. A cauda (11–18/09)
> ficou fora. Os escores são `decision_function` de modelos com classes balanceadas: **não são probabilidades**.
> Este resultado **não** deve ser usado para escolher modelos, features ou limiares.

---

## 1. Conferência e congelamento (`fni final-freeze`, antes da pontuação do teste)

> **Errata (2026-11-30):** o `final-freeze` percorre o CSV inteiro para calcular o SHA-256. Nesse percurso, as linhas de teste são lidas pelo parser e descartadas em seguida, e só as de validação são retidas. Nenhuma linha de teste foi guardada, transformada, pontuada ou usada para qualquer ajuste ou escolha nesta etapa. As formulações anteriores, que diziam que o teste não era lido, estavam imprecisas.

- **Manifesto:** `outputs/ibm-hi-small/final_eval/freeze_manifest.json`, SHA-256 `ced5d90b…be7cea9`.
- **Conteúdo do manifesto:**
  - hashes da tabela, do manifesto da tabela, dos dois pipelines, dos `results.json`, da verificação da logística, da configuração e das métricas do HGB, e dos escores e linhas de validação;
  - as 27 features em ordem e os tipos de entrada (`INPUT_DTYPES`: numéricas em float32, categóricas como string);
  - os parâmetros completos dos dois modelos e o vocabulário categórico do HGB;
  - as versões: Python 3.14.0, sklearn 1.9.1, numpy 2.5.5, pandas 3.1.1;
  - os quatro limiares.
- **Verificações: 28, todas aprovadas.** Qualquer falha teria interrompido o processo e gravado `freeze_failed.json`. Elas cobrem:
  - o mesmo SHA-256 da tabela em todos os registros e nos bytes lidos;
  - a configuração do HGB com hash igual ao registrado;
  - o pipeline e os escores da logística com hashes iguais aos da verificação anterior;
  - C = 1, HGB lr 0,1 · 800 com `n_iter_` = 800, ambos com `class_weight="balanced"` e o HGB sem early stopping;
  - limiares iguais aos hex fixados;
  - `feature_names_in_` igual a `FEATURES` nos dois pipelines;
  - tipos dos escores: float32 na logística, float64 no HGB.
- **Reprodução da validação** (só as linhas de validação foram retidas):
  - ordem das linhas idêntica;
  - escores do HGB **idênticos bit a bit**; os da logística com diferença máxima de 5e-9, que é o arredondamento do CSV `%.10g`;
  - os mesmos TP/FP nos quatro limiares (logística 417/4.660 e 233/1.577; HGB 689/4.388 e 473/317).
- **Recursos:** 9,0 s, pico de 1.780 MiB.

| Candidato | Limiar primário (orçamento de 0,5 % na validação) | Limiar secundário (F1 máximo na validação) | Comparação |
|---|---|---|---|
| Referência constante | escore constante 0,0010225 (taxa do treino-ajuste) | n/a | só para AP |
| Logística C = 1 | `0x1.0d61300000000p+2` = 4,2090568542 | `0x1.3ec7e80000000p+2` = 4,9809513092 | `>=` em **float32** |
| HGB lr 0,1 · 800 | `-0x1.8c7571179d51ap+1` = −3,0973340383 | `0x1.b4a532a6da40cp+0` = 1,7056457193 | `>=` em **float64** |

## 2. Pontuação do teste (`fni final-score`, uma vez)

| Etapa | Horário (UTC) |
|---|---|
| Início: marcador exclusivo `TEST_SCORING.marker.json` criado | 19:00:11 |
| Leitura | 19:00:11 → 19:00:14 |
| Pontuação | 19:00:14 → 19:00:19 |
| Bootstrap | 19:00:19 → 19:04:32 |
| Estado final do marcador | `completed` |

- **Antes da leitura:** todos os artefatos foram re-hasheados contra o manifesto.
- **Linhas lidas:** 1.015.418 de teste (1.143 positivas, 1.014.275 negativas). Foram descartadas na leitura 3.046.524 de treino, 1.015.295 de validação e **1.108 da cauda**.
- **Hash:** o SHA-256 dos bytes lidos (`d84d7fb3…dcf518a`) foi conferido **antes** da pontuação.
- **Modelos:** só `decision_function`, sem nenhum `fit`. Um teste controlado garante isso, e os hashes dos pipelines continuam iguais.
- **Recursos:** **261,8 s, pico de 1.880 MiB** (orçamento de 6 GiB). Leitura 2,3 s; pontuação dos dois modelos 5,3 s; o restante é o bootstrap.
- **Repetição:** uma nova execução é recusada (`RepeatError`) enquanto o marcador existir, inclusive se ele registrar uma execução parcial.

**Arrays salvos** em `outputs/ibm-hi-small/final_eval/test_scores/`: `.npy` binários exatos, com o SHA-256 de cada um registrado em `test_results.json`.

| Arquivo | Tipo | SHA-256 (início) |
|---|---|---|
| source_line | int64 | `f686af4a557dd560` |
| label | int8 | `967cb3a6430561d7` |
| score_logreg | float32 | `666b796338ac7934` |
| score_hgb | float64 | `308edb904f826bf0` |
| decision_logreg_primary / _f1_secondary | bool | `ac20c070…` / `581d5d2d…` |
| decision_hgb_primary / _f1_secondary | bool | `c107311b…` / `6a361ea1…` |

## 3. Resultados no teste

**Average Precision** (bootstrap estratificado de 1.000 reamostragens, seed 20261130, pareado entre os modelos):

| Modelo | AP no teste | IC 95 % aproximado |
|---|---:|---|
| Referência constante | 0,00113 (= taxa de positivos do teste) | n/a |
| Logística C = 1 | 0,0734 | [0,063; 0,086] |
| **HGB lr 0,1 · 800** | **0,4219** | [0,393; 0,453] |
| **Diferença HGB − logística (pareada)** | **+0,349** | **[+0,321; +0,376]**; positiva em 100 % das reamostragens |

**Pontos operacionais congelados** (sem recálculo; a taxa de alertas é a que resultou):

| | Log. primário | **HGB primário** | Log. F1 (secundário) | HGB F1 (secundário) |
|---|---:|---:|---:|---:|
| TP / FP | 582 / 9.960 | **666 / 5.791** | 310 / 3.653 | 447 / 297 |
| TN / FN | 1.004.315 / 561 | **1.008.484 / 477** | 1.010.622 / 833 | 1.013.978 / 696 |
| Precisão | 5,5 % | **10,3 %** | 7,8 % | 60,1 % |
| Recall | 50,9 % | **58,3 %** | 27,1 % | 39,1 % |
| Alertas | 10.542 | **6.457** | 3.963 | 744 |
| Taxa efetiva de alertas | **1,038 %** | **0,636 %** | 0,390 % | 0,073 % |
| Falsos positivos por mil | 9,81 | **5,70** | 3,60 | 0,29 |
| Linhas exatamente no limiar | 0 | 0 | 0 | 0 |

## 4. Validação × teste

Esta comparação é só descritiva. Nenhum modelo ou limiar foi escolhido a partir dela.

| | Validação | Teste |
|---|---:|---:|
| Taxa de positivos | 1,066 ‰ | 1,126 ‰ |
| AP da referência | 0,00107 | 0,00113 |
| AP logística | 0,0992 | 0,0734 |
| AP HGB | 0,4706 | 0,4219 |
| Diferença pareada de AP (HGB − log.) | +0,371 [0,343; 0,399] | +0,349 [0,321; 0,376] |
| Log. primário: taxa de alertas / precisão / recall | 0,500 % / 8,2 % / 38,5 % | **1,038 %** / 5,5 % / 50,9 % |
| HGB primário: taxa de alertas / precisão / recall | 0,500 % / 13,6 % / 63,7 % | **0,636 %** / 10,3 % / 58,3 % |
| HGB F1: precisão / recall / alertas | 59,9 % / 43,7 % / 0,078 % | 60,1 % / 39,1 % / 0,073 % |

O que dá para ler aqui:
- **As APs caíram** da validação para o teste: −0,049 no HGB e −0,026 na logística. Isso é coerente com o otimismo da seleção feita na validação e com a mudança de período. O teste vai de 08/09 16:10 a 10/09 e inclui um sábado de baixo volume.
- **Os limiares congelados não mantiveram a taxa de 0,5 %.** A logística alertou 2,1 vezes mais do que o alvo e o HGB 1,3 vez mais. A distribuição dos escores mudou entre os períodos. Um orçamento definido como quantil numa janela não se transfere automaticamente para outra, e em operação isso exigiria monitoramento ou recalibração periódica, sempre fora deste teste. Parte da mudança de precisão e recall vem desse aumento de alertas, e não só da capacidade de ordenação.
- **A ordenação, medida pela AP (que não depende de limiar), favorece o HGB com folga nos dois períodos.** No teste, a diferença pareada fica entre +0,321 e +0,376.

## 5. Sobre os intervalos

- **Método:** 1.000 reamostragens estratificadas (positivos e negativos reamostrados separadamente), seed 20261130, percentis de 2,5 % e 97,5 %. A diferença é **pareada**: os dois modelos são avaliados sobre as mesmas linhas em cada reamostragem.
- **Por que são aproximados:**
  - **As transações não são independentes.** A lavagem no simulador aparece em padrões com várias transações (fan-in, fan-out, ciclos e cadeias) que compartilham contas. As features históricas também ligam transações da mesma conta. Reamostrar linhas como se fossem independentes ignora esses grupos e tende a **subestimar** a variância. Os intervalos verdadeiros provavelmente são mais largos.
  - **Há dependência temporal.** O teste é uma única janela contínua de cerca de 2,3 dias. O bootstrap não captura a variação entre períodos, que é justamente o que a mudança na taxa de alertas mostra.
  - **A estratificação fixa o número de positivos** (1.143), então a variabilidade da prevalência fica de fora.
  - **A seleção não é corrigida.** Os modelos e os limiares foram escolhidos na validação, e o bootstrap mede só o ruído amostral no teste.
  - **Há um único mundo simulado.** Os intervalos não dizem nada sobre dados reais nem sobre outros conjuntos da IBM.
- **Alternativas para o futuro:** bootstrap por blocos de tempo ou por grupos de contas, e avaliação em mais de uma janela ou em outros conjuntos (por exemplo LI-Small).

## 6. Conclusão

- Com os candidatos congelados, o **HGB lr 0,1 · 800 ordena as transações muito melhor** que a regressão logística, também no teste: AP de 0,42 contra 0,07, com diferença pareada positiva em todas as reamostragens.
- Em termos absolutos, o detector ainda é fraco para uso operacional.
- No ponto primário, cerca de 9 alertas em cada 10 são falsos (precisão de 10 %, recall de 58 %, com 0,64 % das transações alertadas).
- No ponto secundário, a precisão sobe para 60 %, mas o recall cai para 39 % e menos de 0,1 % das transações gera alerta.

## 7. Testes, comandos e arquivos

- **Testes:** **92 passaram**. São os 83 anteriores mais 9 de `tests/test_final_eval.py`, que cobrem:
  - aplicação exata do limiar no tipo congelado (o valor igual ao limiar alerta, o valor imediatamente menor não; tipo errado e limiar não representável são recusados);
  - preservação de `source_line` e dos rótulos;
  - ausência de fit e refit (`fit` substituído por erro, e os hashes dos pipelines continuam iguais);
  - recusa da segunda avaliação;
  - registro de uma execução parcial, que fica com o marcador `FAILED during bootstrap` e cuja reexecução é recusada;
  - artefato alterado após o congelamento, que bloqueia a pontuação sem ler o teste;
  - quatro incompatibilidades que bloqueiam o congelamento: limiar, configuração, escores salvos e hash da tabela.

```bash
cd fraud-network-investigator && export PYTHONPATH=src
.venv/bin/python -m pytest -q                                   # 92 passed
.venv/bin/python scripts/measure.py --label "final-freeze" --log outputs/ibm-hi-small/measurements_modeling.jsonl -- \
  .venv/bin/python -W default -m fni final-freeze               # 28 verificações; percorre o CSV inteiro para o hash e retém só a validação
.venv/bin/python scripts/measure.py --label "final-score (TEST, once)" --log outputs/ibm-hi-small/measurements_modeling.jsonl -- \
  .venv/bin/python -u -W default -m fni final-score             # uma vez; a segunda é recusada
```

- **Arquivos novos:**
  - `src/fni/final_eval.py`, `tests/test_final_eval.py`;
  - em `outputs/ibm-hi-small/final_eval/`: `freeze_manifest.json` com `.sha256`, `TEST_SCORING.marker.json`, `test_results.json` (SHA-256 `74dfab68…0880f`), `test_scores/*.npy`, `score_run.log`.
- **Arquivos alterados:**
  - `src/fni/baseline.py`: leitor de partições generalizado (`read_partitions`), mesmo comportamento;
  - `src/fni/__main__.py`: comandos `final-freeze` e `final-score`;
  - `docs/ML_PROTOCOL.md` §11.15, `docs/DECISIONS.md` D43, `docs/MODELING_BASE.md`, `README.md`.
- **Preservados:** a baseline e os modelos do HGB, com hashes conferidos no congelamento e de novo antes da pontuação.

## 8. Limitações remanescentes

- O protocolo §11 é exploratório (decidido depois de ver o perfil). O teste é um único período de cerca de 2,3 dias.
- A semântica de `Amount Received` continua pendente. O histórico cobre só cerca de 10 dias, e "conta nova" é relativo ao arquivo.
- A cauda não foi avaliada.
- Os escores não são probabilidades. Os limiares por quantil não se mantiveram de um período para o outro.
- Tudo é saída do simulador da IBM, sem validação em dados reais.

**Entrega encerrada.** Não iniciei novas experiências nem GNN. Qualquer passo seguinte, como features de grafo, GNN, recalibração ou outros conjuntos, deve começar como uma nova revisão do protocolo, sem reutilizar o teste para escolhas.
