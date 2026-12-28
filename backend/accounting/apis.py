from rest_framework import views, status
from rest_framework.response import Response
from rest_framework.permissions import IsAuthenticated
from django.db.models import Sum, Q
from django.core.exceptions import ValidationError
from decimal import Decimal
from users.permissions import IsTenantAdmin  
from .models import Account, JournalEntry
from .serializers import (AccountListSerializer, AccountCreateSerializer, AccountUpdateSerializer,
                          JournalEntryCreateSerializer, JournalEntrySerializer, GeneralLedgerSerializer,
                          TrialBalanceSerializer, ReceivableSerializer, CustomerLedgerSerializer,
                          PayableSerializer, SupplierLedgerSerializer, ReportAccountSerializer,
                          AccountingSettingsSerializer, FinancialYearCreateSerializer, FinancialYearSerializer,
                          AccountingPeriodUpdateSerializer, OpeningBalancePostSerializer)
from .services import (create_account_service, update_account_service, create_manual_journal_entry,
                       reverse_journal_entry_service, perform_year_end_close_service, create_financial_year_service,
                       update_accounting_period_status, get_opening_balance_status,
                       post_opening_balance_service,
                       are_required_accounting_mappings_complete,
                       ensure_strict_mode_lock,
                       is_strict_mode_locked_for_settings)
from .selectors import (get_general_ledger, get_trial_balance, get_receivables, get_customer_ledger,
                        get_payables, get_supplier_ledger, get_cash_and_bank_balances, get_profit_and_loss,
                        get_balance_sheet, get_cash_flow, get_tax_report, get_opening_balance, get_accounting_settings,
                        get_financial_years)




class AccountApi(views.APIView):
    permission_classes = [IsAuthenticated, IsTenantAdmin]

    def get(self, request):
        # Strict tenant isolation via request.user.tenant
        accounts = Account.objects.filter(tenant=request.user.tenant).order_by('code')
        serializer = AccountListSerializer(accounts, many=True)
        return Response(serializer.data, status=status.HTTP_200_OK)

    def post(self, request):
        serializer = AccountCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        try:
            # Service layer handles the DB insertion, tenant logic, and data validation
            account = create_account_service(
                user=request.user,
                **serializer.validated_data
            )
            return Response({
                "message": "Chart of account created successfully.",
                "account": AccountListSerializer(account).data
            }, status=status.HTTP_201_CREATED)

        except ValidationError as e:
            return Response({"error": e.message}, status=status.HTTP_400_BAD_REQUEST)

class AccountDetailApi(views.APIView):
    permission_classes = [IsAuthenticated, IsTenantAdmin]

    def patch(self, request, account_id):
        serializer = AccountUpdateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        try:
            account = update_account_service(
                user=request.user,
                account_id=account_id,
                **serializer.validated_data
            )
            return Response({
                "message": "Account updated successfully.",
                "account": AccountListSerializer(account).data
            }, status=status.HTTP_200_OK)

        except ValidationError as e:
            return Response({"error": getattr(e, 'message', str(e))}, status=status.HTTP_400_BAD_REQUEST)


class JournalEntryListApi(views.APIView):
    permission_classes = [IsAuthenticated, IsTenantAdmin]

    def get(self, request):
        # In a production scenario with high volume, consider using your StandardResultsSetPagination here
        journals = JournalEntry.objects.filter(
            tenant=request.user.tenant
        ).prefetch_related('lines__account').order_by('-created_at')[:100]
        
        serializer = JournalEntrySerializer(journals, many=True)
        return Response(serializer.data, status=status.HTTP_200_OK)

    def post(self, request):
        serializer = JournalEntryCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        try:
            journal = create_manual_journal_entry(
                user=request.user,
                **serializer.validated_data
            )
            return Response(JournalEntrySerializer(journal).data, status=status.HTTP_201_CREATED)
        except ValidationError as e:
            return Response({"error": getattr(e, 'message', str(e))}, status=status.HTTP_400_BAD_REQUEST)

