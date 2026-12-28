from datetime import timedelta
from django.db.models import Sum, F, Count, DecimalField, Q
from django.db.models.functions import TruncDate, Coalesce
from django.utils import timezone
from sales.models import SalesOrder, SaleItem, Customer, Payment, CustomerLedger
from sales.selectors import get_total_customer_ledger_debt
from inventory.models import InventoryBatch, Product, ProductPriceHistory
from finance.models import Expense
from common.models import Branch
from django.utils.dateparse import parse_date

from decimal import Decimal


def get_dashboard_stats(*, user, branch_id=None):
    """
    Returns high-level numbers for the dashboard cards.
    """
    today = timezone.now().date()
    start_of_month = today.replace(day=1)

    # Base Query: Filter by tenant
    orders = SalesOrder.objects.filter(tenant=user.tenant)
    
    # 🔒 Security: Filter by branch if not Admin
    if user.role not in ['Admin', 'Tenant_Admin', 'Super_Admin']:
        branch_id = user.branch_id
    
    if branch_id:
        orders = orders.filter(branch_id=branch_id)

    # 1. Today's Sales
    sales_today = orders.filter(created_at__date=today).aggregate(
        total=Sum('total_amount')
    )['total'] or 0

    # 2. Monthly Sales
    sales_month = orders.filter(created_at__date__gte=start_of_month).aggregate(
        total=Sum('total_amount')
    )['total'] or 0

    # 3. Total Orders Today
    orders_count_today = orders.filter(created_at__date=today).count()

    # 4. Low Stock Alerts (Inventory Check)
    # We check products where total active batch quantity <= reorder_level
    # This is a bit complex, simplified for dashboard speed:
    low_stock_count = 0
    """
    #Uncomment once the low_stock_count has been added to the Product model
    low_stock_count = Product.objects.filter(
        tenant=user.tenant,
        reorder_level__gt=0 # Only check products that track this
    ).annotate(
        current_stock=Sum('batches__quantity_on_hand')
    ).filter(current_stock__lte=F('reorder_level')).count()
    """

    return {
        "sales_today": sales_today,
        "sales_month": sales_month,
        "orders_today": orders_count_today,
        "low_stock_count": low_stock_count
    }
   
def get_sales_chart_data(*, user, branch_id=None, days=7):
    """
    Returns sales grouped by day for the line chart.
    """
    start_date = timezone.now().date() - timedelta(days=days)
    
    query = SalesOrder.objects.filter(
        tenant=user.tenant, 
        created_at__date__gte=start_date
    )

    if branch_id:
        query = query.filter(branch_id=branch_id)

    # Group by Date and Sum Total Amount
    # Result: [{'date': 2023-10-25, 'total': 5000}, ...]
    data = query.annotate(
        date=TruncDate('created_at')
    ).values('date').annotate(
        total=Sum('total_amount')
    ).order_by('date')

    return list(data)

def get_top_selling_products(*, user, branch_id=None,  start_date=None, end_date=None, limit=5,):
    """
    Returns the top N best-selling products by revenue.
    """
    query = SaleItem.objects.filter(order__tenant=user.tenant)

    if branch_id:
        query = query.filter(order__branch_id=branch_id)

    if start_date:
        query = query.filter(order__created_at__date__gte=start_date)
    if end_date:
        query = query.filter(order__created_at__date__lte=end_date)

    

    return query.values(
        'product__name'
    ).annotate(
        total_revenue=Sum('subtotal'),
        total_quantity_sold=Sum('quantity')
    ).order_by('-total_revenue')[:limit]




