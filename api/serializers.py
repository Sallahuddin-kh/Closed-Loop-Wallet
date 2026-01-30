from rest_framework import serializers
from django.contrib.auth import get_user_model
import requests
from django.conf import settings
import uuid
from .utils import generate_jwt_token, generate_refresh_token
from .tigerbeetle_service import tigerbeetle_service
from .models import Tenant, Wallet, TransferIntent, Transfer, ExternalEvent

User = get_user_model()


class TenantSerializer(serializers.ModelSerializer):
    """
    Serializer for Tenant model
    """
    class Meta:
        model = Tenant
        fields = ['id', 'name', 'status', 'created_at', 'updated_at']
        read_only_fields = ['id', 'created_at', 'updated_at']


class SignUpSerializer(serializers.Serializer):
    """
    Serializer for user signup via Clerk
    """
    email = serializers.EmailField(required=True)
    password = serializers.CharField(write_only=True, required=True, min_length=8)
    first_name = serializers.CharField(required=False, allow_blank=True)
    last_name = serializers.CharField(required=False, allow_blank=True)
    role = serializers.ChoiceField(choices=['admin', 'user'], default='user', required=False)
    # Organization name from Clerk (we use it to look up Tenant and its clerk_org_id)
    organization_name = serializers.CharField(
        required=True,
        help_text="Organization/Tenant name, used to look up the Clerk organization."
    )
    
    def create(self, validated_data):
        """
        Create user in Clerk and then in Django
        Also creates/associates tenant based on organization_id
        """
        email = validated_data['email']
        password = validated_data['password']
        first_name = validated_data.get('first_name', '')
        last_name = validated_data.get('last_name', '')
        role = validated_data.get('role', 'user')
        organization_name = validated_data['organization_name']
        
        # Look up existing tenant by name. Do NOT create a new one.
        try:
            tenant = Tenant.objects.get(name=organization_name)
        except Tenant.DoesNotExist:
            raise serializers.ValidationError({'organization_name': 'Tenant/organization does not exist.'})
        except Exception as e:
            raise serializers.ValidationError({'organization_name': f'Failed to fetch tenant: {str(e)}'})
        
        # We need the Clerk organization_id from the tenant record
        if not tenant.clerk_org_id:
            raise serializers.ValidationError({
                'organization_name': 'Tenant exists but has no Clerk organization_id configured.'
            })
        clerk_org_id = tenant.clerk_org_id
        
        # Create user in Clerk
        clerk_secret_key = settings.CLERK_SECRET_KEY
        clerk_api_url = "https://api.clerk.com/v1/users"
        
        headers = {
            'Authorization': f'Bearer {clerk_secret_key}',
            'Content-Type': 'application/json',
        }
        
        payload = {
            'email_address': [email],
            'password': password,
            'first_name': first_name,
            'last_name': last_name,
            'skip_password_checks': False,
            'public_metadata': {
                'organization_id': str(clerk_org_id),
            },
        }
        
        try:
            # Create user in Clerk
            response = requests.post(clerk_api_url, json=payload, headers=headers, timeout=10)
            response.raise_for_status()
            clerk_user = response.json()
            clerk_user_id = clerk_user.get('id')
            
            # Add user to Clerk organization; this is REQUIRED
            try:
                print(f"Adding user to organization: {clerk_org_id}")
                org_membership_url = f"https://api.clerk.com/v1/organizations/{clerk_org_id}/memberships"
                membership_payload = {
                    'user_id': clerk_user_id,
                    # Use a valid Clerk organization role; adjust if you have custom roles configured
                    'role': 'org:member',
                }
                membership_response = requests.post(
                    org_membership_url,
                    json=membership_payload,
                    headers=headers,
                    timeout=10
                )
                if membership_response.status_code not in [200, 201]:
                    # Surface the actual Clerk error message to help debug
                    try:
                        error_body = membership_response.json()
                        message = (
                            error_body.get('errors', [{}])[0].get('message')
                            or error_body.get('message')
                            or membership_response.text
                            or 'Failed to add user to organization in Clerk.'
                        )
                    except Exception:
                        message = membership_response.text or 'Failed to add user to organization in Clerk.'
                    raise serializers.ValidationError({'organization_id': message})
            except requests.exceptions.RequestException as org_error:
                raise serializers.ValidationError({
                    'organization_id': f'Error adding user to organization in Clerk: {str(org_error)}'
                })
            
            # Note: TigerBeetle account creation is not done during signup
            # Use tigerbeetle_service.register_user() separately when needed
            
            # Create user in Django
            user = User.objects.create(
                clerk_id=clerk_user_id,
                email=email,
                username=email,
                first_name=first_name,
                last_name=last_name,
                role=role,
                tenant=tenant,
            )
            
            return user
            
        except requests.exceptions.RequestException as e:
            error_msg = "Failed to create user in Clerk"
            if hasattr(e, 'response') and e.response is not None:
                try:
                    error_data = e.response.json()
                    error_msg = error_data.get('errors', [{}])[0].get('message', error_msg)
                except:
                    error_msg = e.response.text or error_msg
            raise serializers.ValidationError({'error': error_msg})


