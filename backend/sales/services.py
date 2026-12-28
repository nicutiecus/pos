from django.db import transaction
from django.core.exceptions import ValidationError
from django.http import Http404
from django.utils import timezone
from decimal import Decimal, ROUND_DOWN
from common.models import Branch, TenantSettings
from common.selectors import get_tenant_settings
from inventory.models import Product, InventoryBatch, InventoryLog
from sales.models import SalesOrder, SaleItem, Payment, Customer, CustomerLedger
import random
import string
from .models import ShiftReport
from .selectors import (
    get_current_shift_data,
    get_customer_branch_debts,
    get_customer_branch_debt,
    get_customer_ledger_debt,
)
from .models import VoidRequest
from .models import (
    BadDebtWriteOff,
    BadDebtWriteOffReversal,
    BadDebtRecovery,
    PaymentMethodChoices,
)
from accounting.services import (
    record_customer_debt_payment_accounting,
    record_sale_accounting,
    record_void_sale_accounting,
    reverse_debt_payment_journal_service,
    record_bad_debt_writeoff_accounting,
    record_bad_debt_reversal_accounting,
    record_bad_debt_recovery_accounting,
    get_writeoff_accounting_state,
    build_writeoff_accounting_message,
    is_accounting_strict_mode,
    is_accounting_enabled as accounting_state_is_enabled,
    get_bad_debt_accounting_missing_accounts,
    get_bad_debt_recovery_missing_accounts,
)





def generate_receipt_ref(transaction_type):
    """Generates a short, unique reference like PAY-8X92B"""
    suffix = ''.join(random.choices(string.ascii_uppercase + string.digits, k=5))
    return f"{transaction_type}-{suffix}"


@transaction.atomic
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
            # Lock & calculate debt from the customer ledger, not the cached field.
            customer_obj = Customer.objects.select_for_update().get(id=customer.id)
            current_ledger_debt = get_customer_ledger_debt(
                tenant=user.tenant,
                customer_id=customer.id,
            )
            if (current_ledger_debt + debt_amount) > customer_obj.credit_limit:
                raise ValidationError(
                    f"Credit limit exceeded. Available: {_format_money(max(customer_obj.credit_limit - current_ledger_debt, Decimal('0.00')))}"
                )

            customer_obj.current_debt = current_ledger_debt + debt_amount
            customer_obj.save(update_fields=['current_debt', 'updated_at'])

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

        current_ledger_debt = get_customer_ledger_debt(
            tenant=user.tenant,
            customer_id=customer.id,
        )
        if amount_decimal > current_ledger_debt:
            raise ValidationError(f"Amount exceeds debt. Outstanding: {_format_money(current_ledger_debt)}")

        # 1. Update Debt cache from the ledger-derived balance
        customer.current_debt = current_ledger_debt - amount_decimal
        customer.save(update_fields=['current_debt', 'updated_at'])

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

        accounting_result = record_customer_debt_payment_accounting(
            tenant=user.tenant,
            branch=branch,
            payment_reference=invoice_number,
            amount=amount_decimal,
            payment_method=method,
            customer=customer,
        )
        ledger.accounting_warning = (accounting_result or {}).get('warning') or ''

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
        current_ledger_debt = get_customer_ledger_debt(
            tenant=tenant,
            customer_id=customer.id,
        )
        customer.current_debt = current_ledger_debt - debt_amount
        customer.save(update_fields=['current_debt', 'updated_at'])
        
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

    # 1. Restore the customer's debt balance from the ledger
    customer = Customer.objects.select_for_update().get(id=payment.customer_id)
    current_ledger_debt = get_customer_ledger_debt(
        tenant=user.tenant,
        customer_id=customer.id,
    )
    customer.current_debt = current_ledger_debt + payment.amount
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


WRITEOFF_ALLOWED_ROLES = ['Admin', 'Super_Admin', 'Tenant_Admin', 'Branch_Manager']
WRITEOFF_ADMIN_ROLES = ['Admin', 'Super_Admin', 'Tenant_Admin']
WRITEOFF_RECOVERY_METHODS = ['Cash', 'POS', 'Transfer']


class LedgerOnlyConfirmationRequired(ValidationError):
    """Soft-mode write-off needs explicit confirmation to post in the customer ledger only."""


def _format_money(value):
    return f"₦{Decimal(value):,.2f}"


def _validate_writeoff_actor(user):
    if getattr(user, 'role', '') not in WRITEOFF_ALLOWED_ROLES and not getattr(user, 'is_superuser', False):
        raise ValidationError("You do not have permission to manage bad debt write-offs.")


