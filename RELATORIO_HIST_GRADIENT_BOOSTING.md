# Fraud Network Investigator: comparação com HistGradientBoosting

Data: 2026-11-30 · Dados: **IBM AML-Data HI-Small** (sintéticos, simulador da IBM, CDLA-Sharing-1.0)
Protocolo: `docs/ML_PROTOCOL.md` §11, com §11.13 (logística) e §11.14 (HGB, congelado antes do primeiro ajuste)

> **Somente treino e validação.** As linhas de teste e da cauda são descartadas dentro de cada bloco
> de leitura: não foram guardadas, transformadas nem pontuadas. **Todos os números abaixo são de
> validação**, e essa mesma validação escolheu os hiperparâmetros e os limiares. Por isso são
> otimistas e **não** substituem a avaliação final. Os escores são `decision_function` de modelos
> com classes balanceadas: **não são probabilidades calibradas**.

---

## 1. Configuração fixada antes dos ajustes

- **Arquivo:** `outputs/ibm-hi-small/hgb/config.json` (SHA-256 `53263818…e2f98`). O hash foi conferido antes da execução.
- **Momento:** escrito antes de qualquer ajuste de HGB e registrado no protocolo (§11.14) e na decisão D42.
- **Dados:** a mesma tabela `hi-small_features_v1_1.csv`, cujo SHA-256 `d84d7fb3…dcf518a` foi conferido sobre os bytes lidos em cada processo. As mesmas 27 `FEATURES`. O mesmo treino-ajuste (1.931.603 linhas, 1.975 positivas, sem 01/09) e a mesma validação (1.015.295 linhas, 1.082 positivas). Em cada processo foram descartadas 1.015.418 linhas de teste e 1.108 da cauda.
- **Grade:** learning_rate ∈ {0,05; 0,1} × max_iter ∈ {200, 400, 800}, executada **em sequência**, uma configuração por processo medido.
- **Fixo antes dos ajustes:**
  - `class_weight="balanced"`, também anotado no protocolo;
  - `early_stopping=False`, `random_state=20261130`, `loss="log_loss"`;
  - os demais parâmetros, explícitos e iguais aos padrões do sklearn 1.9.1: `max_leaf_nodes=31`, `max_depth=None`, `min_samples_leaf=20`, `l2_regularization=0`, `max_features=1.0`, `max_bins=255`, sem restrições;
  - parâmetros inativos sem early stopping, listados mesmo assim: `scoring`, `validation_fraction`, `n_iter_no_change`, `tol`.
- **Categorias nativas:** `OrdinalEncoder` ajustado **só no treino-ajuste** para moedas e formato, passado ao HGB por `categorical_features=[0,1,2]`.
  - Uma categoria desconhecida vira NaN, e o HGB a trata como valor ausente.
  - No HI-Small, a validação não tem nenhuma categoria desconhecida.
  - As colunas numéricas passam sem escala nem imputação.
  - O pré-processamento linear da logística **não** foi reutilizado.
- **Regras definidas antes dos ajustes:**
  - escolha pela maior AP na validação;
  - em empate exato, o menor `max_iter` e depois o menor `learning_rate`;
  - ponto operacional igual ao da logística.

## 2. As seis configurações (validação)

Medição por processo (`scripts/measure.py`): tempo total do processo e pico de RSS, incluindo leitura da tabela e pontuação.

| Configuração | Iterações | AP validação | Ajuste | Processo (total) | Pico RSS | Saída |
|---|---:|---:|---:|---:|---:|---|
| lr 0,05 · 200 | 200 | 0,4587 | 11,5 s | 17,4 s | 3.368 MiB | 0 |
| lr 0,05 · 400 | 400 | 0,4423 | 22,5 s | 29,7 s | 3.785 MiB | 0 |
| lr 0,05 · 800 | 800 | 0,4604 | 40,5 s | 50,5 s | 3.348 MiB | 0 |
| lr 0,1 · 200 | 200 | 0,4295 | 11,3 s | 17,4 s | 3.624 MiB | 0 |
| lr 0,1 · 400 | 400 | 0,4568 | 25,6 s | 33,0 s | 3.479 MiB | 0 |
| **lr 0,1 · 800 (escolhida)** | 800 | **0,4706** | 53,5 s | 64,2 s | 3.403 MiB | 0 |

