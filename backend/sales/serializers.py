from decimal import Decimal
from rest_framework import serializers
from .models import ( Payment, SalesOrder, SaleItem, 
                    Customer, CustomerLedger, ShiftReport, PaymentMethodChoices,
                    BadDebtWriteOff, BadDebtWriteOffReversal, BadDebtRecovery)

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
    current_debt = serializers.SerializerMethodField()
    branch_specific_debt = serializers.DecimalField(
        source='calculated_branch_debt', 
        max_digits=12, 
        decimal_places=2, 
        read_only=True,
        default=0.00
    )
    has_branch_interaction = serializers.BooleanField(read_only=True, default=False)

    class Meta:
        
        model = Customer
        fields = [
            'id', 'name', 'phone', 'email', 'credit_limit', 'current_debt',
            'branch_specific_debt', 'has_branch_interaction',
        ]

    def get_current_debt(self, obj):
        ledger_debt = getattr(obj, 'ledger_debt', None)
        if ledger_debt is None:
            from .selectors import get_customer_ledger_debt
            ledger_debt = get_customer_ledger_debt(
                tenant=obj.tenant,
                customer_id=obj.id,
            )
        value = Decimal(str(ledger_debt or '0.00')).quantize(Decimal('0.01'))
        return f"{value:.2f}"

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
    cashier_name = serializers.SerializerMethodField()
    processed_by_name = serializers.SerializerMethodField()
    formatted_date = serializers.DateTimeField(source='created_at', format="%Y-%m-%d %H:%M")

    class Meta:
        model = Payment
        fields = [
            'id', 'branch_name', 'cashier_name', 'processed_by_name',
            'customer_name', 'amount', 'method', 'transaction_type',
            'reference_code', 'formatted_date'
        ]

    def get_cashier_name(self, obj):
        if obj.processed_by:
            return obj.processed_by.get_full_name() or obj.processed_by.email
        return None

    def get_processed_by_name(self, obj):
        return self.get_cashier_name(obj)


    """def get_payment_method(self, obj):
        # Grab the method from every payment attached to this order
        methods = [payment.method for payment in obj.payments.all()]
        
        # Use set() to remove duplicates (e.g., if they made two separate "Cash" payments)
        # Then join them into a clean string for the frontend table
        return ", ".join(set(methods)) if methods else "None"

        """


class BadDebtWriteOffReversalSerializer(serializers.ModelSerializer):
    branch_name = serializers.CharField(source='branch.name', read_only=True, default=None)
    created_by_name = serializers.SerializerMethodField()
    journal_entry_reference = serializers.CharField(source='journal_entry.reference_id', read_only=True, default=None)

    class Meta:
        model = BadDebtWriteOffReversal
        fields = [
            'id', 'amount', 'reason', 'branch', 'branch_name',
            'journal_entry', 'journal_entry_reference',
            'created_by', 'created_by_name', 'created_at',
        ]

    def get_created_by_name(self, obj):
        if obj.created_by:
            return obj.created_by.get_full_name() or obj.created_by.email
        return None


class BadDebtRecoverySerializer(serializers.ModelSerializer):
    branch_name = serializers.CharField(source='branch.name', read_only=True, default=None)
    received_by_name = serializers.SerializerMethodField()
    journal_entry_reference = serializers.CharField(source='journal_entry.reference_id', read_only=True, default=None)

    class Meta:
        model = BadDebtRecovery
        fields = [
            'id', 'amount', 'method', 'reference_number', 'notes',
            'branch', 'branch_name', 'payment',
            'journal_entry', 'journal_entry_reference',
            'received_by', 'received_by_name', 'created_at',
        ]

    def get_received_by_name(self, obj):
        if obj.received_by:
            return obj.received_by.get_full_name() or obj.received_by.email
        return None


