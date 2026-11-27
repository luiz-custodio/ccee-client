# -*- coding: utf-8 -*-
"""
Cliente Python para a Plataforma de Integracao da CCEE (web services SOAP).

Cobre o fluxo completo de consulta a DRI (Divulgacao de Resultados e Informacoes):
  1. listar_divulgacao_evento_contabil  -> eventos contabeis divulgados (por mes/ano)
  2. listar_relatorio                   -> relatorios mapeados (LFN001, GFN001, SUM001, PEN001...) e seus quadros
  3. listar_resultado_relatorio         -> valores (linhas) de um quadro de relatorio
Alem de: acronimos (listar_acronimo / listar_resultado_acronimo), cadastro
(listar_participante_mercado / listar_perfil_participante_mercado) e chamada generica (call).

Seguranca (obrigatoria pela CCEE):
  - TLS mutuo: certificado ICP-Brasil cadastrado na CCEE (certificado.pem + chave.key)
  - WS-Security UsernameToken: usuario = CNPJ (14 digitos) e senha sistemica
  - Header mh:codigoPerfilAgente: perfil proprio ou de agente representado

Referencias: docs/guia.md.
"""
from __future__ import annotations

import csv
import io
import os
import re
import html
import time
from dataclasses import dataclass, field
from typing import Any, Dict, Iterator, List, Optional, Sequence, Tuple

import requests
from lxml import etree

# --------------------------------------------------------------------------- #
# Namespaces
# --------------------------------------------------------------------------- #
NS = {
    "soapenv": "http://schemas.xmlsoap.org/soap/envelope/",
    "oas": "http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-wssecurity-secext-1.0.xsd",
    "mh": "http://xmlns.energia.org.br/MH/v2",
    "bm": "http://xmlns.energia.org.br/BM/v2",
    "bo": "http://xmlns.energia.org.br/BO/v2",
    "fm": "http://xmlns.energia.org.br/FM/v2",
}

# Servicos antigos (v1, ex. /ws/medc/ListarMedidaBSv1) usam os mesmos prefixos com namespaces v1
NS_V1 = {
    "soapenv": NS["soapenv"],
    "oas": NS["oas"],
    "mh": "http://xmlns.energia.org.br/MH/v1",
    "bm": "http://xmlns.energia.org.br/BM/v1",
    "bo": "http://xmlns.energia.org.br/BO/v1",
}

AMBIENTES = {
    "producao": "https://servicos.ccee.org.br:443",
    "piloto": "https://piloto-servicos.ccee.org.br:443",
}

# Servicos v2 conhecidos (caminho -> operacoes). Fonte: WSDLs em docs/wsdl e Postman collection oficial.
SERVICOS = {
    "DivulgacaoEventoContabilBSv2": ["listarDivulgacaoEventoContabil", "obterDivulgacaoEventoContabil"],
    "RelatorioBSv2": ["listarRelatorio"],
    "ResultadoRelatorioBSv2": ["listarResultadoRelatorio"],
    "AcronimoBSv2": ["listarAcronimo"],
    "ResultadoBSv2": ["listarResultado"],
    "ParticipanteMercadoBSv2": ["listarParticipanteMercado", "obterParticipanteMercado"],
    "PerfilParticipanteMercadoBSv2": ["listarPerfilParticipanteMercado"],
    "ContratoBSv2": ["listarContrato", "obterContrato"],
    "MontanteEnergiaBSv2": ["listarMontanteEnergia"],
    "PontoMedicaoBSv2": ["listarPontoMedicao", "obterPontoMedicao"],
    "AtivoMedicaoBSv2": ["listarAtivoMedicao"],
    "ParcelaCargaBSv2": ["listarParcelaCarga"],
    "ParcelaUsinaBSv2": ["listarParcelaUsina"],
    "TopologiaBSv2": ["listarTopologia"],
    "MedidaCincoMinutosBSv2": ["listarMedidaCincoMinutos"],
    "ListarMedidaBSv1": ["listarMedida"],  # caminho /ws/medc/ e namespaces v1 (call(..., caminho="/ws/medc/", v1=True))
    "EventoNotificacaoBSv2": ["listarEventoNotificacao"],
    "PreferenciaNotificacaoBSv2": ["listarPreferenciaNotificacao"],
    "ResultadoNotificacaoBSv2": ["listarResultadoNotificacao"],
}

# Relatorios da DRI disponiveis na Plataforma (Lista oficial v1.9 - 30/06/2023)
RELATORIOS_DRI = {
    "CTO001": "Contratos ACR e ACL - Por semana e patamar",
    "CTO003": "Contratos ACR e ACL - Por total sumarizado",
    "MED002": "Informacoes das usinas do agente",
    "MED003": "Medicao da Geracao e Consumo",
    "MED004": "Medicao Geral da Geracao x Consumo",
    "SUM001": "Sumario",
    "LFN001": "Liquidacao Financeira (pre-liquidacao MCP: valores a pagar/receber no mes)",
    "LFN002": "Resultado da Liquidacao Financeira (pos-liquidacao; dados ate out/2022, depois usar LFN001)",
    "LFMVE001": "Resultado da Liquidacao do Mecanismo de Venda de Excedente",
    "LFRES001": "Liquidacao da Energia de Reserva",
    "LFRES003": "Liquidacao de Energia de Reserva - Consumo",
    "LFPEN001": "Liquidacao de Penalidades",
    "DCT001": "Desconto Mensal de Energia Incentivada",
    "DCT002": "Desconto Mensal de Energia Incentivada para Autoprodutor, Consumidor Livre e/ou Especial",
    "DCT004": "Relacao de Vendedores de Energia Incentivada",
    "DCT006": "Saldos de Energia Incentivada",
    "PEN001": "Penalidade de Insuficiencia de Lastro de Energia - Geracao, Comercializacao e Distribuicao",
    "BEG001": "Balanco Energetico",
    "GFN001": "Garantia Financeira",
    "VCA001": "Memoria do Calculo de Votos e Contribuicao Associativa",
    "RV001": "Receita de Venda Consolidada Mensal e Ajustes",
    "RV002": "Detalhamento da Receita de Venda",
    "RV003": "Ressarcimentos, Multas e Indenizacoes",
    "ENC001": "Relatorio de Encargos a Receber",
    "ENC002": "Relatorio de Encargos a Pagar",
    "CVU001": "Custo do Combustivel para PMO",
    "CVU002": "Custo Variavel Unitario para PMO",
}

