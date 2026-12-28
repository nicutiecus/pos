import React, { useState, useEffect } from 'react';
import { toast } from 'sonner';
import api from '../../api/axiosInstance';
import { getApiErrorMessage } from '../../utils/apiError';

// --- Interfaces ---
interface AccountOption {
  id: string;
  name: string;
  code: string;
}

interface DefaultAccounts {
  default_inventory_account: string;
  default_ar_account: string;
  default_ap_account: string;
  default_sales_account: string;
  default_cogs_account: string; // Cost of Goods Sold
  default_cash_account: string;
  default_pos_account: string;
  default_transfer_account: string;
  default_discount_account: string;
  default_inventory_loss_account: string;
  default_inventory_in_transit_account: string;
  default_bad_debt_expense_account: string;
  default_bad_debt_recovery_account: string;
  default_retained_earnings_account: string;
}

interface OpeningBalanceStatus {
  accounts_receivable: string | number;
  inventory: string | number;
  accounts_payable: string | number;
  equity: string | number;
  customer_debt_total: string | number;
  supplier_debt_total: string | number;
  posted_customer_receivable: string | number;
  gl_inventory: string | number;
  gl_accounts_payable: string | number;
  opening_balance_posted: boolean;
  status: 'posted' | 'required' | 'not_required';
  journal_entry_id: number | null;
  posting_date: string | null;
  accounting_enabled: boolean;
  missing_accounts: string[];
  has_balances: boolean;
  can_post: boolean;
  sales_revenue_account_missing?: boolean;
  reconciliation_warnings?: string[];
  customer_breakdown?: Array<{
    customer_id: string;
    customer_name: string;
    phone?: string;
    ledger_debt: string | number;
    posted_receivable: string | number;
    opening_amount: string | number;
  }>;
  inventory_breakdown?: Array<{
    product_id: number | string;
    product_name: string;
    sku?: string;
    quantity: string | number;
    value: string | number;
  }>;
  supplier_breakdown?: Array<{
    supplier_id: string;
    supplier_name: string;
    phone?: string;
    current_debt: string | number;
  }>;
}

interface AccountTypeCodes {
  asset_prefix: string;
  liability_prefix: string;
  equity_prefix: string;
  revenue_prefix: string;
  expense_prefix: string;
}

