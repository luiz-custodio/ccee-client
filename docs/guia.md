# Guia técnico

Como a Plataforma de Integração da CCEE espera ser chamada e como este cliente trata cada ponto. O conteúdo vem do que o código faz e do que foi observado ao usá-lo; a referência oficial são os manuais da própria CCEE.

## 1. O que é preciso ter

- Adesão à Plataforma de Integração, com um certificado digital ICP-Brasil cadastrado na CCEE.
- O certificado em dois arquivos: `certificado.pem` e `chave.key`.
- A senha sistêmica definida na adesão.
- O código de perfil do agente consultado (próprio ou de um agente representado).

## 2. As três verificações de segurança

A plataforma confere, nesta ordem:

1. **TLS mútuo.** O cliente apresenta o certificado na conexão. Sem ele, a conexão nem é aceita.
2. **Usuário e senha no cabeçalho SOAP** (WS-Security UsernameToken). O usuário é o CNPJ do aderente com 14 dígitos, sem pontuação.
3. **Perfil do agente** (`codigoPerfilAgente`). O usuário precisa estar autorizado a usar o perfil informado.

`python ccee.py testar` executa uma chamada simples e diz em qual das três etapas a autenticação parou.

## 3. Envelope

Serviços v2 (caminho `/ws/v2/`):

```xml
<soapenv:Envelope ...>
  <soapenv:Header>
    <mh:messageHeader>
      <mh:codigoPerfilAgente>PERFIL</mh:codigoPerfilAgente>
      <mh:versao>2.1</mh:versao>
    </mh:messageHeader>
    <oas:Security><oas:UsernameToken>
      <oas:Username>CNPJ</oas:Username><oas:Password>SENHA</oas:Password>
    </oas:UsernameToken></oas:Security>
    <mh:paginacao><mh:numero>1</mh:numero><mh:quantidadeItens>100</mh:quantidadeItens></mh:paginacao>
  </soapenv:Header>
  <soapenv:Body>...</soapenv:Body>
</soapenv:Envelope>
```

O serviço de medidas horárias (`ListarMedidaBSv1`, caminho `/ws/medc/`) usa os namespaces v1 e um cabeçalho sem versão e sem paginação. O cliente monta os dois formatos; basta passar `v1=True` em `call`.

## 4. Paginação

A resposta traz no cabeçalho a página atual e o total de páginas. `call_paginas` percorre todas; os métodos `listar_*` já fazem isso e devolvem a lista completa.

## 5. Fluxo da DRI

```
evento contábil do mês  ->  relatórios do evento  ->  quadros do relatório  ->  valores do quadro
listar_divulgacao_evento_contabil   listar_relatorio              listar_resultado_relatorio
```

- O código do evento contábil começa pelo ano e mês e é obtido na primeira chamada.
- Cada relatório (LFN001, SUM001, GFN001...) tem quadros (Q1, Q2...), e cada quadro declara os parâmetros que exige.
- As linhas de valores chegam como texto entre aspas simples separado por vírgula (`'A','B','C'`). O cliente as converte em listas, respeitando vírgulas dentro do texto.

`consultar_relatorio` faz o caminho inteiro a partir da sigla e do nome do quadro.

### Regras de parâmetros

- `CODIGO_EVENTO_CONTABIL` aparece entre os parâmetros exigidos, mas **não deve ser enviado como parâmetro**: ele já vai no próprio pedido. Enviá-lo causa o erro 4001.
- Parâmetro que o quadro não exige também causa o erro 4001.

Por isso `consultar_relatorio` envia somente os parâmetros exigidos pelo quadro e avisa, antes de chamar, quando falta algum.

## 6. Erros

| Código | Significado | O que o cliente faz |
|---|---|---|
| 3001 | Consulta sem dados | Os métodos `listar_*` devolvem lista vazia |
| 4001 | Parâmetro incorreto, sobrando ou faltando | Levanta `CCEEFault` |
| 1001, 1003 | Falha passageira do lado da plataforma | Repete com espera progressiva |
| HTTP 429 | Limite de requisições | Espera um minuto por tentativa e repete |
| Queda de conexão ou tempo esgotado | | Repete; depois da última tentativa, o erro sobe |

`CCEEFault` guarda o código, a mensagem, o serviço e o identificador da transação, que é o dado pedido pelo suporte da CCEE para investigar uma chamada.

O número de tentativas e o intervalo são configuráveis (`tentativas`, `espera_retentativa`).

## 7. Sinal dos valores

Nos relatórios de liquidação, valor negativo significa que o agente paga e valor positivo significa que o agente recebe.

## 8. Serviços

Com método próprio no cliente:

| Método | Serviço |
|---|---|
| `listar_divulgacao_evento_contabil` | DivulgacaoEventoContabilBSv2 |
| `listar_relatorio`, `encontrar_relatorio` | RelatorioBSv2 |
| `listar_resultado_relatorio`, `consultar_relatorio` | ResultadoRelatorioBSv2 |
| `listar_acronimo`, `listar_resultado_acronimo` | AcronimoBSv2, ResultadoBSv2 |
| `listar_participante_mercado` | ParticipanteMercadoBSv2 |
| `listar_perfil_participante_mercado` | PerfilParticipanteMercadoBSv2 |
| `listar_ponto_medicao` | PontoMedicaoBSv2 |
| `listar_medida` | ListarMedidaBSv1 |
| `resumo_financeiro` | combina os relatórios de liquidação, garantia, penalidade e encargos de um mês |

Os demais serviços do catálogo (`SERVICOS` em `ccee_client.py`) são alcançados pela chamada genérica:

```python
resposta = cliente.call("ContratoBSv2", "listarContrato", "<bm:listarContratoRequest/>")
```