def _is_writeoff_admin(user):
    return (
        getattr(user, 'role', '') in WRITEOFF_ADMIN_ROLES
        or getattr(user, 'is_superuser', False)
    )


def _resolve_writeoff_branch(*, user, branch_id=None, fallback_branch=None):
    branch = None
    if branch_id:
        branch = Branch.objects.filter(id=branch_id, tenant=user.tenant).first()
        if not branch:
            raise ValidationError("Invalid branch.")
    else:
        branch = fallback_branch or getattr(user, 'branch', None)

    if not branch:
        raise ValidationError("A branch is required for this operation.")

    if not _is_writeoff_admin(user):
        if getattr(user, 'branch_id', None) and branch.id != user.branch_id:
            raise ValidationError("You can only perform this action for your assigned branch.")
        if not getattr(user, 'branch_id', None):
            raise ValidationError("You do not have a branch assigned, so you cannot perform this action.")

    return branch


def _get_writeoff_for_actor(user, write_off_id):
    try:
        write_off = BadDebtWriteOff.objects.select_for_update().get(
            id=write_off_id,
            tenant=user.tenant,
        )
    except BadDebtWriteOff.DoesNotExist:
        raise Http404("Bad debt write-off not found.")

    if not _is_writeoff_admin(user):
        if not getattr(user, 'branch_id', None) or write_off.branch_id != user.branch_id:
            raise Http404("Bad debt write-off not found.")

    return write_off


def recalculate_writeoff_status(write_off):
    reversed_amount = write_off.reversed_amount
    recovered_amount = write_off.recovered_amount
    total_amount = write_off.amount

    if reversed_amount == 0 and recovered_amount == 0:
        status = BadDebtWriteOff.Status.ACTIVE
    elif reversed_amount > 0 and recovered_amount == 0 and reversed_amount == total_amount:
        status = BadDebtWriteOff.Status.REVERSED
    elif reversed_amount > 0 and recovered_amount == 0:
        status = BadDebtWriteOff.Status.PARTIALLY_REVERSED
    elif reversed_amount == 0 and recovered_amount > 0 and recovered_amount == total_amount:
        status = BadDebtWriteOff.Status.RECOVERED
    elif reversed_amount == 0 and recovered_amount > 0:
        status = BadDebtWriteOff.Status.PARTIALLY_RECOVERED
    else:
        status = BadDebtWriteOff.Status.MIXED

    write_off.status = status
    write_off.save(update_fields=['status', 'reversed_amount', 'recovered_amount', 'updated_at'])
    return write_off


def _build_writeoff_allocations(
    *,
    user,
    customer,
    amount_decimal,
    branch_id=None,
    allocations=None,
):
    """Returns a list of (Branch, Decimal) allocations for a write-off."""
    if not _is_writeoff_admin(user):
        branch = _resolve_writeoff_branch(user=user, branch_id=branch_id)
        if allocations:
            if len(allocations) != 1:
                raise ValidationError(
                    "Branch managers can only write off debt for their assigned branch."
                )
            allocation = allocations[0]
            if (
                str(allocation['branch_id']) != str(branch.id)
                or Decimal(str(allocation['amount'])) != amount_decimal
            ):
                raise ValidationError(
                    "Branch managers can only write off debt for their assigned branch."
                )
        return [(branch, amount_decimal)]

    if allocations:
        if branch_id:
            raise ValidationError("Choose either a branch or a branch breakdown, not both.")

        resolved = []
        seen_branch_ids = set()
        total = Decimal('0.00')

        for allocation in allocations:
            branch = Branch.objects.filter(
                id=allocation['branch_id'],
                tenant=user.tenant,
            ).first()
            if not branch:
                raise ValidationError("One of the selected branches could not be found.")
            if branch.id in seen_branch_ids:
                raise ValidationError("Each branch can only be selected once.")

            allocation_amount = Decimal(str(allocation['amount']))
            if allocation_amount <= 0:
                raise ValidationError("Each branch amount must be greater than zero.")

            seen_branch_ids.add(branch.id)
            resolved.append((branch, allocation_amount))
            total += allocation_amount

        if total != amount_decimal:
            raise ValidationError(
                f"The branch amounts must add up to the total write-off amount of {_format_money(amount_decimal)}."
            )
        return resolved

    if branch_id:
        branch = _resolve_writeoff_branch(user=user, branch_id=branch_id)
        return [(branch, amount_decimal)]

    # Admin did not choose a branch: automatically split proportionally across
    # branches where this customer currently owes money.
    branch_debts = get_customer_branch_debts(
        tenant=user.tenant,
        customer_id=customer.id,
        positive_only=True,
    )
    if not branch_debts:
        raise ValidationError("This customer has no outstanding debt in any branch.")

    total_debt = sum((item['debt'] for item in branch_debts), Decimal('0.00'))
    if amount_decimal > total_debt:
        raise ValidationError(
            f"This customer only owes {_format_money(total_debt)} across all branches."
        )

    branches_by_id = {
        branch.id: branch
        for branch in Branch.objects.filter(
            id__in=[item['branch_id'] for item in branch_debts],
            tenant=user.tenant,
        )
    }

    allocated = {}
    remaining = amount_decimal
    for item in branch_debts:
        share = (
            amount_decimal * item['debt'] / total_debt
        ).quantize(Decimal('0.01'), rounding=ROUND_DOWN)
        share = min(share, item['debt'], remaining)
        allocated[item['branch_id']] = share
        remaining -= share

    for item in branch_debts:
        if remaining <= 0:
            break
        capacity = item['debt'] - allocated[item['branch_id']]
        if capacity <= 0:
            continue
        addition = min(capacity, remaining)
        allocated[item['branch_id']] += addition
        remaining -= addition

    if remaining > 0:
        raise ValidationError("Unable to allocate the write-off across branch debts.")

    return [
        (branches_by_id[item['branch_id']], allocated[item['branch_id']])
        for item in branch_debts
        if item['branch_id'] in branches_by_id and allocated[item['branch_id']] > 0
    ]


