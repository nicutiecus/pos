# sales/views.py
from rest_framework import viewsets, filters
from rest_framework.permissions import IsAuthenticated
from .models import Customer, CustomerLedger, SalesOrder
from .serializers import CustomerSerializer
from .selectors import annotate_customer_ledger_debt
from .pagination import StandardResultsSetPagination
from django.db.models.functions import Coalesce
from django.db.models import Sum, Q, F, Exists, OuterRef, Value, BooleanField
from decimal import Decimal
from rest_framework.decorators import action
from rest_framework.response import Response


class CustomerOrderingFilter(filters.OrderingFilter):
    """Maps API-facing debt sort names to ledger-derived annotations."""

    field_aliases = {
        'current_debt': 'ledger_debt',
        'branch_specific_debt': 'calculated_branch_debt',
    }

    def get_ordering(self, request, queryset, view):
        ordering = super().get_ordering(request, queryset, view)
        if not ordering:
            return ordering
        return [self.field_aliases.get(field, field) for field in ordering]


class CustomerViewSet(viewsets.ModelViewSet):
    serializer_class = CustomerSerializer
    permission_classes = [IsAuthenticated]

    # Apply standard pagination
    pagination_class = StandardResultsSetPagination
    
    # Enable the Search Filter backend
    filter_backends = [filters.SearchFilter, CustomerOrderingFilter]
    
    # Define the exact database columns the frontend can search through
    search_fields = ['name', 'email', 'phone']

    ordering_fields = [
        'name', 'phone', 'credit_limit',
        'current_debt', 'ledger_debt',
        'branch_specific_debt', 'calculated_branch_debt',
    ]

    def get_queryset(self):
        query = annotate_customer_ledger_debt(
            Customer.objects.filter(tenant=self.request.user.tenant).order_by('-created_at')
        )
    
        admin_roles = ['Admin', 'Tenant_Admin', 'Super_Admin']
        user = self.request.user
        is_admin = user.role in admin_roles or getattr(user, 'is_superuser', False)

        branch_id_param = self.request.query_params.get('branch_id')
        target_branch_id = None
        if not is_admin:
            target_branch_id = user.branch_id
        elif branch_id_param:
            # Admins can request a branch-specific debt breakdown, but still see all customers.
            target_branch_id = branch_id_param

        if target_branch_id:
            branch_orders = SalesOrder.objects.filter(
                tenant=user.tenant,
                customer=OuterRef('pk'),
                branch_id=target_branch_id,
            )
            branch_ledger = CustomerLedger.objects.filter(
                tenant=user.tenant,
                customer=OuterRef('pk'),
                branch_id=target_branch_id,
            )
            query = query.annotate(
                # Interaction means any purchase or ledger activity in the branch,
                # including fully paid customers who currently owe nothing.
                has_branch_interaction=Exists(branch_orders) | Exists(branch_ledger),
            ).annotate(
                branch_sales_and_reversals=Coalesce(Sum('ledger_entries__amount', filter=Q(
                    ledger_entries__branch_id=target_branch_id,
                    ledger_entries__transaction_type__in=['Sale', 'Reversal', 'Write-Off Reversal']
                )), Decimal('0.00')),
                branch_payments_returns=Coalesce(Sum('ledger_entries__amount', filter=Q(
                    ledger_entries__branch_id=target_branch_id,
                    ledger_entries__transaction_type__in=['Payment', 'Return', 'Write-Off']
                )), Decimal('0.00')),
                branch_voids=Coalesce(Sum('ledger_entries__amount', filter=Q(
                    ledger_entries__branch_id=target_branch_id,
                    ledger_entries__transaction_type='Void Sale'
                )), Decimal('0.00'))
            ).annotate(
                # Branch Debt = (Branch Sales/Reversals) - (Branch Payments/Returns/Write-Offs)
                # + signed Void Sale amounts (stored negative by the void service).
                calculated_branch_debt=F('branch_sales_and_reversals') - F('branch_payments_returns') + F('branch_voids')
            )
        else:
            # Admins viewing all branches: total debt comes from the customer ledger.
            query = query.annotate(
                calculated_branch_debt=F('ledger_debt'),
                has_branch_interaction=Value(True, output_field=BooleanField()),
            )

        truthy = {'true', '1', 'yes', 'on'}
        if self.request.query_params.get('has_debt', '').lower() in truthy:
            query = query.filter(calculated_branch_debt__gt=0)

        if self.request.query_params.get('my_customers', '').lower() in truthy and target_branch_id:
            query = query.filter(has_branch_interaction=True)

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

        # 2. Calculate the grand total debt from each customer's annotated
        # ledger/branch balance (a Sum over aggregate annotations is invalid SQL).
        total_debt = sum(
            (
                value if value is not None else Decimal('0.00')
                for value in queryset.order_by().values_list('calculated_branch_debt', flat=True)
            ),
            Decimal('0.00'),
        )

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
    