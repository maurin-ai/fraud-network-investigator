# Fraud Network Investigator: guia do projeto

Este guia serve para estudar e para preparar entrevistas. Ele explica o caminho que uma transação percorre
até virar alerta e por que cada decisão foi tomada. No final há três exercícios curtos, que usam o código
do próprio projeto.

Todos os números vêm dos artefatos salvos. As fontes são `RELATORIO_AVALIACAO_FINAL.md`, `outputs/ibm-hi-small/`
e `docs/ML_PROTOCOL.md` §11. Os dados são **sintéticos**: IBM AML-Data HI-Small, gerados por um simulador.

---

## 1. O caminho de uma transação até o alerta

Usaremos como exemplo a transação da linha **1928514** do `HI-Small_Trans.csv`, que você pode abrir no explorador.

| Etapa | O que acontece | Onde está no código |
|---|---|---|
| 1. Leitura | O cabeçalho do IBM repete `Account`, então as colunas são mapeadas **por posição**, não por nome. Uma conta é identificada por `banco:conta`: o mesmo número em dois bancos são duas contas. | `src/fni/schema.py`, `src/fni/ingest.py` |
| 2. Rastreabilidade | O número da linha física no arquivo original vira o `source_line`. É a "chave" que acompanha a transação até o explorador. | `modeling.py` (line map) |
| 3. Ordenação | O arquivo original **não está em ordem de tempo**: há 2,42 milhões de inversões entre linhas vizinhas. O `sort-file` faz uma ordenação externa (em disco, em pedaços) por timestamp e grava um *line map* `sorted_line → source_line`. | `fni sort-file` |
| 4. Features | O `build-features` percorre o arquivo ordenado **minuto a minuto** e calcula 27 features para cada transação: atributos da própria transação e atributos históricos das contas e do par, calculados apenas com minutos anteriores (seção 2). | `fni build-features`, `modeling.FEATURES` |
| 5. Partição | Os minutos inteiros são divididos em ordem cronológica: treino 60 %, validação 20 %, teste 20 %. O dia 1/9 é *burn-in* (só histórico), e a cauda depois de 10/9 é excluída. A transação 1928514 (09/09 06:01) caiu no **teste**. | `build_features(bounds=...)` |
| 6. Score | Cada modelo é um pipeline (pré-processamento + classificador) que devolve um score `decision_function`: HGB 13,97 e logística 6,29 para essa transação. | `baseline.py`, `hgb.py` |
| 7. Decisão | Cada score é comparado com um limiar **congelado na validação**, guardado em hexadecimal para não haver arredondamento: alerta se `score >= limiar`. Há duas regras por modelo: a primária (orçamento de 0,5 %) e a secundária (máximo F1). | `final_eval.apply_threshold` |
| 8. Avaliação | O teste foi pontuado **uma única vez**. Um marcador na pasta de saída impede uma segunda execução **nessa pasta**; ele não impede uma repetição deliberada em outra pasta, então manter o teste único é um compromisso do protocolo. Um manifesto com SHA-256 amarra tabela, modelos e limiares. | `fni final-freeze`, `fni final-score` |
| 9. Investigação | O índice SQLite junta transação, scores, decisões e features pelo `source_line`. No explorador, a transação aparece em *Alerts* e, em *Case details*, com o contexto anterior. | `src/fni/explorer/` |

---

## 2. Como as features evitam usar o futuro

O risco aqui é o **vazamento temporal**: usar, para pontuar uma transação, alguma informação que só existiria
depois dela. O modelo ficaria ótimo no papel e inútil na prática.

As regras do projeto:

1. **Lotes por minuto.** O timestamp tem resolução de minuto, então não dá para saber a ordem das transações
   dentro do mesmo minuto. Por isso todas as transações do minuto *m* recebem features calculadas com o estado
   acumulado **até o minuto m − 1**. Só depois o estado é atualizado com o minuto *m*. Uma transação nunca "vê"
   outra do mesmo minuto.
2. **Rótulo isolado.** A coluna `Is Laundering` vai só para `target_is_laundering` e nunca entra no cálculo das
   features. O manifesto registra essa regra.
3. **Split por tempo, não aleatório.** Com um split aleatório, o treino teria transações de depois do teste.
   No split cronológico, validação e teste estão sempre no futuro em relação ao treino.
4. **Burn-in.** Em 1/9 as contas ainda não têm histórico, e os contadores começam em zero para todo mundo.
   Esse dia alimenta o histórico, mas não é usado no ajuste.

