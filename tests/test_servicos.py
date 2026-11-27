"""Leitura das respostas dos serviços, regras de parâmetros e utilitários."""
import csv

import pytest

import ccee_client
from ccee_client import CCEEFault, ResultadoRelatorio, _col, _norm, _num, _split_csv_line
from conftest import RespostaHTTP, falha_soap, resposta_soap

EVENTOS = (
    "<bm:listarDivulgacaoEventoContabilResponse><bm:divulgacoes>"
    "<bo:divulgacaoEventoContabil><bo:eventoContabil><bo:codigo>202607010000</bo:codigo>"
    "<bo:nome>2026_07 - LIQUIDA&amp;Ccedil;&amp;Atilde;O MCP</bo:nome>"
    "<bo:periodoReferencia><bo:mesAno>2026-07</bo:mesAno></bo:periodoReferencia></bo:eventoContabil></bo:divulgacaoEventoContabil>"
    "</bm:divulgacoes></bm:listarDivulgacaoEventoContabilResponse>"
)

RELATORIOS = (
    "<bm:listarRelatorioResponse><bm:relatorios><bo:relatorio>"
    "<bo:id>14</bo:id><bo:nome>LFN001</bo:nome><bo:descricao>Liquida&amp;ccedil;&amp;atilde;o Financeira</bo:descricao>"
    "<bo:periodo><bo:inicio>2026-07-01</bo:inicio><bo:fim>2026-07-31</bo:fim></bo:periodo>"
    "<bo:quadros>"
    "<bo:quadro><bo:id>101</bo:id><bo:nome>Q1</bo:nome><bo:descricao>Datas</bo:descricao>"
    "<bo:parametros><bo:parametro><bo:nome>CODIGO_EVENTO_CONTABIL</bo:nome></bo:parametro></bo:parametros></bo:quadro>"
    "<bo:quadro><bo:id>102</bo:id><bo:nome>Q2</bo:nome><bo:descricao>Valores por agente</bo:descricao>"
    "<bo:parametros><bo:parametro><bo:nome>CODIGO_EVENTO_CONTABIL</bo:nome></bo:parametro>"
    "<bo:parametro><bo:nome>CODIGO_AGENTE</bo:nome></bo:parametro></bo:parametros></bo:quadro>"
    "</bo:quadros></bo:relatorio></bm:relatorios></bm:listarRelatorioResponse>"
)


def resultado(*linhas: str) -> str:
    valores = "".join(f"<bo:valor>{linha}</bo:valor>" for linha in linhas)
    return (
        "<bm:listarResultadoRelatorioResponse><bm:resultados><bo:resultadoRelatorio>"
        "<bo:cabecalho>'EVENTO','CNPJ','AGENTE','VALOR A LIQUIDAR'</bo:cabecalho>"
        "<bo:relatorio><bo:nome>LFN001</bo:nome><bo:quadros><bo:quadro><bo:nome>Q2</bo:nome></bo:quadro></bo:quadros></bo:relatorio>"
        f"<bo:valores>{valores}</bo:valores></bo:resultadoRelatorio></bm:resultados></bm:listarResultadoRelatorioResponse>"
    )


def test_eventos_contabeis_sao_lidos_com_acentos(cliente, http):
    http.enfileirar(resposta_soap(EVENTOS))
    eventos = cliente.listar_divulgacao_evento_contabil(mes_ano="2026-07")
    assert eventos == [{"codigo": "202607010000", "nome": "2026_07 - LIQUIDAÇÃO MCP", "mes_ano": "2026-07"}]
    assert "<bo:mesAno>2026-07</bo:mesAno>" in http.chamadas[0]["corpo"]


def test_sem_dados_devolve_lista_vazia_em_vez_de_erro(cliente, http):
    http.enfileirar(RespostaHTTP(falha_soap("3001", "Nenhum registro encontrado"), 500))
    assert cliente.listar_divulgacao_evento_contabil(mes_ano="2030-01") == []


def test_outros_erros_nao_sao_engolidos(cliente, http):
    http.enfileirar(RespostaHTTP(falha_soap("4001", "Parametro(s) incorreto(s)"), 500))
    with pytest.raises(CCEEFault):
        cliente.listar_relatorio("202607010000")