- **Avisos e falhas:** nenhuma falha e nenhum traceback. Cada processo registrou um único aviso: `UserWarning: Could not find the number of physical cores` (joblib/loky). O sandbox do Claude Code bloqueia a consulta ao sistema que dá a contagem de núcleos físicos, e o joblib então usa os núcleos lógicos. É um aviso do ambiente, não do modelo. Não houve aviso de convergência, e o early stopping estava desligado, então todas as configurações rodaram as iterações completas.
- **Progresso:** cada início e fim de ajuste foi registrado com horário UTC e flush, em `outputs/ibm-hi-small/hgb/run.log`. A grade rodou das 17:11:02 às 17:14:35 UTC.
- **Orçamento:** o maior pico foi de 3.785 MiB, abaixo de 6 GiB. Não houve mudança de plano.

## 3. Comparação na validação: referência × logística × HGB

| Modelo | AP na validação | IC 95 % (bootstrap estratificado, 1.000) |
|---|---:|---|
| Referência constante | 0,00107 | n/a (igual à taxa de positivos) |
| Regressão logística L2 balanceada, C = 1 (entrega anterior) | 0,0992 | [0,086; 0,114] |
| **HGB lr 0,1 · 800** | **0,4706** | [0,439; 0,501] |

**Diferença HGB − logística: bootstrap pareado.** Os dois modelos foram reamostrados sobre as mesmas linhas, com a mesma seed, 1.000 vezes e estratificado. A conclusão vem desse cálculo, **não** da sobreposição dos intervalos individuais.
- Diferença de AP: **+0,371**, com IC 95 % **[+0,343; +0,399]**.
- A diferença foi positiva em **100 %** das reamostragens.

**Mesma política de alertas:** alerta se escore ≥ t, com t calibrado para 0,5 % **só com escores da validação**, e todos os empates em t alertados.

| | Logística C = 1 | **HGB lr 0,1 · 800** |
|---|---:|---:|
| Limiar t (exato) | 4,209056854248047 (float32, hex `0x1.0d61300000000p+2`) | **−3,097334038286715** (float64, hex `-0x1.8c7571179d51ap+1`) |
| Empates em t / alertas extras | 1 / 0 | **1 / 0** |
| Alertas (taxa efetiva) | 5.077 (0,50005 %) | **5.077 (0,50005 %)** |
| TP / FP / TN / FN | 417 / 4.660 / 1.009.553 / 665 | **689 / 4.388 / 1.009.825 / 393** |
| Precisão | 8,2 % | **13,6 %** |
| Recall | 38,5 % | **63,7 %** |
| Falsos positivos por mil transações | 4,59 | 4,32 |

Os números da logística foram lidos do `results.json` salvo. O pipeline salvo dela, recarregado, reproduziu os mesmos 5.077 alertas.

**Ponto secundário do HGB**, com o limiar que maximiza o F1 na validação, apenas para informação: t = 1,7056, F1 = 0,505, precisão 59,9 %, recall 43,7 %, alertas 0,078 %, TP/FP/TN/FN = 473 / 317 / 1.013.896 / 609.

## 4. Artefatos e verificação

A baseline foi preservada: o pipeline e os escores da logística mantêm os SHA-256 `a00f35a3…ec17d1` e `222731ff…377a0`.

| Artefato | Local |
|---|---|
| Configuração congelada | `outputs/ibm-hi-small/hgb/config.json`, com `.sha256` |
| Métricas por configuração | `models/hgb_v1/<config>/metrics.json` (parâmetros completos, categorias do treino, avisos, tempos) |
| Pipelines das 6 configurações | `models/hgb_v1/<config>/pipeline.joblib`; o escolhido tem SHA-256 `095df2b1…16b6` |
| Escores de validação **sem perda** | `models/hgb_v1/<config>/validation_scores.npy` (float64 binário; o escolhido tem SHA-256 `5a8ce9dd…b1ef`) e `validation_source_line.npy` |
| Seleção, limiar, comparação e verificação | `outputs/ibm-hi-small/hgb/results.json` |
| Log de progresso | `outputs/ibm-hi-small/hgb/run.log` |
| Medições | `outputs/ibm-hi-small/measurements_modeling.jsonl` (rótulos `hgb-fit …`, `hgb-select`) |

`models/` e `data/` estão no `.gitignore`.

**Verificação do recarregamento** (em `results.json` → `verification`): o pipeline escolhido, recarregado, gera escores **idênticos bit a bit** aos salvos (diferença máxima 0,0), na mesma ordem de linhas, e reproduz os **5.077 alertas**.

