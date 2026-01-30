from rest_framework import status, permissions
from rest_framework.response import Response
from rest_framework.views import APIView
from drf_spectacular.utils import extend_schema, OpenApiResponse, OpenApiParameter
from django.db import models

from ..serializers import TransferItemSerializer, TransferSerializer
from ..authentication import ClerkJWTAuthentication
from ..models import Wallet, Transfer
from ..tigerbeetle_service import tigerbeetle_service
from ..utils import hash64_tenant_id
from ..idempotency import idempotent_endpoint


@idempotent_endpoint
class TransferCreateView(APIView):
    """
    Create a transfer for the authenticated user.

    For now this endpoint only verifies that the user is authenticated
    and returns a success response. No business logic is implemented yet.
    """

    authentication_classes = [ClerkJWTAuthentication]
    permission_classes = [permissions.IsAuthenticated]

    @extend_schema(
        request=TransferItemSerializer(many=True),
        parameters=[
            OpenApiParameter(
                name='Idempotency-Key',
                required=True,
                type=str,
                location=OpenApiParameter.HEADER,
                description=(
                    'Idempotency key for this transfer request. '
                    'The same (tenant_id, Idempotency-Key) combination will '
                    'return the exact same response without re-executing the transfer.'
                ),
            ),
        ],
        responses={
            200: OpenApiResponse(
                description='Transfers created successfully',
                response={
                    'type': 'object',
                    'properties': {
                        'ok': {'type': 'boolean'},
                        'data': {
                            'type': 'array',
                            'items': {'type': 'object'},
                        },
                    },
                },
            ),
            400: OpenApiResponse(description='Validation error'),
            401: OpenApiResponse(description='Unauthorized'),
            500: OpenApiResponse(description='Server error'),
        },
        tags=['Transfers'],
    )
    def post(self, request):
        """
        Create one or more transfers for the authenticated user.

        For each item:
        - Uses provided debit_wallet_id as source wallet
        - Uses the authenticated user's wallet as destination wallet
        - Calls TigerBeetle /v1/transfers
        - On success, records Transfer rows in the database
        """
        user = request.user

        if not user.tenant:
            return Response(
                {'ok': False, 'error': 'User is not associated with a tenant'},
                status=status.HTTP_400_BAD_REQUEST,
            )

        tenant_id = str(user.tenant.id)

        # Validate request payload (array of objects)
        item_serializer = TransferItemSerializer(data=request.data, many=True)
        if not item_serializer.is_valid():
            return Response(
                {'ok': False, 'error': item_serializer.errors},
                status=status.HTTP_400_BAD_REQUEST,
            )
        items = item_serializer.validated_data

        # Fetch credit wallet for authenticated user
        user_id = user.clerk_id or str(user.id)
        try:
            credit_wallet = Wallet.objects.get(tenant_id=tenant_id, user_id=user_id)
        except Wallet.DoesNotExist:
            return Response(
                {'ok': False, 'error': 'Authenticated user has no wallet'},
                status=status.HTTP_400_BAD_REQUEST,
            )

        MAX_AMOUNT_MVP = 500_000_000  # PKR 5,000,000 in paisa

        # Pre-validate all items (amount rules, wallets, frozen, self-transfer)
        debit_wallets = {}
        validated_items = []

        for idx, item in enumerate(items):
            debit_wallet_id = item['debit_wallet_id']

            # Load / cache debit wallet
            if debit_wallet_id not in debit_wallets:
                try:
                    debit_wallets[debit_wallet_id] = Wallet.objects.get(
                        wallet_id=debit_wallet_id, tenant_id=tenant_id
                    )
                except Wallet.DoesNotExist:
                    return Response(
                        {
                            'ok': False,
                            'error': f'Debit wallet not found for item {idx}',
                        },
                        status=status.HTTP_400_BAD_REQUEST,
                    )
            debit_wallet = debit_wallets[debit_wallet_id]

            # Parse and validate amount
            try:
                amount_paisa = int(str(item['amount']))
            except (ValueError, TypeError):
                return Response(
                    {
                        'ok': False,
                        'error': f'Invalid amount for item {idx}, must be an integer string in paisa',
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )

            if amount_paisa < 100:
                return Response(
                    {
                        'ok': False,
                        'error': f'Amount too small for item {idx}, minimum is 100 paisa',
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )
            if amount_paisa > MAX_AMOUNT_MVP:
                return Response(
                    {
                        'ok': False,
                        'error': f'Amount too large for item {idx}, maximum is {MAX_AMOUNT_MVP} paisa',
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )

            # Self-transfer not allowed (same wallet)
            if str(debit_wallet.wallet_id) == str(credit_wallet.wallet_id):
                return Response(
                    {
                        'ok': False,
                        'error': f'Self-transfer not allowed for item {idx}',
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )

            # Frozen wallet blocks debit operations
            if debit_wallet.status == 'frozen':
                return Response(
                    {
                        'ok': False,
                        'error': f'Debit wallet is frozen for item {idx}',
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )

            validated_items.append(
                {
                    'index': idx,
                    'debit_wallet': debit_wallet,
                    'amount_paisa': amount_paisa,
                    'params': item,
                }
            )

        # Determine next TB transfer ID (tb_transfer_id)
        max_tb = Transfer.objects.aggregate(max_id=models.Max('tb_transfer_id'))['max_id']
        if max_tb is not None:
            try:
                next_tb_id = int(max_tb) + 1
            except (ValueError, TypeError):
                next_tb_id = 10_000_000
        else:
            next_tb_id = 10_000_000

        # Build TB transfer payload
        tb_transfers = []
        transfer_id_map = []  # track mapping between TB id and validated items (and request params)

        for offset, item in enumerate(validated_items):
            tb_id = next_tb_id + offset
            params = item['params']
            debit_wallet = item['debit_wallet']
            amount_paisa = item['amount_paisa']

            tb_transfers.append(
                {
                    'amount': str(amount_paisa),
                    'code': params.get('code', 20),
                    'credit_account_id': str(credit_wallet.tb_account_id),
                    'debit_account_id': str(debit_wallet.tb_account_id),
                    'flags': params.get('flags', 0),
                    'id': str(tb_id),
                    'ledger': params.get('ledger', 1),
                    'pending_id': '0',
                    'timeout': 0,
                    'timestamp': '0',
                    'user_data_128': params.get('user_data_128', '0'),
                    'user_data_32': params.get('user_data_32', 1),
                    # Always compute tenant hash64 from the authenticated user's tenant
                    'user_data_64': hash64_tenant_id(tenant_id),
                }
            )
            transfer_id_map.append(
                {
                    'tb_transfer_id': tb_id,
                    'debit_wallet': debit_wallet,
                    'amount_paisa': amount_paisa,
                    'params': params,
                }
            )

        # Call TigerBeetle /v1/transfers via service
        try:
            import logging

            logger = logging.getLogger(__name__)
            account_type = 'ONRAMP'  # default for now

            tb_response = tigerbeetle_service.create_transfers(
                transfers=tb_transfers,
                account_type=account_type,
            )

            logger.info(f"TB create_transfers response: {tb_response}, type: {type(tb_response)}")
        except Exception as e:
            # TB failed: create Transfer rows with status='failed' for audit
            for info in transfer_id_map:
                debit_wallet = info['debit_wallet']
                amount_paisa = info['amount_paisa']
                params = info.get('params', {})
                transfer_metadata = {
                    "request": {
                        "debit_wallet_id": str(debit_wallet.wallet_id),
                        "credit_wallet_id": str(credit_wallet.wallet_id),
                        "amount_paisa": amount_paisa,
                        "code": params.get('code', 20),
                        "flags": params.get('flags', 0),
                        "ledger": params.get('ledger', 1),
                    },
                    "tb": {"id": info['tb_transfer_id'], "tenant_hash64": hash64_tenant_id(tenant_id)},
                    "error": str(e),
                }
                Transfer.objects.create(
                    tenant_id=tenant_id,
                    from_wallet=credit_wallet,
                    to_wallet=debit_wallet,
                    from_tb_account_id=credit_wallet.tb_account_id,
                    to_tb_account_id=debit_wallet.tb_account_id,
                    amount_paisa=amount_paisa,
                    type='internal',
                    status='failed',
                    tb_transfer_id=str(info['tb_transfer_id']),
                    note=None,
                    metadata=transfer_metadata,
                    error_message=str(e),
                )
            intent = getattr(request, 'transfer_intent', None)
            if intent is not None:
                try:
                    intent.status = 'failed'
                    if transfer_id_map:
                        intent.tb_transfer_id = str(transfer_id_map[0]['tb_transfer_id'])
                    intent.error_message = str(e)
                    intent.save(update_fields=['status', 'tb_transfer_id', 'error_message'])
                except Exception:
                    pass
            return Response(
                {
                    'ok': False,
                    'error': f'Failed to create transfers in TigerBeetle: {str(e)}',
                },
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )

        # Check TB response for error/partial_error
        if isinstance(tb_response, dict) and tb_response.get('status', '').lower() in ('error', 'partial_error'):
            err_msg = tb_response.get('message', str(tb_response))
            for info in transfer_id_map:
                debit_wallet = info['debit_wallet']
                amount_paisa = info['amount_paisa']
                params = info.get('params', {})
                transfer_metadata = {
                    "request": {
                        "debit_wallet_id": str(debit_wallet.wallet_id),
                        "credit_wallet_id": str(credit_wallet.wallet_id),
                        "amount_paisa": amount_paisa,
                        "code": params.get('code', 20),
                        "flags": params.get('flags', 0),
                        "ledger": params.get('ledger', 1),
                    },
                    "tb": {"id": info['tb_transfer_id'], "tenant_hash64": hash64_tenant_id(tenant_id)},
                    "tb_response": tb_response,
                }
                Transfer.objects.create(
                    tenant_id=tenant_id,
                    from_wallet=credit_wallet,
                    to_wallet=debit_wallet,
                    from_tb_account_id=credit_wallet.tb_account_id,
                    to_tb_account_id=debit_wallet.tb_account_id,
                    amount_paisa=amount_paisa,
                    type='internal',
                    status='failed',
                    tb_transfer_id=str(info['tb_transfer_id']),
                    note=None,
                    metadata=transfer_metadata,
                    error_message=err_msg,
                )
            intent = getattr(request, 'transfer_intent', None)
            if intent is not None:
                try:
                    intent.status = 'failed'
                    if transfer_id_map:
                        intent.tb_transfer_id = str(transfer_id_map[0]['tb_transfer_id'])
                    intent.error_message = err_msg
                    intent.save(update_fields=['status', 'tb_transfer_id', 'error_message'])
                except Exception:
                    pass
            return Response(
                {'ok': False, 'error': err_msg},
                status=status.HTTP_502_BAD_GATEWAY,
            )

        # If TB succeeded, create Transfer rows in DB
        # NOTE: In this domain model, "from_" refers to the account that is credited
        # (i.e. receives funds), and "to_" refers to the debited account.
        created_transfers = []
        for info in transfer_id_map:
            debit_wallet = info['debit_wallet']
            amount_paisa = info['amount_paisa']
            params = info.get('params', {})

            # Persist useful, JSON-serialisable metadata for auditing / debugging.
            transfer_metadata = {
                "request": {
                    "debit_wallet_id": str(debit_wallet.wallet_id),
                    "credit_wallet_id": str(credit_wallet.wallet_id),
                    "amount_paisa": amount_paisa,
                    "code": params.get('code', 20),
                    "flags": params.get('flags', 0),
                    "ledger": params.get('ledger', 1),
                    "user_data_128": params.get('user_data_128', '0'),
                    "user_data_32": params.get('user_data_32', 1),
                },
                "tb": {
                    "id": info['tb_transfer_id'],
                    "tenant_hash64": hash64_tenant_id(tenant_id),
                },
            }

            transfer = Transfer.objects.create(
                tenant_id=tenant_id,
                from_wallet=credit_wallet,  # credited wallet (destination of funds)
                to_wallet=debit_wallet,  # debited wallet (source of funds)
                from_tb_account_id=credit_wallet.tb_account_id,
                to_tb_account_id=debit_wallet.tb_account_id,
                amount_paisa=amount_paisa,
                type='internal',
                status='posted',
                tb_transfer_id=str(info['tb_transfer_id']),
                note=None,
                metadata=transfer_metadata,
            )
            created_transfers.append(transfer)

        resp_serializer = TransferSerializer(created_transfers, many=True)

        # If an idempotent intent is attached, mark it as posted and add aggregate info.
        intent = getattr(request, 'transfer_intent', None)
        if intent is not None:
            try:
                intent.status = 'posted'
                if transfer_id_map:
                    intent.tb_transfer_id = str(transfer_id_map[0]['tb_transfer_id'])
                intent.error_code = None
                intent.error_message = None
                intent.amount_paisa = sum(i['amount_paisa'] for i in transfer_id_map)
                intent.save(
                    update_fields=[
                        'status',
                        'tb_transfer_id',
                        'error_code',
                        'error_message',
                        'amount_paisa',
                    ]
                )
            except Exception:
                # Logging handled by Django; we do not alter the outward response.
                pass

        return Response(
            {'ok': True, 'data': resp_serializer.data},
            status=status.HTTP_200_OK,
        )