def test_relatorios_trazem_quadros_e_parametros(cliente, http):
    http.enfileirar(resposta_soap(RELATORIOS))
    relatorios = cliente.listar_relatorio("202607010000")
    assert len(relatorios) == 1
    lfn = relatorios[0]
    assert (lfn["id"], lfn["nome"], lfn["descricao"]) == ("14", "LFN001", "Liquidação Financeira")
    assert [q["nome"] for q in lfn["quadros"]] == ["Q1", "Q2"]
    assert lfn["quadros"][1]["parametros"] == ["CODIGO_EVENTO_CONTABIL", "CODIGO_AGENTE"]


def test_resultado_junta_as_paginas_e_respeita_virgula_dentro_do_texto(cliente, http, tmp_path):
    http.enfileirar(
        resposta_soap(resultado("'2026_07 - LIQUIDAÇÃO MCP','12345678000199','EMPRESA FICTICIA, MATRIZ','-1897.11'"), pagina=1, total_paginas=2),
        resposta_soap(resultado("'2026_07 - LIQUIDAÇÃO MCP','98765432000188','OUTRA EMPRESA','250.00'"), pagina=2, total_paginas=2),
    )
    r = cliente.listar_resultado_relatorio("202607010000", 14, 102, {"CODIGO_AGENTE": 12345})
    assert (r.relatorio_nome, r.quadro_nome) == ("LFN001", "Q2")
    assert r.cabecalho == ["EVENTO", "CNPJ", "AGENTE", "VALOR A LIQUIDAR"]
    assert [linha[2] for linha in r.linhas] == ["EMPRESA FICTICIA, MATRIZ", "OUTRA EMPRESA"]
    assert r.como_dicts()[0]["VALOR A LIQUIDAR"] == "-1897.11"

    arquivo = tmp_path / "lfn001.csv"
    r.para_csv(str(arquivo))
    with open(arquivo, encoding="utf-8-sig", newline="") as f:
        linhas = list(csv.reader(f, delimiter=";"))
    assert linhas[0] == r.cabecalho and len(linhas) == 3


def test_consulta_por_sigla_envia_so_os_parametros_exigidos(cliente, http):
    """O código do evento vai no próprio pedido; mandá-lo de novo, ou mandar parâmetro sobrando, a plataforma recusa."""
    http.enfileirar(resposta_soap(RELATORIOS), resposta_soap(resultado("'EV','1','A','1.00'")))
    saida = cliente.consultar_relatorio("202607010000", "lfn001", "q2", {"CODIGO_AGENTE": 12345, "SOBRANDO": "x"})
    assert len(saida) == 1 and saida[0].linhas == [["EV", "1", "A", "1.00"]]
    pedido = http.chamadas[1]["corpo"]
    assert "<bo:nome>CODIGO_AGENTE</bo:nome><bo:valor>12345</bo:valor>" in pedido
    assert "CODIGO_EVENTO_CONTABIL" not in pedido
    assert "SOBRANDO" not in pedido
    assert "<bo:id>102</bo:id>" in pedido and "<bo:id>14</bo:id>" in pedido


def test_consulta_avisa_quando_falta_parametro_relatorio_ou_quadro(cliente, http):
    http.enfileirar(resposta_soap(RELATORIOS))
    with pytest.raises(ValueError, match="CODIGO_AGENTE"):
        cliente.consultar_relatorio("202607010000", "LFN001", "Q2", {})
    http.enfileirar(resposta_soap(RELATORIOS))
    with pytest.raises(ValueError, match="nao encontrado"):
        cliente.consultar_relatorio("202607010000", "XYZ999")
    http.enfileirar(resposta_soap(RELATORIOS))
    with pytest.raises(ValueError, match="Quadro"):
        cliente.consultar_relatorio("202607010000", "LFN001", "Q9")


