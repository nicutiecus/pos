import React from 'react';
import { Routes, Route, Navigate } from 'react-router-dom';

import ImpersonationBanner from '../layouts/ImpersonationBanner';
//Import Protected routes


// Import Layouts and Guards
import AuthLayout from '../layouts/AuthLayout';
import POSLayout from '../layouts/POSLayout';
import AdminLayout from '../layouts/AdminLayout';
import Login from '../pages/Login';
import ProtectedRoute from './ProtectedRoute';
import ManagerLayout from '../layouts/ManagerLayout';
import ManagerDashboard from '../features/manager-dash/ManagerDashboard';
import AdminDashboard from '../features/admin-dash/AdminDashboard';


// Import features
import POSOnboardingWizard from '../features/onboarding/Onboarding';
import BranchManagement from '../features/admin-dash/BranchManagement';
import UserManagement from '../features/admin-dash/UserManagement';

//Inventory
//import ProductCatalog from '../features/inventory/ProductCatalog';
import PurchaseOrders from '../features/inventory/PurchaseOrders';
import Suppliers from '../features/inventory/Suppliers';
import SupplierPayments from '../features/inventory/SupplierPayments';
import ProductList from '../features/inventory/ProductList';
import InventoryReceiving from '../features/inventory/InventoryReceiving';
//import StockTransferForm from '../features/inventory/transfers/StockTransferForm';
import CategoryManagement from '../features/inventory/CategoryManagement';
import InventoryManagement from '../features/inventory/InventoryManagement';
import CustomerManagement from '../features/customers/CustomerManagement';
import OrganizationInventory from '../features/inventory/OrganizationInventory';
import StockRemoval from '../features/inventory/StockRemoval';
import InventoryLogs from '../features/inventory/InventoryLogs';
import InventoryBatches from '../features/inventory/InventoryBatches';
import ReturnedGoodsList from '../features/inventory/ReturnedGoods';
//new transfer form
import StockTransfers from '../features/inventory/transfers/StockTransfers';
// import POS
import POSMain from '../features/pos/POSMain';
import SalesHistory from '../features/pos/SalesHistory';
//finances
import ExpenseManagement from '../features/finances/ExpenseManagement';
//Reports
import ProfitReport from '../features/reports/ProfitReport';
import ReportsDashboard from '../features/reports/ReportsDashboard';
import AdminShiftReports from '../features/admin-dash/AdminShiftReports';
import AdminSalesOrders from '../features/admin-dash/AdminSalesOrders';
import AdminEODReport from '../features/admin-dash/AdminEODReport';
import PeriodicReport from '../features/admin-dash/AdminPeriodicReport';
//Accounting
import ChartOfAccounts from '../features/Accounting/ChartOfAccounts';
import AccountingDashboard from '../features/Accounting/AccountingDashboard';
import AccountsDetails from '../features/Accounting/AccountsDetails';
import GeneralLedger from '../features/Accounting/GeneralLedger';
import AccountsReceivable from '../features/Accounting/AccountsReceivable';
import AccountsPayable from '../features/Accounting/AccountsPayable';
import BadDebtWriteOffs from '../features/Accounting/BadDebtWriteOffs';
import BadDebtWriteOffDetail from '../features/Accounting/BadDebtWriteOffDetail';
import CashBankAccounts from '../features/Accounting/CashBankAccounts';
import AccountingSettings from '../features/Accounting/AccountingSettings';
import FinancialReports from '../features/Accounting/Financialreports';
import FinancialYearsManagement from '../features/Accounting/FinancialYearsManagement';
//Settings
import AdminSettings from '../features/admin-dash/AdminSettings';
//Sales Payments
import SalesPayments from '../features/manager-dash/SalesPayments';
//super
import SuperAdminDashboard from '../features/super-admin/SuperAdminDashboard';
import SuperAdminLogin from '../features/super-admin/SuperAdminLogin';
import SuperAdminLayout from '../layouts/SuperAdminLayout';
// Manager
import ManagerSalesOrders from '../features/manager-dash/ManagerSalesOrders';