class BadDebtWriteOffListSerializer(serializers.ModelSerializer):
    customer_name = serializers.CharField(source='customer.name', read_only=True)
    branch_name = serializers.CharField(source='branch.name', read_only=True, default=None)
    created_by_name = serializers.SerializerMethodField()
    approved_by_name = serializers.SerializerMethodField()
    journal_entry_reference = serializers.CharField(source='journal_entry.reference_id', read_only=True, default=None)
    remaining_amount = serializers.DecimalField(max_digits=12, decimal_places=2, read_only=True)
    formatted_date = serializers.DateTimeField(source='created_at', format="%Y-%m-%d %H:%M", read_only=True)

    class Meta:
        model = BadDebtWriteOff
        fields = [
            'id', 'reference_number', 'customer', 'customer_name',
            'branch', 'branch_name', 'amount', 'reversed_amount',
            'recovered_amount', 'remaining_amount', 'status', 'reason',
            'debt_before', 'debt_after', 'created_by', 'created_by_name',
            'approved_by', 'approved_by_name', 'journal_entry',
            'journal_entry_reference', 'created_at', 'formatted_date',
        ]

    def get_created_by_name(self, obj):
        if obj.created_by:
            return obj.created_by.get_full_name() or obj.created_by.email
        return None

    def get_approved_by_name(self, obj):
        if obj.approved_by:
            return obj.approved_by.get_full_name() or obj.approved_by.email
        return None


class BadDebtWriteOffDetailSerializer(BadDebtWriteOffListSerializer):
    reversals = BadDebtWriteOffReversalSerializer(many=True, read_only=True)
    recoveries = BadDebtRecoverySerializer(many=True, read_only=True)

    class Meta(BadDebtWriteOffListSerializer.Meta):
        fields = BadDebtWriteOffListSerializer.Meta.fields + ['reversals', 'recoveries']


class BadDebtWriteOffAllocationSerializer(serializers.Serializer):
    branch_id = serializers.UUIDField()
    amount = serializers.DecimalField(max_digits=12, decimal_places=2, min_value=Decimal('0.01'))


class BadDebtWriteOffCreateSerializer(serializers.Serializer):
    amount = serializers.DecimalField(max_digits=12, decimal_places=2, min_value=Decimal('0.01'))
    reason = serializers.CharField()
    branch_id = serializers.UUIDField(required=False, allow_null=True)
    allocations = BadDebtWriteOffAllocationSerializer(many=True, required=False)
    posting_date = serializers.DateField(required=False, allow_null=True)
    approved_by_id = serializers.UUIDField(required=False, allow_null=True)
    confirm_ledger_only = serializers.BooleanField(required=False, default=False)

    def validate(self, attrs):
        allocations = attrs.get('allocations')
        if allocations:
            if attrs.get('branch_id'):
                raise serializers.ValidationError(
                    "Provide either branch_id or allocations, not both."
                )
            branch_ids = [str(item['branch_id']) for item in allocations]
            if len(branch_ids) != len(set(branch_ids)):
                raise serializers.ValidationError(
                    "Duplicate branches in allocations are not allowed."
                )
            total = sum((item['amount'] for item in allocations), Decimal('0.00'))
            if total != attrs['amount']:
                raise serializers.ValidationError(
                    "Branch allocation amounts must add up to the total write-off amount."
                )
        return attrs


class BadDebtWriteOffReverseSerializer(serializers.Serializer):
    amount = serializers.DecimalField(max_digits=12, decimal_places=2, min_value=Decimal('0.01'))
    reason = serializers.CharField()
    branch_id = serializers.UUIDField(required=False, allow_null=True)
    posting_date = serializers.DateField(required=False, allow_null=True)


class BadDebtRecoveryCreateSerializer(serializers.Serializer):
    amount = serializers.DecimalField(max_digits=12, decimal_places=2, min_value=Decimal('0.01'))
    method = serializers.ChoiceField(choices=[('Cash', 'Cash'), ('POS', 'POS'), ('Transfer', 'Transfer')])
    branch_id = serializers.UUIDField(required=False, allow_null=True)
    notes = serializers.CharField(required=False, allow_blank=True, default='')
    posting_date = serializers.DateField(required=False, allow_null=True)