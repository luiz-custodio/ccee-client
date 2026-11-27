# -*- coding: utf-8 -*-
"""
CLI para a Plataforma de Integracao da CCEE.

Exemplos:
  python ccee.py testar
  python ccee.py eventos --mes 2026-08
  python ccee.py relatorios --evento 202608001000
  python ccee.py resultado --evento 202608001000 --relatorio LFN001 --quadro Q1 --param CODIGO_AGENTE=12345 --csv lfn001.csv
  python ccee.py financeiro --mes 2026-08 --agente 12345 --saida ./saida
  python ccee.py perfis --agente 12345
  python ccee.py participantes --cnpj 12.345.678/0001-99
  python ccee.py acronimos --filtro LIQUI
  python ccee.py raw --servico RelatorioBSv2 --operacao listarRelatorio --body req.xml

Opcoes globais: --perfil CODIGO (sobrepoe CCEE_PERFIL_AGENTE), --ambiente producao|piloto, --debug
"""
from __future__ import annotations

import argparse
import json
import os
import sys

from ccee_client import CCEEClient, CCEEFault, RELATORIOS_DRI, RELATORIOS_FINANCEIROS, PARAMETROS_IMPLICITOS

try:
    sys.stdout.reconfigure(encoding="utf-8")  # Windows: evitar UnicodeEncodeError (cp1252)
    sys.stderr.reconfigure(encoding="utf-8")
except Exception:
    pass


# --------------------------------------------------------------------------- #
def tabela(linhas, colunas=None, max_larg=60):
    if not linhas:
        print("(sem dados)")
        return
    if isinstance(linhas[0], dict):
        colunas = colunas or [k for k in linhas[0].keys() if not k.startswith("_")]
        linhas = [[str(l.get(c, "")) for c in colunas] for l in linhas]
    colunas = colunas or [f"c{i}" for i in range(len(linhas[0]))]
    larg = [min(max_larg, max(len(str(c)), *(len(str(l[i])) for l in linhas if i < len(l)))) for i, c in enumerate(colunas)]
    fmt = " | ".join("{:<%d}" % w for w in larg)
    print(fmt.format(*[str(c)[:w] for c, w in zip(colunas, larg)]))
    print("-+-".join("-" * w for w in larg))
    for l in linhas:
        l = list(l) + [""] * (len(colunas) - len(l))
        print(fmt.format(*[str(v)[:w] for v, w in zip(l, larg)]))
    print(f"({len(linhas)} linha(s))")


def parse_params(items):
    out = {}
    for it in items or []:
        if "=" not in it:
            raise SystemExit(f"--param deve ser NOME=VALOR (recebido: {it})")
        k, v = it.split("=", 1)
        out[k.strip()] = v.strip()
    return out


def cliente(args) -> CCEEClient:
    kw = {"debug": args.debug}
    if args.ambiente:
        kw["ambiente"] = args.ambiente
    c = CCEEClient.from_env(**kw)
    if args.perfil:
        c.codigo_perfil_agente = args.perfil
    return c


# --------------------------------------------------------------------------- #
def cmd_testar(args):
    c = cliente(args)
    print(f"Ambiente : {c.base_url}")
    print(f"Usuario  : {c.username}  (deve ser o CNPJ com 14 digitos)")
    print(f"Perfil   : {c.codigo_perfil_agente or '(vazio)'}")
    print(f"Cert/Key : {c.session.cert}")
    r = c.testar_credenciais()
    print(f"TLS mutuo (certificado aceito) : {'OK' if r['tls'] else 'FALHOU'}")
    print(f"Usuario/senha                  : {'OK' if r['usuario_senha'] else 'FALHOU'}")
    print(f"codigoPerfilAgente autorizado  : {'OK' if r['perfil'] else 'FALHOU'}")
    print(f"Mensagem: {r['mensagem']}")
    if not r["perfil"] and r["usuario_senha"]:
        print("\nDefina CCEE_PERFIL_AGENTE no .env (ou --perfil) com o codigo de perfil de um agente que a sua empresa representa.")
        print("Consulta publica: https://dadosabertos.ccee.org.br/dataset/lista_perfil_v1 (coluna COD_PERF_AGENTE)")
    return 0 if r["perfil"] else 1