@transaction.atomic
def write_off_customer_debt_service(
    *,
    user,
    customer_id: str,
    amount,
    reason: str,
    branch_id=None,
    allocations=None,
    posting_date=None,
    approved_by_id=None,
    confirm_ledger_only=False,
):
    """
    Writes off all or part of a customer's outstanding debt using the direct write-off method.
    A Tenant Admin may split one write-off across multiple branches; the backend creates
    one branch-specific write-off, customer ledger row, and journal entry per branch.

    When accounting is enabled but the GL cannot safely take the write-off (missing
    mappings or the debt is not in the GL yet), soft mode requires
    confirm_ledger_only=True and records the write-off in the customer ledger only.
    Strict mode always blocks it.
    """
    _validate_writeoff_actor(user)

    reason = (reason or '').strip()
    if not reason:
        raise ValidationError("A reason is required to write off debt.")

    amount_decimal = Decimal(str(amount))
    if amount_decimal <= 0:
        raise ValidationError("Write-off amount must be greater than zero.")

    try:
        customer = Customer.objects.select_for_update().get(id=customer_id, tenant=user.tenant)
    except Customer.DoesNotExist:
        raise Http404("Customer not found.")

    total_ledger_debt = get_customer_ledger_debt(
        tenant=user.tenant,
        customer_id=customer.id,
    )
    if amount_decimal > total_ledger_debt:
        raise ValidationError(
            f"This customer only owes {_format_money(total_ledger_debt)} in total, so you cannot write off more than that."
        )

    resolved_allocations = _build_writeoff_allocations(
        user=user,
        customer=customer,
        amount_decimal=amount_decimal,
        branch_id=branch_id,
        allocations=allocations,
    )

    # Every allocation must be valid against that branch's own ledger debt.
    for branch, allocation_amount in resolved_allocations:
        branch_debt = get_customer_branch_debt(
            tenant=user.tenant,
            customer_id=customer.id,
            branch_id=branch.id,
        )
        if allocation_amount > branch_debt:
            raise ValidationError(
                f"You can write off at most {_format_money(branch_debt)} for {branch.name}. "
                f"This customer owes {_format_money(branch_debt)} at that branch."
            )

    approved_by = None
    if approved_by_id:
        from django.contrib.auth import get_user_model
        UserModel = get_user_model()
        approved_by = UserModel.objects.filter(id=approved_by_id, tenant=user.tenant).first()
        if not approved_by:
            raise ValidationError("Approver not found.")

    accounting_state = get_writeoff_accounting_state(
        tenant=user.tenant,
        customer=customer,
        amount=amount_decimal,
    )
    accounting_warning = ''
    if accounting_state['accounting_enabled'] and not accounting_state['can_post']:
        accounting_warning = build_writeoff_accounting_message(user=user, state=accounting_state)
        if is_accounting_strict_mode(user.tenant):
            raise ValidationError(accounting_warning)
        if not confirm_ledger_only:
            raise LedgerOnlyConfirmationRequired(accounting_warning)
    should_post_accounting = accounting_state['can_post']

    write_offs = []
    running_ledger_debt = total_ledger_debt
    for branch, allocation_amount in resolved_allocations:
        debt_before = running_ledger_debt
        debt_after = debt_before - allocation_amount
        running_ledger_debt = debt_after

        write_off = BadDebtWriteOff.objects.create(
            tenant=user.tenant,
            branch=branch,
            customer=customer,
            amount=allocation_amount,
            debt_before=debt_before,
            debt_after=debt_after,
            reason=reason,
            status=BadDebtWriteOff.Status.ACTIVE,
            reversed_amount=Decimal('0.00'),
            recovered_amount=Decimal('0.00'),
            created_by=user,
            approved_by=approved_by,
        )

        customer.current_debt = debt_after
        customer.save(update_fields=['current_debt', 'updated_at'])

        CustomerLedger.objects.create(
            tenant=user.tenant,
            branch=branch,
            customer=customer,
            transaction_type=CustomerLedger.TransactionType.WRITE_OFF,
            amount=allocation_amount,
            balance_after=debt_after,
            reference_id=write_off.reference_number,
            notes=reason,
            processed_by=user,
        )

        journal_entry = None
        if should_post_accounting:
            journal_entry = record_bad_debt_writeoff_accounting(
                tenant=user.tenant,
                branch=branch,
                customer=customer,
                amount=allocation_amount,
                reference_number=write_off.reference_number,
                posting_date=posting_date,
            )

        write_off.journal_entry = journal_entry
        write_off.save(update_fields=['journal_entry', 'updated_at'])
        # Transient (not persisted) message used by the API response so the
        # user is told clearly when no accounting entry was created.
        write_off.accounting_warning = accounting_warning

        write_offs.append(write_off)

    return write_offs


