import csv
from collections import OrderedDict
from decimal import Decimal, InvalidOperation

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from estates.models import Block, Estate, HouseUnit, Zone
from residents.models import ResidentProfile

MODELS = ("Zone", "Estate", "Block", "HouseUnit", "ResidentProfile")
REQUIRED = ["zone", "estate", "block", "house_number", "service_charge", "mpesa_account_reference"]


class DryRunRollback(Exception):
    pass


class Command(BaseCommand):
    help = "Idempotently import zones, estates, blocks, units and residents from a CSV file."

    def add_arguments(self, parser):
        parser.add_argument("csv_path", help="Path to the CSV file")
        parser.add_argument("--dry-run", action="store_true", help="Run everything, then roll back")

    def handle(self, *args, **opts):
        counts = OrderedDict((m, {"created": 0, "existing": 0}) for m in MODELS)

        seen = set()

        def track(model, created, key):
            # Count each distinct object once, not once per CSV row that references it.
            if (model, key) in seen:
                return
            seen.add((model, key))
            counts[model]["created" if created else "existing"] += 1

        try:
            with open(opts["csv_path"], newline="", encoding="utf-8-sig") as fh:
                rows = list(csv.DictReader(fh))
                fields = rows and rows[0].keys() or []
        except OSError as exc:
            raise CommandError(f"Cannot read {opts['csv_path']}: {exc}")
        missing = [c for c in REQUIRED if rows and c not in fields]
        if missing:
            raise CommandError(f"Missing CSV columns: {', '.join(missing)}")

        try:
            with transaction.atomic():
                for line, row in enumerate(rows, start=2):
                    row = {k: (v or "").strip() for k, v in row.items()}
                    try:
                        charge = Decimal(row["service_charge"])
                    except InvalidOperation:
                        raise CommandError(f"Line {line}: invalid service_charge {row['service_charge']!r}")

                    zone, c = Zone.objects.get_or_create(name=row["zone"])
                    track("Zone", c, zone.pk)
                    estate, c = Estate.objects.get_or_create(zone=zone, name=row["estate"])
                    track("Estate", c, estate.pk)
                    block, c = Block.objects.get_or_create(estate=estate, name=row["block"])
                    track("Block", c, block.pk)

                    has_resident = bool(row.get("resident_name") and row.get("phone_number"))
                    unit, c = HouseUnit.objects.get_or_create(
                        estate=estate,
                        block=block,
                        house_number=row["house_number"],
                        defaults={
                            "mpesa_account_reference": row["mpesa_account_reference"],
                            "service_charge": charge,
                            "status": HouseUnit.Status.OCCUPIED if has_resident else HouseUnit.Status.VACANT,
                        },
                    )
                    track("HouseUnit", c, unit.pk)

                    if not has_resident:
                        continue  # vacant unit: no resident record
                    resident, c = ResidentProfile.objects.get_or_create(
                        phone_number=row["phone_number"],
                        defaults={
                            "full_name": row["resident_name"],
                            "email": row.get("email") or None,
                            "current_unit": unit,
                        },
                    )
                    track("ResidentProfile", c, resident.pk)
                    if unit.status != HouseUnit.Status.OCCUPIED and resident.current_unit_id == unit.id:
                        unit.status = HouseUnit.Status.OCCUPIED
                        unit.save(update_fields=["status"])

                if opts["dry_run"]:
                    raise DryRunRollback()
        except DryRunRollback:
            self.stdout.write(self.style.WARNING("DRY RUN: all changes rolled back."))

        self.stdout.write(f"{'Model':<16}{'Created':>8}{'Existing':>10}")
        for model, n in counts.items():
            self.stdout.write(f"{model:<16}{n['created']:>8}{n['existing']:>10}")
