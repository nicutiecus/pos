from django.db import transaction
from django.core.exceptions import ValidationError, ObjectDoesNotExist
from django.db import IntegrityError, transaction
from django.utils import timezone
from django.db.models import Sum, Q, F, DecimalField, ExpressionWrapper
from django.db.models.functions import Coalesce
from decimal import Decimal
from .models import Account, JournalEntry, JournalEntryLine, AccountingPeriod, FinancialYear, AccountingSettings
from common.models import Branch
import logging
from datetime import timedelta




logger = logging.getLogger(__name__)

# Accounts that signal a tenant has actually started using accounting. Saving
# only COGS/Inventory mappings (or the auto-created blank settings row) does
# not count as enabled.
ACCOUNTING_ENABLED_ACCOUNT_FIELDS = (
    'default_sales_account_id',
    'default_ar_account_id',
    'default_cash_account_id',
    'default_pos_account_id',
    'default_transfer_account_id',
)

# Once every required mapping below is configured, strict mode turns on
# automatically and can no longer be turned off by the tenant.
REQUIRED_ACCOUNTING_ACCOUNT_FIELDS = (
    'default_ar_account_id',
    'default_ap_account_id',
    'default_inventory_account_id',
    'default_sales_account_id',
    'default_cash_account_id',
    'default_pos_account_id',
    'default_transfer_account_id',
    'default_discount_account_id',
    'default_cogs_account_id',
    'default_bad_debt_expense_account_id',
    'default_retained_earnings_account_id',
)

OPENING_BALANCE_REFERENCE = 'OPENING-BALANCE'


def are_required_accounting_mappings_complete(settings) -> bool:
    if settings is None:
        return False
    return all(getattr(settings, field, None) for field in REQUIRED_ACCOUNTING_ACCOUNT_FIELDS)


def is_strict_mode_locked_for_settings(settings) -> bool:
    """Strict mode is locked if it is on or all required mappings are complete."""
    if settings is None:
        return False
    return bool(getattr(settings, 'accounting_strict_mode', False)) or are_required_accounting_mappings_complete(settings)


def ensure_strict_mode_lock(settings):
    """Persist strict mode ON once every required account mapping is complete."""
    if settings is not None and are_required_accounting_mappings_complete(settings) and not settings.accounting_strict_mode:
        settings.accounting_strict_mode = True
        settings.save(update_fields=['accounting_strict_mode', 'updated_at'])
    return settings


def is_strict_mode_locked(tenant) -> bool:
    try:
        settings = tenant.accounting_settings
    except ObjectDoesNotExist:
        return False
    return is_strict_mode_locked_for_settings(settings)


def is_accounting_strict_mode(tenant) -> bool:
    """Per-tenant strict switch. Auto-engages and locks once setup is complete."""
    return is_strict_mode_locked(tenant)


def is_accounting_enabled(tenant) -> bool:
    """Returns True once the tenant has mapped at least one core operating account."""
    try:
        settings = tenant.accounting_settings
    except ObjectDoesNotExist:
        return False
    return any(getattr(settings, field) for field in ACCOUNTING_ENABLED_ACCOUNT_FIELDS)


def get_opening_balance_journal_entry(tenant):
    return JournalEntry.objects.filter(
        tenant=tenant,
        reference_id=OPENING_BALANCE_REFERENCE,
    ).order_by('id').first()


def is_opening_balance_posted(tenant) -> bool:
    return get_opening_balance_journal_entry(tenant) is not None


def _customer_ar_reference_ids(*, tenant, customer=None):
    """Reference ids of operational documents that can carry customer AR lines."""
    from sales.models import SalesOrder, Payment, BadDebtWriteOff
    from returns.models import ReturnOrder

    order_qs = SalesOrder.objects.filter(tenant=tenant, customer__isnull=False)
    if customer is not None:
        order_qs = order_qs.filter(customer=customer)
    order_ids = list(order_qs.values_list('id', flat=True))

    refs = set(order_ids)
    refs.update(f"VOID-{order_id}" for order_id in order_ids)

    payment_qs = Payment.objects.filter(tenant=tenant, customer__isnull=False).exclude(
        reference_code__isnull=True
    ).exclude(reference_code='')
    if customer is not None:
        payment_qs = payment_qs.filter(customer=customer)
    refs.update(payment_qs.values_list('reference_code', flat=True))

    writeoff_qs = BadDebtWriteOff.objects.filter(tenant=tenant)
    if customer is not None:
        writeoff_qs = writeoff_qs.filter(customer=customer)
    refs.update(writeoff_qs.values_list('reference_number', flat=True))

    return_qs = ReturnOrder.objects.filter(tenant=tenant, original_order__customer__isnull=False)
    if customer is not None:
        return_qs = return_qs.filter(original_order__customer=customer)
    refs.update(f"RET-{return_id}" for return_id in return_qs.values_list('id', flat=True))

    return refs


def _sum_ar_lines(*, tenant, reference_ids):
    if not reference_ids:
        return Decimal('0.00')
    try:
        settings = tenant.accounting_settings
    except ObjectDoesNotExist:
        return Decimal('0.00')
    if not settings.default_ar_account_id:
        return Decimal('0.00')
    totals = JournalEntryLine.objects.filter(
        journal_entry__tenant=tenant,
        journal_entry__reference_id__in=reference_ids,
        account_id=settings.default_ar_account_id,
    ).aggregate(
        debit=Coalesce(Sum('debit'), Decimal('0.00')),
        credit=Coalesce(Sum('credit'), Decimal('0.00')),
    )
    return (totals['debit'] or Decimal('0.00')) - (totals['credit'] or Decimal('0.00'))


def get_customer_posted_receivable(*, tenant, customer):
    """AR amount in the GL attributable to this customer's posted transactions."""
    refs = _customer_ar_reference_ids(tenant=tenant, customer=customer)
    return _sum_ar_lines(tenant=tenant, reference_ids=refs)


def _quantize_money(value):
    return Decimal(value or '0.00').quantize(Decimal('0.01'))


def _account_gl_balance(*, tenant, account_id, debit_normal=True):
    """Net General Ledger balance for an account (debit-normal or credit-normal)."""
    if not account_id:
        return Decimal('0.00')
    totals = JournalEntryLine.objects.filter(
        journal_entry__tenant=tenant,
        account_id=account_id,
    ).aggregate(
        debit=Coalesce(Sum('debit'), Decimal('0.00')),
        credit=Coalesce(Sum('credit'), Decimal('0.00')),
    )
    debit = totals['debit'] or Decimal('0.00')
    credit = totals['credit'] or Decimal('0.00')
    return (debit - credit) if debit_normal else (credit - debit)