class SignInSerializer(serializers.Serializer):
    """
    Serializer for user signin via Clerk
    """
    email = serializers.EmailField(required=True)
    password = serializers.CharField(write_only=True, required=True)
    
    def validate(self, attrs):
        """
        Validate credentials with Clerk and return session token
        """
        email = attrs['email']
        password = attrs['password']
        
        # Authenticate with Clerk
        clerk_secret_key = settings.CLERK_SECRET_KEY
        
        # Clerk handles authentication through their frontend SDK
        # For backend, we'll verify the user exists and return their info
        # The actual JWT token should come from Clerk's frontend authentication
        
        try:
            # Get user from Clerk by email
            clerk_api_url = "https://api.clerk.com/v1/users"
            headers = {
                'Authorization': f'Bearer {clerk_secret_key}',
                'Content-Type': 'application/json',
            }
            
            # Search for user by email
            params = {'email_address': email}
            response = requests.get(clerk_api_url, params=params, headers=headers, timeout=10)
            response.raise_for_status()
            users = response.json()
            
            if not users or len(users) == 0:
                raise serializers.ValidationError({'error': 'Invalid credentials'})
            
            clerk_user = users[0]
            clerk_user_id = clerk_user.get('id')
            
            # Get or create Django user
            user, created = User.objects.get_or_create(
                clerk_id=clerk_user_id,
                defaults={
                    'email': email,
                    'username': email,
                    'first_name': clerk_user.get('first_name', ''),
                    'last_name': clerk_user.get('last_name', ''),
                    'role': 'user',
                }
            )
            
            # Note: For backend-only APIs, we generate our own JWT tokens
            # Password verification with Clerk typically happens through their frontend SDK
            # For production, consider using Clerk's session token API or frontend authentication
            
            # Generate JWT tokens for backend use
            access_token = generate_jwt_token(user)
            refresh_token = generate_refresh_token(user)
            
            attrs['user'] = user
            attrs['clerk_user_id'] = clerk_user_id
            attrs['access_token'] = access_token
            attrs['refresh_token'] = refresh_token
            
            return attrs
            
        except requests.exceptions.RequestException as e:
            raise serializers.ValidationError({'error': 'Authentication failed'})


