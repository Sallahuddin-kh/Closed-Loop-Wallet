from django.db import models
import uuid


class WalletEvent(models.Model):
    """
    Records wallet status changes (freeze/unfreeze).
    Schema (with FKs):

    create table wallet_events (
      event_id uuid primary key,
      wallet_id uuid not null references wallets(wallet_id),
      tenant_id uuid not null references tenants(id),
      user_id text not null,           -- wallet owner (denormalized from wallet)
      event_type text not null,        -- freeze | unfreeze
      reason text null,
      actor_type text not null,        -- admin | system
      actor_user_id text null,
      previous_status text not null,   -- active | frozen
      new_status text not null,        -- frozen | active
      metadata jsonb not null default '{}'::jsonb,
      created_at timestamptz not null default now()
    );
    """

    EVENT_TYPE_CHOICES = [
        ('freeze', 'Freeze'),
        ('unfreeze', 'Unfreeze'),
    ]
    ACTOR_TYPE_CHOICES = [
        ('admin', 'Admin'),
        ('system', 'System'),
    ]
    STATUS_CHOICES = [
        ('active', 'Active'),
        ('frozen', 'Frozen'),
    ]

    event_id = models.UUIDField(
        primary_key=True,
        default=uuid.uuid4,
        editable=False,
        help_text='Event ID',
    )
    wallet = models.ForeignKey(
        'Wallet',
        on_delete=models.PROTECT,
        related_name='wallet_events',
        help_text='Wallet whose status changed',
    )
    tenant = models.ForeignKey(
        'Tenant',
        on_delete=models.PROTECT,
        related_name='wallet_events',
        help_text='Tenant of the wallet',
    )
    user_id = models.TextField(help_text='Wallet owner user identifier (denormalized from wallet)')
    event_type = models.CharField(
        max_length=20,
        choices=EVENT_TYPE_CHOICES,
        help_text='freeze | unfreeze',
    )
    reason = models.TextField(null=True, blank=True, help_text='Admin-provided reason')
    actor_type = models.CharField(
        max_length=20,
        choices=ACTOR_TYPE_CHOICES,
        help_text='admin | system',
    )
    actor_user_id = models.TextField(null=True, blank=True, help_text='Clerk user id (admin), null if system')
    previous_status = models.CharField(
        max_length=20,
        choices=STATUS_CHOICES,
        help_text='Status before change',
    )
    new_status = models.CharField(
        max_length=20,
        choices=STATUS_CHOICES,
        help_text='Status after change',
    )
    metadata = models.JSONField(default=dict, blank=True, help_text='Extra data')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'wallet_events'
        verbose_name = 'Wallet event'
        verbose_name_plural = 'Wallet events'
        ordering = ['-created_at']

    def __str__(self):
        return f"WalletEvent {self.event_id} {self.event_type} wallet={self.wallet_id}"
