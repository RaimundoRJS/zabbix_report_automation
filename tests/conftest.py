from pathlib import Path

import pytest

import zabbix_report_agent as agent


@pytest.fixture
def make_config(tmp_path: Path):
    """Factory de Config com valores fictícios (sem ler .env)."""

    def _factory(**overrides) -> agent.Config:
        values = {
            "base_url": "https://zabbix.exemplo.local/zabbix",
            "user": "relatorio",
            "password": "senha-ficticia",
            "verify_tls": True,
            "time_from": "now-7d",
            "time_to": "now",
            "extra_wait": 0,
            "vp_w": 1920,
            "vp_h": 1080,
            "kiosk": False,
            "charts_per_page": 3,
            "charts_max": 0,
            "charts_name_filter": "",
            "title_template": "Relatório Semanal - {cliente}",
            "output_dir": tmp_path / "output",
            "retention_days": 90,
            "clients_file": tmp_path / "clients.json",
            "smtp_host": "smtp.exemplo.local",
            "smtp_port": 587,
            "smtp_security": "starttls",
            "smtp_verify_tls": True,
            "smtp_user": "relatorios@exemplo.local",
            "smtp_password": "senha-ficticia",
            "mail_from": "relatorios@exemplo.local",
            "mail_override": [],
            "subject_template": "Relatório semanal Zabbix - {cliente}",
        }
        values.update(overrides)
        return agent.Config(**values)

    return _factory


@pytest.fixture
def sample_client() -> agent.Client:
    return agent.Client(
        name="Cliente A",
        slug="cliente_a",
        mail_to=["noc@clientea.exemplo.local"],
        mail_cc=["gestao@clientea.exemplo.local"],
        dashboards=[agent.Target("12", "Dashboard do Cliente A")],
    )
