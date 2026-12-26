# EMS backend

Django REST API for estate service-charge billing with M-Pesa paybill payments.

## Local setup

Needs Python 3.13 and a running PostgreSQL whose user may create databases (for tests).

```bash
python -m venv ../.venv && source ../.venv/bin/activate
pip install -r requirements.txt
cp .env.example .env            # then fill in the values
createdb ems_db
python manage.py migrate
python manage.py createsuperuser
python manage.py import_units nkoroi_north.csv   # optional sample data
python manage.py runserver
```

## Environment variables (`.env`)

| Variable | Purpose |
|---|---|
| `DB_NAME`, `DB_USER`, `DB_PASSWORD`, `DB_HOST`, `DB_PORT` | PostgreSQL connection |
| `SECRET_KEY` | Required when `DEBUG` is false |
| `DEBUG`, `ALLOWED_HOSTS`, `CORS_ALLOWED_ORIGINS` | Django and CORS settings |
| `CSRF_TRUSTED_ORIGINS` | Comma-separated origins with scheme, e.g. `https://api.example.co.ke` |
| `MPESA_CONSUMER_KEY`, `MPESA_CONSUMER_SECRET` | Daraja app credentials |
| `MPESA_SHORTCODE`, `MPESA_PASSKEY` | Paybill number and STK passkey |
| `MPESA_CALLBACK_URL` | Public HTTPS STK callback URL without the token, e.g. `https://host/api/callbacks/stk` |
| `MPESA_CALLBACK_TOKEN` | Long random secret that ends both callback URLs |
| `MPESA_BASE_URL` | Defaults to the sandbox; production is `https://api.safaricom.co.ke` |
| `STK_PUSH_THROTTLE_RATE` | STK Push limit per user, default `3/min` |

The `MPESA_*` variables are optional. Without them the app runs, STK Push returns 503 and callbacks return 403.

## M-Pesa

- `POST /api/payments/stk-push/` (resident JWT): `{"amount": 4500, "phone": "0712345678"}`.
- STK results arrive at `/api/callbacks/stk/<token>/`.
- Paybill payments arrive at `/api/callbacks/c2b/<token>/`. Register this as the C2B confirmation URL with Daraja's Register URL API; the app does not do that for you.

Every accepted callback is kept in the admin under *Mpesa callbacks*. Daraja is acknowledged even if processing fails, so check for entries with an `error`. The token is part of the URL, so keep proxy access logs private.

## Production

```bash
pip install -r requirements.txt
python manage.py migrate
python manage.py collectstatic --noinput
gunicorn EMS.wsgi:application --bind 127.0.0.1:8000
```

Set `DEBUG=False`. WhiteNoise serves the static files. Put an HTTPS reverse proxy in front that sets `X-Forwarded-Proto`, overwriting any value sent by the client, because Django trusts that header when `DEBUG` is off.

## Tests

```bash
python manage.py test
```

## Monthly invoicing

```bash
python manage.py generate_monthly_invoices [--month YYYY-MM] [--dry-run]
```

Bills each active resident with a unit, then flags overdue invoices. It is safe to run again.

Cron line, 06:00 on the 1st of each month (server time; replace the paths):

```cron
0 6 1 * * cd /path/to/backend && /path/to/.venv/bin/python manage.py generate_monthly_invoices >> /path/to/invoices.log 2>&1
```

Invoices fall due on the 10th, and are only flagged overdue when the command runs. To flag them from the 11th, run it daily (`0 6 * * *`); this also bills residents added mid-month.