def get_opening_balance_preview(*, tenant):
    """
    Computes the gap between operational subledgers and the General Ledger.

    Opening balances are only needed when these differ:
    - Customer Accounts Receivable vs GL Accounts Receivable
    - Stock on hand vs GL Inventory Asset
    - Supplier debt vs GL Accounts Payable
    """
    from sales.selectors import get_total_customer_ledger_debt
    from inventory.models import Supplier, InventoryBatch

    try:
        settings = tenant.accounting_settings
    except ObjectDoesNotExist:
        settings = None

    customer_debt = get_total_customer_ledger_debt(tenant=tenant)
    supplier_debt = Supplier.objects.filter(tenant=tenant).aggregate(
        total=Coalesce(Sum('current_debt'), Decimal('0.00'))
    )['total'] or Decimal('0.00')

    value_expression = ExpressionWrapper(
        F('quantity_on_hand') * F('cost_price_at_receipt'),
        output_field=DecimalField(max_digits=18, decimal_places=2),
    )
    inventory_value = InventoryBatch.objects.filter(
        tenant=tenant,
        quantity_on_hand__gt=0,
    ).aggregate(
        total=Coalesce(Sum(value_expression), Decimal('0.00'))
    )['total'] or Decimal('0.00')

    gl_customer_receivable = _account_gl_balance(
        tenant=tenant,
        account_id=getattr(settings, 'default_ar_account_id', None),
        debit_normal=True,
    )
    gl_inventory = _account_gl_balance(
        tenant=tenant,
        account_id=getattr(settings, 'default_inventory_account_id', None),
        debit_normal=True,
    )
    gl_accounts_payable = _account_gl_balance(
        tenant=tenant,
        account_id=getattr(settings, 'default_ap_account_id', None),
        debit_normal=False,
    )

    opening_ar = _quantize_money(max(customer_debt - gl_customer_receivable, Decimal('0.00')))
    opening_inventory = _quantize_money(max(inventory_value - gl_inventory, Decimal('0.00')))
    opening_ap = _quantize_money(max(supplier_debt - gl_accounts_payable, Decimal('0.00')))
    equity = _quantize_money(opening_ar + opening_inventory - opening_ap)

    reconciliation_warnings = []
    if gl_customer_receivable > customer_debt:
        reconciliation_warnings.append(
            f"General Ledger Accounts Receivable is higher than the customer ledger debt by "
            f"₦{_quantize_money(gl_customer_receivable - customer_debt):,.2f}."
        )
    if gl_inventory > inventory_value:
        reconciliation_warnings.append(
            f"General Ledger Inventory is higher than the stock on hand value by "
            f"₦{_quantize_money(gl_inventory - inventory_value):,.2f}."
        )
    if gl_accounts_payable > supplier_debt:
        reconciliation_warnings.append(
            f"General Ledger Accounts Payable is higher than supplier debt by "
            f"₦{_quantize_money(gl_accounts_payable - supplier_debt):,.2f}."
        )

    # ------------------------------------------------------------------
    # Detailed breakdown so the tenant can see exactly what goes into
    # opening balances (customers, stock, suppliers, recent sales).
    # ------------------------------------------------------------------
    from sales.models import Customer, SalesOrder, Payment, CustomerLedger, BadDebtWriteOff
    from sales.selectors import annotate_customer_ledger_debt
    from returns.models import ReturnOrder
    from inventory.models import Supplier, InventoryBatch

    # Per-customer ledger debt and per-customer AR already posted to the GL.
    customer_rows = list(
        annotate_customer_ledger_debt(Customer.objects.filter(tenant=tenant))
        .filter(ledger_debt__gt=0)
        .order_by('-ledger_debt')
    )
    ref_to_customer = {}
    for order_id, customer_id in SalesOrder.objects.filter(
        tenant=tenant, customer__isnull=False
    ).values_list('id', 'customer_id'):
        ref_to_customer[str(order_id)] = customer_id
        ref_to_customer[f"VOID-{order_id}"] = customer_id
    for ref, customer_id in Payment.objects.filter(
        tenant=tenant, customer__isnull=False
    ).exclude(reference_code__isnull=True).exclude(reference_code='').values_list(
        'reference_code', 'customer_id'
    ):
        ref_to_customer[str(ref)] = customer_id
    for ref, customer_id in BadDebtWriteOff.objects.filter(tenant=tenant).values_list(
        'reference_number', 'customer_id'
    ):
        ref_to_customer[str(ref)] = customer_id
    for return_id, customer_id in ReturnOrder.objects.filter(
        tenant=tenant, original_order__customer__isnull=False
    ).values_list('id', 'original_order__customer_id'):
        ref_to_customer[f"RET-{return_id}"] = customer_id

    posted_by_customer = {}
    if settings and settings.default_ar_account_id and ref_to_customer:
        ar_line_rows = (
            JournalEntryLine.objects.filter(
                journal_entry__tenant=tenant,
                journal_entry__reference_id__in=list(ref_to_customer.keys()),
                account_id=settings.default_ar_account_id,
            )
            .values('journal_entry__reference_id')
            .annotate(debit=Coalesce(Sum('debit'), Decimal('0.00')), credit=Coalesce(Sum('credit'), Decimal('0.00')))
        )
        for row in ar_line_rows:
            customer_id = ref_to_customer.get(row['journal_entry__reference_id'])
            if not customer_id:
                continue
            posted_by_customer[customer_id] = posted_by_customer.get(customer_id, Decimal('0.00')) + (
                (row['debit'] or Decimal('0.00')) - (row['credit'] or Decimal('0.00'))
            )

    customer_breakdown = []
    for customer in customer_rows:
        debt = _quantize_money(customer.ledger_debt)
        posted = _quantize_money(posted_by_customer.get(customer.id, Decimal('0.00')))
        customer_breakdown.append({
            'customer_id': customer.id,
            'customer_name': customer.name,
            'phone': customer.phone or '',
            'ledger_debt': debt,
            'posted_receivable': posted,
            'opening_amount': _quantize_money(max(debt - posted, Decimal('0.00'))),
        })

    # Inventory breakdown grouped by product.
    inventory_map = {}
    for batch in InventoryBatch.objects.filter(
        tenant=tenant, quantity_on_hand__gt=0
    ).select_related('product'):
        product = batch.product
        row = inventory_map.setdefault(product.id, {
            'product_id': product.id,
            'product_name': product.name,
            'sku': product.sku,
            'quantity': Decimal('0.00'),
            'value': Decimal('0.00'),
        })
        row['quantity'] += batch.quantity_on_hand
        row['value'] += batch.quantity_on_hand * batch.cost_price_at_receipt
    inventory_breakdown = [
        {
            **row,
            'quantity': _quantize_money(row['quantity']),
            'value': _quantize_money(row['value']),
        }
        for row in inventory_map.values()
    ]
    inventory_breakdown.sort(key=lambda item: item['value'], reverse=True)

    supplier_breakdown = [
        {
            'supplier_id': supplier.id,
            'supplier_name': supplier.name,
            'phone': supplier.phone or '',
            'current_debt': _quantize_money(supplier.current_debt),
        }
        for supplier in Supplier.objects.filter(tenant=tenant, current_debt__gt=0).order_by('-current_debt')
    ]

    has_gap = opening_ar != 0 or opening_inventory != 0 or opening_ap != 0
    opening_entry = get_opening_balance_journal_entry(tenant)

    if opening_entry is not None:
        status = 'posted'
    elif has_gap:
        status = 'required'
    else:
        status = 'not_required'

    return {
        'accounts_receivable': _quantize_money(opening_ar),
        'inventory': _quantize_money(opening_inventory),
        'accounts_payable': _quantize_money(opening_ap),
        'equity': _quantize_money(equity),
        'customer_debt_total': _quantize_money(customer_debt),
        'supplier_debt_total': _quantize_money(supplier_debt),
        'posted_customer_receivable': _quantize_money(gl_customer_receivable),
        'gl_inventory': _quantize_money(gl_inventory),
        'gl_accounts_payable': _quantize_money(gl_accounts_payable),
        'customer_breakdown': customer_breakdown,
        'inventory_breakdown': inventory_breakdown,
        'supplier_breakdown': supplier_breakdown,
        'reconciliation_warnings': reconciliation_warnings,
        'status': status,
        'opening_balance_posted': opening_entry is not None,
        'journal_entry_id': opening_entry.id if opening_entry else None,
        'posting_date': opening_entry.date.isoformat() if opening_entry else None,
    }


def get_opening_balance_status(tenant):
    """Preview plus the checks needed to decide whether opening balances can post."""
    preview = get_opening_balance_preview(tenant=tenant)
    try:
        settings = tenant.accounting_settings
    except ObjectDoesNotExist:
        settings = None

    missing = []
    if preview['accounts_receivable'] > 0 and not (settings and settings.default_ar_account):
        missing.append("Accounts Receivable")
    if preview['inventory'] > 0 and not (settings and settings.default_inventory_account):
        missing.append("Inventory Asset")
    if preview['accounts_payable'] > 0 and not (settings and settings.default_ap_account):
        missing.append("Accounts Payable")
    if preview['equity'] != 0 and not (settings and settings.default_retained_earnings_account):
        missing.append("Retained Earnings")

    has_balances = preview['status'] == 'required'

    return {
        **preview,
        'accounting_enabled': is_accounting_enabled(tenant),
        'sales_revenue_account_missing': not (settings and settings.default_sales_account),
        'missing_accounts': missing,
        'has_balances': has_balances,
        'can_post': (
            not preview['opening_balance_posted']
            and has_balances
            and not missing
        ),
    }


@transaction.atomic
def post_opening_balance_service(*, user, posting_date=None, equity_account_id=None):
    """
    Posts the go-forward opening balances (AR, AP, Inventory) so existing
    operational balances are represented in the GL before accounting is used.
    """
    admin_roles = ['Admin', 'Super_Admin', 'Tenant_Admin']
    if getattr(user, 'role', '') not in admin_roles and not getattr(user, 'is_superuser', False):
        raise ValidationError("You do not have permission to post opening balances.")

    tenant = user.tenant
    # Serialize concurrent posting attempts so only one OPENING-BALANCE entry
    # can ever be created for a tenant.
    AccountingSettings.objects.select_for_update().filter(tenant=tenant).first()
    if is_opening_balance_posted(tenant):
        raise ValidationError("Opening balances have already been posted for this tenant.")

    preview = get_opening_balance_preview(tenant=tenant)
    ar = preview['accounts_receivable']
    inventory = preview['inventory']
    ap = preview['accounts_payable']
    equity = preview['equity']

    if ar == 0 and inventory == 0 and ap == 0:
        raise ValidationError(
            "No opening balances are needed. Your customer ledger, stock value, and "
            "supplier balances already match the General Ledger."
        )

    try:
        settings = tenant.accounting_settings
    except ObjectDoesNotExist:
        raise ValidationError("Accounting settings are not initialized for this tenant.")

    missing = []
    if ar > 0 and not settings.default_ar_account:
        missing.append("Accounts Receivable")
    if inventory > 0 and not settings.default_inventory_account:
        missing.append("Inventory Asset")
    if ap > 0 and not settings.default_ap_account:
        missing.append("Accounts Payable")
    if missing:
        raise ValidationError(
            "Opening balances could not be posted because these accounts are not set up: "
            f"{', '.join(missing)}. Complete Accounting Settings first."
        )

    equity_account = None
    if equity != 0:
        if equity_account_id:
            equity_account = Account.objects.filter(
                id=equity_account_id,
                tenant=tenant,
                account_type='Equity',
            ).first()
            if not equity_account:
                raise ValidationError("Select a valid Equity account for the opening balance difference.")
        else:
            equity_account = settings.default_retained_earnings_account
            if not equity_account:
                raise ValidationError(
                    "Map a Retained Earnings account in Accounting Settings (or select an equity account) "
                    "before posting opening balances."
                )

    if not posting_date:
        posting_date = timezone.now().date()

    lines_data = []
    if ar > 0:
        lines_data.append({'account': settings.default_ar_account, 'debit': ar, 'credit': Decimal('0.00')})
    if inventory > 0:
        lines_data.append({'account': settings.default_inventory_account, 'debit': inventory, 'credit': Decimal('0.00')})
    if ap > 0:
        lines_data.append({'account': settings.default_ap_account, 'debit': Decimal('0.00'), 'credit': ap})
    if equity > 0:
        lines_data.append({'account': equity_account, 'debit': Decimal('0.00'), 'credit': equity})
    elif equity < 0:
        lines_data.append({'account': equity_account, 'debit': abs(equity), 'credit': Decimal('0.00')})

    if not lines_data:
        raise ValidationError("There are no opening balances to post.")

    journal_entry = record_journal_entry(
        tenant=tenant,
        branch=None,
        reference_id=OPENING_BALANCE_REFERENCE,
        description="Opening Balances",
        lines_data=lines_data,
        posting_date=posting_date,
    )
    # Transient summary used by the API response/toast (the gaps become zero
    # once the entry is posted, so the UI needs the amounts that were posted).
    journal_entry.opening_balance_summary = {
        'accounts_receivable': _quantize_money(ar),
        'inventory': _quantize_money(inventory),
        'accounts_payable': _quantize_money(ap),
        'equity': _quantize_money(abs(equity)),
        'equity_side': 'credit' if equity >= 0 else 'debit',
        'posting_date': posting_date.isoformat(),
    }
    return journal_entry


