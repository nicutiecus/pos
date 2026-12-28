from django.db.models import Sum, F, Q, DecimalField
from django.utils import timezone
from .models import (InventoryBatch, Product, Category, StockTransferLog, ProductPriceHistory, InventoryLog, Supplier,
                     PurchaseOrder, SupplierPayment, SupplierLedger, PurchaseInvoice)
from django.core.exceptions import PermissionDenied
from django.core.cache import cache
from .serializers import ProductCatalogSerializer # We use the serializer here now
from decimal import Decimal, InvalidOperation
from django.utils import timezone





def get_stock_levels(*, user, branch_id: str):
    """
    Fetches stock levels for a specific branch.
    Validates that the user is allowed to see this branch.
    """
    # 1. Security Check: Is the user allowed to view this branch?
    # (Admins can view any branch; Cashiers can only view their assigned branch)
    admin_roles = ['Admin', 'Tenant_Admin', 'Super_Admin']
    
    # Ensure IDs are compared as strings to avoid UUID type mismatch
    if user.role not in admin_roles and str(user.branch_id) != str(branch_id):
        raise PermissionDenied("You are not authorized to view inventory for this branch.")

    # 2. Fetch Stock
    return Product.objects.filter(
        tenant=user.tenant,  # <--- We get the tenant from the user object now
        batches__branch_id=branch_id,
        batches__status=InventoryBatch.Status.ACTIVE
    ).annotate(
        total_quantity=Sum('batches__quantity_on_hand')
    ).values('id', 'name', 'sku', 'unit_type', 'total_quantity')


DEFAULT_LOW_STOCK_THRESHOLD = Decimal('10')


def get_low_stock_items(*, user, branch_id=None):
    """
    Returns active product/branch stock rows at or below their reorder threshold.
    Products may override the default threshold through attributes.low_stock_threshold.
    """
    admin_roles = ['Admin', 'Tenant_Admin', 'Super_Admin']

    if getattr(user, 'role', '') not in admin_roles and not user.is_superuser:
        branch_id = user.branch_id
        if not branch_id:
            return []

    batches = InventoryBatch.objects.filter(
        tenant=user.tenant,
        status=InventoryBatch.Status.ACTIVE,
    )
    if branch_id:
        batches = batches.filter(branch_id=branch_id)

    grouped = batches.values(
        'product_id',
        'product__name',
        'product__sku',
        'product__attributes',
        'branch_id',
        'branch__name',
    ).annotate(
        total_quantity=Sum('quantity_on_hand'),
    )

    items = []
    for row in grouped:
        threshold = DEFAULT_LOW_STOCK_THRESHOLD
        attributes = row.get('product__attributes') or {}
        if isinstance(attributes, dict) and attributes.get('low_stock_threshold') is not None:
            try:
                threshold = Decimal(str(attributes['low_stock_threshold']))
            except (InvalidOperation, TypeError, ValueError):
                threshold = DEFAULT_LOW_STOCK_THRESHOLD

        quantity = row.get('total_quantity') or Decimal('0.00')
        if quantity <= threshold:
            items.append({
                "id": row['product_id'],
                "product_id": row['product_id'],
                "product_name": row['product__name'],
                "sku": row['product__sku'],
                "current_stock": quantity,
                "branch_id": str(row['branch_id']),
                "branch_name": row['branch__name'],
                "reorder_level": threshold,
            })

    items.sort(key=lambda item: (item['current_stock'], item['product_name'], item['branch_name']))
    return items


def get_organization_stock_levels(*, user):
    """
    Fetches stock levels for all products across all branches.
    Groups the total stock per product, and provides a branch-by-branch breakdown.
    """
    # 1. Single optimized database query
    # Groups by Product AND Branch, summing up the quantities of any active batches
    batches = InventoryBatch.objects.filter(
        tenant=user.tenant, 
        quantity_on_hand__gt=0
    ).values(
        'product__id', 
        'product__name', 
        'branch__id', 
        'branch__name'
    ).annotate(
        total_quantity=Sum('quantity_on_hand'),
        total_value=Sum(
            F('quantity_on_hand') * F('cost_price_at_receipt'), 
            output_field=DecimalField())
    ).order_by('product__name', 'branch__name')

    # 2. Format the data into a clean JSON structure for the frontend
    formatted_data = {}
    
    for batch in batches:
        pid = batch['product__id']
        
        # If we haven't seen this product yet, initialize it
        if pid not in formatted_data:
            formatted_data[pid] = {
                "product_id": pid,
                "product_name": batch['product__name'],
                "total_organization_stock": 0,
                "total_organization_value": Decimal(0.00),
                "branch_breakdown": []
            }
        
        # Add the branch's stock to the organization total
        qty = batch['total_quantity']
        val = batch['total_value'] or Decimal('0.00')

        formatted_data[pid]['total_organization_stock'] += qty
        formatted_data[pid]['total_organization_value'] += val
        
        # Add the specific branch details to the breakdown array
        formatted_data[pid]['branch_breakdown'].append({
            "branch_id": batch['branch__id'],
            "branch_name": batch['branch__name'],
            "stock": qty,
            "stock_value": val
        })
        
    # Return as a flat list of product dictionaries
    return list(formatted_data.values())

