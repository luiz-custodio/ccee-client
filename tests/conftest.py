"""Apoio aos testes: um HTTP falso e construtores de respostas SOAP fictícias.

Nenhum teste fala com a CCEE. As respostas abaixo são montadas à mão, no formato
que o cliente espera ler, com empresas e valores inventados.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import ccee_client
from ccee_client import NS, NS_V1, CCEEClient

SOAP = NS["soapenv"]


def resposta_soap(corpo: str, pagina: int = 1, total_paginas: int = 1, transacao: str = "tx-1", v1: bool = False) -> str:
    """Envelope de resposta com cabeçalho de paginação e identificador de transação."""
    ns = NS_V1 if v1 else NS
    return (
        f'<soapenv:Envelope xmlns:soapenv="{SOAP}" xmlns:mh="{ns["mh"]}" xmlns:bm="{ns["bm"]}" xmlns:bo="{ns["bo"]}">'
        f"<soapenv:Header><mh:messageHeader><mh:transactionId>{transacao}</mh:transactionId></mh:messageHeader>"
        f"<mh:paginacao><mh:numero>{pagina}</mh:numero><mh:quantidadeItens>100</mh:quantidadeItens>"
        f"<mh:totalPaginas>{total_paginas}</mh:totalPaginas><mh:quantidadeTotalItens>{total_paginas * 100}</mh:quantidadeTotalItens>"
        f"</mh:paginacao></soapenv:Header><soapenv:Body>{corpo}</soapenv:Body></soapenv:Envelope>"
    )


def falha_soap(codigo: str, mensagem: str, transacao: str = "tx-erro", uri: str = "/ws/v2/ServicoBSv2") -> str:
    """SOAP Fault com o detalhe que a plataforma devolve: código, mensagem, serviço e transação."""
    return (
        f'<soapenv:Envelope xmlns:soapenv="{SOAP}"><soapenv:Body><soapenv:Fault>'
        "<faultcode>soapenv:Server</faultcode><faultstring>Rejected</faultstring>"
        f'<detail><fm:fault xmlns:fm="{NS["fm"]}"><fm:errorCode>{codigo}</fm:errorCode><fm:message>{mensagem}</fm:message>'
        f"<fm:uri>{uri}</fm:uri><fm:transactionId>{transacao}</fm:transactionId></fm:fault></detail>"
        "</soapenv:Fault></soapenv:Body></soapenv:Envelope>"
    )


class RespostaHTTP:
    def __init__(self, texto: str, status: int = 200):
        self.text = texto
        self.content = texto.encode("utf-8")
        self.status_code = status


class HTTPFalso:
    """Substitui session.post: devolve as respostas enfileiradas e guarda o que foi enviado."""

    def __init__(self) -> None:
        self.fila: list = []
        self.chamadas: list[dict] = []
        self.esperas: list[float] = []

    def enfileirar(self, *respostas) -> None:
        for r in respostas:
            self.fila.append(RespostaHTTP(r) if isinstance(r, str) else r)

    def __call__(self, url, data=None, headers=None, timeout=None):
        self.chamadas.append({"url": url, "corpo": data.decode("utf-8"), "headers": headers})
        if not self.fila:
            raise AssertionError(f"chamada inesperada a {url}: nenhuma resposta enfileirada")
        item = self.fila.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


@pytest.fixture
def http(monkeypatch) -> HTTPFalso:
    falso = HTTPFalso()
    monkeypatch.setattr(ccee_client.time, "sleep", falso.esperas.append)
    return falso


@pytest.fixture
def cliente(http) -> CCEEClient:
    c = CCEEClient(
        "12345678000199", "senha<&>", codigo_perfil_agente="1000",
        cert="certificado.pem", key="chave.key", tentativas=3, espera_retentativa=2,
    )
    c.session.post = http
    return c
