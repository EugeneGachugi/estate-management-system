from datetime import date, timedelta
from decimal import Decimal

from django.db import IntegrityError, transaction
from django.test import TestCase
from django.utils import timezone

from estates.models import Zone, Estate, HouseUnit
from residents.models import ResidentProfile
from payments.models import Invoice, Payment


def make_unit(ref="REF1", charge="1000.00", number="A1"):
    zone, _ = Zone.objects.get_or_create(name="Z1")
    estate, _ = Estate.objects.get_or_create(zone=zone, name="E1")
    return HouseUnit.objects.create(estate=estate, house_number=number,
                                    mpesa_account_reference=ref, service_charge=Decimal(charge))


def make_resident(unit=None, phone="254700000001", name="Jane Doe"):
    return ResidentProfile.objects.create(full_name=name, phone_number=phone, current_unit=unit)


def make_invoice(resident, unit, month=date(2026, 1, 1), due="1000.00", prev="0.00", **kw):
    return Invoice.objects.create(
        resident=resident, house_unit=unit, billing_month=month,
        issue_date=month, due_date=month.replace(day=10),
        amount_due=Decimal(due), previous_balance=Decimal(prev), **kw)


class InvoiceModelTests(TestCase):
    def setUp(self):
        self.unit = make_unit()
        self.resident = make_resident(self.unit)

    def test_total_bill_recomputed_on_save(self):
        inv = make_invoice(self.resident, self.unit, due="1000.00", prev="250.00")
        self.assertEqual(inv.total_bill, Decimal("1250.00"))
        inv.amount_due = Decimal("500.00")
        inv.save()
        inv.refresh_from_db()
        self.assertEqual(inv.total_bill, Decimal("750.00"))

    def test_amount_paid_defaults_to_zero_and_remaining_balance(self):
        inv = make_invoice(self.resident, self.unit)
        self.assertEqual(inv.amount_paid, Decimal("0.00"))
        inv.amount_paid = Decimal("400.00")
        self.assertEqual(inv.remaining_balance, Decimal("600.00"))

    def test_str(self):
        inv = make_invoice(self.resident, self.unit)
        self.assertIn("January 2026", str(inv))

    def test_one_invoice_per_resident_month(self):
        make_invoice(self.resident, self.unit)
        with self.assertRaises(IntegrityError), transaction.atomic():
            make_invoice(self.resident, self.unit)


class PaymentModelTests(TestCase):
    def _payment(self, code="ABC123", **kw):
        return Payment.objects.create(amount=Decimal("100.00"), payment_date=timezone.now(),
                                      mpesa_receipt_number=code, phone_number="254700000001", **kw)

    def test_resident_and_invoice_nullable(self):
        p = self._payment()
        self.assertIsNone(p.resident)
        self.assertIsNone(p.invoice)
        self.assertFalse(p.is_reconciled)

    def test_receipt_number_unique(self):
        self._payment("DUP1")
        with self.assertRaises(IntegrityError), transaction.atomic():
            self._payment("DUP1")

    def test_ordering_newest_first(self):
        now = timezone.now()
        old = self._payment("OLD", ) ; old.payment_date = now - timedelta(days=1); old.save()
        new = self._payment("NEW")
        self.assertEqual(list(Payment.objects.all()), [new, old])


from payments.services import BillingService  # noqa: E402


class BillingServiceInvoiceTests(TestCase):
    def setUp(self):
        self.unit = make_unit(charge="1500.00")
        self.resident = make_resident(self.unit)

    def test_creates_invoice(self):
        inv = BillingService.generate_monthly_invoice(self.resident, date(2026, 3, 15))
        self.assertEqual(inv.billing_month, date(2026, 3, 1))
        self.assertEqual(inv.due_date, date(2026, 3, 10))
        self.assertEqual(inv.amount_due, Decimal("1500.00"))
        self.assertEqual(inv.previous_balance, Decimal("0.00"))
        self.assertEqual(inv.house_unit, self.unit)

    def test_carries_over_balance(self):
        first = BillingService.generate_monthly_invoice(self.resident, date(2026, 3, 1))
        first.amount_paid = Decimal("500.00")
        first.save()
        second = BillingService.generate_monthly_invoice(self.resident, date(2026, 4, 1))
        self.assertEqual(second.previous_balance, Decimal("1000.00"))
        self.assertEqual(second.total_bill, Decimal("2500.00"))
        self.assertIsInstance(second.previous_balance, Decimal)

    def test_duplicate_month_returns_none(self):
        BillingService.generate_monthly_invoice(self.resident, date(2026, 3, 1))
        self.assertIsNone(BillingService.generate_monthly_invoice(self.resident, date(2026, 3, 20)))
        self.assertEqual(Invoice.objects.count(), 1)

    def test_unassigned_resident_raises(self):
        r = make_resident(None, phone="254700000099")
        with self.assertRaises(ValueError):
            BillingService.generate_monthly_invoice(r, date(2026, 3, 1))


