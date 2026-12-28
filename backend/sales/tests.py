import threading
from django.test import TransactionTestCase
from django.db import connections
from django.core.exceptions import ValidationError
from decimal import Decimal
from django.db import models

from users.models import User, Tenant
from common.models import Branch
from inventory.models import Category, Product, InventoryBatch
from datetime import date
from django.test import TestCase
from accounting.models import (
    Account, AccountingSettings, FinancialYear, AccountingPeriod, JournalEntry
)
from sales.models import Customer, CustomerLedger, Payment, BadDebtWriteOff, SalesOrder, ShiftReport
from sales.services import ( create_sale_service,
    write_off_bad_debt_service,
    recover_bad_debt_service,
    reverse_bad_debt_write_off_service,
)


class SalesConcurrencyTest(TransactionTestCase):
    """
    Heavy tests for Race Conditions.
    Simulates multiple cashiers selling the same stock simultaneously.
    """
    # Flushes the DB after run to ensure clean state for other tests
    serialized_rollback = True 

    def setUp(self):
        # 1. Setup Tenant & Branch
        self.tenant = Tenant.objects.create(name="Test Corp", subdomain="test")
        self.branch = Branch.objects.create(
            tenant=self.tenant, name="Main Branch", code="MB-01"
        )


        # 2. Setup User (Cashier)
        self.user = User.objects.create_user(
            email="cashier@test.com", 
            password="pass", 
            tenant=self.tenant
        )
        ShiftReport.objects.create(
                tenant=self.tenant,
                branch=self.branch,
                cashier=self.user,
                status=ShiftReport.Status.OPEN,
            )

        # 3. Setup Product
        self.category = Category.objects.create(tenant=self.tenant, name="General")
        self.product = Product.objects.create(
            tenant=self.tenant,
            name="Hot Cake",
            sku="HOT-001",
            category=self.category,
            cost_price=10.00,
            selling_price=20.00,
            unit_type=Product.UnitType.UNIT
        )

    def test_race_condition_selling_last_item(self):
        """
        SCENARIO: 
        We have exactly 1 item in stock.
        Two threads (Cashier A and Cashier B) try to sell 1 item simultaneously.
        
        EXPECTATION:
        - One transaction succeeds.
        - One transaction fails (ValidationError).
        - Final stock is 0 (NOT -1).
        """
        
        # 1. Setup Inventory: Exactly 1 item
        batch = InventoryBatch.objects.create(
            tenant=self.tenant,
            branch=self.branch,
            product=self.product,
            batch_number="BATCH-X",
            quantity_on_hand=Decimal('1.00'),
            status=InventoryBatch.Status.ACTIVE
        )

        # 2. Define the payload
        sale_payload = {
            "user": self.user,
            "branch_id": self.branch.id,
            "items": [{"product_id": self.product.id, "quantity": 1}],
            "payments": [{"amount": 20.00, "method": "Cash"}]
        }

        # 3. Define the Worker Function for Threads
        results = []
        errors = []

        def attempt_sale():
            # Ensure each thread has its own DB connection
            connections.close_all()
            try:
                order,_ = create_sale_service(**sale_payload)
                results.append(order)
            except ValidationError as e:
                errors.append(e)
            except Exception as e:
                # Catch unexpected errors to debug
                print(f"\n🛑 THREAD ERROR: {e}")
                errors.append(f"Unexpected: {e}")
            finally:
                connections.close_all()

        # 4. Create Threads
        t1 = threading.Thread(target=attempt_sale)
        t2 = threading.Thread(target=attempt_sale)

        # 5. Start Threads "Simultaneously"
        t1.start()
        t2.start()

        # 6. Wait for both to finish
        t1.join()
        t2.join()

        # --- ASSERTIONS ---

        # Check 1: Exactly one success and one failure
        print(f"\nResults: {len(results)} Successes, {len(errors)} Failures")
        
        self.assertEqual(len(results), 1, "Exactly one sale should succeed.")
        self.assertEqual(len(errors), 1, "Exactly one sale should fail due to stock.")
        
        # Check 2: Verify the error message
        if errors:
            self.assertIn("Insufficient stock", str(errors[0]))

        # Check 3: Database Integrity (Crucial)
        # Refresh the batch from DB
        batch.refresh_from_db()
        self.assertEqual(batch.quantity_on_hand, 0, "Stock should be 0, not negative.")
        
        # Check 4: Sales Order Count
        self.assertEqual(SalesOrder.objects.count(), 1, "Only one order should exist.")
            
    def test_concurrent_fifo_selection(self):
            """
            SCENARIO:
            Batch A (Expiring Today): 1 item
            Batch B (Expiring Tomorrow): 1 item
            Total Stock: 2 items
            
            Three threads try to buy 1 item each.
            
            EXPECTATION:
            - 2 Successes, 1 Failure.
            - Batch A becomes empty (DEPLETED).
            - Batch B becomes empty (DEPLETED).
            """
            # Create Batches
            InventoryBatch.objects.create(
                tenant=self.tenant, branch=self.branch, product=self.product,
                batch_number="OLD", quantity_on_hand=1, expiry_date="2024-01-01",
                cost_price_at_receipt=10.00 # Ensure cost is set
            )
            InventoryBatch.objects.create(
                tenant=self.tenant, branch=self.branch, product=self.product,
                batch_number="NEW", quantity_on_hand=1, expiry_date="2024-02-01",
                cost_price_at_receipt=10.00
            )

            successes = []
            failures = []

            def worker():
                connections.close_all()
                try:
                    create_sale_service(
                        user=self.user, 
                        branch_id=self.branch.id,
                        items=[{"product_id": self.product.id, "quantity": 1}],
                        # ✅ FIX: Add Payment so it's not rejected as a credit sale
                        payments=[{"amount": 20.00, "method": "Cash"}]
                    )
                    successes.append(1)
                except ValidationError:
                    failures.append(1)
                except Exception as e:
                    # Print unexpected errors so we can see them in the console
                    print(f"THREAD ERROR: {e}")
                    failures.append(1)
                finally:
                    connections.close_all()

            threads = [threading.Thread(target=worker) for _ in range(3)]
            
            for t in threads: t.start()
            for t in threads: t.join()

            self.assertEqual(len(successes), 2)
            self.assertEqual(len(failures), 1)
            
            # Verify Total Stock is 0
            total_stock = InventoryBatch.objects.filter(product=self.product).aggregate(
                total=models.Sum('quantity_on_hand')
            )['total'] or 0
            self.assertEqual(total_stock, 0)



