"""Envelope, chamada, paginação, erros e novas tentativas."""
import pytest
import requests
from lxml import etree

from ccee_client import NS, NS_V1, CCEEFault
from conftest import RespostaHTTP, falha_soap, resposta_soap

OAS = "{%s}" % NS["oas"]
MH = "{%s}" % NS["mh"]


def test_envelope_v2_leva_usuario_senha_perfil_versao_e_pagina(cliente):
    raiz = etree.fromstring(cliente.envelope("<bm:pedido/>", pagina=3, itens=50))
    assert raiz.findtext(f".//{OAS}Username") == "12345678000199"
    assert raiz.findtext(f".//{OAS}Password") == "senha<&>", "caracteres especiais da senha precisam ser escapados"
    assert raiz.findtext(f".//{MH}codigoPerfilAgente") == "1000"
    assert raiz.findtext(f".//{MH}versao") == "2.1"
    assert raiz.findtext(f".//{MH}paginacao/{MH}numero") == "3"
    assert raiz.findtext(f".//{MH}paginacao/{MH}quantidadeItens") == "50"


def test_perfil_informado_na_chamada_vale_mais_que_o_padrao(cliente):
    raiz = etree.fromstring(cliente.envelope("<bm:pedido/>", codigo_perfil_agente="2000"))
    assert raiz.findtext(f".//{MH}codigoPerfilAgente") == "2000"


def test_envelope_v1_nao_tem_versao_nem_paginacao(cliente):
    raiz = etree.fromstring(cliente.envelope("<bm:pedido/>", v1=True))
    mh1 = "{%s}" % NS_V1["mh"]
    assert raiz.findtext(f".//{mh1}codigoPerfilAgente") == "1000"
    assert raiz.find(f".//{mh1}versao") is None
    assert raiz.find(f".//{mh1}paginacao") is None


def test_chamada_monta_url_e_soapaction_e_le_cabecalho_da_resposta(cliente, http):
    http.enfileirar(resposta_soap("<bm:ok/>", pagina=2, total_paginas=5, transacao="abc-123"))
    resposta = cliente.call("RelatorioBSv2", "listarRelatorio", "<bm:pedido/>", pagina=2)
    enviado = http.chamadas[0]
    assert enviado["url"] == "https://servicos.ccee.org.br:443/ws/v2/RelatorioBSv2"
    assert enviado["headers"]["SOAPAction"] == "listarRelatorio"
    assert resposta.transaction_id == "abc-123"
    assert (resposta.paginacao.numero, resposta.paginacao.total_paginas) == (2, 5)


def test_ambiente_piloto_troca_o_endereco(http):
    from ccee_client import CCEEClient

    c = CCEEClient("12345678000199", "x", ambiente="piloto")
    c.session.post = http
    http.enfileirar(resposta_soap("<bm:ok/>"))
    c.call("AcronimoBSv2", "listarAcronimo", "<bm:pedido/>")
    assert http.chamadas[0]["url"].startswith("https://piloto-servicos.ccee.org.br:443/ws/v2/")


def test_paginacao_percorre_todas_as_paginas(cliente, http):
    http.enfileirar(*[resposta_soap("<bm:ok/>", pagina=p, total_paginas=3) for p in (1, 2, 3)])
    respostas = list(cliente.call_paginas("RelatorioBSv2", "listarRelatorio", "<bm:pedido/>"))
    assert len(respostas) == 3
    paginas_pedidas = [etree.fromstring(c["corpo"]).findtext(f".//{MH}paginacao/{MH}numero") for c in http.chamadas]
    assert paginas_pedidas == ["1", "2", "3"]


def test_falha_de_negocio_vira_excecao_com_codigo_e_transacao(cliente, http):
    http.enfileirar(RespostaHTTP(falha_soap("4001", "Parametro(s) incorreto(s)", transacao="tx-9"), 500))
    with pytest.raises(CCEEFault) as erro:
        cliente.call("ResultadoRelatorioBSv2", "listarResultadoRelatorio", "<bm:pedido/>")
    assert erro.value.code == "4001"
    assert erro.value.message == "Parametro(s) incorreto(s)"
    assert erro.value.transaction_id == "tx-9"
    assert not erro.value.sem_dados
    assert len(http.chamadas) == 1, "erro de negócio não deve ser repetido"


def test_erro_transitorio_e_repetido_com_espera_progressiva(cliente, http):
    http.enfileirar(
        RespostaHTTP(falha_soap("1003", "ORA-28112: failed to execute policy function"), 500),
        RespostaHTTP(falha_soap("1003", "ORA-28112: failed to execute policy function"), 500),
        resposta_soap("<bm:ok/>"),
    )
    cliente.call("AcronimoBSv2", "listarAcronimo", "<bm:pedido/>")
    assert len(http.chamadas) == 3
    assert http.esperas == [2, 4], "espera = intervalo x número da tentativa"


def test_limite_de_requisicoes_espera_um_minuto_antes_de_repetir(cliente, http):
    http.enfileirar(RespostaHTTP("Too Many Requests", 429), resposta_soap("<bm:ok/>"))
    cliente.call("AcronimoBSv2", "listarAcronimo", "<bm:pedido/>")
    assert http.esperas == [60]


def test_queda_de_conexao_e_repetida(cliente, http):
    http.enfileirar(requests.exceptions.ConnectionError("conexão recusada"), resposta_soap("<bm:ok/>"))
    cliente.call("AcronimoBSv2", "listarAcronimo", "<bm:pedido/>")
    assert len(http.chamadas) == 2


def test_depois_de_esgotar_as_tentativas_o_erro_sobe(cliente, http):
    http.enfileirar(*[RespostaHTTP(falha_soap("1003", "ORA-28112"), 500) for _ in range(3)])
    with pytest.raises(CCEEFault) as erro:
        cliente.call("AcronimoBSv2", "listarAcronimo", "<bm:pedido/>")
    assert erro.value.code == "1003"
    assert len(http.chamadas) == 3

    http.enfileirar(*[requests.exceptions.Timeout("tempo esgotado") for _ in range(3)])
    with pytest.raises(requests.exceptions.Timeout):
        cliente.call("AcronimoBSv2", "listarAcronimo", "<bm:pedido/>")


def test_resposta_que_nao_e_xml_vira_excecao_legivel(cliente, http):
    http.enfileirar(RespostaHTTP("erro interno do servidor", 502))
    with pytest.raises(CCEEFault) as erro:
        cliente.call("AcronimoBSv2", "listarAcronimo", "<bm:pedido/>")
    assert erro.value.code == "HTTP"
    assert "502" in erro.value.message


@pytest.mark.parametrize(
    "mensagem, esperado",
    [
        ("Usuario ou senha invalidos", {"tls": True, "usuario_senha": False, "perfil": False}),
        ("Usuario nao esta autorizado a usar o codigoPerfilAgente 1000", {"tls": True, "usuario_senha": True, "perfil": False}),
    ],
)
def test_diagnostico_de_credenciais_separa_senha_de_perfil(cliente, http, mensagem, esperado):
    http.enfileirar(RespostaHTTP(falha_soap("2001", mensagem), 500))
    resultado = cliente.testar_credenciais()
    assert {k: resultado[k] for k in esperado} == esperado


def test_diagnostico_de_credenciais_ok(cliente, http):
    http.enfileirar(resposta_soap("<bm:ok/>", transacao="tx-ok"))
    resultado = cliente.testar_credenciais()
    assert resultado["tls"] and resultado["usuario_senha"] and resultado["perfil"]
    assert "tx-ok" in resultado["mensagem"]
