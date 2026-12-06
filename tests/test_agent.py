import json
import os
import time
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from PIL import Image

import zabbix_report_agent as agent

# --------------------------------------------------------------------------- #
# Utilitários de configuração
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Cliente A", "cliente_a"),
        ("Provedor Ação & Cia Ltda.", "provedor_acao_cia_ltda"),
        ("  --  ", "cliente"),
    ],
)
def test_slugify(text, expected):
    assert agent._slugify(text) == expected


def test_split_accepts_list_string_and_none():
    assert agent._split(["a@x.com", " b@x.com ", ""]) == ["a@x.com", "b@x.com"]
    assert agent._split("a@x.com, b@x.com,") == ["a@x.com", "b@x.com"]
    assert agent._split(None) == []


@pytest.mark.parametrize(("raw", "expected"), [("true", True), ("SIM", True), ("0", False)])
def test_bool_env(monkeypatch, raw, expected):
    monkeypatch.setenv("FLAG_TESTE", raw)
    assert agent._bool("FLAG_TESTE", default=False) is expected


def test_load_config_requires_mandatory_vars(monkeypatch):
    monkeypatch.setattr(agent, "load_dotenv", lambda *a, **k: None)
    for var in ("ZABBIX_BASE_URL", "ZABBIX_USER", "ZABBIX_PASSWORD", "SMTP_HOST", "MAIL_FROM"):
        monkeypatch.delenv(var, raising=False)

    with pytest.raises(RuntimeError, match="ZABBIX_BASE_URL"):
        agent.load_config()


def test_load_config_reads_environment(monkeypatch):
    monkeypatch.setattr(agent, "load_dotenv", lambda *a, **k: None)
    monkeypatch.setenv("ZABBIX_BASE_URL", "https://zabbix.exemplo.local/zabbix/")
    monkeypatch.setenv("ZABBIX_USER", "relatorio")
    monkeypatch.setenv("ZABBIX_PASSWORD", "x")
    monkeypatch.setenv("SMTP_HOST", "smtp.exemplo.local")
    monkeypatch.setenv("MAIL_FROM", "relatorios@exemplo.local")
    monkeypatch.setenv("MAIL_TO_OVERRIDE", "eu@exemplo.local")
    monkeypatch.setenv("ZABBIX_CHARTS_PER_PAGE", "0")

    cfg = agent.load_config()

    assert cfg.base_url == "https://zabbix.exemplo.local/zabbix"
    assert cfg.mail_override == ["eu@exemplo.local"]
    assert cfg.charts_per_page == 1  # nunca menor que 1


# --------------------------------------------------------------------------- #
# Clientes (clients.json)
# --------------------------------------------------------------------------- #


def test_parse_target_from_dashboard_url():
    url = "https://z.exemplo.local/zabbix/zabbix.php?action=dashboard.view&dashboardid=4321"
    target = agent._parse_target({"url": url, "title": "Painel"}, "dashboard", "Cliente")
    assert target == agent.Target("4321", "Painel")


def test_parse_target_from_encoded_host_url():
    url = "https://z.exemplo.local/zabbix/zabbix.php?action=charts.view&filter_hostids%5B0%5D=10084"
    target = agent._parse_target(url, "host", "Cliente")
    assert target == agent.Target("10084", "Host 10084")


def test_parse_target_from_numeric_id():
    assert agent._parse_target(42, "dashboard", "Cliente") == agent.Target("42", "Dashboard 42")


@pytest.mark.parametrize(
    "item",
    [
        {"id": "abc"},
        {"url": "https://z.exemplo.local/zabbix/zabbix.php?action=dashboard.view"},
    ],
)
def test_parse_target_rejects_invalid(item):
    with pytest.raises(ValueError):
        agent._parse_target(item, "dashboard", "Cliente")


def test_load_clients_from_example_file():
    clients = agent.load_clients(agent.BASE_DIR / "clients.example.json")

    assert [c.slug for c in clients] == ["cliente_a", "cliente_b"]
    assert clients[0].dashboards == [agent.Target("12", "Dashboard do Cliente A")]
    assert clients[0].chart_hosts[0].id == "10084"
    assert clients[1].mail_to == ["ti@clienteb.exemplo.com.br", "noc@clienteb.exemplo.com.br"]