class BadDebtServiceTests(TestCase):
    def setUp(self):
        self.tenant = Tenant.objects.create(name="Test Tenant")
        self.branch = Branch.objects.create(tenant=self.tenant, name="Main", code="MAIN")
        self.admin = User.objects.create_user(
            email="admin@teqpos.test",
            password="password123",
            tenant=self.tenant,
            branch=self.branch,
            role="Tenant_Admin",
        )
        self.cashier = User.objects.create_user(
            email="cashier@teqpos.test",
            password="password123",
            tenant=self.tenant,
            branch=self.branch,
            role="Cashier",
        )
        

        # Open accounting period
        self.fy = FinancialYear.objects.create(
            tenant=self.tenant,
            name="FY2026",
            start_date=date(2026, 1, 1),
            end_date=date(2026, 12, 31),
        )
        self.period = AccountingPeriod.objects.create(
            tenant=self.tenant,
            financial_year=self.fy,
            name="December 2026",
            start_date=date(2026, 12, 1),
            end_date=date(2026, 12, 31),
            status=AccountingPeriod.Status.OPEN,
        )

        # GL Accounts & Settings
        self.ar_acc = Account.objects.create(
            tenant=self.tenant, name="Accounts Receivable", code="1200",
            account_type="Asset", account_sub_type="Current Asset"
        )
        self.cash_acc = Account.objects.create(
            tenant=self.tenant, name="Cash", code="1000",
            account_type="Asset", account_sub_type="Current Asset"
        )
        self.bad_debt_exp = Account.objects.create(
            tenant=self.tenant, name="Bad Debt Expense", code="5200",
            account_type="Expense", account_sub_type="Operating Expense"
        )
        self.bad_debt_rec = Account.objects.create(
            tenant=self.tenant, name="Bad Debt Recovery", code="4300",
            account_type="Revenue", account_sub_type="Other Income"
        )
        AccountingSettings.objects.create(
            tenant=self.tenant,
            default_ar_account=self.ar_acc,
            default_cash_account=self.cash_acc,
            default_bad_debt_expense_account=self.bad_debt_exp,
            default_bad_debt_recovery_account=self.bad_debt_rec,
        )

        self.customer = Customer.objects.create(
            tenant=self.tenant,
            name="Defaulting Customer",
            credit_limit=Decimal("50000.00"),
            current_debt=Decimal("10000.00"),
        )

    def test_partial_write_off_and_recovery_flow(self):
        # 1. Partial write-off of 6,000
        write_off, acc_res = write_off_bad_debt_service(
            user=self.admin,
            customer_id=self.customer.id,
            branch_id=str(self.branch.id),
            amount=Decimal("6000.00"),
            reason="Customer unreachable for 180 days",
            write_off_date=date(2026, 12, 15),
            suspend_credit=True,
        )
        self.customer.refresh_from_db()
        self.assertEqual(self.customer.current_debt, Decimal("4000.00"))
        self.assertEqual(self.customer.credit_limit, Decimal("0.00"))
        self.assertTrue(acc_res["success"])
        self.assertEqual(write_off.journal_entry.lines.count(), 2)

        # 2. Partial recovery of 2,500
        write_off, payment, rec_res = recover_bad_debt_service(
            user=self.cashier,
            write_off_id=write_off.id,
            branch_id=str(self.branch.id),
            amount=Decimal("2500.00"),
            method="Cash",
            recovery_date=date(2026, 12, 20),
        )
        self.assertEqual(write_off.status, BadDebtWriteOff.Status.PARTIALLY_RECOVERED)
        self.assertEqual(write_off.remaining_unrecovered, Decimal("3500.00"))
        self.assertEqual(payment.transaction_type, Payment.Transactiontype.BAD_DEBT_RECOVERY)
        self.assertTrue(rec_res["success"])

        # Reversal must now be blocked because recovery exists
        with self.assertRaises(ValidationError):
            reverse_bad_debt_write_off_service(
                user=self.admin,
                write_off_id=write_off.id,
                reason="Should fail",
            )

    def test_write_off_reversal_restores_debt_and_gl(self):
        write_off, _ = write_off_bad_debt_service(
            user=self.admin,
            customer_id=self.customer.id,
            branch_id=str(self.branch.id),
            amount=Decimal("10000.00"),
            reason="Wrong customer selected",
            write_off_date=date(2026, 12, 15),
        )
        self.customer.refresh_from_db()
        self.assertEqual(self.customer.current_debt, Decimal("0.00"))

        write_off, reversal_je = reverse_bad_debt_write_off_service(
            user=self.admin,
            write_off_id=write_off.id,
            reason="Data entry mistake",
        )
        self.customer.refresh_from_db()
        self.assertEqual(self.customer.current_debt, Decimal("10000.00"))
        self.assertEqual(write_off.status, BadDebtWriteOff.Status.REVERSED)
        self.assertIsNotNone(reversal_je)

    def test_closed_period_rolls_back_entire_write_off(self):
        self.period.status = AccountingPeriod.Status.CLOSED
        self.period.save()

        with self.assertRaises(ValidationError):
            write_off_bad_debt_service(
                user=self.admin,
                customer_id=self.customer.id,
                branch_id=str(self.branch.id),
                amount=Decimal("5000.00"),
                reason="Closed period test",
                write_off_date=date(2026, 12, 15),
            )

        self.customer.refresh_from_db()
        self.assertEqual(self.customer.current_debt, Decimal("10000.00"))
        self.assertEqual(BadDebtWriteOff.objects.count(), 0)
        self.assertEqual(CustomerLedger.objects.count(), 0)