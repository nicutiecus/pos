from django.db import transaction
from django.core.exceptions import ValidationError
from django.utils import timezone
from decimal import Decimal
from common.models import Branch, TenantSettings
from common.selectors import get_tenant_settings
from inventory.models import Product, InventoryBatch, InventoryLog
from sales.models import SalesOrder, SaleItem, Payment, Customer, CustomerLedger
import random
import string
from .models import ShiftReport, Customer, CustomerLedger, Payment, BadDebtWriteOff
from .selectors import get_current_shift_data
from .models import VoidRequest
from accounting.services import (record_customer_debt_payment_accounting, record_sale_accounting,
                                 record_void_sale_accounting, reverse_debt_payment_journal_service,
                                 record_bad_debt_write_off_accounting, record_bad_debt_recovery_accounting,
                                reverse_journal_entry_service,)
from decimal import Decimal





def generate_receipt_ref(transaction_type):
    """Generates a short, unique reference like PAY-8X92B"""
    suffix = ''.join(random.choices(string.ascii_uppercase + string.digits, k=5))
    return f"{transaction_type}-{suffix}"


def create_sale_service(
    *,
    user,
    branch_id: str,
    customer_id: str = None,
    items: list[dict],
    payments: list[dict],
    discount_amount: Decimal = Decimal('0.00')
) -> SalesOrder:
    """
    Core transactional logic for processing a sale.
    Features:
    1. Row-level locking (select_for_update) on Inventory Batches.
    2. FIFO Stock Deduction (Oldest batches sold first).
    3. Double-entry Ledger updates for Credit Sales.
    4. Cost Price Snapshotting for accurate P&L reports.
    """
    active_shift = ShiftReport.objects.filter(
        cashier=user,
        status=ShiftReport.Status.OPEN
    ).first()
    # 1. Scope Validation
    branch = Branch.objects.filter(id=branch_id, tenant=user.tenant).first()
    if not branch:
        raise ValidationError("Invalid branch.")

    customer = None
    if customer_id:
        customer = Customer.objects.filter(id=customer_id, tenant=user.tenant).first()
        if not customer:
            raise ValidationError("Invalid customer.")
        
    
        
    # Convert discount to Decimal to ensure accurate math
    # = Decimal(str(discount_amount))
    if discount_amount < 0:
        raise ValidationError("Discount cannot be negative.")

    # 2. Begin Atomic Transaction (All or Nothing)
    with transaction.atomic():
        # Create the Order Shell
        order = SalesOrder.objects.create(
            tenant=user.tenant,
            branch=branch,
            shift=active_shift,
            customer=customer,
            user=user,
            total_amount=Decimal('0.00'),
            amount_paid=Decimal('0.00'),
            discount_amount=discount_amount,
            payment_status=SalesOrder.PaymentStatus.PENDING,
            customer_snapshot={
                "name": customer.name if customer else "Walk-in",
                "phone": customer.phone if customer else ""
            }
        )

        total_order_amount = Decimal('0.00')
        calculated_subtotal= Decimal('0.00')
        total_cost_of_sales = Decimal('0.00')

        # 3. Process Items & Deduct Stock (The FIFO Logic)
        for item_data in items:
            product_id = item_data['product_id']
            qty_needed = Decimal(str(item_data['quantity']))
            
            # Fetch Product to get current price
            product = Product.objects.filter(id=product_id, tenant=user.tenant).first()
            if not product:
                raise ValidationError(f"Product {product_id} not found.")

            # --- CRITICAL: LOCKING & FIFO STRATEGY ---
            # Fetch active batches for this product in this branch.
            # Sort by expiry_date (Ascending) to sell oldest stock first.
            # select_for_update() LOCKS these rows until the transaction finishes.
            batches = InventoryBatch.objects.select_for_update().filter(
                tenant=user.tenant,
                branch=branch,
                product=product,
                status=InventoryBatch.Status.ACTIVE,
                quantity_on_hand__gt=0
            ).order_by('expiry_date', 'created_at')

            qty_fulfilled = Decimal('0.00')
            
            # Iterate through batches to fulfill the requested quantity
            for batch in batches:
                if qty_needed <= 0:
                    break

                available_in_batch = batch.quantity_on_hand
                
                # Determine how much to take from this specific batch
                take_qty = min(qty_needed, available_in_batch)
                
                # Deduct Stock
                batch.quantity_on_hand -= take_qty
                
                # If batch is empty, mark as Depleted (optional, keeps DB clean)
                if batch.quantity_on_hand == 0:
                    batch.status = InventoryBatch.Status.DEPLETED
                
                batch.save() # Save the locked row

                # Update counters
                qty_needed -= take_qty
                qty_fulfilled += take_qty

                # Create SaleItem linked to this SPECIFIC batch
                # We snapshot cost_price here to know exactly how much profit we made later
                subtotal = take_qty * product.selling_price
                calculated_subtotal += subtotal

                total_cost_of_sales += take_qty * batch.cost_price_at_receipt

                
                SaleItem.objects.create(
                    order=order,
                    product=product,
                    batch=batch, # Link to source batch for traceability
                    quantity=take_qty,
                    unit_price=product.selling_price,
                    cost_price_at_sale=batch.cost_price_at_receipt, # Critical for P&L
                    subtotal=subtotal
                )
                
                total_order_amount += subtotal

            # Check if we successfully fulfilled the demand
            if qty_needed > 0:
                raise ValidationError(f"Insufficient stock for {product.name}. Shortage: {qty_needed}")
            
            #add to Inventory Log
            InventoryLog.objects.create(
            tenant=user.tenant,
            branch_id=branch_id,
            product_id=product.id,
            user=user,
            transaction_type=InventoryLog.TransactionType.SALE,
            quantity=-item_data['quantity'], # Negative because stock is leaving
            reason="Sale", # Or leave blank, as TransactionType implies it
            total_value=item_data['quantity'] * product.selling_price, # Revenue generated
            notes=f"Sold on Receipt #{order.id}" 
            )

        if discount_amount > calculated_subtotal:
            raise ValidationError("Discount amount cannot be greater than the subtotal.")
        
        # Calculate the final amount the customer actually needs to pay
        final_total_amount = calculated_subtotal - discount_amount

        tenant_settings = get_tenant_settings(user=user)

        allow_overpayment = tenant_settings.allow_overpayment
        # ✅ Save the final total to the order shell so it persists in the database
        order.total_amount = final_total_amount
        # 4. Process Multiple Payments
        total_paid = Decimal('0.00')
        cash_paid = Decimal('0.00')

        for payment_data in payments or []:
            amount = Decimal(str(payment_data['amount']))
            method = payment_data['method']

            if amount < 0:
                raise ValidationError("Payment amount cannot be negative.")

            total_paid += amount

            if method == 'Cash':
                cash_paid += amount
        # Calculate the difference
        payment_difference = total_paid - final_total_amount


