# Arquitetura

PC Advisor é um app local e somente leitura: lê o hardware desta máquina, compara com uma base de
dados versionada e mostra recomendações numa página servida em `127.0.0.1`.

## Camadas

```
runner  ->  collect  ->  HardwareProfile  ->  engine  ->  Report  ->  api  ->  web (static)
                                               ^
                                       data/ (JSON) via data.loader
```

| Camada | Código | Responsabilidade |
|---|---|---|
| Runner | `src/pc_advisor/runner.py` | Único ponto que executa comandos. Allowlist fixa (`lscpu`, `lspci -mm`, `lsblk -J ...`, `dmidecode -t memory`), sem shell, ambiente mínimo, timeout, saída limitada. Falha vira `None`. |
| Coleta | `src/pc_advisor/collect/` | Parsers puros por componente (cpu, gpu, memory, storage, board) + `collect_profile()`. Lê também `/proc/meminfo` e `/sys/class/dmi/id` (só modelo/fabricante da placa). O que não puder ser lido fica `None` e entra em `profile.missing`. Nunca coleta hostname, usuário, seriais, UUID, MAC ou IP. |
| Modelos | `src/pc_advisor/models.py` | `HardwareProfile` (pydantic): o contrato entre coleta e motor. |
| Base | `data/*.json`, `src/pc_advisor/data/loader.py` | Peças e regras. O loader valida tudo (estrito) e recusa a base inteira se algo estiver errado. Formato em `docs/data-format.md`. |
| Motor | `src/pc_advisor/engine/` | `matching` (nome detectado -> peça, só por igualdade), `rules` (`resolve_dependencies`: o que mais precisa mudar para uma peça candidata funcionar), `bottlenecks` (avisos só com dado comprovado), `recommend` (`build_report`: melhor agora, para durar anos, alternativas, por cenário). |
| API | `src/pc_advisor/api/` | FastAPI só com GET: `/`, `/app.js`, `/style.css`, `/api/health`, `/api/report`. Middleware valida Host/Origin e adiciona cabeçalhos de segurança. O perfil coletado é reutilizado por 30 s. |
| Web | `src/pc_advisor/api/static/` | HTML/JS/CSS sem dependências externas; todo texto vem por `textContent`. |

## Fluxo de dados de um pedido

1. O navegador faz `GET /api/report?scenario=gaming&psu_watts=550`.
2. O middleware confere `Host` (só `127.0.0.1`/`localhost`) e `Origin` (se houver, igual a
   `http://<Host>`); senão responde 403.
3. `collect_profile()` (ou o cache de 30 s) roda os comandos da allowlist, interpreta a saída e
   devolve um `HardwareProfile`.
4. `build_report(profile, db, scenario, psu_watts)` reconhece cada peça atual na base, escolhe
   candidatas por pontuação do cenário e anexa as dependências de cada opção (BIOS, VRM, soquete,
   tipo de RAM, fonte, cooler). Peça desconhecida = nota "peça desconhecida" e nenhuma opção.
   Filtros opcionais (`max_tier`, `gpu_vendor`, `only_compatible`) valem para todas as candidatas
   antes de escolher melhor/durar/alternativas; se nada sobra, a nota diz "Nenhuma opção atende
   aos filtros escolhidos."
5. A resposta (`Report`) é JSON; a página o desenha. A data da base (`db_updated`) é sempre mostrada.

## Princípios

- **Sem chute**: dado desconhecido é `None` e nunca vira afirmação (ex.: canais de memória não
  verificados não geram aviso de canal único; GPU com vários modelos no mesmo id é sinalizada).
- **Somente leitura e sem rede**: nada é escrito, enviado ou buscado. Ver `SECURITY.md`.
- **Dados fora do código**: peças e regras são JSON validado; o motor não usa `eval`.