def cmd_eventos(args):
    c = cliente(args)
    evs = c.listar_divulgacao_evento_contabil(mes_ano=args.mes, codigo=args.codigo)
    if args.filtro:
        f = args.filtro.upper()
        evs = [e for e in evs if f in e["nome"].upper()]
    if args.json:
        print(json.dumps(evs, ensure_ascii=False, indent=2))
    else:
        tabela(evs, ["codigo", "mes_ano", "nome"], max_larg=90)


def cmd_relatorios(args):
    c = cliente(args)
    rels = c.listar_relatorio(args.evento)
    if args.sigla:
        rels = [r for r in rels if r["nome"].upper() == args.sigla.upper()]
    if args.json:
        print(json.dumps(rels, ensure_ascii=False, indent=2))
        return
    for r in rels:
        desc = RELATORIOS_DRI.get(r["nome"], "")
        print(f"\n[{r['id']}] {r['nome']} - {r['descricao']}  {('(' + desc + ')') if desc else ''}")
        print(f"    periodo: {r['periodo_inicio'] or '-'} a {r['periodo_fim'] or '-'}")
        for q in r["quadros"]:
            print(f"    quadro id={q['id']:<6} {q['nome']:<6} {q['descricao']:<50} parametros={q['parametros']}")
    if not rels:
        print("(nenhum relatorio mapeado para este evento)")


def _exportar(res, caminho_csv=None, como_json=False):
    if como_json:
        print(json.dumps({"relatorio": res.relatorio_nome, "quadro": res.quadro_nome, "cabecalho": res.cabecalho, "linhas": res.linhas}, ensure_ascii=False, indent=2))
    else:
        print(f"\n== {res.relatorio_nome} / {res.quadro_nome} (relatorio id={res.relatorio_id}, quadro id={res.quadro_id}) ==")
        tabela(res.linhas, res.cabecalho or None, max_larg=40)
    if caminho_csv:
        res.para_csv(caminho_csv)
        print(f"CSV salvo em {caminho_csv}")


def cmd_resultado(args):
    c = cliente(args)
    params = parse_params(args.param)
    if args.relatorio_id and args.quadro_id:
        res = c.listar_resultado_relatorio(args.evento, args.relatorio_id, args.quadro_id, params)
        _exportar(res, args.csv, args.json)
        return
    resultados = c.consultar_relatorio(args.evento, args.relatorio, args.quadro, params)
    for i, res in enumerate(resultados):
        csv_path = None
        if args.csv:
            base, ext = os.path.splitext(args.csv)
            csv_path = args.csv if len(resultados) == 1 else f"{base}_{res.quadro_nome or res.quadro_id}{ext or '.csv'}"
        _exportar(res, csv_path, args.json)


def cmd_financeiro(args):
    """Baixa todos os relatorios financeiros (LFN001, GFN001, PEN001, ENC00x...) de um mes para um agente."""
    c = cliente(args)
    evs = c.listar_divulgacao_evento_contabil(mes_ano=args.mes)
    if not evs:
        print(f"Nenhum evento contabil divulgado para {args.mes}.")
        return 1
    siglas = [s.upper() for s in (args.relatorios or RELATORIOS_FINANCEIROS)]
    if args.saida:
        os.makedirs(args.saida, exist_ok=True)
    total = 0
    for ev in evs:
        try:
            rels = c.listar_relatorio(ev["codigo"])
        except CCEEFault as e:
            print(f"[{ev['codigo']}] {ev['nome']}: erro {e.code} {e.message}")
            continue
        rels = [r for r in rels if r["nome"].upper() in siglas]
        if not rels:
            continue
        print(f"\n### Evento {ev['codigo']} - {ev['nome']}")
        for r in rels:
            for q in r["quadros"]:
                params = {}  # CODIGO_EVENTO_CONTABIL e implicito (vai em bm:eventoContabil); nao enviar como parametro
                if "CODIGO_AGENTE" in q["parametros"]:
                    if not args.agente:
                        print(f"  {r['nome']}/{q['nome']}: exige CODIGO_AGENTE (use --agente). Pulando.")
                        continue
                    params["CODIGO_AGENTE"] = args.agente
                outros = [p for p in q["parametros"] if p not in params and p not in PARAMETROS_IMPLICITOS]
                if outros:
                    print(f"  {r['nome']}/{q['nome']}: exige parametros {outros} nao suportados automaticamente. Pulando.")
                    continue
                try:
                    res = c.listar_resultado_relatorio(ev["codigo"], r["id"], q["id"], params)
                except CCEEFault as e:
                    print(f"  {r['nome']}/{q['nome']}: erro {e.code} {e.message}")
                    continue
                res.relatorio_nome = res.relatorio_nome or r["nome"]
                res.quadro_nome = res.quadro_nome or q["nome"]
                n = len(res.linhas)
                total += n
                print(f"  {r['nome']}/{q['nome']:<4} ({q['descricao'][:45]:<45}) -> {n} linha(s)")
                if args.saida and n:
                    nome = f"{args.mes}_{ev['codigo']}_{r['nome']}_{q['nome']}.csv"
                    res.para_csv(os.path.join(args.saida, nome))
                elif n and not args.saida:
                    tabela(res.linhas, res.cabecalho, max_larg=32)
    print(f"\nTotal de linhas obtidas: {total}")
    return 0