# ---------------------------------------------------------
# OVERPAYMENT VALIDATION
# ---------------------------------------------------------

        if payment_difference > 0:

            # Tenant does not allow overpayment
            if not allow_overpayment:
                raise ValidationError(
                    f"Payment cannot exceed the transaction total of "
                    f"₦{final_total_amount:,.2f}."
                )

            # Tenant allows overpayment, but change MUST come from cash
            if cash_paid < payment_difference:
                raise ValidationError(
                    "Overpayment can only be returned as cash change. "
                    "The cash portion of this payment is insufficient "
                    f"to cover the ₦{payment_difference:,.2f} change."
                )


# ---------------------------------------------------------
# CREATE PAYMENT RECORDS
# ---------------------------------------------------------

        change_due = max(payment_difference, Decimal('0.00'))
        remaining_change = change_due

        for payment_data in payments or []:
            amount = Decimal(str(payment_data['amount']))
            method = payment_data['method']

            if amount <= 0:
                continue

            recorded_amount = amount

            # Change can ONLY be deducted from Cash
            if method == 'Cash' and remaining_change > 0:
                cash_change = min(recorded_amount, remaining_change)

                recorded_amount -= cash_change
                remaining_change -= cash_change

            # Do not create zero-value payment records
            if recorded_amount > 0:
                Payment.objects.create(
                    tenant=user.tenant,
                    branch=branch,
                    order=order,
                    method=method,
                    amount=recorded_amount,
                    reference_code=payment_data.get('reference_code', ''),
                    processed_by=user
                )
        order.amount_paid = total_paid - change_due

        # Calculate Debt & Validate Credit Rules
        debt_amount = final_total_amount - total_paid

        # Validation: Walk-in customers MUST pay in full
        if debt_amount > 0 and not customer:
            raise ValidationError(
                f"Walk-in customers cannot take credit. Shortage: {debt_amount}"
            )

        # Validation: Overpayment
        if debt_amount < 0:
            raise ValidationError(
                f"Payment cannot be higher than transaction total "
            )
            

        # 6. Handle Debt (Credit Sale)
        if debt_amount > 0:
            # Check Credit Limit
            if (customer.current_debt + debt_amount) > customer.credit_limit:
                 raise ValidationError(
                     f"Credit limit exceeded. Available: {customer.credit_limit - customer.current_debt}"
                 )

            # Lock & Update Customer Debt
            customer_obj = Customer.objects.select_for_update().get(id=customer.id)
            customer_obj.current_debt += debt_amount
            customer_obj.save()

            # Create Ledger Entry
            CustomerLedger.objects.create(
                tenant=user.tenant,
                customer=customer,
                transaction_type=CustomerLedger.TransactionType.SALE,
                amount=debt_amount,
                balance_after=customer_obj.current_debt,
                reference_id=order.id,
                notes=f"Credit sale (Order #{str(order.id)[:8]})",
                branch=branch,
                processed_by = user
            )
        accounting_result = record_sale_accounting(
            tenant=user.tenant,
            branch=branch,
            order=order,
            payments=payments,
            debt_amount=debt_amount,
            total_cost_of_sales=total_cost_of_sales
        )
        # 7. Update Final Status
        if debt_amount == 0:
            order.payment_status = SalesOrder.PaymentStatus.PAID
        elif total_paid > 0:
            order.payment_status = SalesOrder.PaymentStatus.PARTIAL
        else:
            order.payment_status = SalesOrder.PaymentStatus.PENDING

        order.save()
        return order, accounting_result
    

    



