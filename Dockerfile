# Imagem do Zabbix Report Automation (Python + Playwright/Chromium headless)
FROM python:3.12-slim-bookworm

# Sem .pyc, logs em tempo real no stdout, pip enxuto e navegadores em caminho compartilhado
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PLAYWRIGHT_BROWSERS_PATH=/ms-playwright \
    TZ=America/Sao_Paulo

WORKDIR /app

# tzdata: fuso correto nos timestamps; libatomic1: exigida pelo Node embutido no Playwright
RUN apt-get update \
    && apt-get install -y --no-install-recommends tzdata libatomic1 \
    && rm -rf /var/lib/apt/lists/*

# Dependências primeiro (melhor aproveitamento do cache de camadas).
# Chromium + bibliotecas do sistema são instalados pelo próprio Playwright.
COPY requirements.txt .
RUN pip install -r requirements.txt \
    && playwright install --with-deps chromium \
    && rm -rf /var/lib/apt/lists/*

# Usuário não-root (UID 1000, alinhado ao deploy Ansible)
RUN useradd --create-home --uid 1000 --shell /usr/sbin/nologin appuser

COPY --chown=appuser:appuser zabbix_report_agent.py heartbeat.py ./
RUN mkdir -p /app/output /app/logs \
    && chown -R appuser:appuser /app/output /app/logs

USER appuser

# Credenciais chegam por variáveis de ambiente (env_file) e clients.json por volume
CMD ["python", "zabbix_report_agent.py"]