class RefreshTokenSerializer(serializers.Serializer):
    """
    Serializer for refreshing JWT token
    """
    refresh_token = serializers.CharField(required=True)
    
    def validate(self, attrs):
        """
        Validate refresh token and generate new access token
        """
        from .utils import verify_jwt_token, generate_jwt_token
        
        refresh_token = attrs['refresh_token']
        
        # Verify our own JWT refresh token
        payload = verify_jwt_token(refresh_token)
        
        if not payload:
            raise serializers.ValidationError({'error': 'Invalid or expired refresh token'})
        
        # Check if it's a refresh token
        if payload.get('type') != 'refresh':
            raise serializers.ValidationError({'error': 'Invalid token type'})
        
        # Get user
        user_id = payload.get('user_id')
        try:
            user = User.objects.get(id=user_id)
        except User.DoesNotExist:
            raise serializers.ValidationError({'error': 'User not found'})
        
        # Generate new access token
        access_token = generate_jwt_token(user)
        
        attrs['user'] = user
        attrs['access_token'] = access_token
        return attrs


class UserSerializer(serializers.ModelSerializer):
    """
    Serializer for User model
    """
    tenant_id = serializers.UUIDField(source='tenant.id', read_only=True)
    tenant_name = serializers.CharField(source='tenant.name', read_only=True)
    
    class Meta:
        model = User
        fields = [
            'id', 'email', 'username', 'first_name', 'last_name', 'role',
            'clerk_id', 'tenant_id', 'tenant_name', 'created_at'
        ]
        read_only_fields = ['id', 'clerk_id', 'created_at']


class WalletCreateSerializer(serializers.Serializer):
    """
    Serializer for creating wallet account in TB
    Accepts account parameters from API
    """
    code = serializers.IntegerField(default=219, help_text="Account code")
    credits_pending = serializers.CharField(default="0", help_text="Credits pending")
    credits_posted = serializers.CharField(default="0", help_text="Credits posted")
    debits_pending = serializers.CharField(default="0", help_text="Debits pending")
    debits_posted = serializers.CharField(default="0", help_text="Debits posted")
    flags = serializers.IntegerField(default=12, help_text="Account flags")
    ledger = serializers.IntegerField(default=1, help_text="Ledger ID")
    reserved = serializers.IntegerField(default=0, help_text="Reserved field")
    timestamp = serializers.CharField(default="0", help_text="Timestamp")


class WalletSerializer(serializers.ModelSerializer):
    """
    Serializer for Wallet model
    """
    wallet_id = serializers.UUIDField(read_only=True)
    tb_account_id = serializers.CharField(read_only=True)  # Return as string for u128
    currency = serializers.SerializerMethodField()
    
    class Meta:
        model = Wallet
        fields = ['wallet_id', 'tb_account_id', 'status', 'currency']
        read_only_fields = ['wallet_id', 'tb_account_id', 'status', 'currency']
    
    def get_currency(self, obj):
        """
        Get currency for the wallet
        For now, defaulting to PKR as per API spec
        """
        return 'PKR'
    
    def to_representation(self, instance):
        """
        Customize the representation to match API spec
        Convert tb_account_id to string
        """
        data = super().to_representation(instance)
        # Ensure tb_account_id is a string
        if 'tb_account_id' in data:
            data['tb_account_id'] = str(data['tb_account_id'])
        return data


class TransferIntentSerializer(serializers.ModelSerializer):
    """
    Serializer for TransferIntent model
    """

    class Meta:
        model = TransferIntent
        fields = [
            'intent_id',
            'tenant_id',
            'type',
            'from_user_id',
            'to_user_id',
            'from_wallet_id',
            'to_wallet_id',
            'amount_paisa',
            'status',
            'idempotency_key',
            'tb_transfer_id',
            'error_code',
            'error_message',
            'metadata',
            'created_at',
            'updated_at',
        ]
        read_only_fields = ['intent_id', 'tb_transfer_id', 'error_code', 'error_message', 'created_at', 'updated_at']


class TransferIntentCreateSerializer(serializers.ModelSerializer):
    """
    Serializer for creating TransferIntent
    tb_transfer_id, error fields are read-only at creation time
    """

    class Meta:
        model = TransferIntent
        # Exclude fields that are system-managed at creation
        exclude = ['tb_transfer_id', 'error_code', 'error_message']


