# PC Advisor

Programa local que olha o hardware do seu PC e sugere quais peças vale a pena trocar. O ponto principal é que ele também diz o que precisa mudar junto: se a placa-mãe aguenta o processador novo, se precisa atualizar a BIOS, se a fonte dá conta da placa de vídeo, se a memória é do tipo certo.

Eu fiz porque toda vez que pensava em fazer upgrade acabava com dez abas abertas conferindo compatibilidade. A ideia foi juntar isso num lugar só, sem depender de internet e sem mandar nada do meu PC pra lugar nenhum.

![Recomendação de placa de vídeo](docs/prints/principal.png)

Os prints são do modo demonstração (`--demo`), que usa um PC inventado em vez de ler a sua máquina.

![Recomendação de placa-mãe](docs/prints/placa-mae.png)

## O que ele faz

- Lê CPU, placa de vídeo, memória, discos e placa-mãe usando só comandos de leitura do Linux (`lscpu`, `lspci`, `lsblk`, `dmidecode` e arquivos de `/proc` e `/sys`).
- Compara com uma base de peças em JSON e monta recomendações por componente, para três usos: jogos, trabalho e edição de vídeo.
- Mostra o ganho esperado em cada troca e o que precisa vir junto (BIOS, VRM da placa, soquete, tipo de RAM, potência da fonte).
- Aceita filtros: orçamento máximo, marca da placa de vídeo e "só upgrades sem troca em cadeia".
- Tem uma visualização 3D do gabinete com as peças separáveis.

## Decisões que valem comentar

- **Só leitura.** O app não escreve nada, só responde GET, e só sobe em `127.0.0.1`. A porta não é configurável de propósito.
- **Nada que identifique a máquina.** Não coleta hostname, usuário, serial, UUID, MAC nem IP. Os modelos de dados proíbem campos extras.
- **Não afirma o que não sabe.** Se um dado não pôde ser lido (por exemplo, pentes de memória sem root), ele vai para a lista `missing` e o relatório avisa. Peça que não está na base aparece como "desconhecida" em vez de receber uma nota chutada.
- **Um único ponto executa comandos.** `runner.py` tem uma allowlist e nunca usa shell.
- **Base versionada.** Os dados ficam em `data/*.json`, o app nunca baixa nada. O formato está em [docs/data-format.md](docs/data-format.md).

## Arquitetura

```
runner -> collect -> HardwareProfile -> engine -> Report -> api -> web
```

Detalhes em [docs/architecture.md](docs/architecture.md). Ameaças consideradas em [SECURITY.md](SECURITY.md).

Stack: Python 3.12+, FastAPI, Pydantic, front em HTML/JS/CSS puro (sem dependência externa) e Three.js para o 3D. Testes com pytest e lint com ruff.

## Instalar

Requer Python 3.12+ (testado com 3.14).

```sh
python3 -m venv .venv
.venv/bin/pip install -e ".[dev]"
```

## Rodar

```sh
.venv/bin/python -m pc_advisor
```

Para ver sem ler o seu PC, use `.venv/bin/python -m pc_advisor --demo`.

Abra <http://127.0.0.1:8000>. Escolha o cenário (jogos, trabalho, edição de vídeo) e, se quiser,
informe a potência da sua fonte (200 a 2000 W): ela não é detectável. Também dá para filtrar as
opções por orçamento máximo ($, $$, $$$), marca da placa de vídeo (AMD ou NVIDIA) e "só sem trocas
em cadeia" (descarta opções que exigem trocar outra peça). Pare com Ctrl+C.

Sem root, alguns dados não são lidos (por exemplo, pentes de memória via `dmidecode`); o relatório
diz o que ficou de fora e não faz afirmações sobre o que não pôde verificar.

## Atualizar a base de dados

A base está em `data/*.json` e é versionada; o app nunca baixa nada. Para adicionar peças ou
regras e refazer as notas de desempenho, veja [docs/data-format.md](docs/data-format.md)
(procedimento de atualização no fim). Sempre atualize `data/meta.json` (`updated`).

## Testes e qualidade

```sh
.venv/bin/pytest
.venv/bin/ruff check . && .venv/bin/ruff format --check .
.venv/bin/pip-audit        # precisa de rede
```

## Documentação

- [docs/architecture.md](docs/architecture.md): camadas e fluxo de dados
- [docs/data-format.md](docs/data-format.md): formato da base, como adicionar peça/regra
- [SECURITY.md](SECURITY.md): ameaças e garantias

## Testes

```sh
.venv/bin/pytest
.venv/bin/ruff check .
```

São 220 testes, a maioria sobre os parsers de comandos (com saídas de exemplo em `tests/fixtures`) e sobre as regras de compatibilidade.

## Créditos

Os modelos 3D são de terceiros, com licença livre. Veja [CREDITS.md](CREDITS.md).