const AppRouter: React.FC = () => {
  return (
    <>

    < ImpersonationBanner/>
    <Routes>
      {/* Default redirect to login */}
      <Route path="/" element={<Navigate to="/login" replace />} />

      {/* PUBLIC/AUTH ROUTES (Wrapped in AuthLayout) */}
      <Route element={<AuthLayout />}>
        <Route path="/login" element={<Login />} />
        <Route path="super-admin/login" element = {<SuperAdminLogin/>}/>
        <Route path="/onboard" element={<POSOnboardingWizard />} />
      </Route>

      {/* --- NEW: SUPER ADMIN ROUTES --- */}
      <Route element={<ProtectedRoute allowedRoles={['Super_Admin']} />}>
        {/* If you build a SuperAdminLayout later with a sidebar, wrap it here like <Route path="/super-admin" element={<SuperAdminLayout />}> */}
        
        <Route path="/super-admin" element={<SuperAdminLayout />} >
          <Route index element={<Navigate to ='dashboard'/>} />
          <Route path="dashboard" element={<SuperAdminDashboard/>}/>



        </Route>
      </Route>

      {/* CASHIER POS ROUTES (Wrapped in POSLayout) */}
      <Route element={<POSLayout />}>
        <Route path="/pos" element={<POSMain />} />
        {/* The History Screen */}
        <Route path="/pos/history" element={<SalesHistory />} />
      </Route>

      {/* Protected ADMIN ROUTES (Wrapped in AdminLayout) */}
      <Route element={<ProtectedRoute allowedRoles={['Tenant_Admin']} />}>
        <Route path="/admin" element={<AdminLayout />}>
        {/* Default admin page redirects to branches for now */}
            <Route index element={<Navigate to ='dashboard'/>} /> {/* Matches /admin */}
        
            <Route path = "accounting" element={<AccountingDashboard/>} />
             <Route path = "accounting/chart-of-accounts" element={<ChartOfAccounts/>} />
             <Route path = "accounting/accounts/:id" element={<AccountsDetails/>} />
             <Route path = "accounting/general-ledger" element={<GeneralLedger/>}/>
             <Route path = "accounting/receivables" element={<AccountsReceivable/>}/>
             <Route path = "accounting/write-offs" element={<BadDebtWriteOffs/>}/>
             <Route path = "accounting/write-offs/:id" element={<BadDebtWriteOffDetail/>}/>
             <Route path = "accounting/payables" element={<AccountsPayable/>}/>
             <Route path = "accounting/cash-bank" element={<CashBankAccounts/>}/>
             <Route path = "accounting/settings" element={<AccountingSettings/>}/>
             <Route path = "accounting/reports" element={<FinancialReports/>}/>
             <Route path ="accounting/periods"   element={<FinancialYearsManagement/>}/>




            <Route path="organization-stock" element={<OrganizationInventory/>}/>
            <Route path="inventory-batches" element={<InventoryBatches/>} />
            <Route path="inventory" element={<InventoryManagement/>} />
             <Route path="sales-orders" element={<AdminSalesOrders/>} />
             <Route path ="sales-payments" element={<SalesPayments/>}/>
            <Route path="inventory-logs" element={<InventoryLogs/>} />
            <Route path="inventory/receive" element={<InventoryReceiving/>}/>
            <Route path="purchase-orders" element={<PurchaseOrders/>} />
            <Route path="suppliers" element={<Suppliers/>}/>
            <Route path = "supplier-payments" element={<SupplierPayments/>}/>
            <Route path="inventory/remove" element={<StockRemoval/>}/>
            <Route path="returned-goods" element ={<ReturnedGoodsList/>}/>
            <Route path="branches" element={<BranchManagement />} />
            <Route path="users" element={<UserManagement />} />
            <Route path="products" element={<ProductList />} />
            <Route path ="categories" element={<CategoryManagement/>}/>
            <Route path ="reports" element={<ReportsDashboard/>}/>
             <Route path ="shift-reports" element={<AdminShiftReports/>}/>
            <Route path ="customers" element={<CustomerManagement/>}/>
            <Route path="dashboard" element={<AdminDashboard/>}/>
            <Route path="transfer" element={<StockTransfers />} />
            <Route path="profit-report" element={<ProfitReport/>}/>
            <Route path="expenses" element={<ExpenseManagement/>}/>
            <Route path="eodreport" element={<AdminEODReport/>}/>
            <Route path="periodicreport" element={<PeriodicReport/>}/>
              <Route path="settings" element={<AdminSettings/>}/>
        </Route>
      </Route>

      {/* BRANCH MANAGER ROUTES */}
<Route element={<ProtectedRoute allowedRoles={['Branch_Manager']} />}>
  <Route path="/manager" element={<ManagerLayout />}>
  {/* Stock transfer */}

  <Route path="transfer" element={<StockTransfers />} />
    {/* Dashboard Home */}
    <Route index element={<ManagerDashboard />} />

    {/* Finances */}
    <Route path="expenses" element={<ExpenseManagement/>}/>
    
    {/* Inventory components*/}
    <Route path="products" element={<ProductList />} />
    {/*<Route path="receive" element={<InventoryReceiving />} />*/}

    <Route path="inventory" element={<InventoryManagement/>} />
     <Route path="inventory/receive" element={<InventoryReceiving/>}/>
    <Route path ="categories" element={<CategoryManagement/>}/>
    <Route path="inventory-batches" element={<InventoryBatches/>} />
     <Route path="inventory-logs" element={<InventoryLogs/>} />
     <Route path="inventory/remove" element={<StockRemoval/>}/>
     <Route path="sales-orders" element={<ManagerSalesOrders/>}/>
     <Route path ="sales-payments" element={<SalesPayments/>} />

    
    <Route path ="reports" element={<ReportsDashboard/>}/>
    {/* Placeholder for staff management */}
    <Route path="cashiers" element={<div className="p-8">Cashier Management coming soon...</div>} />
    <Route path ="customers" element={<CustomerManagement/>}/>
    <Route path="accounting/write-offs" element={<BadDebtWriteOffs/>} />
    <Route path="accounting/write-offs/:id" element={<BadDebtWriteOffDetail/>} />
    
    
  </Route>
</Route>
      

      {/* Catch-all 404 Route */}
      <Route path="*" element={<div className="p-10 text-center text-red-600 text-xl font-bold">404 - Page Not Found</div>} />
    </Routes>
  </>
  );
};

export default AppRouter;