def create_account_service(
    *,
    user,
    name: str,
    code: str,
    account_type: str,
    account_sub_type: str,
    description: str = "",
    is_active: bool = True,
    is_non_deductible: bool=False,
) -> Account:
    """
    Creates a new General Ledger account for the tenant's Chart of Accounts.
    """
    # 1. Authorization
    admin_roles = ['Admin', 'Super_Admin', 'Tenant_Admin']
    if user.role not in admin_roles:
        raise ValidationError("You do not have permission to create GL accounts.")

    # 2. Type Validation
    # Assuming your Account model uses standard Django TextChoices for account_type
    valid_types = [choice[0] for choice in Account.AccountType.choices]
    if account_type not in valid_types:
        raise ValidationError(f"Invalid account type. Must be one of: {', '.join(valid_types)}")

    # 3. Tenant-Level Uniqueness Checks
    if Account.objects.filter(tenant=user.tenant, code=code).exists():
        raise ValidationError(f"An account with code '{code}' already exists in your Chart of Accounts.")

    if Account.objects.filter(tenant=user.tenant, name__iexact=name).exists():
        raise ValidationError(f"An account named '{name}' already exists in your Chart of Accounts.")

    # 4. Model Instantiation & Validation
    account = Account(
        tenant=user.tenant,
        name=name.strip(),
        code=code.strip(),
        account_type=account_type,
        account_sub_type= account_sub_type,
        description=description.strip(),
        is_active=is_active,
        is_non_deductible=is_non_deductible
    )
    
    try:
        account.full_clean()
        account.save()
    except IntegrityError:
        # Fallback for race conditions bypassing the .exists() check
        raise ValidationError("Database integrity error. Ensure the account code and name are unique.")
        
    return account


def update_account_service(
    *,
    user,
    account_id: int,
    **data
) -> Account:
    """
    Updates an existing General Ledger account while enforcing tenant boundaries and uniqueness.
    """
    admin_roles = ['Admin', 'Super_Admin', 'Tenant_Admin']
    if user.role not in admin_roles:
        raise ValidationError("You do not have permission to update GL accounts.")

    try:
        # Strict tenant boundary check
        account = Account.objects.get(id=account_id, tenant=user.tenant)
    except Account.DoesNotExist:
        raise ValidationError("Account not found or you do not have permission to access it.")

    # Validate uniqueness if code is being updated
    if 'code' in data and data['code'] != account.code:
        if Account.objects.filter(tenant=user.tenant, code=data['code']).exists():
            raise ValidationError(f"An account with code '{data['code']}' already exists.")

    # Validate uniqueness if name is being updated
    if 'name' in data and data['name'].strip().lower() != account.name.lower():
        if Account.objects.filter(tenant=user.tenant, name__iexact=data['name'].strip()).exists():
            raise ValidationError(f"An account named '{data['name']}' already exists.")

    # Apply updates dynamically
    for field, value in data.items():
        if isinstance(value, str):
            value = value.strip()
        setattr(account, field, value)
    
    try:
        account.full_clean()
        account.save()
    except IntegrityError:
        raise ValidationError("Database integrity error during update.")
        
    return account


@transaction.atomic
def record_journal_entry(*, tenant, branch=None, reference_id=None, description: str, lines_data: list, posting_date =None, is_closing_entry: bool = False):
    """
    Records a balanced journal entry.
    lines_data expected format:
    [
        {'account': Account_Instance, 'debit': 5000, 'credit': 0},
        {'account': Account_Instance, 'debit': 0, 'credit': 5000},
    ]
    """
    if not posting_date:
        posting_date = timezone.now().date()

    # 2. Strict Period Locking Validation
    period = AccountingPeriod.objects.filter(
        tenant=tenant,
        start_date__lte=posting_date,
        end_date__gte=posting_date
    ).first()

    if not period:
        raise ValidationError(f"No financial period is configured for the date {posting_date}. Please set up your Financial Year.")
    
    if period.status == AccountingPeriod.Status.CLOSED:
        raise ValidationError(f"The accounting period '{period.name}' is closed. You cannot post transactions to a closed period.")
    total_debit = Decimal('0.00')
    total_credit = Decimal('0.00')

    for line in lines_data:
        total_debit += Decimal(str(line.get('debit', '0.00')))
        total_credit += Decimal(str(line.get('credit', '0.00')))

    # Strict Double-Entry Validation
    if total_debit != total_credit:
        raise ValidationError(f"Journal entry must balance. Debits: {total_debit}, Credits: {total_credit}")

    if total_debit == 0:
        raise ValidationError("Journal entry must have a non-zero value.")

    # Create the Header
    journal_entry = JournalEntry.objects.create(
        tenant=tenant,
        branch=branch,
        reference_id=reference_id,
        description=description,
        date=posting_date,
        period=period,
        is_closing_entry=is_closing_entry
    )

    # Create the Lines
    for line in lines_data:
        debit_val = Decimal(str(line.get('debit', '0.00')))
        credit_val = Decimal(str(line.get('credit', '0.00')))
        
        # Optimization: Don't write zero-value lines to the DB
        if debit_val > 0 or credit_val > 0:
            JournalEntryLine.objects.create(
                journal_entry=journal_entry,
                account=line['account'],
                debit=debit_val,
                credit=credit_val
            )

    return journal_entry


def _sale_payment_account(settings, method):
    if method == 'Cash':
        return settings.default_cash_account
    if method == 'POS':
        return settings.default_pos_account
    if method == 'Transfer':
        return settings.default_transfer_account
    return None


def get_sale_accounting_status(*, tenant, payment_methods=None, has_credit=False, has_discount=False):
    """Classifies missing sale mappings into blocking (revenue/AR/cash) vs COGS-only."""
    if not is_accounting_enabled(tenant):
        return {
            'accounting_enabled': False,
            'ready': True,
            'blocking': False,
            'missing_accounts': [],
            'optional_missing_accounts': [],
            'warning': None,
            'error': None,
        }

    settings = tenant.accounting_settings
    required_missing = []
    optional_missing = []

    if not settings.default_sales_account:
        required_missing.append("Sales Revenue")
    if has_discount and not settings.default_discount_account:
        required_missing.append("Sales Discount")

    for method in sorted(set(payment_methods or [])):
        if method in ('Cash', 'POS', 'Transfer'):
            if not _sale_payment_account(settings, method):
                required_missing.append(f"{method} Payment")
        else:
            required_missing.append(f"{method} Payment")

    if has_credit and not settings.default_ar_account:
        required_missing.append("Accounts Receivable")

    if not settings.default_cogs_account:
        optional_missing.append("Cost of Goods Sold")
    if not settings.default_inventory_account:
        optional_missing.append("Inventory Asset")

    required_missing = sorted(set(required_missing))
    optional_missing = sorted(set(optional_missing))
    missing_accounts = required_missing + optional_missing

    if required_missing:
        message = (
            "Accounting is enabled, but these accounts are not set up: "
            f"{', '.join(required_missing)}. Ask an admin to complete "
            "Accounting Settings before recording this sale."
        )
        strict = is_accounting_strict_mode(tenant)
        warning = None if strict else (
            "This sale can still be completed, but it will not be posted to your "
            "accounting records because these accounts are not set up: "
            f"{', '.join(required_missing)}. Your books will not be balanced until "
            "they are set up. Ask an admin to complete Accounting Settings."
        )
        return {
            'accounting_enabled': True,
            'ready': False,
            'blocking': strict,
            'missing_accounts': missing_accounts,
            'optional_missing_accounts': optional_missing,
            'warning': warning,
            'error': message if strict else None,
        }

    if optional_missing:
        warning = (
            "This sale will be posted to accounting, but Cost of Goods Sold / Inventory "
            "will not be updated because these accounts are not set up: "
            f"{', '.join(optional_missing)}. You can continue, but your books may not "
            "be balanced until they are configured."
        )
        return {
            'accounting_enabled': True,
            'ready': False,
            'blocking': False,
            'missing_accounts': missing_accounts,
            'optional_missing_accounts': optional_missing,
            'warning': warning,
            'error': None,
        }

    return {
        'accounting_enabled': True,
        'ready': True,
        'blocking': False,
        'missing_accounts': [],
        'optional_missing_accounts': [],
        'warning': None,
        'error': None,
    }


def get_sale_accounting_missing_accounts(*, tenant, payment_methods=None, has_credit=False, has_discount=False):
    """Backwards-compatible helper: list of all missing mappings for a sale."""
    status = get_sale_accounting_status(
        tenant=tenant,
        payment_methods=payment_methods,
        has_credit=has_credit,
        has_discount=has_discount,
    )
    return status['missing_accounts']