class JournalEntryDetailApi(views.APIView):
    permission_classes = [IsAuthenticated, IsTenantAdmin]

    def get(self, request, pk):
        try:
            journal = JournalEntry.objects.prefetch_related('lines__account').get(
                pk=pk, 
                tenant=request.user.tenant
            )
            serializer = JournalEntrySerializer(journal)
            return Response(serializer.data, status=status.HTTP_200_OK)
        except JournalEntry.DoesNotExist:
            return Response({"error": "Journal entry not found."}, status=status.HTTP_404_NOT_FOUND)

class JournalEntryReverseApi(views.APIView):
    permission_classes = [IsAuthenticated, IsTenantAdmin]

    def post(self, request, pk):
        try:
            reversal = reverse_journal_entry_service(
                user=request.user,
                journal_entry_id=pk
            )
            return Response({
                "message": "Journal entry reversed successfully.",
                "reversal_entry": JournalEntrySerializer(reversal).data
            }, status=status.HTTP_201_CREATED)
        except ValidationError as e:
            return Response({"error": getattr(e, 'message', str(e))}, status=status.HTTP_400_BAD_REQUEST)


class GeneralLedgerApi(views.APIView):
    permission_classes = [IsAuthenticated, IsTenantAdmin]

    def get(self, request):
        account_id = request.query_params.get('account_id')
        start_date = request.query_params.get('start_date')
        end_date = request.query_params.get('end_date')
        lines = get_general_ledger(
            tenant=request.user.tenant,
            start_date=request.query_params.get('start_date'),
            end_date=request.query_params.get('end_date'),
            account_id=request.query_params.get('account_id')
        )
        serializer = GeneralLedgerSerializer(lines, many=True)
        opening_balance = Decimal('0.00')
        is_debit_normal = True
        
        if account_id and account_id != 'All':
            opening_balance = get_opening_balance(
                tenant=request.user.tenant, 
                account_id=account_id, 
                as_of_date=start_date
            )
            try:
                acc = Account.objects.get(Q(id=account_id) | Q(code=account_id), tenant=request.user.tenant)
                is_debit_normal = acc.account_type in ['Asset', 'Expense']
            except Account.DoesNotExist:
                pass

        return Response({
            "opening_balance": opening_balance,
            "is_debit_normal": is_debit_normal,
            "transactions": serializer.data
        }, status=status.HTTP_200_OK)


class TrialBalanceApi(views.APIView):
    permission_classes = [IsAuthenticated, IsTenantAdmin]

    def get(self, request):
        accounts = get_trial_balance(
            tenant=request.user.tenant, 
            as_of_date=request.query_params.get('as_of_date')
        )
        serializer = TrialBalanceSerializer(accounts, many=True)

        # Compute grand totals to verify the books are balanced
        total_debits = sum(acc.total_debit for acc in accounts)
        total_credits = sum(acc.total_credit for acc in accounts)

        return Response({
            "accounts": serializer.data,
            "grand_totals": {
                "total_debit": total_debits,
                "total_credit": total_credits,
                "is_balanced": total_debits == total_credits
            }
        }, status=status.HTTP_200_OK)


class ReceivableListApi(views.APIView):
    permission_classes = [IsAuthenticated, IsTenantAdmin]

    def get(self, request):
        customers = get_receivables(tenant=request.user.tenant)
        serializer = ReceivableSerializer(customers, many=True)
        return Response(serializer.data, status=status.HTTP_200_OK)

class ReceivableDetailApi(views.APIView):
    permission_classes = [IsAuthenticated, IsTenantAdmin]

    def get(self, request, customer_id):
        entries = get_customer_ledger(tenant=request.user.tenant, customer_id=customer_id)
        serializer = CustomerLedgerSerializer(entries, many=True)
        return Response(serializer.data, status=status.HTTP_200_OK)


class PayableListApi(views.APIView):
    permission_classes = [IsAuthenticated, IsTenantAdmin]

    def get(self, request):
        suppliers = get_payables(tenant=request.user.tenant)
        serializer = PayableSerializer(suppliers, many=True)
        return Response(serializer.data, status=status.HTTP_200_OK)

class PayableDetailApi(views.APIView):
    permission_classes = [IsAuthenticated, IsTenantAdmin]

    def get(self, request, supplier_id):
        entries = get_supplier_ledger(tenant=request.user.tenant, supplier_id=supplier_id)
        serializer = SupplierLedgerSerializer(entries, many=True)
        return Response(serializer.data, status=status.HTTP_200_OK)


