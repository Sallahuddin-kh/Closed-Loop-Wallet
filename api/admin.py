from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin
from .models import User, TigerBeetleToken, Tenant, Wallet


@admin.register(Tenant)
class TenantAdmin(admin.ModelAdmin):
    """
    Admin interface for Tenant model
    """
    list_display = ['name', 'status', 'id', 'created_at', 'user_count']
    list_filter = ['status', 'created_at']
    search_fields = ['name', 'id']
    readonly_fields = ['id', 'created_at', 'updated_at']
    fields = ['id', 'name', 'status', 'created_at', 'updated_at']
    ordering = ['-created_at']
    
    def user_count(self, obj):
        """Display number of users in this tenant"""
        return obj.users.count()
    user_count.short_description = 'Users'


@admin.register(User)
class UserAdmin(BaseUserAdmin):
    """
    Admin interface for custom User model
    """
    list_display = ['email', 'username', 'role', 'tenant', 'clerk_id', 'is_active', 'created_at']
    list_filter = ['role', 'tenant', 'is_active', 'is_staff', 'created_at']
    search_fields = ['email', 'username', 'clerk_id', 'tenant__name']
    ordering = ['-created_at']
    
    fieldsets = BaseUserAdmin.fieldsets + (
        ('Additional Info', {'fields': ('clerk_id', 'role', 'tenant')}),
    )
    
    add_fieldsets = BaseUserAdmin.add_fieldsets + (
        ('Additional Info', {'fields': ('clerk_id', 'role', 'email', 'tenant')}),
    )


@admin.register(TigerBeetleToken)
class TigerBeetleTokenAdmin(admin.ModelAdmin):
    """
    Admin interface for TigerBeetle Token
    """
    list_display = ['account_type', 'token_type', 'expires_at', 'created_at', 'is_expired_display']
    list_filter = ['account_type', 'token_type', 'created_at', 'expires_at']
    readonly_fields = ['created_at', 'expires_at']
    fields = ['account_type', 'access_token', 'token_type', 'expires_in', 'scope', 'created_at', 'expires_at']
    
    def is_expired_display(self, obj):
        """Display if token is expired"""
        return obj.is_expired()
    is_expired_display.boolean = True
    is_expired_display.short_description = 'Expired'


@admin.register(Wallet)
class WalletAdmin(admin.ModelAdmin):
    """
    Admin interface for Wallet model
    """
    list_display = ['wallet_id', 'tenant_id', 'user_id', 'tb_account_id', 'status', 'created_at']
    list_filter = ['status', 'created_at']
    search_fields = ['wallet_id', 'tenant_id', 'user_id', 'tb_account_id']
    readonly_fields = ['wallet_id', 'created_at', 'updated_at']
    fields = ['wallet_id', 'tenant_id', 'user_id', 'tb_account_id', 'status', 'created_at', 'updated_at']
    ordering = ['-created_at']