def record_sale_accounting(*, tenant, branch, order, payments: list, debt_amount: Decimal, total_cost_of_sales: Decimal, posting_date=None):
    """
    Translates a SalesOrder into balanced journal entries.
    Handles Gross Revenue, Discounts (Contra-Revenue), Receivables, Payments, and COGS.

    Soft rollout behaviour:
    - Accounting not enabled: no journal entry, no warning (sale proceeds normally).
    - Accounting enabled, revenue/AR/payment mappings missing: sale still succeeds
      and the journal is skipped with a warning (never locks POS out).
    - Accounting enabled, only COGS/Inventory missing: the revenue/AR/payment journal
      IS posted (so AR can never drift) and COGS is skipped with a warning.
    """
    if not is_accounting_enabled(tenant):
        return {"success": False, "accounting_enabled": False}

    settings = tenant.accounting_settings

    if not posting_date:
        posting_date = timezone.now().date()

    journal_lines = []
    required_missing = []
    optional_missing = []

    # Calculate Gross Revenue (Net Total + Discount)
    gross_revenue = order.total_amount + order.discount_amount

    if not settings.default_sales_account:
        required_missing.append("Sales Revenue")
    else:
        journal_lines.append({'account': settings.default_sales_account, 'debit': Decimal('0.00'), 'credit': gross_revenue})

    # 2. Debit Sales Discounts (Contra-Revenue)
    if order.discount_amount > 0:
        if not settings.default_discount_account:
            required_missing.append("Sales Discount")
        else:
            journal_lines.append({'account': settings.default_discount_account, 'debit': order.discount_amount, 'credit': Decimal('0.00')})

    # 3. Debit Payments (Cash, POS, Transfer)
    for payment_data in payments:
        amount = Decimal(str(payment_data['amount']))
        method = payment_data['method']

        if amount > 0:
            payment_account = _sale_payment_account(settings, method)
            if not payment_account:
                required_missing.append(f"{method} Payment")
            else:
                journal_lines.append({'account': payment_account, 'debit': amount, 'credit': Decimal('0.00')})

    # 4. Debit Accounts Receivable (Credit Sales)
    if debt_amount > 0:
        if not settings.default_ar_account:
            required_missing.append("Accounts Receivable")
        else:
            journal_lines.append({'account': settings.default_ar_account, 'debit': debt_amount, 'credit': Decimal('0.00')})

    # 5. Cost of Goods Sold (Debit COGS, Credit Inventory)
    if total_cost_of_sales > 0:
        if not settings.default_cogs_account:
            optional_missing.append("Cost of Goods Sold")
        if not settings.default_inventory_account:
            optional_missing.append("Inventory Asset")

        if settings.default_cogs_account and settings.default_inventory_account:
            journal_lines.append({'account': settings.default_cogs_account, 'debit': total_cost_of_sales, 'credit': Decimal('0.00')})
            journal_lines.append({'account': settings.default_inventory_account, 'debit': Decimal('0.00'), 'credit': total_cost_of_sales})

    required_missing = sorted(set(required_missing))
    optional_missing = sorted(set(optional_missing))

    if required_missing:
        if is_accounting_strict_mode(tenant):
            raise ValidationError(
                "Accounting is enabled, but these accounts are not set up: "
                f"{', '.join(required_missing)}. Ask an admin to complete "
                "Accounting Settings before recording sales."
            )
        # Keep the cashier-facing warning short; the detailed missing accounts are
        # logged for admins and surfaced in Accounting Settings.
        warning_msg = "Sale posted, but journal entry skipped."
        logger.warning(f"Tenant {tenant.id} missing accounting configs: {required_missing}")
        return {"success": False, "accounting_enabled": True, "warning": warning_msg}

    # Execute the balanced transaction
    journal_entry = record_journal_entry(
        tenant=tenant,
        branch=branch,
        reference_id=order.id,
        description=f"Sales Order #{order.id}",
        lines_data=journal_lines,
        posting_date=posting_date
    )

    if optional_missing:
        warning = "Sale posted, but journal entry skipped."
        logger.warning(f"Tenant {tenant.id} missing COGS mappings: {optional_missing}")
        return {
            "success": True,
            "accounting_enabled": True,
            "journal_entry": journal_entry,
            "warning": warning,
        }

    return {"success": True, "accounting_enabled": True, "journal_entry": journal_entry}



def record_stock_receipt_accounting(*, tenant, branch, invoice_id: str, total_value: Decimal, debt_amount: Decimal, amount_paid: Decimal, payment_method: str, posting_date=None):
    """
    Translates a Purchase Invoice into balanced journal entries.
    Handles Inventory Assets, Accounts Payable, and Payment credits.
    """
    try:
        settings = tenant.accounting_settings
    except ObjectDoesNotExist:
        return {"success": False, "warning" :"Accounting settings are not initialized for this tenant"}

    if not posting_date:
        posting_date=timezone.now().date()
        
    journal_lines = []
    missing_accounts= []
    
    # 1. Debit Inventory (Asset increases)
    inventory_account = settings.default_inventory_account
    if not inventory_account:
        missing_accounts.append("Inventory Account")
    else:  
        journal_lines.append({'account': inventory_account, 'debit': total_value, 'credit': Decimal('0.00')})
    
    # 2. Credit Accounts Payable (Liability increases for unpaid portions)
    if debt_amount > 0:
        ap_account = settings.default_ap_account
        if not ap_account:
            missing_accounts.append("Accounts Payable")
        else:            
            journal_lines.append({'account': ap_account, 'debit': Decimal('0.00'), 'credit': debt_amount})

      
    # 3. Credit Payment Account (Asset decreases for paid portions)

    method = payment_method
    if amount_paid > 0:
        payment_account = None
        if method == 'Cash':
            payment_account = settings.default_cash_account
        elif method == 'POS':
            payment_account = settings.default_pos_account
        elif method == 'Transfer':
            payment_account = settings.default_transfer_account
        else:
            raise ValidationError(f"Unknown payment method: {payment_method}")

        if not payment_account:
            missing_accounts.append(f"{method} Account")
        else:         
            journal_lines.append({'account': payment_account, 'debit': Decimal('0.00'), 'credit': amount_paid})

    
    if missing_accounts:
        warning_msg = f"Sale recorded, but journal entry skipped. Missing account mappings: {', '.join(set(missing_accounts))}."
        logger.warning(f"Tenant {tenant.id} missing accounting configs: {missing_accounts}")
        return {"success": False, "warning": warning_msg}

    
    record_journal_entry(
        tenant=tenant,
        branch=branch,
        reference_id=invoice_id,
        description=f"Stock Received - Invoice #{invoice_id}",
        lines_data=journal_lines,
        posting_date=posting_date
    )

def record_stock_removal_accounting(*, tenant, branch, reference_id: str, loss_value: Decimal, reason: str):
    """
    Records the financial loss of inventory being removed or damaged.
    """
    if loss_value <= 0:
        return

    try:
        settings = tenant.accounting_settings
    except ObjectDoesNotExist:
        return {"success": False, "warning" :"Accounting settings are not initialized for this tenant"}

    missing_accounts= []

    inventory_account = settings.default_inventory_account
    if not settings.default_inventory_account:
        missing_accounts.append("Inventory Account")

    loss_account = settings.default_inventory_loss_account
    if not settings.default_inventory_loss_account:
        missing_accounts.append("Inventory Loss Account")
    
    
    if missing_accounts:
        warning_msg = f"Sale recorded, but journal entry skipped. Missing account mappings: {', '.join(set(missing_accounts))}."
        logger.warning(f"Tenant {tenant.id} missing accounting configs: {missing_accounts}")
        return {"success": False, "warning": warning_msg}
        
    record_journal_entry(
        tenant=tenant,
        branch=branch,
        reference_id=reference_id,
        description=f"Stock Removal: {reason}",
        lines_data=[
            {'account': loss_account, 'debit': loss_value, 'credit': Decimal('0.00')},
            {'account': inventory_account, 'debit': Decimal('0.00'), 'credit': loss_value},
        ]
    )


def record_supplier_payment_accounting(*, tenant, branch, payment_reference: str, amount: Decimal, payment_method: str,
                                       posting_date=None):
    """
    Translates a supplier debt payment into a balanced journal entry.
    Debits Accounts Payable and Credits the respective Payment Account (Cash/Bank).
    """
    try:
        settings = tenant.accounting_settings
    except ObjectDoesNotExist:
        return {"success": False, "warning" :"Accounting settings are not initialized for this tenant"}

    if not posting_date:
        posting_date=timezone.now().date()
        
    journal_lines = []
    missing_accounts =[]
    
    # 1. Debit Accounts Payable (Liability decreases)
    ap_account = settings.default_ap_account
    if not ap_account:
        missing_accounts.append("Accounts Payable")
    else:
        journal_lines.append({'account': ap_account, 'debit': amount, 'credit': Decimal('0.00')})
    
    # 2. Credit Payment Account (Asset decreases)
    method =payment_method
    payment_account = None
    if method == 'Cash':
        payment_account = settings.default_cash_account
    elif method == 'POS':
        payment_account = settings.default_pos_account
    elif method == 'Transfer':
        payment_account = settings.default_transfer_account
    else:
        raise ValidationError(f"Unknown payment method: {payment_method}")

    if not payment_account:
        missing_accounts.append(f"{method} Account")
    else:    
        journal_lines.append({'account': payment_account, 'debit': Decimal('0.00'), 'credit': amount})

    if missing_accounts:
        warning_msg = f"Sale recorded, but journal entry skipped. Missing account mappings: {', '.join(set(missing_accounts))}."
        logger.warning(f"Tenant {tenant.id} missing accounting configs: {missing_accounts}")
        return {"success": False, "warning": warning_msg}
    
    record_journal_entry(
        tenant=tenant,
        branch=branch,
        reference_id=payment_reference,
        description=f"Supplier Debt Payment - Ref #{payment_reference}",
        lines_data=journal_lines,
        posting_date=posting_date
    )


def record_transfer_initiation_accounting(*, tenant, source_branch, transfer_id: str, total_value: Decimal, posting_date=None):
    """
    Records the financial movement of stock from the source branch into transit.
    """
    try:
            settings = tenant.accounting_settings
    except ObjectDoesNotExist:
            return {"success": False, "warning" :"Accounting settings are not initialized for this tenant"}

    if total_value <= 0:
        return

    if not posting_date:
        posting_date=timezone.now().date()
        
    missing_accounts = []
    transit_account = settings.default_inventory_in_transit_account
    if not transit_account:
        missing_accounts.append("Inventory In Transit")
    
    inventory_account = settings.default_inventory_account
    if not settings.default_inventory_account:
        missing_accounts.append("Inventory Account")
    

    if missing_accounts:
        warning_msg = f"Sale recorded, but journal entry skipped. Missing account mappings: {', '.join(set(missing_accounts))}."
        logger.warning(f"Tenant {tenant.id} missing accounting configs: {missing_accounts}")
        return {"success": False, "warning": warning_msg}
    
    record_journal_entry(
        tenant=tenant,
        branch=source_branch,
        reference_id=f"TRF-INIT-{transfer_id}",
        description=f"Stock Transfer Initiated - Ref #{transfer_id}",
        lines_data=[
            {'account': transit_account, 'debit': total_value, 'credit': Decimal('0.00')},
            {'account': inventory_account, 'debit': Decimal('0.00'), 'credit': total_value},
        ],
        posting_date=posting_date
    )