def _write_clients(tmp_path: Path, clients: list[dict]) -> Path:
    path = tmp_path / "clients.json"
    path.write_text(json.dumps({"clients": clients}), encoding="utf-8")
    return path


def test_load_clients_skips_disabled(tmp_path):
    path = _write_clients(
        tmp_path,
        [
            {"name": "Ativo", "dashboards": [1], "mail_to": ["a@x.local"]},
            {"name": "Inativo", "enabled": False, "dashboards": [2], "mail_to": ["b@x.local"]},
        ],
    )
    assert [c.name for c in agent.load_clients(path)] == ["Ativo"]


@pytest.mark.parametrize(
    ("clients", "message"),
    [
        (
            [
                {"name": "Dup", "dashboards": [1], "mail_to": ["a@x.local"]},
                {"name": "dup", "dashboards": [2], "mail_to": ["b@x.local"]},
            ],
            "slug duplicado",
        ),
        ([{"name": "Sem e-mail", "dashboards": [1], "mail_to": []}], "mail_to vazio"),
        ([{"name": "Sem alvo", "mail_to": ["a@x.local"]}], "dashboards e/ou chart_hosts"),
        ([{"name": "Off", "enabled": False, "dashboards": [1], "mail_to": ["a@x"]}], "Nenhum"),
    ],
)
def test_load_clients_validation_errors(tmp_path, clients, message):
    path = _write_clients(tmp_path, clients)
    with pytest.raises((ValueError, RuntimeError), match=message):
        agent.load_clients(path)


def test_load_clients_missing_file(tmp_path):
    with pytest.raises(RuntimeError, match="não encontrado"):
        agent.load_clients(tmp_path / "inexistente.json")


# --------------------------------------------------------------------------- #
# PDF, e-mail e retenção
# --------------------------------------------------------------------------- #


def _png(path: Path, size: tuple[int, int]) -> Path:
    Image.new("RGB", size, (30, 120, 200)).save(path)
    return path


def test_build_pdf_creates_valid_file(tmp_path, make_config):
    cfg = make_config()
    tmp = tmp_path / "tmp"
    tmp.mkdir()
    dash = _png(tmp / "dash_1.png", (1920, 3000))  # alto: deve ser fatiado em várias páginas
    charts = [_png(tmp / f"chart_{i}.png", (900, 300)) for i in range(4)]
    out = tmp_path / "output" / "relatorio_cliente_a.pdf"

    shots = [("Dashboard", dash)]
    agent.build_pdf(cfg, "Relatório - Cliente A", shots, [("Host", charts)], out, tmp)

    assert out.exists()
    assert out.read_bytes().startswith(b"%PDF")


@patch("zabbix_report_agent.smtplib.SMTP")
def test_send_email_uses_client_recipients(mock_smtp, tmp_path, make_config, sample_client):
    server = mock_smtp.return_value
    pdf = tmp_path / "relatorio_cliente_a.pdf"
    pdf.write_bytes(b"%PDF-1.4 teste")

    recipients = agent.send_email(make_config(), sample_client, pdf)

    assert recipients == ["noc@clientea.exemplo.local", "gestao@clientea.exemplo.local"]
    server.starttls.assert_called_once()
    server.login.assert_called_once_with("relatorios@exemplo.local", "senha-ficticia")
    msg = server.send_message.call_args.args[0]
    assert msg["Subject"] == "Relatório semanal Zabbix - Cliente A"
    assert server.send_message.call_args.kwargs["to_addrs"] == recipients


@patch("zabbix_report_agent.smtplib.SMTP")
def test_send_email_override_ignores_client_recipients(
    mock_smtp, tmp_path, make_config, sample_client
):
    pdf = tmp_path / "relatorio.pdf"
    pdf.write_bytes(b"%PDF-1.4 teste")
    cfg = make_config(mail_override=["teste@exemplo.local"])

    assert agent.send_email(cfg, sample_client, pdf) == ["teste@exemplo.local"]


