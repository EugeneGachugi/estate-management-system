# Plan: write TASKS.md (4-phase implementation plan for EMS backend)

## Context
The audit showed the EMS backend is a model layer that does not import (`payments/models.py`), has migrations only for `users`, no tests, no API, and committed `.env`/`.pyc` files. The user wants a phased, checkbox-based `TASKS.md` at the repo root (`/home/eujoh/Desktop/EMS/backend/TASKS.md`). No application code is changed in this step: the only file created after approval is `TASKS.md`.

## Conventions stated at the top of TASKS.md
- Every task touches 1-3 files, ships with automated tests (or a check command where tests are meaningless, e.g. git hygiene), and lists one exact verification command.
- Run from `backend/` with `source ../.venv/bin/activate`. Postgres must be running (settings have no SQLite fallback); Django creates `test_<DB_NAME>` automatically.
- Phases are sequential; do not start a phase until the previous phase's final task passes.

## Phase 1: Repo hygiene, model fixes & migrations
- [x] 1.1 `.gitignore` (new) + untrack: ignore `.env`, `__pycache__/`, `*.pyc`, `db.sqlite3`, `.~lock.*`, `.venv/`; `git rm -r --cached .env` and cached `__pycache__` dirs (local `.env` kept); delete `.~lock.CLAUDE.md#`. Verify: `git check-ignore -v .env db.sqlite3 EMS/__pycache__ && git ls-files | grep -E '\.env$|__pycache__|\.pyc$' | wc -l` (expect 0) and `test -f .env`.
- [x] 1.2 Fix `ResidentProfile.__str__` indentation (`residents/models.py`) + test in `residents/tests.py` (assigned/unassigned string). Verify: `python manage.py test residents`. (Test DB needs migrations, so run after 1.4 or use `--keepdb` once migrated; order note in file.)
- [x] 1.3 Fix `payments/models.py`: `models.Model`, `Meta.ordering`, FK `invoice` (lowercase), `house_unit` field name, `amount_paid` default `Decimal('0.00')`, `Payment.resident` null/blank. Add model tests in `payments/tests.py` (total_bill recompute, remaining_balance, nullable resident, receipt uniqueness). Verify: `python manage.py check`.
- [x] 1.4 Generate and apply migrations for `estates`, `residents`, `payments` (`migrations/0001_initial.py` each; commit them). Verify: `python manage.py makemigrations --check --dry-run && python manage.py migrate && python manage.py check`.
- [x] 1.5 Phase gate: run the model tests from 1.2/1.3. Verify: `python manage.py test residents payments`.

## Phase 2: Billing & M-Pesa reconciliation services + tests
- [x] 2.1 `payments/services.py`: Decimal everywhere (no floats, amounts passed as `Decimal`/str), fix `house_unit`/`payment_date` typos, `generate_monthly_invoice` carries `previous_balance` as Decimal. Tests: invoice creation, carry-over, duplicate-month returns None, unassigned resident raises. Verify: `python manage.py test payments.tests.BillingServiceInvoiceTests`.
- [x] 2.2 Move `process_automated_paybill_payment` into `BillingService` as a staticmethod; unmatched account reference and no-active-resident both create `is_reconciled=False` payments with null resident. Tests for both paths. Verify: `python manage.py test payments.tests.UnmatchedPaymentTests`.
- [x] 2.3 Idempotency on `mpesa_receipt_number` (return the existing payment, no balance change; guard against `IntegrityError` race inside `transaction.atomic`). Test: same receipt twice. Verify: `python manage.py test payments.tests.IdempotencyTests`.
- [x] 2.4 Allocation logic: exact, partial (`PARTIALLY_PAID`), and overpayment spill-over across oldest-first invoices (OVERDUE included in the allocatable set, ordered by `billing_month`); leftover credit stays on the payment, `is_reconciled` set only if fully applied. Needs a way to record allocations beyond the single `payment.invoice` FK: decide between a small `PaymentAllocation` model (adds a migration, files: `payments/models.py`, `payments/services.py`) or documented single-FK semantics. Tests for each case. Verify: `python manage.py test payments.tests.AllocationTests`.
- [x] 2.4b OVERDUE handling: `BillingService.mark_overdue(today)` flags unpaid/partial invoices past `due_date`; invoice generation carries their balance forward. Tests. Verify: `python manage.py test payments.tests.OverdueTests`.
- [x] 2.5 Phase gate: full payments suite. Verify: `python manage.py test payments`.