def carregar_clientes(caminho="clientes.csv"):
    """clientes.csv: sigla;cnpj;codigo_agente;codigo_perfil (separador ; ou ,). Linhas iniciadas por # sao ignoradas."""
    import csv
    here = os.path.dirname(os.path.abspath(__file__))
    p = caminho if os.path.isabs(caminho) else os.path.join(here, caminho)
    if not os.path.exists(p):
        return []
    with open(p, encoding="utf-8-sig") as f:
        linhas = [l for l in f if l.strip() and not l.lstrip().startswith("#")]
    sep = ";" if linhas and linhas[0].count(";") >= linhas[0].count(",") else ","
    rd = csv.DictReader(linhas, delimiter=sep)
    out = []
    for r in rd:
        r = {(k or "").strip().lower(): (v if isinstance(v, str) else "").strip() for k, v in r.items() if k is not None}
        if r.get("codigo_agente") and r.get("codigo_perfil"):
            out.append(r)
    return out


def cmd_cobranca(args):
    """Resumo de cobranca por cliente (LFN001 + SUM001 + GFN001 + PEN001 + ENC00x) para um mes."""
    c = cliente(args)
    alvos = []
    if args.agente:
        alvos.append({"sigla": args.sigla or args.agente, "codigo_agente": args.agente, "codigo_perfil": args.perfil or c.codigo_perfil_agente})
    else:
        cls = carregar_clientes(args.clientes)
        if args.cliente:
            f = args.cliente.upper()
            cls = [x for x in cls if f in x.get("sigla", "").upper() or f in x.get("cnpj", "")]
        alvos = cls
    if not alvos:
        raise SystemExit("Informe --agente (com --perfil) ou cadastre clientes em clientes.csv (sigla;cnpj;codigo_agente;codigo_perfil).")
    campos = ["mes_ano", "sigla", "agente", "cnpj", "codigo_agente", "valor_a_liquidar", "valor_liquidado", "inadimplencia", "data_debito", "data_credito",
              "contab_valor_a_liquidar", "resultado_final", "resultado_mcp_mensal", "consumo_total_mwh", "ajustes_total", "ajustes_qtd",
              "reserva_valor_a_liquidar", "reserva_valor_liquidado", "reserva_inadimplencia", "reserva_data_debito", "reserva_data_credito",
              "ccen_valor_a_liquidar", "ccen_valor_liquidado", "ccen_inadimplencia",
              "garantia_ajustada", "garantia_avulsa_a_aportar", "garantia_nao_aportada", "data_aporte_garantia",
              "penalidade_lastro_rs", "data_liquidacao_penalidades", "encargos_a_pagar", "encargos_a_receber"]
    linhas = []
    for a in alvos:
        c.codigo_perfil_agente = str(a["codigo_perfil"])
        try:
            r = c.resumo_financeiro(args.mes, a["codigo_agente"])
        except CCEEFault as e:
            print(f"[{a.get('sigla')}] erro {e.code}: {e.message}")
            continue
        r["sigla"] = a.get("sigla") or r.get("agente")
        linhas.append(r)
        if args.json:
            continue
        def brl(v):
            return "-" if v is None else f"R$ {v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")

        # Convencao da CCEE em TODAS as liquidacoes (MCP, energia de reserva, cotas nucleares, reserva de capacidade):
        # negativo = o agente PAGA (debito); positivo = o agente RECEBE (credito). Conferido com LFN001/SUM001 e RCAP002 x LFRCAP001.
        def pagarec(v):
            if v is None:
                return "-"
            return f"cliente PAGA {brl(-v)}" if v < 0 else (f"cliente recebe {brl(v)}" if v > 0 else "R$ 0,00")
        print(f"\n=== {r['sigla']} | {r.get('agente') or ''} | CNPJ {r.get('cnpj') or '-'} | agente {r['codigo_agente']} | perfil {a['codigo_perfil']} | ref {args.mes}")
        print(f"  Liquidação MCP (LFN001)  : {pagarec(r['valor_a_liquidar'])} | liquidado {brl(r['valor_liquidado'])} | inadimplência {brl(r['inadimplencia'])}")
        print(f"                             débito {r['data_debito'] or '-'} | crédito {r['data_credito'] or '-'} | conta {r.get('conta_corrente') or '-'}")
        print(f"  Contabilização (SUM001)  : valor a liquidar {brl(r['contab_valor_a_liquidar'])} | resultado final {brl(r['resultado_final'])} | MCP mês {brl(r['resultado_mcp_mensal'])} | consumo {r['consumo_total_mwh'] or '-'} MWh")
        print(f"                             ajustes: {r['ajustes_qtd']} lançamento(s), total {brl(r['ajustes_total'])}")
        print(f"  Energia Reserva (LFRES001): {pagarec(r['reserva_valor_a_liquidar'])} | liquidado {brl(r['reserva_valor_liquidado'])} | inadimplência {brl(r['reserva_inadimplencia'])} | débito {r['reserva_data_debito'] or '-'} | crédito {r['reserva_data_credito'] or '-'}")
        print(f"  Cotas nucleares (LFRCEN) : {pagarec(r['ccen_valor_a_liquidar'])} | liquidado {brl(r['ccen_valor_liquidado'])} | inadimplência {brl(r['ccen_inadimplencia'])}  (liquidação separada, contraparte Eletronuclear)")
        if r.get("rcap_valor_a_liquidar") is not None:
            print(f"  Reserva Capacidade(LFRCAP): {pagarec(r['rcap_valor_a_liquidar'])} | liquidado {brl(r['rcap_valor_liquidado'])} | inadimplência {brl(r['rcap_inadimplencia'])}")
        else:
            print(f"  Reserva Capacidade(LFRCAP): não disponível na Plataforma (só no site da DRI: RCAP002 / LFRCAP001)")
        print(f"  Garantia (GFN001)        : ajustada {brl(r['garantia_ajustada'])} | avulsa a aportar {brl(r['garantia_avulsa_a_aportar'])} | não aportada {brl(r['garantia_nao_aportada'])} | data {r['data_aporte_garantia'] or '-'}")
        print(f"  Penalidade lastro(PEN001): {brl(r['penalidade_lastro_rs'])} | liquidação penalidades em {r['data_liquidacao_penalidades'] or '-'}")
        print(f"  Encargos (ENC002/ENC001) : a pagar {brl(r['encargos_a_pagar'])} | a receber {brl(r['encargos_a_receber'])}")
        # Conferido em producao: RESULTADO = soma das parcelas (exceto AJU_INAD_DSS);
        # VALOR A LIQUIDAR = RESULTADO + AJU_INAD_DSS + ajustes de meses anteriores (SUM001 Q3).
        comp = [x for x in r.get("componentes", []) if x["sigla"] not in ("RES_PRE", "RESULTADO", "AJU_INAD_DSS")]
        inad = next((x for x in r.get("componentes", []) if x["sigla"] == "AJU_INAD_DSS"), None)
        if comp:
            print("  --- Composição do valor a liquidar (SUM001 Q1 + Q3) ---")
            for x in comp:
                if x["valor"] != 0 or args.detalhe:
                    print(f"    {brl(x['valor']):>16}  {x['sigla']:<16} {x['descricao']}")
            print(f"    {brl(r['resultado_final']):>16}  = RESULTADO FINAL DO MÊS")
            if inad:
                print(f"    {brl(inad['valor']):>16}  + {inad['sigla']:<14} {inad['descricao']}")
            print(f"    {brl(r['ajustes_total']):>16}  + ajustes de meses anteriores (SUM001 Q3, {r['ajustes_qtd']} lançamentos; use --detalhe)")
            print(f"    {brl(r['contab_valor_a_liquidar']):>16}  = VALOR A LIQUIDAR")
        if args.detalhe and r.get("ajustes"):
            print("  --- Ajustes com valor (SUM001 Q3) ---")
            for a in sorted(r["ajustes"], key=lambda a: a["mes_ano"] or ""):
                print(f"    {brl(a['total']):>16}  {a['mes_ano']:<8} {a['nome']}")
        faltam = [k for k, v in r["eventos"].items() if not v]
        if faltam:
            print(f"  (eventos ainda não divulgados para {args.mes}: {', '.join(faltam)})")
    if args.json:
        print(json.dumps(linhas, ensure_ascii=False, indent=2))
    if args.csv and linhas:
        import csv
        with open(args.csv, "w", newline="", encoding="utf-8-sig") as f:
            w = csv.DictWriter(f, fieldnames=campos, delimiter=";", extrasaction="ignore")
            w.writeheader()
            for l in linhas:
                w.writerow(l)
        print(f"\nCSV consolidado salvo em {args.csv}")


