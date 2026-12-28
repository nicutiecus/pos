from .models import (
    SalesOrder, CustomerLedger, ShiftReport, Payment,
    BadDebtWriteOff, Customer,
)
from django.shortcuts import get_object_or_404
from django.core.exceptions import PermissionDenied
from django.db.models import Sum, Count, Q, OuterRef, Subquery, Case, When, Value, DecimalField, F
from django.db.models.functions import Coalesce
from decimal import Decimal

# Customer ledger balances are the source of truth for what a customer owes.
# Sale / Reversal / Write-Off Reversal increase debt. Payment / Return / Write-Off
# reduce it. Void Sale entries are stored with a negative amount by the void
# service, so they are summed as-is (a negative number reduces the debt).
DEBT_INCREASE_TYPES = (
    CustomerLedger.TransactionType.SALE,
    CustomerLedger.TransactionType.REVERSAL,
    CustomerLedger.TransactionType.WRITE_OFF_REVERSAL,
)
DEBT_DECREASE_TYPES = (
    CustomerLedger.TransactionType.PAYMENT,
    CustomerLedger.TransactionType.RETURN,
    CustomerLedger.TransactionType.WRITE_OFF,
)


def _debt_sum_expression(*, relation_prefix=''):
    tx = f'{relation_prefix}transaction_type'
    amount = f'{relation_prefix}amount'
    signed_amount = Case(
        When(**{f'{tx}__in': DEBT_INCREASE_TYPES}, then=F(amount)),
        When(**{f'{tx}__in': DEBT_DECREASE_TYPES}, then=-F(amount)),
        When(**{tx: CustomerLedger.TransactionType.VOID_SALE}, then=F(amount)),
        default=Value(Decimal('0.00')),
        output_field=DecimalField(max_digits=14, decimal_places=2),
    )
    return Coalesce(
        Sum(signed_amount),
        Decimal('0.00'),
        output_field=DecimalField(max_digits=14, decimal_places=2),
    )


def annotate_customer_ledger_debt(queryset):
    """Annotate a Customer queryset with ledger_debt computed from CustomerLedger."""
    return queryset.annotate(
        ledger_debt=_debt_sum_expression(relation_prefix='ledger_entries__')
    )


def get_customer_ledger_debt(*, tenant, customer_id, branch_id=None):
    """Outstanding debt for one customer (optionally one branch) from CustomerLedger."""
    query = CustomerLedger.objects.filter(tenant=tenant, customer_id=customer_id)
    if branch_id:
        query = query.filter(branch_id=branch_id)
    return query.aggregate(total=_debt_sum_expression())['total'] or Decimal('0.00')


def get_total_customer_ledger_debt(*, tenant, branch_id=None):
    """Total outstanding customer debt across a tenant (optionally one branch)."""
    query = CustomerLedger.objects.filter(tenant=tenant)
    if branch_id:
        query = query.filter(branch_id=branch_id)
    return query.aggregate(total=_debt_sum_expression())['total'] or Decimal('0.00')


def get_customer_branch_debts(*, tenant, customer_id, branch_id=None, positive_only=True):
    """Returns outstanding debt per branch from the customer ledger."""
    query = CustomerLedger.objects.filter(
        tenant=tenant,
        customer_id=customer_id,
        branch__isnull=False,
    )
    if branch_id:
        query = query.filter(branch_id=branch_id)

    rows = (
        query.values('branch_id', 'branch__name')
        .annotate(debt=_debt_sum_expression())
    )

    results = []
    for row in rows:
        debt = row['debt'] or Decimal('0.00')
        if positive_only and debt <= 0:
            continue
        results.append({
            'branch_id': row['branch_id'],
            'branch_name': row['branch__name'],
            'debt': debt,
        })

    results.sort(key=lambda item: (item['branch_name'] or '').lower())
    return results


def get_customer_branch_debt(*, tenant, customer_id, branch_id):
    """Returns outstanding debt for one customer in one branch."""
    return get_customer_ledger_debt(
        tenant=tenant,
        customer_id=customer_id,
        branch_id=branch_id,
    )


def get_customer_branch_debts_for_user(*, user, customer_id):
    customer = get_object_or_404(Customer, id=customer_id, tenant=user.tenant)
    admin_roles = ['Admin', 'Tenant_Admin', 'Super_Admin']
    branch_id = None
    if getattr(user, 'role', '') not in admin_roles and not getattr(user, 'is_superuser', False):
        branch_id = getattr(user, 'branch_id', None)
    branch_debts = get_customer_branch_debts(
        tenant=user.tenant,
        customer_id=customer_id,
        branch_id=branch_id,
        positive_only=True,
    )
    return customer, branch_debts