def pay(ref, code, amount, phone="254700000001"):
    return BillingService.process_automated_paybill_payment(ref, code, amount, phone, {"x": 1})


class UnmatchedPaymentTests(TestCase):
    def test_unknown_account_reference(self):
        p = pay("NOPE", "R1", "500.00")
        self.assertIsNone(p.resident)
        self.assertFalse(p.is_reconciled)
        self.assertEqual(p.amount, Decimal("500.00"))

    def test_unit_without_active_resident(self):
        unit = make_unit()
        make_resident(unit).__class__.objects.update(is_active=False)
        p = pay(unit.mpesa_account_reference, "R2", "500.00")
        self.assertIsNone(p.resident)
        self.assertFalse(p.is_reconciled)

    def test_float_amount_rejected_and_nonpositive(self):
        with self.assertRaises(TypeError):
            pay("NOPE", "R3", 10.5)
        with self.assertRaises(ValueError):
            pay("NOPE", "R3", "0")


class IdempotencyTests(TestCase):
    def test_same_receipt_twice(self):
        unit = make_unit()
        res = make_resident(unit)
        inv = BillingService.generate_monthly_invoice(res, date(2026, 3, 1))
        p1 = pay("REF1", "DUPE", "400.00")
        p2 = pay("REF1", "DUPE", "400.00")
        self.assertEqual(p1.pk, p2.pk)
        self.assertEqual(Payment.objects.count(), 1)
        inv.refresh_from_db()
        self.assertEqual(inv.amount_paid, Decimal("400.00"))


class AllocationTests(TestCase):
    def setUp(self):
        self.unit = make_unit(charge="1000.00")
        self.res = make_resident(self.unit)

    def test_exact_payment(self):
        inv = BillingService.generate_monthly_invoice(self.res, date(2026, 3, 1))
        p = pay("REF1", "E1", "1000.00")
        inv.refresh_from_db()
        self.assertEqual(inv.status, Invoice.Status.PAID)
        self.assertTrue(p.is_reconciled)
        self.assertEqual(p.invoice, inv)

    def test_partial_payment(self):
        inv = BillingService.generate_monthly_invoice(self.res, date(2026, 3, 1))
        p = pay("REF1", "P1", "300.00")
        inv.refresh_from_db()
        self.assertEqual(inv.status, Invoice.Status.PARTIALLY_PAID)
        self.assertEqual(inv.remaining_balance, Decimal("700.00"))
        self.assertTrue(p.is_reconciled)

    def test_overpayment_spills_to_oldest_first(self):
        march = BillingService.generate_monthly_invoice(self.res, date(2026, 3, 1))
        april = BillingService.generate_monthly_invoice(self.res, date(2026, 4, 1))
        self.assertEqual(april.total_bill, Decimal("2000.00"))
        p = pay("REF1", "O1", "1500.00")
        march.refresh_from_db(); april.refresh_from_db()
        self.assertEqual(march.status, Invoice.Status.PAID)
        self.assertEqual(april.status, Invoice.Status.PARTIALLY_PAID)
        # 2000 owed in total, 1500 paid: 500 left, not 1000 (no double billing).
        self.assertEqual(april.remaining_balance, Decimal("500.00"))
        self.assertEqual([a.amount for a in p.allocations.order_by('created_at')],
                         [Decimal("1000.00"), Decimal("500.00")])
        self.assertTrue(p.is_reconciled)

    def test_overpayment_beyond_all_invoices_leaves_credit(self):
        inv = BillingService.generate_monthly_invoice(self.res, date(2026, 3, 1))
        p = pay("REF1", "C1", "1200.00")
        inv.refresh_from_db()
        self.assertEqual(inv.status, Invoice.Status.PAID)
        self.assertFalse(p.is_reconciled)
        self.assertEqual(sum(a.amount for a in p.allocations.all()), Decimal("1000.00"))

    def test_no_invoices_unreconciled(self):
        p = pay("REF1", "N1", "100.00")
        self.assertEqual(p.resident, self.res)
        self.assertFalse(p.is_reconciled)

    def test_overdue_invoice_is_allocatable(self):
        inv = BillingService.generate_monthly_invoice(self.res, date(2026, 3, 1))
        BillingService.mark_overdue(date(2026, 4, 1))
        pay("REF1", "OD1", "1000.00")
        inv.refresh_from_db()
        self.assertEqual(inv.status, Invoice.Status.PAID)