def cmd_acronimos(args):
    c = cliente(args)
    acs = c.listar_acronimo()
    if args.filtro:
        f = args.filtro.upper()
        acs = [a for a in acs if f in a["nome"].upper() or f in a["descricao"].upper()]
    if args.json:
        print(json.dumps(acs, ensure_ascii=False, indent=2))
    else:
        tabela(acs, ["id", "nome", "tipo", "descricao", "condicoes"], max_larg=70)


def cmd_perfis(args):
    c = cliente(args)
    ps = c.listar_perfil_participante_mercado(codigo_agente=args.agente, sigla=args.sigla, codigo_perfil=args.codigo)
    if args.json:
        print(json.dumps(ps, ensure_ascii=False, indent=2))
    else:
        tabela(ps, ["codigo_perfil", "sigla", "classe", "situacao", "submercado", "codigo_agente", "perfil_principal", "varejista"])


def cmd_participantes(args):
    c = cliente(args)
    ps = c.listar_participante_mercado(cnpj=args.cnpj, sigla=args.sigla, codigo=args.codigo, nome_empresarial=args.nome)
    if args.json:
        print(json.dumps([{k: v for k, v in p.items() if k != "_xml"} for p in ps], ensure_ascii=False, indent=2))
    elif args.xml:
        for p in ps:
            print(p["_xml"])
    else:
        tabela(ps, ["codigo", "sigla", "nome_empresarial", "cnpj", "classe", "situacao"])


