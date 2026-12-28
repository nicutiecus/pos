import React, { useState, useEffect, useCallback } from 'react';
import api from '../../api/axiosInstance';
import BadDebtRecoveryModal, {
  type BadDebtWriteOffRecord,
} from '../../components/customer/BadDebtRecoveryModal';

interface BadDebtMetrics {
  total_written_off: number;
  total_recovered: number;
  net_bad_debt_loss: number;
}

interface Branch {
  id: string;
  name: string;
}

const BadDebtManagement: React.FC = () => {
  const userRole = localStorage.getItem('userRole');
  const localBranchId = localStorage.getItem('branchId');
  const isAdmin =
    userRole === 'Tenant_Admin' || userRole === 'ADMIN' || userRole === 'Super_Admin';

  const [records, setRecords] = useState<BadDebtWriteOffRecord[]>([]);
  const [metrics, setMetrics] = useState<BadDebtMetrics>({
    total_written_off: 0,
    total_recovered: 0,
    net_bad_debt_loss: 0,
  });
  const [branches, setBranches] = useState<Branch[]>([]);
  const [isLoading, setIsLoading] = useState(true);

  // Filters & Pagination
  const [statusFilter, setStatusFilter] = useState('');
  const [startDate, setStartDate] = useState('');
  const [endDate, setEndDate] = useState('');
  const [currentPage, setCurrentPage] = useState(1);
  const [hasNext, setHasNext] = useState(false);
  const [hasPrev, setHasPrev] = useState(false);

  // Recovery Modal
  const [recoveryTarget, setRecoveryTarget] = useState<BadDebtWriteOffRecord | null>(null);
  const [reversingId, setReversingId] = useState<number | null>(null);

  useEffect(() => {
    if (isAdmin) {
      api
        .get('/branches/')
        .then((res) => setBranches(res.data.results || res.data))
        .catch((err) => console.error('Failed to load branches', err));
    }
  }, [isAdmin]);

  const fetchBadDebts = useCallback(async () => {
    setIsLoading(true);
    try {
      const res = await api.get('/sales/bad-debts/', {
        params: {
          page: currentPage,
          status: statusFilter || undefined,
          start_date: startDate || undefined,
          end_date: endDate || undefined,
        },
      });

      const data = res.data;
      setRecords(data.results || []);
      setHasNext(!!data.next);
      setHasPrev(!!data.previous);
      if (data.metrics) {
        setMetrics({
          total_written_off: Number(data.metrics.total_written_off || 0),
          total_recovered: Number(data.metrics.total_recovered || 0),
          net_bad_debt_loss: Number(data.metrics.net_bad_debt_loss || 0),
        });
      }
    } catch (err) {
      console.error('Failed to load bad debt write-offs', err);
    } finally {
      setIsLoading(false);
    }
  }, [currentPage, statusFilter, startDate, endDate]);

  useEffect(() => {
    fetchBadDebts();
  }, [fetchBadDebts]);

  

  const handleReverseWriteOff = async (record: BadDebtWriteOffRecord) => {
    const reason = window.prompt(
      `Reverse write-off ${record.reference_code} (₦${Number(record.amount).toLocaleString()}) for ${record.customer_name}?\n\nThis will restore the customer's debt and reverse the GL journal entry. Enter reason (required):`
    );

    if (reason === null) return;
    if (!reason.trim()) {
      alert('A reason is required to reverse a write-off.');
      return;
    }

    setReversingId(record.id);
    try {
      const res = await api.post(`/sales/bad-debts/${record.id}/reverse/`, {
        reason: reason.trim(),
      });
      alert(`✅ ${res.data.message}`);
      fetchBadDebts();
    } catch (err: any) {
      alert(
        `Reversal failed: ${err.response?.data?.error || err.response?.data?.detail || err.message}`
      );
    } finally {
      setReversingId(null);
    }
  };

  const getStatusBadge = (status: BadDebtWriteOffRecord['status']) => {
    switch (status) {
      case 'Active':
        return (
          <span className="px-2.5 py-0.5 text-[10px] font-bold uppercase rounded-full bg-red-100 text-red-800 border border-red-200">
            Written Off
          </span>
        );
      case 'Partially Recovered':
        return (
          <span className="px-2.5 py-0.5 text-[10px] font-bold uppercase rounded-full bg-orange-100 text-orange-800 border border-orange-200">
            Partial Recovery
          </span>
        );
      case 'Fully Recovered':
        return (
          <span className="px-2.5 py-0.5 text-[10px] font-bold uppercase rounded-full bg-green-100 text-green-800 border border-green-200">
            Recovered
          </span>
        );
      case 'Reversed':
        return (
          <span className="px-2.5 py-0.5 text-[10px] font-bold uppercase rounded-full bg-gray-100 text-gray-600 border border-gray-200">
            Reversed
          </span>
        );
    }
  };

  return (
    <div className="max-w-7xl mx-auto space-y-6">
      {/* Header & Filters */}
      <div className="bg-white p-6 rounded-xl shadow-sm border border-gray-200 flex flex-col lg:flex-row justify-between items-start lg:items-center gap-4">
        <div>
          <h2 className="text-2xl font-black text-gray-800 tracking-tight">Bad Debt Write-Offs</h2>
          <p className="text-sm text-gray-500">
            Audit uncollectible receivables, record recoveries, and manage write-off reversals.
          </p>
        </div>

        <div className="flex flex-wrap gap-3 items-center">
          <input
            type="date"
            value={startDate}
            onChange={(e) => {setStartDate(e.target.value);
                setCurrentPage(1)
            }}
            className="border border-gray-300 rounded-lg p-2 text-sm outline-none focus:border-blue-500"
            title="Start Date"
          />
          <input
            type="date"
            value={endDate}
            onChange={(e) => {setStartDate(e.target.value);
                setCurrentPage(1)
            }}
            className="border border-gray-300 rounded-lg p-2 text-sm outline-none focus:border-blue-500"
            title="End Date"
          />
          <select
            value={statusFilter}
            onChange={(e) => {setStatusFilter(e.target.value);
                setCurrentPage(1)}}
            className="border border-gray-300 rounded-lg p-2 text-sm outline-none focus:border-blue-500 bg-white"
          >
            <option value="">All Statuses</option>
            <option value="Active">Written Off (Active)</option>
            <option value="Partially Recovered">Partially Recovered</option>
            <option value="Fully Recovered">Fully Recovered</option>
            <option value="Reversed">Reversed</option>
          </select>
        </div>
      </div>

      {/* KPI Metrics */}
      <div className="grid grid-cols-1 md:grid-cols-3 gap-6">
        <div className="bg-white p-6 rounded-xl shadow-sm border border-gray-200 border-l-4 border-l-red-500">
          <p className="text-xs font-bold text-gray-500 uppercase tracking-wider mb-1">
            Total Written Off
          </p>
          <p className="text-3xl font-black text-gray-900">
            ₦{metrics.total_written_off.toLocaleString(undefined, { minimumFractionDigits: 2 })}
          </p>
        </div>
        <div className="bg-white p-6 rounded-xl shadow-sm border border-gray-200 border-l-4 border-l-green-500">
          <p className="text-xs font-bold text-gray-500 uppercase tracking-wider mb-1">
            Total Recovered
          </p>
          <p className="text-3xl font-black text-green-700">
            ₦{metrics.total_recovered.toLocaleString(undefined, { minimumFractionDigits: 2 })}
          </p>
        </div>
        <div className="bg-white p-6 rounded-xl shadow-sm border border-gray-200 border-l-4 border-l-orange-500">
          <p className="text-xs font-bold text-gray-500 uppercase tracking-wider mb-1">
            Net Bad Debt Loss
          </p>
          <p className="text-3xl font-black text-red-600">
            ₦{metrics.net_bad_debt_loss.toLocaleString(undefined, { minimumFractionDigits: 2 })}
          </p>
        </div>
      </div>

      {/* Table */}
      <div className="bg-white rounded-xl shadow-sm border border-gray-200 overflow-hidden">
        {isLoading ? (
          <div className="p-12 text-center text-gray-500">Loading bad debt records...</div>
        ) : (
          <div className="overflow-x-auto">
            <table className="min-w-full divide-y divide-gray-200">
              <thead className="bg-gray-50">
                <tr>
                  <th className="px-6 py-3 text-left text-xs font-bold text-gray-500 uppercase">
                    Reference & Date
                  </th>
                  <th className="px-6 py-3 text-left text-xs font-bold text-gray-500 uppercase">
                    Customer & Reason
                  </th>
                  <th className="px-6 py-3 text-right text-xs font-bold text-gray-500 uppercase">
                    Written Off
                  </th>
                  <th className="px-6 py-3 text-right text-xs font-bold text-gray-500 uppercase">
                    Recovered
                  </th>
                  <th className="px-6 py-3 text-center text-xs font-bold text-gray-500 uppercase">
                    Status
                  </th>
                  <th className="px-6 py-3 text-center text-xs font-bold text-gray-500 uppercase">
                    Actions
                  </th>
                </tr>
              </thead>
              <tbody className="divide-y divide-gray-100 bg-white">
                {records.length === 0 ? (
                  <tr>
                    <td colSpan={6} className="px-6 py-12 text-center text-gray-400">
                      No bad debt write-offs recorded.
                    </td>
                  </tr>
                ) : (
                  records.map((rec) => {
                    const canRecover =
                      rec.status === 'Active' || rec.status === 'Partially Recovered';
                    const canReverse =
                      isAdmin &&
                      rec.status === 'Active' &&
                      Number(rec.recovered_amount) === 0;

                    return (
                      <tr key={rec.id} className="hover:bg-gray-50 transition-colors">
                        <td className="px-6 py-4 whitespace-nowrap">
                          <div className="text-sm font-mono font-bold text-gray-900">
                            {rec.reference_code}
                          </div>
                          <div className="text-xs text-gray-500">{rec.write_off_date}</div>
                          <div className="text-[11px] text-gray-400">
                            By: {rec.approved_by_name}
                          </div>
                        </td>
                        <td className="px-6 py-4">
                          <div className="text-sm font-bold text-gray-900">
                            {rec.customer_name}
                          </div>
                          <div
                            className="text-xs text-gray-500 max-w-xs truncate"
                            title={rec.reason}
                          >
                            {rec.reason}
                          </div>
                          {rec.reversal_reason && (
                            <div className="text-[11px] text-gray-400 italic mt-0.5">
                              Reversed: {rec.reversal_reason}
                            </div>
                          )}
                        </td>
                        <td className="px-6 py-4 whitespace-nowrap text-right text-sm font-bold text-red-600">
                          ₦{Number(rec.amount).toLocaleString()}
                        </td>
                        <td className="px-6 py-4 whitespace-nowrap text-right text-sm font-bold text-green-600">
                          ₦{Number(rec.recovered_amount).toLocaleString()}
                        </td>
                        <td className="px-6 py-4 whitespace-nowrap text-center">
                          {getStatusBadge(rec.status)}
                        </td>
                        <td className="px-6 py-4 whitespace-nowrap text-center space-x-2">
                          {canRecover && (
                            <button
                              onClick={() => setRecoveryTarget(rec)}
                              className="text-xs font-bold text-white bg-green-600 hover:bg-green-700 px-3 py-1.5 rounded transition-colors shadow-sm"
                            >
                              Recover
                            </button>
                          )}
                          {canReverse && (
                            <button
                              onClick={() => handleReverseWriteOff(rec)}
                              disabled={reversingId === rec.id}
                              className="text-xs font-bold text-red-600 bg-red-50 hover:bg-red-100 border border-red-200 px-3 py-1.5 rounded transition-colors disabled:opacity-50"
                            >
                              {reversingId === rec.id ? 'Reversing...' : 'Reverse'}
                            </button>
                          )}
                          {!canRecover && !canReverse && (
                            <span className="text-xs text-gray-400">—</span>
                          )}
                        </td>
                      </tr>
                    );
                  })
                )}
              </tbody>
            </table>
          </div>
        )}

        {/* Pagination */}
        <div className="bg-gray-50 px-6 py-3 border-t border-gray-200 flex items-center justify-between">
          <span className="text-sm text-gray-500">
            Page <span className="font-bold text-gray-800">{currentPage}</span>
          </span>
          <div className="flex space-x-2">
            <button
              onClick={() => setCurrentPage((p) => Math.max(1, p - 1))}
              disabled={!hasPrev || isLoading}
              className="px-3 py-1 border border-gray-300 rounded text-sm font-medium text-gray-700 bg-white hover:bg-gray-50 disabled:opacity-50"
            >
              Previous
            </button>
            <button
              onClick={() => setCurrentPage((p) => p + 1)}
              disabled={!hasNext || isLoading}
              className="px-3 py-1 border border-gray-300 rounded text-sm font-medium text-gray-700 bg-white hover:bg-gray-50 disabled:opacity-50"
            >
              Next
            </button>
          </div>
        </div>
      </div>

      {/* Recovery Modal */}
      <BadDebtRecoveryModal
        isOpen={!!recoveryTarget}
        onClose={() => setRecoveryTarget(null)}
        onSuccess={fetchBadDebts}
        writeOff={recoveryTarget}
        isAdmin={isAdmin}
        branches={branches}
        defaultBranchId={localBranchId}
      />
    </div>
  );
};

export default BadDebtManagement;