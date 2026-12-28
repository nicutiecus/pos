from django.urls import path, include
from .apis import (CreateSaleApi, SaleAccountingPreflightApi, SalesListApi, SalesDetailApi,
                   PayDebtApi, CustomerLedgerApi, CloseShiftApi, CurrentShiftApi,
                   ActiveShiftAPIView, StartShiftAPIView, ClosedShiftListApi, ShiftReportDetailApi,
                   OpenShiftListApi, SalesPaymentListApi, ReverseDebtPaymentApi,
                   CustomerWriteOffApi, CustomerBranchDebtsApi, BadDebtWriteOffListApi,
                   BadDebtWriteOffDetailApi, BadDebtWriteOffReverseApi, BadDebtRecoveryApi)
from rest_framework.routers import DefaultRouter
from .views import CustomerViewSet


router = DefaultRouter()
router.register(r'customers', CustomerViewSet, basename='customers')

urlpatterns = [
    # Customer CRUD endpoints (e.g., POST /api/sales/customers/ to add a customer)
    path('', include(router.urls)),
    # Custom Customer Actions
    path('customers/<str:customer_id>/pay-debt/', PayDebtApi.as_view(), name='pay-debt'),
    path('customers/<str:customer_id>/ledger/', CustomerLedgerApi.as_view(), name='customer-ledger'),
    path('customers/<str:customer_id>/write-off/', CustomerWriteOffApi.as_view(), name='customer-write-off'),
    path('customers/<str:customer_id>/branch-debts/', CustomerBranchDebtsApi.as_view(), name='customer-branch-debts'),
    path('payments/<str:payment_id>/reverse/', ReverseDebtPaymentApi.as_view(), name = 'reverse-debt-payment'),

    # Bad debt write-off register and actions
    path('write-offs/', BadDebtWriteOffListApi.as_view(), name='bad-debt-writeoff-list'),
    path('write-offs/<int:write_off_id>/', BadDebtWriteOffDetailApi.as_view(), name='bad-debt-writeoff-detail'),
    path('write-offs/<int:write_off_id>/reverse/', BadDebtWriteOffReverseApi.as_view(), name='bad-debt-writeoff-reverse'),
    path('write-offs/<int:write_off_id>/recover/', BadDebtRecoveryApi.as_view(), name='bad-debt-recovery'),

    path('create/', CreateSaleApi.as_view(), name='create-sale'),
    path('accounting/preflight/', SaleAccountingPreflightApi.as_view(), name='sale-accounting-preflight'),
    path('list/', SalesListApi.as_view(), name = 'sales-list'),
    path('sales-payments/', SalesPaymentListApi.as_view(), name ='sales-payment-list' ),
    path('<str:sale_id>/', SalesDetailApi.as_view(), name='sales-detail'),
    path('shift/active/', ActiveShiftAPIView.as_view(), name='active-shift'),
    path('shift/start/', StartShiftAPIView.as_view(), name='start-shift' ),
    

    #shift reports
    path('reports/shift/current/', CurrentShiftApi.as_view(), name='shift-current'),
    path('reports/shift/close/', CloseShiftApi.as_view(), name='shift-close'),
    path('reports/closed-shift/', ClosedShiftListApi.as_view(), name='closed-shifts-list'),
    path('reports/open-shift/', OpenShiftListApi.as_view(), name='open-shifts-list'),
    path('reports/closed-shift/<str:shift_id>/', ShiftReportDetailApi.as_view(), name='shift-detail')

   
]