As 27 features formam três grupos:

* **Da própria transação** (conhecidas na hora): log do valor pago e recebido, moedas, formato, se é
  cross-currency, se é self-transfer, se é no mesmo banco, hora e dia da semana.
* **Histórico da conta pagadora (`src_*`) e da recebedora (`dst_*`)**: número de envios e recebimentos
  anteriores, número de contrapartes distintas, minutos desde o último envio ou recebimento, minutos desde a
  primeira aparição, quantas moedas de pagamento já usou e se a conta é nova.
* **Histórico do par**: quantas vezes A já pagou B (`pair_prev_tx`) e quantas vezes B já pagou A
  (`reverse_pair_prev_tx`).

O exercício 1 verifica isso na prática.

---

## 3. Por que comparar logística e HistGradientBoosting

* A **referência constante** dá o mesmo score para todas as transações. A AP dela é igual à taxa de positivos:
  0,001. Esse é o "chão": qualquer modelo útil precisa ficar acima.
* A **regressão logística** (L2, `class_weight=balanced`) é o baseline clássico. Ela é linear nas features
  transformadas (`log1p`, imputação com indicador de ausência, padronização). Se um modelo simples já resolve,
  não há motivo para complicar.
* O **HistGradientBoosting** é um conjunto de árvores. Ele captura relações **não lineares** e **interações**,
  por exemplo "conta nova **e** formato X **e** muitas contrapartes", sem que isso precise ser criado à mão.
  Também lida nativamente com valores ausentes e categorias.

Resultado: na validação, a AP foi de 0,099 (logística) para 0,471 (HGB). No teste, de 0,073 para 0,422, com
diferença pareada de +0,349 e intervalo aproximado de 95 % entre 0,321 e 0,376.

A conclusão honesta é que, **neste simulador e com estas features**, a não linearidade importa muito. Isso não
prova que o HGB seria melhor em dados reais.

A comparação foi justa porque ambos usaram as mesmas features e as mesmas partições, as grades foram fixadas
antes do ajuste (`hgb/config.json` congelado), a seleção foi feita só na validação e o teste foi usado uma
única vez, já com tudo congelado.

---

## 4. AP, precisão, recall e limiar

Imagine uma fila de transações ordenada pelo score, do maior para o menor. O **limiar** é onde você corta a
fila: tudo acima dele vira alerta.

* **Precisão** = TP / (TP + FP): dos alertas, quantos eram positivos? No teste, o HGB primário teve
  666 / 6.457 = **10,3 %**.
* **Recall** = TP / (TP + FN): dos positivos, quantos foram alertados? No mesmo caso, 666 / 1.143 = **58,3 %**.
* Subir o limiar costuma aumentar a precisão e reduzir o recall. O HGB secundário (F1) teve precisão de
  60,1 % e recall de 39,1 %, com 744 alertas.
* **AP (average precision)** resume a curva de precisão × recall **para todos os limiares possíveis**. Ela
  mede a qualidade do **ranking** e não depende de um limiar escolhido.
* **Por que não acurácia?** Com 0,11 % de positivos, um modelo que nunca alerta tem 99,89 % de acurácia e
  não encontra nada.
* **Scores não são probabilidades.** São valores de `decision_function` (escala log-odds) de modelos com
  pesos de classe balanceados. Um score 2 não significa "88 % de chance". O limiar "0,5 % da validação"
  gerou 1,04 % de alertas no teste para a logística e 0,64 % para o HGB, porque a distribuição dos scores
  mudou de um período para o outro.

O exercício 2 mostra por que a AP e as decisões não mudam quando você aplica uma transformação crescente aos scores.

---

## 5. O grafo dá contexto, não explica a decisão

Em *Case details*, o explorador desenha as transferências **anteriores** do pagador e do recebedor. É tentador
ler esse grafo como o motivo do alerta, mas ele não é:

* **O modelo não viu este desenho.** Ele viu 27 números agregados, como contagens e tempos. O grafo é montado
  depois, por recência e dentro de um orçamento de arestas e contas.
* **Formas comuns não são prova.** Fan-in, fan-out e ciclos também aparecem em folha de pagamento,
  comerciantes e aluguel.
* **O recorte muda a imagem.** Com outro limite de arestas ou com 2 hops, o mesmo caso parece diferente.
  Os contadores de "omitidas" mostram isso.
