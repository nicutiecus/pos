from django.contrib import admin
from .models import (Customer, SalesOrder, CustomerLedger, 
                     ShiftReport, Payment, SaleItem, BadDebtWriteOff,
                     BadDebtWriteOffReversal, BadDebtRecovery)

class CustomerLedgerInline(admin.TabularInline):
    model= CustomerLedger
    extra = 1



# Register your models here.
@admin.register(Customer)
class CustomerAdmin(admin.ModelAdmin):
    inlines=[CustomerLedgerInline]

@admin.register(SalesOrder)
class SalesOrderAdmin(admin.ModelAdmin):
    list_display=("id","branch","customer")
    search_fields=("id","branch","customer")

@admin.register(Payment)
class PaymentAdmin(admin.ModelAdmin):
    list_display=("order","branch","method")
    list_filter=("branch","method")

@admin.register(ShiftReport)
class ShiftReportAdmin(admin.ModelAdmin):
    list_display=("shift_code","branch","variance","declared_cash")
    list_filter=("branch","start_time")

@admin.register(CustomerLedger)
class CustomerLedgerAdmin(admin.ModelAdmin):
    list_display= ("customer","transaction_type","amount")
    search_fields = ("customer__name", "transaction_type")



@admin.register(SaleItem)
class SaleItemAdmin(admin.ModelAdmin):
    list_display= ("order","product","batch")


@admin.register(BadDebtWriteOff)
class BadDebtWriteOffAdmin(admin.ModelAdmin):
    list_display = ("reference_number", "customer", "amount", "status", "created_at")
    list_filter = ("status", "branch")
    search_fields = ("reference_number", "customer__name")


@admin.register(BadDebtWriteOffReversal)
class BadDebtWriteOffReversalAdmin(admin.ModelAdmin):
    list_display = ("write_off", "amount", "created_at")


@admin.register(BadDebtRecovery)
class BadDebtRecoveryAdmin(admin.ModelAdmin):
    list_display = ("reference_number", "write_off", "customer", "amount", "method", "created_at")