def record_transfer_acceptance_accounting(*, tenant, dest_branch, transfer_id: str, total_value: Decimal, posting_date=None):
    """
    Records the financial arrival of stock at the destination branch.
    """
    if total_value <= 0:
        return
    try:
        settings = tenant.accounting_settings
    except ObjectDoesNotExist:
        return {"success": False, "warning" :"Accounting settings are not initialized for this tenant"}

    if not posting_date:
        posting_date=timezone.now().date()
        
    missing_accounts=[]

    inventory_account = settings.default_inventory_account 
    if not settings.default_inventory_account:
        missing_accounts.append("Inventory Account")
    
    transit_account = settings.default_inventory_in_transit_account
    if not settings.default_inventory_in_transit_account:
        missing_accounts.append("Inventory In Transit Account")


    
    if missing_accounts:
        warning_msg = f"Sale recorded, but journal entry skipped. Missing account mappings: {', '.join(set(missing_accounts))}."
        logger.warning(f"Tenant {tenant.id} missing accounting configs: {missing_accounts}")
        return {"success": False, "warning": warning_msg}
    
    
    record_journal_entry(
        tenant=tenant,
        branch=dest_branch,
        reference_id=f"TRF-ACC-{transfer_id}",
        description=f"Stock Transfer Accepted - Ref #{transfer_id}",
        lines_data=[
            {'account': inventory_account, 'debit': total_value, 'credit': Decimal('0.00')},
            {'account': transit_account, 'debit': Decimal('0.00'), 'credit': total_value},
        ],
        posting_date=posting_date
    )

def record_transfer_rejection_accounting(*, tenant, source_branch, transfer_id: str, total_value: Decimal, posting_date=None):
    """
    Records the financial return of rejected stock back to the source branch.
    """
    if total_value <= 0:
        return

    try:
        settings = tenant.accounting_settings
    except ObjectDoesNotExist:
        return {"success": False, "warning" :"Accounting settings are not initialized for this tenant"}

    if not posting_date:
            posting_date=timezone.now().date()
        
    missing_accounts=[]

    if not settings.default_inventory_account:
        missing_accounts.append("Inventory Account")
    else:
        inventory_account = settings.default_inventory_account

    if not settings.default_inventory_in_transit_account:
        missing_accounts.append("Inventory In Transit")
    else:
        transit_account = settings.default_inventory_in_transit_account

    
    if missing_accounts:
        warning_msg = f"Sale recorded, but journal entry skipped. Missing account mappings: {', '.join(set(missing_accounts))}."
        logger.warning(f"Tenant {tenant.id} missing accounting configs: {missing_accounts}")
        return {"success": False, "warning": warning_msg}
    
    
    record_journal_entry(
        tenant=tenant,
        branch=source_branch,
        reference_id=f"TRF-REJ-{transfer_id}",
        description=f"Stock Transfer Rejected & Returned - Ref #{transfer_id}",
        lines_data=[
            {'account': inventory_account, 'debit': total_value, 'credit': Decimal('0.00')},
            {'account': transit_account, 'debit': Decimal('0.00'), 'credit': total_value},
        ],
        posting_date=posting_date
    )


def record_customer_debt_payment_accounting(*, tenant, branch, payment_reference: str, 
                                            amount: Decimal, payment_method: str, posting_date=None,
                                            customer=None):
    """
    Translates a customer debt payment into a balanced journal entry.
    Debits the Payment Account (Cash/Bank) and Credits Accounts Receivable.
    """
    if not is_accounting_enabled(tenant):
        return {"success": False, "accounting_enabled": False}

    try:
        settings = tenant.accounting_settings
    except ObjectDoesNotExist:
        return {"success": False, "accounting_enabled": False}
    if not posting_date:
        posting_date=timezone.now().date()
    
    journal_lines = []
    missing_accounts = []

    # 1. Debit Payment Account (Asset increases)
    method = payment_method

    payment_account = None
    if method == 'Cash':
        payment_account = settings.default_cash_account
    elif method == 'POS':
        payment_account = settings.default_pos_account
    elif method == 'Transfer':
        payment_account = settings.default_transfer_account
    else:
        raise ValidationError(f"Unknown payment method: {payment_method}")

    if not payment_account:
        missing_accounts.append(f"{method} Account")
    else:
        journal_lines.append({'account': payment_account, 'debit': amount, 'credit': Decimal('0.00')})

    # 2. Credit Accounts Receivable (Asset decreases)
    if not settings.default_ar_account:
        missing_accounts.append("Accounts Receivable")
    else:
        ar_account = settings.default_ar_account
        journal_lines.append({'account': ar_account, 'debit': Decimal('0.00'), 'credit': amount})

    
    if missing_accounts:
        if is_accounting_strict_mode(tenant):
            raise ValidationError(
                "Accounting is enabled, but these accounts are not set up: "
                f"{', '.join(sorted(set(missing_accounts)))}. Ask an admin to complete "
                "Accounting Settings before recording debt payments."
            )
        warning_msg = "Payment recorded, but journal entry skipped."
        logger.warning(f"Tenant {tenant.id} missing accounting configs: {missing_accounts}")
        return {"success": False, "warning": warning_msg}

    # The payment credits Accounts Receivable. If the customer's old debt was
    # never posted to the GL and opening balances are not posted yet, posting
    # this payment would push GL receivables negative for that customer.
    if customer is not None and not is_opening_balance_posted(tenant):
        posted_receivable = get_customer_posted_receivable(tenant=tenant, customer=customer)
        if posted_receivable < amount:
            not_in_gl_msg = (
                "This customer's debt is not in the General Ledger yet because the original "
                "sale(s) were recorded before accounting was fully set up. Posting this payment "
                "to accounting would make Accounts Receivable negative for this customer. "
                "Ask a Tenant Admin to post opening balances in Accounting Settings first."
            )
            if is_accounting_strict_mode(tenant):
                raise ValidationError(not_in_gl_msg)
            logger.warning(f"Tenant {tenant.id} customer {customer.id} debt not in GL: {not_in_gl_msg}")
            return {
                "success": False,
                "warning": "Payment recorded, but journal entry skipped.",
            }

    record_journal_entry(
        tenant=tenant,
        branch=branch,
        reference_id=payment_reference,
        description=f"Customer Debt Payment - Ref #{payment_reference}",
        lines_data=journal_lines,
        posting_date=posting_date
    )
    return {"success": True}


def record_void_sale_accounting(*, tenant, branch, order, payments: list, debt_amount: Decimal, 
                                total_cost_of_sales: Decimal, posting_date=None):
    """
    Reverses the financial impact of a sales order.
    Debits Revenue, Credits Payments/Receivables, and reverses COGS.
    """
    if not is_accounting_enabled(tenant):
        return {"success": False, "accounting_enabled": False}
    try:
        settings = tenant.accounting_settings
    except ObjectDoesNotExist:
        return {"success": False, "accounting_enabled": False}

    if not posting_date:
        posting_date=timezone.now().date()
    
    journal_lines = []
    missing_accounts = []
    
    # Calculate Original Gross Revenue
    gross_revenue = order.total_amount + order.discount_amount
    
    # 1. Debit Sales Revenue (Reverse Gross)
    if not settings.default_sales_account:
        missing_accounts.append("Sales Revenue")
    else:
        revenue_account = settings.default_sales_account
        journal_lines.append({'account': revenue_account, 'debit': gross_revenue, 'credit': Decimal('0.00')})

    # 2. Credit Sales Discounts (Reverse Contra-Revenue)
    if order.discount_amount > 0:
        if not settings.default_discount_account:
            missing_accounts.append("Discount Account")
        else:
            discount_account = settings.default_discount_account
            journal_lines.append({'account': discount_account, 'debit': Decimal('0.00'), 'credit': order.discount_amount})

    # 3. Credit Payments (Reverse Cash, POS, Transfer)
    for payment in payments:
        amount = Decimal(str(payment.amount))
        method = payment.method

        payment_account = None

        if amount > 0:
            if method == 'Cash':
                payment_account = settings.default_cash_account
            elif method == 'POS':
                payment_account = settings.default_pos_account
            elif method == 'Transfer':
                payment_account = settings.default_transfer_account
            else:
                raise ValidationError(f"Unknown payment method: {method}")

            if not payment_account:
                missing_accounts.append(f"{method} Account")
            else:   
                journal_lines.append({'account': payment_account, 'debit': Decimal('0.00'), 'credit': amount})

    # 4. Credit Accounts Receivable (Reverse Credit Sales)
    if debt_amount > 0:
        ar_account = settings.default_ar_account
        if not ar_account:
            missing_accounts.append("Accounts receivable")
        else:
            journal_lines.append({'account': ar_account, 'debit': Decimal('0.00'), 'credit': debt_amount})

    # 5. Reverse Cost of Goods Sold (Debit Inventory, Credit COGS)
    if total_cost_of_sales > 0:
        cogs_account= settings.default_cogs_account
        inventory_account = settings.default_inventory_account
        if not cogs_account:
            missing_accounts.append("Cost of Goods Sold")

        
        if not settings.default_inventory_account:
            missing_accounts.append("Inventory account")
        

        if cogs_account and inventory_account:
            journal_lines.append({'account': inventory_account, 'debit': total_cost_of_sales, 'credit': Decimal('0.00')})
            journal_lines.append({'account': cogs_account, 'debit': Decimal('0.00'), 'credit': total_cost_of_sales})
    
    if missing_accounts:
        if is_accounting_strict_mode(tenant):
            raise ValidationError(
                "This sale was posted to accounting, but it cannot be voided because these "
                f"accounts are not set up: {', '.join(sorted(set(missing_accounts)))}. "
                "Ask an admin to complete Accounting Settings before voiding this sale."
            )
        warning_msg = f"Sale recorded, but journal entry skipped. Missing account mappings: {', '.join(set(missing_accounts))}."
        logger.warning(f"Tenant {tenant.id} missing accounting configs: {missing_accounts}")
        return {"success": False, "warning": warning_msg}
    # Execute the balanced transaction reversal
    record_journal_entry(
        tenant=tenant,
        branch=branch,
        reference_id=f"VOID-{order.id}",
        description=f"Voided Sales Order #{order.id}",
        lines_data=journal_lines,
        posting_date=posting_date
    )


