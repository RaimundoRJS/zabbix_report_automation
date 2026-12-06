import io
import json
import logging
import socket
import struct
from unittest.mock import MagicMock, patch

import pytest

from heartbeat import ZABBIX_HEADER, ZabbixTrapperClient


def build_zbxd_packet(payload: dict) -> bytes:
    """Empacota um dicionário no formato binário do protocolo Zabbix Trapper."""
    body = json.dumps(payload).encode("utf-8")
    return ZABBIX_HEADER + struct.pack("<II", len(body), 0) + body


def make_mock_socket(raw_response: bytes, max_chunk_size: int | None = None) -> MagicMock:
    """Cria um mock de socket TCP que respeita bufsize e opcionalmente fragmenta o stream."""
    stream = io.BytesIO(raw_response)

    def _recv(bufsize: int) -> bytes:
        read_size = min(bufsize, max_chunk_size) if max_chunk_size else bufsize
        return stream.read(read_size)

    mock_sock = MagicMock()
    mock_sock.__enter__.return_value = mock_sock
    mock_sock.__exit__.return_value = None
    mock_sock.recv.side_effect = _recv
    return mock_sock


class TestZabbixTrapperClient:
    @patch("heartbeat.socket.create_connection")
    def test_send_metrics_zbxd_protocol_and_success(self, mock_create_conn, caplog):
        expected_response = {
            "response": "success",
            "info": "processed: 3; failed: 0; total: 3; seconds spent: 0.000142",
        }
        mock_sock = make_mock_socket(build_zbxd_packet(expected_response))
        mock_create_conn.return_value = mock_sock

        client = ZabbixTrapperClient(
            server="192.0.2.50",
            monitored_host="srv-zabbix-automation",
            port=10051,
            timeout=5,
        )

        with caplog.at_level(logging.INFO, logger="heartbeat"):
            result = client.send_metrics(
                {
                    "report.automation.status": 1,
                    "report.automation.duration": 2.45,
                    "report.automation.last_error": "OK",
                }
            )

        # Valida conexão TCP e retorno
        mock_create_conn.assert_called_once_with(("192.0.2.50", 10051), timeout=5)
        assert result == expected_response

        # Valida cabeçalho ZBXD, tamanho little-endian e payload JSON enviado
        mock_sock.sendall.assert_called_once()
        sent_packet = mock_sock.sendall.call_args.args[0]
        assert sent_packet[:5] == ZABBIX_HEADER

        data_len, reserved = struct.unpack("<II", sent_packet[5:13])
        sent_body = sent_packet[13:]
        assert reserved == 0
        assert data_len == len(sent_body)

        decoded_payload = json.loads(sent_body.decode("utf-8"))
        assert decoded_payload == {
            "request": "sender data",
            "data": [
                {
                    "host": "srv-zabbix-automation",
                    "key": "report.automation.status",
                    "value": "1",
                },
                {
                    "host": "srv-zabbix-automation",
                    "key": "report.automation.duration",
                    "value": "2.45",
                },
                {
                    "host": "srv-zabbix-automation",
                    "key": "report.automation.last_error",
                    "value": "OK",
                },
            ],
        }

        assert "Heartbeat enviado com sucesso ao Zabbix" in caplog.text
        assert not any(rec.levelno == logging.WARNING for rec in caplog.records)

    @patch("heartbeat.socket.create_connection")
    def test_send_metrics_logs_warning_when_items_rejected(self, mock_create_conn, caplog):
        """Zabbix retorna response=success mesmo quando itens falham por host/chave divergente."""
        rejected_response = {
            "response": "success",
            "info": "processed: 2; failed: 1; total: 3; seconds spent: 0.000110",
        }
        mock_sock = make_mock_socket(build_zbxd_packet(rejected_response))
        mock_create_conn.return_value = mock_sock

        client = ZabbixTrapperClient("192.0.2.50", "host-com-case-errado")

        with caplog.at_level(logging.WARNING, logger="heartbeat"):
            result = client.send_metrics({"report.automation.status": 1})

        assert result == rejected_response
        assert "Zabbix Trapper rejeitou parte das métricas" in caplog.text

    @patch("heartbeat.socket.create_connection")
    def test_send_metrics_raises_on_connection_timeout(self, mock_create_conn):
        mock_create_conn.side_effect = socket.timeout("timed out")

        client = ZabbixTrapperClient("192.0.2.50", "srv-zabbix-automation", timeout=3)

        with pytest.raises(TimeoutError, match="timed out"):
            client.send_metrics({"report.automation.status": 1})

    @patch("heartbeat.socket.create_connection")
    def test_send_metrics_handles_fragmented_tcp_response(self, mock_create_conn):
        """Garante que _recv_exact remonta pacotes recebidos em múltiplos blocos pequenos."""
        expected_response = {
            "response": "success",
            "info": "processed: 1; failed: 0; total: 1; seconds spent: 0.000095",
        }
        mock_sock = make_mock_socket(build_zbxd_packet(expected_response), max_chunk_size=4)
        mock_create_conn.return_value = mock_sock

        client = ZabbixTrapperClient("192.0.2.50", "srv-zabbix-automation")
        result = client.send_metrics({"report.automation.status": 1})

        assert result == expected_response
        assert mock_sock.recv.call_count > 5

    @patch("heartbeat.socket.create_connection")
    def test_send_metrics_raises_on_invalid_zbxd_header(self, mock_create_conn):
        mock_sock = make_mock_socket(b"HTTP/1.1 400 Bad Request")
        mock_create_conn.return_value = mock_sock

        client = ZabbixTrapperClient("192.0.2.50", "srv-zabbix-automation")

        with pytest.raises(ValueError, match="Cabeçalho Zabbix inválido"):
            client.send_metrics({"report.automation.status": 1})

    @patch("heartbeat.socket.create_connection")
    def test_send_metrics_raises_on_premature_connection_close(self, mock_create_conn):
        mock_sock = make_mock_socket(b"ZBXD\x01")
        mock_create_conn.return_value = mock_sock

        client = ZabbixTrapperClient("192.0.2.50", "srv-zabbix-automation")

        with pytest.raises(ConnectionError, match="Conexão encerrada prematuramente"):
            client.send_metrics({"report.automation.status": 1})
