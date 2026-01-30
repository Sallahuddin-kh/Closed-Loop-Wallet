"""
Django management command to create two TigerBeetle pool accounts:
1. Onramp account with flags=8, code=718 (no opening balance)
2. Offramp account with flags=8, code=718 (no opening balance)

Account IDs are taken from settings (TB_POOL_ID_ONRAMP, TB_POOL_ID_OFFRAMP).

Usage: python manage.py create_tb_pool_accounts
"""
from django.core.management.base import BaseCommand
from django.conf import settings
from api.tigerbeetle_service import tigerbeetle_service

POOL_CODE = 718
POOL_FLAGS = 8


class Command(BaseCommand):
    help = (
        'Create two TB pool accounts (onramp and offramp, both with no opening balance). '
        'Both use code=718, flags=8. Account IDs from settings.'
    )

    def add_arguments(self, parser):
        parser.add_argument(
            '--dry-run',
            action='store_true',
            help='Print payloads only, do not call TigerBeetle',
        )

    def handle(self, *args, **options):
        dry_run = options.get('dry_run', False)
        onramp_id = settings.TB_POOL_ID_ONRAMP
        offramp_id = settings.TB_POOL_ID_OFFRAMP

        if not onramp_id or not offramp_id:
            self.stdout.write(
                self.style.ERROR('TB_POOL_ID_ONRAMP and TB_POOL_ID_OFFRAMP must be set in settings.')
            )
            return

        onramp_account = {
            "id": onramp_id,
            "code": POOL_CODE,
            "flags": POOL_FLAGS,
            "credits_pending": "0",
            "credits_posted": "0",
            "debits_pending": "0",
            "debits_posted": "0",
            "ledger": 1,
            "reserved": 0,
            "timestamp": "0",
            "user_data_128": "0",
            "user_data_32": 0,
            "user_data_64": "0",
        }

        offramp_account = {
            "id": offramp_id,
            "code": POOL_CODE,
            "flags": POOL_FLAGS,
            "credits_pending": "0",
            "credits_posted": "0",
            "debits_pending": "0",
            "debits_posted": "0",
            "ledger": 1,
            "reserved": 0,
            "timestamp": "0",
            "user_data_128": "0",
            "user_data_32": 0,
            "user_data_64": "0",
        }

        if dry_run:
            self.stdout.write(self.style.WARNING('Dry run: would create the following accounts.\n'))
            self.stdout.write('Onramp (ONRAMP credentials):')
            self.stdout.write(str(onramp_account))
            self.stdout.write('\nOfframp (OFFRAMP credentials):')
            self.stdout.write(str(offramp_account))
            return

        self.stdout.write(f'Creating onramp account id={onramp_id} (code={POOL_CODE}, flags={POOL_FLAGS})...')
        try:
            resp_onramp = tigerbeetle_service.create_accounts(
                [onramp_account],
                account_type='ONRAMP',
            )
            if isinstance(resp_onramp, dict) and resp_onramp.get('status', '').lower() in ('error', 'partial_error'):
                self.stdout.write(self.style.ERROR(f'   Onramp create failed: {resp_onramp}'))
            else:
                self.stdout.write(self.style.SUCCESS(f'   Onramp account {onramp_id} created. Response: {resp_onramp}'))
        except Exception as e:
            self.stdout.write(self.style.ERROR(f'   Onramp create error: {e}'))
            return

        self.stdout.write(f'Creating offramp account id={offramp_id} (code={POOL_CODE}, flags={POOL_FLAGS})...')
        try:
            resp_offramp = tigerbeetle_service.create_accounts(
                [offramp_account],
                account_type='OFFRAMP',
            )
            if isinstance(resp_offramp, dict) and resp_offramp.get('status', '').lower() in ('error', 'partial_error'):
                self.stdout.write(self.style.ERROR(f'   Offramp create failed: {resp_offramp}'))
            else:
                self.stdout.write(self.style.SUCCESS(f'   Offramp account {offramp_id} created. Response: {resp_offramp}'))
        except Exception as e:
            self.stdout.write(self.style.ERROR(f'   Offramp create error: {e}'))
            return

        self.stdout.write(self.style.SUCCESS('\nDone. Both pool accounts created.'))
