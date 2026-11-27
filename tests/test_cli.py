"""Partes da linha de comando que não dependem da rede."""
from pathlib import Path

import pytest

import ccee

RAIZ = Path(__file__).resolve().parents[1]


def test_lista_de_relatorios_marca_os_financeiros(capsys):
    assert ccee.main(["lista"]) == 0
    saida = capsys.readouterr().out
    assert " * LFN001" in saida
    assert "   MED003" in saida


def test_parametros_nome_igual_valor():
    assert ccee.parse_params(["CODIGO_AGENTE=12345", "FILTRO=a=b"]) == {"CODIGO_AGENTE": "12345", "FILTRO": "a=b"}
    assert ccee.parse_params(None) == {}
    with pytest.raises(SystemExit):
        ccee.parse_params(["SEM_VALOR"])


def test_arquivo_de_clientes_de_exemplo_e_lido():
    clientes = ccee.carregar_clientes(str(RAIZ / "clientes.exemplo.csv"))
    assert [c["sigla"] for c in clientes] == ["EMPRESA A", "EMPRESA B"]
    assert clientes[0]["codigo_agente"] == "11111" and clientes[0]["codigo_perfil"] == "22222"


def test_arquivo_de_clientes_inexistente_nao_quebra():
    assert ccee.carregar_clientes(str(RAIZ / "nao-existe.csv")) == []


def test_tabela_alinha_colunas(capsys):
    ccee.tabela([{"codigo": "1", "nome": "Primeiro"}, {"codigo": "22", "nome": "Segundo"}])
    linhas = capsys.readouterr().out.splitlines()
    assert linhas[0].startswith("codigo | nome")
    assert linhas[-1] == "(2 linha(s))"