class CashBankApi(views.APIView):
    permission_classes = [IsAuthenticated, IsTenantAdmin]

    def get(self, request):
        accounts = get_cash_and_bank_balances(
            tenant=request.user.tenant, 
            as_of_date=request.query_params.get('as_of_date')
        )
        serializer = ReportAccountSerializer(accounts, many=True)
        return Response(serializer.data, status=status.HTTP_200_OK)


class ProfitLossReportApi(views.APIView):
    permission_classes = [IsAuthenticated, IsTenantAdmin]

    def get(self, request):
        data = get_profit_and_loss(
            tenant=request.user.tenant,
            start_date=request.query_params.get('start_date'),
            end_date=request.query_params.get('end_date')
        )
        return Response({
            "sales_revenue": ReportAccountSerializer(data['sales_revenue'], many=True).data,
            "other_operating_revenue": ReportAccountSerializer(data['other_operating_revenue'], many=True).data,
            "other_income": ReportAccountSerializer(data['other_income'], many=True).data,
            "cogs": ReportAccountSerializer(data['cogs'], many=True).data,
            "operating_expenses": ReportAccountSerializer(data['operating_expenses'], many=True).data,
            "bad_debt_expenses": ReportAccountSerializer(data.get('bad_debt_expenses', []), many=True).data,
            "finance_costs": ReportAccountSerializer(data['finance_costs'], many=True).data,
            "tax_expenses": ReportAccountSerializer(data['tax_expenses'], many=True).data,
            "other_expenses": ReportAccountSerializer(data['other_expenses'], many=True).data,
            "totals": data['totals']
        }, status=status.HTTP_200_OK)


class BalanceSheetReportApi(views.APIView):
    permission_classes = [IsAuthenticated, IsTenantAdmin]

    def get(self, request):
        data = get_balance_sheet(
            tenant=request.user.tenant,
            as_of_date=request.query_params.get('as_of_date')
        )
        return Response({
            "assets": ReportAccountSerializer(data['assets'], many=True).data,
            "liabilities": ReportAccountSerializer(data['liabilities'], many=True).data,
            "equity": ReportAccountSerializer(data['equity'], many=True).data,
            "totals": data['totals']
        }, status=status.HTTP_200_OK)


class CashFlowReportApi(views.APIView):
    permission_classes = [IsAuthenticated, IsTenantAdmin]

    def get(self, request):
        data = get_cash_flow(
            tenant=request.user.tenant,
            start_date=request.query_params.get('start_date'),
            end_date=request.query_params.get('end_date')
        )
        return Response(data, status=status.HTTP_200_OK)


class TaxReportApi(views.APIView):
    permission_classes = [IsAuthenticated, IsTenantAdmin]

    def get(self, request):
        data = get_tax_report(
            tenant=request.user.tenant,
            start_date=request.query_params.get('start_date'),
            end_date=request.query_params.get('end_date')
        )
        
        return Response(data, status=status.HTTP_200_OK)



class AccountingSettingsApi(views.APIView):
    permission_classes = [IsAuthenticated, IsTenantAdmin]

    def get(self, request):
        settings = ensure_strict_mode_lock(get_accounting_settings(tenant=request.user.tenant))
        serializer = AccountingSettingsSerializer(settings, context={'request': request})
        return Response(serializer.data, status=status.HTTP_200_OK)

    def patch(self, request):
        settings = get_accounting_settings(tenant=request.user.tenant)
        was_locked = is_strict_mode_locked_for_settings(settings)

        incoming_strict = request.data.get('accounting_strict_mode', None)
        if incoming_strict is not None:
            if isinstance(incoming_strict, str):
                incoming_bool = incoming_strict.strip().lower() in ('true', '1', 'yes', 'on')
            else:
                incoming_bool = bool(incoming_strict)
            if was_locked and not incoming_bool:
                return Response(
                    {"error": (
                        "Strict accounting mode is locked because accounting is configured. "
                        "It cannot be turned off. If you remove an account mapping, restore it "
                        "in Accounting Settings so transactions can be posted safely."
                    )},
                    status=status.HTTP_400_BAD_REQUEST,
                )

        serializer = AccountingSettingsSerializer(
            settings, 
            data=request.data, 
            partial=True, 
            context={'request': request}
        )
        serializer.is_valid(raise_exception=True)
        settings = serializer.save()
        settings = ensure_strict_mode_lock(settings)
        response_serializer = AccountingSettingsSerializer(settings, context={'request': request})
        return Response(response_serializer.data, status=status.HTTP_200_OK)