**Recursos da seleção:** 391 s com pico de 2.782 MiB. Quase todo esse tempo vai para as 3.000 avaliações de AP do bootstrap: 1.000 do intervalo do HGB e 2 × 1.000 do bootstrap pareado.

## 5. Testes do novo fluxo

`tests/test_hgb.py` tem 5 testes novos. A suíte completa: **83 passaram, 0 falharam.**
- `test_config_must_be_frozen`: uma configuração sem a marca de "congelada antes dos ajustes" é recusada.
- `test_grid_is_not_extended`: uma combinação fora da grade é recusada; também confere `class_weight`, `early_stopping`, seed e índices categóricos.
- `test_tie_break_rule`: o empate em AP é resolvido pelo menor `max_iter` e depois pelo menor `learning_rate`.
- `test_fit_one_uses_train_vocabulary_and_exact_scores`: uma categoria só da validação ("Bitcoin") não entra no vocabulário e não quebra o ajuste; os escores saem em float64; teste e cauda são descartados.
- `test_select_end_to_end_reproduces_scores_and_alerts`: a seleção completa numa tabela pequena reproduz os escores bit a bit e os alertas, inclusive os da logística, e usa o bootstrap pareado.

## 6. Comandos reproduzíveis

```bash
cd fraud-network-investigator && export PYTHONPATH=src
shasum -a 256 -c outputs/ibm-hi-small/hgb/config.json.sha256      # configuração congelada
.venv/bin/python -u scripts/run_hgb_grid.py > outputs/ibm-hi-small/hgb/run.log 2>&1
# equivale a 6 × (measure.py -- python -m fni hgb-fit --config … --learning-rate LR --max-iter N --out models/hgb_v1)
# seguido de measure.py -- python -m fni hgb-select --config … --grid-dir models/hgb_v1 \
#   --logreg-dir outputs/ibm-hi-small/baseline_logreg --logreg-model models/logreg_v1/pipeline.joblib \
#   --out-json outputs/ibm-hi-small/hgb/results.json --measurements outputs/ibm-hi-small/measurements_modeling.jsonl
.venv/bin/python -m pytest -q                                       # 83 passed
```

## 7. Limitações

- **O otimismo da seleção** vale para os dois modelos: hiperparâmetros e limiares foram escolhidos nesta validação. O bootstrap pareado mede a incerteza amostral da diferença nesta validação. Ele **não** corrige o viés de seleção nem a mudança de distribuição para o teste (que cai em 08–10/09 e inclui um sábado).
- **A grade não é monótona.** Com lr 0,05, a AP foi 0,459 com 200 iterações, 0,442 com 400 e 0,460 com 800. As diferenças entre as melhores configurações (cerca de 0,01) são pequenas perto da largura do intervalo individual (cerca de 0,06). A escolha seguiu a regra, mas a superioridade da configuração escolhida sobre as vizinhas **não** está estabelecida.
- **A escolhida está na borda da grade** (maior `max_iter` e maior `learning_rate`). Pode haver ganho com mais iterações, mas a grade **não** foi ampliada. Qualquer ampliação tem de ser uma revisão documentada antes do teste.
- **Precisão no orçamento de 0,5 %:** com 13,6 %, ainda há cerca de 6 falsos positivos por acerto.
- **Escores:** em float64 para o HGB e float32 para a logística, e em nenhum dos casos são probabilidades.
- **Dados:** a semântica de `Amount Received` continua pendente, o histórico cobre só cerca de 10 dias e tudo é saída do simulador da IBM.

## 8. Recomendação do candidato final

- **Candidato principal: HGB lr 0,1 · 800,** congelado como está: pipeline `095df2b1…16b6`, limiar `-0x1.8c7571179d51ap+1` e regra `≥`.
- **Candidato de comparação: regressão logística C = 1,** congelada como está: pipeline `a00f35a3…ec17d1` e limiar `0x1.0d61300000000p+2` em float32.

Na validação, o HGB supera a logística com folga. O bootstrap pareado deu diferença de AP de +0,371, com IC 95 % de +0,343 a +0,399. Com o mesmo orçamento de alertas, o HGB tem recall de 63,7 % contra 38,5 % e precisão de 13,6 % contra 8,2 %.

Sugestão para a avaliação final:
- pontuar o teste **uma única vez** com os dois candidatos congelados, sem recalcular o quantil;
- relatar AP, os pontos operacionais e a diferença pareada no teste;
- a cauda fica de fora e, se for o caso, recebe um resumo descritivo separado.

**Parado antes da avaliação final, para revisão.** O teste continua sem transformação e sem escores.
