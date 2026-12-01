# Relatório: correções pré-publicação

Data: 2026-12-01.

**Onde:** a cópia para o GitHub, em `…/github/fraud-network-investigator`, sobre o commit `c62d644`.

**O que não foi feito:**
- nenhum commit ou push;
- o repositório continua privado;
- nenhum treino, `final-freeze` ou `final-score` nos dados IBM, e o índice real não foi reconstruído;
- nenhuma métrica, limiar ou resultado histórico foi alterado.

As melhorias abaixo são **mudanças de código posteriores à execução original**. Os artefatos daquela execução
foram apenas lidos para conferência (seção 5).

## 1. Problemas corrigidos

### A. Saídas que podiam sobrescrever entradas

| Função pública | Antes | Agora |
|---|---|---|
| `hgb.select` (`hgb-select`) | `out_json` gravado sem checagem nem escrita atômica; a revisão reproduziu a sobrescrita do `config.json` e da tabela | Antes de qualquer leitura pesada ou escrita, compara `out_json` e seu temporário com o config, a tabela, os 4 artefatos de cada ajuste da grade, `results.json` e o pipeline da logística e as medições. Publica de forma atômica |
| `hgb.fit_one` (`hgb-fit`) | Gravava os artefatos diretamente na pasta da configuração | Compara a pasta final, a de preparação e a de descarte (e os arquivos de cada uma) com o config e a tabela. Recusa uma pasta de saída que contenha uma entrada |
| `final_eval.freeze` | Sem checagem | Compara o manifesto, o `.sha256`, o `freeze_failed.json` e os temporários com a tabela e todos os artefatos do congelamento. O `.sha256` também passou a ser atômico |
| `final_eval.score_test` | Sem checagem | Compara o marcador, `test_results.json`, `test_scores/` e os temporários com o manifesto, a tabela e os artefatos. Faz isso **antes** de criar o marcador e recusa uma saída que contenha uma entrada |
| `baseline.run_baseline` | A checagem existia só na CLI | Agora também dentro da função, incluindo os temporários |
| `build-features` | Não protegia os arquivos de `--profile` | `profile.json`, `per_minute.csv` e o manifesto da ordenação entram como entradas protegidas |

**Como funciona.** Todas reaproveitam `safety.assert_no_collision`, que cobre caminhos relativos e com `..`,
symlinks, hard links e variações de maiúsculas e minúsculas. A função nova `safety.assert_no_input_inside`
recusa pastas que seriam substituídas ou removidas quando contêm uma entrada.

### B. Integridade da seleção HGB

**`select`** recusa, com `SelectionError` e sem escrever nada, em seis situações:
1. um ajuste com hash de configuração diferente do config atual;
2. um ajuste feito em outra tabela;
3. um ajuste ausente ou incompleto;
4. pastas de ajuste que não pertencem à grade do config (grade misturada);
5. parâmetros registrados ou **efetivos** de qualquer pipeline diferentes dos `fixed_params`, do `learning_rate`
   e do `max_iter` (inclui a ordem das features de entrada);
6. o recarregamento do pipeline escolhido não reproduz a ordem das linhas, os escores bit a bit ou as decisões
   nos limiares primário e F1.

O resultado registra a configuração e a tabela às quais a grade foi vinculada.

**`freeze`** passou a exigir:
- métricas do HGB com o hash deste config e desta tabela;
- `config_id`, `learning_rate` e `max_iter` coerentes;
- **todos** os `fixed_params` iguais tanto nos parâmetros registrados quanto nos efetivos do pipeline (antes só
  cinco eram conferidos);
- caminhos de escores e linhas iguais aos artefatos selecionados;
- a verificação da seleção com status de aprovada.

Um resultado válido já existente não é substituído quando a seleção falha. Isso é testado.

### C. Escritas e execuções parciais
- **JSONs atômicos:** `write_json_atomic` em `safety.py` grava num temporário e renomeia. Usado em `select`,
  `metrics.json`, `results.json` da logística e nos JSONs da avaliação final.
- **Ajustes do HGB:** `fit_one` grava os quatro artefatos numa pasta de preparação, com `metrics.json` por
  último, e só então troca a pasta da configuração. Uma falha deixa o resultado anterior intacto.
- **Limite:** uma queda exatamente entre as duas renomeações deixa a configuração ausente. Ela não fica
  misturada, e o `select` a recusa como ausente.