def pay_customer_debt_service(
    *, 
    user, 
    customer_id: str, 
    branch_id: str, 
    amount: float, 
    method: str, 
    notes: str = ""
):
    branch = Branch.objects.filter(id=branch_id, tenant=user.tenant).first()
    if not branch:
        raise ValidationError("Invalid branch.")

    #cast amount to decimal for precise financial math
    amount_decimal = Decimal(str(amount))

    with transaction.atomic():
        try:
            customer = Customer.objects.select_for_update().get(id=customer_id, tenant=user.tenant)
        except Customer.DoesNotExist:
            raise ValidationError("Customer not found.")

        if amount_decimal <= 0:
            raise ValidationError("Payment amount must be greater than zero.")
            
        if amount_decimal > customer.current_debt:
            raise ValidationError(f"Amount exceeds debt. Outstanding: {customer.current_debt}")

        # 1. Update Debt
        customer.current_debt -= amount_decimal
        customer.save()

        # 2. Generate Invoice Number
        invoice_number = generate_receipt_ref("DEBT")

        # 3. Create Ledger Entry
        ledger = CustomerLedger.objects.create(
            tenant=user.tenant,
            branch=branch,
            customer=customer,
            transaction_type=CustomerLedger.TransactionType.PAYMENT,
            amount=amount_decimal,
            balance_after=customer.current_debt,
            reference_id=invoice_number,
            notes=notes or f"Debt payment via {method}"
        )
        Payment.objects.create(
            tenant=user.tenant,
            branch=branch,
            customer=customer,
            processed_by=user,
            transaction_type=Payment.Transactiontype.DEBT_PAYMENT,
            method=method,
            amount=amount_decimal,
            reference_code=invoice_number
        )

        record_customer_debt_payment_accounting(
            tenant=user.tenant,
            branch=branch,
            payment_reference=invoice_number,
            amount=amount_decimal,
            payment_method=method
        )

        return ledger
    



def close_shift_service(*, user, shift_id, declared_cash, expected_cash, variance, notes=""):
    try:
        shift = ShiftReport.objects.get(
            shift_code=shift_id, 
            tenant=user.tenant, 
            cashier=user, 
            status=ShiftReport.Status.OPEN
        )
    except ShiftReport.DoesNotExist:
        raise ValidationError("Open shift not found or already closed.")

    # Get the final verified system totals (Prevents frontend manipulation)
    shift_data = get_current_shift_data(user=user)

    # Save the snapshots and close
    shift.order_count = shift_data['order_count']
    shift.expected_cash = shift_data['expected_cash']
    shift.expected_pos = shift_data['expected_pos']
    shift.expected_transfer = shift_data['expected_transfer']
    shift.total_revenue = shift_data['total_revenue']
    
    # Save Cashier declared data
    shift.declared_cash = declared_cash
    shift.variance = variance
    shift.notes = notes

    # Close shift
    shift.end_time = timezone.now()
    shift.status = ShiftReport.Status.CLOSED
    shift.save()

    return shift