* **O rótulo vem depois.** No caso 1928514, a revelação mostra que 17 das 59 transferências de contexto também
  têm rótulo 1. Isso diz algo sobre como o simulador agrupa padrões, não sobre causa. É por isso que o rótulo
  fica escondido por padrão e nunca é usado para escolher, ordenar ou filtrar.

Para explicar a decisão do modelo seria preciso um método de atribuição (por exemplo SHAP), avaliado com
cuidado. Isso **não** foi implementado.

---

## 6. Principais decisões e limitações de engenharia

**Decisões**

* **Memória limitada.** Nada carrega um grafo NetworkX com 5 milhões de transações. A modelagem é feita em
  streaming e com ordenação em disco, e o explorador consulta um SQLite indexado. Picos medidos: features
  288 MiB, treino da logística 4,3 GiB, consultas do explorador 123 MiB.
* **Onde há `Decimal` e onde não há.** A validação de cada linha (`ingest.py`, reutilizada pelo `build-features`)
  lê os valores como `Decimal`, e os resumos do relatório HTML (`analysis.py`) somam em `Decimal`. A partir daí
  não há essa garantia:
  - as features guardam `log10` do valor, calculado em float com 5 casas;
  - os modelos trabalham em float;
  - o explorador guarda o valor como o texto original, mas os totais por moeda do painel de contexto são somas
    em float arredondadas para 2 casas, só para exibição.

  Em todos esses componentes, **moedas diferentes nunca são somadas entre si**.
* **Saídas não sobrescrevem entradas.** Os comandos que leem arquivos conferem as saídas planejadas, inclusive
  temporários, contra as entradas antes de escrever, cobrindo caminhos relativos, symlinks, hard links e
  maiúsculas e minúsculas. Os JSONs são publicados de forma atômica (temporário + renomeação), e os artefatos de
  cada ajuste do HGB são publicados juntos, só depois de completos.
* **Rastreabilidade por hash.** Os manifestos guardam o SHA-256 dos bytes efetivamente lidos. O índice do
  explorador só é publicado se a tabela, o congelamento, os resultados e o marcador baterem entre si.
* **Rótulos bloqueados no banco.** Um *authorizer* do SQLite nega a leitura da tabela `labels`, a menos que a
  revelação seja explícita.
* **Limites validados.** Valores inválidos de arestas, contas ou hops recebem HTTP 400 antes de qualquer consulta.

**Limitações**

* Os dados são sintéticos, e uma única janela de teste de cerca de 2,3 dias não mede a variação entre períodos.
* Os scores não são calibrados e os limiares fixos variam com os dados.
* O bootstrap não considera dependência temporal nem dependência entre contas.
* Não há explicação do modelo e não há GNN.
* É software local de demonstração: sem autenticação e testado apenas em Python 3.14.0 no macOS arm64.

---

## 7. Exercícios

Rode os comandos a partir da pasta `fraud-network-investigator`, com o `.venv` instalado.
Nenhum dos exercícios precisa dos arquivos da IBM.

### Exercício 1: as features usam só minutos anteriores?

Prepare a tabela de features da amostra sintética:

```bash
export PYTHONPATH=src
.venv/bin/python -m fni profile data/synthetic/fni-synthetic-v1_trans.csv --out /tmp/fni-ex/profile
.venv/bin/python -m fni sort-file data/synthetic/fni-synthetic-v1_trans.csv --out-csv /tmp/fni-ex/sorted.csv
.venv/bin/python -m fni build-features /tmp/fni-ex/sorted.csv --profile /tmp/fni-ex/profile \
    --out-csv /tmp/fni-ex/features.csv --primary-end ""
```

Depois recalcule `src_out_tx` "na mão":

```python
import csv
import pandas as pd

with open("data/synthetic/fni-synthetic-v1_trans.csv", newline="") as f:
    linhas = {i: r for i, r in enumerate(csv.reader(f), start=1) if i > 1}
ft = pd.read_csv("/tmp/fni-ex/features.csv")
ft["src"] = [f"{linhas[l][1].strip()}:{linhas[l][2].strip()}" for l in ft.source_line]

def antes(conta, minuto, estrito=True):
    m = ft.minute_index
    return int(((ft.src == conta) & ((m < minuto) if estrito else (m <= minuto))).sum())

estrito = [antes(s, m) for s, m in zip(ft.src, ft.minute_index)]
print("src_out_tx == envios em minutos ANTERIORES:", (ft.src_out_tx == estrito).all(), f"({len(ft)} linhas)")
com_mesmo_minuto = [antes(s, m, estrito=False) - 1 for s, m in zip(ft.src, ft.minute_index)]
print("linhas em que incluir o mesmo minuto mudaria o valor:", sum(a != b for a, b in zip(estrito, com_mesmo_minuto)))
```

