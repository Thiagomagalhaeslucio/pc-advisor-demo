# Formato da base de dados (`data/`)

A base é um conjunto de arquivos JSON versionados no repositório. O app **nunca** busca nada na
internet: o que está aqui é tudo o que ele sabe. O loader (`src/pc_advisor/data/loader.py`) valida
tudo ao carregar e recusa a base inteira se algo estiver errado (`DatabaseError` com o nome do
arquivo e o id da peça/regra).

| Arquivo | Conteúdo | Modelo pydantic |
|---|---|---|
| `cpus.json` | processadores | `Cpu` |
| `gpus.json` | placas de vídeo | `Gpu` |
| `ram.json` | kits de memória | `Ram` |
| `storage.json` | SSDs | `Storage` |
| `motherboards.json` | placas-mãe | `Motherboard` |
| `psus.json` | fontes | `Psu` |
| `rules.json` | regras de compatibilidade/dependência | `Rule` |
| `meta.json` | data da base e fontes | `Meta` |

Uso no código:

```python
from pc_advisor.data.loader import DEFAULT_DATA_DIR, load_database

db = load_database(DEFAULT_DATA_DIR)  # Database
db.cpus["ryzen_5_5500"]  # Cpu
db.get("rx_6600")  # busca em qualquer categoria (ou None)
db.group("gpu")  # dict id -> Part da categoria
db.rules  # list[Rule], na ordem do arquivo
db.updated  # datetime.date (de meta.json)
```

`DEFAULT_DATA_DIR` é `<raiz do repo>/data`, calculado a partir de `Path(__file__)` do loader
(funciona com checkout do código ou `pip install -e`). Uma instalação empacotada precisa passar o
próprio diretório para `load_database`.

## Regras gerais

- Todo arquivo de peças é uma **lista JSON** de objetos.
- Campos desconhecidos são recusados (`extra="forbid"`), inclusive em regras e condições.
- Tipos são **estritos** (sem conversão): `"55"` não é número, `"yes"` não é booleano, `65.0` não
  é inteiro. A única exceção é `meta.json` `updated`, que precisa ser texto ISO `"AAAA-MM-DD"`.
- `id`: `^[a-z0-9_]+$`, **único em toda a base** (não só no arquivo). As regras citam peças só
  pelo id.
- Nenhum valor é "executado": regras são registros comparados pelo motor (sem `eval`/`exec`).

## Campos comuns a todas as peças (`Part`)

| Campo | Tipo | Significado |
|---|---|---|
| `id` | str | identificador estável (ex.: `ryzen_7_5700x3d`) |
| `name` | str | nome exibido |
| `perf_score` | int 0–100 | desempenho **relativo dentro da mesma categoria** (ver abaixo) |
| `price_tier` | `"$"`, `"$$"`, `"$$$"` | faixa de preço relativa dentro da categoria (sem preço real) |
| `tags` | lista de tags | vocabulário fixo, abaixo |
| `aliases` | lista de str (opcional) | trechos em minúsculas para reconhecer a peça no nome detectado |

Tags permitidas (outra palavra = erro): `baseline` (a peça atual do usuário ou referência
genérica), `budget`, `mainstream`, `high_end`, `gaming`, `productivity`, `longevity`, `x3d`,
`ray_tracing`, `efficient`.

`aliases`: comparação sem diferenciar maiúsculas, por substring. Como `"ryzen 5 5600"` também está
dentro de `"ryzen 5 5600x"`, quem fizer a correspondência deve escolher **o alias mais longo** que
casar. Para GPUs o `lspci` costuma listar várias (`Navi 23 [Radeon RX 6600/6600 XT/6600M]`): a
correspondência é heurística e deve ser tratada como incerta.
Motor (`engine/matching.py`): por segurança compara por **igualdade** do nome/alias normalizado (sem marca nem "N-Core Processor"), não por substring; nome com `/` ou `[`, sem par ou com dois pares = peça desconhecida.

## Campos por categoria

**`Cpu`** — `socket` (`"AM4"`/`"AM5"`), `cores`, `threads`, `tdp_w` (TDP oficial em W),
`ram_types` (lista: `["DDR4"]` ou `["DDR5"]`), `pcie_gen` (3–5, PCIe da CPU), `cooler_included`
(`true`/`false`/`null` = não verificado), `min_bios` (nota de BIOS genérica; hoje `null` em todas —
a versão mínima **depende da placa** e fica em `Motherboard.cpu_support`), `mt_score` (0–100,
desempenho multi-thread relativo; útil para trabalho/edição).

