import React, { useEffect, useMemo, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import api from '../../api/axiosInstance';
import { getApiErrorMessage } from '../../utils/apiError';

interface WriteOff {
  id: number;
  reference_number: string;
  customer: string;
  customer_name: string;
  branch: string | null;
  branch_name: string | null;
  amount: string | number;
  reversed_amount: string | number;
  recovered_amount: string | number;
  remaining_amount: string | number;
  status: string;
  reason: string;
  debt_before: string | number;
  debt_after: string | number;
  created_by_name: string | null;
  approved_by_name: string | null;
  journal_entry_reference: string | null;
  created_at: string;
  formatted_date: string;
}

interface Branch {
  id: string | number;
  name: string;
}

const statusStyles: Record<string, string> = {
  Active: 'bg-amber-100 text-amber-800 border-amber-200',
  'Partially Reversed': 'bg-blue-100 text-blue-800 border-blue-200',
  Reversed: 'bg-gray-100 text-gray-700 border-gray-200',
  'Partially Recovered': 'bg-green-100 text-green-800 border-green-200',
  Recovered: 'bg-emerald-100 text-emerald-800 border-emerald-200',
  Mixed: 'bg-purple-100 text-purple-800 border-purple-200',
};

const BadDebtWriteOffs: React.FC = () => {
  const navigate = useNavigate();
  const userRole = localStorage.getItem('userRole');
  const localBranchId = localStorage.getItem('branchId');
  const isAdmin = ['Tenant_Admin', 'ADMIN', 'Super_Admin'].includes(userRole || '');
  const routePrefix = isAdmin ? '/admin' : '/manager';

  const [writeOffs, setWriteOffs] = useState<WriteOff[]>([]);
  const [isLoading, setIsLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [branches, setBranches] = useState<Branch[]>([]);
  const [searchTerm, setSearchTerm] = useState('');
  const [statusFilter, setStatusFilter] = useState('');
  const [branchFilter, setBranchFilter] = useState(isAdmin ? '' : (localBranchId || ''));
  const [startDate, setStartDate] = useState('');
  const [endDate, setEndDate] = useState('');

  useEffect(() => {
    if (isAdmin) {
      const fetchBranches = async () => {
        try {
          const res = await api.get('/branches/');
          setBranches(res.data);
        } catch (err) {
          console.error('Failed to fetch branches:', err);
        }
      };
      fetchBranches();
    }
  }, [isAdmin]);

  useEffect(() => {
    const timer = setTimeout(() => {
      fetchWriteOffs();
    }, 350);
    return () => clearTimeout(timer);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [searchTerm, statusFilter, branchFilter, startDate, endDate]);

  const fetchWriteOffs = async () => {
    setIsLoading(true);
    setError(null);
    try {
      const params: Record<string, string | undefined> = {
        search: searchTerm || undefined,
        status: statusFilter || undefined,
        branch_id: branchFilter || undefined,
        start_date: startDate || undefined,
        end_date: endDate || undefined,
      };
      const res = await api.get('/sales/write-offs/', { params });
      setWriteOffs(Array.isArray(res.data) ? res.data : (res.data.results || []));
    } catch (err: any) {
      console.error('Failed to fetch write-offs:', err);
      setError(
        getApiErrorMessage(err, 'We could not load bad debt write-offs. Please try again.')
      );
      setWriteOffs([]);
    } finally {
      setIsLoading(false);
    }
  };

  const summary = useMemo(() => {
    return writeOffs.reduce(
      (acc, item) => {
        acc.total += Number(item.amount || 0);
        acc.reversed += Number(item.reversed_amount || 0);
        acc.recovered += Number(item.recovered_amount || 0);
        acc.remaining += Number(item.remaining_amount || 0);
        return acc;
      },
      { total: 0, reversed: 0, recovered: 0, remaining: 0 }
    );
  }, [writeOffs]);

  return (
    <div className="max-w-7xl mx-auto space-y-6 p-4">
      {/* Header */}
      <div className="bg-white p-6 rounded-xl shadow-sm border border-gray-200 flex flex-col md:flex-row justify-between items-start md:items-center gap-4">
        <div>
          <h2 className="text-2xl font-black text-gray-800 tracking-tight">Bad Debt Write-Offs</h2>
          <p className="text-sm text-gray-500">Direct write-off register with reversals and recoveries.</p>
        </div>
        <Link
          to={`${routePrefix}/customers`}
          className="bg-gray-100 hover:bg-gray-200 text-gray-700 px-4 py-2 rounded-lg font-bold text-sm transition-colors whitespace-nowrap"
        >
          ← Back to Customers
        </Link>
      </div>

      {/* Summary cards */}
      <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 gap-4">
        <div className="bg-white p-5 rounded-xl shadow-sm border border-gray-200 border-l-4 border-l-amber-500">
          <p className="text-xs font-bold text-gray-500 uppercase tracking-wider mb-1">Total Written Off</p>
          <p className="text-2xl font-black text-gray-900">₦{summary.total.toLocaleString()}</p>
        </div>
        <div className="bg-white p-5 rounded-xl shadow-sm border border-gray-200 border-l-4 border-l-blue-500">
          <p className="text-xs font-bold text-gray-500 uppercase tracking-wider mb-1">Total Reversed</p>
          <p className="text-2xl font-black text-gray-900">₦{summary.reversed.toLocaleString()}</p>
        </div>
        <div className="bg-white p-5 rounded-xl shadow-sm border border-gray-200 border-l-4 border-l-green-500">
          <p className="text-xs font-bold text-gray-500 uppercase tracking-wider mb-1">Total Recovered</p>
          <p className="text-2xl font-black text-gray-900">₦{summary.recovered.toLocaleString()}</p>
        </div>
        <div className="bg-white p-5 rounded-xl shadow-sm border border-gray-200 border-l-4 border-l-red-500">
          <p className="text-xs font-bold text-gray-500 uppercase tracking-wider mb-1">Remaining Written Off</p>
          <p className="text-2xl font-black text-gray-900">₦{summary.remaining.toLocaleString()}</p>
        </div>
      </div>

      {/* Filters */}
      <div className="bg-white p-4 rounded-xl shadow-sm border border-gray-200 grid grid-cols-1 md:grid-cols-2 xl:grid-cols-5 gap-3">
        <div className="relative xl:col-span-2">
          <span className="absolute left-3 top-2.5 text-gray-400">🔍</span>
          <input
            type="text"
            placeholder="Search reference, customer, phone or reason..."
            value={searchTerm}
            onChange={(e) => setSearchTerm(e.target.value)}
            className="w-full pl-10 pr-4 py-2 border rounded-lg focus:ring-2 focus:ring-blue-500 outline-none text-sm"
          />
        </div>
        <select
          value={statusFilter}
          onChange={(e) => setStatusFilter(e.target.value)}
          className="p-2 border rounded-lg text-sm bg-white focus:ring-2 focus:ring-blue-500 outline-none"
        >
          <option value="">All Statuses</option>
          <option value="Active">Active</option>
          <option value="Partially Reversed">Partially Reversed</option>
          <option value="Reversed">Reversed</option>
          <option value="Partially Recovered">Partially Recovered</option>
          <option value="Recovered">Recovered</option>
          <option value="Mixed">Mixed</option>
        </select>
        {isAdmin && (
          <select
            value={branchFilter}
            onChange={(e) => setBranchFilter(e.target.value)}
            className="p-2 border rounded-lg text-sm bg-white focus:ring-2 focus:ring-blue-500 outline-none"
          >
            <option value="">All Branches</option>
            {branches.map((branch) => (
              <option key={branch.id} value={branch.id}>{branch.name}</option>
            ))}
          </select>
        )}
        <div className="flex items-center gap-2">
          <input
            type="date"
            value={startDate}
            onChange={(e) => setStartDate(e.target.value)}
            className="w-full p-2 border rounded-lg text-sm"
            title="Start date"
          />
          <span className="text-gray-400 text-xs">to</span>
          <input
            type="date"
            value={endDate}
            onChange={(e) => setEndDate(e.target.value)}
            className="w-full p-2 border rounded-lg text-sm"
            title="End date"
          />
        </div>
      </div>

      {error && (
        <div className="bg-red-50 border-l-4 border-red-500 text-red-700 p-4 rounded shadow-sm">
          <p className="font-bold">Error</p>
          <p className="text-sm">{error}</p>
        </div>
      )}

      {/* Table */}
      <div className="bg-white rounded-xl shadow-sm border border-gray-200 overflow-hidden">
        {isLoading ? (
          <div className="p-12 text-center text-gray-500">Loading bad debt write-offs...</div>
        ) : (
          <div className="overflow-x-auto">
            <table className="min-w-full divide-y divide-gray-200">
              <thead className="bg-gray-50">
                <tr>
                  <th className="px-4 py-3 text-left text-xs font-bold text-gray-500 uppercase">Reference & Date</th>
                  <th className="px-4 py-3 text-left text-xs font-bold text-gray-500 uppercase">Customer</th>
                  <th className="px-4 py-3 text-left text-xs font-bold text-gray-500 uppercase">Branch</th>
                  <th className="px-4 py-3 text-right text-xs font-bold text-gray-500 uppercase">Written Off</th>
                  <th className="px-4 py-3 text-right text-xs font-bold text-gray-500 uppercase">Reversed</th>
                  <th className="px-4 py-3 text-right text-xs font-bold text-gray-500 uppercase">Recovered</th>
                  <th className="px-4 py-3 text-right text-xs font-bold text-gray-500 uppercase">Remaining</th>
                  <th className="px-4 py-3 text-center text-xs font-bold text-gray-500 uppercase">Status</th>
                  <th className="px-4 py-3 text-center text-xs font-bold text-gray-500 uppercase">Action</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-gray-100">
                {writeOffs.length === 0 ? (
                  <tr>
                    <td colSpan={9} className="px-6 py-12 text-center text-gray-400 font-medium">
                      No bad debt write-offs found for the selected filters.
                    </td>
                  </tr>
                ) : (
                  writeOffs.map((item) => (
                    <tr key={item.id} className="hover:bg-amber-50/40 transition-colors">
                      <td className="px-4 py-4 whitespace-nowrap">
                        <div className="text-sm font-bold text-gray-900 font-mono">{item.reference_number}</div>
                        <div className="text-xs text-gray-500">{item.formatted_date || new Date(item.created_at).toLocaleString()}</div>
                      </td>
                      <td className="px-4 py-4 whitespace-nowrap">
                        <div className="text-sm font-bold text-gray-900">{item.customer_name}</div>
                        <div className="text-xs text-gray-500">By: {item.created_by_name || 'System'}</div>
                      </td>
                      <td className="px-4 py-4 whitespace-nowrap text-sm text-gray-600">{item.branch_name || '-'}</td>
                      <td className="px-4 py-4 whitespace-nowrap text-right text-sm font-bold text-gray-900">₦{Number(item.amount).toLocaleString()}</td>
                      <td className="px-4 py-4 whitespace-nowrap text-right text-sm font-medium text-blue-700">₦{Number(item.reversed_amount).toLocaleString()}</td>
                      <td className="px-4 py-4 whitespace-nowrap text-right text-sm font-medium text-green-700">₦{Number(item.recovered_amount).toLocaleString()}</td>
                      <td className="px-4 py-4 whitespace-nowrap text-right text-sm font-bold text-amber-700">₦{Number(item.remaining_amount).toLocaleString()}</td>
                      <td className="px-4 py-4 whitespace-nowrap text-center">
                        <span className={`px-2 py-1 text-[10px] font-bold uppercase rounded-full border ${statusStyles[item.status] || 'bg-gray-100 text-gray-700 border-gray-200'}`}>
                          {item.status}
                        </span>
                      </td>
                      <td className="px-4 py-4 whitespace-nowrap text-center">
                        <button
                          onClick={() => navigate(`${routePrefix}/accounting/write-offs/${item.id}`)}
                          className="text-blue-600 hover:text-blue-800 font-bold text-sm bg-blue-50 px-3 py-1 rounded transition-colors border border-blue-100"
                        >
                          View
                        </button>
                      </td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
};

export default BadDebtWriteOffs;
