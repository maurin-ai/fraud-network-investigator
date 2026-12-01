# Relatório: Portfólio v1 (apresentação e reprodução)

Data: 2026-12-01.

Esta entrega prepara o projeto para o portfólio: um README novo, a reprodução conferida numa cópia limpa,
material de estudo e um texto para o LinkedIn.

O que **não** foi feito:
- nada foi publicado;
- nenhum treino foi executado, nem `final-freeze` ou `final-score`;
- o índice do explorador não foi reconstruído.

## 1. Arquivos preparados

| Arquivo | Conteúdo |
|---|---|
| `README.md` (inglês, reescrito) | Problema, como a aplicação funciona, dois diagramas Mermaid (pipeline e explorador), capturas atuais, resultados de validação e teste, por que eles diferem, limitações (dados sintéticos, scores não calibrados), execução nos dois caminhos e demo de 2 minutos |
| `docs/REPRODUCING.md` (inglês, novo) | Demo pequena × caminho completo IBM, comandos com tempos medidos, hashes esperados, matriz de testes e lista do que publicar |
| `docs/PROJECT_WALKTHROUGH.md` (português, novo) | Guia de estudo com as 6 seções pedidas e 3 exercícios |
| `docs/LINKEDIN_PROJECT.md` (inglês, novo) | Título, descrição (cerca de 1.520 caracteres), competências, tabela que liga cada afirmação à sua evidência e frases a evitar |
| `docs/screenshots/explorer_01…06.jpg` (atualizadas) | Overview, Alerts, Case details (rótulo oculto, contexto com 1 e 2 hops, revelação), mostrando os controles novos e o cabeçalho "Explorer v1.1" |
| `tests/fixtures/hgb_config_frozen.json` (novo) + `tests/test_hgb.py` | Correção de reprodução (seção 2) |
| `docs/HI_SMALL_SETUP.md` | O status antigo ("pending", de 28/11) passou a "done", com o hash do arquivo |
| `docs/DECISIONS.md` | D46: testes não dependem de saídas ignoradas pelo Git |
| `.gitignore` | Adicionado `.impeccable/`, pasta local de uma ferramenta de design que contém um caminho absoluto da máquina |
| `src/fni/explorer/static/index.html` | Cabeçalho "Explorer v1" → "Explorer v1.1" |

Todos os números do README, do guia e do texto do LinkedIn foram copiados dos artefatos salvos
(`test_results.json`, `results.json` e os manifestos) ou de medições desta entrega. Também conferi os
percentuais derivados: por exemplo, precisão na validação do HGB F1 = 473/790 = 59,9 % e recall da
logística primária = 417/1.082 = 38,5 %.

Os dois diagramas Mermaid foram renderizados com Mermaid 10.9.1 no navegador, sem erros de sintaxe. O
diagrama do pipeline passou de horizontal para vertical porque, na horizontal, ficava ilegível.

## 2. Reprodução conferida numa cópia limpa

**Ambiente.** Cópia temporária do projeto sem `data/raw`, `data/interim`, `models` e `outputs/ibm-hi-small`,
o mesmo que o `.gitignore` exclui. Usei um `.venv` novo, com `pip install -r requirements-dev.txt` com
verificação TLS normal. O pip rodou fora do sandbox por causa do mesmo erro de certificado das entregas
anteriores (OSStatus -26276).

**Caminho A: demo pequena, sem IBM**

| Passo | Resultado |
|---|---|
| `generate-synthetic --seed 20260901` | Amostra **idêntica byte a byte** à de `data/synthetic/` |
| `demo` | `network.html`, `summary.json`, relatório de ingestão, linhas rejeitadas e manifesto. 358 transferências no grafo, pico de 118 MiB |
| `split` | OK |
| `pytest` (primeira tentativa) | **184 passaram, 1 falhou, 11 erros, 3 pularam** |