**`Gpu`** — `vendor` (`"amd"`/`"nvidia"`), `tdp_w` (potência típica da placa), `vram_gb`,
`min_psu_w` (fonte mínima recomendada/exigida pelo fabricante para o sistema inteiro; já inclui a
folga).

**`Ram`** — `ram_type` (`"DDR4"`/`"DDR5"`), `capacity_gb` (total do kit), `modules` (número de
pentes), `speed_mts` (MT/s).

**`Storage`** — `interface` (`"nvme"`/`"sata"`), `pcie_gen` (obrigatório em NVMe, `null` em SATA),
`capacity_gb`.

**`Motherboard`** — `socket`, `chipset`, `vrm` (`"weak"`/`"ok"`/`"strong"`), `ram_type`,
`ram_slots`, `max_ram_gb` (ou `null`), `max_cpu_tdp_w` (limite publicado pelo fabricante, ou
`null` se não publicado), `m2_pcie_gen` (melhor slot M.2, ou `null`), `cpu_support`: objeto
`{id_da_cpu: "versão mínima da BIOS"}` copiado da lista oficial do fabricante, **ou `null`** quando
essa lista não foi curada. As chaves precisam ser ids de CPUs existentes **do mesmo soquete**.
Uma lista não nula precisa ser **completa**: deve conter **toda** CPU da base com o mesmo soquete
da placa (o loader recusa a base e cita a placa e a CPU faltante), porque `cpu_not_in_support_list`
trata "fora da lista" como blocker. Se a lista oficial do fabricante não traz uma CPU da base, ela
de fato não é suportada: então não adicione essa placa com lista, ou deixe `cpu_support: null`.

**`Psu`** — `watts`, `efficiency` (`"80+ Bronze"`/`"80+ Gold"`).

Para aceitar um soquete, tipo de RAM ou eficiência novos, edite o `Literal` correspondente no
loader (`Socket`, `RamType`...) e adicione um teste.

## Como o `perf_score` foi obtido (base de 2026-11-20)

Não é benchmark medido pelo app. É um número curado a partir de resultados públicos, com o melhor
item da categoria valendo 100 e os outros proporcionais (arredondados). Diferenças menores que
~3 pontos devem ser tratadas como empate.