### D. Documentação
- **Trava de avaliação única:** descrita com o alcance real no README, em `ML_PROTOCOL.md` (nota de
  esclarecimento), em `REPRODUCING.md`, no walkthrough e na docstring de `final_eval`. O marcador protege uma
  pasta de saída e não impede uma repetição deliberada em outra pasta; manter o teste único é compromisso do
  protocolo.
- **"Every command checks"** foi substituído pela lista de comandos que de fato fazem a checagem.
- **Contagens de testes:** as históricas foram mantidas e datadas; as novas foram adicionadas; o CI Linux
  aparece como "ainda não reexecutado".
- **`DECISIONS.md`:** nova D49, que separa as mudanças de código da conferência só de leitura da execução
  original.
- **Contribuições pessoais e aprendizados:** não incluí nenhum.

## 2. Licenças e atribuição

### Versões incorporadas nos HTMLs
- plotly.js **v4.1.1**, vindo do pacote Python plotly 7.2.0;
- maplibre-gl **v6.9.0**, conforme o comentário no bundle;
- native-promise-only **v0.8.1**.

### Textos confirmados nas fontes oficiais (2026-12-01)

| Componente | Licença | Fonte |
|---|---|---|
| plotly.js | MIT, "Copyright (c) 2016-2024 Plotly Technologies Inc." | `LICENSE` na tag v4.1.1 |
| maplibre-gl-js | BSD-3-Clause, com avisos de mapbox-gl-js, glfx.js e d3-color | `LICENSE.txt` na tag v6.9.0 |
| ieee754 | BSD-3-Clause | branch padrão do repositório |
| buffer, is-buffer, safe-buffer, pad-left, repeat-string, polybooljs, object-assign, assert | MIT | branch padrão de cada repositório |
| native-promise-only | MIT | o pacote não traz arquivo de licença; texto MIT da URL indicada no aviso preservado, com a linha de copyright tirada do próprio aviso |

### Implementado
- `src/fni/third_party/plotly_bundle_notices.txt` contém os textos completos e os **8 comentários de licença
  preservados no bundle**, na íntegra.
- `src/fni/notices.py` embute esse texto numa seção recolhível "Third-party software" de cada HTML, para que um
  relatório baixado sozinho carregue os avisos. O gerador **se recusa** a rodar se o plotly.js instalado tiver
  outra versão.
- Os três `outputs/*/network.html` foram regenerados com os parâmetros originais. Só mudaram os timestamps e a
  seção nova; o bundle e o funcionamento offline foram preservados (nenhum `<script src>`).
- `THIRD_PARTY_NOTICES.md` (novo) contém o mesmo texto, uma tabela do material de terceiros e as pendências.

### Dados IBM nas capturas
- `docs/screenshots/explorer_02` a `_06` ganharam uma faixa de legenda na própria imagem, com a origem, a
  CDLA-Sharing-1.0 e o aviso de que os registros foram reformatados.
- `docs/screenshots/README.md` (novo) explica crédito, licença e mudanças.
- `docs/DATA_SOURCE.md` §7 (novo) separa Resultados (sem obrigações, §3.5) de Dados publicados (§3.1 e §3.3).
- O README tem legendas junto das imagens e uma seção de licença ampliada.
- O explorador exibe a atribuição no rodapé, para capturas futuras.
- Mascarar os IDs **não** foi usado como substituto do cumprimento da licença.

### Pendências (não inventei textos)
1. **Dependências sem aviso preservado:** o plotly.js v4.1.1 declara 43 dependências diretas (d3, regl, turf,
   topojson etc.) cujos avisos o minificador removeu. Os textos delas não estão reproduzidos nem verificados;
   seria preciso o lock de build do plotly.js v4.1.1.
2. **Textos não fixados na versão:** exceto plotly.js e maplibre, os textos vêm da branch padrão, não da versão
   empacotada.
3. **Licença no Kaggle:** não confirmei a licença exibida na página do Kaggle nesta sessão; a página não
   renderizou para leitura automática. A ficha de 2026-11-27 em `DATA_SOURCE.md` registra CDLA-Sharing-1.0 nos
   metadados do Kaggle.
4. **Validade jurídica:** a leitura das obrigações da CDLA não é parecer jurídico.

## 3. Testes e resultados