def record_expense_accounting(
    *, 
    tenant, 
    branch, 
    expense_id: str, 
    amount: Decimal, 
    expense_account: Account,
    payment_method: str, 
    description: str,
    posting_date=None
):
    """
    Translates a mapped expense into a balanced journal entry.
    """
    try:
        settings = tenant.accounting_settings
    except ObjectDoesNotExist:
        return {"success": False, "warning": "Accounting settings are not initialized for this tenant"}
    if not posting_date:
        posting_date=timezone.now().date()
    journal_lines = []
    missing_accounts = []
    
    # 1. Debit the Specific Mapped Expense Account
    journal_lines.append({'account': expense_account, 'debit': amount, 'credit': Decimal('0.00')})

    method = payment_method
    # 2. Credit the Payment Account (Asset decreases)
    payment_account = None

    if method == 'Cash':
        payment_account = settings.default_cash_account
    elif method == 'POS':
        payment_account = settings.default_pos_account
    elif method == 'Transfer':
        payment_account = settings.default_transfer_account
    else:
        raise ValidationError(f"Unknown payment method: {payment_method}")

    if not payment_account:
        missing_accounts.append(f"{method} Account")
    else:
        journal_lines.append({'account': payment_account, 'debit': Decimal('0.00'), 'credit': amount})

    if missing_accounts:
        warning_msg = f"Sale recorded, but journal entry skipped. Missing account mappings: {', '.join(set(missing_accounts))}."
        logger.warning(f"Tenant {tenant.id} missing accounting configs: {missing_accounts}")
        return {"success": False, "warning": warning_msg}

    record_journal_entry(
        tenant=tenant,
        branch=branch,
        reference_id=f"EXP-{expense_id}",
        description=f"Expense: {description}",
        lines_data=journal_lines,
        posting_date=posting_date
    )


@transaction.atomic
def create_manual_journal_entry(*, user, reference_id: str = None, description: str, branch_id=None, lines: list, posting_date=None):
    """
    Validates and constructs a manual journal entry from API data.
    """
    branch = None
    if branch_id:
        try:
            branch = Branch.objects.get(id=branch_id, tenant=user.tenant)
        except Branch.DoesNotExist:
            raise ValidationError("Branch not found or you lack permission to access it.")

    if not posting_date:
        posting_date=timezone.now().date()

    lines_data = []
    for line in lines:
        try:
            account = Account.objects.get(id=line['account_id'], tenant=user.tenant)
        except Account.DoesNotExist:
            raise ValidationError(f"Account ID {line['account_id']} not found in your Chart of Accounts.")
        
        lines_data.append({
            'account': account,
            'debit': line.get('debit', 0),
            'credit': line.get('credit', 0)
        })

    # Leverages the existing validation and insertion logic
    return record_journal_entry(
        tenant=user.tenant,
        branch=branch,
        reference_id=reference_id,
        description=description,
        lines_data=lines_data,
        posting_date=posting_date
    )

@transaction.atomic
def reverse_journal_entry_service(*, user, journal_entry_id: int):
    """
    Creates a new journal entry that exactly reverses a previous one by swapping debits/credits.
    """
    try:
        original_entry = JournalEntry.objects.prefetch_related('lines').get(
            id=journal_entry_id, 
            tenant=user.tenant
        )
    except JournalEntry.DoesNotExist:
        raise ValidationError("Original journal entry not found.")

    new_description = f"Reversal of Entry #{original_entry.id}: {original_entry.description}"

    lines_data = []
    for line in original_entry.lines.all():
        lines_data.append({
            'account': line.account,
            'debit': line.credit,  # Swap
            'credit': line.debit   # Swap
        })

    return record_journal_entry(
        tenant=user.tenant,
        branch=original_entry.branch,
        reference_id=original_entry.reference_id,
        description=new_description,
        lines_data=lines_data
    )


@transaction.atomic
def reverse_debt_payment_journal_service(*, tenant, payment, user, reason: str = ""):
    """
    Handles the strict double-entry General Ledger reversal for a voided debt payment.
    Finds the original journal entry and processes the Debits/Credits reversal.
    """
    refs = [r for r in [payment.reference_code, str(payment.id)] if r]
    original_journal = (
        JournalEntry.objects.filter(
            tenant=tenant,
            reference_id__in=refs,
            description__startswith="Customer Debt Payment",
        )
        .order_by("id")
        .first()
    )
    if not original_journal:
        logger.warning(f"No original GL journal entry found for reversed payment {payment.id} ({payment.reference_code})")
        return None

    return reverse_journal_entry_service(
        user=user,
        journal_entry_id=original_journal.id,
    )


@transaction.atomic
def perform_year_end_close_service(*, user, financial_year_id: int):
    """
    Zeroes out all Revenue and Expense accounts for the given financial year,
    posts the net income to Retained Earnings, and locks the periods.
    """
    # 1. Fetch and Lock the Financial Year
    fy = FinancialYear.objects.select_for_update().get(id=financial_year_id, tenant=user.tenant)
    
    if fy.is_closed:
        raise ValidationError(f"Financial year '{fy.name}' is already closed.")
        
    settings = getattr(user.tenant, 'accounting_settings', None)
    if not settings or not settings.default_retained_earnings_account:
        raise ValidationError("A Default Retained Earnings account must be configured in Accounting Settings before performing a year-end close.")
        
    retained_earnings_account = settings.default_retained_earnings_account

    # 2. Fetch P&L Accounts (Revenues and Expenses)
    pl_accounts = Account.objects.filter(
        tenant=user.tenant, 
        account_type__in=['Revenue', 'Expense']
    )
    
    # 3. Calculate the net balance of each P&L account strictly within this Financial Year
    lines_filter = Q(
        journalentryline__journal_entry__date__gte=fy.start_date,
        journalentryline__journal_entry__date__lte=fy.end_date,
        journalentryline__journal_entry__tenant=user.tenant
    )
    
    account_balances = pl_accounts.annotate(
        total_debit=Coalesce(Sum('journalentryline__debit', filter=lines_filter), Decimal('0.00')),
        total_credit=Coalesce(Sum('journalentryline__credit', filter=lines_filter), Decimal('0.00'))
    )
    
    closing_lines = []
    net_income = Decimal('0.00')
    
    # 4. Generate Reversing Lines
    for acc in account_balances:
        # Standardize balance (Credit - Debit). 
        # Positive = Net Credit (typical for Revenue). Negative = Net Debit (typical for Expense).
        balance = acc.total_credit - acc.total_debit 
        
        if balance == Decimal('0.00'):
            continue
            
        net_income += balance
        
        if balance > 0:
            # To zero out a Credit balance, we Debit it
            closing_lines.append({
                'account': acc,
                'debit': balance,
                'credit': Decimal('0.00')
            })
        elif balance < 0:
            # To zero out a Debit balance, we Credit it
            closing_lines.append({
                'account': acc,
                'debit': Decimal('0.00'),
                'credit': abs(balance)
            })
            
    if not closing_lines:
        raise ValidationError("No revenue or expense transactions were found for this financial year.")
        
    # 5. Post the Net Offset to Retained Earnings
    if net_income > 0:
        # Profit: Credit Retained Earnings
        closing_lines.append({
            'account': retained_earnings_account,
            'debit': Decimal('0.00'),
            'credit': net_income
        })
    elif net_income < 0:
        # Loss: Debit Retained Earnings
        closing_lines.append({
            'account': retained_earnings_account,
            'debit': abs(net_income),
            'credit': Decimal('0.00')
        })
        
    # 6. Record the Closing Journal Entry
    # This must run while the final period is still open
    closing_entry = record_journal_entry(
        tenant=user.tenant,
        description=f"Year-End Close for {fy.name}",
        lines_data=closing_lines,
        posting_date=fy.end_date,
        is_closing_entry=True
    )
    
    # 7. Lock the Financial Year and all related periods
    fy.is_closed = True
    fy.save(update_fields=['is_closed'])
    
    fy.periods.update(status=AccountingPeriod.Status.CLOSED)
    
    return closing_entry



@transaction.atomic
def create_financial_year_service(*, user, name: str, start_date, end_date):
    """
    Creates a new Financial Year and automatically generates its monthly Accounting Periods.
    """
    if FinancialYear.objects.filter(tenant=user.tenant, name__iexact=name).exists():
        raise ValidationError(f"A financial year named '{name}' already exists.")
    
    if start_date >= end_date:
        raise ValidationError("Start date must be before the end date.")

    # 1. Create the Parent Year
    fy = FinancialYear.objects.create(
        tenant=user.tenant,
        name=name.strip(),
        start_date=start_date,
        end_date=end_date,
        is_closed=False
    )

    # 2. Auto-generate the Monthly Periods
    current_date = start_date
    while current_date <= end_date:
        # Calculate the last day of the current month
        if current_date.month == 12:
            next_month = current_date.replace(year=current_date.year + 1, month=1, day=1)
        else:
            next_month = current_date.replace(month=current_date.month + 1, day=1)
        
        period_end = next_month - timedelta(days=1)
        
        # Cap the final period if the FY end date is mid-month
        if period_end > end_date:
            period_end = end_date

        period_name = current_date.strftime("%B %Y")  # e.g., "January 2026"
        
        AccountingPeriod.objects.create(
            tenant=user.tenant,
            financial_year=fy,
            name=period_name,
            start_date=current_date,
            end_date=period_end,
            status=AccountingPeriod.Status.OPEN
        )

        current_date = next_month

    return fy


