# Fraud Network Investigator: validação dos dados IBM (HI-Small)

Data: 2026-11-28 · Versão: `fni 0.1.1` · Pasta: `Claude-Code-Lab/fraud-network-investigator/`

> **Situação: BLOQUEADO. O arquivo `HI-Small_Trans.csv` não foi encontrado.**
> Nenhum dado IBM foi lido, perfilado ou analisado. Não há neste relatório
> contagens, datas, classes nem rejeições do arquivo IBM, porque elas não existem ainda.
> O que foi feito: a busca pelo arquivo, a investigação da documentação, as ferramentas
> de validação (testadas) e as regras de janela e suficiência, pré-registradas antes de
> ver os dados. Há também um ensaio medido com dados **sintéticos próprios**. Nenhum
> modelo foi treinado.

Dois conjuntos de dados aparecem neste relatório. Os dois são sintéticos, mas são coisas diferentes:

| | IBM AML-Data HI-Small | FNI synthetic (próprio) |
|---|---|---|
| Origem | Simulador multiagente da IBM (Kaggle), licença CDLA-Sharing-1.0 | Gerado por `src/fni/synthetic.py` neste projeto |
| Tamanho | cerca de 5M transações (publicado, não verificado) | 364 linhas (amostra); 1M linhas no ensaio de recursos |
| Uso | Validação de dados e, depois, o primeiro treinamento | Testes automatizados, demonstração e ensaio de memória e tempo |
| Status aqui | **ausente** | usado |

---

## 1. Localização e verificação

| Verificação | Resultado |
|---|---|
| `~/Downloads` (até 4 níveis): `*HI-Small*`, `*_Trans*`, `*laundering*`, `ibm-transactions*` | **nada encontrado** (só arquivos sem relação) |
| `fraud-network-investigator/data/raw/ibm/` | **não existe** |
| `scripts/validate_hi_small.sh` (procura nos dois lugares) | `MISSING: HI-Small_Trans.csv (or HI-Small_Trans.csv.zip) not found`, saída 3 |

**Arquivo que falta:** `HI-Small_Trans.csv` (ou o ZIP individual `HI-Small_Trans.csv.zip`), do
dataset Kaggle `ealtman2019/ibm-transactions-for-anti-money-laundering-aml`. Como baixar
só esse arquivo: `docs/HI_SMALL_SETUP.md`.

Origem, nome, tamanho, SHA-256, cabeçalho e ingestão das primeiras 1.000 linhas estão
**pendentes**. O script registra tudo isso automaticamente em
`outputs/ibm-hi-small/source.json`, `header.txt` e `ingest-1k/`.

## 2. O que já está pronto para quando o arquivo chegar (✅ testado)

Um único comando, depois do download:

```bash
cd fraud-network-investigator
scripts/validate_hi_small.sh                       # procura em data/raw/ibm/ e ~/Downloads/
# ou: scripts/validate_hi_small.sh ~/Downloads/HI-Small_Trans.csv.zip
```

| Etapa | Implementação | Garantias |
|---|---|---|
| Cópia de trabalho | `cp -p` ou `unzip -n` para `data/raw/ibm/` | O original no Downloads **nunca** é movido nem alterado. Confere o SHA-256 da cópia contra o original (CSV). `data/raw/` e `data/interim/` estão no `.gitignore`. Observação: a pasta ainda não é um repositório Git |
| Proveniência | `outputs/ibm-hi-small/source.json` | Caminho de origem, bytes e SHA-256 do original e da cópia, data |
| Cabeçalho e 1.000 linhas | `fni ingest --limit 1000` | Falha com erro claro se o cabeçalho não for o esperado |
| Perfil em streaming | `fni profile` (novo, `src/fni/profile.py`) | Valida cada linha com as mesmas regras do ingest e **descarta a linha**. Não monta grafo. A memória cresce com o número de minutos e de contas, não de linhas |
| Janela | `fni window --max-rows 100000` (novo) | Só minutos completos. Regra pré-registrada que não olha rótulos. Copia as linhas **sem alteração** para `data/interim/`, com manifesto `.window.json` e mapa `.linemap.csv` (linha da janela → linha da origem) |
| Análise, visualização, divisão | `fni demo` e `fni split` sobre a janela | Os mesmos comandos já revisados |
| Medição | `scripts/measure.py` | Cada etapa roda num **processo separado**. Registra o tempo de relógio e o pico de RSS do processo filho (`RUSAGE_CHILDREN`) em `outputs/ibm-hi-small/measurements.jsonl` |

