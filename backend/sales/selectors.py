
from django.shortcuts import get_object_or_404
from django.db.models import Sum, Count, Q, OuterRef, Subquery, DecimalField
from django.db.models.functions import Coalesce
from decimal import Decimal
from .models import SalesOrder, CustomerLedger, ShiftReport, SalesOrder, Payment, BadDebtWriteOff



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

    payment_method_subquery = Payment.objects.filter(
        reference_code=OuterRef('reference_id'),
        tenant=user.tenant
    ).values('method')[:1]

    query = CustomerLedger.objects.filter(
        tenant=user.tenant,
        customer_id=customer_id
    ).select_related('processed_by', 'branch').annotate(
        payment_method= Subquery(payment_method_subquery)
    ).order_by('-created_at')
    admin_roles = ['Admin', 'Tenant_Admin', 'Super_Admin']
    
    if getattr(user, 'role', '') not in admin_roles and not user.is_superuser:
        # If they are a standard Manager or Cashier, lock the query to their branch
        query = query.filter(branch_id=user.branch_id)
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
            "debt_recovery_cash": payments['debt_recovery_cash']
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


def get_bad_debt_write_offs(
    *,
    user,
    customer_id=None,
    branch_id=None,
    status=None,
    start_date=None,
    end_date=None,
):
    qs = BadDebtWriteOff.objects.filter(
        tenant=user.tenant
    ).select_related('customer', 'branch', 'approved_by', 'reversed_by')

    admin_roles = ['Admin', 'Tenant_Admin', 'Super_Admin']
    if getattr(user, 'role', '') not in admin_roles and not user.is_superuser:
        qs = qs.filter(branch_id=user.branch_id)
    elif branch_id:
        qs = qs.filter(branch_id=branch_id)

    if customer_id:
        qs = qs.filter(customer_id=customer_id)
    if status:
        qs = qs.filter(status=status)
    if start_date:
        qs = qs.filter(write_off_date__gte=start_date)
    if end_date:
        qs = qs.filter(write_off_date__lte=end_date)

    # Aggregate summary metrics excluding reversed entries
    active_qs = qs.exclude(status=BadDebtWriteOff.Status.REVERSED)
    agg = active_qs.aggregate(
        total_written_off=Coalesce(Sum('amount'), Decimal('0.00'), output_field=DecimalField()),
        total_recovered=Coalesce(Sum('recovered_amount'), Decimal('0.00'), output_field=DecimalField()),
    )
    metrics = {
        "total_written_off": agg['total_written_off'],
        "total_recovered": agg['total_recovered'],
        "net_bad_debt_loss": agg['total_written_off'] - agg['total_recovered'],
    }

    return qs.order_by('-write_off_date', '-created_at'), metrics