def update_accounting_period_status(*, user, period_id: int, status: str):
    """Locks or unlocks a specific accounting period."""
    period = AccountingPeriod.objects.select_related('financial_year').filter(
        id=period_id, 
        tenant=user.tenant
    ).first()
    
    if not period:
        raise ValidationError("Accounting period not found.")
    
    if period.financial_year.is_closed:
        raise ValidationError("Cannot modify periods belonging to a closed financial year.")

    period.status = status
    period.save(update_fields=['status'])
    return period

def record_return_accounting(
    *, 
    tenant, 
    branch, 
    return_order, 
    debt_forgiven_amount: Decimal, 
    cash_refund_amount: Decimal, 
    refund_method: str,
    posting_date = None
):
    """
    Translates a ReturnOrder into a balanced journal entry.
    Debits Revenue, Credits Cash/Receivables, and reverses COGS.
    Restocked items Debit Inventory, Defective items Debit Inventory Loss.
    """
    if not is_accounting_enabled(tenant):
        return {"success": False, "accounting_enabled": False}
    try:
        settings = tenant.accounting_settings
    except ObjectDoesNotExist:
        return {"success": False, "accounting_enabled": False}

    journal_lines = []
    missing_accounts = []

    
    total_refund = debt_forgiven_amount + cash_refund_amount

    # 1. Debit Sales Revenue (Reverse Revenue)
    if total_refund > 0:
        if not settings.default_sales_account:
            missing_accounts.append("Sales Revenue")
        else:
            journal_lines.append({
                'account': settings.default_sales_account, 
                'debit': total_refund, 
                'credit': Decimal('0.00')
            })

    # 2. Credit Accounts Receivable (Reverse Customer Debt)
    if debt_forgiven_amount > 0:
        if not settings.default_ar_account:
            missing_accounts.append("Accounts Receivable")
        else:
            journal_lines.append({
                'account': settings.default_ar_account, 
                'debit': Decimal('0.00'), 
                'credit': debt_forgiven_amount
            })

    # 3. Credit Payment Account (Cash Outflow)
    if cash_refund_amount > 0:
        payment_account = None
        if refund_method == 'Cash':
            payment_account = settings.default_cash_account
        elif refund_method == 'POS':
            payment_account = settings.default_pos_account
        elif refund_method == 'Transfer':
            payment_account = settings.default_transfer_account

        if not payment_account:
            missing_accounts.append(f"{refund_method} Account")
        else:
            journal_lines.append({
                'account': payment_account, 
                'debit': Decimal('0.00'), 
                'credit': cash_refund_amount
            })

    # 4. Handle COGS, Inventory Assets, and Inventory Loss
    total_cogs_reversal = Decimal('0.00')
    total_restock_value = Decimal('0.00')
    total_loss_value = Decimal('0.00')

    # Calculate exact COGS reversal per item
    for return_item in return_order.items.all():
        item_cogs = return_item.quantity_returned * return_item.original_item.cost_price_at_sale
        total_cogs_reversal += item_cogs

        condition = str(return_item.condition).strip().lower() if return_item.condition else ""

        if condition == 'restockable':
            total_restock_value += item_cogs
        else: 
            total_loss_value += item_cogs

    # Credit COGS (Reverse the Cost of Sale)
    if total_cogs_reversal > 0:
        if not settings.default_cogs_account:
            missing_accounts.append("Cost of Goods Sold")
        else:
            journal_lines.append({
                'account': settings.default_cogs_account, 
                'debit': Decimal('0.00'), 
                'credit': total_cogs_reversal
            })

    # Debit Inventory Asset (Restore Restocked Goods)
    if total_restock_value > 0:
        if not settings.default_inventory_account:
            missing_accounts.append("Inventory Asset")
        else:
            journal_lines.append({
                'account': settings.default_inventory_account, 
                'debit': total_restock_value, 
                'credit': Decimal('0.00')
            })

    # Debit Inventory Loss (Write off Defective Goods)
    if total_loss_value > 0:
        if not settings.default_inventory_loss_account:
            missing_accounts.append("Inventory Loss Account")
        else:
            journal_lines.append({
                'account': settings.default_inventory_loss_account, 
                'debit': total_loss_value, 
                'credit': Decimal('0.00')
            })

    # Stop if critical mappings are missing
    if missing_accounts:
        warning_msg = f"Return recorded physically, but journal entry skipped. Missing account mappings: {', '.join(set(missing_accounts))}."
        logger.warning(f"Tenant {tenant.id} missing accounting configs: {missing_accounts}")
        return {"success": False, "warning": warning_msg}

    # Execute the balanced transaction
    record_journal_entry(
        tenant=tenant,
        branch=branch,
        reference_id=f"RET-{return_order.id}",
        description=f"Sales Return for Order #{return_order.original_order.id}",
        lines_data=journal_lines,
        posting_date= posting_date
    )

    return {"success": True}


def get_bad_debt_accounting_missing_accounts(tenant):
    """Missing mappings needed to post a bad-debt write-off or reversal."""
    try:
        settings = tenant.accounting_settings
    except ObjectDoesNotExist:
        return ["Bad Debt Expense Account", "Accounts Receivable"]
    missing = []
    if not settings.default_bad_debt_expense_account:
        missing.append("Bad Debt Expense Account")
    if not settings.default_ar_account:
        missing.append("Accounts Receivable")
    return missing


def get_bad_debt_recovery_missing_accounts(tenant, method):
    try:
        settings = tenant.accounting_settings
    except ObjectDoesNotExist:
        return ["Bad Debt Recovery Account"]
    missing = []
    payment_account = None
    if method == 'Cash':
        payment_account = settings.default_cash_account
    elif method == 'POS':
        payment_account = settings.default_pos_account
    elif method == 'Transfer':
        payment_account = settings.default_transfer_account
    if not payment_account:
        missing.append(f"{method} Account")
    credit_account = settings.default_bad_debt_recovery_account or settings.default_bad_debt_expense_account
    if not credit_account:
        missing.append("Bad Debt Recovery Income or Bad Debt Expense Account")
    return missing


def get_writeoff_accounting_state(*, tenant, customer, amount):
    """
    Decides whether a bad-debt write-off can safely be posted to the GL.

    A write-off is only posted when accounting is enabled, the bad-debt mappings
    exist, AND the debt is actually backed by GL receivables (opening balances
    posted, or the customer's posted AR covers the amount). This prevents
    orphaned (unposted) sales from turning AR negative.
    """
    amount = Decimal(str(amount or '0.00'))
    if not is_accounting_enabled(tenant):
        return {
            'accounting_enabled': False,
            'can_post': False,
            'reason': 'accounting_disabled',
            'missing_accounts': [],
            'opening_balance_posted': False,
            'posted_receivable': Decimal('0.00'),
        }

    missing = get_bad_debt_accounting_missing_accounts(tenant)
    opening_posted = is_opening_balance_posted(tenant)
    posted_receivable = Decimal('0.00')
    if not opening_posted:
        posted_receivable = get_customer_posted_receivable(tenant=tenant, customer=customer)

    if missing:
        return {
            'accounting_enabled': True,
            'can_post': False,
            'reason': 'missing_accounts',
            'missing_accounts': missing,
            'opening_balance_posted': opening_posted,
            'posted_receivable': posted_receivable,
        }

    if not opening_posted and posted_receivable < amount:
        return {
            'accounting_enabled': True,
            'can_post': False,
            'reason': 'not_in_gl',
            'missing_accounts': [],
            'opening_balance_posted': opening_posted,
            'posted_receivable': posted_receivable,
        }

    return {
        'accounting_enabled': True,
        'can_post': True,
        'reason': None,
        'missing_accounts': [],
        'opening_balance_posted': opening_posted,
        'posted_receivable': posted_receivable,
    }


def _writeoff_role_action(*, user, admin_action, manager_action):
    role = getattr(user, 'role', '')
    is_admin = (
        role in ['Admin', 'Super_Admin', 'Tenant_Admin']
        or getattr(user, 'is_superuser', False)
    )
    return admin_action if is_admin else manager_action


def build_writeoff_accounting_message(*, user, state):
    """Friendly, role-aware warning for a write-off that cannot post to the GL."""
    reason = state.get('reason')
    if reason == 'missing_accounts':
        accounts = ', '.join(state.get('missing_accounts') or [])
        action = _writeoff_role_action(
            user=user,
            admin_action=f"Go to Accounting Settings and set up these accounts: {accounts}.",
            manager_action=f"Ask your Tenant Admin to set up these accounts in Accounting Settings: {accounts}.",
        )
        return (
            "Debt will be written off in the customer ledger only. No accounting entry will be posted "
            f"because these accounts are not set up: {accounts}. {action} "
            "Until then your books will not be balanced."
        )

    if reason == 'not_in_gl':
        action = _writeoff_role_action(
            user=user,
            admin_action="Post opening balances in Accounting Settings to reconcile the old debt first.",
            manager_action=(
                "Ask your Tenant Admin to post opening balances in Accounting Settings "
                "to reconcile the old debt first."
            ),
        )
        return (
            "This customer's debt is not in the General Ledger yet because the original sale(s) were "
            "recorded before accounting was fully set up. Writing it off now will only be recorded in "
            f"the customer ledger and your books will not be balanced. {action}"
        )

    return ""


def _get_bad_debt_accounting_settings(tenant):
    try:
        return tenant.accounting_settings
    except ObjectDoesNotExist:
        raise ValidationError("Accounting settings are not initialized for this tenant.")


def record_bad_debt_writeoff_accounting(*, tenant, branch, customer, amount: Decimal, reference_number: str, posting_date=None):
    """
    Records a direct bad-debt write-off:
    Debit Bad Debt Expense / Credit Accounts Receivable.
    Raises ValidationError if required account mappings are missing so the caller's
    atomic transaction rolls back cleanly.
    """
    settings = _get_bad_debt_accounting_settings(tenant)
    missing_accounts = []
    if not settings.default_bad_debt_expense_account:
        missing_accounts.append("Bad Debt Expense Account")
    if not settings.default_ar_account:
        missing_accounts.append("Accounts Receivable")
    if missing_accounts:
        raise ValidationError(
            f"Bad debt accounting is not configured. Missing account mappings: {', '.join(missing_accounts)}."
        )

    if not posting_date:
        posting_date = timezone.now().date()

    return record_journal_entry(
        tenant=tenant,
        branch=branch,
        reference_id=reference_number,
        description=f"Bad Debt Write-Off - {customer.name}",
        lines_data=[
            {'account': settings.default_bad_debt_expense_account, 'debit': amount, 'credit': Decimal('0.00')},
            {'account': settings.default_ar_account, 'debit': Decimal('0.00'), 'credit': amount},
        ],
        posting_date=posting_date,
    )