def test_cleanup_old_reports(tmp_path):
    old_dir = tmp_path / "2020-01-06"
    new_dir = tmp_path / "2026-12-07"
    old_dir.mkdir()
    new_dir.mkdir()
    old_pdf = old_dir / "relatorio_a.pdf"
    new_pdf = new_dir / "relatorio_a.pdf"
    old_pdf.write_bytes(b"%PDF")
    new_pdf.write_bytes(b"%PDF")
    ancient = time.time() - 200 * 86400
    os.utime(old_pdf, (ancient, ancient))

    agent.cleanup_old_reports(tmp_path, keep_days=90)

    assert not old_pdf.exists()
    assert not old_dir.exists()  # pasta vazia removida
    assert new_pdf.exists()


# --------------------------------------------------------------------------- #
# Heartbeat integrado ao main()
# --------------------------------------------------------------------------- #


@pytest.fixture
def trapper_env(monkeypatch):
    monkeypatch.setenv("ZABBIX_TRAPPER_SERVER", "192.0.2.50")
    monkeypatch.setenv("ZABBIX_MONITORED_HOST", "srv-zabbix-automation")
    monkeypatch.setenv("ZABBIX_TRAPPER_PORT", "10051")
    monkeypatch.setattr(agent, "setup_logging", lambda: None)


def _sent_metrics(mock_cls: MagicMock) -> dict:
    return mock_cls.return_value.send_metrics.call_args.args[0]


@patch("zabbix_report_agent.ZabbixTrapperClient")
def test_main_sends_success_heartbeat(mock_trapper, trapper_env, monkeypatch):
    monkeypatch.setattr(agent, "run", lambda argv: (0, "OK"))

    assert agent.main([]) == 0

    mock_trapper.assert_called_once_with(
        server="192.0.2.50", monitored_host="srv-zabbix-automation", port=10051
    )
    metrics = _sent_metrics(mock_trapper)
    assert metrics["report.automation.status"] == 1
    assert metrics["report.automation.last_error"] == "OK"
    assert metrics["report.automation.duration"] >= 0


@patch("zabbix_report_agent.ZabbixTrapperClient")
def test_main_sends_failure_heartbeat_when_clients_fail(mock_trapper, trapper_env, monkeypatch):
    monkeypatch.setattr(agent, "run", lambda argv: (1, "1 cliente(s) com falha: Cliente A"))

    assert agent.main([]) == 1
    metrics = _sent_metrics(mock_trapper)
    assert metrics["report.automation.status"] == 0
    assert "Cliente A" in metrics["report.automation.last_error"]


@patch("zabbix_report_agent.ZabbixTrapperClient")
def test_main_sends_failure_heartbeat_on_unexpected_exception(
    mock_trapper, trapper_env, monkeypatch
):
    def boom(argv):
        raise OSError("disco cheio")

    monkeypatch.setattr(agent, "run", boom)

    assert agent.main([]) == 1
    metrics = _sent_metrics(mock_trapper)
    assert metrics["report.automation.status"] == 0
    assert metrics["report.automation.last_error"] == "OSError: disco cheio"


@patch("zabbix_report_agent.ZabbixTrapperClient")
def test_heartbeat_failure_does_not_change_exit_code(mock_trapper, trapper_env, monkeypatch):
    mock_trapper.return_value.send_metrics.side_effect = ConnectionRefusedError("10051 fechada")
    monkeypatch.setattr(agent, "run", lambda argv: (0, "OK"))

    assert agent.main([]) == 0


@patch("zabbix_report_agent.ZabbixTrapperClient")
def test_heartbeat_disabled_without_env(mock_trapper, monkeypatch):
    monkeypatch.delenv("ZABBIX_TRAPPER_SERVER", raising=False)
    monkeypatch.delenv("ZABBIX_MONITORED_HOST", raising=False)
    monkeypatch.setattr(agent, "setup_logging", lambda: None)
    monkeypatch.setattr(agent, "run", lambda argv: (0, "OK"))

    assert agent.main([]) == 0
    mock_trapper.assert_not_called()
