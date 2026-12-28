from django.urls import path
from .apis import (DashboardStatsApi, SalesChartApi, TopProductsApi, DashboardApi, 
                   RevenueTrendApi, ProfitReportAPIView, BranchEODReportApi, PeriodicReportApi,
                   DashboardSummaryApi, BranchPerformanceApi)

urlpatterns = [
    path('dashboard-stats/', DashboardStatsApi.as_view(), name='dashboard-stats'),
    path('dashboard/summary/', DashboardSummaryApi.as_view(), name='dashboard-summary'),
    path('branches/performance/', BranchPerformanceApi.as_view(), name='branch-performance'),
    path('sales-chart/', SalesChartApi.as_view(), name='sales-chart'),
    path('top-products/', TopProductsApi.as_view(), name='top-products'),
    #Dashboard metrics
    path('dashboard/metrics/', DashboardApi.as_view(), name='dashboard-metrics'),
    path('revenue-trend/', RevenueTrendApi.as_view(), name='revenue-trend'),
    path('profits/', ProfitReportAPIView.as_view(), name='profit-reports'),
    #EOD
    path('eod/<uuid:branch_id>/', BranchEODReportApi.as_view(), name='profit-reports'),
    #Periodic
    path('periodic/', PeriodicReportApi.as_view(), name='periodic-reports')
]
