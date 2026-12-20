# Deploying Hazwise

The local stack needs none of this: Mailpit catches every email, and the default rate limits suit a demo. Read this page before you run Hazwise anywhere other people can reach it.

## Sending real email

Hazwise sends one kind of email: password reset links. The worker sends them through any SMTP server named in `.env`. Brevo is the suggested provider for a hosted deployment.

### Setting up Brevo

1. In your Brevo account, add the address you want to send from as a sender, and verify it with the code Brevo emails to it.
2. On Brevo's **SMTP & API** settings page, generate an SMTP key. The same page shows your SMTP login, which ends in `@smtp-brevo.com`. The SMTP key isn't the same thing as an API key.
3. In `.env`, set the server, your login and key, the verified sender, and the public address of the app:

   ```bash
   SMTP_HOST=smtp-relay.brevo.com
   SMTP_PORT=587
   SMTP_SECURITY=starttls
   SMTP_USERNAME=<your SMTP login>
   SMTP_PASSWORD=<your SMTP key>
   MAIL_FROM=Hazwise <the address you verified>
   FRONTEND_URL=https://<the address where people open Hazwise>
   ```

   Reset links point at `FRONTEND_URL`. `MAIL_FROM` must be a verified sender. Don't use the SMTP login as the sender address.
4. Recreate the API and worker so they read the new settings:

   ```bash
   make up
   ```

5. Send a test email to an inbox you can read:

   ```bash
   make test-email TO=you@example.com
   ```

   The command prints the server, the security mode, the login and the sender, and never the password. When the email is sent, it ends with `Sent. Check the inbox of you@example.com, and its spam folder.` When sending fails, it says which setting to check. For example, a refused login points at `SMTP_USERNAME` and `SMTP_PASSWORD`, and a refused sender points at `MAIL_FROM`.

### Using another SMTP server

Any SMTP server works. Set `SMTP_SECURITY` to match the port: `starttls` for port 587, `ssl` for port 465, or `none` for a server without encryption, such as Mailpit on port 1025. With `APP_ENV=production`, the API and worker refuse to start if a login is set without encryption, or if `FRONTEND_URL` points at localhost.

To go back to Mailpit, remove the `SMTP_*` lines from `.env` and run `make up`.

## Configuring rate limits

Hazwise limits the requests that invite password guessing or cost money. Over a limit, the API answers `429 Too Many Requests` with a `Retry-After` header, and the app shows a message such as "Too many requests. Try again in 4 minutes."

| Setting | Default | What it counts |
|---|---|---|
| `RATE_LIMIT_LOGIN_IP` | `20/10m` | Sign-in attempts from one IP address |
| `RATE_LIMIT_LOGIN_EMAIL` | `10/10m` | Failed sign-ins for one email address; after that, the address is locked until the window ends, even for the right password |
| `RATE_LIMIT_REGISTER_IP` | `5/1h` | New organizations from one IP address |
| `RATE_LIMIT_PASSWORD_RESET_IP` | `5/15m` | Reset email requests from one IP address |
| `RATE_LIMIT_PASSWORD_RESET_CONFIRM_IP` | `10/15m` | Attempts to use a reset link from one IP address |
| `RATE_LIMIT_ASSISTANT_USER` | `60/1h` | Assistant questions from one user |
| `RATE_LIMIT_ANALYSIS_USER` | `20/1h` | Assessment analysis runs from one user |
| `RATE_LIMIT_DOCUMENTS_USER` | `30/1h` | Uploads and reprocess requests from one user |

To change a limit, set it in `.env` as a count and a period (`s`, `m`, `h` or `d`), such as `100/1h`, or `off`. To turn every limit off, set `RATE_LIMIT_ENABLED=false`. Run `make up` afterwards.

The counters live in Redis and reset at the end of each window. If Redis is down, requests aren't limited. Behind a reverse proxy, start uvicorn with `--proxy-headers --forwarded-allow-ips=<the proxy's address>`; otherwise every request seems to come from the proxy, and the IP limits apply to everyone at once.