def get_expiring_batches(*, user, branch_id: str, tenant_id: str, days_threshold: int = 7) -> list[dict]:
    """
    Finds batches expiring within the next X days.
    """
    admin_roles = ['Admin', 'Tenant_Admin', 'Super_Admin']
    
    if user.role not in admin_roles and str(user.branch_id) != str(branch_id):
        raise PermissionDenied("You are not authorized to view expiring stock for this branch.")
    target_date = timezone.now().date() + timezone.timedelta(days=days_threshold)
    today = timezone.now().date()

    return InventoryBatch.objects.filter(
        tenant_id=tenant_id,
        branch_id=branch_id,
        status=InventoryBatch.Status.ACTIVE,
        expiry_date__lte=target_date,
        quantity_on_hand__gt=0 # Ignore empty batches
    ).select_related('product').order_by('expiry_date')




def get_products_for_tenant(*, user):
    """
    Fetch all products for the logged-in user's tenant.
    """
    return Product.objects.filter(tenant=user.tenant).values(
        'id', 
        'name', 
        'sku', 
        'selling_price', 
        'cost_price', 
        'category__name', # Fetch the category name instead of just ID
        'unit_type'
    )


def get_categories(*, user) -> list[Category]:
    """
    Returns all categories belonging to the user's tenant.
    """
    return Category.objects.filter(tenant=user.tenant).order_by('name')


def get_inventory_logs(*, user, branch_id=None):
    """
    Returns a history of all stock movement
    """
    query = InventoryLog.objects.filter(tenant=user.tenant).select_related(
        'product', 'branch'
    ).order_by('-created_at')

    # 🔒 Security: If not Admin, restrict to their branch
    if user.role not in ['Admin', 'Tenant_Admin', 'Super_Admin']:
        query = query.filter(branch_id=user.branch_id)
    elif branch_id:
        query = query.filter(branch_id=branch_id)

    return query



def get_product_catalog(*, user):
    """
    Returns cached product list for the tenant.
    """
    tenant_id = user.tenant.id
    cache_key = f"product_catalog:{tenant_id}"

    # 1. Try to get data from Redis
    cached_data = cache.get(cache_key)
    if cached_data is not None:
        return cached_data

    # 2. If missing, fetch from DB
    products = Product.objects.filter(tenant=user.tenant).order_by('name')
    
    # 3. Serialize the data (Convert DB Objects -> JSON-ready List)
    serializer = ProductCatalogSerializer(products, many=True)
    data = serializer.data

    # 4. Save to Redis (Timeout: 24 hours)
    cache.set(cache_key, data, timeout=60 * 60 * 24)

    return data




def get_stock_transfer_logs(*, user, status=None, direction=None, branch_id=None):
    qs = StockTransferLog.objects.filter(tenant=user.tenant).select_related(
        'source_branch', 'destination_branch', 'product', 'transferred_by'
    ).order_by('-created_at')

    # 🔒 Security: If not an Admin, force the branch_id to their own branch
    if user.role not in ['Admin', 'Tenant_Admin', 'Super_Admin']:
        branch_id = user.branch_id

    # Filter by branch (either it came from here, or it went to here)
    if branch_id:
        if direction == 'incoming':
            qs =qs.filter(destination_branch_id=branch_id)
        elif direction=='outgoing':
            qs =qs.filter(source_branch_id=branch_id)
        else:
            # default to show both
            qs = qs.filter(
                Q(source_branch_id=branch_id) | Q(destination_branch_id=branch_id)
            )
    if status:
        qs = qs.filter(status=status)

    return qs.order_by('-created_at')



def get_product_price_history(*, user, product_id: str):
    """Fetches the price history for a specific product securely."""
    return ProductPriceHistory.objects.filter(
        tenant=user.tenant,
        product_id=product_id
    ).select_related('changed_by').order_by('-created_at')



