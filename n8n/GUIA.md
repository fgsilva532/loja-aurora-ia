# Usar o fluxo no n8n

O fluxo recebe a mensagem, consulta a API e responde. Quando o assistente não sabe a resposta, abre um chamado para a equipe.

1. Instale o Node.js 24 e rode `npx n8n`. Abra http://localhost:5678 e crie a conta local. Se aparecer erro com o endereço `::`, rode antes `$env:N8N_LISTEN_ADDRESS="127.0.0.1"`.
2. Crie duas credenciais do tipo **Header Auth**:
   - `Loja Aurora API`: nome `X-API-Key` e, no valor, a `SERVICE_API_KEY` do arquivo `.env`.
   - `Loja Aurora Webhook`: nome `X-Webhook-Key` e um segredo que você escolher.
3. Importe `customer-support.json` e selecione as credenciais: `Loja Aurora Webhook` no nó **Receive message** e `Loja Aurora API` nos nós **Ask assistant** e **Open ticket**. Faça o mesmo com `login.json`, nos nós **Receive login**, **Log in** e **Request code**.
4. Com a API rodando, publique os dois fluxos e teste no PowerShell:

```powershell
$corpo = @{ event_id = "teste-1"; message = "Quantos dias tenho para devolver?" } | ConvertTo-Json
Invoke-RestMethod -Method Post -Uri http://localhost:5678/webhook/store-support `
  -Headers @{ "X-Webhook-Key" = "seu-segredo" } -ContentType "application/json; charset=utf-8" `
  -Body ([Text.Encoding]::UTF8.GetBytes($corpo))
```

Para consultar um pedido, o cliente precisa entrar. O código aparece na janela da API, porque os clientes são fictícios e não recebem e-mail:

```powershell
$chave = @{ "X-Webhook-Key" = "seu-segredo" }
$url = "http://localhost:5678/webhook/store-login"
Invoke-RestMethod -Method Post -Uri $url -Headers $chave -ContentType "application/json" -Body '{"email":"cliente1@example.com"}'
$codigo = Read-Host "Código mostrado na janela da API"
$login = Invoke-RestMethod -Method Post -Uri $url -Headers $chave -ContentType "application/json" `
  -Body (@{ email = "cliente1@example.com"; code = $codigo } | ConvertTo-Json)
$login.customer_pass
```

Inclua o resultado como `customer_pass = $login.customer_pass` no `$corpo` do primeiro exemplo. O passe vale por 30 minutos.

Use um `event_id` novo para cada mensagem. Repetir o mesmo não duplica o atendimento nem o chamado.

Se o n8n estiver no Docker, troque `127.0.0.1` por `host.docker.internal` nos nós HTTP e inicie a API com `--host 0.0.0.0`.

O fluxo não guarda o histórico das execuções, porque as mensagens podem conter dados pessoais. Para depurar com dados fictícios, ligue o histórico nas configurações do fluxo.

## Aviso de erro

Importe `error-alert.json` e publique-o antes de `customer-support.json`. Quando o atendimento falha, o cliente recebe uma mensagem de indisponibilidade e o n8n grava data, fluxo, etapa e motivo na tabela **Alerts**, em **Data tables**. O texto do cliente não é gravado.

### Receber por e-mail (Gmail)

1. Na sua conta Google, ative a verificação em duas etapas e crie uma **senha de app** em https://myaccount.google.com/apppasswords.
2. No n8n, crie uma credencial **SMTP** com o nome `Loja Aurora Email`: usuário = seu Gmail, senha = a senha de app, host `smtp.gmail.com`, porta `465` e **SSL/TLS** ligado.
3. No nó **Send email**, selecione a credencial e troque `voce@example.com` pelo seu endereço nos dois campos. Publique o fluxo.

O n8n só publica este fluxo depois que a credencial existe. Para não encher a caixa de entrada, o fluxo envia no máximo um e-mail a cada 30 minutos. As demais falhas ficam na tabela.

Para testar, feche a janela da API e envie uma mensagem pelo webhook.

## E-mail de chamado aberto

Quando o assistente não sabe responder, a API abre um chamado no banco. O fluxo de atendimento pode também avisar a equipe por e-mail, com o número do chamado, o horário, o motivo e a pergunta do cliente. Os dados pessoais encontrados na pergunta viram marcadores, mas alguns podem escapar. Repetir o mesmo `event_id` não gera outro aviso.

O nó **Email the team** vem desativado, para o fluxo funcionar sem conta de e-mail. Para usar:

1. Crie a credencial `Loja Aurora Email`, como na seção anterior.
2. No fluxo de atendimento, selecione a credencial nesse nó, troque `voce@example.com` nos dois campos e ative o nó com a tecla **D**.
3. Publique o fluxo.

O e-mail sai depois da resposta ao cliente. Se o envio falhar, o cliente não é afetado, e a falha vai para a tabela **Alerts**.

## E-mails do chat e do histórico dos chamados

O chat em `/chat` funciona sem o n8n. Para a equipe receber também o e-mail dos chamados abertos nele, preencha no `.env` e reinicie a API:

```
N8N_WEBHOOK_URL=http://127.0.0.1:5678/webhook/store-support
WEBHOOK_KEY=<o segredo da credencial Loja Aurora Webhook>
```

A API chama o fluxo só quando a pergunta precisa de uma pessoa. Se o n8n estiver desligado, o chamado é aberto do mesmo jeito, sem o e-mail.

Para receber também um e-mail quando um chamado é **encerrado** ou **reaberto**, com o histórico completo:

1. Importe `ticket-notification.json` e selecione as credenciais `Loja Aurora Webhook`, no primeiro nó, e `Loja Aurora Email`, no segundo.
2. Troque `voce@example.com` pelo seu endereço nos dois campos e publique o fluxo.
3. No `.env`, preencha `N8N_NOTIFICATIONS_URL=http://127.0.0.1:5678/webhook/store-ticket-notification` e reinicie a API.

Os dados pessoais encontrados nos textos viram marcadores, mas alguns podem escapar.

## Limite

Se o próprio n8n estiver desligado, nenhum aviso é gerado. Em produção, use também um monitor externo.