**O que observar:** `True (358 linhas)` e `4`. Em 4 transações, contar o mesmo minuto mudaria a feature.

**De onde vêm as 358 linhas.** O CSV original tem **364 registros** de dados, mais o cabeçalho. O número 358
aparece por dois caminhos diferentes, que não devem ser confundidos:
- **Ingestão** (`fni ingest`, usada por `demo` e `split`): lê os 364 registros, **aceita 358 e rejeita 6**. Um
  registro pode ter mais de um motivo, então o relatório lista 8 motivos para os 6 registros
  (`outputs/ingest-synthetic/ingestion_report.json`).
- **Modelagem** (`sort-file` e depois `build-features`): o `sort-file` não consegue posicionar 1 registro, o de
  timestamp inválido (`unplaceable_rows: 1`), e escreve 363. O `build-features` valida esses 363 com as mesmas
  regras da ingestão e rejeita 5 (`rejected_rows: 5` no manifesto), restando 358.

**Pergunte-se:** por que isso seria vazamento se o objetivo é decidir no momento da transação? E por que é
preciso fazer o join pelo `source_line` em vez de usar a posição da linha?

### Exercício 2: limiar, precisão, recall e AP

```python
import numpy as np
from sklearn.metrics import average_precision_score
from fni.baseline import threshold_at_rate, confusion_at

y      = np.array([0, 0, 1, 0, 0, 1, 0, 0, 0, 1])
scores = np.array([0.1, 0.4, 2.5, 0.3, 1.9, 1.2, 0.2, 0.0, 0.8, 3.1])
print("AP:", round(average_precision_score(y, scores), 4))
op = threshold_at_rate(scores, 0.4)                     # orçamento: 40 % dos casos
print(op["threshold"], op["alerts"])
print(confusion_at(scores, y, op["threshold"]))
print(confusion_at(scores * 10 - 5, y, op["threshold"] * 10 - 5))   # transformação crescente
print("AP transformado:", round(average_precision_score(y, scores * 10 - 5), 4))
```

**O que observar:**
- AP de 0,9167;
- limiar 1,2 com 4 alertas;
- TP 3, FP 1, precisão 0,75 e recall 1,0;
- os mesmos números depois da transformação.

**Pergunte-se:** se a transformação não muda nem a AP nem as decisões, o que isso diz sobre tratar o score como
probabilidade? Mude o orçamento para 0,2 e explique por que a precisão sobe e o recall cai.

### Exercício 3: o contexto do explorador e seus limites

Este exercício usa o mini-projeto congelado dos testes, com 6 transações:

```python
import tempfile
from pathlib import Path
from fni.explorer import api
from fni.explorer.index import DEFAULT_PATHS, build_index
from tests.test_explorer_v1_1 import make_frozen_project

root = make_frozen_project(Path(tempfile.mkdtemp()) / "mini")
db = root / "index.sqlite"
build_index(db, {k: str(root / v) for k, v in DEFAULT_PATHS.items()}, root=root)

for max_edges in (4, 2, 0):
    c = api.case(db, 14, max_edges=max_edges, max_nodes=10)["context"]
    print(max_edges, len(c["edges"]), c["counts"]["hop1_history_omitted"],
          [e["minute"] for e in c["edges"][1:]], "evento:", c["edges"][0]["minute"])
try:
    api.case(db, 14, max_nodes=1)
except ValueError as e:
    print("recusado:", e)
print(api.case(db, 14)["simulator_label"])
```

Rode com `PYTHONPATH=src:. .venv/bin/python` para que `tests` possa ser importado.

**O que observar:**
- o evento (minuto 4) está sempre desenhado;
- o histórico tem só minutos 3, 2, 1 e 0, escolhidos por recência;
- com `max_edges=2`, aparecem 2 transferências e as outras 2 são contadas como omitidas;
- `max_nodes=1` é recusado, porque pagador e recebedor precisam caber;
- o rótulo vem `{'revealed': False}`.

**Pergunte-se:** se o caso 14 tivesse rótulo 1, o grafo provaria alguma coisa? Que outra seleção de contexto
(por valor, por exemplo) poderia distorcer a leitura?
