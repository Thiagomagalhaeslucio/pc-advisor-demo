# Security

## Garantias

- **Somente leitura**: PC Advisor nunca altera o sistema, arquivos ou configurações. A API só tem
  rotas `GET`; qualquer outro método responde 405. Não existe endpoint que mude estado.
- **Somente localhost**: o servidor escuda em `127.0.0.1` (fixo, não configurável).
- **Sem rede, sem telemetria**: nenhuma conexão de saída; a base de dados é local e versionada.
- **Comandos em allowlist**: só `lscpu`, `lspci -mm`, `lsblk -J -d ...` e
  `dmidecode -t memory`, com argv literal, sem shell, ambiente mínimo fixo, timeout e saída
  limitada. Nenhum parâmetro de requisição chega a um comando, caminho de arquivo ou `eval`.
- **Sem identificadores pessoais**: a coleta descarta hostname, usuário, números de série, UUID,
  MAC e IP. O relatório contém só modelos de peças. Há testes (inclusive com o perfil montado
  dos fixtures reais) que garantem isso.

## Ameaças e mitigações

| Ameaça | Mitigação |
|---|---|
| DNS rebinding (site malicioso que aponta um domínio para 127.0.0.1) | O `Host` precisa casar com `^(127\.0\.0\.1\|localhost)(:[0-9]{1,5})?$`; outro valor (inclusive vazio, `[::1]`, `evil.com`) recebe 403. |
| Requisição de outro site (CSRF / leitura cross-origin) | Se houver `Origin`, ele precisa ser exatamente `http://<Host>` (`null` e outras portas/hosts recebem 403). Não há CORS. Não há endpoints que alterem estado, então CSRF não tem o que alterar. |
| Injeção de comando | Comandos vêm de uma tabela fixa; nenhuma entrada externa é usada; `shell=False`. Parâmetros da API são validados (`scenario` é enumeração; `psu_watts` é inteiro 200-2000; os filtros `max_tier` e `gpu_vendor` são enumerações e `only_compatible` é booleano; valor fora disso dá 422). |
| Vazamento de identificadores | Coleta só lê modelo/fabricante; sem serial/UUID/hostname/usuário/MAC/IP. |
| XSS | A página usa só `textContent`; CSP `default-src 'self'` (sem script/estilo inline nem recursos externos). |
| Clickjacking / vazamento por referer | `X-Frame-Options: DENY`, CSP `frame-ancestors 'none'`, `Referrer-Policy: no-referrer`. |
| Cache de dados do PC | `Cache-Control: no-store`, `X-Content-Type-Options: nosniff`. |

### Qualquer porta local é aceita (decisão)

O `Host` e o `Origin` não são fixados à porta em que o servidor escuta; qualquer porta em
`127.0.0.1`/`localhost` é aceita. Isso é seguro aqui porque a regra principal é
`Origin == http://<Host>` (uma página em outra porta local, com `Origin` diferente do `Host` que
ela usa, não passa por engano em um pedido cross-origin), `Host` só aceita loopback, e a API é
somente leitura sem nenhuma ação que altere estado. Fixar a porta só traria proteção extra se
houvesse endpoints de escrita.

### Limitações conhecidas

- **Coleta por pedido**: `collect_profile()` executa os comandos da allowlist a cada pedido à
  `/api/report` que não esteja no cache. Existe um cache de 30 s em `api/app.py`, então no máximo
  uma coleta a cada 30 s. Os comandos são rápidos e somente leitura, mas não há limite de taxa
  além disso; outros processos do mesmo usuário já têm acesso local de qualquer forma.
- Respostas de erro 500 não passam pelo middleware de cabeçalhos em todos os casos; elas não
  contêm dados do PC.
- A base de dados pode estar desatualizada; a data aparece em todo relatório.

## Dependências (`pip-audit`)

As versões estão fixadas em `pyproject.toml`. Rode `pip-audit` (precisa de rede) antes de cada
release e ao atualizar a base/dependências: `.venv/bin/pip-audit`. Qualquer achado deve ser
corrigido (atualizando a versão fixada) ou registrado aqui com a justificativa.

Resultado mais recente (2026-11-22): `pip-audit` no venv do projeto não achou vulnerabilidades
conhecidas nas dependências (o próprio `pc-advisor` é ignorado por não estar no PyPI). Havia um
achado no `pip` do venv (PYSEC-2026-3721, corrigido na 26.2), que é ferramenta de instalação e não
dependência do app; foi resolvido com `pip install -U pip`.

## Reportar problemas

Abra uma issue privada com o mantenedor do repositório.