| Execução | Resultado |
|---|---|
| Suíte completa nesta cópia, sem arquivos IBM (macOS, Python 3.14.0) | **251 passaram, 5 pulados** (256 testes; os 5 pulados exigem artefatos IBM) |
| Novos `test_prepublication_fixes.py` (32) e `test_third_party_notices.py` (9) | 41 passaram |
| Os mesmos testes contra o código original `c62d644` (clone temporário) | `test_prepublication_fixes.py`: **31 falharam, 1 passou** (o controle positivo `test_freeze_still_accepts_a_coherent_run`). `test_third_party_notices.py`: não coleta (o módulo `fni.notices` não existe), e os HTMLs originais não têm a seção de avisos nem o texto do maplibre |
| Demo sintética (`fni demo` numa pasta temporária) | 5 saídas, com avisos embutidos |
| Checagem só de leitura da grade HGB real com as funções novas | os 6 ajustes estão vinculados ao config e à tabela; nenhum parâmetro registrado ou efetivo diverge |

**Uma correção de método.** Na primeira versão, o teste de ajuste interrompido também passava no código antigo:
um reajuste determinístico regrava arquivos idênticos. Reforcei o teste para que a execução interrompida produza
escores diferentes, e então ele passou a falhar no código antigo.

**Não executados:** o CI Linux (não houve push) e a suíte com artefatos IBM nesta cópia.

## 4. Arquivos alterados

**Código:**
- `src/fni/safety.py`, `hgb.py`, `final_eval.py`, `baseline.py`, `modeling_cli.py`, `visualize.py`;
- `src/fni/explorer/static/index.html`;
- `pyproject.toml` (package-data).

**Novos:**
- `src/fni/notices.py`, `src/fni/third_party/plotly_bundle_notices.txt`;
- `THIRD_PARTY_NOTICES.md`, `docs/screenshots/README.md`;
- `tests/test_prepublication_fixes.py`, `tests/test_third_party_notices.py`;
- este relatório.

**Documentação:** `README.md`, `docs/DATA_SOURCE.md`, `DECISIONS.md`, `ML_PROTOCOL.md`, `PROJECT_WALKTHROUGH.md`,
`REPRODUCING.md`, `LINKEDIN_PROJECT.md`.

**Regenerados:**
- `outputs/demo-synthetic*/*`: HTML, JSONs com timestamps novos;
- `docs/screenshots/explorer_02` a `_06` (faixa de legenda).

## 5. Preservação dos artefatos históricos
- Os 62 arquivos de `outputs/ibm-hi-small`, `models` e `data/interim/ibm` do laboratório têm o **mesmo SHA-256**
  antes e depois:
  - manifesto `ced5d90b…`;
  - resultados `74dfab68…`;
  - marcador `c8342bcd…`, com `stage=completed`;
  - índice `cee912c5…`;
  - config HGB `53263818…`.
- Nesta cópia, `configs/hgb_hi_small_v1.json` e `reports/benchmark-v1/summary.json` não foram alterados.
- HEAD continua em `c62d644`, sem commits novos.

---

# Adendo: segunda revisão (2026-12-01)

As correções anteriores foram mantidas. Não houve commit nem push; o repositório continua privado e o HEAD
segue em `c62d644`.

## 1. `final-score`: arrays gravados através de arquivos preexistentes

**Falha reproduzida.** Numa fixture temporária, com `.test_scores.partial/score_hgb.npy` apontando para o
`config.json` por symlink ou por hard link, o `score_test` sobrescrevia o config e terminava como COMPLETED.

**Correção** (`src/fni/final_eval.py`, `src/fni/safety.py`):
- A lista `TEST_ARRAYS` enumera os 8 arrays gravados. Cada caminho em `.test_scores.partial/` e em `test_scores/`
  entra na checagem de colisão, e uma asserção garante que a lista é exatamente o que se grava.
- Antes de criar o marcador e antes de ler ou pontuar qualquer linha:
  - um marcador existente continua sendo recusado como repetição (`RepeatError`);
  - uma pasta `.test_scores.partial` ou `test_scores` já existente é recusada (`OutputCollisionError`). Nada é
    apagado automaticamente; a mensagem pede para inspecionar e mover a pasta.
- A pasta de preparação é criada de forma exclusiva (`mkdir` sem `exist_ok`), e cada `.npy` é aberto com
  `O_EXCL`.
- A escrita atômica de JSON e de texto (`write_text_atomic`) passou a usar um temporário exclusivo. Um temporário
  preexistente, seja symlink ou hard link, é recusado em vez de servir de caminho para a escrita.