def get_inventory_batches(*, user, branch_id=None, active_only=True):
    """
    Fetches inventory batches. 
    By default, only returns active batches (quantity > 0).
    Sorted by expiry date to support FIFO visibility.
    """
    query = InventoryBatch.objects.filter(
        tenant=user.tenant
    ).select_related('product', 'branch')

    # Optional: Filter out empty batches so the UI isn't cluttered
    if active_only:
        query = query.filter(quantity_on_hand__gt=0)

    # 🔒 Security: Isolate data based on role
    admin_roles = ['Admin', 'Tenant_Admin', 'Super_Admin']
    
    if getattr(user, 'role', '') not in admin_roles and not user.is_superuser:
        # Cashiers/Staff only see their assigned branch
        query = query.filter(branch_id=user.branch_id)
    elif branch_id:
        # Admins can filter by a specific branch
        query = query.filter(branch_id=branch_id)

    # Sort by nearest expiry date first, then by creation date
    return query.order_by('expiry_date', 'created_at')

def get_suppliers(*, user, branch_id=None, search_query=None):

    query= Supplier.objects.filter(tenant= user.tenant)

    # 2. Calculate Tenant-wide credit (using the current_debt field)
    tenant_credit_agg = query.aggregate(total=Sum('current_debt'))
    tenant_total_credit = tenant_credit_agg['total'] or Decimal('0.00')

    # 3. Calculate Branch-specific credit
    branch_total_credit = None
    
    # Enforce security: restrict to user's branch if they are not an admin
    admin_roles = ['Admin', 'Tenant_Admin', 'Super_Admin']
    if getattr(user, 'role', '') not in admin_roles and not user.is_superuser:
        branch_id = user.branch_id

    if branch_id:
        branch_invoices = PurchaseInvoice.objects.filter(
            tenant=user.tenant,
            branch_id=branch_id,
            status=PurchaseInvoice.InvoiceStatus.CONFIRMED 
        )
        
        # Outstanding amount = total_amount - amount_paid
        branch_credit_agg = branch_invoices.aggregate(
            total_outstanding=Sum(F('total_amount') - F('amount_paid'))
        )
        branch_total_credit = branch_credit_agg['total_outstanding'] or Decimal('0.00')

    metrics = {
        "tenant_total_credit": tenant_total_credit,
        "branch_total_credit": branch_total_credit,
        "branch_id": branch_id
    }

    if search_query:
        query = query.filter(
            Q(name__icontains=search_query) | 
            Q(email__icontains=search_query) |
            Q(phone__icontains=search_query)
        )

    return query.order_by('created_at'), metrics

def get_purchase_orders(*, user, branch_id, search_query=None, status=None):

    qs = PurchaseOrder.objects.filter(tenant=user.tenant).select_related(
        'supplier','branch','ordered_by'
    )

    if user.role not in ['Admin', 'Tenant_Admin', 'Super_Admin']:
        qs = qs.filter(branch=user.branch_id)
    elif branch_id:
        # If Admin explicitly filters by a branch
        qs = qs.filter(branch_id=branch_id)
    if status:
        # If multiple statuses are passed (e.g., 'Draft,Sent'), split them into a list
        if ',' in status:
            status_list = status.split(',')
            qs = qs.filter(status__in=status_list)
        else:
            qs = qs.filter(status=status)
    # 🔍 Search Functionality
    if search_query:
        qs = qs.filter(
            Q(id__icontains=search_query) | 
            Q(supplier__name__icontains=search_query)
        )

    return qs.order_by('created_at')

def get_supplier_payments(*, user, branch_id, search_query=None, start_date=None, end_date=None):
    qs= SupplierPayment.objects.filter(tenant=user.tenant).select_related('invoice','supplier','branch','processed_by')

    if user.role not in ['Admin', 'Tenant_Admin', 'Super_Admin']:
        qs = qs.filter(branch=user.branch_id)
    elif branch_id:
        # If Admin explicitly filters by a branch
        qs = qs.filter(branch_id=branch_id)

    if search_query:
        qs = qs.filter(
                Q(id__icontains=search_query) | 
                Q(supplier__name__icontains=search_query)
            )
    if start_date:
        qs=qs.filter(created_at__date__gte=start_date)
    if end_date:
        qs= qs.filter(created_at__date__lte=end_date)

    return qs.order_by('created_at')

def get_supplier_ledger(*, user, supplier_id : str):
    query = SupplierLedger.objects.filter(tenant=user.tenant, supplier_id=supplier_id).select_related('supplier','branch','processed_by')

    admin_roles = ['Admin', 'Tenant_Admin', 'Super_Admin']
    if getattr(user, 'role', '') not in admin_roles and not user.is_superuser:
            # If they are a standard Manager or Cashier, lock the query to their branch
        query = query.filter(branch_id=user.branch_id)
    return query
