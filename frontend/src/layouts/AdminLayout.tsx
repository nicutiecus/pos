import React, { useState } from 'react';
import { Outlet, Link, useNavigate, useLocation } from 'react-router-dom';

const AdminLayout: React.FC = () => {
  const navigate = useNavigate();
  const location = useLocation();

  // States to manage the dropdowns. Open the relevant section automatically
  // so a page refresh never hides the current page's navigation links.
  const [isInventoryOpen, setIsInventoryOpen] = useState(location.pathname.startsWith('/admin/inventory') || location.pathname === '/admin/transfer' || location.pathname === '/admin/products' || location.pathname === '/admin/categories' || location.pathname === '/admin/organization-stock' || location.pathname === '/admin/returned-goods');
  const [isReportsOpen, setIsReportsOpen] = useState(location.pathname.startsWith('/admin/shift-reports') || location.pathname === '/admin/eodreport' || location.pathname === '/admin/periodicreport');
  const [isSalesOpen, setIsSalesOpen] = useState(location.pathname.startsWith('/admin/sales-'));
  const [isPurchasesOpen, setIsPurchasesOpen] = useState(location.pathname.startsWith('/admin/purchase-') || location.pathname.startsWith('/admin/supplier'));
  const [isAccountingOpen, setIsAccountingOpen] = useState(location.pathname.startsWith('/admin/accounting'));

  const handleLogout = () => {
    localStorage.clear();
    navigate('/login');
  };

  return (
    <div className="flex h-screen bg-gray-100">
      {/* Persistent Sidebar */}
      <aside className="w-64 shrink-0 bg-gray-900 text-white flex flex-col">
        <div className="p-4 border-b border-gray-800 text-lg font-bold">
          Admin Dashboard
        </div>

        <nav className="flex-1 p-4 flex flex-col gap-2 overflow-y-auto custom-scrollbar">
          <Link to="/admin" className="p-2 hover:bg-gray-800 rounded transition-colors">Overview</Link>
          <Link to="/pos" className="p-2 hover:bg-gray-800 rounded transition-colors">POS</Link>

          {/* --- INVENTORY MANAGEMENT DROPDOWN --- */}
          <div className="flex flex-col">
            <button
              onClick={() => setIsInventoryOpen(!isInventoryOpen)}
              className="w-full p-2 hover:bg-gray-800 rounded flex justify-between items-center transition-colors outline-none"
            >
              <span className="font-medium">Inventory Management</span>
              <svg
                className={`w-4 h-4 transform transition-transform duration-200 ${isInventoryOpen ? 'rotate-180' : ''}`}
                fill="none"
                stroke="currentColor"
                viewBox="0 0 24 24"
              >
                <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M19 9l-7 7-7-7" />
              </svg>
            </button>

            {/* Expanded Links */}
            {isInventoryOpen && (
              <div className="flex flex-col mt-1 ml-4 pl-2 border-l-2 border-gray-700 space-y-1 animate-fade-in">
                <Link to="/admin/products" className="p-2 text-sm text-gray-400 hover:text-white hover:bg-gray-800 rounded transition-colors">
                  Product Catalog
                </Link>
                <Link to="/admin/categories" className="p-2 text-sm text-gray-400 hover:text-white hover:bg-gray-800 rounded transition-colors">
                  Product Categories
                </Link>
                <Link to="/admin/inventory-batches" className="p-2 text-sm text-gray-400 hover:text-white hover:bg-gray-800 rounded transition-colors">
                  Inventory Batches
                </Link>
                <Link to="/admin/inventory" className="p-2 text-sm text-gray-400 hover:text-white hover:bg-gray-800 rounded transition-colors">
                  Branch Stock
                </Link>
                <Link to="/admin/organization-stock" className="p-2 text-sm text-gray-400 hover:text-white hover:bg-gray-800 rounded transition-colors">
                  Organization Stock
                </Link>
                <Link to="/admin/inventory/receive" className="p-2 text-sm text-gray-400 hover:text-white hover:bg-gray-800 rounded transition-colors">
                  Receive Stock
                </Link>
                <Link to="/admin/inventory/remove" className="p-2 text-sm text-gray-400 hover:text-white hover:bg-gray-800 rounded transition-colors">
                  Remove Stock
                </Link>
                <Link to="/admin/transfer" className="p-2 text-sm text-gray-400 hover:text-white hover:bg-gray-800 rounded transition-colors">
                  Stock Transfers
                </Link>
                <Link to="/admin/inventory-logs" className="p-2 text-sm text-gray-400 hover:text-white hover:bg-gray-800 rounded transition-colors">
                  Audit Logs
                </Link>
                <Link to="/admin/returned-goods" className="p-2 text-sm text-gray-400 hover:text-white hover:bg-gray-800 rounded transition-colors">
                  Returned Goods
                </Link>
              </div>
            )}
          </div>
          {/* --- END DROPDOWN --- */}
           {/* --- PURCHASES DROPDOWN --- */}
          <div className="flex flex-col">
            <button
              onClick={() => setIsPurchasesOpen(!isPurchasesOpen)}
              className="w-full p-2 hover:bg-gray-800 rounded flex justify-between items-center transition-colors outline-none"
            >
              <span className="font-medium">Purchases</span>
              <svg
                className={`w-4 h-4 transform transition-transform duration-200 ${isPurchasesOpen ? 'rotate-180' : ''}`}
                fill="none"
                stroke="currentColor"
                viewBox="0 0 24 24"
              >
                <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M19 9l-7 7-7-7" />
              </svg>
            </button>

            {/* Expanded Links */}
            {isPurchasesOpen && (
              <div className="flex flex-col mt-1 ml-4 pl-2 border-l-2 border-gray-700 space-y-1 animate-fade-in">
                <Link to="/admin/purchase-orders" className="p-2 text-sm text-gray-400 hover:text-white hover:bg-gray-800 rounded transition-colors">
               Purchase Orders
                </Link>
                <Link to="/admin/suppliers" className="p-2 text-sm text-gray-400 hover:text-white hover:bg-gray-800 rounded transition-colors">
                Suppliers
                </Link>
                <Link to="/admin/supplier-payments" className="p-2 text-sm text-gray-400 hover:text-white hover:bg-gray-800 rounded transition-colors">
                Supplier Payments
                </Link>

              </div>
            )}
          </div>
          {/* --- END DROPDOWN --- */}
           {/* --- SALES DROPDOWN --- */}
          <div className="flex flex-col">
            <button
              onClick={() => setIsSalesOpen(!isSalesOpen)}
              className="w-full p-2 hover:bg-gray-800 rounded flex justify-between items-center transition-colors outline-none"
            >
              <span className="font-medium">Sales</span>
              <svg
                className={`w-4 h-4 transform transition-transform duration-200 ${isSalesOpen ? 'rotate-180' : ''}`}
                fill="none"
                stroke="currentColor"
                viewBox="0 0 24 24"
              >
                <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M19 9l-7 7-7-7" />
              </svg>
            </button>

            {/* Expanded Links */}
            {isSalesOpen && (
              <div className="flex flex-col mt-1 ml-4 pl-2 border-l-2 border-gray-700 space-y-1 animate-fade-in">
                <Link to="/admin/sales-orders" className="p-2 text-sm text-gray-400 hover:text-white hover:bg-gray-800 rounded transition-colors">
               Sales Orders
                </Link>
                <Link to="/admin/sales-payments" className="p-2 text-sm text-gray-400 hover:text-white hover:bg-gray-800 rounded transition-colors">
                  Sales Payments
                </Link>
                <Link to="/admin/eodreport" className="p-2 text-sm text-gray-400 hover:text-white hover:bg-gray-800 rounded transition-colors">
                  Void Sales
                </Link>

              </div>
            )}
          </div>
          {/* --- END DROPDOWN --- */}
          {/* --- ACCOUNTING DROPDOWN --- */}
          <div className="flex flex-col">
            <button
              onClick={() => setIsAccountingOpen(!isAccountingOpen)}
              className="w-full p-2 hover:bg-gray-800 rounded flex justify-between items-center transition-colors outline-none"
            >
              <span className="font-medium">Accounting</span>
              <svg
                className={`w-4 h-4 transform transition-transform duration-200 ${isAccountingOpen ? 'rotate-180' : ''}`}
                fill="none"
                stroke="currentColor"
                viewBox="0 0 24 24"
              >
                <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M19 9l-7 7-7-7" />
              </svg>
            </button>

            {/* Expanded Links */}
            {isAccountingOpen && (
              <div className="flex flex-col mt-1 ml-4 pl-2 border-l-2 border-gray-700 space-y-1 animate-fade-in">
                <Link to="/admin/accounting/chart-of-accounts" className="p-2 text-sm text-gray-400 hover:text-white hover:bg-gray-800 rounded transition-colors">
               Chart of Accounts
                </Link>
                <Link to="/admin/accounting/general-ledger" className="p-2 text-sm text-gray-400 hover:text-white hover:bg-gray-800 rounded transition-colors">
                  General Ledger
                </Link>
                <Link to="/admin/accounting/write-offs" className="p-2 text-sm text-gray-400 hover:text-white hover:bg-gray-800 rounded transition-colors">
                  Bad Debt Write-Offs
                </Link>
                <Link to="/admin/accounting/reports" className="p-2 text-sm text-gray-400 hover:text-white hover:bg-gray-800 rounded transition-colors">
                  Financial Reports
                </Link>
                <Link to="/admin/accounting/periods" className="p-2 text-sm text-gray-400 hover:text-white hover:bg-gray-800 rounded transition-colors">
                  Financial Periods
                </Link>
                <Link to="/admin/accounting/settings" className="p-2 text-sm text-gray-400 hover:text-white hover:bg-gray-800 rounded transition-colors">
                  Accounting Settings
                </Link>


              </div>
            )}
          </div>
          {/* --- END DROPDOWN --- */}

          <Link to="/admin/customers" className="p-2 hover:bg-gray-800 rounded transition-colors">Customers</Link>
          <Link to="/admin/expenses" className="p-2 hover:bg-gray-800 rounded transition-colors">Expenses</Link>
          <Link to="/admin/users" className="p-2 hover:bg-gray-800 rounded transition-colors">Users & Roles</Link>

          <Link to="/admin/settings" className="p-2 hover:bg-gray-800 rounded transition-colors">Settings</Link>


          {/* --- REPORTS DROPDOWN --- */}
          <div className="flex flex-col">
            <button
              onClick={() => setIsReportsOpen(!isReportsOpen)}
              className="w-full p-2 hover:bg-gray-800 rounded flex justify-between items-center transition-colors outline-none"
            >
              <span className="font-medium">Reports</span>
              <svg
                className={`w-4 h-4 transform transition-transform duration-200 ${isReportsOpen ? 'rotate-180' : ''}`}
                fill="none"
                stroke="currentColor"
                viewBox="0 0 24 24"
              >
                <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="2" d="M19 9l-7 7-7-7" />
              </svg>
            </button>

            {/* Expanded Links */}
            {isReportsOpen && (
              <div className="flex flex-col mt-1 ml-4 pl-2 border-l-2 border-gray-700 space-y-1 animate-fade-in">
                <Link to="/admin/shift-reports" className="p-2 text-sm text-gray-400 hover:text-white hover:bg-gray-800 rounded transition-colors">
                 Cashier Shift Reports
                </Link>
                <Link to="/admin/eodreport" className="p-2 text-sm text-gray-400 hover:text-white hover:bg-gray-800 rounded transition-colors">
                  End of Day Reports
                </Link>
                <Link to="/admin/periodicreport" className="p-2 text-sm text-gray-400 hover:text-white hover:bg-gray-800 rounded transition-colors">
                  Periodic Reports
                </Link>


                {/* <Link to="" className="p-2 text-sm text-gray-400 hover:text-white hover:bg-gray-800 rounded transition-colors">
                  Profit reports
                </Link> */}

              </div>
            )}
          </div>
          {/* --- END DROPDOWN --- */}

        </nav>

        <div className="p-4 border-t border-gray-800">
          <button
            onClick={handleLogout}
            className="w-full bg-red-600 hover:bg-red-700 p-2 rounded font-bold transition-colors shadow-sm"
          >
            Logout
          </button>
        </div>
      </aside>

      {/* Main Content Area */}
      <main className="flex-1 overflow-auto bg-gray-100">
        <Outlet />
      </main>
    </div>
  );
};

export default AdminLayout;