@transaction.atomic
def reverse_bad_debt_writeoff_service(
    *,
    user,
    write_off_id,
    amount,
    reason: str,
    branch_id=None,
    posting_date=None,
):
    """
    Reverses all or part of a write-off, restoring the amount to customer debt and Accounts Receivable.
    """
    _validate_writeoff_actor(user)

    reason = (reason or '').strip()
    if not reason:
        raise ValidationError("A reason is required to reverse a write-off.")

    amount_decimal = Decimal(str(amount))
    if amount_decimal <= 0:
        raise ValidationError("Reversal amount must be greater than zero.")

    write_off = _get_writeoff_for_actor(user, write_off_id)

    remaining = write_off.amount - write_off.reversed_amount - write_off.recovered_amount
    if amount_decimal > remaining:
        raise ValidationError(
            f"You can only reverse up to {_format_money(remaining)} because that is the remaining written-off balance."
        )

    if branch_id and str(branch_id) != str(write_off.branch_id):
        raise ValidationError("This reversal must be posted to the branch where the write-off was recorded.")
    branch = write_off.branch

    customer = Customer.objects.select_for_update().get(id=write_off.customer_id, tenant=user.tenant)
    current_ledger_debt = get_customer_ledger_debt(
        tenant=user.tenant,
        customer_id=customer.id,
    )

    reversal = BadDebtWriteOffReversal.objects.create(
        tenant=user.tenant,
        write_off=write_off,
        amount=amount_decimal,
        reason=reason,
        branch=branch,
        created_by=user,
    )

    customer.current_debt = current_ledger_debt + amount_decimal
    customer.save(update_fields=['current_debt', 'updated_at'])

    CustomerLedger.objects.create(
        tenant=user.tenant,
        branch=branch,
        customer=customer,
        transaction_type=CustomerLedger.TransactionType.WRITE_OFF_REVERSAL,
        amount=amount_decimal,
        balance_after=customer.current_debt,
        reference_id=write_off.reference_number,
        notes=reason,
        processed_by=user,
    )

    accounting_warning = ''
    journal_entry = None
    if write_off.journal_entry_id:
        # The original write-off is in the GL, so the reversal must be posted
        # too. If the accounts needed for that are missing, block instead of
        # silently leaving the books unbalanced.
        missing_accounts = get_bad_debt_accounting_missing_accounts(user.tenant)
        if missing_accounts:
            accounts = ', '.join(missing_accounts)
            action = (
                f"Go to Accounting Settings and set up these accounts: {accounts}."
                if _is_writeoff_admin(user)
                else f"Ask your Tenant Admin to set up these accounts in Accounting Settings: {accounts}."
            )
            raise ValidationError(
                "This write-off was posted to accounting, so its reversal must also be posted, "
                f"but these accounts are not set up: {accounts}. {action}"
            )
        journal_entry = record_bad_debt_reversal_accounting(
            tenant=user.tenant,
            branch=branch,
            customer=customer,
            amount=amount_decimal,
            reference_number=write_off.reference_number,
            posting_date=posting_date,
        )
    elif accounting_state_is_enabled(user.tenant):
        # Original write-off was customer-ledger-only; reversal stays ledger-only too.
        accounting_warning = (
            "The original write-off was recorded in the customer ledger only, so this reversal "
            "was also recorded in the customer ledger only. No accounting entry was posted."
        )

    reversal.journal_entry = journal_entry
    reversal.save(update_fields=['journal_entry', 'updated_at'])
    reversal.accounting_warning = accounting_warning

    write_off.reversed_amount += amount_decimal
    recalculate_writeoff_status(write_off)

    return reversal


