# Zabbix Report Automation

[![CI](https://github.com/RaimundoRJS/zabbix_report_automation/actions/workflows/ci.yml/badge.svg)](https://github.com/RaimundoRJS/zabbix_report_automation/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/Python-3.10+-3776AB?style=flat-square&logo=python&logoColor=white)
![Zabbix](https://img.shields.io/badge/Zabbix-5.x–7.x-D40000?style=flat-square&logo=zabbix&logoColor=white)
![Playwright](https://img.shields.io/badge/Playwright-Chromium_headless-2EAD33?style=flat-square&logo=playwright&logoColor=white)
![Docker](https://img.shields.io/badge/Docker-Compose_v2-2496ED?style=flat-square&logo=docker&logoColor=white)
![Ansible](https://img.shields.io/badge/Ansible-IaC-EE0000?style=flat-square&logo=ansible&logoColor=white)
![Status](https://img.shields.io/badge/Ambiente-Produção_24%2F7-2EA44F?style=flat-square)

Automação em Python que captura dashboards e gráficos do **Zabbix**, gera um **relatório em PDF por cliente** e o envia por **e-mail** para cada empresa parceira, toda segunda às 09:00.

Não exige plugins nem alterações no servidor Zabbix: um navegador headless (Playwright/Chromium) acessa a interface web, o PDF é montado com `fpdf2` e o envio usa `smtplib`.

---

## Problema resolvido

Consolidar manualmente, toda semana, os dashboards e gráficos de monitoramento de cada cliente consome horas da equipe de NOC e abre margem para inconsistências (períodos diferentes, gráficos esquecidos, e-mail enviado ao cliente errado).

Este serviço elimina esse trabalho executando de forma autônoma em servidor Linux:

- **Redução de esforço operacional:** substitui a captura manual de telas e a montagem do PDF por um fluxo determinístico.
- **Padronização:** cada cliente recebe o mesmo formato de relatório, no mesmo dia e horário, com o mesmo período.
- **Isolamento por cliente:** cada PDF vai **somente** para os e-mails daquele cliente; uma falha num cliente não interrompe os demais.
- **Rastreabilidade e observabilidade:** log rotativo de cada envio/erro e heartbeat opcional para o próprio Zabbix alertar se o relatório falhar ou não rodar.

## Como funciona

1. Faz login no Zabbix (uma vez por execução).
2. Para cada cliente de `clients.json`: abre o dashboard e/ou os gráficos do host com o período de 7 dias na URL (`from=now-7d&to=now`), espera a renderização, captura as imagens e gera `output/AAAA-MM-DD/relatorio_<cliente>.pdf` (capa, dashboards e gráficos individuais, 3 por página).
3. Envia o PDF **somente** para os e-mails desse cliente, com assunto e corpo personalizados com o nome da empresa.
4. Se um cliente falhar (captura ou envio), registra o erro no log e **continua com os próximos**. No fim grava um resumo e termina com código 1 se houve falha.
5. *(Opcional)* Envia ao Zabbix, via protocolo **Trapper**, o status, a duração e o último erro da execução (veja [Monitoramento de saúde](#monitoramento-de-saúde-heartbeat-via-zabbix-trapper)).

## Estrutura

```
zabbix_report_agent.py      # script principal
heartbeat.py                # cliente Zabbix Trapper (heartbeat / dead man's switch)
install.sh                  # instalador nativo + agendamento no cron
requirements.txt            # dependências Python (versões mínimas)
requirements-lock.txt       # versões exatas testadas (opcional)
requirements-dev.txt        # pytest, pytest-cov e ruff
pyproject.toml              # configuração do pytest e do ruff
Dockerfile                  # imagem enxuta, usuário não-root, Chromium incluso
docker-compose.yml          # execução efêmera do job via Docker
.github/workflows/ci.yml    # CI: ruff, pytest, ansible-lint e build Docker
deploy/ansible/             # deploy IaC (Docker + systemd timer)
tests/                      # testes unitários (pytest + unittest.mock)
.env.example                # modelo das credenciais/parâmetros globais
clients.example.json        # modelo da lista de clientes
.env                        # credenciais reais      (NÃO versionar)
clients.json                # clientes reais         (NÃO versionar)
output/AAAA-MM-DD/          # PDFs gerados
logs/                       # zabbix_report.log e cron.log
```

## Instalação

Há três formas de implantar, da mais simples à mais automatizada.

### Opção A — Instalação nativa (`install.sh`)

Requisitos: Ubuntu/Debian com acesso à internet, Python 3.10+, acesso HTTPS ao Zabbix e a um servidor SMTP.

```bash
git clone https://github.com/RaimundoRJS/zabbix_report_automation.git
cd zabbix_report_automation
./install.sh
```

O `install.sh` (pode ser executado várias vezes):

1. atualiza os pacotes do sistema (`apt update && upgrade`);
2. instala `python3`, `python3-venv`, `pip`, `cron` e as bibliotecas do Chromium (`libnss3`, `libgbm1`, etc.);
3. cria o `venv` e instala o `requirements.txt`;
4. executa `playwright install chromium --with-deps` (se rodar sem root, instala as libs via `sudo` e o navegador para o seu usuário);
5. cria `.env` e `clients.json` a partir dos exemplos (com `chmod 600`), além de `logs/` e `output/`;
6. cria no crontab **toda segunda às 09:00**, gravando a saída em `logs/cron.log`.

Opções: `--no-cron` (não agenda) e `--no-deps` (não usa apt/sudo).

> Execute o `install.sh` com o **usuário que vai rodar o relatório**: o crontab e o Chromium ficam associados a ele. Evite alternar entre root e usuário comum no mesmo diretório (gera erros de permissão em `output/` e `.env`).

Para recriar apenas o venv com as versões exatas testadas: `pip install -r requirements-lock.txt`.

### Opção B — Docker Compose

A imagem (`python:3.12-slim-bookworm`) já traz o Chromium do Playwright, roda com usuário **não-root** (`appuser`, UID 1000), não contém credenciais (`.env` e `clients.json` ficam fora da imagem via `.dockerignore`) e o container sobe com `no-new-privileges`.

```bash
cp .env.example .env               # edite as credenciais
cp clients.example.json clients.json   # edite os clientes
mkdir -p output logs
sudo chown 1000:1000 output logs clients.json   # UID do appuser no container

docker compose build
docker compose run --rm zabbix-report            # todos os clientes
docker compose run --rm zabbix-report python zabbix_report_agent.py cliente_a
```

Agendamento com o cron do host:

```cron
0 9 * * 1 cd /opt/zabbix_report_automation && docker compose run --rm zabbix-report >> logs/docker-cron.log 2>&1
```

### Opção C — Deploy automatizado com Ansible (IaC)

A pasta [`deploy/ansible/`](deploy/ansible) provisiona tudo em servidores Ubuntu (22.04/24.04) e Debian (12/13): instala o Docker pelo repositório oficial, clona o repositório, renderiza `.env` e `clients.json`, constrói a imagem e agenda a execução com **systemd timer**.

```bash
cd deploy/ansible
cp inventory.ini.example inventory.ini        # ajuste host/IP (inventory.ini não é versionado)

# Criptografe as senhas com Ansible Vault e cole o bloco gerado em group_vars/all.yml
ansible-vault encrypt_string 'SENHA_REAL_ZABBIX' --name 'zabbix_password'
ansible-vault encrypt_string 'SENHA_REAL_SMTP'   --name 'smtp_password'

ansible-playbook deploy.yml --syntax-check
ansible-playbook deploy.yml --check --diff --ask-vault-pass   # dry-run
ansible-playbook deploy.yml --ask-vault-pass                  # deploy real
```

Os clientes são definidos em `report_clients` (`group_vars/all.yml`), no mesmo formato de `clients.example.json`.

Diferenciais do playbook:

- **Idempotência real:** reexecutar não reconstrói a imagem nem reinicia serviços sem mudança no código ou nos templates.
- **Segurança de segredos:** `.env` gerado com `mode 0600`, tarefas sensíveis com `no_log: true` e suporte a Ansible Vault.
- **Alinhamento de permissões:** `output/`, `logs/` e `clients.json` provisionados com UID 1000, evitando falhas de escrita/leitura do container não-root.
- **Resiliência de agendamento:** `systemd timer` com `Persistent=true` (se o servidor estiver desligado no horário, executa ao voltar) e logs no `journalctl`.

Verificação no servidor:

```bash
systemctl list-timers --all | grep zabbix-report    # próximo disparo
sudo systemctl start zabbix-report.service          # execução manual imediata
journalctl -u zabbix-report.service -n 50 --no-pager
```

## Configuração

### 1. Credenciais e parâmetros globais — `.env`

```bash
nano .env      # modelo: .env.example
```

| Variável | Descrição |
|---|---|
| `ZABBIX_BASE_URL` | URL base, ex.: `https://zabbix.exemplo.com.br/zabbix` |
| `ZABBIX_USER` / `ZABBIX_PASSWORD` | Usuário e senha do Zabbix (use um usuário **somente leitura**) |
| `ZABBIX_VERIFY_TLS` | Valida o certificado do Zabbix (`true`/`false`) |
| `CLIENTS_FILE` | Arquivo de clientes (padrão `./clients.json`) |
| `ZABBIX_TIME_FROM` / `ZABBIX_TIME_TO` | Período (padrão `now-7d` / `now`) |
| `ZABBIX_EXTRA_WAIT_SECONDS` | Pausa extra após o `networkidle` para os gráficos renderizarem |
| `ZABBIX_CHARTS_PER_PAGE` | Gráficos por página do PDF (padrão `3`) |
| `ZABBIX_CHARTS_MAX` | Máximo de gráficos por host (`0` = todos) |
| `ZABBIX_CHARTS_NAME_FILTER` | Filtra os gráficos pelo nome (ex.: `CPU`) |
| `ZABBIX_VIEWPORT_WIDTH` / `_HEIGHT` / `ZABBIX_KIOSK` | Tamanho do navegador e modo kiosk |
| `REPORT_TITLE` | Título da capa. `{cliente}` vira o nome da empresa |
| `REPORT_OUTPUT_DIR` / `REPORT_RETENTION_DAYS` | Pasta dos PDFs e dias de retenção (`0` = nunca apagar) |
| `LOG_FILE` | Arquivo de log (padrão `./logs/zabbix_report.log`) |
| `SMTP_HOST` / `SMTP_PORT` | Servidor SMTP (use o hostname que consta no certificado) |
| `SMTP_SECURITY` | `starttls`, `ssl` ou `none` |
| `SMTP_VERIFY_TLS` | Valida o certificado do SMTP |
| `SMTP_USER` / `SMTP_PASSWORD` / `MAIL_FROM` | Credenciais e remetente |
| `MAIL_SUBJECT` | Assunto padrão. `{cliente}` vira o nome da empresa |
| `MAIL_TO_OVERRIDE` | **Só para testes**: manda todos os e-mails para este endereço |
| `ZABBIX_TRAPPER_SERVER` / `_PORT` | *(Opcional)* Zabbix Server/Proxy que recebe o heartbeat (vazio = desabilitado) |
| `ZABBIX_MONITORED_HOST` | *(Opcional)* "Host name" técnico do host no Zabbix que recebe os itens trapper |

### 2. Lista de clientes — `clients.json`

```bash
nano clients.json      # modelo: clients.example.json
```

```json
{
  "clients": [
    {
      "name": "Cliente A",
      "slug": "cliente_a",
      "enabled": true,
      "dashboards": [
        {"title": "Relatório Cliente A",
         "url": "https://zabbix.exemplo.com.br/zabbix/zabbix.php?action=dashboard.view&dashboardid=001"}
      ],
      "chart_hosts": [
        {"title": "Servidor Cliente A", "id": 123456}
      ],
      "mail_to": ["contato@clientea.exemplo.com.br"],
      "mail_cc": []
    }
  ]
}
```

| Campo | Descrição |
|---|---|
| `name` | Nome da empresa (assunto, corpo do e-mail e capa do PDF) |
| `slug` | Opcional. Nome do arquivo: `relatorio_<slug>.pdf` |
| `enabled` | `false` ignora o cliente sem apagá-lo |
| `dashboards` | Dashboards do cliente: `{"url": ...}` ou `{"id": ...}`, com `title` opcional |
| `chart_hosts` | Hosts cujos gráficos individuais entram no PDF: `url` da página de gráficos ou `id` do host |
| `mail_to` / `mail_cc` | Destinatários **desse cliente** |
| `subject` | Opcional. Sobrescreve o `MAIL_SUBJECT` para esse cliente |

O cliente precisa ter ao menos um item em `dashboards` ou `chart_hosts`. O período vem sempre do `.env`.

## Como adicionar um novo cliente

1. No Zabbix, abra o dashboard do cliente e copie o número após `dashboardid=` na URL. Para os gráficos do agent, abra *Monitoramento → Hosts → Gráficos* e copie o `filter_hostids[0]` (ou cole a URL inteira).
2. Confirme que o usuário do `.env` tem permissão de leitura nesses dashboards e hosts.
3. Acrescente um bloco em `clients.json` (copie um existente):
   ```json
   {
     "name": "Cliente B",
     "dashboards": [{"title": "Relatório Cliente B", "id": 123}],
     "chart_hosts": [{"title": "Servidor Cliente B", "id": 456}],
     "mail_to": ["contato@clienteb.exemplo.com.br"]
   }
   ```
4. Teste só esse cliente, enviando para você (veja abaixo).
5. Pronto: o agendamento já processa todos os clientes habilitados, sem alterar mais nada.

## Execução e testes manuais

```bash
venv/bin/python zabbix_report_agent.py              # todos os clientes
venv/bin/python zabbix_report_agent.py cliente_a    # só um cliente (slug)

# teste sem enviar ao cliente: todos os e-mails vão para você
MAIL_TO_OVERRIDE=seu.email@exemplo.com venv/bin/python zabbix_report_agent.py
```

Confira o PDF em `output/AAAA-MM-DD/`, o e-mail recebido e o código de saída (`echo $?`: 0 = tudo OK, 1 = algum cliente falhou).

## Agendamento (crontab)

O `install.sh` cria a entrada abaixo. Para criar manualmente, `crontab -e` (ajuste o caminho):

```cron
0 9 * * 1 cd /opt/zabbix_report_automation && /opt/zabbix_report_automation/venv/bin/python /opt/zabbix_report_automation/zabbix_report_agent.py >> /opt/zabbix_report_automation/logs/cron.log 2>&1
```

Campos: minuto `0`, hora `9`, qualquer dia do mês, qualquer mês, dia da semana `1` (segunda). Confira com `crontab -l`. A máquina precisa estar ligada, com o serviço `cron` ativo, e no fuso correto (`timedatectl set-timezone America/Sao_Paulo`). No deploy via Ansible o agendamento é feito por `systemd timer` (veja a Opção C).

## Monitoramento de saúde (heartbeat via Zabbix Trapper)

Implementa o padrão **Dead Man's Switch**: ao final de cada execução, `heartbeat.py` envia três métricas ao Zabbix pelo protocolo Trapper (TCP/10051), em Python puro (sem `zabbix_sender` e sem dependências extras). O Zabbix então alerta tanto quando o relatório **falha** quanto quando ele **simplesmente não roda**. Uma falha no envio do heartbeat nunca altera o resultado do relatório.

1. Preencha `ZABBIX_TRAPPER_SERVER` e `ZABBIX_MONITORED_HOST` no `.env` (vazio = desabilitado).
2. No host (ou num template), crie três itens do tipo **Zabbix trapper**:

| Nome do item | Chave | Tipo de informação | Unidade |
|---|---|---|---|
| Report Automation: Execution Status | `report.automation.status` | Numeric (unsigned) | — |
| Report Automation: Execution Duration | `report.automation.duration` | Numeric (float) | `s` |
| Report Automation: Last Error | `report.automation.last_error` | Character | — |

> Preencha **Allowed hosts** nos itens com o IP da máquina que roda o relatório. Se o host estiver atribuído a um **Zabbix Proxy**, aponte `ZABBIX_TRAPPER_SERVER` para o Proxy. O valor de `ZABBIX_MONITORED_HOST` precisa bater exatamente (inclusive maiúsculas) com o *Host name* técnico.

3. Triggers (sintaxe Zabbix 6.0/7.0):

```text
# Falha explícita na execução (High)
last(/srv-zabbix-automation/report.automation.status)=0

# Dead Man's Switch: relatório não rodou na janela semanal (High)
nodata(/srv-zabbix-automation/report.automation.status,7d2h)=1

# Execução anormalmente lenta (Warning)
last(/srv-zabbix-automation/report.automation.duration)>900
```

Teste rápido, sem esperar a segunda-feira:

```bash
docker compose run --rm zabbix-report python -c "
from heartbeat import ZabbixTrapperClient
import os
c = ZabbixTrapperClient(os.environ['ZABBIX_TRAPPER_SERVER'], os.environ['ZABBIX_MONITORED_HOST'])
print(c.send_metrics({'report.automation.status': 1, 'report.automation.duration': 1.25, 'report.automation.last_error': 'OK'}))
"
```

Saída esperada: `processed: 3; failed: 0;`. Confira em *Monitoring → Latest data*.

## Qualidade: testes e CI

Os testes usam `pytest` + `unittest.mock`, sem depender de Zabbix, SMTP ou navegador reais: validação de `clients.json`, parsing de URLs do Zabbix, geração do PDF, envio de e-mail (SMTP simulado), retenção de arquivos, protocolo binário `ZBXD\x01` do Trapper (incluindo respostas TCP fragmentadas, itens rejeitados, timeout e cabeçalho inválido) e a integração do heartbeat no `main()`.

```bash
pip install -r requirements-dev.txt
pytest --cov=zabbix_report_agent --cov=heartbeat --cov-report=term-missing
ruff check . && ruff format --check .
```

A cada push ou pull request, o [GitHub Actions](.github/workflows/ci.yml) executa, com permissões mínimas (`contents: read`):

| Job | O que valida |
|---|---|
| **Lint e Formatação (Ruff)** | `ruff check` e `ruff format --check` |
| **Testes Unitários (Pytest)** | suíte completa com relatório de cobertura |
| **Validar Playbook Ansible** | `ansible-playbook --syntax-check` e `ansible-lint` |
| **Validar Build da Imagem Docker** | build com cache do Buildx + smoke test (imports e abertura do Chromium) — só roda se os anteriores passarem |

## Logs

| Arquivo | Conteúdo |
|---|---|
| `logs/zabbix_report.log` | Início/fim de cada execução, capturas, **cada envio** (`ENVIO OK` com cliente, assunto, anexo e destinatários), **erros com traceback** e o resumo final. Rotativo (2 MB × 10) |
| `logs/cron.log` | Saída bruta do cron (pega falhas anteriores ao log, como erro de Python/venv) |

```bash
tail -f logs/zabbix_report.log
grep -E "ENVIO OK|ERROR|FALHA|Resumo" logs/zabbix_report.log
```

## Solução de problemas

| Sintoma | Causa provável / solução |
|---|---|
| `Falha no login do Zabbix` | Usuário/senha incorretos no `.env` |
| `retornou erro do Zabbix: No permissions to referred object...` | ID inexistente ou usuário sem permissão |
| Gráficos em branco no PDF | Aumente `ZABBIX_EXTRA_WAIT_SECONDS` |
| `Executable doesn't exist` (Playwright) | Rode `playwright install chromium` com o **mesmo usuário** que executa o script |
| Chromium não abre / libs ausentes | `sudo venv/bin/playwright install-deps chromium` |
| Chromium trava no Docker | Mantenha `shm_size: "1gb"` no `docker-compose.yml` |
| `PermissionError` em `output/`/`logs/` no Docker | `sudo chown -R 1000:1000 output logs clients.json` |
| `CERTIFICATE_VERIFY_FAILED ... Hostname mismatch` (SMTP) | Use em `SMTP_HOST` o nome do certificado do servidor |
| `535 Incorrect authentication data` | `SMTP_USER`/`SMTP_PASSWORD` errados (ou é preciso senha de aplicativo) |
| Cron não executa | `systemctl status cron`, `crontab -l`, veja `logs/cron.log` |
| Heartbeat com `failed: 1` | Chave do item ou *Host name* divergente (maiúsculas contam) |
| `PermissionError` (instalação nativa) | Execuções por usuários diferentes. Ajuste com `chown -R usuario: .` |

Os seletores de login (`#name`, `#password`, `#enter`) são os do Zabbix 5.x–7.x; em outras versões ajuste `_login` em `zabbix_report_agent.py`.

## Segurança

- `.env` e `clients.json` ficam fora do Git (`.gitignore`), fora da imagem Docker (`.dockerignore`) e com permissão `600`.
- **Nunca coloque credenciais reais no `.env.example`.** Ele é o único arquivo de configuração versionado.
- No Ansible, use **Ansible Vault** para `zabbix_password` e `smtp_password`; o `inventory.ini` real não é versionado.
- Use um usuário Zabbix de leitura exclusivo e uma conta SMTP dedicada.
- Não desative `ZABBIX_VERIFY_TLS`/`SMTP_VERIFY_TLS` em produção.

## Roadmap

- [x] Containerização com `Dockerfile` e `docker-compose.yml` (usuário não-root, sem segredos na imagem).
- [x] Testes unitários com `pytest` e `unittest.mock`.
- [x] Pipeline de CI no GitHub Actions (ruff, pytest, ansible-lint e build Docker).
- [x] Heartbeat da própria automação para o Zabbix (dead man's switch via Trapper).
- [x] Deploy idempotente com Ansible + systemd timer.
- [ ] Publicar a imagem no GitHub Container Registry (GHCR) com versionamento semântico.
- [ ] Piso mínimo de cobertura no CI (`--cov-fail-under`).

## Autor

Desenvolvido por **Raimundo Júnio Santos** — [GitHub](https://github.com/RaimundoRJS)