O perfil calcula:
* total de registros, aceitos, rejeitados por motivo (com até 50 exemplos), avisos;
* período (primeiro e último minuto) e rótulos **por dia**;
* **ordenação real do arquivo**: linhas anteriores a uma linha já vista, maior salto para trás e primeira linha fora de ordem;
* duplicatas exatas, detectadas por minuto, com um indicador caso a ordem do arquivo torne a contagem apenas um limite inferior;
* histograma por minuto (`per_minute.csv`), usado para escolher a janela sem reler o arquivo;
* evidência empírica sobre `Amount Received` (seção 5).

Testes: **58 passaram, 0 falharam.** São os 51 anteriores mais 7 novos em `tests/test_profile_window.py`:
* as contagens do perfil batem com o ingest completo;
* a detecção de desordem funciona;
* o indicador de duplicatas funciona quando a contagem é só um limite inferior;
* a janela respeita minutos completos e não muda quando os rótulos mudam;
* toda linha da janela é idêntica à linha de origem indicada no mapa;
* a proteção contra sobrescrita vale para a janela;
* um perfil de outro arquivo é recusado (SHA-256 diferente).

Também executei o script de ponta a ponta com **cópias da amostra sintética** renomeadas para
`HI-Small_Trans.csv`, em pastas temporárias e não em `data/raw/ibm/`, nas variantes ZIP e CSV.
As 5 etapas terminaram com código 0, o ZIP original ficou intacto e o SHA-256 da cópia bate.

## 3. Medições (dados sintéticos próprios, NÃO IBM)

Ensaio de recursos com um arquivo sintético de **1.000.058 linhas** (82 MiB, 200 mil contas), gerado
com `generate(seed=7, n_background=1_000_000, n_accounts=200_000)`. Cada linha da tabela é um
processo separado medido por `scripts/measure.py`, numa única execução, sem variância estimada.
Máquina: Apple Silicon arm64, 16 GiB, macOS 26.5, Python 3.14.0. Log em
`docs/measurements_dryrun_synthetic.jsonl`.

| Etapa | Linhas | Tempo | Pico de RSS |
|---|---:|---:|---:|
| `profile` (arquivo inteiro, streaming) | 1.000.058 | 7,6 s | 95 MiB |
| `window` (usando o perfil pronto) | 1.000.058 lidas, 99.959 copiadas | 1,9 s | 31 MiB |
| `demo` na janela | 99.959 | 2,1 s | 378 MiB |
| `split` na janela | 99.959 | 1,0 s | 273 MiB |

O que isso permite dizer:
* O perfil em streaming usou **95 MiB** para 1M linhas, contra cerca de 2,2 GB estimados no carregamento em memória.
* **Extrapolação, não medida:** a parte que cresce é o dicionário de contas. Para o HI-Small (cerca de 5M linhas e 515K contas publicadas), o tempo seria da ordem de 40 s e a memória de algumas centenas de MiB. Será medido no arquivo real.
* `demo` e `split` em cerca de 100 mil linhas ficaram dentro da faixa já medida (≤ 300 mil).
* A densidade da rede IBM é diferente da sintética. As visões ao redor de hubs reais podem custar mais (ver `BENCHMARK.md`).

## 4. Janela inicial e divisão: regras pré-registradas (antes de ver os dados)

Registradas em `docs/ML_PROTOCOL.md` §10. A ideia é não ajustar fronteiras depois de ver rótulos:

* **`w100k`:** a partir do primeiro minuto do arquivo, minutos completos, parando antes de passar de 100.000 linhas aceitas.
* **Divisão:** cronológica 70/15/15, sem separar timestamps iguais.
* **Suficiência:** uma partição de validação ou teste só é utilizável com **≥ 30 positivos e ≥ 30 negativos**. Mesmo com 30 positivos, o erro-padrão de um recall de 0,5 é cerca de 0,09, então a avaliação continua instável.
* **Expectativa calculada da taxa publicada (1/981), antes dos dados:** `w100k` deve ter cerca de 100 positivos e cerca de 15 em cada uma das partições de validação e teste, o que **provavelmente é insuficiente**.
* **Ampliação, se insuficiente:** `w300k`, com o mesmo início e a mesma regra. É o maior volume medido no pipeline em memória e dá cerca de 45 positivos por partição de avaliação. Se ainda for insuficiente, parar: ir além exige primeiro o redesenho de memória.
* As janelas nunca são deslocadas para incluir ou excluir transações rotuladas.

