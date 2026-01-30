from django.db import models


class ExternalEvent(models.Model):
    """
    External event from a provider (webhooks, callbacks, etc.).
    """
    event_pk = models.BigAutoField(primary_key=True)
    tenant = models.ForeignKey(
        'Tenant',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='external_events',
        db_column='tenant_id',
        help_text="Tenant",
    )
    provider = models.TextField(help_text="Provider name (e.g. payment gateway, bank)")
    provider_event_id = models.TextField(help_text="Provider's event id (idempotency)")
    payload = models.JSONField(default=dict, help_text="Raw event payload from provider")
    processed_at = models.DateTimeField(null=True, blank=True, help_text="When the event was processed")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'external_events'
        verbose_name = 'External Event'
        verbose_name_plural = 'External Events'
        constraints = [
            models.UniqueConstraint(
                fields=['tenant', 'provider', 'provider_event_id'],
                name='ext_ev_tenant_provider_event_uniq',
            ),
        ]