def get_dashboard_metrics(*, user, branch_id=None, start_date=None, end_date=None):
    # 1. Base Query Filters
    sales_qs = SalesOrder.objects.filter(tenant=user.tenant)
    expense_qs = Expense.objects.filter(tenant=user.tenant)
    customer_qs = Customer.objects.filter(tenant=user.tenant)

    

    # 2. Role-Based Branch Filtering
    if user.role not in ['Admin', 'Super_Admin']:
        branch_id = user.branch_id

    if branch_id:
        sales_qs = sales_qs.filter(branch_id=branch_id)
        expense_qs = expense_qs.filter(branch_id=branch_id)
        # Assuming customers are tied to a tenant, but maybe not a specific branch. 
        # If they are, filter them here too.

    # 3. Date Range Filtering (For Sales and Expenses)
    if start_date:
        sales_qs = sales_qs.filter(created_at__date__gte=start_date)
        expense_qs = expense_qs.filter(expense_date__gte=start_date)
    if end_date:
        sales_qs = sales_qs.filter(created_at__date__lte=end_date)
        expense_qs = expense_qs.filter(expense_date__lte=end_date)

    # 4. Perform the Aggregations (Let the database do the math!)
    
    # Total Revenue (Sum of all sales)
    total_revenue = sales_qs.aggregate(total=Sum('total_amount'))['total'] or 0.00
    
    # Total Expenses (Sum of all expenses)
    total_expenses = expense_qs.aggregate(total=Sum('amount'))['total'] or 0.00
    
    # Outstanding Debt (sum of customer ledger balances)
    total_debt = get_total_customer_ledger_debt(tenant=user.tenant)

    # Calculate Net Profit (Revenue - Expenses)
    # Note: To be 100% accurate, you'd subtract Cost of Goods Sold (COGS) too, 
    # but Revenue - Expenses gives you your Net Cash Flow!
    net_profit = float(total_revenue) - float(total_expenses)

    return {
        "total_revenue": total_revenue,
        "total_expenses": total_expenses,
        "net_profit": net_profit,
        "total_outstanding_debt": total_debt,
        "total_sales_count": sales_qs.count() # How many transactions happened?
    }



def get_today_dashboard_summary(*, user, branch_id=None):
    """
    Returns today's completed-sales summary for the admin dashboard cards.
    """
    today = timezone.now().date()
    admin_roles = ['Admin', 'Tenant_Admin', 'Super_Admin']

    orders = SalesOrder.objects.filter(
        tenant=user.tenant,
        status=SalesOrder.OrderStatus.COMPLETED,
        created_at__date=today,
    )

    if getattr(user, 'role', '') not in admin_roles and not user.is_superuser:
        branch_id = user.branch_id
        if not branch_id:
            orders = orders.none()

    if branch_id:
        orders = orders.filter(branch_id=branch_id)

    aggregates = orders.aggregate(
        total_revenue=Sum('total_amount'),
        total_orders=Count('id'),
        active_cashiers=Count('user', distinct=True),
    )

    return {
        "total_revenue": aggregates['total_revenue'] or Decimal('0.00'),
        "total_orders": aggregates['total_orders'] or 0,
        "active_cashiers": aggregates['active_cashiers'] or 0,
    }


def get_branch_performance_today(*, user, branch_id=None):
    """
    Returns today's completed-sales totals per branch for the dashboard chart.
    """
    today = timezone.now().date()
    admin_roles = ['Admin', 'Tenant_Admin', 'Super_Admin']

    if getattr(user, 'role', '') not in admin_roles and not user.is_superuser:
        branch_id = user.branch_id
        if not branch_id:
            return []

    branches = Branch.objects.filter(tenant=user.tenant).order_by('name')
    if branch_id:
        branches = branches.filter(id=branch_id)

    orders = SalesOrder.objects.filter(
        tenant=user.tenant,
        status=SalesOrder.OrderStatus.COMPLETED,
        created_at__date=today,
    )
    if branch_id:
        orders = orders.filter(branch_id=branch_id)

    performance_by_branch = {
        str(row['branch_id']): row
        for row in orders.values('branch_id').annotate(
            today_revenue=Sum('total_amount'),
            today_orders=Count('id'),
        )
    }

    performance = []
    for branch in branches:
        row = performance_by_branch.get(str(branch.id))
        performance.append({
            "id": str(branch.id),
            "name": branch.name,
            "today_revenue": (row['today_revenue'] if row else None) or Decimal('0.00'),
            "today_orders": (row['today_orders'] if row else 0) or 0,
        })

    return performance