@transaction.atomic
def process_void_transaction(*, tenant, branch_id, order_id: str, requested_by, authorized_by, reason: str):
    """
    Safely nullifies a same-shift transaction, reversing payments and restocking inventory.
    """
    # 1. Fetch and lock the order
    try:
        order = SalesOrder.objects.select_for_update().get(
            id=order_id,
            tenant=tenant,
            branch_id=branch_id
        )
    except SalesOrder.DoesNotExist:
        raise ValidationError("Sales order not found.")

    # 2. State Validations
    if order.status == 'Voided':
        raise ValidationError("This order has already been voided.")
    
    if hasattr(order, 'returns') and order.returns.exists():
        raise ValidationError("Cannot void an order that has processed returns. Use the refund system.")

    # 3. Shift Validation (The most critical security check)
    # Ensure the cashier who made the sale still has an open shift.
    shift_is_open = ShiftReport.objects.filter(
        tenant=tenant,
        branch_id=branch_id,
        cashier=order.user, # Assuming 'user' or 'cashier' is on the SalesOrder
        status=ShiftReport.Status.OPEN # Adjust to your actual status choice
    ).exists()

    if not shift_is_open:
        raise ValidationError(
            "Security Violation: Cannot void this transaction because the cashier's shift has been closed. "
            "Please process this as a standard Return instead."
        )

    # Calculate financial values to reverse
    debt_amount = max(Decimal('0.00'), order.total_amount - order.amount_paid)
    payments = list(Payment.objects.filter(order=order))
    total_cogs = Decimal('0.00')

    # 4. Mutate the Order State
    order.status = 'Voided'
    # Optional: Log who voided it and why on the order model if you have these fields
    # order.voided_by = authorized_by 
    # order.void_reason = reason
    # order.voided_at = timezone.now()
    order.save()

    # 5. Nullify associated payments
    # Assuming your Payment model has a status field. 
    # If not, you might delete the payment records, though mutating status is preferred.

    # 6. Inventory Restocking (FIFO Safe)
    # Just like returns, we create a fresh batch at the exact cost price locked during the sale.
    # Because it happened on the same day, this perfectly preserves asset value.
    for item in order.items.all():
        total_cogs += item.quantity * item.cost_price_at_sale
        InventoryBatch.objects.create(
            tenant=tenant,
            branch_id=branch_id,
            product=item.product,
            quantity_received=item.quantity,
            quantity_remaining=item.quantity,
            cost_price=item.cost_price_at_sale, # Crucial: Restores exact ledger value
            notes=f"Restocked from Voided Order #{order.receipt_number}. Auth by: {authorized_by.get_full_name()}"
        )

    # Nullify associated payments
    Payment.objects.filter(order=order).update(status='Voided')

    # Reverse Customer Debt if it was a credit sale
    if debt_amount > 0 and order.customer:
        customer = Customer.objects.select_for_update().get(id=order.customer.id)
        customer.current_debt -= debt_amount
        customer.save()
        
        CustomerLedger.objects.create(
            tenant=tenant,
            branch_id=branch_id,
            customer=customer,
            transaction_type=CustomerLedger.TransactionType.VOID_SALE,
            amount=-debt_amount, # Stored as negative to represent a reduction in debt
            balance_after=customer.current_debt,
            reference_id=f"VOID-{order.id}",
            notes=f"Voided credit sale (Order #{str(order.id)[:8]})",
            processed_by=authorized_by
        )

    # Mutate the Order State
    order.status = 'Voided'
    order.save()

    # Dispatch financial data to Accounting Module
    record_void_sale_accounting(
        tenant=tenant,
        branch=order.branch,
        order=order,
        payments=payments,
        debt_amount=debt_amount,
        total_cost_of_sales=total_cogs
    )

    return order



def create_void_request(*, tenant, branch_id, order_id: str, cashier, reason: str):
    """Cashier initiates the request."""
    order = SalesOrder.objects.get(id=order_id, tenant=tenant, branch_id=branch_id)
    
    if order.status == 'Voided':
        raise ValidationError("Order is already voided.")
        
    if hasattr(order, 'void_request') and order.void_request.status == 'Pending':
        raise ValidationError("A void request is already pending for this order.")

    return VoidRequest.objects.create(
        tenant=tenant,
        branch_id=branch_id,
        order=order,
        requested_by=cashier,
        reason=reason
    )


