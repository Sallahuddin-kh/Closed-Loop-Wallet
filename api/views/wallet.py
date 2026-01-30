from rest_framework import status, permissions
from rest_framework.response import Response
from rest_framework.views import APIView
from drf_spectacular.utils import extend_schema, OpenApiResponse, OpenApiParameter
from django.db import models
import uuid

from ..serializers import WalletSerializer, WalletCreateSerializer
from ..authentication import ClerkJWTAuthentication
from ..models import Wallet, Transfer
from ..tigerbeetle_service import tigerbeetle_service
from ..utils import uuid_to_u128


class WalletMeView(APIView):
    """
    Create or get wallet for the authenticated user
    POST: Creates wallet if it doesn't exist, otherwise returns existing wallet
    GET: Returns wallet details for the authenticated user
    """

    authentication_classes = [ClerkJWTAuthentication]
    permission_classes = [permissions.IsAuthenticated]

    @extend_schema(
        request=WalletCreateSerializer,
        responses={
            200: OpenApiResponse(
                description='Wallet data',
                response={
                    'type': 'object',
                    'properties': {
                        'ok': {'type': 'boolean'},
                        'data': {
                            'type': 'object',
                            'properties': {
                                'wallet_id': {'type': 'string', 'format': 'uuid'},
                                'tb_account_id': {'type': 'string'},
                                'status': {'type': 'string'},
                                'currency': {'type': 'string'},
                            },
                        },
                    },
                },
            ),
            400: OpenApiResponse(description='Invalid account parameters'),
            401: OpenApiResponse(description='Unauthorized'),
            500: OpenApiResponse(description='Server error'),
        },
        tags=['Wallet'],
    )
    def post(self, request):
        """
        Create or get wallet for the authenticated user
        If wallet exists, return it. Otherwise create wallet and TB account.

        IMPORTANT: This API only creates WALLET ACCOUNTS in TB, not user accounts.
        User accounts in TB should be created separately using the register_user method
        with ONRAMP account credentials.
        """
        user = request.user

        if not user.tenant:
            return Response(
                {'ok': False, 'error': 'User is not associated with a tenant'},
                status=status.HTTP_400_BAD_REQUEST,
            )

        tenant_id = str(user.tenant.id)
        user_id = user.clerk_id or str(user.id)

        # Check if wallet already exists in database
        try:
            wallet = Wallet.objects.get(tenant_id=tenant_id, user_id=user_id)
            serializer = WalletSerializer(wallet)
            return Response(
                {
                    'ok': True,
                    'data': serializer.data,
                },
                status=status.HTTP_200_OK,
            )
        except Wallet.DoesNotExist:
            pass

        # Wallet doesn't exist in DB, need to create it
        # Use ONRAMP account credentials for creating wallet accounts in TB
        # This uses the ONRAMP admin credentials for authentication
        account_type = 'ONRAMP'

        try:
            import logging

            logger = logging.getLogger(__name__)

            # Validate account parameters from request
            account_serializer = WalletCreateSerializer(data=request.data)
            if not account_serializer.is_valid():
                return Response(
                    {
                        'ok': False,
                        'error': f'Invalid account parameters: {account_serializer.errors}',
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )
            account_params = account_serializer.validated_data

            # Get the next tb_account_id (auto-increment starting from 1000)
            # Get the highest tb_account_id from wallets table
            max_account = Wallet.objects.aggregate(
                max_id=models.Max('tb_account_id')
            )['max_id']

            if max_account is not None:
                # Convert to int, add 1
                try:
                    next_account_id = int(max_account) + 1
                except (ValueError, TypeError):
                    # If conversion fails, start from 1000
                    next_account_id = 1000
            else:
                # No wallets exist, start from 1000
                next_account_id = 1000

            # Generate new wallet_id
            wallet_id = uuid.uuid4()
            wallet_id_u128 = uuid_to_u128(wallet_id)

            # Create WALLET ACCOUNT in TB (not a user account)
            # This uses ONRAMP account credentials for authentication
            # The account created will be a wallet account (user_data_32 = 1)
            # Note: We rely on the database unique constraint (tenant_id, user_id) to ensure
            # only one wallet per user. We don't check TB for existing accounts as the TB API
            # doesn't support querying accounts by user_data fields.

            tb_response = tigerbeetle_service.create_wallet_account(
                account_id=str(next_account_id),
                wallet_id_u128=wallet_id_u128,
                tenant_id=tenant_id,
                account_params=account_params,
                account_type=account_type,  # Uses ONRAMP credentials
            )

            # Log the response for debugging
            logger.info(f"TB create_wallet_account response: {tb_response}, type: {type(tb_response)}")

            # Check if response is an error response
            if isinstance(tb_response, dict):
                response_status = tb_response.get('status', '').lower()
                if response_status in ['error', 'partial_error']:
                    errors = tb_response.get('errors', [])
                    error_codes = [err.get('error_code') for err in errors if isinstance(err, dict)]
                    error_messages = [err.get('error', '') for err in errors if isinstance(err, dict)]

                    # Check if account already exists (error code 15 = EXISTS_WITH_DIFFERENT_FLAGS)
                    if 15 in error_codes or any('EXISTS' in str(err).upper() for err in error_messages):
                        logger.warning(f"Account already exists in TB: {tb_response}")
                        raise Exception(
                            f'Account already exists in TigerBeetle (error: EXISTS_WITH_DIFFERENT_FLAGS). '
                            f'This may indicate a previous failed wallet creation attempt. '
                            f'The account exists in TB but may not be in our database. '
                            f'Please contact support or try again later. '
                            f'Response: {tb_response}'
                        )
                    else:
                        # Other error
                        error_msg = tb_response.get('message', 'Unknown error from TigerBeetle')
                        error_details = '; '.join(
                            [err.get('error', '') for err in errors if isinstance(err, dict)]
                        )
                        if error_details:
                            error_msg = f"{error_msg}: {error_details}"
                        raise Exception(f'TigerBeetle error: {error_msg}. Response: {tb_response}')

            # Check if response indicates success (status code 200 or success status)
            # We don't expect account ID in response, just status code
            if isinstance(tb_response, dict):
                response_status = tb_response.get('status', '').lower()
                if response_status not in ['success', 'ok', '']:
                    # If status is not success/ok/empty, it might be an error
                    if response_status in ['error', 'partial_error']:
                        # Already handled above, but double-check
                        pass

            # Create wallet in database with the account_id we generated
            wallet = Wallet.objects.create(
                wallet_id=wallet_id,
                tenant_id=tenant_id,
                user_id=user_id,
                tb_account_id=str(next_account_id),
                status='active',
            )

            serializer = WalletSerializer(wallet)
            return Response(
                {
                    'ok': True,
                    'data': serializer.data,
                },
                status=status.HTTP_201_CREATED,
            )

        except Exception as e:
            import logging

            logger = logging.getLogger(__name__)
            logger.error(f"Error creating wallet: {str(e)}", exc_info=True)
            return Response(
                {
                    'ok': False,
                    'error': f'Failed to create wallet: {str(e)}',
                },
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )

    @extend_schema(
        responses={
            200: OpenApiResponse(
                description='Wallet data',
                response={
                    'type': 'object',
                    'properties': {
                        'ok': {'type': 'boolean'},
                        'data': {
                            'type': 'object',
                            'properties': {
                                'wallet_id': {'type': 'string', 'format': 'uuid'},
                                'tb_account_id': {'type': 'string'},
                                'status': {'type': 'string'},
                                'currency': {'type': 'string'},
                            },
                        },
                    },
                },
            ),
            404: OpenApiResponse(description='Wallet not found'),
            401: OpenApiResponse(description='Unauthorized'),
        },
        tags=['Wallet'],
    )
    def get(self, request):
        """
        Get wallet details for the authenticated user
        """
        user = request.user

        if not user.tenant:
            return Response(
                {'ok': False, 'error': 'User is not associated with a tenant'},
                status=status.HTTP_400_BAD_REQUEST,
            )

        tenant_id = str(user.tenant.id)
        user_id = user.clerk_id or str(user.id)

        try:
            wallet = Wallet.objects.get(tenant_id=tenant_id, user_id=user_id)
            serializer = WalletSerializer(wallet)
            return Response(
                {
                    'ok': True,
                    'data': serializer.data,
                },
                status=status.HTTP_200_OK,
            )
        except Wallet.DoesNotExist:
            return Response(
                {
                    'ok': False,
                    'error': 'Wallet not found',
                },
                status=status.HTTP_404_NOT_FOUND,
            )


class WalletBalanceMeView(APIView):
    """
    Get current wallet balance for the authenticated user.

    This endpoint:
    - Does NOT accept any parameters.
    - Looks up the logged-in user's wallet.
    - Calls TigerBeetle /v1/accounts/balances with that wallet's tb_account_id.
    """

    authentication_classes = [ClerkJWTAuthentication]
    permission_classes = [permissions.IsAuthenticated]

    @extend_schema(
        responses={
            200: OpenApiResponse(
                description='Wallet balance',
                response={
                    'type': 'object',
                    'properties': {
                        'ok': {'type': 'boolean'},
                        'data': {
                            'type': 'object',
                            'properties': {
                                'wallet_id': {'type': 'string', 'format': 'uuid'},
                                'tb_account_id': {'type': 'string'},
                                'status': {'type': 'string', 'description': 'Wallet status: active, frozen, closed'},
                                'tb_balance': {'type': 'object'},
                            },
                        },
                    },
                },
            ),
            400: OpenApiResponse(description='Wallet not found or user has no tenant'),
            401: OpenApiResponse(description='Unauthorized'),
            500: OpenApiResponse(description='TigerBeetle error'),
        },
        tags=['Wallet'],
    )
    def get(self, request):
        user = request.user

        if not user.tenant:
            return Response(
                {'ok': False, 'error': 'User is not associated with a tenant'},
                status=status.HTTP_400_BAD_REQUEST,
            )

        tenant_id = str(user.tenant.id)
        user_id = user.clerk_id or str(user.id)

        # Find wallet for this user
        try:
            wallet = Wallet.objects.get(tenant_id=tenant_id, user_id=user_id)
        except Wallet.DoesNotExist:
            return Response(
                {'ok': False, 'error': 'Authenticated user has no wallet'},
                status=status.HTTP_400_BAD_REQUEST,
            )

        tb_account_id = str(wallet.tb_account_id)
        account_type = 'ONRAMP'  # default for now; adjust if needed

        try:
            tb_response = tigerbeetle_service.get_account_balance(
                account_id=tb_account_id,
                account_type=account_type,
            )
        except Exception as e:
            return Response(
                {
                    'ok': False,
                    'error': f'Failed to fetch wallet balance from TigerBeetle: {str(e)}',
                },
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )

        # Extract the first balance record from TB response.data (if present)
        balances = tb_response.get('data') or []
        first_balance = balances[0] if isinstance(balances, list) and balances else {}

        # Compute available balance = credits_posted - debits_posted
        available = None
        try:
            credits_posted = int(first_balance.get('credits_posted', '0'))
            debits_posted = int(first_balance.get('debits_posted', '0'))
            available = debits_posted - credits_posted
        except (ValueError, TypeError):
            available = None

        # Attach available balance to the first balance object (if any)
        if first_balance:
            first_balance = dict(first_balance)  # make a shallow copy
            first_balance['available'] = available

        # Return wallet status (active/frozen/closed) along with balance
        return Response(
            {
                'ok': True,
                'data': {
                    'wallet_id': str(wallet.wallet_id),
                    'tb_account_id': tb_account_id,
                    'status': getattr(wallet, 'status', 'active'),
                    'tb_balance': first_balance,
                },
            },
            status=status.HTTP_200_OK,
        )


class AccountTransfersMeView(APIView):
    """
    GET /v1/accounts/transfers

    Uses the TigerBeetle account id of the logged-in user's wallet and an optional
    `limit` query parameter to fetch transfer history from TB's /v1/accounts/transfers API.
    Returns the TB service response as-is, enriched with internal transfer and wallet ids
    when available.
    """

    authentication_classes = [ClerkJWTAuthentication]
    permission_classes = [permissions.IsAuthenticated]

    @extend_schema(
        parameters=[
            OpenApiParameter(
                name='limit',
                required=False,
                type=int,
                location=OpenApiParameter.QUERY,
                description='Maximum number of transfers to return (default: 10)',
            ),
        ],
        responses={
            200: OpenApiResponse(
                description='Account transfer history from TigerBeetle',
            ),
            400: OpenApiResponse(description='Invalid request or missing wallet'),
            401: OpenApiResponse(description='Unauthorized'),
            502: OpenApiResponse(description='TigerBeetle error'),
        },
        tags=['Wallet'],
    )
    def get(self, request):
        user = request.user

        if not user.tenant:
            return Response(
                {'ok': False, 'error': 'User is not associated with a tenant'},
                status=status.HTTP_400_BAD_REQUEST,
            )

        tenant_id = str(user.tenant.id)
        user_id = user.clerk_id or str(user.id)

        # Find wallet for this user
        try:
            wallet = Wallet.objects.get(tenant_id=tenant_id, user_id=user_id)
        except Wallet.DoesNotExist:
            return Response(
                {'ok': False, 'error': 'Authenticated user has no wallet'},
                status=status.HTTP_400_BAD_REQUEST,
            )

        tb_account_id = str(wallet.tb_account_id)

        # Parse and validate limit from query params
        limit_param = request.query_params.get('limit')
        try:
            limit = int(limit_param) if limit_param is not None else 10
            if limit <= 0:
                raise ValueError
        except (ValueError, TypeError):
            return Response(
                {'ok': False, 'error': 'Invalid limit parameter. It must be a positive integer.'},
                status=status.HTTP_400_BAD_REQUEST,
            )

        account_type = 'ONRAMP'  # default for now; adjust if needed

        try:
            tb_response = tigerbeetle_service.get_account_transfers(
                account_id=tb_account_id,
                limit=limit,
                account_type=account_type,
            )
        except Exception as e:
            return Response(
                {
                    'ok': False,
                    'error': f'Failed to fetch account transfers from TigerBeetle: {str(e)}',
                },
                status=status.HTTP_502_BAD_GATEWAY,
            )

        # Enrich TB response with corresponding internal transfer/account ids (when available)
        data = tb_response.get('data')
        if isinstance(data, list) and data:
            # Collect TB transfer ids from the response
            tb_ids = []
            for item in data:
                tb_id = item.get('id')
                if tb_id is not None:
                    tb_ids.append(str(tb_id))

            if tb_ids:
                # Look up corresponding Transfer rows in our DB for this tenant
                transfers = (
                    Transfer.objects.filter(
                        tenant_id=tenant_id,
                        tb_transfer_id__in=tb_ids,
                    )
                    .select_related('from_wallet', 'to_wallet')
                )

                enrich_map = {
                    str(t.tb_transfer_id): {
                        'transfer_id': str(t.transfer_id),
                        'from_wallet_id': str(t.from_wallet.wallet_id) if t.from_wallet else None,
                        'to_wallet_id': str(t.to_wallet.wallet_id) if t.to_wallet else None,
                    }
                    for t in transfers
                }

                enriched_data = []
                for item in data:
                    tb_id = item.get('id')
                    key = str(tb_id) if tb_id is not None else None
                    if key and key in enrich_map:
                        enriched = dict(item)
                        enriched.update(enrich_map[key])
                        enriched_data.append(enriched)
                    else:
                        enriched_data.append(item)

                tb_response = dict(tb_response)
                tb_response['data'] = enriched_data

        return Response(tb_response, status=status.HTTP_200_OK)

