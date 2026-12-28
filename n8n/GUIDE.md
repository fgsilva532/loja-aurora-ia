# Using the workflow in n8n

The workflow receives the message, asks the API and responds. When the assistant does not know the answer, it opens a ticket for the team.

1. Install Node.js 24 and run `npx n8n`. Open http://localhost:5678 and create the local account. If an error with the address `::` appears, first run `$env:N8N_LISTEN_ADDRESS="127.0.0.1"`.
2. Create two credentials of the type **Header Auth**:
   - `Aurora AI Store API`: name `X-API-Key` and, as the value, the `SERVICE_API_KEY` from the `.env` file.
   - `Aurora AI Store Webhook`: name `X-Webhook-Key` and a secret of your choice.
3. Import `customer-support.json` and select the credentials: `Aurora AI Store Webhook` in the **Receive message** node and `Aurora AI Store API` in the **Ask assistant** and **Open ticket** nodes. Do the same with `login.json`, in the **Receive login**, **Log in** and **Request code** nodes.
4. With the API running, publish both workflows and test them in PowerShell:

```powershell
$body = @{ event_id = "test-1"; message = "How many days do I have to return a product?" } | ConvertTo-Json
Invoke-RestMethod -Method Post -Uri http://localhost:5678/webhook/store-support `
  -Headers @{ "X-Webhook-Key" = "your-secret" } -ContentType "application/json; charset=utf-8" `
  -Body ([Text.Encoding]::UTF8.GetBytes($body))
```

The assistant answers in the language of the message, Portuguese or English. The optional `language` field (`pt` or `en`) says which one to use when the message gives no hint, such as "ok". Without it, the answer is in English.

To look up an order, the customer has to log in. The code appears in the API window, because the customers are fictional and receive no email:

```powershell
$headers = @{ "X-Webhook-Key" = "your-secret" }
$url = "http://localhost:5678/webhook/store-login"
Invoke-RestMethod -Method Post -Uri $url -Headers $headers -ContentType "application/json" -Body '{"email":"cliente1@example.com"}'
$code = Read-Host "Code shown in the API window"
$login = Invoke-RestMethod -Method Post -Uri $url -Headers $headers -ContentType "application/json" `
  -Body (@{ email = "cliente1@example.com"; code = $code } | ConvertTo-Json)
$login.customer_pass
```

Add the result as `customer_pass = $login.customer_pass` to the `$body` of the first example. The pass is valid for 30 minutes.

Use a new `event_id` for each message. Repeating one duplicates neither the request nor the ticket.

If n8n runs in Docker, replace `127.0.0.1` with `host.docker.internal` in the HTTP nodes and start the API with `--host 0.0.0.0`.

The workflow does not keep the execution history, because the messages may contain personal data. To debug with fictional data, turn the history on in the workflow settings.

## Error alert

Import `error-alert.json` and publish it before `customer-support.json`. When support fails, the customer receives an unavailability message and n8n records the date, workflow, step and reason in the **Alerts** table, under **Data tables**. The customer's text is not recorded.

### Receiving it by email (Gmail)

1. In your Google account, turn on 2-Step Verification and create an **app password** at https://myaccount.google.com/apppasswords.
2. In n8n, create an **SMTP** credential named `Aurora AI Store Email`: user = your Gmail address, password = the app password, host `smtp.gmail.com`, port `465` and **SSL/TLS** on.
3. In the **Send email** node, select the credential and replace `you@example.com` with your address in both fields. Publish the workflow.

n8n only publishes this workflow once the credential exists. To avoid filling the inbox, the workflow sends at most one email every 30 minutes. The other failures stay in the table.

To test it, close the API window and send a message through the webhook.

## Email for an opened ticket

When the assistant does not know the answer, the API opens a ticket in the database. The support workflow can also email the team, with the ticket number, the time, the reason, the customer's language and the question. The personal data found in the question becomes placeholders, but some may get through. Repeating the same `event_id` does not send another email.

The **Email the team** node comes disabled, so that the workflow runs without an email account. To use it:

1. Create the `Aurora AI Store Email` credential, as in the previous section.
2. In the support workflow, select the credential in this node, replace `you@example.com` in both fields and enable the node with the **D** key.
3. Publish the workflow.

The email is sent after the customer gets the answer. If sending fails, the customer is not affected, and the failure goes to the **Alerts** table.

## Emails for the chat and for the ticket history

The chat at `/chat` works without n8n. For the team to also receive the email for tickets opened there, fill these in in `.env` and restart the API:

```
N8N_WEBHOOK_URL=http://127.0.0.1:5678/webhook/store-support
WEBHOOK_KEY=<the secret of the Aurora AI Store Webhook credential>
```

The API calls the workflow only when the question needs a person. If n8n is off, the ticket is opened all the same, without the email.

To also receive an email when a ticket is **closed** or **reopened**, with its full history:

1. Import `ticket-notification.json` and select the `Aurora AI Store Webhook` credential in the first node and `Aurora AI Store Email` in the second.
2. Replace `you@example.com` with your address in both fields and publish the workflow.
3. In `.env`, set `N8N_NOTIFICATIONS_URL=http://127.0.0.1:5678/webhook/store-ticket-notification` and restart the API.

The personal data found in the texts becomes placeholders, but some may get through.

## Limit

If n8n itself is off, no alert is generated. In production, also use an external monitor.