class OpeningBalanceApi(views.APIView):
    """GET/POST /api/accounting/opening-balances/

    Preview and post go-forward opening balances (AR, AP, Inventory, Equity)
    so debts/stock that existed before accounting was enabled are represented
    in the General Ledger.
    """
    permission_classes = [IsAuthenticated, IsTenantAdmin]

    def get(self, request):
        data = get_opening_balance_status(request.user.tenant)
        return Response(data, status=status.HTTP_200_OK)

    def post(self, request):
        serializer = OpeningBalancePostSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        try:
            entry = post_opening_balance_service(
                user=request.user,
                posting_date=serializer.validated_data.get('posting_date'),
                equity_account_id=serializer.validated_data.get('equity_account_id'),
            )
            summary = getattr(entry, 'opening_balance_summary', {})
            message = f"Opening balances posted on {entry.date} (Journal #{entry.id})."
            if summary:
                message = (
                    f"Opening balances posted on {entry.date} (Journal #{entry.id}): "
                    f"Accounts Receivable ₦{Decimal(summary.get('accounts_receivable', 0)):,.2f}, "
                    f"Inventory ₦{Decimal(summary.get('inventory', 0)):,.2f}, "
                    f"Accounts Payable ₦{Decimal(summary.get('accounts_payable', 0)):,.2f}, "
                    f"Opening Equity ₦{Decimal(summary.get('equity', 0)):,.2f}."
                )
            return Response({
                "message": message,
                "summary": summary,
                "journal_entry": JournalEntrySerializer(entry).data,
                "status": get_opening_balance_status(request.user.tenant),
            }, status=status.HTTP_201_CREATED)
        except ValidationError as e:
            message = e.messages[0] if getattr(e, 'messages', None) else str(e)
            return Response({"error": message}, status=status.HTTP_400_BAD_REQUEST)


class YearEndCloseApi(views.APIView):
    permission_classes = [IsAuthenticated, IsTenantAdmin]

    def post(self, request, financial_year_id):
        try:
            closing_entry = perform_year_end_close_service(
                user=request.user,
                financial_year_id=financial_year_id
            )
            return Response({
                "message": "Financial year closed successfully.",
                "closing_entry_id": closing_entry.id
            }, status=status.HTTP_200_OK)
            
        except ValidationError as e:
            return Response({"error": getattr(e, 'message', str(e))}, status=status.HTTP_400_BAD_REQUEST)


class FinancialYearApi(views.APIView):
    permission_classes = [IsAuthenticated, IsTenantAdmin]

    def get(self, request):
        fys = get_financial_years(tenant=request.user.tenant)
        serializer = FinancialYearSerializer(fys, many=True)
        return Response(serializer.data, status=status.HTTP_200_OK)

    def post(self, request):
        serializer = FinancialYearCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        
        try:
            fy = create_financial_year_service(
                user=request.user,
                **serializer.validated_data
            )
            return Response({
                "message": "Financial Year and periods generated successfully.",
                "financial_year": FinancialYearSerializer(fy).data
            }, status=status.HTTP_201_CREATED)
        except ValidationError as e:
            return Response({"error": getattr(e, 'message', str(e))}, status=status.HTTP_400_BAD_REQUEST)


class AccountingPeriodApi(views.APIView):
    permission_classes = [IsAuthenticated, IsTenantAdmin]

    def patch(self, request, period_id):
        serializer = AccountingPeriodUpdateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        
        try:
            period = update_accounting_period_status(
                user=request.user,
                period_id=period_id,
                status=serializer.validated_data['status']
            )
            return Response({
                "message": f"Period '{period.name}' is now {period.status}."
            }, status=status.HTTP_200_OK)
        except ValidationError as e:
            return Response({"error": getattr(e, 'message', str(e))}, status=status.HTTP_400_BAD_REQUEST)