class OverdueTests(TestCase):
    def setUp(self):
        self.unit = make_unit(charge="1000.00")
        self.res = make_resident(self.unit)

    def test_marks_past_due_only(self):
        inv = BillingService.generate_monthly_invoice(self.res, date(2026, 3, 1))
        self.assertEqual(BillingService.mark_overdue(date(2026, 3, 10)), 0)
        self.assertEqual(BillingService.mark_overdue(date(2026, 3, 11)), 1)
        inv.refresh_from_db()
        self.assertEqual(inv.status, Invoice.Status.OVERDUE)

    def test_paid_not_marked(self):
        inv = BillingService.generate_monthly_invoice(self.res, date(2026, 3, 1))
        pay("REF1", "X1", "1000.00")
        self.assertEqual(BillingService.mark_overdue(date(2026, 5, 1)), 0)

    def test_partial_is_marked_and_balance_carried(self):
        BillingService.generate_monthly_invoice(self.res, date(2026, 3, 1))
        pay("REF1", "X2", "400.00")
        BillingService.mark_overdue(date(2026, 4, 1))
        nxt = BillingService.generate_monthly_invoice(self.res, date(2026, 4, 1))
        self.assertEqual(nxt.previous_balance, Decimal("600.00"))


from rest_framework.test import APIClient  # noqa: E402
from users.models import User  # noqa: E402


class PaymentsApiTests(TestCase):
    def setUp(self):
        self.unit = make_unit(charge="1000.00")
        self.u1 = User.objects.create_user("a@x.com", "a", "pw12345!!")
        self.u2 = User.objects.create_user("b@x.com", "b", "pw12345!!")
        self.r1 = ResidentProfile.objects.create(full_name="A", phone_number="1", user=self.u1,
                                                 current_unit=self.unit)
        unit2 = make_unit(ref="REF2", number="A2")
        self.r2 = ResidentProfile.objects.create(full_name="B", phone_number="2", user=self.u2,
                                                 current_unit=unit2)
        self.manager = User.objects.create_user("m@x.com", "m", "pw12345!!", role=User.Role.ESTATE_MANAGER)
        BillingService.generate_monthly_invoice(self.r1, date(2026, 3, 1))
        BillingService.generate_monthly_invoice(self.r2, date(2026, 3, 1))
        BillingService.generate_monthly_invoice(self.r1, date(2026, 4, 1))
        pay("REF1", "API1", "100.00")

    def client_for(self, user):
        c = APIClient()
        c.force_authenticate(user)
        return c

    def test_manager_sees_all(self):
        c = self.client_for(self.manager)
        self.assertEqual(c.get('/api/invoices/').data['count'], 3)
        self.assertEqual(c.get('/api/payments/').data['count'], 1)

    def test_resident_scoped(self):
        self.assertEqual(self.client_for(self.u1).get('/api/invoices/').data['count'], 2)
        self.assertEqual(self.client_for(self.u2).get('/api/invoices/').data['count'], 1)
        self.assertEqual(self.client_for(self.u2).get('/api/payments/').data['count'], 0)

    def test_filters(self):
        c = self.client_for(self.manager)
        self.assertEqual(c.get('/api/invoices/?billing_month=2026-04-01').data['count'], 1)
        self.assertEqual(c.get('/api/invoices/?status=PARTIALLY_PAID').data['count'], 1)

    def test_read_only(self):
        self.assertEqual(self.client_for(self.manager).post('/api/invoices/', {}).status_code, 405)

    def test_manual_reconcile_manager_only(self):
        orphan = Payment.objects.create(resident=self.r2, amount=Decimal("300.00"),
                                        payment_date=timezone.now(), mpesa_receipt_number="ORPH",
                                        phone_number="2")
        self.assertEqual(self.client_for(self.u1).post('/api/payments/reconcile/').status_code, 403)
        r = self.client_for(self.manager).post('/api/payments/reconcile/')
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.data['reconciled'], 1)
        orphan.refresh_from_db()
        self.assertTrue(orphan.is_reconciled)