@transaction.atomic
def resolve_void_request(*, tenant, request_id: int, user, action: str, rejection_reason: str = ""):
    """Manager approves or rejects the request."""
    
    # 1. Security Authorization check based on Tenant Settings
    allowed_roles = tenant.void_approval_roles
    if user.role not in allowed_roles:
        raise ValidationError("You do not have permission to approve void requests.")

    # 2. Lock the request to prevent double-processing
    void_req = VoidRequest.objects.select_for_update().get(id=request_id, tenant=tenant)
    
    if void_req.status != 'Pending':
        raise ValidationError(f"This request has already been {void_req.status}.")

    # 3. Handle Rejection
    if action == 'Reject':
        void_req.status = 'Rejected'
        void_req.reviewed_by = user
        void_req.reviewed_at = timezone.now()
        void_req.rejection_reason = rejection_reason
        void_req.save()
        return void_req

    # 4. Handle Approval (Execute the core void logic)
    if action == 'Approve':
        process_void_transaction(
            tenant=tenant,
            branch_id=void_req.branch_id,
            order_id=void_req.order.id,
            requested_by=void_req.requested_by,
            authorized_by=user,
            reason=void_req.reason
        )

        # Update Request Trail
        void_req.status = 'Approved'
        void_req.reviewed_by = user
        void_req.reviewed_at = timezone.now()
        void_req.save()

        return void_req


@transaction.atomic
def reverse_debt_payment_service(*, payment_id: int, user, reason: str = "") -> Payment:
    """
    Reverses a customer debt payment. Handles the operational customer ledger
    and delegates General Ledger (double-entry) updates to the accounting app.
    """
    try:
        payment = Payment.objects.select_for_update().get(
            reference_code=payment_id,
            tenant=user.tenant,
            transaction_type='Debt Payment'
        )
    except Payment.DoesNotExist:
        raise ValidationError("Debt payment record not found.")

    if payment.status == 'Voided':
        raise ValidationError("This payment has already been voided.")
    if payment.status != 'Completed':
        raise ValidationError(f"Cannot reverse payment with status: {payment.status}")

    # 1. Restore the customer's debt balance
    customer = Customer.objects.select_for_update().get(id=payment.customer_id)
    customer.current_debt += payment.amount
    customer.save(update_fields=['current_debt', 'updated_at'])

    # 2. Log in the standalone Customer Ledger (Sales App)
    notes = f"Reversal of Payment #{payment.id}."
    if reason:
        notes += f" Reason: {reason}"
        
    CustomerLedger.objects.create(
        tenant=user.tenant,
        branch=payment.branch,
        customer=customer,
        transaction_type='Reversal',
        amount=payment.amount,
        balance_after=customer.current_debt,
        reference_id=str(payment.id),
        processed_by=user,
        notes=notes
    )

    # 3. Mark the operational payment as voided
    payment.status = 'Voided'
    payment.save(update_fields=['status', 'updated_at'])

    # 4. Delegate strict Double-Entry General Ledger updates to the Accounting app
    reverse_debt_payment_journal_service(
        tenant=user.tenant,
        payment=payment,
        user=user,
        reason=reason
    )

    return payment




def _generate_bad_debt_ref(prefix: str) -> str:
    suffix = ''.join(random.choices(string.ascii_uppercase + string.digits, k=6))
    return f"{prefix}-{suffix}"