const AccountingSettings: React.FC = () => {
  const [activeTab, setActiveTab] = useState<'defaults' | 'codes' | 'opening'>('defaults');
  const [isLoading, setIsLoading] = useState(true);
  const [isSaving, setIsSaving] = useState(false);
  const [isPostingOpening, setIsPostingOpening] = useState(false);
  const [strictMode, setStrictMode] = useState(false);
  const [strictModeLocked, setStrictModeLocked] = useState(false);
  const [accountingEnabled, setAccountingEnabled] = useState(false);
  const [openingStatus, setOpeningStatus] = useState<OpeningBalanceStatus | null>(null);
  const [isLoadingOpening, setIsLoadingOpening] = useState(false);
  const [openingDate, setOpeningDate] = useState(new Date().toISOString().split('T')[0]);

  // Form States
  const [availableAccounts, setAvailableAccounts] = useState<AccountOption[]>([]);
  const [defaultAccounts, setDefaultAccounts] = useState<DefaultAccounts>({
    default_inventory_account: '',
    default_ar_account: '',
    default_ap_account: '',
    default_sales_account: '',
    default_cogs_account: '',
    default_cash_account: '',
    default_pos_account: '',
    default_transfer_account: '',
    default_discount_account:'',
    default_inventory_loss_account: '',
    default_inventory_in_transit_account: '',
    default_bad_debt_expense_account: '',
    default_bad_debt_recovery_account: '',
    default_retained_earnings_account: ''
  });
  const [typeCodes, setTypeCodes] = useState<AccountTypeCodes>({
    asset_prefix: '1000',
    liability_prefix: '2000',
    equity_prefix: '3000',
    revenue_prefix: '4000',
    expense_prefix: '5000'
  });

  const fetchOpeningStatus = async () => {
    setIsLoadingOpening(true);
    try {
      const res = await api.get('/accounting/opening-balances/');
      setOpeningStatus(res.data);
    } catch (err: any) {
      console.error('Failed to load opening balance status', err);
      setOpeningStatus(null);
      toast.error(
        getApiErrorMessage(err, 'We could not fetch opening balances. Please try again.')
      );
    } finally {
      setIsLoadingOpening(false);
    }
  };

  const computeAccountingEnabled = (data: any) =>
    Boolean(
      data?.default_sales_account ||
        data?.default_ar_account ||
        data?.default_cash_account ||
        data?.default_pos_account ||
        data?.default_transfer_account
    );

  const fetchSettings = async () => {
    setIsLoading(true);
    try {
      // Fetch dropdown options for the Chart of Accounts
      const accountsRes = await api.get('/accounting/accounts/');
      setAvailableAccounts(accountsRes.data);

      // Fetch current accounting settings
      const settingsRes = await api.get('/accounting/settings/');
      const data = settingsRes.data || {};
      // Safely map and convert to strings to ensure strict matching with <select> options
      setDefaultAccounts({
        default_inventory_account: data.default_inventory_account?.toString() || '',
        default_ar_account: data.default_ar_account?.toString() || '',
        default_ap_account: data.default_ap_account?.toString() || '',
        default_sales_account: data.default_sales_account?.toString() || '',
        default_cogs_account: data.default_cogs_account?.toString() || '',
        default_cash_account: data.default_cash_account?.toString() || '',
        default_pos_account: data.default_pos_account?.toString() || '',
        default_transfer_account: data.default_transfer_account?.toString() || '',
        default_discount_account: data.default_discount_account?.toString() || '',
        default_inventory_in_transit_account: data.default_inventory_in_tranist_account?.toString() || '',
        default_inventory_loss_account: data.default_inventory_loss_account?.toString() || '',
        default_bad_debt_expense_account: data.default_bad_debt_expense_account?.toString() || '',
        default_bad_debt_recovery_account: data.default_bad_debt_recovery_account?.toString() || '',
        default_retained_earnings_account: data.default_retained_earnings_account?.toString() || '',
      });
      setTypeCodes(settingsRes.data.account_type_codes || {
        asset_prefix: data.asset_prefix || '1000',
        liability_prefix: data.liability_prefix || '2000',
        equity_prefix: data.equity_prefix || '3000',
        revenue_prefix: data.revenue_prefix || '4000',
        expense_prefix: data.expense_prefix || '5000'
      });
      setStrictMode(Boolean(data.accounting_strict_mode));
      setStrictModeLocked(Boolean(data.strict_mode_locked || data.accounting_strict_mode));
      const enabled = computeAccountingEnabled(data);
      setAccountingEnabled(enabled);
      if (enabled) {
        void fetchOpeningStatus();
      }
    } catch (err: any) {
      console.error('Failed to load accounting settings', err);
      toast.error(
        getApiErrorMessage(
          err,
          'We could not load accounting settings. Check that the server is running and try again.'
        )
      );
    } finally {
      setIsLoading(false);
    }
  };

  // --- Fetch Data ---
  useEffect(() => {
    fetchSettings();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // Opening balances are only fetched when the admin actually opens the tab.
  useEffect(() => {
    if (activeTab === 'opening') {
      fetchOpeningStatus();
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [activeTab]);

  // --- Handlers ---
  const handleSaveDefaults = async (e: React.FormEvent) => {
    e.preventDefault();
    setIsSaving(true);
    try {
      const payload = Object.fromEntries(
      Object.entries(defaultAccounts).map(([key, value]) => [key, value === '' ? null : value])
    );
      payload.accounting_strict_mode = strictMode || strictModeLocked;
      const res = await api.patch('/accounting/settings/', payload);
      if (res.data) {
        setStrictMode(Boolean(res.data.accounting_strict_mode));
        setStrictModeLocked(Boolean(res.data.strict_mode_locked || res.data.accounting_strict_mode));
        const enabled = computeAccountingEnabled(res.data);
        setAccountingEnabled(enabled);
        if (enabled) {
          void fetchOpeningStatus();
        } else {
          setOpeningStatus(null);
        }
      }
      toast.success('Default accounts updated successfully.');
    } catch (err: any) {
      toast.error(getApiErrorMessage(err, 'We could not save your changes. Please try again.'));
    } finally {
      setIsSaving(false);
    }
  };

  const handleToggleStrictMode = async (nextValue: boolean) => {
    if (strictModeLocked) {
      toast.info('Strict accounting mode is locked because your accounting setup is complete.');
      return;
    }
    const previous = strictMode;
    setStrictMode(nextValue);
    try {
      const res = await api.patch('/accounting/settings/', {
        accounting_strict_mode: nextValue,
      });
      const savedValue = Boolean(res.data?.accounting_strict_mode ?? nextValue);
      setStrictMode(savedValue);
      setStrictModeLocked(Boolean(res.data?.strict_mode_locked || savedValue));
      toast.success(
        savedValue
          ? 'Strict accounting mode enabled.'
          : 'Strict accounting mode disabled.'
      );
    } catch (err: any) {
      setStrictMode(previous);
      toast.error(
        getApiErrorMessage(err, 'We could not update strict accounting mode. Please try again.')
      );
    }
  };

  const handleSaveCodes = async (e: React.FormEvent) => {
    e.preventDefault();
    setIsSaving(true);
    try {
      await api.patch('/accounting/settings/', {
        asset_prefix: typeCodes.asset_prefix,
        liability_prefix: typeCodes.liability_prefix,
        equity_prefix: typeCodes.equity_prefix,
        revenue_prefix: typeCodes.revenue_prefix,
        expense_prefix: typeCodes.expense_prefix,
      });
      toast.success('Account type codes updated successfully.');
    } catch (err: any) {
      toast.error(getApiErrorMessage(err, 'We could not save your changes. Please try again.'));
    } finally {
      setIsSaving(false);
    }
  };

  const handlePostOpeningBalances = async () => {
    setIsPostingOpening(true);
    try {
      const res = await api.post('/accounting/opening-balances/', {
        posting_date: openingDate || undefined,
      });
      const summary = res.data?.summary || {};
      const entryId = res.data?.journal_entry?.id ?? res.data?.status?.journal_entry_id;
      const postingDate = res.data?.journal_entry?.date || summary.posting_date || openingDate;
      const formatAmount = (value: unknown) => `₦${Number(value || 0).toLocaleString()}`;
      toast.success('Opening balances posted successfully', {
        description: (
          <div className="space-y-1 text-xs leading-relaxed">
            <p>
              Posting date: <strong>{postingDate}</strong>
              {' · '}
              Journal entry: <strong>#{entryId ?? '—'}</strong>
            </p>
            <p>
              Accounts Receivable {formatAmount(summary.accounts_receivable)}
              {' · '}
              Inventory {formatAmount(summary.inventory)}
            </p>
            <p>
              Accounts Payable {formatAmount(summary.accounts_payable)}
              {' · '}
              Opening Equity {formatAmount(summary.equity)}
              {summary.equity_side ? ` (${summary.equity_side === 'debit' ? 'Dr' : 'Cr'})` : ''}
            </p>
          </div>
        ),
        duration: 12000,
        closeButton: true,
      });
      if (res.data.status) setOpeningStatus(res.data.status);
      else await fetchOpeningStatus();
    } catch (err: any) {
      toast.error(
        getApiErrorMessage(err, 'We could not post opening balances. Please try again.'),
        { duration: 8000 }
      );
    } finally {
      setIsPostingOpening(false);
    }
  };

  const requiredMappings: Array<{ key: keyof DefaultAccounts; label: string }> = [
    { key: 'default_ar_account', label: 'Accounts Receivable' },
    { key: 'default_ap_account', label: 'Accounts Payable' },
    { key: 'default_inventory_account', label: 'Inventory Asset' },
    { key: 'default_sales_account', label: 'Sales Revenue' },
    { key: 'default_cash_account', label: 'Cash Payment' },
    { key: 'default_pos_account', label: 'POS Payment' },
    { key: 'default_transfer_account', label: 'Transfer Payment' },
    { key: 'default_discount_account', label: 'Sales Discount' },
    { key: 'default_cogs_account', label: 'Cost of Goods Sold' },
    { key: 'default_bad_debt_expense_account', label: 'Bad Debt Expense' },
    { key: 'default_retained_earnings_account', label: 'Retained Earnings' },
  ];
  const missingMappings = requiredMappings.filter((item) => !defaultAccounts[item.key]);

  if (isLoading) {
    return <div className="p-10 text-center text-gray-500 font-medium">Loading Settings...</div>;
  }


  return (
    <div className="max-w-4xl mx-auto space-y-6">
      
      {/* Header */}
      <div className="bg-white p-6 rounded-xl shadow-sm border border-gray-200">
        <h2 className="text-2xl font-black text-gray-800 tracking-tight">Accounting Settings</h2>
        <p className="text-sm text-gray-500 mt-1">Configure ledger mappings and chart of account numbering rules.</p>
        {accountingEnabled && missingMappings.length > 0 && (
          <div className="mt-4 rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-900">
            <p className="font-bold">Complete your accounting setup</p>
            <p className="mt-1">
              These mappings are still missing: {missingMappings.map((item) => item.label).join(', ')}.
              Sales and write-offs may not be posted to accounting until they are set up, and your books may not be balanced.
            </p>
          </div>
        )}
        {accountingEnabled && openingStatus?.accounting_enabled && openingStatus.status === 'required' && (
          <div className="mt-3 rounded-xl border border-blue-200 bg-blue-50 px-4 py-3 text-sm text-blue-900">
            <p className="font-bold">Opening balances have not been posted yet</p>
            <p className="mt-1">
              Debts and stock that existed before accounting was enabled are not in the General Ledger yet.
              Review and post opening balances so your books stay balanced.
            </p>
          </div>
        )}
      </div>

      {/* Navigation Tabs */}
      <div className="flex border-b border-gray-200 bg-white px-2 pt-2 rounded-t-xl shadow-sm">
        <button
          onClick={() => setActiveTab('defaults')}
          className={`px-6 py-3 text-sm font-bold border-b-2 transition-colors ${activeTab === 'defaults' ? 'border-blue-600 text-blue-600' : 'border-transparent text-gray-500 hover:text-gray-700'}`}
        >
          Default Accounts
        </button>
        <button
          onClick={() => setActiveTab('codes')}
          className={`px-6 py-3 text-sm font-bold border-b-2 transition-colors ${activeTab === 'codes' ? 'border-blue-600 text-blue-600' : 'border-transparent text-gray-500 hover:text-gray-700'}`}
        >
          Account Type Codes
        </button>
        <button
          onClick={() => setActiveTab('opening')}
          className={`px-6 py-3 text-sm font-bold border-b-2 transition-colors ${activeTab === 'opening' ? 'border-blue-600 text-blue-600' : 'border-transparent text-gray-500 hover:text-gray-700'}`}
        >
          Opening Balances
        </button>
      </div>

      {/* Tab Content: Default Accounts */}
      {activeTab === 'defaults' && (
        <div className="bg-white p-6 rounded-b-xl shadow-sm border border-gray-200 border-t-0 animate-fade-in">
          <form onSubmit={handleSaveDefaults} className="space-y-5">
            
            <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
              <div>
                <label className="block text-sm font-bold text-gray-700 mb-1">Accounts Receivable</label>
                <p className="text-xs text-gray-500 mb-2">Default ledger for customer debts.</p>
                <select 
                  value={defaultAccounts.default_ar_account || ''} 
                  onChange={(e) => setDefaultAccounts({...defaultAccounts, default_ar_account: e.target.value})}
                  className="w-full border border-gray-300 p-2.5 rounded-lg focus:ring-2 focus:ring-blue-500 outline-none text-sm"
                >
                  <option value="">Select Account...</option>
                  {availableAccounts.map(acc => (
                    <option key={acc.id} value={acc.id.toString()}>{acc.code} - {acc.name}</option>
                  ))}
                </select>
              </div>

              <div>
                <label className="block text-sm font-bold text-gray-700 mb-1">Accounts Payable</label>
                <p className="text-xs text-gray-500 mb-2">Default ledger for vendor debts.</p>
                <select 
                  value={defaultAccounts.default_ap_account || ''} 
                  onChange={(e) => setDefaultAccounts({...defaultAccounts, default_ap_account: e.target.value})}
                  className="w-full border border-gray-300 p-2.5 rounded-lg focus:ring-2 focus:ring-blue-500 outline-none text-sm"
                >
                  <option value="">Select Account...</option>
                  {availableAccounts.map(acc => (
                    <option key={acc.id} value={acc.id.toString()}>{acc.code} - {acc.name}</option>
                  ))}
                </select>
              </div>

              <div>
                <label className="block text-sm font-bold text-gray-700 mb-1">Inventory Asset</label>
                <p className="text-xs text-gray-500 mb-2">Holds the value of physical stock on hand.</p>
                <select 
                  value={defaultAccounts.default_inventory_account || ''} 
                  onChange={(e) => setDefaultAccounts({...defaultAccounts, default_inventory_account: e.target.value})}
                  className="w-full border border-gray-300 p-2.5 rounded-lg focus:ring-2 focus:ring-blue-500 outline-none text-sm"
                >
                  <option value="">Select Account...</option>
                  {availableAccounts.map(acc => (
                    <option key={acc.id} value={acc.id.toString()}>{acc.code} - {acc.name}</option>
                  ))}
                </select>
              </div>

              <div>
                <label className="block text-sm font-bold text-gray-700 mb-1">Inventory Loss</label>
                <p className="text-xs text-gray-500 mb-2">Holds the value of lost stock.</p>
                <select 
                  value={defaultAccounts.default_inventory_loss_account || ''} 
                  onChange={(e) => setDefaultAccounts({...defaultAccounts, default_inventory_loss_account: e.target.value})}
                  className="w-full border border-gray-300 p-2.5 rounded-lg focus:ring-2 focus:ring-blue-500 outline-none text-sm"
                >
                  <option value="">Select Account...</option>
                  {availableAccounts.map(acc => (
                    <option key={acc.id} value={acc.id.toString()}>{acc.code} - {acc.name}</option>
                  ))}
                </select>
              </div>

              <div>
                <label className="block text-sm font-bold text-gray-700 mb-1">Inventory In Transit</label>
                <p className="text-xs text-gray-500 mb-2">Holds the value of stock being transferred</p>
                <select 
                  value={defaultAccounts.default_inventory_in_transit_account || ''} 
                  onChange={(e) => setDefaultAccounts({...defaultAccounts, default_inventory_in_transit_account: e.target.value})}
                  className="w-full border border-gray-300 p-2.5 rounded-lg focus:ring-2 focus:ring-blue-500 outline-none text-sm"
                >
                  <option value="">Select Account...</option>
                  {availableAccounts.map(acc => (
                    <option key={acc.id} value={acc.id.toString()}>{acc.code} - {acc.name}</option>
                  ))}
                </select>
              </div>

              <div>
                <label className="block text-sm font-bold text-gray-700 mb-1">Sales Revenue</label>
                <p className="text-xs text-gray-500 mb-2">
                  Revenue (income) account credited for sales. This is revenue, not an asset. Use a Revenue-type account here.
                </p>
                <select 
                  value={defaultAccounts.default_sales_account || ''} 
                  onChange={(e) => setDefaultAccounts({...defaultAccounts, default_sales_account: e.target.value})}
                  className="w-full border border-gray-300 p-2.5 rounded-lg focus:ring-2 focus:ring-blue-500 outline-none text-sm"
                >
                  <option value="">Select Account...</option>
                  {availableAccounts.map(acc => (
                    <option key={acc.id} value={acc.id.toString()}>{acc.code} - {acc.name}</option>
                  ))}
                </select>
              </div>

               <div>
                <label className="block text-sm font-bold text-gray-700 mb-1">Sales Cash</label>
                <p className="text-xs text-gray-500 mb-2">
                  Asset (Cash/Bank) account that receives cash paid at the counter. Not revenue — the sale income is credited to Sales Revenue.
                </p>
                <select 
                  value={defaultAccounts.default_cash_account || ''}
                  onChange={(e) => setDefaultAccounts({...defaultAccounts, default_cash_account: e.target.value})}
                  className="w-full border border-gray-300 p-2.5 rounded-lg focus:ring-2 focus:ring-blue-500 outline-none text-sm"
                >
                  <option value="">Select Account...</option>
                  {availableAccounts.map(acc => (
                    <option key={acc.id} value={acc.id.toString()}>{acc.code} - {acc.name}</option>
                  ))}
                </select>
              </div>

               <div>
                <label className="block text-sm font-bold text-gray-700 mb-1">Sales POS</label>
                <p className="text-xs text-gray-500 mb-2">Asset account that receives POS/card payments. Sale income is still credited to Sales Revenue.</p>
                <select 
                  value={defaultAccounts.default_pos_account || ''} 
                  onChange={(e) => setDefaultAccounts({...defaultAccounts, default_pos_account: e.target.value})}
                  className="w-full border border-gray-300 p-2.5 rounded-lg focus:ring-2 focus:ring-blue-500 outline-none text-sm"
                >
                  <option value="">Select Account...</option>
                  {availableAccounts.map(acc => (
                    <option key={acc.id} value={acc.id.toString()}>{acc.code} - {acc.name}</option>
                  ))}
                </select>
              </div>

               <div>
                <label className="block text-sm font-bold text-gray-700 mb-1">Sales Transfer</label>
                <p className="text-xs text-gray-500 mb-2">Asset (Bank) account that receives transfer payments. Sale income is still credited to Sales Revenue.</p>
                <select 
                  value={defaultAccounts.default_transfer_account || ''} 
                  onChange={(e) => setDefaultAccounts({...defaultAccounts, default_transfer_account: e.target.value})}
                  className="w-full border border-gray-300 p-2.5 rounded-lg focus:ring-2 focus:ring-blue-500 outline-none text-sm"
                >
                  <option value="">Select Account...</option>
                  {availableAccounts.map(acc => (
                    <option key={acc.id} value={acc.id.toString()}>{acc.code} - {acc.name}</option>
                  ))}
                </select>
              </div>

               <div>
                <label className="block text-sm font-bold text-gray-700 mb-1">Cost of Goods</label>
                <p className="text-xs text-gray-500 mb-2">Default destination for purchase expenses</p>
                <select 
                  value={defaultAccounts.default_cogs_account || ''} 
                  onChange={(e) => setDefaultAccounts({...defaultAccounts, default_cogs_account: e.target.value})}
                  className="w-full border border-gray-300 p-2.5 rounded-lg focus:ring-2 focus:ring-blue-500 outline-none text-sm"
                >
                  <option value="">Select Account...</option>
                  {availableAccounts.map(acc => (
                    <option key={acc.id} value={acc.id.toString()}>{acc.code} - {acc.name}</option>
                  ))}
                </select>
              </div>

               <div>
                <label className="block text-sm font-bold text-gray-700 mb-1"> Sales Discount</label>
                <p className="text-xs text-gray-500 mb-2">Default destination for disounts at sale </p>
                <select 
                  value={defaultAccounts.default_discount_account || ''} 
                  onChange={(e) => setDefaultAccounts({...defaultAccounts, default_discount_account: e.target.value})}
                  className="w-full border border-gray-300 p-2.5 rounded-lg focus:ring-2 focus:ring-blue-500 outline-none text-sm"
                >
                  <option value="">Select Account...</option>
                  {availableAccounts.map(acc => (
                    <option key={acc.id} value={acc.id.toString()}>{acc.code} - {acc.name}</option>
                  ))}
                </select>
              </div>

              <div>
                <label className="block text-sm font-bold text-gray-700 mb-1">Bad Debt Expense</label>
                <p className="text-xs text-gray-500 mb-2">Debited when customer debt is written off. Use an Expense account (sub-type: Bad Debt Expense).</p>
                <select
                  value={defaultAccounts.default_bad_debt_expense_account || ''}
                  onChange={(e) => setDefaultAccounts({...defaultAccounts, default_bad_debt_expense_account: e.target.value})}
                  className="w-full border border-gray-300 p-2.5 rounded-lg focus:ring-2 focus:ring-blue-500 outline-none text-sm"
                >
                  <option value="">Select Account...</option>
                  {availableAccounts.map(acc => (
                    <option key={acc.id} value={acc.id.toString()}>{acc.code} - {acc.name}</option>
                  ))}
                </select>
              </div>

              <div>
                <label className="block text-sm font-bold text-gray-700 mb-1">Bad Debt Recovery Income (Optional)</label>
                <p className="text-xs text-gray-500 mb-2">Credited when previously written-off debt is recovered. If left blank, Bad Debt Expense is credited instead.</p>
                <select
                  value={defaultAccounts.default_bad_debt_recovery_account || ''}
                  onChange={(e) => setDefaultAccounts({...defaultAccounts, default_bad_debt_recovery_account: e.target.value})}
                  className="w-full border border-gray-300 p-2.5 rounded-lg focus:ring-2 focus:ring-blue-500 outline-none text-sm"
                >
                  <option value="">Use Bad Debt Expense account</option>
                  {availableAccounts.map(acc => (
                    <option key={acc.id} value={acc.id.toString()}>{acc.code} - {acc.name}</option>
                  ))}
                </select>
              </div>

              <div>
                <label className="block text-sm font-bold text-gray-700 mb-1">Retained Earnings</label>
                <p className="text-xs text-gray-500 mb-2">Equity account used for year-end close and opening balance differences.</p>
                <select
                  value={defaultAccounts.default_retained_earnings_account || ''}
                  onChange={(e) => setDefaultAccounts({...defaultAccounts, default_retained_earnings_account: e.target.value})}
                  className="w-full border border-gray-300 p-2.5 rounded-lg focus:ring-2 focus:ring-blue-500 outline-none text-sm"
                >
                  <option value="">Select Account...</option>
                  {availableAccounts.map(acc => (
                    <option key={acc.id} value={acc.id.toString()}>{acc.code} - {acc.name}</option>
                  ))}
                </select>
              </div>
           
            </div>

            <div className="rounded-xl border border-slate-200 bg-slate-50 p-4">
              <div className="flex items-start justify-between gap-4">
                <div>
                  <p className="text-sm font-bold text-gray-800">
                    Strict accounting mode
                    {strictModeLocked && (
                      <span className="ml-2 rounded-full bg-blue-100 px-2 py-0.5 text-[11px] font-bold text-blue-700">
                        Locked
                      </span>
                    )}
                  </p>
                  <p className="mt-1 text-xs text-gray-500">
                    When on, sales and write-offs are blocked if accounting is enabled but required
                    accounts are missing or old debt is not yet in the General Ledger. When on and
                    setup is complete, it cannot be turned off. When off, they warn and can continue.
                    {strictModeLocked && (
                      <span className="mt-1 block font-semibold text-blue-700">
                        Strict mode locks once it is enabled or once all required accounting
                        mappings are complete, and cannot be turned off afterwards.
                      </span>
                    )}
                  </p>
                </div>
                <button
                  type="button"
                  role="switch"
                  aria-checked={strictMode}
                  aria-label="Toggle strict accounting mode"
                  aria-disabled={strictModeLocked}
                  disabled={strictModeLocked}
                  onClick={() => handleToggleStrictMode(!strictMode)}
                  className={`relative inline-flex h-7 w-12 shrink-0 items-center rounded-full border transition-colors focus:outline-none focus:ring-2 focus:ring-blue-500 focus:ring-offset-2 ${
                    strictMode
                      ? 'border-blue-600 bg-blue-600'
                      : 'border-gray-300 bg-gray-200'
                  } ${strictModeLocked ? 'cursor-not-allowed opacity-70' : ''}`}
                >
                  <span
                    className={`inline-block h-5 w-5 transform rounded-full bg-white shadow transition-transform ${
                      strictMode ? 'translate-x-6' : 'translate-x-1'
                    }`}
                  />
                </button>
              </div>
              <p className={`mt-2 text-xs font-semibold ${strictMode ? 'text-blue-700' : 'text-gray-500'}`}>
                {strictMode ? (strictModeLocked ? 'Enabled and locked' : 'Enabled') : 'Disabled'}
              </p>
            </div>

            <div className="pt-4 flex justify-end">
              <button 
                type="submit" 
                disabled={isSaving} 
                className="px-6 py-2.5 bg-blue-600 text-white rounded-lg font-bold hover:bg-blue-700 disabled:opacity-50 transition-colors shadow-sm"
              >
                {isSaving ? 'Saving...' : 'Save Default Accounts'}
              </button>
            </div>
          </form>
        </div>
      )}

      {/* Tab Content: Account Type Codes */}
      {activeTab === 'codes' && (
        <div className="bg-white p-6 rounded-b-xl shadow-sm border border-gray-200 border-t-0 animate-fade-in">
          <form onSubmit={handleSaveCodes} className="space-y-5">
            <p className="text-sm text-gray-600 mb-4 bg-blue-50 p-3 rounded border border-blue-100">
              Define the numbering blocks for your Chart of Accounts. For example, if Assets are set to <strong>1000</strong>, all new Asset accounts will automatically generate codes sequentially (e.g., 1001, 1002).
            </p>
            
            <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
              <div>
                <label className="block text-sm font-bold text-gray-700 mb-1">Asset Prefix</label>
                <input 
                  type="text" 
                  value={typeCodes.asset_prefix} 
                  onChange={(e) => setTypeCodes({...typeCodes, asset_prefix: e.target.value})}
                  className="w-full border border-gray-300 p-2.5 rounded-lg focus:ring-2 focus:ring-blue-500 outline-none font-mono text-sm"
                  placeholder="1000"
                />
              </div>
              
              <div>
                <label className="block text-sm font-bold text-gray-700 mb-1">Liability Prefix</label>
                <input 
                  type="text" 
                  value={typeCodes.liability_prefix} 
                  onChange={(e) => setTypeCodes({...typeCodes, liability_prefix: e.target.value})}
                  className="w-full border border-gray-300 p-2.5 rounded-lg focus:ring-2 focus:ring-blue-500 outline-none font-mono text-sm"
                  placeholder="2000"
                />
              </div>

              <div>
                <label className="block text-sm font-bold text-gray-700 mb-1">Equity Prefix</label>
                <input 
                  type="text" 
                  value={typeCodes.equity_prefix} 
                  onChange={(e) => setTypeCodes({...typeCodes, equity_prefix: e.target.value})}
                  className="w-full border border-gray-300 p-2.5 rounded-lg focus:ring-2 focus:ring-blue-500 outline-none font-mono text-sm"
                  placeholder="3000"
                />
              </div>

              <div>
                <label className="block text-sm font-bold text-gray-700 mb-1">Revenue Prefix</label>
                <input 
                  type="text" 
                  value={typeCodes.revenue_prefix} 
                  onChange={(e) => setTypeCodes({...typeCodes, revenue_prefix: e.target.value})}
                  className="w-full border border-gray-300 p-2.5 rounded-lg focus:ring-2 focus:ring-blue-500 outline-none font-mono text-sm"
                  placeholder="4000"
                />
              </div>

              <div>
                <label className="block text-sm font-bold text-gray-700 mb-1">Expense Prefix</label>
                <input 
                  type="text" 
                  value={typeCodes.expense_prefix} 
                  onChange={(e) => setTypeCodes({...typeCodes, expense_prefix: e.target.value})}
                  className="w-full border border-gray-300 p-2.5 rounded-lg focus:ring-2 focus:ring-blue-500 outline-none font-mono text-sm"
                  placeholder="5000"
                />
              </div>
            </div>

            <div className="pt-4 flex justify-end">
              <button 
                type="submit" 
                disabled={isSaving} 
                className="px-6 py-2.5 bg-blue-600 text-white rounded-lg font-bold hover:bg-blue-700 disabled:opacity-50 transition-colors shadow-sm"
              >
                {isSaving ? 'Saving...' : 'Save Account Codes'}
              </button>
            </div>
          </form>
        </div>
      )}

      {/* Tab Content: Opening Balances */}
      {activeTab === 'opening' && (
        <div className="bg-white p-6 rounded-b-xl shadow-sm border border-gray-200 border-t-0 animate-fade-in space-y-5">
          <div>
            <h3 className="text-lg font-bold text-gray-800">Opening Balance Reconciliation</h3>
            <p className="text-sm text-gray-500 mt-1">
              Use this once, when accounting is enabled for a business that already has customer debts,
              supplier debts, or stock. It posts the existing balances to the General Ledger so later
              payments and write-offs keep your books balanced.
            </p>
          </div>

          {isLoadingOpening ? (
            <div className="text-sm text-gray-500">Loading opening balance preview...</div>
          ) : !openingStatus ? (
            <div>
              <button
                type="button"
                onClick={fetchOpeningStatus}
                className="rounded-lg bg-blue-600 px-4 py-2 text-sm font-bold text-white hover:bg-blue-700"
              >
                Load Opening Balances
              </button>
            </div>
          ) : (
            <>
              {openingStatus.reconciliation_warnings &&
                openingStatus.reconciliation_warnings.length > 0 && (
                  <div className="rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-900">
                    <p className="font-bold">Reconciliation warnings</p>
                    <ul className="mt-1 list-disc space-y-1 pl-5 text-xs">
                      {openingStatus.reconciliation_warnings.map((warning, index) => (
                        <li key={index}>{warning}</li>
                      ))}
                    </ul>
                  </div>
                )}
              {openingStatus.accounting_enabled && openingStatus.sales_revenue_account_missing && (
                <div className="rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-900">
                  <p className="font-bold">Sales Revenue account is not set up</p>
                  <p className="mt-1 text-xs">
                    New sales will skip their journal entries until you map a Sales Revenue account in
                    Default Accounts. Opening balances cannot fix this.
                  </p>
                </div>
              )}
              <div className="rounded-xl border border-blue-100 bg-blue-50 px-4 py-3 text-xs text-blue-900">
                <p className="font-bold">What opening balances cover</p>
                <p className="mt-1">
                  Opening balances only post balance-sheet balances: customer debts (Accounts Receivable),
                  stock on hand (Inventory), supplier debts (Accounts Payable), and Opening Balance Equity.
                  Sales Revenue and Cost of Goods Sold are posted when each sale is recorded; old sales
                  are not replayed here.
                </p>
              </div>
              {openingStatus.opening_balance_posted ? (
                <div className="rounded-xl border border-green-200 bg-green-50 px-4 py-3 text-sm text-green-900">
                  <p className="font-bold">Opening balances have been posted.</p>
                  <p className="mt-1">
                    Journal entry #{openingStatus.journal_entry_id}
                    {openingStatus.posting_date ? ` dated ${openingStatus.posting_date}` : ''}.
                  </p>
                </div>
              ) : openingStatus.status === 'not_required' ? (
                <div className="rounded-xl border border-green-200 bg-green-50 px-4 py-3 text-sm text-green-900">
                  <p className="font-bold">
                    Opening balances are {openingStatus.accounting_enabled ? 'not required' : 'not required yet'}.
                  </p>
                  <p className="mt-1">
                    {openingStatus.accounting_enabled
                      ? 'Your customer ledger debts, stock value, and supplier balances already match the General Ledger. There is nothing to post.'
                      : 'Accounting is not enabled yet. Complete your default account setup when you are ready to start using accounting.'}
                  </p>
                </div>
              ) : (
                <>
              {openingStatus.missing_accounts.length > 0 && (
                <div className="rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-900">
                  Set up these accounts in Default Accounts first: {openingStatus.missing_accounts.join(', ')}.
                </div>
              )}
              {!openingStatus.has_balances && (
                <div className="rounded-xl border border-gray-200 bg-gray-50 px-4 py-3 text-sm text-gray-700">
                  There are no existing customer debts, supplier debts, or stock to post.
                </div>
              )}

              <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                <div className="rounded-xl border border-slate-200 bg-slate-50 p-4">
                  <p className="text-xs font-bold uppercase tracking-wider text-slate-500">Accounts Receivable (Customer Debt)</p>
                  <p className="mt-1 text-2xl font-black text-slate-900">₦{Number(openingStatus.accounts_receivable).toLocaleString()}</p>
                  <p className="mt-1 text-xs text-slate-500">
                    Total customer debt ₦{Number(openingStatus.customer_debt_total).toLocaleString()} minus already posted AR ₦{Number(openingStatus.posted_customer_receivable).toLocaleString()}.
                  </p>
                </div>
                <div className="rounded-xl border border-slate-200 bg-slate-50 p-4">
                  <p className="text-xs font-bold uppercase tracking-wider text-slate-500">Inventory (Stock on Hand)</p>
                  <p className="mt-1 text-2xl font-black text-slate-900">₦{Number(openingStatus.inventory).toLocaleString()}</p>
                  <p className="mt-1 text-xs text-slate-500">
                    Stock value minus already posted Inventory ₦{Number(openingStatus.gl_inventory ?? 0).toLocaleString()}.
                  </p>
                </div>
                <div className="rounded-xl border border-slate-200 bg-slate-50 p-4">
                  <p className="text-xs font-bold uppercase tracking-wider text-slate-500">Accounts Payable (Supplier Debt)</p>
                  <p className="mt-1 text-2xl font-black text-slate-900">₦{Number(openingStatus.accounts_payable).toLocaleString()}</p>
                  <p className="mt-1 text-xs text-slate-500">
                    Total supplier debt ₦{Number(openingStatus.supplier_debt_total).toLocaleString()} minus already posted AP ₦{Number(openingStatus.gl_accounts_payable ?? 0).toLocaleString()}.
                  </p>
                </div>
                <div className="rounded-xl border border-slate-200 bg-slate-50 p-4">
                  <p className="text-xs font-bold uppercase tracking-wider text-slate-500">Opening Balance Equity</p>
                  <p className="mt-1 text-2xl font-black text-slate-900">₦{Number(openingStatus.equity).toLocaleString()}</p>
                  <p className="mt-1 text-xs text-slate-500">Balancing amount posted to Retained Earnings.</p>
                </div>
              </div>

              <div className="rounded-xl border border-gray-200 bg-white p-4 space-y-5">
                <div>
                  <h4 className="text-sm font-bold text-gray-800">What goes into this opening balance</h4>
                  <p className="text-xs text-gray-500 mt-1">
                    These are the exact operational balances that will be posted to the General Ledger.
                  </p>
                </div>

                {/* Customer receivables detail */}
                <div>
                  <h5 className="text-xs font-bold uppercase tracking-wider text-gray-600 mb-2">
                    Customer Debts (Accounts Receivable)
                  </h5>
                  {(openingStatus.customer_breakdown || []).length === 0 ? (
                    <p className="text-xs text-gray-500">No outstanding customer debts.</p>
                  ) : (
                    <div className="overflow-x-auto border border-gray-200 rounded-lg">
                      <table className="w-full text-xs">
                        <thead className="bg-gray-50 text-gray-600">
                          <tr>
                            <th className="text-left px-3 py-2 font-bold">Customer</th>
                            <th className="text-left px-3 py-2 font-bold">Phone</th>
                            <th className="text-right px-3 py-2 font-bold">Ledger Debt</th>
                            <th className="text-right px-3 py-2 font-bold">Already in GL</th>
                            <th className="text-right px-3 py-2 font-bold">Opening Amount</th>
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-gray-100">
                          {(openingStatus.customer_breakdown || []).map((c) => (
                            <tr key={c.customer_id}>
                              <td className="px-3 py-2 font-medium text-gray-800">{c.customer_name}</td>
                              <td className="px-3 py-2 text-gray-500">{c.phone || '—'}</td>
                              <td className="px-3 py-2 text-right text-gray-700">₦{Number(c.ledger_debt).toLocaleString()}</td>
                              <td className="px-3 py-2 text-right text-gray-500">₦{Number(c.posted_receivable).toLocaleString()}</td>
                              <td className="px-3 py-2 text-right font-bold text-gray-900">₦{Number(c.opening_amount).toLocaleString()}</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  )}
                </div>

                {/* Inventory detail */}
                <div>
                  <h5 className="text-xs font-bold uppercase tracking-wider text-gray-600 mb-2">
                    Inventory (Stock on Hand)
                  </h5>
                  {(openingStatus.inventory_breakdown || []).length === 0 ? (
                    <p className="text-xs text-gray-500">No stock on hand.</p>
                  ) : (
                    <div className="overflow-x-auto border border-gray-200 rounded-lg">
                      <table className="w-full text-xs">
                        <thead className="bg-gray-50 text-gray-600">
                          <tr>
                            <th className="text-left px-3 py-2 font-bold">Product</th>
                            <th className="text-left px-3 py-2 font-bold">SKU</th>
                            <th className="text-right px-3 py-2 font-bold">Quantity</th>
                            <th className="text-right px-3 py-2 font-bold">Stock Value</th>
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-gray-100">
                          {(openingStatus.inventory_breakdown || []).map((item) => (
                            <tr key={item.product_id}>
                              <td className="px-3 py-2 font-medium text-gray-800">{item.product_name}</td>
                              <td className="px-3 py-2 text-gray-500">{item.sku || '—'}</td>
                              <td className="px-3 py-2 text-right text-gray-700">{Number(item.quantity).toLocaleString()}</td>
                              <td className="px-3 py-2 text-right font-bold text-gray-900">₦{Number(item.value).toLocaleString()}</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  )}
                </div>

                {/* Supplier detail */}
                <div>
                  <h5 className="text-xs font-bold uppercase tracking-wider text-gray-600 mb-2">
                    Supplier Debts (Accounts Payable)
                  </h5>
                  {(openingStatus.supplier_breakdown || []).length === 0 ? (
                    <p className="text-xs text-gray-500">No outstanding supplier debts.</p>
                  ) : (
                    <div className="overflow-x-auto border border-gray-200 rounded-lg">
                      <table className="w-full text-xs">
                        <thead className="bg-gray-50 text-gray-600">
                          <tr>
                            <th className="text-left px-3 py-2 font-bold">Supplier</th>
                            <th className="text-left px-3 py-2 font-bold">Phone</th>
                            <th className="text-right px-3 py-2 font-bold">Outstanding Debt</th>
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-gray-100">
                          {(openingStatus.supplier_breakdown || []).map((s) => (
                            <tr key={s.supplier_id}>
                              <td className="px-3 py-2 font-medium text-gray-800">{s.supplier_name}</td>
                              <td className="px-3 py-2 text-gray-500">{s.phone || '—'}</td>
                              <td className="px-3 py-2 text-right font-bold text-gray-900">₦{Number(s.current_debt).toLocaleString()}</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  )}
                </div>
              </div>

              <div className="flex flex-wrap items-end gap-3">
                <div>
                  <label className="block text-sm font-bold text-gray-700 mb-1">Posting Date</label>
                  <input
                    type="date"
                    value={openingDate}
                    onChange={(e) => setOpeningDate(e.target.value)}
                    className="border border-gray-300 p-2.5 rounded-lg focus:ring-2 focus:ring-blue-500 outline-none text-sm"
                  />
                  <p className="mt-1 text-xs text-gray-500">Must fall within an open accounting period.</p>
                </div>
                <button
                  type="button"
                  onClick={handlePostOpeningBalances}
                  disabled={isPostingOpening || !openingStatus.can_post}
                  className="px-6 py-2.5 bg-blue-600 text-white rounded-lg font-bold hover:bg-blue-700 disabled:opacity-50 transition-colors shadow-sm"
                >
                  {isPostingOpening ? 'Posting...' : 'Post Opening Balances'}
                </button>
              </div>
                </>
              )}
            </>
          )}
        </div>
      )}

    </div>
  );
};

export default AccountingSettings;