def get_sales_list(*, user, branch_id=None, search_term=None, ordering=None, start_date=None, end_date=None):
    """
    Fetches sales history for the tenant.
    Optionally filters by branch.
    """
    query = SalesOrder.objects.filter(tenant=user.tenant).select_related(
        'customer', 'user', 'branch'
    ).prefetch_related('payments').order_by('-created_at')


    admin_roles = ['Admin', 'Tenant_Admin', 'Super_Admin']

    if user.role not in admin_roles:
        # Non-admins: FORCE the query to only return their assigned branch
        # Even if they try to pass a different branch_id in the URL, we ignore it.
        query = query.filter(branch_id=user.branch_id)
    
    elif branch_id:
        # Admins: Can see everything, but allow them to filter by a specific branch if requested
        query = query.filter(branch_id=branch_id)
    if search_term:
        query = query.filter(
            Q(id__icontains=search_term) |
            Q(user__first_name__icontains=search_term) |
            Q(customer__name__icontains=search_term) |
            Q(user__email__icontains=search_term)
        )
    # Define exactly which fields are safe to sort by
    allowed_ordering_fields = [
        'created_at', '-created_at', 
        'total_amount', '-total_amount', 
        'customer__name', '-customer__name',
        'payment_status', '-payment_status'
    ]
    if ordering and ordering in allowed_ordering_fields:
        query = query.order_by(ordering)
    else:
        # Default fallback if no ordering is provided or an invalid one is sent
        query = query.order_by('-created_at')
    
    if start_date:
        query = query.filter(created_at__date__gte=start_date)
    if end_date:
        query = query.filter(created_at__date__lte=end_date)

    return query


def get_sale_detail(*, user, sale_id):
    """
    Fetches a single sale with security checks.
    """
    # 🔒 Security: Start with tenant isolation
    qs = SalesOrder.objects.filter(tenant=user.tenant).select_related(
        'branch', 'customer', 'user'
    ).prefetch_related(
        'items', 'items__product', 'payments' # Fetch items and payments efficiently
    )

    # 🔒 Security: If not Admin, ensure they can only see their own branch's sales
    admin_roles = ['Admin', 'Tenant_Admin', 'Super_Admin']
    if user.role not in admin_roles:
        qs = qs.filter(branch_id=user.branch_id)

    return get_object_or_404(qs, id=sale_id)



def get_customer_ledger(*, user, customer_id: str):
    customer = get_object_or_404(Customer, id=customer_id, tenant=user.tenant)

    payment_method_subquery = Payment.objects.filter(
        reference_code=OuterRef('reference_id'),
        tenant=user.tenant
    ).values('method')[:1]

    query = CustomerLedger.objects.filter(
        tenant=user.tenant,
        customer_id=customer.id
    ).select_related('processed_by', 'branch').annotate(
        payment_method= Subquery(payment_method_subquery)
    ).order_by('-created_at')
    admin_roles = ['Admin', 'Tenant_Admin', 'Super_Admin']
    is_admin = getattr(user, 'role', '') in admin_roles or getattr(user, 'is_superuser', False)

    if not is_admin:
        branch_id = getattr(user, 'branch_id', None)
        if not branch_id:
            raise PermissionDenied("You do not have a branch assigned, so you cannot view customer ledgers.")

        # A branch manager can only open the ledger of a customer who has actually
        # transacted with their branch (a purchase, payment, return, write-off, etc.).
        has_interaction = (
            SalesOrder.objects.filter(
                tenant=user.tenant,
                customer=customer,
                branch_id=branch_id,
            ).exists()
            or CustomerLedger.objects.filter(
                tenant=user.tenant,
                customer=customer,
                branch_id=branch_id,
            ).exists()
        )
        if not has_interaction:
            raise PermissionDenied(
                "This customer has no transactions with your branch, so you cannot view their ledger."
            )

        # Once access is allowed, managers only see their own branch's ledger entries.
        query = query.filter(branch_id=branch_id)
    return query

def get_current_shift_data(*, user):
    active_branch_id = getattr(user, 'branch_id', None)
    
    # 1. Find the Open Shift
    shift, created = ShiftReport.objects.get_or_create(
        tenant=user.tenant,
        cashier=user, 
        status=ShiftReport.Status.OPEN,
        defaults={'branch_id': active_branch_id}
    )

    # 2. Count New Sales Orders
    order_count = SalesOrder.objects.filter(
        tenant=user.tenant,
        user=user,
        created_at__gte=shift.start_time
    ).count()

    # 3. Aggregate NEW SALES Payment