def record_bad_debt_reversal_accounting(*, tenant, branch, customer, amount: Decimal, reference_number: str, posting_date=None):
    """
    Records a reversal of a bad-debt write-off:
    Debit Accounts Receivable / Credit Bad Debt Expense.
    """
    settings = _get_bad_debt_accounting_settings(tenant)
    missing_accounts = []
    if not settings.default_bad_debt_expense_account:
        missing_accounts.append("Bad Debt Expense Account")
    if not settings.default_ar_account:
        missing_accounts.append("Accounts Receivable")
    if missing_accounts:
        raise ValidationError(
            f"Bad debt accounting is not configured. Missing account mappings: {', '.join(missing_accounts)}."
        )

    if not posting_date:
        posting_date = timezone.now().date()

    return record_journal_entry(
        tenant=tenant,
        branch=branch,
        reference_id=reference_number,
        description=f"Bad Debt Write-Off Reversal - {customer.name}",
        lines_data=[
            {'account': settings.default_ar_account, 'debit': amount, 'credit': Decimal('0.00')},
            {'account': settings.default_bad_debt_expense_account, 'debit': Decimal('0.00'), 'credit': amount},
        ],
        posting_date=posting_date,
    )


def record_bad_debt_recovery_accounting(*, tenant, branch, customer, amount: Decimal, method: str, reference_number: str, posting_date=None):
    """
    Records a cash recovery on previously written-off debt:
    Debit Cash/POS/Transfer account / Credit Bad Debt Recovery Income (or Bad Debt Expense).
    """
    settings = _get_bad_debt_accounting_settings(tenant)
    missing_accounts = []

    payment_account = None
    if method == 'Cash':
        payment_account = settings.default_cash_account
    elif method == 'POS':
        payment_account = settings.default_pos_account
    elif method == 'Transfer':
        payment_account = settings.default_transfer_account
    else:
        raise ValidationError(f"Unknown payment method: {method}")

    if not payment_account:
        missing_accounts.append(f"{method} Account")

    credit_account = settings.default_bad_debt_recovery_account or settings.default_bad_debt_expense_account
    if not credit_account:
        missing_accounts.append("Bad Debt Recovery Income or Bad Debt Expense Account")

    if missing_accounts:
        raise ValidationError(
            f"Bad debt recovery accounting is not configured. Missing account mappings: {', '.join(missing_accounts)}."
        )

    if not posting_date:
        posting_date = timezone.now().date()

    return record_journal_entry(
        tenant=tenant,
        branch=branch,
        reference_id=reference_number,
        description=f"Bad Debt Recovery - {customer.name}",
        lines_data=[
            {'account': payment_account, 'debit': amount, 'credit': Decimal('0.00')},
            {'account': credit_account, 'debit': Decimal('0.00'), 'credit': amount},
        ],
        posting_date=posting_date,
    )

@transaction.atomic
def backfill_historical_accounting_service(*, user, start_date=None, end_date=None):
    """
    NOT EXPOSED YET - intentionally not wired to any API endpoint or URL.

    Heavier full-history replay for tenants who later want past P&L/GL history.
    Replays sales orders (including voids), customer debt payments and bad-debt
    write-offs/reversals/recoveries from the operational tables, skipping any
    document that already has a journal entry.

    Do not run after opening balances have been posted, otherwise balances would
    be counted twice.
    """
    admin_roles = ['Admin', 'Super_Admin', 'Tenant_Admin']
    if getattr(user, 'role', '') not in admin_roles and not getattr(user, 'is_superuser', False):
        raise ValidationError("You do not have permission to backfill historical accounting entries.")

    tenant = user.tenant
    if is_opening_balance_posted(tenant):
        raise ValidationError(
            "Historical backfill cannot run after opening balances have been posted, "
            "otherwise balances would be counted twice."
        )
    if not is_accounting_enabled(tenant):
        raise ValidationError("Accounting is not enabled for this tenant.")

    from sales.models import (
        SalesOrder,
        Payment,
        CustomerLedger,
        BadDebtWriteOff,
        BadDebtWriteOffReversal,
        BadDebtRecovery,
    )

    def _local_date(dt):
        if timezone.is_aware(dt):
            dt = timezone.localtime(dt)
        return dt.date()

    created_entries = 0

    # 1. Sales orders and voids
    orders = SalesOrder.objects.filter(tenant=tenant).order_by('created_at', 'id')
    if start_date:
        orders = orders.filter(created_at__date__gte=start_date)
    if end_date:
        orders = orders.filter(created_at__date__lte=end_date)

    for order in orders:
        posting_date = _local_date(order.created_at)
        order_payments = list(order.payments.filter(status=Payment.Status.COMPLETED))
        ledger = CustomerLedger.objects.filter(
            tenant=tenant,
            reference_id=order.id,
            transaction_type=CustomerLedger.TransactionType.SALE,
        ).first()
        debt_amount = ledger.amount if ledger else Decimal('0.00')
        total_cost = sum(
            (item.quantity * item.cost_price_at_sale for item in order.items.all()),
            Decimal('0.00'),
        )

        sale_exists = JournalEntry.objects.filter(
            tenant=tenant,
            reference_id=order.id,
            description__startswith="Sales Order #",
        ).exists()
        if not sale_exists:
            result = record_sale_accounting(
                tenant=tenant,
                branch=order.branch,
                order=order,
                payments=[{'method': p.method, 'amount': p.amount} for p in order_payments],
                debt_amount=debt_amount,
                total_cost_of_sales=total_cost,
                posting_date=posting_date,
            )
            if result.get('journal_entry'):
                created_entries += 1

        if order.status == SalesOrder.OrderStatus.VOIDED:
            void_exists = JournalEntry.objects.filter(
                tenant=tenant,
                reference_id=f"VOID-{order.id}",
            ).exists()
            if not void_exists:
                before_count = JournalEntry.objects.filter(tenant=tenant).count()
                record_void_sale_accounting(
                    tenant=tenant,
                    branch=order.branch,
                    order=order,
                    payments=order_payments,
                    debt_amount=debt_amount,
                    total_cost_of_sales=total_cost,
                    posting_date=posting_date,
                )
                if JournalEntry.objects.filter(tenant=tenant).count() > before_count:
                    created_entries += 1

    # 2. Customer debt payments
    debt_payments = Payment.objects.filter(
        tenant=tenant,
        transaction_type=Payment.Transactiontype.DEBT_PAYMENT,
        status=Payment.Status.COMPLETED,
    ).order_by('created_at', 'id')
    if start_date:
        debt_payments = debt_payments.filter(created_at__date__gte=start_date)
    if end_date:
        debt_payments = debt_payments.filter(created_at__date__lte=end_date)

    for payment in debt_payments:
        refs = [ref for ref in [payment.reference_code, str(payment.id)] if ref]
        exists = JournalEntry.objects.filter(
            tenant=tenant,
            reference_id__in=refs,
            description__startswith="Customer Debt Payment",
        ).exists()
        if exists or not payment.reference_code:
            continue
        before_count = JournalEntry.objects.filter(tenant=tenant).count()
        record_customer_debt_payment_accounting(
            tenant=tenant,
            branch=payment.branch,
            payment_reference=payment.reference_code,
            amount=payment.amount,
            payment_method=payment.method,
            posting_date=_local_date(payment.created_at),
        )
        if JournalEntry.objects.filter(tenant=tenant).count() > before_count:
            created_entries += 1

    # 3. Bad debt write-offs, reversals and recoveries
    write_offs = BadDebtWriteOff.objects.filter(
        tenant=tenant,
        journal_entry__isnull=True,
    ).order_by('created_at', 'id')
    for write_off in write_offs:
        entry = record_bad_debt_writeoff_accounting(
            tenant=tenant,
            branch=write_off.branch,
            customer=write_off.customer,
            amount=write_off.amount,
            reference_number=write_off.reference_number,
            posting_date=_local_date(write_off.created_at),
        )
        write_off.journal_entry = entry
        write_off.save(update_fields=['journal_entry', 'updated_at'])
        created_entries += 1

    reversals = BadDebtWriteOffReversal.objects.filter(
        tenant=tenant,
        journal_entry__isnull=True,
        write_off__journal_entry__isnull=False,
    ).order_by('created_at', 'id')
    for reversal in reversals:
        entry = record_bad_debt_reversal_accounting(
            tenant=tenant,
            branch=reversal.branch or reversal.write_off.branch,
            customer=reversal.write_off.customer,
            amount=reversal.amount,
            reference_number=reversal.write_off.reference_number,
            posting_date=_local_date(reversal.created_at),
        )
        reversal.journal_entry = entry
        reversal.save(update_fields=['journal_entry', 'updated_at'])
        created_entries += 1

    recoveries = BadDebtRecovery.objects.filter(
        tenant=tenant,
        journal_entry__isnull=True,
        write_off__journal_entry__isnull=False,
    ).order_by('created_at', 'id')
    for recovery in recoveries:
        entry = record_bad_debt_recovery_accounting(
            tenant=tenant,
            branch=recovery.branch or recovery.write_off.branch,
            customer=recovery.customer,
            amount=recovery.amount,
            method=recovery.method,
            reference_number=recovery.reference_number,
            posting_date=_local_date(recovery.created_at),
        )
        recovery.journal_entry = entry
        recovery.save(update_fields=['journal_entry', 'updated_at'])
        created_entries += 1

    return {"success": True, "created_entries": created_entries}
