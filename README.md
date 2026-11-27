# Cliente Python para a Plataforma de Integração da CCEE

Biblioteca e linha de comando em Python para consultar os web services SOAP da Plataforma de Integração da CCEE (Câmara de Comercialização de Energia Elétrica): eventos contábeis, relatórios da DRI, cadastro de agentes e perfis, e medição horária.

> Projeto independente, sem vínculo com a CCEE. Para usar é preciso ser aderente à Plataforma de Integração, com certificado digital cadastrado.

![Linha de comando e testes](docs/terminal.png)

## O que ele resolve

A plataforma é exigente para integrar: três camadas de autenticação, SOAP com dois formatos de envelope, paginação, regras de parâmetros que recusam o pedido por um campo a mais e falhas passageiras do lado do servidor. O cliente cuida disso para que a consulta vire uma chamada de função.

- **Autenticação completa:** certificado na conexão (TLS mútuo), usuário e senha no cabeçalho SOAP e perfil do agente. Um comando de diagnóstico diz em qual das três etapas a autenticação parou.
- **Paginação automática:** os métodos devolvem a lista inteira.
- **Novas tentativas:** falhas passageiras e limite de requisições são repetidos com espera progressiva.
- **Erros legíveis:** cada falha vira uma exceção com código, mensagem, serviço e identificador da transação.
- **Regras de parâmetros:** envia só o que o quadro do relatório exige e avisa antes de chamar quando falta algo.
- **Saída pronta para uso:** listas de dicionários, CSV e JSON.

## Uso pela linha de comando

```
pip install -r requirements.txt
copy .env.example .env        # preencha usuário, senha, perfil e caminhos do certificado

python ccee.py testar                      # valida certificado, usuário/senha e perfil
python ccee.py eventos --mes 2026-08       # eventos contábeis divulgados no mês
python ccee.py relatorios --evento CODIGO  # relatórios, quadros e parâmetros do evento
python ccee.py resultado --evento CODIGO --relatorio LFN001 --quadro Q2 --param CODIGO_AGENTE=12345 --csv lfn001.csv
python ccee.py financeiro --mes 2026-08 --agente 12345 --saida ./saida
python ccee.py cobranca --mes 2026-08      # resumo por agente listado em clientes.csv
python ccee.py lista                       # relatórios da DRI conhecidos (não usa a rede)
```

## Uso como biblioteca

```python
from ccee_client import CCEEClient, CCEEFault

cliente = CCEEClient.from_env()

eventos = cliente.listar_divulgacao_evento_contabil(mes_ano="2026-08")
liquidacao = next(e for e in eventos if "LIQUIDA" in e["nome"])

try:
    quadros = cliente.consultar_relatorio(liquidacao["codigo"], "LFN001", "Q2", {"CODIGO_AGENTE": 12345})
except CCEEFault as erro:
    print(erro.code, erro.message, erro.transaction_id)
else:
    for linha in quadros[0].como_dicts():
        print(linha)
```

O funcionamento da plataforma e as decisões do cliente estão em [docs/guia.md](docs/guia.md).

## Testes

```
python -m pytest
```

São 31 testes que rodam sem rede e sem credenciais: um HTTP falso devolve respostas SOAP fictícias, montadas no formato que o cliente lê. Eles cobrem a montagem do envelope, a paginação, o tratamento de falhas, as novas tentativas, a leitura das respostas e as regras de parâmetros.

Os testes não substituem a validação contra a plataforma real, que depende de um certificado cadastrado.

## Requisitos

- Python 3.12 ou mais recente.
- `requests`, `lxml` e `python-dotenv`.
- Certificado ICP-Brasil cadastrado na CCEE, em `certificado.pem` e `chave.key`.
- Senha sistêmica da adesão e o código de perfil do agente consultado.

O arquivo `.env`, os certificados e o `clientes.csv` estão no `.gitignore` e nunca devem ser versionados.

## Alcance

- Métodos prontos para eventos contábeis, relatórios e resultados da DRI, acrônimos, participantes, perfis, pontos de medição e medidas horárias.
- Os demais serviços do catálogo são alcançados pela chamada genérica `call`.
- Desenvolvido e usado contra o ambiente de produção da plataforma; o ambiente piloto é selecionável.

---

## English

A Python library and command-line tool for the SOAP web services of CCEE's Integration Platform (the Brazilian electricity trading chamber): accounting events, settlement reports, market participants and profiles, and hourly metering. It handles mutual TLS plus WS-Security authentication, two SOAP envelope formats, pagination, retries with progressive backoff for transient failures and rate limits, structured faults with transaction IDs, and the platform's strict parameter rules.

Independent project, not affiliated with CCEE. Using it requires a digital certificate registered with the platform. The 31 automated tests run offline against synthetic SOAP responses.
