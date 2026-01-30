"""
TigerBeetle Service Wrapper
Handles all interactions with the TigerBeetle API
"""
import requests
from django.conf import settings
from django.utils import timezone
from typing import Any, Dict, List, Optional
from .models import TigerBeetleToken


class TigerBeetleService:
    """
    Service wrapper for TigerBeetle API operations
    Supports both ONRAMP and OFFRAMP accounts
    """

    def __init__(self):
        base_url = settings.TB_BASE_URL.rstrip('/')
        if base_url.endswith('/api'):
            base_url = base_url[:-4]
        self.base_url = base_url.rstrip('/')
        self.onramp_username = settings.ONRAMP_TB_ADMIN_USERNAME
        self.onramp_password = settings.ONRAMP_TB_ADMIN_PASSWORD
        self.offramp_username = settings.OFFRAMP_TB_ADMIN_USERNAME
        self.offramp_password = settings.OFFRAMP_TB_ADMIN_PASSWORD
        self.pool_id_onramp = settings.TB_POOL_ID_ONRAMP
        self.pool_id_offramp = settings.TB_POOL_ID_OFFRAMP
        self.timeout = 30
    
    def _get_credentials(self, account_type: str) -> tuple:
        """
        Get credentials for a specific account type
        
        Args:
            account_type: 'ONRAMP' or 'OFFRAMP'
            
        Returns:
            Tuple of (username, password)
            
        Raises:
            ValueError: If account_type is invalid
        """
        account_type = account_type.upper()
        if account_type == 'ONRAMP':
            return (self.onramp_username, self.onramp_password)
        elif account_type == 'OFFRAMP':
            return (self.offramp_username, self.offramp_password)
        else:
            raise ValueError(f"Invalid account_type: {account_type}. Must be 'ONRAMP' or 'OFFRAMP'")
    
    def _get_account_type_from_pool_id(self, pool_id: str) -> str:
        """
        Get account type from pool ID
        
        Args:
            pool_id: Pool ID string
            
        Returns:
            'ONRAMP' or 'OFFRAMP'
            
        Raises:
            ValueError: If pool_id is invalid
        """
        if pool_id == self.pool_id_onramp:
            return 'ONRAMP'
        elif pool_id == self.pool_id_offramp:
            return 'OFFRAMP'
        else:
            raise ValueError(f"Invalid pool_id: {pool_id}. Must be '{self.pool_id_onramp}' or '{self.pool_id_offramp}'")
    
    def _get_pool_id_from_account_type(self, account_type: str) -> str:
        """
        Get pool ID from account type
        
        Args:
            account_type: 'ONRAMP' or 'OFFRAMP'
            
        Returns:
            Pool ID string
        """
        account_type = account_type.upper()
        if account_type == 'ONRAMP':
            return self.pool_id_onramp
        elif account_type == 'OFFRAMP':
            return self.pool_id_offramp
        else:
            raise ValueError(f"Invalid account_type: {account_type}. Must be 'ONRAMP' or 'OFFRAMP'")
    
    def _get_access_token(self, account_type: str) -> str:
        """
        Get a valid access token from cache or authenticate to get a new one
        
        Args:
            account_type: 'ONRAMP' or 'OFFRAMP'
            
        Returns:
            Valid access token string
            
        Raises:
            Exception: If authentication fails
        """
        account_type = account_type.upper()
        
        # Try to get cached token
        cached_token = TigerBeetleToken.get_valid_token(account_type)
        if cached_token:
            return cached_token.access_token
        
        # No valid token, authenticate to get a new one
        return self._authenticate_and_cache_token(account_type)
    
    def _authenticate_and_cache_token(self, account_type: str) -> str:
        """
        Authenticate with TigerBeetle using account-specific credentials and cache the token
        
        Args:
            account_type: 'ONRAMP' or 'OFFRAMP'
            
        Returns:
            Access token string
            
        Raises:
            Exception: If authentication fails
        """
        account_type = account_type.upper()
        username, password = self._get_credentials(account_type)
        
        url = f"{self.base_url}/v1/auth/token"
        headers = {
            'accept': 'application/json',
            'Content-Type': 'application/x-www-form-urlencoded',
        }
        
        # Use form-urlencoded data as per TB API requirements
        data = {
            'grant_type': 'password',
            'username': username,
            'password': password,
            'scope': '',
            'client_id': '',
            'client_secret': '',
        }
        
        try:
            response = requests.post(
                url,
                data=data,  # Use data instead of json for form-urlencoded
                headers=headers,
                timeout=self.timeout
            )
            response.raise_for_status()
            token_data = response.json()
            
            # Cache the token in database for this account type
            TigerBeetleToken.create_or_update_token(account_type, token_data)
            
            return token_data.get('access_token')
            
        except requests.exceptions.RequestException as e:
            error_msg = f"Failed to authenticate with TigerBeetle ({account_type})"
            if hasattr(e, 'response') and e.response is not None:
                try:
                    error_data = e.response.json()
                    error_msg = error_data.get('detail', error_data.get('message', error_msg))
                except:
                    error_msg = e.response.text or error_msg
            raise Exception(f"{error_msg}: {str(e)}")
    
    def _get_headers(self, include_auth: bool = False, account_type: Optional[str] = None) -> Dict[str, str]:
        """
        Get headers for TB API requests
        
        Args:
            include_auth: Whether to include Bearer token authentication
            account_type: 'ONRAMP' or 'OFFRAMP' (required if include_auth is True)
            
        Returns:
            Headers dictionary
        """
        headers = {
            'accept': 'application/json',
            'Content-Type': 'application/json',
        }
        
        if include_auth:
            if not account_type:
                raise ValueError("account_type is required when include_auth is True")
            
            account_type = account_type.upper()
            # Get access token and add to headers
            token = self._get_access_token(account_type)
            
            # Get token type from cached token if available
            cached_token = TigerBeetleToken.get_valid_token(account_type)
            token_type = cached_token.token_type.capitalize() if cached_token else 'Bearer'
            
            headers['Authorization'] = f'{token_type} {token}'
        
        return headers
    
    def register_user(self, email: str, password: str) -> Dict[str, Any]:
        """
        Register a new USER ACCOUNT in TigerBeetle (not a wallet account)
        
        This endpoint does not require authorization for the registration itself.
        However, if authentication is needed in the future, use ONRAMP account credentials.
        
        Note: This creates a user account, not a wallet account. Wallet accounts should
        be created using create_wallet_account() with ONRAMP account credentials.
        
        Args:
            email: User email
            password: User password
            
        Returns:
            Response data from TB API
            
        Raises:
            requests.exceptions.RequestException: If the request fails
        """
        url = f"{self.base_url}/v1/auth/register"
        headers = self._get_headers(include_auth=False)
        
        payload = {
            'email': email,
            'password': password,
        }
        
        try:
            response = requests.post(
                url,
                json=payload,
                headers=headers,
                timeout=self.timeout
            )
            response.raise_for_status()
            return response.json()
        except requests.exceptions.RequestException as e:
            error_msg = "Failed to register user in TigerBeetle"
            if hasattr(e, 'response') and e.response is not None:
                try:
                    error_data = e.response.json()
                    error_msg = error_data.get('detail', error_data.get('message', error_msg))
                except:
                    error_msg = e.response.text or error_msg
            raise Exception(f"{error_msg}: {str(e)}")
    
    def authenticate_user(self, email: str, password: str) -> Dict[str, Any]:
        """
        Authenticate a user with TigerBeetle and get access token
        Uses the /v1/auth/token endpoint with form-urlencoded data
        
        Args:
            email: User email (used as username)
            password: User password
            
        Returns:
            Response data containing access token
            
        Raises:
            requests.exceptions.RequestException: If the request fails
        """
        url = f"{self.base_url}/v1/auth/token"
        headers = {
            'accept': 'application/json',
            'Content-Type': 'application/x-www-form-urlencoded',
        }
        
        # Use form-urlencoded data as per TB API requirements
        data = {
            'grant_type': 'password',
            'username': email,
            'password': password,
            'scope': '',
            'client_id': '',
            'client_secret': '',
        }
        
        try:
            response = requests.post(
                url,
                data=data,  # Use data instead of json for form-urlencoded
                headers=headers,
                timeout=self.timeout
            )
            response.raise_for_status()
            return response.json()
        except requests.exceptions.RequestException as e:
            error_msg = "Failed to authenticate user with TigerBeetle"
            if hasattr(e, 'response') and e.response is not None:
                try:
                    error_data = e.response.json()
                    error_msg = error_data.get('detail', error_data.get('message', error_msg))
                except:
                    error_msg = e.response.text or error_msg
            raise Exception(f"{error_msg}: {str(e)}")
    
    def _make_authenticated_request(
        self,
        method: str,
        endpoint: str,
        account_type: str,
        data: Optional[Dict] = None,
        params: Optional[Dict] = None,
        retry_on_auth_error: bool = True
    ) -> Dict[str, Any]:
        """
        Make an authenticated request to TB API using cached access token for specific account type
        
        Args:
            method: HTTP method (GET, POST, PUT, DELETE)
            endpoint: API endpoint (e.g., '/v1/accounts')
            account_type: 'ONRAMP' or 'OFFRAMP'
            data: Request body data
            params: Query parameters
            retry_on_auth_error: Whether to retry with a fresh token on 401/403 errors
            
        Returns:
            Response data from TB API
            
        Raises:
            requests.exceptions.RequestException: If the request fails
        """
        account_type = account_type.upper()
        url = f"{self.base_url}{endpoint}"
        headers = self._get_headers(include_auth=True, account_type=account_type)
        
        try:
            response = requests.request(
                method,
                url,
                json=data,
                params=params,
                headers=headers,
                timeout=self.timeout
            )
            
            # If we get 401/403 and retry is enabled, try refreshing token and retry once
            if response.status_code in [401, 403] and retry_on_auth_error:
                # Clear cached token for this account type and get a new one
                TigerBeetleToken.objects.filter(account_type=account_type).delete()
                headers = self._get_headers(include_auth=True, account_type=account_type)
                print(params)
                # Retry the request
                response = requests.request(
                    method,
                    url,
                    json=data,
                    params=params,
                    headers=headers,
                    timeout=self.timeout
                )
            
            response.raise_for_status()
            return response.json()
            
        except requests.exceptions.RequestException as e:
            error_msg = f"Failed to {method} {endpoint} in TigerBeetle ({account_type})"
            if hasattr(e, 'response') and e.response is not None:
                try:
                    error_data = e.response.json()
                    error_msg = error_data.get('detail', error_data.get('message', error_msg))
                except:
                    error_msg = e.response.text or error_msg
            raise Exception(f"{error_msg}: {str(e)}")
    
    def get_accounts(
        self,
        account_type: Optional[str] = None,
        pool_id: Optional[str] = None,
        user_id: Optional[str] = None
    ) -> Dict[str, Any]:
        """
        Get accounts from TigerBeetle
        
        Args:
            account_type: 'ONRAMP' or 'OFFRAMP' (required if pool_id not provided)
            pool_id: Optional pool ID (from settings) to determine account type
            user_id: Optional user ID to filter accounts
            
        Returns:
            Accounts data from TB API
        """
        # Determine account type from pool_id if provided
        if pool_id and not account_type:
            account_type = self._get_account_type_from_pool_id(pool_id)
        elif not account_type:
            raise ValueError("Either account_type or pool_id must be provided")
        
        params = {}
        if user_id:
            params['user_id'] = user_id
        
        return self._make_authenticated_request('GET', '/v1/accounts', account_type, params=params)
    
    def create_account(
        self,
        account_data: Dict[str, Any],
        account_type: Optional[str] = None,
        pool_id: Optional[str] = None
    ) -> Dict[str, Any]:
        """
        Create an account in TigerBeetle
        
        Args:
            account_data: Account data dictionary
            account_type: 'ONRAMP' or 'OFFRAMP' (required if pool_id not provided)
            pool_id: Optional pool ID (from settings) to determine account type
            
        Returns:
            Created account data from TB API
        """
        # Determine account type from pool_id if provided
        if pool_id and not account_type:
            account_type = self._get_account_type_from_pool_id(pool_id)
        elif not account_type:
            raise ValueError("Either account_type or pool_id must be provided")
        
        return self._make_authenticated_request('POST', '/v1/accounts', account_type, data=account_data)
    
    def get_transfers(
        self,
        filters: Optional[Dict] = None,
        account_type: Optional[str] = None,
        pool_id: Optional[str] = None
    ) -> Dict[str, Any]:
        """
        Get transfers from TigerBeetle
        
        Args:
            filters: Optional filters for transfers
            account_type: 'ONRAMP' or 'OFFRAMP' (required if pool_id not provided)
            pool_id: Optional pool ID (from settings) to determine account type
            
        Returns:
            Transfers data from TB API
        """
        # Determine account type from pool_id if provided
        if pool_id and not account_type:
            account_type = self._get_account_type_from_pool_id(pool_id)
        elif not account_type:
            raise ValueError("Either account_type or pool_id must be provided")
        
        return self._make_authenticated_request('GET', '/v1/transfers', account_type, params=filters)

    def create_transfers(
        self,
        transfers: Any,
        account_type: Optional[str] = None,
        pool_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Create transfers in TigerBeetle (batch)

        Args:
            transfers: List of transfer dicts matching TB API schema
            account_type: 'ONRAMP' or 'OFFRAMP' (required if pool_id not provided)
            pool_id: Optional pool ID (from settings) to determine account type

        Returns:
            Response data from TB API
        """
        # Determine account type from pool_id if provided
        if pool_id and not account_type:
            account_type = self._get_account_type_from_pool_id(pool_id)
        elif not account_type:
            raise ValueError("Either account_type or pool_id must be provided")

        return self._make_authenticated_request('POST', '/v1/transfers', account_type, data=transfers)
    
    def get_account_balance(
        self,
        account_id: str,
        account_type: Optional[str] = None,
        pool_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Get balance for a single TigerBeetle account using /v1/accounts/balances.

        Args:
            account_id: TigerBeetle account id as string
            account_type: 'ONRAMP' or 'OFFRAMP' (required if pool_id not provided)
            pool_id: Optional pool ID (from settings) to determine account type

        Returns:
            Balance data from TB API
        """
        # Determine account type from pool_id if provided
        if pool_id and not account_type:
            account_type = self._get_account_type_from_pool_id(pool_id)
        elif not account_type:
            raise ValueError("Either account_type or pool_id must be provided")

        payload = {
            "account_id": str(account_id),
        }

        return self._make_authenticated_request(
            'POST',
            '/v1/accounts/balances',
            account_type,
            data=payload,
        )

    def get_account_transfers(
        self,
        account_id: str,
        limit: int,
        account_type: Optional[str] = None,
        pool_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Get transfer history for a single TigerBeetle account using /v1/accounts/transfers.

        Args:
            account_id: TigerBeetle account id as string
            limit: Maximum number of transfers to return
            account_type: 'ONRAMP' or 'OFFRAMP' (required if pool_id not provided)
            pool_id: Optional pool ID (from settings) to determine account type

        Returns:
            Transfer history data from TB API
        """
        # Determine account type from pool_id if provided
        if pool_id and not account_type:
            account_type = self._get_account_type_from_pool_id(pool_id)
        elif not account_type:
            raise ValueError("Either account_type or pool_id must be provided")

        payload = {
            "account_id": str(account_id),
            "limit": int(limit),
        }

        return self._make_authenticated_request(
            'POST',
            '/v1/accounts/transfers',
            account_type,
            data=payload,
        )
    
    def create_wallet_account(
        self,
        account_id: str,
        wallet_id_u128: str,
        tenant_id: str,
        account_params: Dict[str, Any],
        account_type: Optional[str] = None,
        pool_id: Optional[str] = None
    ) -> Dict[str, Any]:
        """
        Create a WALLET ACCOUNT in TigerBeetle (not a user account)
        
        This method creates a wallet account using the specified account_type credentials
        (ONRAMP or OFFRAMP). For wallet creation, use ONRAMP account credentials.
        
        Note: This does NOT create a user account in TB. User accounts should be created
        separately using register_user() if needed.
        
        Args:
            account_id: Account ID to use (from wallet table auto-increment)
            wallet_id_u128: Wallet ID as u128 decimal string
            tenant_id: Tenant identifier for hashing
            account_params: Account parameters from API (code, flags, ledger, etc.)
            account_type: 'ONRAMP' or 'OFFRAMP' (required if pool_id not provided)
                         Use 'ONRAMP' for wallet account creation
            pool_id: Optional pool ID (from settings) to determine account type
            
        Returns:
            Response from TB API (status code, not account ID)
        """
        from .utils import hash64_tenant_id
        
        # Determine account type from pool_id if provided
        if pool_id and not account_type:
            account_type = self._get_account_type_from_pool_id(pool_id)
        elif not account_type:
            raise ValueError("Either account_type or pool_id must be provided")
        
        # Hash tenant_id to u64
        tenant_hash_u64 = hash64_tenant_id(tenant_id)
        
        # Prepare account payload using parameters from API
        account_payload = [{
            "code": account_params.get('code', 219),
            "credits_pending": str(account_params.get('credits_pending', '0')),
            "credits_posted": str(account_params.get('credits_posted', '0')),
            "debits_pending": str(account_params.get('debits_pending', '0')),
            "debits_posted": str(account_params.get('debits_posted', '0')),
            "flags": account_params.get('flags', 12),
            "id": str(account_id),  # Use the account_id from wallet table
            "ledger": account_params.get('ledger', 1),
            "reserved": account_params.get('reserved', 0),
            "timestamp": str(account_params.get('timestamp', '0')),
            "user_data_128": wallet_id_u128,  # Wallet ID as u128
            "user_data_32": 1,  # Account type: 1 = wallet
            "user_data_64": tenant_hash_u64,  # Hash64(tenant_id)
        }]
        
        return self._make_authenticated_request('POST', '/v1/accounts', account_type, data=account_payload)

    def create_accounts(
        self,
        accounts: Any,
        account_type: Optional[str] = None,
        pool_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Create one or more accounts in TigerBeetle (batch).
        Use this for pool/platform accounts that do not have wallet/tenant user_data.

        Args:
            accounts: List of account dicts. Each dict must include at least:
                id (str), code (int), flags (int), and optionally credits_posted,
                debits_posted, credits_pending, debits_pending (str), ledger, reserved,
                timestamp (str), user_data_128, user_data_32, user_data_64.
                Omitted fields default to "0" or 0.
            account_type: 'ONRAMP' or 'OFFRAMP' (required if pool_id not provided)
            pool_id: Optional pool ID (from settings) to determine account type

        Returns:
            Response from TB API
        """
        if pool_id and not account_type:
            account_type = self._get_account_type_from_pool_id(pool_id)
        elif not account_type:
            raise ValueError("Either account_type or pool_id must be provided")

        payload: List[Dict[str, Any]] = []
        for acc in accounts:
            payload.append({
                "id": str(acc["id"]),
                "code": int(acc.get("code", 0)),
                "flags": int(acc.get("flags", 0)),
                "ledger": int(acc.get("ledger", 1)),
                "reserved": int(acc.get("reserved", 0)),
                "timestamp": str(acc.get("timestamp", "0")),
                "credits_pending": str(acc.get("credits_pending", "0")),
                "credits_posted": str(acc.get("credits_posted", "0")),
                "debits_pending": str(acc.get("debits_pending", "0")),
                "debits_posted": str(acc.get("debits_posted", "0")),
                "user_data_128": str(acc.get("user_data_128", "0")),
                "user_data_32": int(acc.get("user_data_32", 0)),
                "user_data_64": str(acc.get("user_data_64", "0")),
            })
        return self._make_authenticated_request('POST', '/v1/accounts', account_type, data=payload)

    def get_account_by_user_data(
        self,
        user_data_128: Optional[str] = None,
        user_data_64: Optional[str] = None,
        account_type: Optional[str] = None,
        pool_id: Optional[str] = None
    ) -> Dict[str, Any]:
        """
        Get accounts from TigerBeetle filtered by user_data fields
        
        Args:
            user_data_128: Filter by user_data_128 (wallet_id_u128)
            user_data_64: Filter by user_data_64 (hash64(tenant_id))
            account_type: 'ONRAMP' or 'OFFRAMP' (required if pool_id not provided)
            pool_id: Optional pool ID (from settings) to determine account type
            
        Returns:
            Accounts data from TB API
        """
        # Determine account type from pool_id if provided
        if pool_id and not account_type:
            account_type = self._get_account_type_from_pool_id(pool_id)
        elif not account_type:
            raise ValueError("Either account_type or pool_id must be provided")
        
        params = {}
        if user_data_128:
            params['user_data_128'] = user_data_128
        if user_data_64:
            params['user_data_64'] = user_data_64
        
        return self._make_authenticated_request('GET', '/v1/accounts', account_type, params=params)


# Singleton instance
tigerbeetle_service = TigerBeetleService()