def test_medidas_horarias_usam_o_servico_v1(cliente, http):
    corpo = (
        "<bm:listarMedidaResponse><bm:medidas><bm:medida>"
        "<bo:pontoMedicao><bo:codigo>RSFICTENTR101P</bo:codigo></bo:pontoMedicao>"
        "<bo:periodo><bo:inicio>2026-08-31T23:00:00-03:00</bo:inicio><bo:fim>2026-09-01T00:00:00-03:00</bo:fim></bo:periodo>"
        "<bo:subTipo>L</bo:subTipo><bo:status>HCC</bo:status>"
        "<bo:consumoAtivo>12.5</bo:consumoAtivo><bo:geracaoAtiva>0</bo:geracaoAtiva>"
        "<bo:consumoReativo>3.25</bo:consumoReativo><bo:geracaoReativo></bo:geracaoReativo>"
        "</bm:medida></bm:medidas></bm:listarMedidaResponse>"
    )
    http.enfileirar(resposta_soap(corpo, v1=True))
    medidas = cliente.listar_medida("RSFICTENTR101P", "2026-09-01T00:00:00", "2026-09-01T00:00:00")
    assert http.chamadas[0]["url"].endswith("/ws/medc/ListarMedidaBSv1")
    assert medidas == [{
        "data_hora": "2026-09-01T00:00:00", "ponto": "RSFICTENTR101P", "subtipo": "L", "status": "HCC",
        "consumo_ativo": 12.5, "geracao_ativa": 0.0, "consumo_reativo": 3.25, "geracao_reativo": 0.0,
    }]


def test_resumo_financeiro_escolhe_o_evento_certo_e_le_os_valores(cliente, monkeypatch):
    eventos = [
        {"codigo": "E-RECONT", "nome": "2026_07 - RECONTABILIZAÇÃO", "mes_ano": "2026-07"},
        {"codigo": "E-CONT", "nome": "2026_07 - CONTABILIZAÇÃO", "mes_ano": "2026-07"},
        {"codigo": "E-LIQ", "nome": "2026_07 - LIQUIDAÇÃO MCP", "mes_ano": "2026-07"},
    ]
    monkeypatch.setattr(cliente, "listar_divulgacao_evento_contabil", lambda **kw: eventos)

    def consultar(evento, sigla, quadro, parametros, **kw):
        if (evento, sigla, quadro) == ("E-LIQ", "LFN001", "Q2"):
            return [ResultadoRelatorio("14", "LFN001", "102", "Q2",
                                       ["AGENTE", "CNPJ", "VALOR A LIQUIDAR", "VALOR LIQUIDADO", "INADIMPLÊNCIA (R$)"],
                                       [["EMPRESA FICTICIA", "12345678000199", "-1897.11", "-1897.11", "0"]])]
        return []

    monkeypatch.setattr(cliente, "consultar_relatorio", consultar)
    resumo = cliente.resumo_financeiro("2026-07", 12345)
    assert resumo["eventos"]["liquidacao_mcp"] == "E-LIQ"
    assert resumo["eventos"]["contabilizacao"] == "E-CONT", "a recontabilização não pode ser confundida com a contabilização"
    assert resumo["eventos"]["aporte_garantias"] is None
    assert (resumo["agente"], resumo["cnpj"]) == ("EMPRESA FICTICIA", "12345678000199")
    assert resumo["valor_a_liquidar"] == -1897.11 and resumo["inadimplencia"] == 0.0
    assert resumo["garantia_ajustada"] is None, "relatório ainda não divulgado fica como None"


def test_utilitarios_de_texto_e_numero():
    assert _split_csv_line("'A','B, C','D'") == ["A", "B, C", "D"]
    assert _split_csv_line("'A&amp;B','C'") == ["A&B", "C"]
    assert _split_csv_line("") == []
    assert _num("1,5") == 1.5 and _num("-10.25") == -10.25
    assert _num("") is None and _num(None) is None and _num("abc") is None
    assert _norm("Liquidação") == "LIQUIDACAO"
    linha = {"Valor a Liquidar (R$)": "1", "VALOR LIQUIDADO": "2", "Observação do valor liquidado": "3"}
    assert _col(linha, "valor liquidado") == "2", "nome igual vem antes de nome que só contém o texto"
    assert _col(linha, "valor a liq") == "1"
    assert _col(linha, "não existe") is None


def test_catalogo_de_servicos_e_relatorios():
    assert "listarRelatorio" in ccee_client.SERVICOS["RelatorioBSv2"]
    assert set(ccee_client.RELATORIOS_FINANCEIROS) <= set(ccee_client.RELATORIOS_DRI)