def get_7_day_revenue_trend(*, user, branch_id=None):
    today = timezone.now().date()
    start_date = today - timedelta(days=6)

    # 1. Base Query (completed sales only)
    qs = SalesOrder.objects.filter(
        tenant=user.tenant,
        status=SalesOrder.OrderStatus.COMPLETED,
        created_at__date__gte=start_date,
        created_at__date__lte=today
    )

    # 2. Security: Role-based branch filtering
    if user.role not in ['Admin', 'Super_Admin']:
        branch_id = user.branch_id

    if branch_id:
        qs = qs.filter(branch_id=branch_id)

    # 3. Database Aggregation
    daily_sales = qs.annotate(
        date=TruncDate('created_at')
    ).values('date').annotate(
        revenue=Sum('total_amount')
    ).order_by('date')

    # Convert to fast lookup dictionary
    sales_dict = {item['date']: item['revenue'] for item in daily_sales}

    # 4. Build the perfect 7-day array
    trend = []
    for i in range(7):
        current_date = start_date + timedelta(days=i)
        day_name = current_date.strftime("%a") 
        
        # Get revenue, default to 0.00 if no sales
        revenue = sales_dict.get(current_date, 0.00)

        trend.append({
            "date": day_name,
            "revenue": float(revenue) 
        })

    return trend