- **CPU `perf_score` (jogos)**: Ryzen 7 7800X3D = 100. Encadeamento de médias de jogos em 1080p
  de reviews: 5800X3D ≈ 16% abaixo do 7800X3D (→ 86); 5800X3D ≈ 5–6% acima do 5700X3D (→ 81);
  5800X3D ≈ 4–8% acima do 7600 (→ 80); 5700X3D ≈ 24% acima do 5600X (PC Gamer, → 65); 5600 ≈ 2–3%
  abaixo do 5600X (→ 63); 5700X ≈ 5600X em jogos (→ 66); 5600 ≈ 12–18% acima do 5500 (Sportskeeda,
  Tom's Hardware, → 55). Fontes: Tom's Hardware, Gamers Nexus, PC Gamer, TechSpot e agregadores.
- **CPU `mt_score` (multi-thread)**: PassMark CPU Mark (multi-thread) consultado em 2026-11-20,
  normalizado pelo 7800X3D (34 280 = 100): 5500 19 245, 5600 21 489, 5600X 21 820, 5700X 26 536,
  5700X3D 26 308, 5800X3D 28 290, 7600 26 965.
- **GPU**: RX 7800 XT = 100. Encadeamento de médias de rasterização: RX 7600 ≈ 26,6% acima da
  RX 6600 (3DCenter); RTX 4060 ≈ 2–3% acima da RX 7600 (3DCenter, TechSpot); RX 6600 ≈ 2–4% abaixo
  da RTX 3060 (Tom's Hardware); RX 6700 XT ≈ 16% acima da RTX 4060 (KitGuru); RX 7700 XT ≈ 15–24%
  acima da RX 6700 XT (Gamers Nexus, usado 20%); RX 7800 XT ≈ 16–17% acima da RX 7700 XT (Gamers
  Nexus, TechSpot); RX 7800 XT ≈ 3–9% acima da RTX 4070 em raster (Gamers Nexus, Digital Trends).
  Com ray tracing a RTX 4070 fica à frente (tag `ray_tracing`). O G3D Mark do PassMark foi
  consultado mas **não** usado, porque inverte posições que os testes em jogos mostram.
- **RAM, SSD, fonte e placa-mãe**: não há "desempenho" único; é uma escala ordinal curada:
  RAM = capacidade primeiro, depois velocidade/geração; SSD = interface/geração e capacidade;
  fonte = potência e eficiência; placa-mãe = qualidade de VRM e plataforma (AM5 > B550 > B450 de
  entrada). Serve para ordenar opções da mesma categoria, não para estimar FPS.

## Regras (`rules.json`)

```json
{
  "id": "cpu_vs_weak_vrm",
  "applies_to": "cpu",
  "when": [
    {"left": "candidate.socket", "op": "eq", "right": "board.socket"},
    {"left": "board.vrm", "op": "eq", "value": "weak"}
  ],
  "requires": [{"left": "candidate.tdp_w", "op": "le", "value": 65}],
  "kind": "motherboard",
  "severity": "warn",
  "message_pt": "A {board.name} tem VRM fraco... O {candidate.name} ({candidate.tdp_w} W)...",
  "suggest": ["msi_mag_b550_tomahawk"]
}
```

| Campo | Significado |
|---|---|
| `id` | único entre as regras |
| `applies_to` | categoria da peça avaliada (`cpu`, `gpu`, `ram`, `storage`, `motherboard`, `psu`) |
| `when` | condições (todas) para a regra valer; lista vazia = sempre vale |
| `requires` | condições (todas) que precisam ser verdadeiras para **não** haver dependência |
| `kind` | área da dependência: `bios`, `motherboard`, `psu`, `ram`, `cooler` (mesmo conjunto do `Dependency.kind` do motor). Quando a peça avaliada é uma placa e o problema é o processador atual, usa-se `motherboard` (a compatibilidade placa↔CPU) e a mensagem/`suggest` dizem qual CPU trocar; não existe `kind: "cpu"` |
| `severity` | `info`, `warn` ou `blocker` (não funciona sem resolver) |
| `message_pt` | texto em português mostrado ao usuário, com marcadores (abaixo) |
| `suggest` | ids de peças que resolvem a dependência (opcional; precisam existir) |

### Objetos dos caminhos

Um caminho é sempre `objeto.campo`, e o campo precisa existir no modelo do objeto:

| Objeto | O que é | Modelo |
|---|---|---|
| `candidate` | a peça sendo avaliada como upgrade | o modelo de `applies_to` |
| `cpu` | CPU atual do usuário, encontrada na base | `Cpu` |
| `gpu` | GPU atual do usuário, encontrada na base | `Gpu` |
| `board` | placa-mãe atual do usuário, encontrada na base | `Motherboard` |
| `user` | valores digitados no app | `UserContext` (`psu_watts`) |

Se a peça atual não foi encontrada na base, o objeto é "desconhecido" e **todos** os seus campos
valem `null`.
Com várias GPUs detectadas, `gpu` só é conhecido se exatamente uma peça da base for reconhecida; se `board` for desconhecido e alguma regra da categoria do candidato usar `board`, o motor acrescenta um `motherboard` info "Não conheço essa placa-mãe".

### Condições

Forma: `{"left": caminho, "op": operador, "right": caminho}` **ou**
`{"left": caminho, "op": operador, "value": literal}` (exatamente um dos dois). `is_null` e
`not_null` não levam nem `right` nem `value`. `value: null` é recusado (use `is_null`).

| `op` | Tipos aceitos (checados ao carregar) | Verdadeiro quando |
|---|---|---|
| `eq`, `ne` | dois escalares do mesmo tipo (texto, número, booleano) e, se um lado tiver opções fixas, os dois lados com **o mesmo conjunto de opções** | iguais / diferentes |
| `lt`, `le`, `gt`, `ge` | dois números | `<`, `<=`, `>`, `>=` |
| `in`, `not_in` | esquerda escalar; direita campo lista/objeto cujos itens/chaves têm o mesmo tipo e as mesmas opções da esquerda, **ou** lista literal não vazia | esquerda é item da lista **ou chave** do objeto (ex.: `candidate.id in board.cpu_support`) |
| `contains`, `not_contains` | esquerda campo lista (ex.: `tags`); direita escalar do tipo/opções dos itens | a lista contém / não contém o valor |
| `is_null`, `not_null` | qualquer campo | o valor é / não é `null` (inclui objeto desconhecido) |

Também é checado ao carregar: todo literal (em `eq`/`ne`, em cada item de `in`/`not_in` e em
`contains`/`not_contains`) precisa ter o tipo certo e estar nas opções fixas do campo
(`board.vrm` só aceita `weak`/`ok`/`strong`; `candidate.tags contains "gamng"` é recusado;
`board.vrm eq candidate.socket` é recusado porque os conjuntos de opções diferem), e literais em campos `id` (`{"left": "board.id", "op": "eq", "value":
"asrock_b450m_hdv_r40"}`) precisam ser ids existentes da categoria certa.

### Avaliação (o que o motor deve fazer)

Cada condição dá **verdadeiro**, **falso** ou **desconhecido**. Ela é desconhecida quando algum dos
lados (fora `is_null`/`not_null`) é `null`.

1. A regra só é considerada se a categoria do candidato for `applies_to`.
2. `when`: se alguma condição for falsa **ou** desconhecida, a regra não se aplica (nada é emitido).
3. `requires` vazio: a regra é um **aviso** e é emitida sempre que `when` passar.
4. `requires` com itens: se alguma for **falsa**, emite a dependência. Se nenhuma for falsa mas
   alguma for desconhecida, não emite (não dá para afirmar; o motor pode explicar a falta de dado
   por conta própria). Todas verdadeiras: nada a emitir.
5. Emitir = produzir `kind`, `severity`, `message_pt` renderizada e `suggest`.

### Marcadores em `message_pt`

`{objeto.campo}` é trocado pelo valor do campo (só campos escalares; validado ao carregar). Valor
`null` vira `?`. Marcador especial: `{min_bios}` = `board.cpu_support[candidate.id]` em regras
de `cpu`, ou `candidate.cpu_support[cpu.id]` em regras de `motherboard` (BIOS mínima da placa
candidata para a CPU atual); se o objeto for desconhecido, `cpu_support` for `null` ou não tiver essa chave, vira `?`
(na base atual ele só aparece em `cpu_needs_bios` e `board_needs_bios_for_current_cpu`, cujos `when` já garantem que a chave existe).
Qualquer outro marcador é recusado. A troca deve ser feita por substituição simples
(regex sobre `{...}`), **nunca** com `str.format`, que permite acessar atributos.

### Regras atuais

| id | Para | Resumo |
|---|---|---|
| `cpu_am5_needs_new_board` | cpu | CPU AM5 em placa não-AM5 → `motherboard` blocker (sugere B650) |
| `cpu_am5_needs_ddr5` | cpu | CPU AM5 com memória atual DDR4 → `ram` blocker (sugere DDR5) |
| `cpu_am4_needs_am4_board` | cpu | CPU AM4 em placa não-AM4 → `motherboard` blocker |
| `cpu_not_in_support_list` | cpu | mesma plataforma, mas fora da lista oficial da placa → blocker |
| `cpu_needs_bios` | cpu | está na lista → `bios` warn com a versão mínima `{min_bios}` |
| `cpu_support_unverified` | cpu | placa sem lista curada → `bios` info "confira no fabricante" |
| `cpu_exceeds_board_tdp` | cpu | TDP acima do limite publicado da placa → blocker |
| `cpu_vs_weak_vrm` | cpu | placa com VRM fraco e CPU acima de 65 W → `motherboard` warn (sugere B550) |
| `cpu_no_cooler` | cpu | CPU sem cooler na caixa → `cooler` info |
| `ram_type_matches_board` | ram | DDR do kit ≠ DDR da placa → blocker |
| `ram_modules_fit_board` | ram | mais pentes que slots → blocker |
| `ram_capacity_fits_board` | ram | acima do máximo da placa → blocker |
| `gpu_psu_headroom` | gpu | fonte informada abaixo de `min_psu_w` → `psu` warn |
| `gpu_psu_unknown` | gpu | fonte não informada → `psu` info com a potência recomendada |
| `storage_pcie_gen_vs_board` | storage | SSD de geração acima do slot M.2 → info (funciona mais lento) |
| `psu_covers_current_gpu` | psu | fonte candidata abaixo do recomendado para a GPU atual → warn |
| `board_ram_type_vs_current` | motherboard | placa nova com outra DDR → `ram` blocker |
| `board_cpu_support_unverified` | motherboard | placa candidata sem lista curada (`cpu_support` nulo) → `bios` info "confira o fabricante antes de comprar" |
| `board_needs_bios_for_current_cpu` | motherboard | lista da placa candidata traz a CPU atual → `bios` warn com a BIOS mínima `{min_bios}` |
| `board_socket_vs_current_cpu_am5` | motherboard | placa AM5 com CPU atual de outro soquete → `motherboard` blocker (sugere Ryzen 5 7600) |
| `board_socket_vs_current_cpu_am4` | motherboard | placa AM4 com CPU atual de outro soquete → `motherboard` blocker (sugere Ryzen 5 5600) |

Exemplo com o PC do usuário (5500 + B450M-HDV R4.0) e candidato 5700X3D: passam
`cpu_needs_bios` ("a partir da BIOS P10.01"), `cpu_vs_weak_vrm` (105 W > 65 W) e `cpu_no_cooler`.
Com o 7600: `cpu_am5_needs_new_board` e `cpu_am5_needs_ddr5` (ambos blocker). Candidata placa
B650 Tomahawk (AM5) com o 5500 atual: `board_socket_vs_current_cpu_am5` e
`board_ram_type_vs_current` (ambos blocker). Candidata B550 Tomahawk: nenhum blocker.

`suggest` é uma lista fixa por regra; quando a sugestão depende do soquete, crie uma regra por
soquete com `when` no soquete (como os pares `cpu_am5_*`/`cpu_am4_*` e `board_socket_*`).

## Como adicionar uma peça

1. Pesquise a especificação em fonte pública confiável (página do fabricante; reviews como
   TechPowerUp, Tom's Hardware, Gamers Nexus). Se não der para confirmar um valor, use `null`
   quando o campo permite, ou **não adicione a peça**. Não chute.
2. Acrescente o objeto ao arquivo da categoria com um `id` novo e todos os campos obrigatórios.
3. Calcule o `perf_score` pelo mesmo método da categoria (acima), relativo às peças existentes.
4. Para uma CPU nova, atualize `cpu_support` de **todas** as placas do mesmo soquete que tenham
   lista (o loader exige lista completa); se não der para conferir a lista oficial de uma placa,
   troque o `cpu_support` dela para `null`.
5. Rode `.venv/bin/python -m pytest` — o loader aponta arquivo e id se algo estiver errado.

## Aliases e reconhecimento da peça detectada

`match_part` (`src/pc_advisor/engine/matching.py`) compara o nome detectado (lscpu, lspci, DMI,
lsblk) com `name` e `aliases` de cada peça **por igualdade** depois de normalizar (minúsculas,
espaços colapsados, sem marcas como "AMD"/"ASRock"/"Radeon" e sem "N-Core Processor"). Não há
busca parcial. Por isso:

- Para reconhecer um disco, copie o texto exato que o `lsblk` mostra (ex.: `"Lexar SSD NM620 1TB"`
  vira o alias `"lexar ssd nm620 1tb"`).
- Não cadastre alias sem a revisão/sufixo que diferencia modelos (ex.: `b450m-hdv` sem `r4.0`
  casaria revisões com suporte de BIOS diferente). Na dúvida, deixe a peça "desconhecida".
- Um alias que case com mais de uma peça faz o resultado virar "desconhecido" (ambíguo).
- Adicione um caso em `tests/unit/test_matching.py` para todo alias novo.

## Como adicionar uma regra

1. Escreva o caso no teste do motor de regras primeiro (com o PC do usuário como exemplo).
2. Acrescente a regra em `rules.json` usando só os objetos, campos e operadores acima. Se precisar
   de um dado novo, adicione o campo ao modelo da peça (e a todas as peças) em vez de inventar
   operador.
3. Escreva `message_pt` em português claro, dizendo **o que** mais precisa trocar e **por quê**.
4. Rode os testes.

## Procedimento de atualização

1. Revise preços relativos (`price_tier`), peças novas e listas de suporte de BIOS.
2. Refaça os encadeamentos do `perf_score` se entrar uma peça mais forte que a referência (100):
   reescale a categoria inteira.
3. Atualize `meta.json`: `updated` (AAAA-MM-DD) e `sources`. O relatório mostra essa data ao
   usuário, para não passar base velha como verdade.
4. Rode ruff e pytest e faça um commit só com a atualização da base.