**Problema encontrado.** Os 12 testes de `test_hgb.py` e `test_final_eval.py` liam o config congelado do HGB
em `outputs/ibm-hi-small/hgb/config.json`, que o Git ignora. Num clone limpo, eles quebrariam.

**Correção.** Criei uma cópia idêntica byte a byte em `tests/fixtures/hgb_config_frozen.json`, que os testes
agora leem, e um teste de integração que compara a cópia com o arquivo congelado quando ele existe. O arquivo
congelado não foi tocado.

| `pytest` depois da correção | Resultado |
|---|---|
| Cópia limpa | **196 passaram, 4 pularam** |
| Projeto completo, com os dados IBM | **200 passaram** |

**Testes sem dados grandes × integrações opcionais**

- **Rodam sem os dados IBM:** ingestão, esquema, gerador sintético, grafo, relatório, split, profile e window,
  proteção de arquivos, base de modelagem, logística, HGB, avaliação final (com tabelas pequenas geradas nos
  testes) e explorador sobre fixtures.
- **Integrações opcionais, puladas automaticamente:**
  - 3 testes de `test_explorer.py` sobre o índice real (scores ↔ arrays salvos, linhas ↔ arquivo original,
    servidor real);
  - a comparação do config congelado com a sua cópia.

**Caminho B: IBM HI-Small, preparação de dados re-executada.** Na mesma cópia limpa, com uma cópia do CSV
original (`b19d39f5…`), rodei as etapas que não treinam nada:

| Etapa | Tempo | Pico | Saída |
|---|---:|---:|---|
| `profile` | 38,0 s | 183 MiB | — |
| `sort-file` | 24,4 s | 187 MiB | CSV ordenado `d3717620…` e line map `a02da463…`, **idênticos** aos congelados |
| `build-features` | 61,5 s | 294 MiB | tabela `d84d7fb3…`, **idêntica** à congelada |

Os manifestos têm horário de criação, então os hashes deles mudam a cada execução. Depois da conferência,
apaguei da pasta temporária as cópias dos dados IBM (cerca de 2 GB).

**O que não foi re-executado:** treino, grade do HGB, `final-freeze`, `final-score` e `explorer-index`. O
`docs/REPRODUCING.md` documenta esses comandos com os tempos da execução original. Ele avisa também que, num
clone novo, essas etapas geram uma avaliação de teste **própria**, e que a igualdade bit a bit dos modelos em
outra plataforma não está garantida.

## 3. Material para Mauro

**`docs/PROJECT_WALKTHROUGH.md`** cobre:
1. o caminho da transação 1928514 até o alerta;
2. as regras que evitam usar o futuro;
3. por que comparar logística e HGB;
4. AP, precisão, recall e limiar, com os números do teste;
5. por que o grafo é contexto e não explicação;
6. as principais decisões e limitações de engenharia.

**Os três exercícios foram executados** a partir do próprio arquivo, com o código dos blocos extraído e rodado
sem alterações (só o caminho `/tmp` foi trocado por uma pasta temporária). As saídas descritas no guia são as
observadas:

1. **Features sem futuro:** `src_out_tx` é igual à recontagem só com minutos anteriores nas 358 linhas válidas
   da amostra sintética. Incluir o mesmo minuto mudaria 4 linhas.
2. **Limiar, precisão, recall e AP** com `threshold_at_rate` e `confusion_at`: AP 0,9167, limiar 1,2 com
   4 alertas, precisão 0,75 e recall 1,0. Tudo fica igual depois de uma transformação crescente dos scores.
3. **Limites do contexto do explorador** no mini-projeto congelado dos testes:
   - com `max_edges` 4, 2 e 0 aparecem 4, 2 e 0 transferências anteriores, e 0, 2 e 4 são contadas como omitidas;
   - nenhuma transferência do mesmo minuto entra;
   - `max_nodes=1` é recusado;
   - o rótulo fica oculto.

**`docs/LINKEDIN_PROJECT.md`** tem o texto em inglês, com o uso de IA descrito de forma explícita: Claude Code
escreveu o código, o ChatGPT revisou cada etapa e o autor definiu os requisitos e decidiu o que aceitar. Cada
número está ligado ao arquivo que o comprova.

