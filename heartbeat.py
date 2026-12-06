"""Heartbeat (Dead Man's Switch) via protocolo Zabbix Trapper, em Python puro.

Envia o resultado de cada execução do relatório para itens do tipo "Zabbix trapper",
permitindo que o próprio Zabbix alerte quando o relatório falha ou deixa de rodar.
Não exige o pacote zabbix-sender nem dependências extras.
"""

import json
import logging
import socket
import struct
from typing import Any

logger = logging.getLogger(__name__)

ZABBIX_HEADER = b"ZBXD\x01"


class ZabbixTrapperClient:
    """Cliente leve para envio de métricas ao Zabbix Server/Proxy via protocolo Trapper."""

    def __init__(
        self,
        server: str,
        monitored_host: str,
        port: int = 10051,
        timeout: int = 5,
    ) -> None:
        self.server = server
        self.monitored_host = monitored_host
        self.port = port
        self.timeout = timeout

    def send_metrics(self, metrics: dict[str, Any]) -> dict[str, Any]:
        """Envia um lote de métricas (chave -> valor) em uma única conexão TCP."""
        payload_dict = {
            "request": "sender data",
            "data": [
                {
                    "host": self.monitored_host,
                    "key": key,
                    "value": str(value),
                }
                for key, value in metrics.items()
            ],
        }
        payload_bytes = json.dumps(payload_dict).encode("utf-8")
        packet = ZABBIX_HEADER + struct.pack("<II", len(payload_bytes), 0) + payload_bytes

        with socket.create_connection((self.server, self.port), timeout=self.timeout) as sock:
            sock.sendall(packet)
            response = self._read_response(sock)

        # O Zabbix responde "success" mesmo quando rejeita itens (host/chave divergente);
        # o sinal real de erro está em "failed: N;" dentro de "info".
        info = response.get("info", "")
        if response.get("response") != "success" or "failed: 0;" not in info:
            logger.warning("Zabbix Trapper rejeitou parte das métricas: %s", response)
        else:
            logger.info("Heartbeat enviado com sucesso ao Zabbix: %s", info)
        return response

    @staticmethod
    def _recv_exact(sock: socket.socket, num_bytes: int) -> bytes:
        chunks = bytearray()
        while len(chunks) < num_bytes:
            chunk = sock.recv(num_bytes - len(chunks))
            if not chunk:
                raise ConnectionError("Conexão encerrada prematuramente pelo Zabbix Trapper.")
            chunks.extend(chunk)
        return bytes(chunks)

    def _read_response(self, sock: socket.socket) -> dict[str, Any]:
        header = self._recv_exact(sock, 13)
        if not header.startswith(ZABBIX_HEADER):
            raise ValueError(f"Cabeçalho Zabbix inválido: {header[:5]!r}")
        data_len, _ = struct.unpack("<II", header[5:13])
        body = self._recv_exact(sock, data_len)
        return json.loads(body.decode("utf-8"))