@transaction.atomic
def write_off_bad_debt_service(
    *,
    user,
    customer_id: str,
    amount: Decimal,
    reason: str,
    branch_id: str = None,
    write_off_date=None,
    suspend_credit: bool = False,
):
    """
    Writes off all or part of a customer's outstanding debt as uncollectible.
    Atomically updates Customer, CustomerLedger, BadDebtWriteOff, and the General Ledger.
    """
    admin_roles = ['Admin', 'Super_Admin', 'Tenant_Admin']
    if getattr(user, 'role', '') not in admin_roles and not user.is_superuser:
        raise ValidationError("Only Tenant Admins can authorize bad debt write-offs.")

    amount = Decimal(str(amount))
    if amount <= Decimal('0.00'):
        raise ValidationError("Write-off amount must be greater than zero.")

    if not reason or not reason.strip():
        raise ValidationError("A reason is required to write off bad debt.")

    branch = None
    if branch_id:
        branch = Branch.objects.filter(id=branch_id, tenant=user.tenant).first()
        if not branch:
            raise ValidationError("Invalid branch selected.")

    posting_date = write_off_date or timezone.now().date()

    # Lock customer row to prevent concurrent payment/sale race conditions
    customer = Customer.objects.select_for_update().filter(
        id=customer_id,
        tenant=user.tenant
    ).first()
    if not customer:
        raise ValidationError("Customer not found.")

    if customer.current_debt <= Decimal('0.00'):
        raise ValidationError("This customer has no outstanding debt to write off.")

    if amount > customer.current_debt:
        raise ValidationError(
            f"Write-off amount ({amount}) exceeds customer's outstanding debt ({customer.current_debt})."
        )

    # 1. Update Customer Balance (and optionally freeze credit)
    customer.current_debt -= amount
    update_fields = ['current_debt', 'updated_at']
    if suspend_credit:
        customer.credit_limit = Decimal('0.00')
        update_fields.append('credit_limit')
    customer.save(update_fields=update_fields)

    reference_code = _generate_bad_debt_ref("BDW")

    # 2. Record Customer Sub-Ledger Entry
    CustomerLedger.objects.create(
        tenant=user.tenant,
        branch=branch,
        customer=customer,
        transaction_type=CustomerLedger.TransactionType.BAD_DEBT_WRITE_OFF,
        amount=amount,
        balance_after=customer.current_debt,
        reference_id=reference_code,
        processed_by=user,
        notes=f"Bad debt write-off: {reason.strip()}",
    )

    # 3. Post General Ledger Entry (raises ValidationError & rolls back if period is closed)
    accounting_result = record_bad_debt_write_off_accounting(
        tenant=user.tenant,
        branch=branch,
        reference_id=reference_code,
        customer_name=customer.name,
        amount=amount,
        reason=reason.strip(),
        posting_date=posting_date,
    )

    # 4. Create Audit Record
    write_off = BadDebtWriteOff.objects.create(
        tenant=user.tenant,
        reference_code=reference_code,
        customer=customer,
        branch=branch,
        amount=amount,
        write_off_date=posting_date,
        reason=reason.strip(),
        status=BadDebtWriteOff.Status.ACTIVE,
        approved_by=user,
        journal_entry=accounting_result.get('journal_entry'),
    )

    return write_off, accounting_result


@transaction.atomic
def recover_bad_debt_service(
    *,
    user,
    write_off_id: int,
    branch_id: str,
    amount: Decimal,
    method: str,
    notes: str = "",
    recovery_date=None,
):
    """
    Records a full or partial recovery against a previously written-off bad debt.
    Logs a Payment for drawer/EOD reconciliation and posts Dr Cash/Bank, Cr Bad Debt Recovery.
    """
    amount = Decimal(str(amount))
    if amount <= Decimal('0.00'):
        raise ValidationError("Recovery amount must be greater than zero.")

    valid_methods = ['Cash', 'POS', 'Transfer']
    if method not in valid_methods:
        raise ValidationError(f"Invalid payment method. Must be one of: {', '.join(valid_methods)}.")

    branch = Branch.objects.filter(id=branch_id, tenant=user.tenant).first()
    if not branch:
        raise ValidationError("Invalid branch selected.")

    admin_roles = ['Admin', 'Super_Admin', 'Tenant_Admin']
    if getattr(user, 'role', '') not in admin_roles and not user.is_superuser:
        if str(user.branch_id) != str(branch.id):
            raise ValidationError("You can only record bad debt recoveries for your own branch.")

    # Lock the write-off record to prevent over-recovery under concurrent requests
    write_off = BadDebtWriteOff.objects.select_for_update().select_related('customer').filter(
        id=write_off_id,
        tenant=user.tenant
    ).first()
    if not write_off:
        raise ValidationError("Bad debt write-off record not found.")

    if write_off.status == BadDebtWriteOff.Status.REVERSED:
        raise ValidationError("Cannot record recovery on a reversed write-off.")

    if write_off.status == BadDebtWriteOff.Status.FULLY_RECOVERED:
        raise ValidationError("This bad debt has already been fully recovered.")

    remaining = write_off.remaining_unrecovered
    if amount > remaining:
        raise ValidationError(
            f"Recovery amount ({amount}) exceeds remaining unrecovered balance ({remaining})."
        )

    posting_date = recovery_date or timezone.now().date()
    recovery_ref = _generate_bad_debt_ref("BDR")

    # 1. Update Write-Off Recovery Progress
    write_off.recovered_amount += amount
    if write_off.recovered_amount >= write_off.amount:
        write_off.status = BadDebtWriteOff.Status.FULLY_RECOVERED
    else:
        write_off.status = BadDebtWriteOff.Status.PARTIALLY_RECOVERED
    write_off.save(update_fields=['recovered_amount', 'status', 'updated_at'])

    # 2. Record Payment (ensures Cash Drawer / Shift / EOD reports capture the inflow)
    payment = Payment.objects.create(
        tenant=user.tenant,
        branch=branch,
        customer=write_off.customer,
        processed_by=user,
        transaction_type=Payment.Transactiontype.BAD_DEBT_RECOVERY,
        method=method,
        amount=amount,
        reference_code=recovery_ref,
        status='Completed',
    )

    # 3. Record Informational Entry on Customer Ledger (current_debt remains unchanged)
    CustomerLedger.objects.create(
        tenant=user.tenant,
        branch=branch,
        customer=write_off.customer,
        transaction_type=CustomerLedger.TransactionType.BAD_DEBT_RECOVERY,
        amount=amount,
        balance_after=write_off.customer.current_debt,
        reference_id=recovery_ref,
        processed_by=user,
        notes=notes.strip() or f"Recovery against write-off {write_off.reference_code} via {method}",
    )

    # 4. Post General Ledger Entry
    accounting_result = record_bad_debt_recovery_accounting(
        tenant=user.tenant,
        branch=branch,
        reference_id=recovery_ref,
        customer_name=write_off.customer.name,
        amount=amount,
        payment_method=method,
        posting_date=posting_date,
    )

    return write_off, payment, accounting_result