class TransferItemSerializer(serializers.Serializer):
    """
    Serializer for a single transfer request item
    """
    debit_wallet_id = serializers.UUIDField(help_text="Source wallet UUID (debited wallet)")
    amount = serializers.CharField(help_text="Amount in paisa as string")
    ledger = serializers.IntegerField(default=1)
    code = serializers.IntegerField(default=20)
    flags = serializers.IntegerField(default=0)
    user_data_128 = serializers.CharField(default="0")
    user_data_64 = serializers.CharField(help_text="Tenant hash64")
    user_data_32 = serializers.IntegerField(default=1)


class TransferSerializer(serializers.ModelSerializer):
    """
    Serializer for Transfer model (read-only)
    """

    class Meta:
        model = Transfer
        fields = [
            'transfer_id',
            'tenant_id',
            'from_wallet',
            'to_wallet',
            'from_tb_account_id',
            'to_tb_account_id',
            'amount_paisa',
            'type',
            'status',
            'tb_transfer_id',
            'note',
            'metadata',
            'error_code',
            'error_message',
            'created_at',
            'updated_at',
        ]
        read_only_fields = fields


class ExternalEventSerializer(serializers.ModelSerializer):
    """
    Serializer for ExternalEvent model (read).
    """

    class Meta:
        model = ExternalEvent
        fields = [
            'event_pk',
            'tenant',
            'provider',
            'provider_event_id',
            'payload',
            'processed_at',
            'created_at',
        ]
        read_only_fields = fields


class ExternalEventCreateSerializer(serializers.Serializer):
    """
    Serializer for creating an ExternalEvent (tenant_id, provider, provider_event_id, payload).
    tenant_id is the Tenant primary key (UUID).
    """

    tenant_id = serializers.UUIDField(help_text='Tenant primary key (UUID)')
    provider = serializers.CharField(help_text='Provider name (e.g. payment gateway)')
    provider_event_id = serializers.CharField(help_text='Provider event id (idempotency)')
    payload = serializers.JSONField(help_text='Raw event payload from provider')

    def create(self, validated_data):
        tenant_id = validated_data.pop('tenant_id')
        return ExternalEvent.objects.create(tenant_id=tenant_id, **validated_data)


class OnrampCreditSerializer(serializers.Serializer):
    """
    Payload for POST /v1/onramp/credit (admin-only).
    """

    provider = serializers.CharField(help_text='Provider name (e.g. xyz)')
    provider_event_id = serializers.CharField(help_text='Provider event id (idempotency)')
    to_wallet_id = serializers.UUIDField(help_text='Wallet id (recipient of credit)')
    amount_paisa = serializers.IntegerField(min_value=100, help_text='Amount in paisa')
    bank_ref = serializers.CharField(required=False, allow_blank=True, default='', help_text='Bank reference')
    note = serializers.CharField(required=False, allow_blank=True, default='', help_text='Note (e.g. Topup)')


class CashoutSerializer(serializers.Serializer):
    """
    Payload for POST /v1/cashout.
    Moves amount from the authenticated user's wallet to the offramp pool.
    """

    amount_paisa = serializers.IntegerField(
        min_value=100,
        max_value=500_000_000,
        help_text='Amount in paisa (100 to 500,000,000)',
    )
    destination_ref = serializers.CharField(help_text='Offramp destination reference (e.g. offramp_token)')
    note = serializers.CharField(required=False, allow_blank=True, default='', help_text='Note (e.g. Withdraw)')


class WalletFreezeUnfreezeSerializer(serializers.Serializer):
    """
    Optional body for POST /v1/admin/wallets/<wallet_id>/freeze and /unfreeze (admin-only).
    """

    reason = serializers.CharField(required=False, allow_blank=True, allow_null=True, help_text='Admin-provided reason for the status change')
