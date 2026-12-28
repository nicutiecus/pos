import uuid
from django.db import models
from django.conf import settings
from django.utils.translation import gettext_lazy as _
from common.models import TenantAwareModel, Branch
from django.utils import timezone
from nanoid import generate


# 1. Add the generator function at the top of your file
def generate_receipt_id():
    # Uses a custom alphabet (No 0, O, 1, I, or lowercase letters)
    # Generates an 8-character string like "3K9XN2PA"
    return generate('23456789ABCDEFGHJKLMNPQRSTUVWXYZ', 8)

def generate_customer_id():
    return generate('23456789ABCDEFGHJKLMNPQRSTUVWXYZ', 6)

def generate_bad_debt_writeoff_reference():
    return f"BDW-{generate('23456789ABCDEFGHJKLMNPQRSTUVWXYZ', 8)}"

def generate_bad_debt_recovery_reference():
    return f"BDR-{generate('23456789ABCDEFGHJKLMNPQRSTUVWXYZ', 8)}"

def generate_shift_code():
    pass
    

class PaymentMethodChoices(models.TextChoices):
    CASH = 'Cash', _('Cash')
    TRANSFER = 'Transfer', _('Transfer')
    POS = 'POS', _('POS')
    CREDIT = 'Credit', _('Credit')

class Customer(TenantAwareModel):
    id = models.CharField(primary_key=True, max_length=50, default=generate_customer_id, editable=False)
    name = models.CharField(max_length=150, db_index=True)
    email = models.EmailField(blank=True, null=True)
    phone = models.CharField(max_length=20, null=True, blank=True)
    address = models.CharField(max_length=150, null=True, blank =True)
    credit_limit = models.DecimalField(max_digits=12, decimal_places=2, default=1000000.00)
    current_debt = models.DecimalField(max_digits=12, decimal_places=2, default=0.00)

    class Meta:
        db_table = 'customers'
    def __str__(self):
        return self.name

class CustomerLedger(TenantAwareModel):
    """
    Double-entry bookkeeping for customer credit.
    """
    class TransactionType(models.TextChoices):
        SALE = 'Sale', _('Sale')
        PAYMENT = 'Payment', _('Payment')
        RETURN = 'Return', _('Return')
        VOID_SALE = 'Void Sale', _('Void Sale')
        REVERSAL = 'Reversal',_('Reversal')
        WRITE_OFF = 'Write-Off', _('Write-Off')
        WRITE_OFF_REVERSAL = 'Write-Off Reversal', _('Write-Off Reversal')
        BAD_DEBT_RECOVERY = 'Bad Debt Recovery', _('Bad Debt Recovery')

    customer = models.ForeignKey(Customer, on_delete=models.CASCADE, related_name='ledger_entries')
    transaction_type = models.CharField(max_length=20, choices=TransactionType.choices)
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    balance_after = models.DecimalField(max_digits=12, decimal_places=2)
    reference_id = models.CharField(max_length=255, null=True, blank=True)
    notes = models.TextField(null=True, blank=True)

    branch = models.ForeignKey(
        'common.Branch', 
        on_delete=models.PROTECT, 
        null=True, 
        blank=True,
        help_text="The branch where this transaction occurred"
    )
    processed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, 
        on_delete=models.PROTECT, 
        null=True, 
        blank=True,
        help_text="The cashier who collected this debt payment"
    )

    class Meta:
        db_table = 'customer_ledger'

class SalesOrder(TenantAwareModel):
    class PaymentStatus(models.TextChoices):
        PAID = 'Paid', _('Paid')
        PARTIAL = 'Partial', _('Partial')
        PENDING = 'Pending', _('Pending')
    
    class OrderStatus(models.TextChoices):
        COMPLETED= 'Completed', _('Completed')
        VOIDED = 'Voided', _('Voided')

    id = models.CharField(primary_key=True, max_length=8, 
        default=generate_receipt_id, editable=False)
    branch = models.ForeignKey('common.Branch', on_delete=models.PROTECT)
    customer = models.ForeignKey(Customer, on_delete=models.PROTECT, null=True, blank=True)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    shift = models.ForeignKey('ShiftReport', on_delete=models.PROTECT, related_name='sales')
    discount_amount = models.DecimalField(max_digits=12, decimal_places=2, default=0.00)
    total_amount = models.DecimalField(max_digits=12, decimal_places=2)
    amount_paid = models.DecimalField(max_digits=12, decimal_places=2, default=0.00)
    payment_status = models.CharField(max_length=20, choices=PaymentStatus.choices, default=PaymentStatus.PENDING)
    customer_snapshot = models.JSONField(default=dict, blank=True, help_text=_("Snapshot of customer details at time of sale"))
    status = models.CharField(max_length=20, choices=OrderStatus.choices, default=OrderStatus.COMPLETED)
    class Meta:
        db_table = 'sales_orders'