## 4. Lista para disponibilizar o código (não publicado)

A tabela completa está em `docs/REPRODUCING.md`. Em resumo:

- **Publicar (cerca de 16 MB):**
  - `src/`, `tests/` (com `fixtures/`), `scripts/`, `docs/` (com as capturas);
  - `pyproject.toml`, `requirements*.txt`, `.gitignore`, `README.md`, `RELATORIO_*.md`;
  - `data/synthetic/` (feito para o projeto, sem dados IBM);
  - os exemplos `outputs/*-synthetic*/`.
- **Não publicar:**

  | O quê | Tamanho | Por quê |
  |---|---:|---|
  | `data/raw/` | 475 MB | Dados de terceiros; apontar para o Kaggle |
  | `data/interim/` | cerca de 3 GB | Derivados dos dados IBM, incluindo `explorer.sqlite` |
  | `models/` | — | Modelos e scores por linha |
  | `final_eval/test_scores/*.npy` | — | Scores e rótulos por linha |
  | logs e medições em `outputs/ibm-hi-small/` | — | Contêm caminhos absolutos da máquina |
  | `.venv/`, `.impeccable/` | — | Ambiente local e estado de ferramenta |

Fiz uma varredura por caminhos pessoais e e-mail nos arquivos que seriam publicados. O único achado foi
`.impeccable/hook.cache.json`, agora ignorado. Os arquivos de `outputs/ibm-hi-small/` com caminho local já
eram ignorados.

## 5. Integridade dos artefatos congelados

Verificado ao final desta entrega:
- Os 20 artefatos citados pelo manifesto de congelamento e pelos resultados batem com os hashes registrados:
  tabela, 11 artefatos do congelamento (incluindo o manifesto da tabela) e 8 arrays do teste.
- As 29 checagens de vínculo do explorador passam:
  - manifesto `ced5d90b…`;
  - resultados `74dfab68…`;
  - marcador `c8342bcd…`, `stage=completed`.
- `explorer.sqlite` tem o mesmo hash registrado no sidecar (`cee912c5…`) e continua com data de 30/11.

Não consegui repetir a comparação dos 52 arquivos da entrega anterior: o arquivo com os hashes de antes estava
na pasta temporária e não existia mais hoje. A checagem acima, contra os hashes gravados nos próprios
manifestos, cobre os artefatos congelados e o índice.

## 6. Pendências e decisões para o autor

1. **Publicar ou não os resumos agregados de `outputs/ibm-hi-small/`.** São `results.json`, `config.json`,
   `freeze_manifest.json`, `test_results.json`, o marcador e `explorer_bench.json`, com menos de 50 KB no total.
   Eles comprovam os números do README e não têm dados por linha nem caminhos locais, mas hoje são ignorados
   pelo Git. A decisão afeta o `.gitignore` e é sua.
2. **Local do config congelado do HGB.** O `scripts/run_hgb_grid.py` lê o config de `outputs/`, que é
   ignorado. Por enquanto o REPRODUCING instrui copiar a fixture. Uma pasta `configs/` versionada seria mais
   clara, mas mexe no caminho registrado nos manifestos congelados e por isso não foi feita.
3. **Etapas de treino e avaliação no clone novo.** Ainda não foram re-executadas, de propósito.
4. **Link do repositório** a preencher no texto do LinkedIn quando o código for publicado.
5. **Licença do código.** O projeto ainda não tem arquivo `LICENSE`. Escolher uma (MIT ou Apache-2.0, por
   exemplo) é decisão do autor antes de publicar. Os dados IBM continuam sob CDLA-Sharing-1.0 e não fazem parte
   do código.
6. **Tabela de alertas.** Em 1.280 px de largura, a coluna da logística aparece cortada na captura e é preciso
   rolar a tabela para o lado. É cosmético; não mexi.