@transaction.atomic
def reverse_bad_debt_write_off_service(*, user, write_off_id: int, reason: str):
    """
    Reverses an erroneous bad debt write-off (only allowed if no recovery has been collected).
    Restores the customer's debt balance and reverses the linked GL Journal Entry.
    """
    admin_roles = ['Admin', 'Super_Admin', 'Tenant_Admin']
    if getattr(user, 'role', '') not in admin_roles and not user.is_superuser:
        raise ValidationError("Only Tenant Admins can reverse bad debt write-offs.")

    if not reason or not reason.strip():
        raise ValidationError("A reason is required to reverse a bad debt write-off.")

    write_off = BadDebtWriteOff.objects.select_for_update().filter(
        id=write_off_id,
        tenant=user.tenant
    ).first()
    if not write_off:
        raise ValidationError("Bad debt write-off record not found.")

    if write_off.status == BadDebtWriteOff.Status.REVERSED:
        raise ValidationError("This write-off has already been reversed.")

    if write_off.recovered_amount > Decimal('0.00'):
        raise ValidationError(
            "Cannot reverse a write-off that already has recorded recoveries."
        )

    customer = Customer.objects.select_for_update().get(
        id=write_off.customer_id,
        tenant=user.tenant
    )

    # 1. Restore Customer Debt
    customer.current_debt += write_off.amount
    customer.save(update_fields=['current_debt', 'updated_at'])

    # 2. Mark Write-Off as Reversed
    write_off.status = BadDebtWriteOff.Status.REVERSED
    write_off.reversed_by = user
    write_off.reversed_at = timezone.now()
    write_off.reversal_reason = reason.strip()
    write_off.save(update_fields=['status', 'reversed_by', 'reversed_at', 'reversal_reason', 'updated_at'])

    # 3. Record Customer Ledger Reversal
    CustomerLedger.objects.create(
        tenant=user.tenant,
        branch=write_off.branch,
        customer=customer,
        transaction_type=CustomerLedger.TransactionType.BAD_DEBT_REVERSAL,
        amount=write_off.amount,
        balance_after=customer.current_debt,
        reference_id=f"REV-{write_off.reference_code}",
        processed_by=user,
        notes=f"Reversal of write-off {write_off.reference_code}: {reason.strip()}",
    )

    # 4. Reverse Linked GL Entry (if one was posted)
    reversal_entry = None
    if write_off.journal_entry_id:
        reversal_entry = reverse_journal_entry_service(
            user=user,
            journal_entry_id=write_off.journal_entry_id,
        )

    return write_off, reversal_entry