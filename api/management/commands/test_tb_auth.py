"""
Django management command to test TigerBeetle authentication
Usage: python manage.py test_tb_auth
"""
from django.core.management.base import BaseCommand
from django.conf import settings
from api.tigerbeetle_service import tigerbeetle_service
from api.models import TigerBeetleToken
from django.utils import timezone


class Command(BaseCommand):
    help = 'Test TigerBeetle authentication and token caching'

    def add_arguments(self, parser):
        parser.add_argument(
            '--verbose',
            action='store_true',
            help='Show detailed output',
        )
        parser.add_argument(
            '--clear-cache',
            action='store_true',
            help='Clear cached token before testing',
        )
        parser.add_argument(
            '--account-type',
            type=str,
            choices=['ONRAMP', 'OFFRAMP', 'BOTH'],
            default='BOTH',
            help='Test specific account type (ONRAMP, OFFRAMP, or BOTH)',
        )

    def _test_account_type(self, account_type: str, verbose: bool = False):
        """Test authentication for a specific account type"""
        self.stdout.write(self.style.SUCCESS(f'\n--- Testing {account_type} Account ---\n'))
        
        # Check credentials for this account type
        if account_type == 'ONRAMP':
            username = settings.ONRAMP_TB_ADMIN_USERNAME
            password = settings.ONRAMP_TB_ADMIN_PASSWORD
            pool_id = settings.TB_POOL_ID_ONRAMP
        else:  # OFFRAMP
            username = settings.OFFRAMP_TB_ADMIN_USERNAME
            password = settings.OFFRAMP_TB_ADMIN_PASSWORD
            pool_id = settings.TB_POOL_ID_OFFRAMP
        
        if not username:
            self.stdout.write(self.style.ERROR(f'   ❌ {account_type}_TB_ADMIN_USERNAME is not set'))
            return False
        if not password:
            self.stdout.write(self.style.ERROR(f'   ❌ {account_type}_TB_ADMIN_PASSWORD is not set'))
            return False
        
        self.stdout.write(self.style.SUCCESS(f'   ✓ Username: {username}'))
        self.stdout.write(self.style.SUCCESS(f'   ✓ Password: {"*" * len(password)}'))
        self.stdout.write(self.style.SUCCESS(f'   ✓ Pool ID: {pool_id}\n'))
        
        # Check cached token
        self.stdout.write(f'2. Checking for cached {account_type} token...')
        cached_token = TigerBeetleToken.get_valid_token(account_type)
        if cached_token:
            self.stdout.write(self.style.SUCCESS(f'   ✓ Found cached token'))
            if verbose:
                self.stdout.write(f'      - Token Type: {cached_token.token_type}')
                self.stdout.write(f'      - Created At: {cached_token.created_at}')
                self.stdout.write(f'      - Expires At: {cached_token.expires_at}')
                self.stdout.write(f'      - Is Expired: {cached_token.is_expired()}')
                self.stdout.write(f'      - Expires In: {cached_token.expires_in} seconds')
            self.stdout.write('')
        else:
            self.stdout.write(self.style.WARNING('   ⚠ No valid cached token found\n'))
        
        # Test authentication
        self.stdout.write(f'3. Testing {account_type} authentication...')
        try:
            token = tigerbeetle_service._get_access_token(account_type)
            if token:
                self.stdout.write(self.style.SUCCESS('   ✓ Authentication successful!'))
                if verbose:
                    cached_token = TigerBeetleToken.get_valid_token(account_type)
                    if cached_token:
                        self.stdout.write(f'      - Token (first 20 chars): {token[:20]}...')
                        self.stdout.write(f'      - Token Type: {cached_token.token_type}')
                        self.stdout.write(f'      - Expires In: {cached_token.expires_in} seconds')
                        if cached_token.expires_at:
                            remaining = (cached_token.expires_at - timezone.now()).total_seconds()
                            self.stdout.write(f'      - Time Remaining: {int(remaining)} seconds')
                self.stdout.write('')
            else:
                self.stdout.write(self.style.ERROR('   ❌ Authentication failed: No token returned'))
                return False
        except Exception as e:
            self.stdout.write(self.style.ERROR(f'   ❌ Authentication failed: {str(e)}'))
            if verbose:
                import traceback
                self.stdout.write(traceback.format_exc())
            return False
        
        # Test token caching
        self.stdout.write(f'4. Testing {account_type} token caching...')
        cached_token = TigerBeetleToken.get_valid_token(account_type)
        if cached_token:
            self.stdout.write(self.style.SUCCESS('   ✓ Token is cached in database'))
            if verbose:
                self.stdout.write(f'      - Token ID: {cached_token.id}')
                self.stdout.write(f'      - Token stored at: {cached_token.created_at}')
        else:
            self.stdout.write(self.style.ERROR('   ❌ Token not found in cache'))
            return False
        self.stdout.write('')
        
        # Test using cached token for authenticated request
        self.stdout.write(f'5. Testing authenticated request with {account_type} token...')
        try:
            headers = tigerbeetle_service._get_headers(include_auth=True, account_type=account_type)
            if 'Authorization' in headers:
                self.stdout.write(self.style.SUCCESS('   ✓ Successfully generated Authorization header'))
                if verbose:
                    token_part = headers['Authorization'].split(' ')[1][:20] if ' ' in headers['Authorization'] else 'N/A'
                    self.stdout.write(f'      - Authorization: {headers["Authorization"].split()[0]} {token_part}...')
                self.stdout.write('')
            else:
                self.stdout.write(self.style.ERROR('   ❌ Failed to generate Authorization header'))
                return False
        except Exception as e:
            self.stdout.write(self.style.ERROR(f'   ❌ Error generating headers: {str(e)}'))
            if verbose:
                import traceback
                self.stdout.write(traceback.format_exc())
            return False
        
        return True
    
    def handle(self, *args, **options):
        verbose = options.get('verbose', False)
        clear_cache = options.get('clear_cache', False)
        account_type = options.get('account_type', 'BOTH')
        
        self.stdout.write(self.style.SUCCESS('\n=== TigerBeetle Authentication Test ===\n'))
        
        # Check configuration
        self.stdout.write('1. Checking configuration...')
        if not settings.TB_BASE_URL:
            self.stdout.write(self.style.ERROR('   ❌ TB_BASE_URL is not set'))
            return
        
        self.stdout.write(self.style.SUCCESS(f'   ✓ Base URL: {settings.TB_BASE_URL}\n'))
        
        # Clear cache if requested
        if clear_cache:
            self.stdout.write('2. Clearing cached tokens...')
            count = TigerBeetleToken.objects.all().delete()[0]
            self.stdout.write(self.style.SUCCESS(f'   ✓ Deleted {count} cached token(s)\n'))
        
        # Test account types
        account_types_to_test = []
        if account_type == 'BOTH':
            account_types_to_test = ['ONRAMP', 'OFFRAMP']
        else:
            account_types_to_test = [account_type]
        
        results = {}
        for acc_type in account_types_to_test:
            results[acc_type] = self._test_account_type(acc_type, verbose)
        
        self.stdout.write('')
        self.stdout.write(self.style.SUCCESS('=== Test Complete ===\n'))
        
        # Summary
        self.stdout.write('Summary:')
        self.stdout.write(self.style.SUCCESS('  ✓ Configuration: OK'))
        for acc_type, success in results.items():
            status = 'OK' if success else 'FAILED'
            style = self.style.SUCCESS if success else self.style.ERROR
            self.stdout.write(style(f'  {"✓" if success else "✗"} {acc_type} Authentication: {status}'))
        self.stdout.write('')