@transaction.atomic
def recover_bad_debt_service(
    *,
    user,
    write_off_id,
    amount,
    method: str,
    branch_id=None,
    notes: str = '',
    posting_date=None,
):
    """
    Records a cash/POS/transfer recovery on previously written-off debt.
    Does not change customer.current_debt; creates a Payment row so shift/drawer reports see the cash.
    """
    _validate_writeoff_actor(user)

    amount_decimal = Decimal(str(amount))
    if amount_decimal <= 0:
        raise ValidationError("Recovery amount must be greater than zero.")

    if method not in WRITEOFF_RECOVERY_METHODS:
        raise ValidationError("Recovery method must be Cash, POS, or Transfer.")

    write_off = _get_writeoff_for_actor(user, write_off_id)

    remaining = write_off.amount - write_off.reversed_amount - write_off.recovered_amount
    if amount_decimal > remaining:
        raise ValidationError(
            f"You can only record a recovery up to {_format_money(remaining)} because that is the remaining written-off balance."
        )

    if branch_id and str(branch_id) != str(write_off.branch_id):
        raise ValidationError("This recovery must be posted to the branch where the write-off was recorded.")
    branch = write_off.branch

    customer = Customer.objects.get(id=write_off.customer_id, tenant=user.tenant)
    current_ledger_debt = get_customer_ledger_debt(
        tenant=user.tenant,
        customer_id=customer.id,
    )
    notes = (notes or '').strip()

    recovery = BadDebtRecovery.objects.create(
        tenant=user.tenant,
        write_off=write_off,
        customer=customer,
        branch=branch,
        amount=amount_decimal,
        method=method,
        notes=notes or None,
        received_by=user,
    )

    payment = Payment.objects.create(
        tenant=user.tenant,
        branch=branch,
        customer=customer,
        transaction_type=Payment.Transactiontype.BAD_DEBT_RECOVERY,
        method=method,
        amount=amount_decimal,
        reference_code=recovery.reference_number,
        processed_by=user,
        status=Payment.Status.COMPLETED,
    )

    CustomerLedger.objects.create(
        tenant=user.tenant,
        branch=branch,
        customer=customer,
        transaction_type=CustomerLedger.TransactionType.BAD_DEBT_RECOVERY,
        amount=amount_decimal,
        balance_after=current_ledger_debt,
        reference_id=recovery.reference_number,
        notes=notes or f"Bad debt recovery via {method}",
        processed_by=user,
    )

    accounting_warning = ''
    journal_entry = None
    if write_off.journal_entry_id:
        missing_accounts = get_bad_debt_recovery_missing_accounts(user.tenant, method)
        if missing_accounts:
            accounts = ', '.join(missing_accounts)
            action = (
                f"Go to Accounting Settings and set up these accounts: {accounts}."
                if _is_writeoff_admin(user)
                else f"Ask your Tenant Admin to set up these accounts in Accounting Settings: {accounts}."
            )
            raise ValidationError(
                "This write-off was posted to accounting, so its recovery must also be posted, "
                f"but these accounts are not set up: {accounts}. {action}"
            )
        journal_entry = record_bad_debt_recovery_accounting(
            tenant=user.tenant,
            branch=branch,
            customer=customer,
            amount=amount_decimal,
            method=method,
            reference_number=recovery.reference_number,
            posting_date=posting_date,
        )
    elif accounting_state_is_enabled(user.tenant):
        # Original write-off was customer-ledger-only; recovery stays ledger-only too.
        accounting_warning = (
            "The original write-off was recorded in the customer ledger only, so this recovery "
            "was recorded in the customer ledger and cash records only. No accounting entry was posted."
        )

    recovery.payment = payment
    recovery.journal_entry = journal_entry
    recovery.save(update_fields=['payment', 'journal_entry', 'updated_at'])
    recovery.accounting_warning = accounting_warning

    write_off.recovered_amount += amount_decimal
    recalculate_writeoff_status(write_off)

    return recovery