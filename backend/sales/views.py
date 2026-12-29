# sales/views.py
from rest_framework import viewsets, filters
from rest_framework.permissions import IsAuthenticated
from rest_framework.decorators import action
from rest_framework.response import Response
from decimal import Decimal
from django.db.models import Sum, Q, F, Value, DecimalField
from django.db.models.functions import Coalesce, Greatest, Least
from .models import Customer, CustomerLedger
from .serializers import CustomerSerializer
from .pagination import StandardResultsSetPagination

class CustomerViewSet(viewsets.ModelViewSet):
    serializer_class = CustomerSerializer
    permission_classes = [IsAuthenticated]

    # Apply standard pagination
    pagination_class = StandardResultsSetPagination
    
    # Enable the Search Filter backend
    filter_backends = [filters.SearchFilter, filters.OrderingFilter]
    
    # Define the exact database columns the frontend can search through
    search_fields = ['name', 'email', 'phone']

    ordering_fields = ['name', 'phone', 'current_debt', 'calculated_branch_debt']

    def get_queryset(self):
        query = Customer.objects.filter(tenant=self.request.user.tenant ).order_by('-created_at')
    
        admin_roles = ['Admin', 'Tenant_Admin', 'Super_Admin']
        user = self.request.user

        branch_id_param = self.request.query_params.get('branch_id')
        target_branch_id = None
        if user.role not in admin_roles:
            target_branch_id = user.branch_id
            
        elif branch_id_param:
        # Admins: Can see everything, but allow them to filter by a specific branch if requested
            target_branch_id = branch_id_param

        if target_branch_id:
            dec_field = DecimalField(max_digits=12, decimal_places=2)
            zero = Value(Decimal('0.00'), output_field=dec_field)

            query = query.annotate(
                branch_sales_and_reversals=Coalesce(
                    Sum(
                        'ledger_entries__amount',
                        filter=Q(
                            ledger_entries__branch_id=target_branch_id,
                            ledger_entries__transaction_type__in=[
                                CustomerLedger.TransactionType.SALE,
                                CustomerLedger.TransactionType.REVERSAL,
                                CustomerLedger.TransactionType.BAD_DEBT_REVERSAL,
                            ],
                        ),
                    ),
                    zero,
                    output_field=dec_field,
                ),
                branch_payments_returns=Coalesce(
                    Sum(
                        'ledger_entries__amount',
                        filter=Q(
                            ledger_entries__branch_id=target_branch_id,
                            ledger_entries__transaction_type__in=[
                                CustomerLedger.TransactionType.PAYMENT,
                                CustomerLedger.TransactionType.RETURN,
                                CustomerLedger.TransactionType.VOID_SALE,
                                CustomerLedger.TransactionType.BAD_DEBT_WRITE_OFF,
                            ],
                        ),
                    ),
                    zero,
                    output_field=dec_field,
                ),
            ).annotate(
                # Branch Debt = max(0, min(Branch Debits - Branch Credits, Global current_debt))
                calculated_branch_debt=Greatest(
                    zero,
                    Least(
                        F('branch_sales_and_reversals') - F('branch_payments_returns'),
                        F('current_debt'),
                    ),
                    output_field=dec_field,
                )
            )
        else:
            query = query.annotate(
                calculated_branch_debt=F('current_debt')
            )

        return query

    
    def paginate_queryset(self, queryset):
        if self.request.query_params.get('no_page') == 'true':
            return None  # Returning None turns off pagination!
        return super().paginate_queryset(queryset)

    def perform_create(self, serializer):
        # Auto-assign the customer to the user's tenant
        serializer.save(tenant=self.request.user.tenant)

    def list(self, request, *args, **kwargs):
        queryset = self.filter_queryset(self.get_queryset())

        # 2. Calculate the grand total debt using our newly annotated field
        total_debt = queryset.aggregate(
            total=Coalesce(Sum('calculated_branch_debt'), Decimal('0.00'))
        )['total']

        page = self.paginate_queryset(queryset)
        if page is not None:
            serializer = self.get_serializer(page, many=True)
            response = self.get_paginated_response(serializer.data)
            response.data['total_outstanding_debt'] = total_debt
            return response

        serializer = self.get_serializer(queryset, many=True)
        return Response({
            'total_outstanding_debt': total_debt,
            'results': serializer.data
        })
    