## Phase 3: DRF config, auth, permissions & CRUD APIs
- [x] 3.1 `EMS/settings.py` + `.env.example`: add `rest_framework` to `INSTALLED_APPS`, `REST_FRAMEWORK` defaults (JWT auth, `IsAuthenticated`, pagination), move `SECRET_KEY`/`DEBUG`/`ALLOWED_HOSTS` to env vars (fail loudly if `SECRET_KEY` missing when `DEBUG` is false). Test: `EMS/tests.py` settings smoke test. Verify: `python manage.py check --deploy` is informational; gate is `python manage.py test EMS`.
- [x] 3.2 Register all models in each app's `admin.py` (`users`, `estates`, `residents`, `payments`). Test: admin changelist loads for each model as superuser. Verify: `python manage.py test users estates residents payments --pattern='test_admin*.py'`.
- [x] 3.3 JWT auth: install `djangorestframework-simplejwt` (add `requirements.txt`, which does not exist yet), token obtain/refresh routes in `EMS/urls.py`. Test: login returns tokens, bad creds 401. Verify: `python manage.py test users.tests.AuthTests`.
- [x] 3.4 Roles & permissions: add `role` field (`ADMIN`, `ESTATE_MANAGER`, `RESIDENT`) to `User` (new users migration) and `OneToOne` link `ResidentProfile.user` (null, new residents migration); `core/permissions.py` or `users/permissions.py` with `IsAdminOrManager` and `IsOwnerResident`. Tests on each permission class. Verify: `python manage.py makemigrations --check && python manage.py test users`.
- [x] 3.5 Estates API: serializers, viewsets (Zone/Estate/Block/HouseUnit), `estates/urls.py` via DRF router; admin/manager write, residents read-only on own unit. Tests. Verify: `python manage.py test estates`.
- [x] 3.6 Residents API: serializer, viewset, urls; managers CRUD, resident sees only own profile. Tests. Verify: `python manage.py test residents`.
- [x] 3.7 Payments API: read-only `Invoice` and `Payment` viewsets (filter by status/month, resident scoped to own records), manager can list all and manually trigger reconciliation of unreconciled payments. Tests. Verify: `python manage.py test payments`.
- [x] 3.8 Phase gate: wire all routers in `EMS/urls.py`. Verify: `python manage.py test`.

## Phase 4: M-Pesa Daraja integration & automated monthly invoicing
- [x] 4.1 `payments/mpesa.py` Daraja client (OAuth token, STK Push request) with credentials from env (`MPESA_CONSUMER_KEY`, `MPESA_CONSUMER_SECRET`, `MPESA_SHORTCODE`, `MPESA_PASSKEY`, `MPESA_CALLBACK_URL`, base URL for sandbox/prod) added to `.env.example`. Tests with `unittest.mock.patch` on `requests` (add `requests` to requirements). Verify: `python manage.py test payments.tests.DarajaClientTests`.
- [x] 4.2 STK Push initiation endpoint (`payments/views.py`, `payments/urls.py`): authenticated resident posts amount/phone, endpoint calls the client mock. Tests: success, Daraja error, permission. Verify: `python manage.py test payments.tests.StkPushViewTests`.
- [x] 4.3 Callback webhook for Paybill C2B confirmation and STK callback: parse payload, call `BillingService.process_automated_paybill_payment`, always respond with the Daraja ack JSON, store `raw_callback_data`, tolerate replays (idempotent via 2.3). Restrict by shared-secret path token or IP allowlist (decision needed, see open questions). Tests with realistic sample payloads: success, failed STK (`ResultCode != 0`), duplicate, unknown account. Verify: `python manage.py test payments.tests.CallbackWebhookTests`.
- [x] 4.4 Management command `payments/management/commands/generate_monthly_invoices.py` (`--month YYYY-MM`, `--dry-run`): bills every active resident with a unit via `BillingService`, then calls `mark_overdue`. Tests: creates invoices, second run creates none, skips unassigned residents, carries balances. Verify: `python manage.py test payments.tests.GenerateMonthlyInvoicesCommandTests` and `python manage.py generate_monthly_invoices --dry-run`.
- [x] 4.5 Scheduling docs (cron line in `README.md`) and final gate. Verify: `python manage.py test && python manage.py check`.

## Open questions to flag in TASKS.md (not blocking)
- Callback authentication method for 4.3. **Decided:** shared-secret path token (`MPESA_CALLBACK_TOKEN`), compared with `hmac.compare_digest`; 403 on mismatch. No IP allowlist.
- Overpayment model: `PaymentAllocation` table vs single FK (task 2.4).
- Whether residents log in via `User` linked to `ResidentProfile` (assumed in 3.4).

## Verification of this step
After approval: create only `/home/eujoh/Desktop/EMS/backend/TASKS.md` with the content above, confirm with `ls TASKS.md` and `git status --short` that no application file changed.
