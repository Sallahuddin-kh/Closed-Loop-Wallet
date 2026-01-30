from django.db import models
import uuid


class TransferIntent(models.Model):
    """
    TransferIntent model
    Mirrors the following schema:

    create table transfer_intents (
      intent_id uuid primary key,
      tenant_id text not null,
      type text not null,                 -- cash_in, internal, cash_out, adjustment
      from_user_id text null,
      to_user_id text null,
      from_wallet_id text null,
      to_wallet_id text null,
      amount_paisa bigint not null,
      status text not null,               -- created, posted, failed
      idempotency_key text not null,
      tb_transfer_id numeric(39,0) null,
      error_code text null,
      error_message text null,
      metadata jsonb not null default '{}'::jsonb,
      created_at timestamptz not null default now(),
      updated_at timestamptz not null default now(),
      unique (tenant_id, idempotency_key)
    );

    create index transfer_intents_tenant_status_idx on transfer_intents (tenant_id, status);
    """

    TYPE_CHOICES = [
        ('cash_in', 'Cash In'),
        ('internal', 'Internal'),
        ('cash_out', 'Cash Out'),
        ('adjustment', 'Adjustment'),
    ]

    STATUS_CHOICES = [
        ('created', 'Created'),
        ('posted', 'Posted'),
        ('failed', 'Failed'),
    ]

    intent_id = models.UUIDField(
        primary_key=True,
        default=uuid.uuid4,
        editable=False,
        help_text="Transfer intent ID",
    )
    tenant_id = models.TextField(help_text="Tenant identifier (e.g. Clerk org or internal tenant id)")
    type = models.CharField(
        max_length=20,
        choices=TYPE_CHOICES,
        help_text="Transfer type: cash_in, internal, cash_out, adjustment",
    )
    from_user = models.ForeignKey(
        'User',
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='outgoing_transfer_intents',
        help_text="Source user",
    )
    to_user = models.ForeignKey(
        'User',
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='incoming_transfer_intents',
        help_text="Destination user",
    )
    from_wallet = models.ForeignKey(
        'Wallet',
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='outgoing_transfer_intents',
        help_text="Source wallet",
    )
    to_wallet = models.ForeignKey(
        'Wallet',
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='incoming_transfer_intents',
        help_text="Destination wallet",
    )
    
    amount_paisa = models.BigIntegerField(help_text="Amount in paisa (smallest currency unit)")
    status = models.CharField(
        max_length=20,
        choices=STATUS_CHOICES,
        help_text="Transfer intent status: created, posted, failed",
    )
    idempotency_key = models.TextField(help_text="Idempotency key for this transfer intent")
    tb_transfer_id = models.DecimalField(
        max_digits=39,
        decimal_places=0,
        null=True,
        blank=True,
        help_text="TigerBeetle transfer id (numeric(39,0))",
    )
    error_code = models.TextField(null=True, blank=True, help_text="Error code from TB or internal processing")
    error_message = models.TextField(null=True, blank=True, help_text="Error message from TB or internal processing")
    metadata = models.JSONField(default=dict, help_text="Arbitrary metadata as JSON")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'transfer_intents'
        verbose_name = 'Transfer Intent'
        verbose_name_plural = 'Transfer Intents'
        constraints = [
            models.UniqueConstraint(
                fields=['tenant_id', 'idempotency_key'],
                name='transfer_intents_tenant_idempotency_unique',
            ),
        ]
        indexes = [
            models.Index(
                fields=['tenant_id', 'status'],
                name='ti_tenant_status_idx',
            ),
        ]
        ordering = ['-created_at']

    def __str__(self):
        return f"TransferIntent {self.intent_id} (tenant={self.tenant_id}, type={self.type}, status={self.status})"