## 5. `Amount Received` / `Receiving Currency`: investigação

| Fonte | O que diz |
|---|---|
| Kaggle, descrição dos campos | `Amount Received`: "received in From account"; `Receiving Currency`: moeda "of From account". Isso conflita com o nome do campo |
| Kaggle, descrição do dataset | Não detalha os campos de valor |
| Artigo IBM (arXiv 2306.16424, v3, lido até o Apêndice A; o resto só por resumo) | **Não trata** desses campos nem de conversão de moeda. Menciona várias moedas e que cada linha transfere de uma conta de origem para uma de destino |
| Dados reais | **Pendente** |

**Conclusão: evidência insuficiente, e a inconsistência continua registrada** (D30 e `DATA_SOURCE.md`).
O projeto segue com a suposição "recebido = lado do destinatário", marcada como suposição.
Preparei um teste empírico que o perfil executa no arquivo real. Se cada conta tem uma moeda,
a leitura correta deve mostrar uma fração bem maior de contas com moeda única. O teste compara:
* moeda paga como pagador + moeda recebida como destinatário;
* contra moeda paga + "moeda recebida" nas linhas em que a conta é a pagadora.

O perfil também lista as taxas implícitas por par de moedas. Isso será evidência, não prova.
Na amostra sintética própria o teste não informa nada, porque o gerador não atribui moeda às contas.

Também anotei duas discrepâncias da documentação, sem tentar resolvê-las:
* O artigo dá 3,6K lavagens para o HI-Small; o Kaggle dá 5,1K. O Kaggle bate com "1 a cada 981".
* A IBM avisa que existem transações depois do período principal (1 a 10/set) e que **todas são de lavagem**.

## 6. Decisões formalizadas (aprovadas na revisão)

* **D24:** manter duplicatas exatas e sinalizá-las (no relatório de ingestão e no perfil).
* **D25:** aceitar valores zero com aviso `zero_amount`.
* **D26:** a unidade de previsão é a transação.

Novas decisões técnicas: D27 (perfil em streaming), D28 (janela copiada sem alteração, fora do Git, com mapa de linhas), D29 (regras pré-registradas), D30 (semântica de valores não resolvida). Todas em `docs/DECISIONS.md`.

## 7. Arquivos

Novos:
* `src/fni/profile.py`, `src/fni/window_cli.py`
* `scripts/measure.py`, `scripts/validate_hi_small.sh`
* `tests/test_profile_window.py`
* `docs/measurements_dryrun_synthetic.jsonl`

Alterados:
* `src/fni/__main__.py` (comandos `profile` e `window`)
* `.gitignore` (`data/interim/`)
* `README.md`
* `docs/ML_PROTOCOL.md` (§10), `docs/DECISIONS.md`, `docs/DATA_SOURCE.md`, `docs/HI_SMALL_SETUP.md`

Saídas IBM previstas (ainda não existem):
* `outputs/ibm-hi-small/{source.json, header.txt, ingest-1k/, profile/, demo-w100k/, split-w100k/, measurements.jsonl}`
* `data/interim/ibm/hi-small_w100k_trans.csv`, com `.window.json` e `.linemap.csv`

## 8. Limitações e recomendação

* **Não é possível avaliar a viabilidade do primeiro treinamento** sem o arquivo. Pela taxa publicada, a janela de 100 mil deve ficar abaixo do mínimo de 30 positivos por partição de avaliação. A ampliação pré-registrada para 300 mil é a expectativa mais provável.
* A ordem do arquivo, a qualidade do formato, a distribuição temporal dos rótulos e a semântica das moedas são desconhecidas até o perfil rodar.
* O perfil foi medido em 1M linhas sintéticas. Em 5M linhas IBM, tempo e memória são extrapolação.
* O teste empírico de moedas é indireto.

**Recomendação:** baixar só o `HI-Small_Trans.csv` e rodar `scripts/validate_hi_small.sh`. Decidir 70/15/15 contra 60/20/20 antes de olhar a divisão. Só então revisar se `w100k` ou `w300k` sustentam o primeiro treinamento. **O trabalho está parado antes de qualquer treinamento.**