**Regressões** (`tests/test_prepublication_fixes.py`):
- symlink e hard link, tanto em `.test_scores.partial/` quanto em `test_scores/`. O teste confirma que a entrada
  fica intacta byte a byte, que nenhum marcador é criado, que nenhuma linha é lida nem pontuada (`read_partitions`
  e `Pipeline.decision_function` são trocados por funções que falham se chamadas) e que o arquivo preexistente não
  é apagado. No fim, o fluxo normal roda numa pasta nova e grava os 8 arrays;
- o escritor atômico com symlink ou hard link no temporário.

**Prova:**
- numa cópia temporária com a correção revertida, **os 6 testes novos falham**;
- com a correção, passam.

## 2. Avisos do bundle: componentes efetivamente distribuídos

**Evidência**, gerada por `scripts/build_third_party_notices.py` e registrada em
`src/fni/third_party/plotly_bundle_inventory.json`:
- o bundle embutido é **idêntico byte a byte** ao arquivo publicado `plotly.js-dist-min@4.1.1/plotly.min.js`
  (SHA-256 `3b6e15d4…`);
- o build não minificado da mesma versão, `plotly.js-dist@4.1.1/plotly.js`, traz 384 comentários
  `// node_modules/…` do esbuild, que identificam **165 instâncias de pacote incorporadas**. Dependências do
  `package.json` que não aparecem ali não foram consideradas distribuídas;
- as versões vêm do `package-lock.json` na tag `v4.1.1`, e as 165 foram resolvidas. Licenças declaradas: MIT 131,
  BSD-3-Clause 21, ISC 12, Zlib 1.

**Procedência dos textos:**

| Fonte | Pacotes |
|---|---|
| Arquivo de licença no pacote npm da versão exata | 147 |
| GitHub, na tag da versão | 1 |
| GitHub, branch padrão (não fixado na versão) | 8 |
| Sem arquivo de licença publicado (pacote npm e repositório conferidos) | 9 |

Para os 9 sem arquivo, os avisos reproduzem a licença e o autor declarados no `package.json`, a frase de licença
do README da versão exata e o texto padrão MIT da SPDX.

**Consistência:**
- o mesmo texto está no gerador (`plotly_bundle_notices.txt`), nos 3 HTMLs regenerados e em
  `THIRD_PARTY_NOTICES.md`;
- o gerador se recusa a rodar se o bundle instalado não tiver o SHA-256 inventariado;
- os testes exigem o texto completo em cada HTML e conferem cada um dos 165 pacotes;
- o funcionamento offline foi preservado (nenhum `<script src>`);
- a única alteração em relação aos textos originais é a remoção de espaços no fim das linhas, declarada no
  cabeçalho.

**Lacunas restantes:**
1. **Minificado × não minificado:** que o `plotly.min.js` inclua os mesmos módulos que o build não minificado é
   uma inferência (mesma versão, mesma publicação). O arquivo minificado não tem comentários de módulo que provem
   isso.
2. **Lockfile × build publicado:** não há verificação independente de que o build do npm usou exatamente o
   lockfile da tag.
3. **Textos não fixados na versão:** 8 textos vêm da branch padrão do GitHub (`is-mobile`, `has-hover`,
   `array-bounds`, `is-svg-path`, `bitmap-sdf`, `color-rgba`, `color-id`, `array-normalize`).
4. **Sem arquivo de licença:** 9 pacotes não publicam arquivo de licença (`native-promise-only`, `pick-by-alias`,
   `abs-svg-path`, `svg-path-bounds`, `color-normalize`, `update-diff`, `gl-util`, `detect-kerning`,
   `font-measure`). O aviso de copyright exato desses autores não existe publicado; só a declaração deles.
   `abs-svg-path` e `update-diff` não têm nem frase no README.

Por essas lacunas, **não considero a publicação liberada**. A decisão sobre aceitar esse nível de evidência é sua.

## 3. Validação

| Execução | Resultado |
|---|---|
| Suíte completa nesta cópia, sem arquivos IBM | **258 passaram, 5 pulados** |
| Demo sintética numa pasta temporária | 5 saídas, com os avisos completos embutidos |
| `git diff --check`, incluindo os arquivos novos (marcados só temporariamente no índice e depois desmarcados) | limpo; corrigida a linha em branco extra no fim de `docs/DATA_SOURCE.md` |
| Artefatos congelados do laboratório (62 arquivos) | SHA-256 idênticos aos do início do dia |

Nenhum treino, avaliação real, reconstrução do índice ou alteração de resultados históricos. O CI Linux não foi
reexecutado.