class MatchAndGenerateApiTests(TestCase):
    def setUp(self):
        self.unit = make_unit(charge="1000.00")
        self.res = make_resident(self.unit)
        self.manager = User.objects.create_user("m@x.com", "m", "pw12345!!", role=User.Role.ESTATE_MANAGER)
        self.resident_user = User.objects.create_user("r@x.com", "r", "pw12345!!")
        self.c = APIClient()
        self.c.force_authenticate(self.manager)

    # --- match ---
    def test_match_by_resident_reconciles(self):
        inv = BillingService.generate_monthly_invoice(self.res, date(2026, 3, 1))
        p = pay("NOPE", "M1", "400.00")
        self.assertIsNone(p.resident)
        r = self.c.post(f'/api/payments/{p.pk}/match/', {'resident': str(self.res.pk)}, format='json')
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.data['is_reconciled'])
        self.assertEqual(r.data['resident'], self.res.pk)
        self.assertEqual(len(r.data['allocations']), 1)
        inv.refresh_from_db()
        self.assertEqual(inv.amount_paid, Decimal("400.00"))

    def test_match_by_house_unit(self):
        BillingService.generate_monthly_invoice(self.res, date(2026, 3, 1))
        p = pay("NOPE", "M2", "100.00")
        r = self.c.post(f'/api/payments/{p.pk}/match/', {'house_unit': str(self.unit.pk)}, format='json')
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.data['resident'], self.res.pk)

    def test_match_unit_without_active_resident(self):
        empty = make_unit(ref="EMPTY", number="Z9")
        p = pay("NOPE", "M3", "100.00")
        r = self.c.post(f'/api/payments/{p.pk}/match/', {'house_unit': str(empty.pk)}, format='json')
        self.assertEqual(r.status_code, 400)

    def test_match_validation(self):
        p = pay("NOPE", "M4", "100.00")
        url = f'/api/payments/{p.pk}/match/'
        self.assertEqual(self.c.post(url, {}, format='json').status_code, 400)
        both = {'resident': str(self.res.pk), 'house_unit': str(self.unit.pk)}
        self.assertEqual(self.c.post(url, both, format='json').status_code, 400)
        self.assertEqual(self.c.post(url, {'resident': 'not-a-uuid'}, format='json').status_code, 404)
        import uuid
        self.assertEqual(self.c.post(url, {'resident': str(uuid.uuid4())}, format='json').status_code, 404)

    def test_match_already_matched_rejected(self):
        p = pay("REF1", "M5", "100.00")
        r = self.c.post(f'/api/payments/{p.pk}/match/', {'resident': str(self.res.pk)}, format='json')
        self.assertEqual(r.status_code, 400)

    def test_match_manager_only(self):
        p = pay("NOPE", "M6", "100.00")
        c = APIClient()
        c.force_authenticate(self.resident_user)
        r = c.post(f'/api/payments/{p.pk}/match/', {'resident': str(self.res.pk)}, format='json')
        self.assertEqual(r.status_code, 403)

    # --- generate ---
    def test_generate_creates_skips_and_is_repeatable(self):
        make_resident(None, phone="254700000002", name="Unassigned")
        inactive = make_resident(make_unit(ref="R9", number="B1"), phone="254700000003", name="Gone")
        ResidentProfile.objects.filter(pk=inactive.pk).update(is_active=False)
        r = self.c.post('/api/invoices/generate/', {'billing_month': '2026-12-15'}, format='json')
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.data['billing_month'], '2026-12-01')
        self.assertEqual((r.data['created'], r.data['skipped']), (1, 0))
        self.assertEqual(Invoice.objects.get().billing_month, date(2026, 12, 1))
        again = self.c.post('/api/invoices/generate/', {'billing_month': '2026-12'}, format='json')
        self.assertEqual((again.data['created'], again.data['skipped']), (0, 1))

    def test_generate_carries_balance_and_marks_overdue(self):
        BillingService.generate_monthly_invoice(self.res, date(2020, 1, 1))
        r = self.c.post('/api/invoices/generate/', {'billing_month': '2020-02-01'}, format='json')
        self.assertEqual(r.data['created'], 1)
        self.assertEqual(Invoice.objects.get(billing_month=date(2020, 2, 1)).previous_balance,
                         Decimal("1000.00"))
        self.assertEqual(r.data['marked_overdue'], 2)

    def test_generate_bad_month(self):
        for body in ({}, {'billing_month': 'garbage'}):
            self.assertEqual(self.c.post('/api/invoices/generate/', body, format='json').status_code, 400)

    def test_generate_manager_only(self):
        c = APIClient()
        c.force_authenticate(self.resident_user)
        self.assertEqual(c.post('/api/invoices/generate/', {'billing_month': '2026-12-01'},
                                format='json').status_code, 403)
