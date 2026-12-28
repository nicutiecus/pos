from rest_framework import serializers
from .models import ( Payment, SalesOrder, SaleItem, 
                    Customer, CustomerLedger, ShiftReport, PaymentMethodChoices, BadDebtWriteOff)
from decimal import Decimal

class SaleItemDetailSerializer(serializers.ModelSerializer):
    product_name = serializers.CharField(source='product.name', read_only=True)
    
    class Meta:
        model = SaleItem
        fields = ['product_name', 'quantity', 'unit_price', 'subtotal']

class SaleItemSerializer(serializers.Serializer):
    product_id = serializers.UUIDField()
    quantity = serializers.DecimalField(max_digits=10, decimal_places=2)



class PaymentSerializer(serializers.Serializer):
    amount = serializers.DecimalField(max_digits=12, decimal_places=2)
    method = serializers.ChoiceField(choices=PaymentMethodChoices.choices)
    reference_code = serializers.CharField(required=False, allow_blank=True)

class CreateSaleSerializer(serializers.Serializer):
    branch_id = serializers.UUIDField()
    customer_id = serializers.CharField(required=False, allow_null=True)
    items = SaleItemSerializer(many=True)
    payments = serializers.ListField(child=PaymentSerializer(), required=False) # Optional (e.g. Credit Sale)
    discount_amount = serializers.DecimalField(
        max_digits=12, 
        decimal_places=2, 
        default=0.00, 
        min_value=0.00 # Prevent negative discounts
    )

class PaymentDetailSerializer(serializers.ModelSerializer):
    class Meta:
        model = Payment
        fields = ['method', 'amount', 'reference_code', 'created_at']

class SalesOrderListSerializer(serializers.ModelSerializer):

    cashier_name = serializers.CharField(source='user.email', read_only=True)
    customer_name = serializers.CharField(source='customer.name', read_only=True)
    branch_name = serializers.CharField(source='branch.name', read_only=True)
    formatted_date = serializers.DateTimeField(source='created_at', format="%Y-%m-%d %H:%M")
    payment_method = serializers.SerializerMethodField()

    class Meta:
        model = SalesOrder
        fields = [
            'id', 'branch_name', 'cashier_name', 
            'customer_name', 'total_amount', 'amount_paid', 
            'payment_status', 'formatted_date', 'payment_method'
        ]
    def get_payment_method(self, obj):
        # Grab the method from every payment attached to this order
        methods = [payment.method for payment in obj.payments.all()]
        
        # Use set() to remove duplicates (e.g., if they made two separate "Cash" payments)
        # Then join them into a clean string for the frontend table
        return ", ".join(set(methods)) if methods else "None"

class SalesOrderDetailSerializer(serializers.ModelSerializer):
    items = SaleItemDetailSerializer(many=True, read_only=True)
    payments = PaymentDetailSerializer(many=True, read_only=True)
    
    cashier_name = serializers.CharField(source='user.email', read_only=True)
    customer_name = serializers.CharField(source='customer.name', read_only=True)
    branch_name = serializers.CharField(source='branch.name', read_only=True)
    formatted_date = serializers.DateTimeField(source='created_at', format="%Y-%m-%d %H:%M")

    class Meta:
        model = SalesOrder
        fields = [
            'id', 'branch_name', 'cashier_name', 'customer_name', 
            'total_amount', 'amount_paid', 'payment_status', 
            'formatted_date', 'items', 'payments', 'customer_snapshot','discount_amount'
        ]



#Customer CRUD Serializer
class CustomerSerializer(serializers.ModelSerializer):
    branch_specific_debt = serializers.DecimalField(
        source='calculated_branch_debt', 
        max_digits=12, 
        decimal_places=2, 
        read_only=True,
        default=0.00
    )
    class Meta:
        
        model = Customer
        fields = ['id', 'name', 'phone', 'email', 'credit_limit', 'current_debt', 'branch_specific_debt']
        read_only_fields = ['current_debt'] # Debt is calculated, never set manually

# Pay Debt Input Serializer
class PayDebtSerializer(serializers.Serializer):
    branch_id = serializers.UUIDField()
    amount = serializers.DecimalField(max_digits=12, decimal_places=2)
    method = serializers.CharField(max_length=50) # Cash, Transfer, etc.
    notes = serializers.CharField(required=False, allow_blank=True)
    

# Ledger History Serializer
class CustomerLedgerSerializer(serializers.ModelSerializer):
    formatted_date = serializers.DateTimeField(source='created_at', format="%Y-%m-%d %H:%M")
    payment_method= serializers.CharField(read_only=True)
    
    class Meta:
        model = CustomerLedger
        fields = [
            'id', 'transaction_type', 'amount', 
            'balance_after', 'reference_id', 'notes', 'formatted_date', 'created_at',
            'payment_method'
        ]