# 2. Count New Sales Orders
    order_count = SalesOrder.objects.filter(
        tenant=user.tenant, user=user, created_at__gte=shift.start_time
    ).count()

    # 3. 🚀 Aggregate ALL Payments in one single query
    payments = Payment.objects.filter(
        tenant=user.tenant,
        processed_by=user,
        created_at__gte=shift.start_time
    ).aggregate(
        # The ultimate drawer totals (Sales + Debt)
        expected_cash=Coalesce(Sum('amount', filter=Q(method='Cash')), Decimal('0.00')),
        expected_pos=Coalesce(Sum('amount', filter=Q(method='POS')), Decimal('0.00')),
        expected_transfer=Coalesce(Sum('amount', filter=Q(method='Transfer')), Decimal('0.00')),
        total_revenue=Coalesce(Sum('amount'), Decimal('0.00')),
        
        # Breakdown values for the UI
        new_sales_cash=Coalesce(Sum('amount', filter=Q(method='Cash', transaction_type='Sales')), Decimal('0.00')),
        debt_recovery_cash=Coalesce(Sum('amount', filter=Q(method='Cash', transaction_type='Debt Payment')), Decimal('0.00')),
        bad_debt_recovery_cash=Coalesce(Sum('amount', filter=Q(method='Cash', transaction_type='Bad Debt Recovery')), Decimal('0.00')),
        total_refunds_issued=Coalesce(Sum('amount', filter=Q(transaction_type='Refund')), Decimal('0.00')),
        
    )
   
    # 6. Return the EXACT JSON dictionary your frontend expects
    return {
        "shift_id": shift.shift_code, # ✅ Restored! Frontend will now find this to close the shift.
        "start_time": shift.start_time.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "cashier_name": user.get_full_name() or user.email,
        "order_count": order_count or 0,
        "expected_cash": payments['expected_cash'] or Decimal('0.00'),
        "expected_pos": payments['expected_pos'] or Decimal('0.00'),
        "expected_transfer": payments['expected_transfer'] or Decimal('0.00'),
        "total_revenue": payments['total_revenue'] or Decimal('0.00'),
        "refunds_issued": payments['total_refunds_issued'] or Decimal('0.00'),
        
        # We can still pass the breakdown safely just in case the UI wants to show it
        "breakdown": {
            "new_sales_cash": payments['new_sales_cash'],
            "debt_recovery_cash": payments['debt_recovery_cash'],
            "bad_debt_recovery_cash": payments['bad_debt_recovery_cash'],
        }
    }



def get_shift_reports(*, user, branch_id=None, status='Closed', search_term=None):
    """
    Fetches shift reports based on status.
    Cashiers only see their own shifts. Admins see all or filter by branch.
    """
    # Base query
    query = ShiftReport.objects.filter(
        tenant=user.tenant,
        status=status
    ).select_related('cashier', 'branch').order_by('-start_time')

    # Security: Isolate data based on role
    admin_roles = ['Admin', 'Tenant_Admin', 'Super_Admin']
    
    if getattr(user, 'role', '') not in admin_roles and not user.is_superuser:
        # Standard staff/cashiers only see their own shift history
        query = query.filter(cashier=user)
    elif branch_id:
        # Admins can filter down to a specific branch's shifts
        query = query.filter(branch_id=branch_id)
    
    if search_term:
        query = query.filter(
            Q(shift_code__icontains=search_term) |
            Q(cashier__first_name__icontains=search_term) |
            Q(cashier__last_name__icontains=search_term) |
            Q(cashier__email__icontains=search_term)
        )

    return query




def get_shift_report_detail(*, user, shift_id):
    """
    Fetches a specific shift report by its ID or shift_code.
    Enforces role-based security so cashiers can't snoop on other registers.
    """
    query = ShiftReport.objects.filter(
        tenant=user.tenant
    ).select_related('cashier', 'branch')

    # Security: Isolate data based on role
    admin_roles = ['Admin', 'Tenant_Admin', 'Super_Admin']
    
    if getattr(user, 'role', '') not in admin_roles and not user.is_superuser:
        # Cashiers can only view their own shifts
        query = query.filter(cashier=user)

    
    # Fetch by the database ID (or change to shift_code if your frontend uses that in the URL)
    return get_object_or_404(query, id=shift_id)