class SaleItem(models.Model):
    order = models.ForeignKey(SalesOrder, on_delete=models.CASCADE, related_name='items')
    product = models.ForeignKey('inventory.Product', on_delete=models.PROTECT)
    batch = models.ForeignKey('inventory.InventoryBatch', on_delete=models.PROTECT)
    cost_price_at_sale = models.DecimalField(max_digits=10, decimal_places=2, default=0.00)
    
    quantity = models.DecimalField(max_digits=10, decimal_places=2)
    unit_price = models.DecimalField(max_digits=10, decimal_places=2)
    subtotal = models.DecimalField(max_digits=12, decimal_places=2)

    class Meta:
        db_table = 'sale_items'

class Payment(TenantAwareModel):
    class Transactiontype(models.TextChoices):
        SALES='Sales', _('Sales')
        DEBT_PAYMENT='Debt Payment', _('Debt Payment')
        REFUND = 'Refund', _('Refund')
        BAD_DEBT_RECOVERY = 'Bad Debt Recovery', _('Bad Debt Recovery')

    class Status(models.TextChoices):
        COMPLETED = 'Completed', _('Completed')
        PENDING = 'Pending', _('Pending')
        FAILED = 'Failed',_('Failed')
        VOIDED = 'Voided',_('Voided')

    order = models.ForeignKey(SalesOrder, on_delete=models.CASCADE, related_name='payments', null=True, blank=True)
    customer = models.ForeignKey(Customer, on_delete=models.SET_NULL, related_name='payments', null=True, blank=True)
    transaction_type= models.CharField(max_length=20, choices=Transactiontype.choices, default=Transactiontype.SALES)
    branch = models.ForeignKey('common.Branch', on_delete=models.PROTECT, null=True)
    processed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True)
    method = models.CharField(max_length=20, choices=PaymentMethodChoices.choices)
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    reference_code = models.CharField(max_length=100, null=True, blank=True)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.COMPLETED)

    class Meta:
        db_table = 'payments'




class ShiftReport(TenantAwareModel):
    class Status(models.TextChoices):
        OPEN = 'Open', 'Open'
        CLOSED = 'Closed', 'Closed'

    branch = models.ForeignKey(Branch, on_delete=models.CASCADE, related_name='shifts')
    cashier = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='shifts')
    start_time = models.DateTimeField(auto_now_add=True)
    end_time = models.DateTimeField(null=True, blank=True)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.OPEN)

    # Totals at the time of closing (Calculated by System)
    order_count = models.IntegerField(default=0)
    expected_cash = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    expected_pos = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    expected_transfer = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    total_revenue = models.DecimalField(max_digits=12, decimal_places=2, default=0)

    # Cashier declared values (Entered manually)
    declared_cash = models.DecimalField(max_digits=12, decimal_places=2, default=0, null=True, blank=True)
    variance = models.DecimalField(max_digits=12, decimal_places=2, default=0, null=True, blank=True)
    notes = models.TextField(blank=True, null=True)
    shift_code = models.CharField(max_length=100, unique=True, blank= True)

    def save(self, *args, **kwargs):
        if not self.shift_code:
            # Format: YYYYMMDD-HHMM (e.g., 20260302-0930)
            timestamp = timezone.now().strftime("%Y%m%d-%H%M")
            
            # Get the cashier's name or email prefix (e.g. 'johndoe')
            identifier = self.cashier.get_full_name().replace(" ", "").lower()
            if not identifier:
                identifier = self.cashier.email.split('@')[0].lower()
                
            # Combine them: johndoe-20260302-0930
            self.shift_code = f"{identifier}-{timestamp}"
            
        super().save(*args, **kwargs)

    def __str__(self):
        return f"Shift {self.id} - {self.cashier.email} ({self.status})"
    
class VoidRequest(TenantAwareModel):
    """Tracks a cashier's request to void an order for remote manager approval."""
    
    class StatusChoices(models.TextChoices):
        PENDING = 'Pending', 'Pending'
        APPROVED = 'Approved', 'Approved'
        REJECTED = 'Rejected', 'Rejected'

    # We use OneToOneField because an order can only have one active void request
    order = models.OneToOneField('SalesOrder', on_delete=models.CASCADE, related_name='void_request')
    
    requested_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='voids_requested')
    reason = models.TextField()
    
    status = models.CharField(max_length=20, choices=StatusChoices.choices, default=StatusChoices.PENDING, db_index=True)
    
    # The Resolution Trail
    reviewed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='voids_reviewed')
    reviewed_at = models.DateTimeField(null=True, blank=True)
    rejection_reason = models.TextField(blank=True, null=True)

    def __str__(self):
        return f"Void Request for {self.order.receipt_number} ({self.status})"