def get_branch_eod_report(*, user, branch_id: str, target_date: str = None):
    # Default to today if no date is provided
    if target_date:
        report_date = parse_date(target_date)
    else:
        report_date = timezone.now().date()

    # 1. Base Querysets (completed orders only)
    sales_qs = SalesOrder.objects.filter(
        tenant=user.tenant,
        branch_id=branch_id,
        created_at__date=report_date,
        status="Completed"
    )

    sale_items_qs = SaleItem.objects.filter(
        order__tenant=user.tenant,
        order__branch_id=branch_id,
        order__created_at__date=report_date,
        order__status="Completed"
    )

    # Voided orders: shown in the report, kept out of the completed figures
    voided_orders_qs = SalesOrder.objects.filter(
        tenant=user.tenant,
        branch_id=branch_id,
        created_at__date=report_date,
        status="Voided"
    ).select_related('user')

    voided_totals = voided_orders_qs.aggregate(
        total=Coalesce(Sum('total_amount'), Decimal('0.00'), output_field=DecimalField()),
        count=Count('id')
    )

    voided_orders = [
        {
            "receipt_id": order.id,
            "total_amount": order.total_amount,
            "amount_paid": order.amount_paid,
            "customer": order.customer_snapshot.get("name", "Walk-in"),
            "cashier": order.user.get_full_name() or order.user.email,
            "time": order.created_at.strftime("%I:%M %p"),
            "status": "Voided",
        }
        for order in voided_orders_qs
    ]

    # 2. Revenue, Profit, and Cashiers
    sales_aggregates = sales_qs.aggregate(
        total_revenue=Coalesce(Sum('total_amount'), Decimal('0.00'), output_field=DecimalField()),
        cashier_count=Count('user', distinct=True)
    )
    actual_revenue = sales_aggregates['total_revenue']

    # 3. Total Cost of Goods Sold (Item Level)
    cogs_aggregates = sale_items_qs.aggregate(
        total_cost=Coalesce(Sum(F('quantity') * F('cost_price_at_sale')), Decimal('0.00'), output_field=DecimalField())
    )
    total_cogs = cogs_aggregates['total_cost']

    total_profit = actual_revenue - total_cogs

    # Breakdown of Items Sold
    items_breakdown = list(sale_items_qs.values(
        product_name=F('product__name')
    ).annotate(
        total_quantity=Sum('quantity'),
        total_revenue=Sum('subtotal'),
        total_cost=Sum(F('quantity') * F('cost_price_at_sale')),
        item_profit=Sum('subtotal') - Sum(F('quantity') * F('cost_price_at_sale'))
    ).order_by('-total_quantity'))

    # 4. Payments
    payments_qs = Payment.objects.filter(
        tenant=user.tenant,
        branch_id=branch_id,
        created_at__date=report_date
    )

    # Completed payments only: same row shape the frontend already reads
    payment_breakdown = list(
        payments_qs.filter(status=Payment.Status.COMPLETED)
        .values('method', 'transaction_type')
        .annotate(total_amount=Sum('amount'))
    )

    # Voided payments, returned separately
    voided_payment_breakdown = list(
        payments_qs.filter(status=Payment.Status.VOIDED)
        .values('method', 'transaction_type')
        .annotate(total_amount=Sum('amount'))
    )

    # Sales payments split into collected vs voided
    payment_totals = payments_qs.filter(
        transaction_type=Payment.Transactiontype.SALES
    ).aggregate(
        collected=Coalesce(Sum('amount', filter=Q(status=Payment.Status.COMPLETED)), Decimal('0.00'), output_field=DecimalField()),
        voided=Coalesce(Sum('amount', filter=Q(status=Payment.Status.VOIDED)), Decimal('0.00'), output_field=DecimalField()),
    )

    # 5. Debt repayments, net of reversals recorded on this date
    debt_totals = CustomerLedger.objects.filter(
        tenant=user.tenant,
        branch_id=branch_id,
        created_at__date=report_date
    ).aggregate(
        repaid=Coalesce(Sum('amount', filter=Q(transaction_type=CustomerLedger.TransactionType.PAYMENT)), Decimal('0.00'), output_field=DecimalField()),
        reversed_total=Coalesce(Sum('amount', filter=Q(transaction_type=CustomerLedger.TransactionType.REVERSAL)), Decimal('0.00'), output_field=DecimalField()),
        recovered_bad_debt=Coalesce(Sum('amount', filter=Q(transaction_type=CustomerLedger.TransactionType.BAD_DEBT_RECOVERY)), Decimal('0.00'), output_field=DecimalField()),
    )

    # 6. Price Changes During the Day
    price_changes_qs = ProductPriceHistory.objects.filter(
        tenant=user.tenant,
        created_at__date=report_date
    ).select_related('product')

    price_changes_list = [
        {
            "product": change.product.name,
            "old_price": change.old_price,
            "new_price": change.new_price,
            "changed_at": change.created_at.strftime("%I:%M %p"),
            "changed_by": change.changed_by.get_full_name() if change.changed_by else "System"
        }
        for change in price_changes_qs
    ]

    # 7. Credit sales: built from sales_qs so voided orders are excluded
    pending_debt = sales_qs.filter(payment_status='Pending').aggregate(
        total=Coalesce(Sum('total_amount'), Decimal('0.00'), output_field=DecimalField())
    )['total']

    partial_debt = sales_qs.filter(payment_status='Partial').aggregate(
        total=Coalesce(Sum(F('total_amount') - F('amount_paid')), Decimal('0.00'), output_field=DecimalField())
    )['total']

    total_credit_sales = pending_debt + partial_debt

    # 8. Final Payload
    return {
        "report_date": report_date.strftime("%Y-%m-%d"),
        "branch_id": branch_id,
        "summary": {
            "gross_sales": actual_revenue + voided_totals['total'],
            "voided_sales": voided_totals['total'],
            "voided_count": voided_totals['count'],
            "total_sales_revenue": actual_revenue,
            "sales_payments_collected": payment_totals['collected'],
            "sales_payments_voided": payment_totals['voided'],
            "total_cost_of_goods": total_cogs,
            "total_sales_profit": total_profit,
            "total_debt_repayment_collected": debt_totals['repaid'] - debt_totals['reversed_total'],
            "total_debt_repayment_reversed": debt_totals['reversed_total'],
            "total_bad_debt_recovery_collected": debt_totals['recovered_bad_debt'],
            "total_credit_sales": total_credit_sales,
            "number_of_active_cashiers": sales_aggregates['cashier_count'],
        },
        "payment_methods_breakdown": payment_breakdown,
        "voided_payments_breakdown": voided_payment_breakdown,
        "voided_orders": voided_orders,
        "items_sold_breakdown": items_breakdown,
        "intra_day_price_changes": price_changes_list
    }