# Parcelas do resultado no SUM001 Q1 (acronimos da CCEE) e o que significam
COMPONENTES_SUM001 = {
    "TM_MCP": "Resultado no Mercado de Curto Prazo: diferenca entre contratos registrados e consumo medido, valorada ao PLD (positivo = sobra vendida / credito; negativo = compra no MCP / debito)",
    "COMPENSACAO_MRE": "Compensacao do MRE (so geradores hidraulicos)",
    "TAJ_EF": "Ajustes de exposicoes financeiras (diferenca de PLD entre submercados)",
    "ENCARGOS": "Encargos consolidados (ESS, EER, etc.)",
    "TAJ_AR": "Ajustes de alivio retroativo",
    "RES_EXP_MRE": "Resultado da exportacao do MRE",
    "ECD": "Efeito da contratacao por disponibilidade (CCEAR-D)",
    "AJU_RECON": "Ajuste decorrente de recontabilizacoes de meses anteriores",
    "MCSD_XP": "Ajuste do MCSD ex-post",
    "RES_PRE": "Resultado preliminar",
    "RESULTADO": "Resultado final da contabilizacao do mes",
    "ECCGF": "Efeito das cotas de garantia fisica (usinas cotistas)",
    "ECCEN": "Efeito das cotas de energia nuclear (Angra 1 e 2, rateado entre consumidores)",
    "AJU_INAD_DSS": "Rateio da inadimplencia de agentes desligados sem sucessao",
    "RES_EXCD_ER": "Excedente financeiro da energia de reserva",
    "E_DESC": "Efeito dos custos pelo descolamento entre PLD e CMO",
    "EC_IT": "Efeito da contratacao de Itaipu",
    "ERRH": "Repasse do risco hidrologico (GSF)",
    "AJU_SIM": "Ajuste decorrente de simulacoes",
}

# Trechos de mensagem que identificam erro transitorio do lado da CCEE (vale retentar)
TRANSITORIOS = ("ORA-28112", "errorCode>1003<", "errorCode>1001<", "could not extract ResultSet", "Dynamic backend host")

# Parametros de quadro que a CCEE resolve sozinha a partir do envelope (NAO enviar em bo:parametros)
PARAMETROS_IMPLICITOS = {"CODIGO_EVENTO_CONTABIL"}

# Relatorios mais uteis para acompanhar cobranca / inadimplencia / obrigacoes financeiras
RELATORIOS_FINANCEIROS = ["LFN001", "LFN002", "GFN001", "PEN001", "LFPEN001", "ENC001", "ENC002", "SUM001", "RV001", "RV003"]


# --------------------------------------------------------------------------- #
# Excecoes / estruturas
# --------------------------------------------------------------------------- #
class CCEEFault(Exception):
    """SOAP Fault devolvido pela Plataforma de Integracao."""

    def __init__(self, code: str, message: str, uri: str = "", transaction_id: str = "", faultstring: str = "", raw: str = ""):
        self.code = code
        self.message = message
        self.uri = uri
        self.transaction_id = transaction_id
        self.faultstring = faultstring
        self.raw = raw
        super().__init__(f"CCEE erro {code} ({faultstring}): {message} [uri={uri} transactionId={transaction_id}]")

    @property
    def sem_dados(self) -> bool:
        return str(self.code) == "3001"


@dataclass
class Paginacao:
    numero: int = 1
    quantidade_itens: int = 0
    total_paginas: int = 1
    quantidade_total_itens: int = 0


@dataclass
class Resposta:
    root: etree._Element
    body: etree._Element
    paginacao: Paginacao
    transaction_id: str = ""
    raw: str = ""


@dataclass
class ResultadoRelatorio:
    relatorio_id: str
    relatorio_nome: str
    quadro_id: str
    quadro_nome: str
    cabecalho: List[str]
    linhas: List[List[str]] = field(default_factory=list)

    def como_dicts(self) -> List[Dict[str, str]]:
        return [dict(zip(self.cabecalho, l)) for l in self.linhas]

    def para_csv(self, caminho: str, sep: str = ";") -> None:
        with open(caminho, "w", newline="", encoding="utf-8-sig") as f:
            w = csv.writer(f, delimiter=sep)
            w.writerow(self.cabecalho)
            w.writerows(self.linhas)


# --------------------------------------------------------------------------- #
# Utilitarios XML
# --------------------------------------------------------------------------- #
def _t(el: Optional[etree._Element], path: str, default: str = "", ns: Optional[Dict[str, str]] = None) -> str:
    """Texto de um sub-elemento (xpath com prefixos bo/bm/mh; ns=NS_V1 para respostas de servicos v1), ou default."""
    if el is None:
        return default
    r = el.xpath(f"string({path})", namespaces=ns or NS)
    r = (r or "").strip()
    return r if r else default


def _split_csv_line(line: str) -> List[str]:
    """As linhas de valores da DRI vem como: 'A','B','C' (aspas simples, separadas por virgula)."""
    line = html.unescape(line or "").strip()
    if not line:
        return []
    try:
        return next(csv.reader(io.StringIO(line), quotechar="'", skipinitialspace=True))
    except Exception:
        return [p.strip().strip("'") for p in line.split(",")]


def _x(s: Any) -> str:
    """Escapa texto para XML."""
    return html.escape("" if s is None else str(s), quote=True)