class CloseShiftSerializer(serializers.Serializer):
    shift_id = serializers.CharField()
    declared_cash = serializers.DecimalField(max_digits=12, decimal_places=2)
    expected_cash = serializers.DecimalField(max_digits=12, decimal_places=2)
    variance = serializers.DecimalField(max_digits=12, decimal_places=2)
    notes = serializers.CharField(required=False, allow_blank=True)



class ShiftReportSerializer(serializers.ModelSerializer):
    cashier_name = serializers.SerializerMethodField()
    branch_name = serializers.CharField(source='branch.name', read_only=True)
    
    # Format timestamps nicely for the UI
    formatted_start_time = serializers.DateTimeField(source='start_time', format="%d-%b-%Y %I:%M %p", read_only=True)
    formatted_end_time = serializers.DateTimeField(source='end_time', format="%d-%b-%Y %I:%M %p", read_only=True)

    class Meta:
        model = ShiftReport
        fields = [
            'id', 
            'shift_code', 
            'branch_name', 
            'cashier_name',
            'formatted_start_time', 
            'formatted_end_time', 
            'status',
            'order_count', 
            'expected_cash', 
            'declared_cash', 
            'variance',
            'expected_pos', 
            'expected_transfer', 
            'total_revenue',
            'notes'
        ]

    def get_cashier_name(self, obj):
        if obj.cashier:
            return obj.cashier.get_full_name() or obj.cashier.email
        return "Unknown"
    

class SalesPaymentListSerializer(serializers.ModelSerializer):

    customer_name = serializers.CharField(source='customer.name', read_only=True)
    branch_name = serializers.CharField(source='branch.name', read_only=True)
    cashier_name = serializers.DateTimeField(source='processed_by.email', read_only=True)
    formatted_date = serializers.DateTimeField(source='created_at', format="%Y-%m-%d %H:%M")

    class Meta:
        model = Payment
        fields = [
            'id', 'branch_name', 'cashier_name', 
            'customer_name', 'amount', 'method', 'transaction_type',
            'reference_code', 'formatted_date'
        ]


    """def get_payment_method(self, obj):
        # Grab the method from every payment attached to this order
        methods = [payment.method for payment in obj.payments.all()]
        
        # Use set() to remove duplicates (e.g., if they made two separate "Cash" payments)
        # Then join them into a clean string for the frontend table
        return ", ".join(set(methods)) if methods else "None"

        """




class BadDebtWriteOffCreateSerializer(serializers.Serializer):
    customer_id = serializers.CharField(max_length=50)
    branch_id = serializers.UUIDField(required=False, allow_null=True)
    amount = serializers.DecimalField(max_digits=12, decimal_places=2, min_value=Decimal('0.01'))
    reason = serializers.CharField(max_length=1000)
    write_off_date = serializers.DateField(required=False, allow_null=True)
    suspend_credit = serializers.BooleanField(default=False)


class BadDebtRecoverySerializer(serializers.Serializer):
    branch_id = serializers.UUIDField()
    amount = serializers.DecimalField(max_digits=12, decimal_places=2, min_value=Decimal('0.01'))
    method = serializers.ChoiceField(choices=['Cash', 'POS', 'Transfer'])
    notes = serializers.CharField(max_length=500, required=False, allow_blank=True, default="")
    recovery_date = serializers.DateField(required=False, allow_null=True)


class BadDebtReversalSerializer(serializers.Serializer):
    reason = serializers.CharField(max_length=1000)


class BadDebtWriteOffListSerializer(serializers.ModelSerializer):
    customer_name = serializers.CharField(source='customer.name', read_only=True)
    customer_phone = serializers.CharField(source='customer.phone', read_only=True)
    branch_name = serializers.CharField(source='branch.name', read_only=True, default=None)
    approved_by_name = serializers.SerializerMethodField()
    remaining_unrecovered = serializers.DecimalField(
        max_digits=12, decimal_places=2, read_only=True
    )

    class Meta:
        model = BadDebtWriteOff
        fields = [
            'id',
            'reference_code',
            'customer',
            'customer_name',
            'customer_phone',
            'branch',
            'branch_name',
            'amount',
            'recovered_amount',
            'remaining_unrecovered',
            'write_off_date',
            'reason',
            'status',
            'approved_by_name',
            'journal_entry',
            'reversal_reason',
            'reversed_at',
            'created_at',
        ]

    def get_approved_by_name(self, obj):
        if obj.approved_by:
            return obj.approved_by.get_full_name() or obj.approved_by.email
        return "System"