def get_periodic_report(*, user, branch_id: str = None, start_date: str = None, end_date: str = None):

    # Date parsing
    if start_date:
        parsed_start_date = parse_date(start_date)
    else:
        parsed_start_date = timezone.now().date()

    if end_date:
        parsed_end_date = parse_date(end_date)
    else:
        parsed_end_date = timezone.now().date()

    # 1. Base Querysets
    sales_qs = SalesOrder.objects.filter(
        tenant=user.tenant,
        status="Completed"
    )

    sale_items_qs = SaleItem.objects.filter(
        order__tenant=user.tenant,
        order__status="Completed"
    )

    voided_qs = SalesOrder.objects.filter(
        tenant=user.tenant,
        status="Voided"
    )

    payments_qs = Payment.objects.filter(
        tenant=user.tenant,
    )

    ledger_qs = CustomerLedger.objects.filter(
        tenant=user.tenant,
        transaction_type__in=[
            CustomerLedger.TransactionType.PAYMENT,
            CustomerLedger.TransactionType.REVERSAL,
            CustomerLedger.TransactionType.BAD_DEBT_RECOVERY,
        ],
    )

    # branch ID
    if user.role not in ['Admin', 'Tenant_Admin', 'Super_Admin']:
        branch_id = user.branch_id

    if branch_id:
        sales_qs = sales_qs.filter(branch_id=branch_id)
        sale_items_qs = sale_items_qs.filter(order__branch_id=branch_id)
        voided_qs = voided_qs.filter(branch_id=branch_id)
        payments_qs = payments_qs.filter(branch_id=branch_id)
        ledger_qs = ledger_qs.filter(branch_id=branch_id)

    # apply date filters
    if start_date:
        sales_qs = sales_qs.filter(created_at__date__gte=parsed_start_date)
        sale_items_qs = sale_items_qs.filter(order__created_at__date__gte=parsed_start_date)
        voided_qs = voided_qs.filter(created_at__date__gte=parsed_start_date)
        payments_qs = payments_qs.filter(created_at__date__gte=parsed_start_date)
        ledger_qs = ledger_qs.filter(created_at__date__gte=parsed_start_date)

    if end_date:
        sales_qs = sales_qs.filter(created_at__date__lte=parsed_end_date)
        sale_items_qs = sale_items_qs.filter(order__created_at__date__lte=parsed_end_date)
        voided_qs = voided_qs.filter(created_at__date__lte=parsed_end_date)
        payments_qs = payments_qs.filter(created_at__date__lte=parsed_end_date)
        ledger_qs = ledger_qs.filter(created_at__date__lte=parsed_end_date)

    # 2. Voided orders (shown in the report, kept out of the completed figures)
    voided_totals = voided_qs.aggregate(
        total=Coalesce(Sum('total_amount'), Decimal('0.00'), output_field=DecimalField()),
        count=Count('id')
    )

    # 3. Revenue, Profit, and Cashiers
    sales_aggregates = sales_qs.aggregate(
        total_revenue=Coalesce(Sum('total_amount'), Decimal('0.00'), output_field=DecimalField()),
        cashier_count=Count('user', distinct=True)
    )
    actual_revenue = sales_aggregates['total_revenue']

    # 4. Total Cost of Goods Sold (Item Level)
    cogs_aggregates = sale_items_qs.aggregate(
        total_cost=Coalesce(Sum(F('quantity') * F('cost_price_at_sale')), Decimal('0.00'), output_field=DecimalField())
    )
    total_cogs = cogs_aggregates['total_cost']

    total_profit = actual_revenue - total_cogs

    # Breakdown of Items Sold
    items_breakdown = list(sale_items_qs.values(
        product_name=F('product__name')
    ).annotate(
        total_quantity=Sum('quantity'),
        total_revenue=Sum('subtotal'),
        total_cost=Sum(F('quantity') * F('cost_price_at_sale')),
        item_profit=Sum('subtotal') - Sum(F('quantity') * F('cost_price_at_sale'))
    ).order_by('-total_quantity'))

    # 5. Payments
    # Completed payments only: same row shape as before
    payment_breakdown = list(
        payments_qs.filter(status=Payment.Status.COMPLETED)
        .values('method', 'transaction_type')
        .annotate(total_amount=Sum('amount'))
    )

    # Voided payments, returned separately
    voided_payment_breakdown = list(
        payments_qs.filter(status=Payment.Status.VOIDED)
        .values('method', 'transaction_type')
        .annotate(total_amount=Sum('amount'))
    )

    # Sales payments split into collected vs voided
    payment_totals = payments_qs.filter(
        transaction_type=Payment.Transactiontype.SALES
    ).aggregate(
        collected=Coalesce(Sum('amount', filter=Q(status=Payment.Status.COMPLETED)), Decimal('0.00'), output_field=DecimalField()),
        voided=Coalesce(Sum('amount', filter=Q(status=Payment.Status.VOIDED)), Decimal('0.00'), output_field=DecimalField()),
    )

    # 6. Debt repayments, net of reversals recorded in this period
    debt_totals = ledger_qs.aggregate(
        repaid=Coalesce(Sum('amount', filter=Q(transaction_type=CustomerLedger.TransactionType.PAYMENT)), Decimal('0.00'), output_field=DecimalField()),
        reversed_total=Coalesce(Sum('amount', filter=Q(transaction_type=CustomerLedger.TransactionType.REVERSAL)), Decimal('0.00'), output_field=DecimalField()),
        recovered_bad_debt=Coalesce(Sum('amount', filter=Q(transaction_type=CustomerLedger.TransactionType.BAD_DEBT_RECOVERY)), Decimal('0.00'), output_field=DecimalField()),
    )

    # 7. Credit sales (built from sales_qs, so voided orders are excluded)
    pending_debt = sales_qs.filter(payment_status='Pending').aggregate(
        total=Coalesce(Sum('total_amount'), Decimal('0.00'), output_field=DecimalField())
    )['total']

    partial_debt = sales_qs.filter(payment_status='Partial').aggregate(
        total=Coalesce(Sum(F('total_amount') - F('amount_paid')), Decimal('0.00'), output_field=DecimalField())
    )['total']

    total_credit_sales = pending_debt + partial_debt

    # 8. Final Payload
    return {
        "start_date": parsed_start_date.strftime("%Y-%m-%d"),
        "end_date": parsed_end_date.strftime("%Y-%m-%d"),
        "branch_id": branch_id,
        "summary": {
            "gross_sales": actual_revenue + voided_totals['total'],
            "voided_sales": voided_totals['total'],
            "voided_count": voided_totals['count'],
            "total_sales_revenue": actual_revenue,
            "sales_payments_collected": payment_totals['collected'],
            "sales_payments_voided": payment_totals['voided'],
            "total_cost_of_goods": total_cogs,
            "total_sales_profit": total_profit,
            "total_debt_repayment_collected": debt_totals['repaid'] - debt_totals['reversed_total'],
            "total_debt_repayment_reversed": debt_totals['reversed_total'],
            "total_bad_debt_recovery_collected": debt_totals['recovered_bad_debt'],
            "total_credit_sales": total_credit_sales,
            "number_of_active_cashiers": sales_aggregates['cashier_count'],
        },
        "payment_methods_breakdown": payment_breakdown,
        "voided_payments_breakdown": voided_payment_breakdown,
        "items_sold_breakdown": items_breakdown,
    }