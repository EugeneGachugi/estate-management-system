import re
from datetime import date, datetime
from zoneinfo import ZoneInfo

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from payments.services import BillingService


class Command(BaseCommand):
    help = "Bill every active resident with a unit for a month, then flag overdue invoices."

    def add_arguments(self, parser):
        parser.add_argument('--month', help="YYYY-MM (default: the current month in Nairobi)")
        parser.add_argument('--dry-run', action='store_true', help="Report only; save nothing.")

    def handle(self, *args, **options):
        month = self._parse_month(options['month'])
        dry_run = options['dry_run']
        # A dry run does the real work and rolls it back, so its numbers are exact.
        with transaction.atomic():
            created, skipped, overdue = BillingService.generate_invoices_for_month(month)
            for invoice in created:
                self.stdout.write(f"  {invoice.resident.full_name} "
                                  f"({invoice.house_unit.house_number}): KES {invoice.total_bill}")
            if dry_run:
                transaction.set_rollback(True)

        prefix = "[dry run] Would create" if dry_run else "Created"
        self.stdout.write(self.style.SUCCESS(
            f"{prefix} {len(created)} invoice(s) for {month:%Y-%m}; "
            f"{skipped} already billed; {overdue} marked overdue."))

    @staticmethod
    def _parse_month(value):
        if value is None:
            return datetime.now(ZoneInfo('Africa/Nairobi')).date().replace(day=1)
        match = re.fullmatch(r'(\d{4})-(\d{2})', value)
        try:
            return date(int(match[1]), int(match[2]), 1)
        except (TypeError, ValueError):
            raise CommandError(f"Invalid --month {value!r}; expected YYYY-MM.")