def cmd_raw(args):
    c = cliente(args)
    body = open(args.body, encoding="utf-8").read() if os.path.exists(args.body) else args.body
    resp = c.call(args.servico, args.operacao, body, pagina=args.pagina, itens=args.itens)
    from lxml import etree
    print(etree.tostring(resp.root, pretty_print=True, encoding="unicode"))
    print(f"# paginacao: {resp.paginacao}  transactionId={resp.transaction_id}")


def cmd_lista(args):
    for k, v in RELATORIOS_DRI.items():
        marca = "*" if k in RELATORIOS_FINANCEIROS else " "
        print(f" {marca} {k:<9} {v}")
    print("\n(*) relatorios usados pelo comando 'financeiro' (cobranca / liquidacao / penalidades / garantias / encargos)")


# --------------------------------------------------------------------------- #
def main(argv=None):
    p = argparse.ArgumentParser(description="CLI Plataforma de Integracao CCEE", formatter_class=argparse.RawDescriptionHelpFormatter, epilog=__doc__)
    p.add_argument("--perfil", help="codigoPerfilAgente (sobrepoe CCEE_PERFIL_AGENTE do .env)")
    p.add_argument("--ambiente", choices=["producao", "piloto"], help="ambiente (padrao: CCEE_AMBIENTE ou producao)")
    p.add_argument("--debug", action="store_true", help="mostra URLs/status das chamadas")
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("testar", help="valida certificado, usuario/senha e perfil"); s.set_defaults(f=cmd_testar)

    s = sub.add_parser("eventos", help="eventos contabeis divulgados (DRI)")
    s.add_argument("--mes", help="AAAA-MM"); s.add_argument("--codigo"); s.add_argument("--filtro", help="texto no nome")
    s.add_argument("--json", action="store_true"); s.set_defaults(f=cmd_eventos)

    s = sub.add_parser("relatorios", help="relatorios mapeados de um evento contabil")
    s.add_argument("--evento", required=True); s.add_argument("--sigla", help="ex. LFN001")
    s.add_argument("--json", action="store_true"); s.set_defaults(f=cmd_relatorios)

    s = sub.add_parser("resultado", help="valores de um relatorio/quadro")
    s.add_argument("--evento", required=True)
    s.add_argument("--relatorio", help="sigla ou id do relatorio (ex. LFN001)")
    s.add_argument("--quadro", help="nome ou id do quadro (ex. Q1); vazio = todos")
    s.add_argument("--relatorio-id", dest="relatorio_id"); s.add_argument("--quadro-id", dest="quadro_id")
    s.add_argument("--param", action="append", help="NOME=VALOR (ex. CODIGO_AGENTE=123)")
    s.add_argument("--csv", help="salvar em CSV"); s.add_argument("--json", action="store_true")
    s.set_defaults(f=cmd_resultado)

    s = sub.add_parser("financeiro", help="baixa LFN001/GFN001/PEN001/ENC00x... de um mes para um agente")
    s.add_argument("--mes", required=True, help="AAAA-MM")
    s.add_argument("--agente", help="CODIGO_AGENTE (codigo do participante de mercado, nao do perfil)")
    s.add_argument("--relatorios", nargs="*", help="siglas (padrao: " + ",".join(RELATORIOS_FINANCEIROS) + ")")
    s.add_argument("--saida", help="pasta para CSVs")
    s.set_defaults(f=cmd_financeiro)

    s = sub.add_parser("cobranca", help="resumo de cobranca por cliente (o que deve/recebe no mes)")
    s.add_argument("--mes", required=True, help="AAAA-MM (mes de referencia da contabilizacao)")
    s.add_argument("--cliente", help="filtra clientes.csv por sigla/CNPJ")
    s.add_argument("--clientes", default="clientes.csv", help="arquivo de clientes (padrao clientes.csv)")
    s.add_argument("--agente", help="CODIGO_AGENTE direto (use com --perfil)"); s.add_argument("--sigla")
    s.add_argument("--csv", help="CSV consolidado (um cliente por linha)"); s.add_argument("--json", action="store_true")
    s.add_argument("--detalhe", action="store_true", help="mostra todas as parcelas (inclusive zeradas) e a lista de ajustes")
    s.set_defaults(f=cmd_cobranca)

    s = sub.add_parser("acronimos", help="acronimos mapeados (DRI)"); s.add_argument("--filtro"); s.add_argument("--json", action="store_true"); s.set_defaults(f=cmd_acronimos)

    s = sub.add_parser("perfis", help="perfis de agente"); s.add_argument("--agente"); s.add_argument("--sigla"); s.add_argument("--codigo")
    s.add_argument("--json", action="store_true"); s.set_defaults(f=cmd_perfis)

    s = sub.add_parser("participantes", help="participantes de mercado (agentes)")
    s.add_argument("--cnpj"); s.add_argument("--sigla"); s.add_argument("--codigo"); s.add_argument("--nome")
    s.add_argument("--json", action="store_true"); s.add_argument("--xml", action="store_true"); s.set_defaults(f=cmd_participantes)

    s = sub.add_parser("raw", help="chamada generica (body XML em arquivo ou string)")
    s.add_argument("--servico", required=True); s.add_argument("--operacao", required=True); s.add_argument("--body", required=True)
    s.add_argument("--pagina", type=int, default=1); s.add_argument("--itens", type=int, default=100); s.set_defaults(f=cmd_raw)

    s = sub.add_parser("lista", help="lista de relatorios da DRI disponiveis na Plataforma"); s.set_defaults(f=cmd_lista)

    args = p.parse_args(argv)
    try:
        return args.f(args) or 0
    except CCEEFault as e:
        print(f"ERRO CCEE {e.code}: {e.message}\n  uri={e.uri}\n  transactionId={e.transaction_id}", file=sys.stderr)
        return 2
    except ValueError as e:
        print(f"ERRO: {e}", file=sys.stderr)
        return 3


if __name__ == "__main__":
    sys.exit(main())