class BadDebtWriteOff(TenantAwareModel):
    """Tracks a full or partial direct write-off of a customer's debt."""

    class Status(models.TextChoices):
        ACTIVE = 'Active', 'Active'
        PARTIALLY_REVERSED = 'Partially Reversed', 'Partially Reversed'
        REVERSED = 'Reversed', 'Reversed'
        PARTIALLY_RECOVERED = 'Partially Recovered', 'Partially Recovered'
        RECOVERED = 'Recovered', 'Recovered'
        MIXED = 'Mixed', 'Mixed'

    reference_number = models.CharField(
        max_length=50,
        unique=True,
        default=generate_bad_debt_writeoff_reference,
        editable=False,
    )
    customer = models.ForeignKey(Customer, on_delete=models.PROTECT, related_name='bad_debt_writeoffs')
    branch = models.ForeignKey(
        'common.Branch',
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name='bad_debt_writeoffs',
    )
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    debt_before = models.DecimalField(max_digits=12, decimal_places=2)
    debt_after = models.DecimalField(max_digits=12, decimal_places=2)
    reason = models.TextField()
    status = models.CharField(max_length=30, choices=Status.choices, default=Status.ACTIVE, db_index=True)
    reversed_amount = models.DecimalField(max_digits=12, decimal_places=2, default=0.00)
    recovered_amount = models.DecimalField(max_digits=12, decimal_places=2, default=0.00)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name='bad_debt_writeoffs_created',
    )
    approved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name='bad_debt_writeoffs_approved',
    )
    journal_entry = models.ForeignKey(
        'accounting.JournalEntry',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='bad_debt_writeoffs',
    )

    class Meta:
        db_table = 'bad_debt_writeoffs'
        ordering = ['-created_at']
        constraints = [
            models.CheckConstraint(check=models.Q(amount__gt=0), name='bad_debt_writeoff_amount_positive'),
            models.CheckConstraint(
                check=models.Q(reversed_amount__gte=0),
                name='bad_debt_writeoff_reversed_non_negative',
            ),
            models.CheckConstraint(
                check=models.Q(recovered_amount__gte=0),
                name='bad_debt_writeoff_recovered_non_negative',
            ),
            models.CheckConstraint(
                check=models.Q(reversed_amount__lte=models.F('amount') - models.F('recovered_amount')),
                name='bad_debt_writeoff_reversed_recovered_within_amount',
            ),
        ]

    @property
    def remaining_amount(self):
        return self.amount - self.reversed_amount - self.recovered_amount

    def __str__(self):
        return f"{self.reference_number} - {self.customer.name} ({self.status})"


class BadDebtWriteOffReversal(TenantAwareModel):
    """Tracks a full or partial reversal of a bad-debt write-off."""

    write_off = models.ForeignKey(
        BadDebtWriteOff,
        on_delete=models.PROTECT,
        related_name='reversals',
    )
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    reason = models.TextField()
    branch = models.ForeignKey(
        'common.Branch',
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name='bad_debt_writeoff_reversals',
    )
    journal_entry = models.ForeignKey(
        'accounting.JournalEntry',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='bad_debt_writeoff_reversals',
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name='bad_debt_reversals_created',
    )

    class Meta:
        db_table = 'bad_debt_writeoff_reversals'
        ordering = ['-created_at']
        constraints = [
            models.CheckConstraint(check=models.Q(amount__gt=0), name='bad_debt_reversal_amount_positive'),
        ]

    def __str__(self):
        return f"Reversal of {self.write_off.reference_number} - {self.amount}"


class BadDebtRecovery(TenantAwareModel):
    """Tracks a full or partial cash recovery on previously written-off debt."""

    write_off = models.ForeignKey(
        BadDebtWriteOff,
        on_delete=models.PROTECT,
        related_name='recoveries',
    )
    customer = models.ForeignKey(
        Customer,
        on_delete=models.PROTECT,
        related_name='bad_debt_recoveries',
    )
    branch = models.ForeignKey(
        'common.Branch',
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name='bad_debt_recoveries',
    )
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    method = models.CharField(max_length=20, choices=PaymentMethodChoices.choices)
    reference_number = models.CharField(
        max_length=50,
        unique=True,
        default=generate_bad_debt_recovery_reference,
        editable=False,
    )
    notes = models.TextField(null=True, blank=True)
    payment = models.ForeignKey(
        Payment,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='bad_debt_recovery',
    )
    journal_entry = models.ForeignKey(
        'accounting.JournalEntry',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='bad_debt_recoveries',
    )
    received_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name='bad_debt_recoveries_received',
    )

    class Meta:
        db_table = 'bad_debt_recoveries'
        ordering = ['-created_at']
        constraints = [
            models.CheckConstraint(check=models.Q(amount__gt=0), name='bad_debt_recovery_amount_positive'),
        ]

    def __str__(self):
        return f"Recovery for {self.write_off.reference_number} - {self.amount}"