def get_open_shift_reports(*, user, branch_id=None, status='Open', search_term=None):
    """
    Fetches shift reports based on status.
    Cashiers only see their own shifts. Admins see all or filter by branch.
    """
    # Base query
    query = ShiftReport.objects.filter(
        tenant=user.tenant,
        status=status
    ).select_related('cashier', 'branch').order_by('-start_time')

    # Security: Isolate data based on role
    admin_roles = ['Admin', 'Tenant_Admin', 'Super_Admin']
    
    if getattr(user, 'role', '') not in admin_roles and not user.is_superuser:
        # Standard staff/cashiers only see their own shift history
        query = query.filter(cashier=user)
    elif branch_id:
        # Admins can filter down to a specific branch's shifts
        query = query.filter(branch_id=branch_id)
    
    if search_term:
        query = query.filter(
            Q(shift_code__icontains=search_term) |
            Q(cashier__first_name__icontains=search_term) |
            Q(cashier__last_name__icontains=search_term) |
            Q(cashier__email__icontains=search_term)
        )

    return query


def get_sales_payments_list(*, user, branch_id=None, search_term=None, ordering=None, start_date=None, end_date=None):
    """
    Fetches sales payment history for the tenant.
    Optionally filters by branch.
    """
    query = Payment.objects.filter(tenant=user.tenant).select_related(
        'customer', 'order', 'branch', 'processed_by'
    ).order_by('-created_at')


    admin_roles = ['Admin', 'Tenant_Admin', 'Super_Admin']

    if user.role not in admin_roles:
        # Non-admins: FORCE the query to only return their assigned branch
        # Even if they try to pass a different branch_id in the URL, we ignore it.
        query = query.filter(branch_id=user.branch_id)
    
    elif branch_id:
        # Admins: Can see everything, but allow them to filter by a specific branch if requested
        query = query.filter(branch_id=branch_id)
    if search_term:
        query = query.filter(
            Q(id__icontains=search_term) |
            Q(customer__name__icontains=search_term) 
        )
    # Define exactly which fields are safe to sort by
    allowed_ordering_fields = [
        'created_at', '-created_at', 
        'amount', '-amount', 
        'customer__name', '-customer__name',
    
    ]
    if ordering and ordering in allowed_ordering_fields:
        query = query.order_by(ordering)
    else:
        # Default fallback if no ordering is provided or an invalid one is sent
        query = query.order_by('-created_at')

    if start_date:
        query = query.filter(created_at__date__gte=start_date)
    if end_date:
        query = query.filter(created_at__date__lte=end_date)

    allowed_ordering_fields = [
        'created_at', '-created_at', 
        'amount', '-amount', 
        'customer__name', '-customer__name',
    ]
    
    if ordering and ordering in allowed_ordering_fields:
        query = query.order_by(ordering)
    else:
        query = query.order_by('-created_at')

    return query


def get_bad_debt_writeoffs(
    *,
    user,
    branch_id=None,
    status=None,
    customer_id=None,
    start_date=None,
    end_date=None,
    search_term=None,
):
    """
    Returns bad-debt write-offs for the tenant with optional filters.
    Non-admin users are restricted to their assigned branch.
    """
    query = BadDebtWriteOff.objects.filter(tenant=user.tenant).select_related(
        'customer', 'branch', 'created_by', 'approved_by', 'journal_entry'
    ).prefetch_related('reversals', 'recoveries').order_by('-created_at')

    admin_roles = ['Admin', 'Tenant_Admin', 'Super_Admin']
    if getattr(user, 'role', '') not in admin_roles and not getattr(user, 'is_superuser', False):
        query = query.filter(branch_id=user.branch_id)
    elif branch_id:
        query = query.filter(branch_id=branch_id)

    if status:
        query = query.filter(status=status)
    if customer_id:
        query = query.filter(customer_id=customer_id)
    if start_date:
        query = query.filter(created_at__date__gte=start_date)
    if end_date:
        query = query.filter(created_at__date__lte=end_date)
    if search_term:
        query = query.filter(
            Q(reference_number__icontains=search_term) |
            Q(customer__name__icontains=search_term) |
            Q(customer__phone__icontains=search_term) |
            Q(reason__icontains=search_term)
        )

    return query


def get_bad_debt_writeoff_detail(*, user, write_off_id):
    """
    Fetches a single write-off with reversal and recovery history, enforcing tenant
    and branch isolation.
    """
    query = BadDebtWriteOff.objects.filter(tenant=user.tenant).select_related(
        'customer', 'branch', 'created_by', 'approved_by', 'journal_entry'
    ).prefetch_related(
        'reversals', 'reversals__branch', 'reversals__created_by', 'reversals__journal_entry',
        'recoveries', 'recoveries__branch', 'recoveries__received_by', 'recoveries__journal_entry',
    )

    admin_roles = ['Admin', 'Tenant_Admin', 'Super_Admin']
    if getattr(user, 'role', '') not in admin_roles and not getattr(user, 'is_superuser', False):
        query = query.filter(branch_id=user.branch_id)

    return get_object_or_404(query, id=write_off_id)