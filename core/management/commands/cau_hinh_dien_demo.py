"""One-time explicit room configuration conversion; never writes invoices."""
import hashlib
import json
from datetime import datetime
from decimal import Decimal
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction

from core.models import Phong
from core.dich_vu.hoa_don import DON_GIA_DIEN_MO_PHONG

DEMO = "mo_phong_demo"
UNKNOWN = "chua_phan_loai"
FIELDS = ("pk", "co_so_id", "so_phong", "che_do_dien", "tien_dien_moi_so", "phi_dien_co_dinh", "ngay_cap_nhat")


def validate_rows(rows, expected_total, expected_change):
    if len(rows) != expected_total:
        raise CommandError(f"Room count changed: expected {expected_total}, got {len(rows)}.")
    if len({row['pk'] for row in rows}) != len(rows):
        raise CommandError("Duplicate room IDs.")
    if any(row['che_do_dien'] not in (DEMO, UNKNOWN) for row in rows):
        raise CommandError("Unexpected electricity mode: no room was changed.")
    if any(row['tien_dien_moi_so'] != Decimal('4') for row in rows):
        raise CommandError("Unexpected raw electricity tariff: review before conversion.")
    if DON_GIA_DIEN_MO_PHONG != Decimal('4'):
        raise CommandError("Demo billing tariff is not 4 VND/kWh.")
    ids = [row['pk'] for row in rows if row['che_do_dien'] == UNKNOWN]
    if len(ids) not in (0, expected_change):
        raise CommandError(f"Unclassified count changed: expected {expected_change}, got {len(ids)}.")
    return ids


def verify_table():
    if connection.vendor != 'mysql':
        raise CommandError('Only the confirmed MySQL/MariaDB project is supported.')
    table = Phong._meta.db_table
    with connection.cursor() as cursor:
        cursor.execute('SELECT ENGINE FROM information_schema.TABLES WHERE TABLE_SCHEMA=DATABASE() AND TABLE_NAME=%s', [table])
        result = cursor.fetchone()
        if not result or str(result[0]).lower() != 'innodb':
            raise CommandError('Room table is not confirmed transactional InnoDB.')
        cursor.execute('SELECT TRIGGER_NAME FROM information_schema.TRIGGERS WHERE EVENT_OBJECT_SCHEMA=DATABASE() AND EVENT_OBJECT_TABLE=%s', [table])
        if cursor.fetchall():
            raise CommandError('Room table has triggers; inspect before conversion.')


def backup_rows(rows, ids):
    folder = Path(settings.BASE_DIR) / 'backups' / ('demo_room_modes_' + datetime.now().strftime('%Y%m%d_%H%M%S_%f'))
    folder.mkdir(parents=True, exist_ok=False)
    data = {'table': Phong._meta.db_table, 'before': rows, 'target_ids': ids, 'new_mode': DEMO,
            'note': 'Before-image only. Do not restore after new invoices without reviewing intervening activity.'}
    raw = json.dumps(data, ensure_ascii=False, indent=2, default=str).encode('utf-8')
    path = folder / 'room_modes_before.json'
    with path.open('xb') as stream:
        stream.write(raw)
        stream.flush()
        import os
        os.fsync(stream.fileno())
    if path.read_bytes() != raw:
        raise CommandError('Room configuration backup verification failed.')
    (folder / 'SHA256.txt').write_text(hashlib.sha256(raw).hexdigest() + '  room_modes_before.json\n', encoding='ascii')
    return path


class Command(BaseCommand):
    help = 'Preview or explicitly convert confirmed demo rooms. No invoice or payment writes.'

    def add_arguments(self, parser):
        parser.add_argument('--apply', action='store_true')
        parser.add_argument('--expected-total', type=int, default=86)
        parser.add_argument('--expected-change', type=int, default=83)

    def handle(self, *args, **options):
        apply = options['apply']
        total, change = options['expected_total'], options['expected_change']
        if not 0 <= change <= total or total <= 0:
            raise CommandError('Invalid expected counts.')
        if not transaction.get_autocommit():
            raise CommandError('Run from a standalone management command.')
        verify_table()
        if apply:
            with transaction.atomic():
                rows = list(Phong.objects.select_for_update().order_by('pk').values(*FIELDS))
                ids = validate_rows(rows, total, change)
                self.stdout.write(f'ROOMS total={len(rows)} demo={len(rows)-len(ids)} to_convert={len(ids)}')
                if ids:
                    backup = backup_rows(rows, ids)
                    self.stdout.write(f'[CONFIG BACKUP PASS] {backup}')
                    affected = Phong.objects.filter(pk__in=ids, che_do_dien=UNKNOWN).update(che_do_dien=DEMO)
                    if affected != len(ids):
                        raise CommandError('Unexpected update count; rolling back.')
                    after = list(Phong.objects.order_by('pk').values(*FIELDS))
                    expected = [{**row, 'che_do_dien': DEMO} if row['pk'] in ids else row for row in rows]
                    if after != expected:
                        raise CommandError('Post-update verification failed; rolling back.')
                else:
                    self.stdout.write('Already all demo; no update required.')
            self.stdout.write(self.style.SUCCESS(f'ROOM MODE COMMIT PASS | converted={len(ids)} | demo={total}'))
        else:
            try:
                with connection.cursor() as cursor:
                    cursor.execute('START TRANSACTION READ ONLY')
                rows = list(Phong.objects.order_by('pk').values(*FIELDS))
                ids = validate_rows(rows, total, change)
                self.stdout.write(f'READ ONLY | total={len(rows)} demo={len(rows)-len(ids)} to_convert={len(ids)}')
                for row in rows:
                    if row['pk'] in ids:
                        self.stdout.write(f"room_id={row['pk']} | facility_id={row['co_so_id']} | {row['so_phong']} | {UNKNOWN} -> {DEMO}")
            finally:
                connection.rollback()
        self.stdout.write('Only room electricity mode is eligible for changes. No invoice/payment/deposit writes.')