# --------------------------------------------------------------------------- #
# Cliente
# --------------------------------------------------------------------------- #
class CCEEClient:
    def __init__(
        self,
        username: str,
        password: str,
        codigo_perfil_agente: Optional[str] = None,
        cert: str = "certificado.pem",
        key: str = "chave.key",
        ambiente: str = "producao",
        base_url: Optional[str] = None,
        versao: str = "2.1",
        timeout: int = 180,
        verify: bool | str = True,
        debug: bool = False,
        tentativas: int = 6,
        espera_retentativa: float = 5.0,
    ):
        self.tentativas = max(1, tentativas)
        self.espera_retentativa = espera_retentativa
        self.username = str(username).strip()
        self.password = password
        self.codigo_perfil_agente = str(codigo_perfil_agente).strip() if codigo_perfil_agente else None
        self.base_url = (base_url or AMBIENTES[ambiente]).rstrip("/")
        self.versao = versao
        self.timeout = timeout
        self.debug = debug
        self.session = requests.Session()
        self.session.cert = (cert, key)
        self.session.verify = verify
        self.ultimo_request: str = ""
        self.ultima_resposta: str = ""

    # ------------------------------------------------------------------ #
    @classmethod
    def from_env(cls, dotenv_path: Optional[str] = None, **kw) -> "CCEEClient":
        """Le credenciais do .env (SOAP_USER, SOAP_PASS, CCEE_PERFIL_AGENTE, CCEE_CERT, CCEE_KEY, CCEE_AMBIENTE)."""
        try:
            from dotenv import load_dotenv

            load_dotenv(dotenv_path or os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env"))
        except ImportError:
            pass
        here = os.path.dirname(os.path.abspath(__file__))
        user = os.getenv("SOAP_USER", "")
        # A CCEE exige o CNPJ completo, com 14 digitos e sem pontuacao.
        user = re.sub(r"\D", "", user)
        return cls(
            username=user,
            password=os.getenv("SOAP_PASS", ""),
            codigo_perfil_agente=kw.pop("codigo_perfil_agente", None) or os.getenv("CCEE_PERFIL_AGENTE") or None,
            cert=os.getenv("CCEE_CERT", os.path.join(here, "certificado.pem")),
            key=os.getenv("CCEE_KEY", os.path.join(here, "chave.key")),
            ambiente=os.getenv("CCEE_AMBIENTE", "producao"),
            **kw,
        )

    # ------------------------------------------------------------------ #
    def envelope(self, body_xml: str, pagina: int = 1, itens: int = 100, codigo_perfil_agente: Optional[str] = None, v1: bool = False) -> str:
        perfil = codigo_perfil_agente or self.codigo_perfil_agente
        perfil_xml = f"<mh:codigoPerfilAgente>{_x(perfil)}</mh:codigoPerfilAgente>" if perfil else ""
        if v1:  # servicos v1 (ListarMedidaBSv1): header so com perfil + seguranca, sem versao/paginacao
            return (
                '<soapenv:Envelope xmlns:soapenv="{soapenv}" xmlns:oas="{oas}" xmlns:mh="{mh}" xmlns:bm="{bm}" xmlns:bo="{bo}">'
                "<soapenv:Header><mh:messageHeader>{perfil}</mh:messageHeader>"
                "<oas:Security><oas:UsernameToken>"
                "<oas:Username>{user}</oas:Username><oas:Password>{pwd}</oas:Password>"
                "</oas:UsernameToken></oas:Security></soapenv:Header>"
                "<soapenv:Body>{body}</soapenv:Body></soapenv:Envelope>"
            ).format(perfil=perfil_xml, user=_x(self.username), pwd=_x(self.password), body=body_xml, **NS_V1)
        return (
            '<soapenv:Envelope xmlns:soapenv="{soapenv}" xmlns:oas="{oas}" xmlns:mh="{mh}" xmlns:bm="{bm}" xmlns:bo="{bo}">'
            "<soapenv:Header>"
            "<mh:messageHeader>{perfil}<mh:versao>{versao}</mh:versao></mh:messageHeader>"
            "<oas:Security><oas:UsernameToken>"
            "<oas:Username>{user}</oas:Username><oas:Password>{pwd}</oas:Password>"
            "</oas:UsernameToken></oas:Security>"
            "<mh:paginacao><mh:numero>{pagina}</mh:numero><mh:quantidadeItens>{itens}</mh:quantidadeItens></mh:paginacao>"
            "</soapenv:Header>"
            "<soapenv:Body>{body}</soapenv:Body>"
            "</soapenv:Envelope>"
        ).format(
            perfil=perfil_xml, versao=self.versao, user=_x(self.username), pwd=_x(self.password),
            pagina=pagina, itens=itens, body=body_xml, **NS,
        )

    def call(
        self,
        servico: str,
        operacao: str,
        body_xml: str,
        pagina: int = 1,
        itens: int = 100,
        codigo_perfil_agente: Optional[str] = None,
        caminho: str = "/ws/v2/",
        v1: bool = False,
    ) -> Resposta:
        """Chamada generica. servico ex.: 'RelatorioBSv2'; operacao ex.: 'listarRelatorio' (vai no SOAPAction).
        v1=True para servicos com namespaces v1 (ex. caminho='/ws/medc/', servico='ListarMedidaBSv1')."""
        url = f"{self.base_url}{caminho}{servico}"
        payload = self.envelope(body_xml, pagina, itens, codigo_perfil_agente, v1=v1)
        self.ultimo_request = payload
        headers = {"Content-Type": "text/xml; charset=utf-8", "SOAPAction": operacao}
        # Erros transitorios observados em producao: 1003 (ORA-28112 "failed to execute policy function"), 1001, 9999.
        # Retentativa com espera progressiva antes de desistir.
        for tentativa in range(1, self.tentativas + 1):
            if self.debug:
                print(f">>> POST {url} [{operacao}] pagina={pagina} tentativa={tentativa}")
            try:
                r = self.session.post(url, data=payload.encode("utf-8"), headers=headers, timeout=self.timeout)
            except (requests.exceptions.ConnectionError, requests.exceptions.Timeout) as e:
                if tentativa == self.tentativas:
                    raise
                time.sleep(self.espera_retentativa * tentativa)
                continue
            transitorio = r.status_code >= 500 and any(t in r.text for t in TRANSITORIOS)
            if r.status_code == 429:  # limite de requisicoes (WAF/rate limit): esperar bem mais antes de repetir
                transitorio = True
            if transitorio and tentativa < self.tentativas:
                espera = (60 * tentativa) if r.status_code == 429 else (self.espera_retentativa * tentativa)
                if self.debug:
                    print(f"<<< erro transitorio HTTP {r.status_code} (tentativa {tentativa}); aguardando {espera}s")
                time.sleep(espera)
                continue
            break
        self.ultima_resposta = r.text
        if self.debug:
            print(f"<<< HTTP {r.status_code} ({len(r.content)} bytes)")
        try:
            root = etree.fromstring(r.content)
        except etree.XMLSyntaxError as e:
            raise CCEEFault("HTTP", f"Resposta nao-XML (HTTP {r.status_code}): {r.text[:300]}", url, "", "", r.text) from e
        fault = root.find(".//soapenv:Fault", NS)
        if fault is not None:
            detail = fault.find("detail")
            code = _t(detail, ".//*[local-name()='errorCode']") or fault.findtext("faultcode", "")
            msg = _t(detail, ".//*[local-name()='message']") or fault.findtext("faultstring", "")
            uri = _t(detail, ".//*[local-name()='uri']")
            tid = _t(detail, ".//*[local-name()='transactionId']")
            raise CCEEFault(code, html.unescape(msg), uri, tid, fault.findtext("faultstring", ""), r.text)
        body = root.find("soapenv:Body", NS)
        pag = Paginacao(
            numero=int(_t(root, "soapenv:Header/mh:paginacao/mh:numero", "1") or 1),
            quantidade_itens=int(_t(root, "soapenv:Header/mh:paginacao/mh:quantidadeItens", "0") or 0),
            total_paginas=int(_t(root, "soapenv:Header/mh:paginacao/mh:totalPaginas", "1") or 1),
            quantidade_total_itens=int(_t(root, "soapenv:Header/mh:paginacao/mh:quantidadeTotalItens", "0") or 0),
        )
        tid = _t(root, "soapenv:Header/*[local-name()='messageHeader']/*[local-name()='transactionId']")
        return Resposta(root=root, body=body, paginacao=pag, transaction_id=tid, raw=r.text)

    def call_paginas(self, servico: str, operacao: str, body_xml: str, itens: int = 100, max_paginas: int = 10000, **kw) -> Iterator[Resposta]:
        """Itera automaticamente por todas as paginas."""
        pagina = 1
        while pagina <= max_paginas:
            resp = self.call(servico, operacao, body_xml, pagina=pagina, itens=itens, **kw)
            yield resp
            if pagina >= (resp.paginacao.total_paginas or 1):
                break
            pagina += 1

    # ------------------------------------------------------------------ #
    # Diagnostico
    # ------------------------------------------------------------------ #
    def testar_credenciais(self, codigo_perfil_agente: Optional[str] = None) -> Dict[str, Any]:
        """Valida TLS mutuo + usuario/senha + perfil. Retorna dict com status de cada etapa."""
        out = {"tls": False, "usuario_senha": False, "perfil": False, "mensagem": ""}
        body = "<bm:listarAcronimoRequest/>"
        try:
            resp = self.call("AcronimoBSv2", "listarAcronimo", body, itens=1, codigo_perfil_agente=codigo_perfil_agente)
            out.update(tls=True, usuario_senha=True, perfil=True, mensagem=f"OK (transactionId={resp.transaction_id})")
        except CCEEFault as e:
            out["tls"] = True
            m = e.message.lower()
            if "usuario ou senha" in m:
                out["mensagem"] = e.message
            elif "codigoperfilagente" in m:
                out["usuario_senha"] = True
                out["mensagem"] = e.message
            elif e.sem_dados:
                out.update(usuario_senha=True, perfil=True, mensagem="Autenticado (servico sem dados: " + e.message + ")")
            else:
                out.update(usuario_senha=True, perfil=True, mensagem=f"Autenticado; erro de negocio: {e}")
        except requests.exceptions.SSLError as e:
            out["mensagem"] = f"Falha TLS/certificado: {e}"
        return out

    # ------------------------------------------------------------------ #
    # DRI - eventos contabeis
    # ------------------------------------------------------------------ #
    def listar_divulgacao_evento_contabil(self, mes_ano: Optional[str] = None, codigo: Optional[str] = None, **kw) -> List[Dict[str, str]]:
        """Eventos contabeis divulgados. mes_ano no formato 'AAAA-MM'. Retorna [{codigo, nome, mes_ano}]."""
        filtros = ""
        if codigo:
            filtros += f"<bo:codigo>{_x(codigo)}</bo:codigo>"
        if mes_ano:
            filtros += f"<bo:periodoReferencia><bo:mesAno>{_x(mes_ano)}</bo:mesAno></bo:periodoReferencia>"
        body = (
            "<bm:listarDivulgacaoEventoContabilRequest><bm:divulgacaoEventoContabil>"
            f"<bo:eventoContabil>{filtros}</bo:eventoContabil>"
            "</bm:divulgacaoEventoContabil></bm:listarDivulgacaoEventoContabilRequest>"
        )
        eventos: List[Dict[str, str]] = []
        try:
            for resp in self.call_paginas("DivulgacaoEventoContabilBSv2", "listarDivulgacaoEventoContabil", body, **kw):
                for ev in resp.body.xpath(".//bo:divulgacaoEventoContabil/bo:eventoContabil", namespaces=NS):
                    eventos.append({
                        "codigo": _t(ev, "bo:codigo"),
                        "nome": html.unescape(_t(ev, "bo:nome")),
                        "mes_ano": _t(ev, "bo:periodoReferencia/bo:mesAno"),
                    })
        except CCEEFault as e:
            if not e.sem_dados:
                raise
        return eventos

    # ------------------------------------------------------------------ #
    # DRI - relatorios
    # ------------------------------------------------------------------ #
    def listar_relatorio(self, evento_contabil: str, **kw) -> List[Dict[str, Any]]:
        """Relatorios mapeados para um evento contabil, com quadros e parametros exigidos."""
        body = (
            "<bm:listarRelatorioRequest><bm:eventoContabil>"
            f"<bo:codigo>{_x(evento_contabil)}</bo:codigo>"
            "</bm:eventoContabil></bm:listarRelatorioRequest>"
        )
        rels: List[Dict[str, Any]] = []
        try:
            for resp in self.call_paginas("RelatorioBSv2", "listarRelatorio", body, **kw):
                for r in resp.body.xpath(".//bm:relatorios/bo:relatorio", namespaces=NS):
                    quadros = []
                    for q in r.xpath("bo:quadros/bo:quadro", namespaces=NS):
                        quadros.append({
                            "id": _t(q, "bo:id"),
                            "nome": _t(q, "bo:nome"),
                            "descricao": html.unescape(_t(q, "bo:descricao")),
                            "parametros": [p.text.strip() for p in q.xpath("bo:parametros/bo:parametro/bo:nome", namespaces=NS) if p.text],
                        })
                    rels.append({
                        "id": _t(r, "bo:id"),
                        "nome": _t(r, "bo:nome"),
                        "descricao": html.unescape(_t(r, "bo:descricao")),
                        "periodo_inicio": _t(r, "bo:periodo/bo:inicio"),
                        "periodo_fim": _t(r, "bo:periodo/bo:fim"),
                        "quadros": quadros,
                    })
        except CCEEFault as e:
            if not e.sem_dados:
                raise
        return rels

    def listar_resultado_relatorio(
        self,
        evento_contabil: str,
        relatorio_id: str | int,
        quadro_id: str | int,
        parametros: Optional[Dict[str, Any]] = None,
        itens: int = 500,
        **kw,
    ) -> ResultadoRelatorio:
        """Valores de um quadro de relatorio da DRI (todas as paginas). parametros ex.: {'CODIGO_AGENTE': 12345}."""
        params_xml = ""
        if parametros:
            params_xml = "<bo:parametros>" + "".join(
                f"<bo:parametro><bo:nome>{_x(k)}</bo:nome><bo:valor>{_x(v)}</bo:valor></bo:parametro>" for k, v in parametros.items()
            ) + "</bo:parametros>"
        body = (
            "<bm:listarResultadoRelatorioRequest>"
            f"<bm:eventoContabil><bo:codigo>{_x(evento_contabil)}</bo:codigo></bm:eventoContabil>"
            f"<bm:quadro><bo:id>{_x(quadro_id)}</bo:id>{params_xml}</bm:quadro>"
            f"<bm:relatorio><bo:id>{_x(relatorio_id)}</bo:id></bm:relatorio>"
            "</bm:listarResultadoRelatorioRequest>"
        )
        res = ResultadoRelatorio(str(relatorio_id), "", str(quadro_id), "", [])
        try:
            for resp in self.call_paginas("ResultadoRelatorioBSv2", "listarResultadoRelatorio", body, itens=itens, **kw):
                for rr in resp.body.xpath(".//bm:resultados/bo:resultadoRelatorio", namespaces=NS):
                    if not res.cabecalho:
                        res.cabecalho = _split_csv_line(_t(rr, "bo:cabecalho"))
                        res.relatorio_nome = _t(rr, "bo:relatorio/bo:nome")
                        res.quadro_nome = _t(rr, "bo:relatorio/bo:quadros/bo:quadro/bo:nome")
                    for v in rr.xpath("bo:valores/bo:valor", namespaces=NS):
                        linha = _split_csv_line(v.text or "")
                        if linha:
                            res.linhas.append(linha)
        except CCEEFault as e:
            if not e.sem_dados:
                raise
        return res

    # Conveniencias -------------------------------------------------------
    def encontrar_relatorio(self, evento_contabil: str, sigla_ou_id: str, **kw) -> Optional[Dict[str, Any]]:
        alvo = str(sigla_ou_id).strip().upper()
        for r in self.listar_relatorio(evento_contabil, **kw):
            if r["nome"].upper() == alvo or r["id"] == alvo:
                return r
        return None

    def consultar_relatorio(
        self,
        evento_contabil: str,
        relatorio: str,
        quadro: Optional[str] = None,
        parametros: Optional[Dict[str, Any]] = None,
        **kw,
    ) -> List[ResultadoRelatorio]:
        """Consulta por sigla (ex. 'LFN001') e nome/id do quadro (ex. 'Q1'); sem quadro, consulta todos os quadros.
        Preenche CODIGO_EVENTO_CONTABIL automaticamente quando exigido."""
        rel = self.encontrar_relatorio(evento_contabil, relatorio, **kw)
        if not rel:
            raise ValueError(f"Relatorio '{relatorio}' nao encontrado no evento {evento_contabil}. Use listar_relatorio().")
        quadros = rel["quadros"]
        if quadro:
            q = str(quadro).strip().upper()
            quadros = [x for x in quadros if x["nome"].upper() == q or x["id"] == q]
            if not quadros:
                raise ValueError(f"Quadro '{quadro}' nao existe em {rel['nome']}: {[x['nome'] for x in rel['quadros']]}")
        saida = []
        for qd in quadros:
            # IMPORTANTE (testado em producao): CODIGO_EVENTO_CONTABIL NAO deve ir em bo:parametros -
            # ele e satisfeito pelo elemento bm:eventoContabil. Envia-lo provoca erro 4001 "Parametro(s) incorreto(s)".
            # Tambem testado: parametros EXTRAS (nao exigidos pelo quadro) provocam o mesmo 4001 -> enviar so os exigidos.
            exigidos = [p for p in qd["parametros"] if p not in PARAMETROS_IMPLICITOS]
            params = {k: v for k, v in (parametros or {}).items() if k in exigidos}
            faltando = [p for p in exigidos if p not in params]
            if faltando:
                raise ValueError(f"Quadro {qd['nome']} de {rel['nome']} exige parametros {faltando}. Informe em parametros=.")
            r = self.listar_resultado_relatorio(evento_contabil, rel["id"], qd["id"], params, **kw)
            r.relatorio_nome = r.relatorio_nome or rel["nome"]
            r.quadro_nome = r.quadro_nome or qd["nome"]
            saida.append(r)
        return saida

    # ------------------------------------------------------------------ #
    # DRI - acronimos
    # ------------------------------------------------------------------ #
    def listar_acronimo(self, acronimo_id: Optional[str] = None, **kw) -> List[Dict[str, Any]]:
        body = "<bm:listarAcronimoRequest/>" if not acronimo_id else (
            f"<bm:listarAcronimoRequest><bm:acronimo><bo:id>{_x(acronimo_id)}</bo:id></bm:acronimo></bm:listarAcronimoRequest>"
        )
        out: List[Dict[str, Any]] = []
        try:
            for resp in self.call_paginas("AcronimoBSv2", "listarAcronimo", body, **kw):
                for a in resp.body.xpath(".//bm:acronimos/bo:acronimo", namespaces=NS):
                    out.append({
                        "id": _t(a, "bo:id"),
                        "nome": html.unescape(_t(a, "bo:nome")),
                        "descricao": html.unescape(_t(a, "bo:descricao")),
                        "tipo": _t(a, "bo:tipo/bo:descricao"),
                        "condicoes": [c.text for c in a.xpath(".//bo:codicao/bo:nome | .//bo:condicao/bo:nome", namespaces=NS) if c.text],
                    })
        except CCEEFault as e:
            if not e.sem_dados:
                raise
        return out

    def listar_resultado_acronimo(
        self,
        acronimo_ids: Sequence[str | int],
        evento_contabil: str,
        codigo_agente: Optional[str | int] = None,
        codigos_perfil: Sequence[str | int] = (),
        condicoes: Optional[Dict[str, Any]] = None,
        **kw,
    ) -> List[Dict[str, Any]]:
        """Resultados de acronimos (dimensao mensal/semanal/horaria). Retorna [{acronimo, colunas, linhas}]."""
        acr = "".join(f"<bo:acronimo><bo:id>{_x(i)}</bo:id></bo:acronimo>" for i in acronimo_ids)
        ag = f"<bm:agentes><bo:agente><bo:codigo>{_x(codigo_agente)}</bo:codigo></bo:agente></bm:agentes>" if codigo_agente else ""
        pf = ""
        if codigos_perfil:
            pf = "<bm:participantesMercado>" + "".join(
                f"<bo:participanteMercado><bo:codigo>{_x(p)}</bo:codigo></bo:participanteMercado>" for p in codigos_perfil
            ) + "</bm:participantesMercado>"
        cond = ""
        if condicoes:
            cond = "<bm:condicoes>" + "".join(
                f"<bo:condicao><bo:nome>{_x(k)}</bo:nome><bo:valor>{_x(v)}</bo:valor></bo:condicao>" for k, v in condicoes.items()
            ) + "</bm:condicoes>"
        body = (
            f"<bm:listarResultadoRequest><bm:acronimos>{acr}</bm:acronimos>{ag}"
            f"<bm:eventoContabil><bo:codigo>{_x(evento_contabil)}</bo:codigo></bm:eventoContabil>{pf}{cond}"
            "</bm:listarResultadoRequest>"
        )
        out: List[Dict[str, Any]] = []
        try:
            for resp in self.call_paginas("ResultadoBSv2", "listarResultado", body, **kw):
                for r in resp.body.xpath(".//bm:resultados/bo:resultado", namespaces=NS):
                    colunas = _split_csv_line(_t(r, "bo:nomes/bo:nome"))
                    linhas = [_split_csv_line(i.text or "") for i in r.xpath("bo:valores/bo:valor/bo:Item", namespaces=NS)]
                    out.append({
                        "acronimo_id": _t(r, "bo:acronimos/bo:acronimo/bo:id"),
                        "acronimo": html.unescape(_t(r, "bo:acronimos/bo:acronimo/bo:nome")),
                        "colunas": colunas,
                        "linhas": [l for l in linhas if l],
                    })
        except CCEEFault as e:
            if not e.sem_dados:
                raise
        return out

    # ------------------------------------------------------------------ #
    # Cadastro
    # ------------------------------------------------------------------ #
    def listar_participante_mercado(
        self,
        cnpj: Optional[str] = None,
        sigla: Optional[str] = None,
        codigo: Optional[str | int] = None,
        nome_empresarial: Optional[str] = None,
        **kw,
    ) -> List[Dict[str, Any]]:
        """Agentes (participantes de mercado). Filtro por CNPJ (identificacao), sigla, codigo ou nome."""
        partes = ""
        if codigo:
            partes += f"<bm:participantesMercado><bo:participanteMercado><bo:codigo>{_x(codigo)}</bo:codigo></bo:participanteMercado></bm:participantesMercado>"
        if cnpj:
            partes += f"<bm:identificacoes><bo:identificacao><bo:numero>{_x(re.sub(r'\D', '', str(cnpj)))}</bo:numero></bo:identificacao></bm:identificacoes>"
        if sigla:
            partes += f"<bm:sigla>{_x(sigla)}</bm:sigla>"
        if nome_empresarial:
            partes += f"<bm:nomeEmpresarial>{_x(nome_empresarial)}</bm:nomeEmpresarial>"
        body = f"<bm:listarParticipanteMercadoRequest>{partes}</bm:listarParticipanteMercadoRequest>"
        out: List[Dict[str, Any]] = []
        try:
            for resp in self.call_paginas("ParticipanteMercadoBSv2", "listarParticipanteMercado", body, **kw):
                for p in resp.body.xpath(".//bm:participantesMercado/bo:participanteMercado", namespaces=NS):
                    out.append({
                        "codigo": _t(p, "bo:codigo"),
                        "sigla": _t(p, "bo:sigla"),
                        "nome_empresarial": html.unescape(_t(p, "bo:nomeEmpresarial")),
                        "cnpj": _t(p, "bo:identificacao/bo:numero") or _t(p, ".//bo:identificacao/bo:numero"),
                        "classe": _t(p, "bo:classe/bo:descricao"),
                        "situacao": _t(p, "bo:situacao/bo:descricao"),
                        "_xml": etree.tostring(p, encoding="unicode"),
                    })
        except CCEEFault as e:
            if not e.sem_dados:
                raise
        return out

    def listar_perfil_participante_mercado(
        self,
        codigo_agente: Optional[str | int] = None,
        sigla: Optional[str] = None,
        codigo_perfil: Optional[str | int] = None,
        classe: Optional[str | int] = None,
        **kw,
    ) -> List[Dict[str, Any]]:
        """Perfis de agente (codigo do perfil = valor usado em codigoPerfilAgente)."""
        partes = ""
        if classe:
            partes += f"<bo:classe><bo:codigo>{_x(classe)}</bo:codigo></bo:classe>"
        if codigo_perfil:
            partes += f"<bo:codigo>{_x(codigo_perfil)}</bo:codigo>"
        if sigla:
            partes += f"<bo:sigla>{_x(sigla)}</bo:sigla>"
        if codigo_agente:
            partes += f"<bo:participanteMercado><bo:codigo>{_x(codigo_agente)}</bo:codigo></bo:participanteMercado>"
        body = f"<bm:listarPerfilParticipanteMercadoRequest><bm:perfilParticipanteMercado>{partes}</bm:perfilParticipanteMercado></bm:listarPerfilParticipanteMercadoRequest>"
        out: List[Dict[str, Any]] = []
        try:
            for resp in self.call_paginas("PerfilParticipanteMercadoBSv2", "listarPerfilParticipanteMercado", body, **kw):
                for p in resp.body.xpath(".//bm:perfis/bo:perfil", namespaces=NS):
                    out.append({
                        "codigo_perfil": _t(p, "bo:codigo"),
                        "sigla": _t(p, "bo:sigla"),
                        "classe": _t(p, "bo:classe/bo:descricao"),
                        "situacao": _t(p, "bo:situacao/bo:descricao"),
                        "submercado": _t(p, "bo:submercado/bo:nome"),
                        "codigo_agente": _t(p, "bo:participanteMercado/bo:codigo"),
                        "perfil_principal": _t(p, "bo:perfilPrincipal"),
                        "varejista": _t(p, "bo:comercializadorVarejista"),
                        "vigencia_inicio": _t(p, "bo:periodoVigencia/bo:inicio"),
                        "vigencia_fim": _t(p, "bo:periodoVigencia/bo:fim"),
                    })
        except CCEEFault as e:
            if not e.sem_dados:
                raise
        return out


    # ------------------------------------------------------------------ #
    # Medicao (SCDE)
    # ------------------------------------------------------------------ #
    def listar_ponto_medicao(self, **kw) -> List[Dict[str, Any]]:
        """Pontos de medicao relacionados ao perfil do header (conectado, conectante, medicao, uso do fio).
        Retorna [{codigo, nome, tipo_coleta, relacionados: [{perfil, nome, tipo}]}]."""
        tipos = ("AGENTE_CONECTADO", "AGENTE_CONECTANTE", "AGENTE_MEDICAO", "AGENTE_USO_FIO")
        body = ("<bm:listarPontoMedicaoRequest><bm:tiposRelacoes>"
                + "".join(f"<bo:tipo><bo:nome>{t}</bo:nome></bo:tipo>" for t in tipos)
                + "</bm:tiposRelacoes></bm:listarPontoMedicaoRequest>")
        out: List[Dict[str, Any]] = []
        try:
            for resp in self.call_paginas("PontoMedicaoBSv2", "listarPontoMedicao", body, itens=50, **kw):
                for p in resp.body.xpath(".//bm:pontosMedicao/bo:pontoMedicao", namespaces=NS):
                    rel = [{
                        "perfil": _t(r, "bo:perfis/bo:perfil/bo:codigo"),
                        "nome": html.unescape(_t(r, "bo:parte/bo:pessoaJuridica/bo:nomeEmpresarial")),
                        "tipo": _t(r, "bo:tipoRelacao/bo:nome"),
                    } for r in p.xpath("bo:agentesRelacionados/bo:participanteMercadoRelacionado", namespaces=NS)]
                    out.append({
                        "codigo": _t(p, "bo:codigo"),
                        "nome": html.unescape(_t(p, "bo:nome")),
                        "tipo_coleta": _t(p, "bo:tipoColeta/bo:codigo"),
                        "relacionados": rel,
                    })
        except CCEEFault as e:
            if not e.sem_dados:
                raise
        return out

    def listar_medida(self, ponto: str, inicio: str, fim: str, tipo_medida: str = "FINAL", **kw) -> List[Dict[str, Any]]:
        """Medidas horarias de um ponto (ListarMedidaBSv1). inicio/fim 'AAAA-MM-DDTHH:MM:SS', fim INCLUSIVO (hora de inicio
        da ultima hora desejada, ex. '2026-09-30T23:00:00'). FINAL = mesmos dados do relatorio do SCDE 'Origem de Dados da
        Coleta'. Cada medida: {data_hora (inicio da hora), subtipo (L liquida / B bruta), status (HCC, HEH...),
        consumo_ativo, geracao_ativa, consumo_reativo, geracao_reativo}. A resposta nao e paginada."""
        body = (
            f"<bm:listarMedida><bm:pontoMedicao><bo:codigo>{_x(ponto)}</bo:codigo></bm:pontoMedicao>"
            f"<bm:tipoMedida>{_x(tipo_medida)}</bm:tipoMedida>"
            f"<bm:periodo><bo:inicio>{_x(inicio)}</bo:inicio><bo:fim>{_x(fim)}</bo:fim></bm:periodo></bm:listarMedida>"
        )
        out: List[Dict[str, Any]] = []
        try:
            resp = self.call("ListarMedidaBSv1", "listarMedida", body, caminho="/ws/medc/", v1=True, **kw)
        except CCEEFault as e:
            if e.sem_dados:
                return out
            raise
        for m in resp.body.xpath(".//bm:medidas/bm:medida", namespaces=NS_V1):
            def f(tag: str) -> float:
                v = _t(m, f"bo:{tag}", ns=NS_V1)
                return float(v) if v else 0.0
            out.append({
                "data_hora": _t(m, "bo:periodo/bo:fim", ns=NS_V1)[:19],
                "ponto": _t(m, "bo:pontoMedicao/bo:codigo", ns=NS_V1),
                "subtipo": _t(m, "bo:subTipo", ns=NS_V1),
                "status": _t(m, "bo:status", ns=NS_V1),
                "consumo_ativo": f("consumoAtivo"),
                "geracao_ativa": f("geracaoAtiva"),
                "consumo_reativo": f("consumoReativo"),
                "geracao_reativo": f("geracaoReativo"),
            })
        return out

    # ------------------------------------------------------------------ #
    # Resumo de cobranca (o que o cliente deve / recebe no mes)
    # ------------------------------------------------------------------ #
    def resumo_financeiro(self, mes_ano: str, codigo_agente: str | int, **kw) -> Dict[str, Any]:
        """Consolida, para um agente e um mes de referencia (AAAA-MM), os numeros de cobranca da DRI:
        LFN001 (liquidacao MCP: valor a liquidar, liquidado, inadimplencia, datas de debito/credito),
        SUM001 (contabilizacao: resultado, consumo, ajustes), GFN001 (garantia a aportar), PEN001 (penalidade),
        LFPEN001 (data liquidacao penalidades), ENC001/ENC002 (encargos a receber/pagar).
        Campos ausentes ficam None (evento ainda nao divulgado ou relatorio sem linhas)."""
        eventos = self.listar_divulgacao_evento_contabil(mes_ano=mes_ano, **kw)

        def evento(nome_exato: str = "", contem: str = "", exclui: Sequence[str] = ()) -> Optional[Dict[str, str]]:
            for e in eventos:
                n = _norm(e["nome"])
                if nome_exato and n.endswith(_norm(nome_exato)) and not any(_norm(x) in n for x in exclui):
                    return e
                if contem and _norm(contem) in n and not any(_norm(x) in n for x in exclui):
                    return e
            return None

        def quadro(ev: Optional[Dict[str, str]], sigla: str, q: str) -> Optional[ResultadoRelatorio]:
            if not ev:
                return None
            try:
                r = self.consultar_relatorio(ev["codigo"], sigla, q, {"CODIGO_AGENTE": codigo_agente}, **kw)
                return r[0] if r else None
            except (ValueError, CCEEFault):
                return None

        out: Dict[str, Any] = {"mes_ano": mes_ano, "codigo_agente": str(codigo_agente), "agente": None, "cnpj": None, "eventos": {}}

        ev_liq = evento(contem="LIQUIDACAO MCP")
        ev_cont = evento(nome_exato="- CONTABILIZACAO", exclui=("RECONTABILIZACAO", "PREVIA", "AJUSTES"))
        ev_gar = evento(contem="APORTE DE GARANTIAS")
        ev_pen = evento(contem="PENALIDADE DE ENERGIA")
        ev_lpen = evento(contem="LIQUIDACAO DE PENALIDADES")
        for k, e in (("liquidacao_mcp", ev_liq), ("contabilizacao", ev_cont), ("aporte_garantias", ev_gar), ("penalidade", ev_pen), ("liquidacao_penalidades", ev_lpen)):
            out["eventos"][k] = e["codigo"] if e else None

        # LFN001
        q1 = quadro(ev_liq, "LFN001", "Q1"); q2 = quadro(ev_liq, "LFN001", "Q2")
        d1 = q1.como_dicts()[0] if q1 and q1.linhas else {}
        d2 = q2.como_dicts()[0] if q2 and q2.linhas else {}
        out["data_debito"] = _col(d1, "DATA DO DEBITO")
        out["data_credito"] = _col(d1, "DATA DO CREDITO")
        out["agente"] = _col(d2, "AGENTE") or out["agente"]
        out["cnpj"] = _col(d2, "CNPJ")
        out["valor_a_liquidar"] = _num(_col(d2, "VALOR A LIQUIDAR"))
        out["valor_liquidado"] = _num(_col(d2, "VALOR LIQUIDADO"))
        out["inadimplencia"] = _num(_col(d2, "INADIMPLENCIA (R$)"))
        out["conta_corrente"] = _col(d2, "CONTA CORRENTE")
        # SUM001 (contabilizacao)
        s1 = quadro(ev_cont, "SUM001", "Q1"); s3 = quadro(ev_cont, "SUM001", "Q3"); s4 = quadro(ev_cont, "SUM001", "Q4")
        ds1 = s1.como_dicts()[0] if s1 and s1.linhas else {}
        ds4 = s4.como_dicts()[0] if s4 and s4.linhas else {}
        out["agente"] = out["agente"] or _col(ds4, "AGENTE")
        out["cnpj"] = out["cnpj"] or _col(ds4, "CNPJ")
        out["contab_valor_a_liquidar"] = _num(_col(ds4, "VALOR A LIQUIDAR"))
        # Composicao do resultado (todas as colunas em R$ do SUM001 Q1 com valor)
        comp = []
        for k, v in ds1.items():
            if "(R$)" in k.upper() or "R$" in k.upper():
                val = _num(v)
                if val is None:
                    continue
                m = re.search(r"-\s*([A-Z_ÇÃÉ]+)\s*A,\s*M", _norm(k)) or re.search(r"-\s*([A-Z_]+)\s*A,M", k)
                sigla = (m.group(1) if m else _norm(k.split("-")[-1]).split(" ")[0]).strip("_ ")
                comp.append({"sigla": sigla, "descricao": COMPONENTES_SUM001.get(sigla, k.split(" - ")[0].strip()), "coluna": k, "valor": val})
        out["componentes"] = comp
        out["consumo_total_mwh"] = _num(_col(ds1, "CONSUMO TOTAL"))
        out["resultado_mcp_mensal"] = _num(_col(ds1, "TOTAL MENSAL DO RESULTADO"))
        out["resultado_final"] = _num(_col(ds1, "RESULTADO FINAL"))
        out["encargos_consolidados"] = _num(_col(ds1, "TOTAL DE ENCARGOS"))
        ajustes = [r for r in (s3.como_dicts() if s3 else [])]
        out["ajustes_total"] = round(sum((_num(_col(a, "TOTAL")) or 0.0) for a in ajustes), 2) if ajustes else None
        out["ajustes_qtd"] = len(ajustes) if ajustes else 0
        out["ajustes"] = [{"nome": _col(a, "NOME DO AJUSTE"), "mes_ano": _col(a, "MES/ANO"), "total": _num(_col(a, "TOTAL"))} for a in ajustes if (_num(_col(a, "TOTAL")) or 0) != 0]
        # GFN001
        g1 = quadro(ev_gar, "GFN001", "Q1"); g2 = quadro(ev_gar, "GFN001", "Q2")
        dg1 = g1.como_dicts()[0] if g1 and g1.linhas else {}
        dg2 = g2.como_dicts()[0] if g2 and g2.linhas else {}
        out["data_aporte_garantia"] = _col(dg1, "DATA DO APORTE")
        out["garantia_preliminar"] = _num(_col(dg2, "GARANTIA FINANCEIRA PRELIMINAR (R$)"))
        out["garantia_ajustada"] = _num(_col(dg2, "PRELIMINAR AJUSTADA"))
        out["garantia_avulsa_a_aportar"] = _num(_col(dg2, "AVULSA A APORTAR"))
        out["garantia_nao_aportada"] = _num(_col(dg2, "NAO APORTADO"))
        # PEN001 / LFPEN001
        p2 = quadro(ev_pen, "PEN001", "Q2")
        dp2 = p2.como_dicts()[0] if p2 and p2.linhas else {}
        out["penalidade_lastro_rs"] = _num(_col(dp2, "PILE (R$)"))
        out["penalidade_ile_esp_mwh"] = _num(_col(dp2, "ILE_ESP"))
        lp1 = quadro(ev_lpen, "LFPEN001", "Q1")
        dlp = lp1.como_dicts()[0] if lp1 and lp1.linhas else {}
        out["data_liquidacao_penalidades"] = _col(dlp, "DATA DA LIQUIDACAO")
        # LFRES001 - liquidacao da energia de reserva (EER / CONER) - liquidacao separada, com datas proprias
        ev_res = evento(contem="LIQUIDACAO ENERGIA DE RESERVA")
        out["eventos"]["liquidacao_energia_reserva"] = ev_res["codigo"] if ev_res else None
        r1 = quadro(ev_res, "LFRES001", "Q1"); r2 = quadro(ev_res, "LFRES001", "Q2")
        dr1 = r1.como_dicts()[0] if r1 and r1.linhas else {}
        dr2 = r2.como_dicts()[0] if r2 and r2.linhas else {}
        out["reserva_data_debito"] = _col(dr1, "DATA DO DEBITO")
        out["reserva_data_credito"] = _col(dr1, "DATA DO CREDITO")
        out["reserva_valor_a_liquidar"] = _num(_col(dr2, "VALOR A LIQUIDAR"))
        out["reserva_valor_liquidado"] = _num(_col(dr2, "VALOR LIQUIDADO"))
        out["reserva_inadimplencia"] = _num(_col(dr2, "INADIMPLENCIA (R$)"))
        # Regime de Cotas de Energia Nuclear (LFRCEN): sem relatorio mapeado na Plataforma, mas os acronimos
        # 111 (valor a liquidar), 110 (valor liquidado) e 109 (inadimplencia) existem no evento "LIQUIDACAO DE CCEN".
        ev_cen = evento(contem="LIQUIDACAO DE CCEN")
        out["eventos"]["liquidacao_ccen"] = ev_cen["codigo"] if ev_cen else None
        out["ccen_valor_a_liquidar"] = out["ccen_valor_liquidado"] = out["ccen_inadimplencia"] = None
        if ev_cen and self.codigo_perfil_agente:
            try:
                for x in self.listar_resultado_acronimo([111, 110, 109], ev_cen["codigo"], codigo_agente=codigo_agente, codigos_perfil=[self.codigo_perfil_agente], **kw):
                    val = _num(x["linhas"][0][0]) if x["linhas"] and x["linhas"][0] else None
                    if x["acronimo_id"] == "111":
                        out["ccen_valor_a_liquidar"] = val
                    elif x["acronimo_id"] == "110":
                        out["ccen_valor_liquidado"] = val
                    elif x["acronimo_id"] == "109":
                        out["ccen_inadimplencia"] = val
            except CCEEFault:
                pass
        # ENC001 / ENC002
        e1 = quadro(ev_cont, "ENC001", "Q1"); e2 = quadro(ev_cont, "ENC002", "Q1")
        de1 = e1.como_dicts()[0] if e1 and e1.linhas else {}
        de2 = e2.como_dicts()[0] if e2 and e2.linhas else {}
        out["encargos_a_receber"] = _num(_col(de1, "RECEBIMENTO ENC (R$)"))
        out["encargos_a_pagar"] = _num(_col(de2, "PAGAMENTO_ENC (R$)"))
        return out


# --------------------------------------------------------------------------- #
# Helpers de texto/numero para os resumos
# --------------------------------------------------------------------------- #
def _norm(s: str) -> str:
    import unicodedata
    s = unicodedata.normalize("NFKD", s or "")
    return "".join(ch for ch in s if not unicodedata.combining(ch)).upper().strip()


def _col(d: Dict[str, str], contem: str) -> Optional[str]:
    """Valor da coluna cujo nome normalizado e igual ao texto; senao a que comeca com ele; senao a que o contem."""
    alvo = _norm(contem)
    chaves = {k: _norm(k) for k in d}
    for k, n in chaves.items():
        if n == alvo:
            return d[k]
    for k, n in chaves.items():
        if n.startswith(alvo):
            return d[k]
    for k, n in chaves.items():
        if alvo in n:
            return d[k]
    return None


def _num(s: Optional[str]) -> Optional[float]:
    if s is None or str(s).strip() == "":
        return None
    try:
        return float(str(s).replace(",", "."))
    except ValueError:
        return None


__all__ = ["CCEEClient", "CCEEFault", "ResultadoRelatorio", "RELATORIOS_DRI", "RELATORIOS_FINANCEIROS", "PARAMETROS_IMPLICITOS", "SERVICOS", "NS", "NS_V1"]
