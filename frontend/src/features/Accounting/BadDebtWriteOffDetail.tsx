import React, { useEffect, useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';
import { toast } from 'sonner';
import api from '../../api/axiosInstance';
import { getApiErrorMessage } from '../../utils/apiError';

interface Reversal {
  id: number;
  amount: string | number;
  reason: string;
  branch: string | null;
  branch_name: string | null;
  journal_entry: number | null;
  journal_entry_reference: string | null;
  created_by: string | null;
  created_by_name: string | null;
  created_at: string;
}

interface Recovery {
  id: number;
  amount: string | number;
  method: string;
  reference_number: string;
  notes: string | null;
  branch: string | null;
  branch_name: string | null;
  payment: number | null;
  journal_entry: number | null;
  journal_entry_reference: string | null;
  received_by: string | null;
  received_by_name: string | null;
  created_at: string;
}

interface WriteOffDetail {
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
  created_by: string | null;
  created_by_name: string | null;
  approved_by: string | null;
  approved_by_name: string | null;
  journal_entry: number | null;
  journal_entry_reference: string | null;
  created_at: string;
  formatted_date: string;
  reversals: Reversal[];
  recoveries: Recovery[];
}

const statusStyles: Record<string, string> = {
  Active: 'bg-amber-100 text-amber-800 border-amber-200',
  'Partially Reversed': 'bg-blue-100 text-blue-800 border-blue-200',
  Reversed: 'bg-gray-100 text-gray-700 border-gray-200',
  'Partially Recovered': 'bg-green-100 text-green-800 border-green-200',
  Recovered: 'bg-emerald-100 text-emerald-800 border-emerald-200',
  Mixed: 'bg-purple-100 text-purple-800 border-purple-200',
};

const BadDebtWriteOffDetail: React.FC = () => {
  const { id } = useParams<{ id: string }>();
  const navigate = useNavigate();
  const userRole = localStorage.getItem('userRole');
  const localBranchId = localStorage.getItem('branchId');
  const isAdmin = ['Tenant_Admin', 'ADMIN', 'Super_Admin'].includes(userRole || '');
  const routePrefix = isAdmin ? '/admin' : '/manager';
  const today = new Date().toISOString().split('T')[0];

  const [writeOff, setWriteOff] = useState<WriteOffDetail | null>(null);
  const [isLoading, setIsLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [actionMode, setActionMode] = useState<'reverse' | 'recover' | null>(null);
  const [isSubmitting, setIsSubmitting] = useState(false);

  const [reverseForm, setReverseForm] = useState({
    amount: '',
    reason: '',
    posting_date: today,
  });
  const [recoveryForm, setRecoveryForm] = useState({
    amount: '',
    method: 'Cash',
    notes: '',
    posting_date: today,
  });

  useEffect(() => {
    if (id) fetchDetail();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [id]);

  const fetchDetail = async () => {
    if (!id) return;
    setIsLoading(true);
    setError(null);
    try {
      const res = await api.get(`/sales/write-offs/${id}/`);
      setWriteOff(res.data);
      const remaining = Number(res.data.remaining_amount || 0);
      setReverseForm((prev) => ({ ...prev, amount: remaining > 0 ? remaining.toString() : '' }));
      setRecoveryForm((prev) => ({ ...prev, amount: remaining > 0 ? remaining.toString() : '' }));
    } catch (err: any) {
      setError(
        getApiErrorMessage(err, 'We could not load this write-off. Please try again.')
      );
    } finally {
      setIsLoading(false);
    }
  };

  const resolveBranchId = () => {
    return writeOff?.branch || localBranchId || undefined;
  };

  const handleReverse = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!id) return;
    if (!reverseForm.reason.trim()) {
      toast.error('Please enter a reason for reversing this write-off.');
      return;
    }

    setIsSubmitting(true);
    try {
      const payload: Record<string, unknown> = {
        amount: Number(reverseForm.amount),
        reason: reverseForm.reason.trim(),
      };
      const branchId = resolveBranchId();
      if (branchId) payload.branch_id = branchId;
      if (reverseForm.posting_date) payload.posting_date = reverseForm.posting_date;

      const res = await api.post(`/sales/write-offs/${id}/reverse/`, payload);
      if (res.data.warning) {
        toast.warning(res.data.message || 'Write-off reversed.', {
          description: res.data.warning,
          duration: 10000,
        });
      } else {
        toast.success(res.data.message || 'Write-off reversed successfully.');
      }
      setActionMode(null);
      setReverseForm({ amount: '', reason: '', posting_date: today });
      await fetchDetail();
    } catch (err: any) {
      toast.error(
        getApiErrorMessage(err, 'We could not reverse this write-off. Please try again.')
      );
    } finally {
      setIsSubmitting(false);
    }
  };

  const handleRecover = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!id) return;

    setIsSubmitting(true);
    try {
      const payload: Record<string, unknown> = {
        amount: Number(recoveryForm.amount),
        method: recoveryForm.method,
        notes: recoveryForm.notes.trim(),
      };
      const branchId = resolveBranchId();
      if (branchId) payload.branch_id = branchId;
      if (recoveryForm.posting_date) payload.posting_date = recoveryForm.posting_date;

      const res = await api.post(`/sales/write-offs/${id}/recover/`, payload);
      const ref = res.data?.recovery?.reference_number;
      const descriptionParts = [
        res.data.warning,
        ref ? `Reference: ${ref}` : null,
      ].filter(Boolean);
      if (res.data.warning) {
        toast.warning(res.data.message || 'Recovery recorded.', {
          description: descriptionParts.join('\n\n'),
          duration: 10000,
        });
      } else {
        toast.success(res.data.message || 'Recovery recorded successfully.', {
          description: descriptionParts.join('\n\n') || undefined,
        });
      }
      setActionMode(null);
      setRecoveryForm({ amount: '', method: 'Cash', notes: '', posting_date: today });
      await fetchDetail();
    } catch (err: any) {
      toast.error(
        getApiErrorMessage(err, 'We could not record this recovery. Please try again.')
      );
    } finally {
      setIsSubmitting(false);
    }
  };

  if (isLoading) {
    return <div className="p-12 text-center text-gray-500 font-medium">Loading write-off details...</div>;
  }

  if (error || !writeOff) {
    return (
      <div className="max-w-4xl mx-auto p-6 space-y-4">
        <div className="bg-red-50 border border-red-200 text-red-700 p-4 rounded-lg">
          {error || 'Write-off not found.'}
        </div>
        <button
          onClick={() => navigate(`${routePrefix}/accounting/write-offs`)}
          className="bg-gray-800 text-white px-4 py-2 rounded-lg font-bold text-sm"
        >
          ← Back to Register
        </button>
      </div>
    );
  }

  const remaining = Number(writeOff.remaining_amount || 0);

  return (
    <div className="max-w-6xl mx-auto space-y-6 p-4">
      {/* Header */}
      <div className="bg-white p-6 rounded-xl shadow-sm border border-gray-200 flex flex-col md:flex-row justify-between items-start md:items-center gap-4">
        <div>
          <div className="flex flex-wrap items-center gap-3">
            <h2 className="text-2xl font-black text-gray-800 tracking-tight font-mono">{writeOff.reference_number}</h2>
            <span className={`px-2.5 py-1 text-[10px] font-bold uppercase rounded-full border ${statusStyles[writeOff.status] || 'bg-gray-100 text-gray-700 border-gray-200'}`}>
              {writeOff.status}
            </span>
          </div>
          <p className="text-sm text-gray-500 mt-1">
            {writeOff.customer_name} • {writeOff.formatted_date || new Date(writeOff.created_at).toLocaleString()}
          </p>
        </div>
        <Link
          to={`${routePrefix}/accounting/write-offs`}
          className="bg-gray-100 hover:bg-gray-200 text-gray-700 px-4 py-2 rounded-lg font-bold text-sm transition-colors whitespace-nowrap"
        >
          ← Back to Register
        </Link>
      </div>

      {/* Amount cards */}
      <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 gap-4">
        <div className="bg-white p-5 rounded-xl shadow-sm border border-gray-200 border-l-4 border-l-amber-500">
          <p className="text-xs font-bold text-gray-500 uppercase tracking-wider mb-1">Written Off</p>
          <p className="text-2xl font-black text-gray-900">₦{Number(writeOff.amount).toLocaleString()}</p>
        </div>
        <div className="bg-white p-5 rounded-xl shadow-sm border border-gray-200 border-l-4 border-l-blue-500">
          <p className="text-xs font-bold text-gray-500 uppercase tracking-wider mb-1">Reversed</p>
          <p className="text-2xl font-black text-gray-900">₦{Number(writeOff.reversed_amount).toLocaleString()}</p>
        </div>
        <div className="bg-white p-5 rounded-xl shadow-sm border border-gray-200 border-l-4 border-l-green-500">
          <p className="text-xs font-bold text-gray-500 uppercase tracking-wider mb-1">Recovered</p>
          <p className="text-2xl font-black text-gray-900">₦{Number(writeOff.recovered_amount).toLocaleString()}</p>
        </div>
        <div className="bg-white p-5 rounded-xl shadow-sm border border-gray-200 border-l-4 border-l-red-500">
          <p className="text-xs font-bold text-gray-500 uppercase tracking-wider mb-1">Remaining</p>
          <p className="text-2xl font-black text-gray-900">₦{remaining.toLocaleString()}</p>
        </div>
      </div>

      {/* Actions */}
      <div className="bg-white p-5 rounded-xl shadow-sm border border-gray-200">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h3 className="font-bold text-gray-800">Available Actions</h3>
            <p className="text-xs text-gray-500 mt-1">
              Reverse returns the amount to the customer's debt. Record Recovery logs cash/POS/transfer received on written-off debt without changing customer debt.
            </p>
          </div>
          <div className="flex gap-2">
            <button
              onClick={() => setActionMode(actionMode === 'reverse' ? null : 'reverse')}
              disabled={remaining <= 0}
              className="px-4 py-2 rounded-lg font-bold text-sm bg-blue-600 text-white hover:bg-blue-700 disabled:opacity-40 disabled:cursor-not-allowed"
            >
              Reverse Write-Off
            </button>
            <button
              onClick={() => setActionMode(actionMode === 'recover' ? null : 'recover')}
              disabled={remaining <= 0}
              className="px-4 py-2 rounded-lg font-bold text-sm bg-green-600 text-white hover:bg-green-700 disabled:opacity-40 disabled:cursor-not-allowed"
            >
              Record Recovery
            </button>
          </div>
        </div>

        {remaining <= 0 && (
          <p className="mt-3 text-xs font-bold text-gray-500 bg-gray-50 border border-gray-200 rounded p-2">
            No remaining balance on this write-off. All amounts have been reversed or recovered.
          </p>
        )}

        {actionMode === 'reverse' && remaining > 0 && (
          <form onSubmit={handleReverse} className="mt-5 border-t border-gray-100 pt-4 grid grid-cols-1 md:grid-cols-3 gap-4">
            <div>
              <label className="block text-sm font-bold text-gray-700 mb-1">Reversal Amount (₦)</label>
              <input
                type="number"
                required
                min="0.01"
                step="0.01"
                max={remaining}
                value={reverseForm.amount}
                onChange={(e) => setReverseForm({ ...reverseForm, amount: e.target.value })}
                className="w-full border border-gray-300 p-2.5 rounded-lg focus:ring-2 focus:ring-blue-500 outline-none text-sm"
              />
              <p className="text-xs text-gray-500 mt-1">Maximum: ₦{remaining.toLocaleString()}</p>
            </div>
            <div>
              <label className="block text-sm font-bold text-gray-700 mb-1">Reason *</label>
              <input
                type="text"
                required
                value={reverseForm.reason}
                onChange={(e) => setReverseForm({ ...reverseForm, reason: e.target.value })}
                className="w-full border border-gray-300 p-2.5 rounded-lg focus:ring-2 focus:ring-blue-500 outline-none text-sm"
                placeholder="e.g. Customer was incorrectly written off"
              />
            </div>
            <div>
              <label className="block text-sm font-bold text-gray-700 mb-1">Posting Date</label>
              <input
                type="date"
                value={reverseForm.posting_date}
                onChange={(e) => setReverseForm({ ...reverseForm, posting_date: e.target.value })}
                className="w-full border border-gray-300 p-2.5 rounded-lg focus:ring-2 focus:ring-blue-500 outline-none text-sm"
              />
            </div>
            <div className="md:col-span-3 flex justify-end gap-2">
              <button type="button" onClick={() => setActionMode(null)} className="px-4 py-2 border border-gray-300 rounded-lg text-sm font-bold text-gray-700 hover:bg-gray-50">
                Cancel
              </button>
              <button type="submit" disabled={isSubmitting} className="px-4 py-2 bg-blue-600 text-white rounded-lg text-sm font-bold hover:bg-blue-700 disabled:opacity-50">
                {isSubmitting ? 'Processing...' : 'Confirm Reversal'}
              </button>
            </div>
          </form>
        )}

        {actionMode === 'recover' && remaining > 0 && (
          <form onSubmit={handleRecover} className="mt-5 border-t border-gray-100 pt-4 grid grid-cols-1 md:grid-cols-3 gap-4">
            <div>
              <label className="block text-sm font-bold text-gray-700 mb-1">Recovery Amount (₦)</label>
              <input
                type="number"
                required
                min="0.01"
                step="0.01"
                max={remaining}
                value={recoveryForm.amount}
                onChange={(e) => setRecoveryForm({ ...recoveryForm, amount: e.target.value })}
                className="w-full border border-gray-300 p-2.5 rounded-lg focus:ring-2 focus:ring-green-500 outline-none text-sm"
              />
              <p className="text-xs text-gray-500 mt-1">Maximum: ₦{remaining.toLocaleString()}</p>
            </div>
            <div>
              <label className="block text-sm font-bold text-gray-700 mb-1">Method</label>
              <select
                value={recoveryForm.method}
                onChange={(e) => setRecoveryForm({ ...recoveryForm, method: e.target.value })}
                className="w-full border border-gray-300 p-2.5 rounded-lg focus:ring-2 focus:ring-green-500 outline-none text-sm bg-white"
              >
                <option value="Cash">Cash</option>
                <option value="POS">POS / Card</option>
                <option value="Transfer">Bank Transfer</option>
              </select>
            </div>
            <div>
              <label className="block text-sm font-bold text-gray-700 mb-1">Posting Date</label>
              <input
                type="date"
                value={recoveryForm.posting_date}
                onChange={(e) => setRecoveryForm({ ...recoveryForm, posting_date: e.target.value })}
                className="w-full border border-gray-300 p-2.5 rounded-lg focus:ring-2 focus:ring-green-500 outline-none text-sm"
              />
            </div>
            <div className="md:col-span-3">
              <label className="block text-sm font-bold text-gray-700 mb-1">Notes (Optional)</label>
              <input
                type="text"
                value={recoveryForm.notes}
                onChange={(e) => setRecoveryForm({ ...recoveryForm, notes: e.target.value })}
                className="w-full border border-gray-300 p-2.5 rounded-lg focus:ring-2 focus:ring-green-500 outline-none text-sm"
                placeholder="e.g. Customer paid outstanding balance at branch"
              />
            </div>
            <div className="md:col-span-3 flex justify-end gap-2">
              <button type="button" onClick={() => setActionMode(null)} className="px-4 py-2 border border-gray-300 rounded-lg text-sm font-bold text-gray-700 hover:bg-gray-50">
                Cancel
              </button>
              <button type="submit" disabled={isSubmitting} className="px-4 py-2 bg-green-600 text-white rounded-lg text-sm font-bold hover:bg-green-700 disabled:opacity-50">
                {isSubmitting ? 'Processing...' : 'Confirm Recovery'}
              </button>
            </div>
          </form>
        )}
      </div>

      {/* Details */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        <div className="bg-white p-6 rounded-xl shadow-sm border border-gray-200">
          <h3 className="font-bold text-gray-800 border-b pb-2 mb-4">Write-Off Details</h3>
          <dl className="space-y-3 text-sm">
            <div className="flex justify-between gap-4"><dt className="text-gray-500">Customer</dt><dd className="font-bold text-gray-900 text-right">{writeOff.customer_name}</dd></div>
            <div className="flex justify-between gap-4"><dt className="text-gray-500">Branch</dt><dd className="font-medium text-gray-900 text-right">{writeOff.branch_name || '-'}</dd></div>
            <div className="flex justify-between gap-4"><dt className="text-gray-500">Created By</dt><dd className="font-medium text-gray-900 text-right">{writeOff.created_by_name || 'System'}</dd></div>
            <div className="flex justify-between gap-4"><dt className="text-gray-500">Approved By</dt><dd className="font-medium text-gray-900 text-right">{writeOff.approved_by_name || 'N/A'}</dd></div>
            <div className="flex justify-between gap-4"><dt className="text-gray-500">Debt Before</dt><dd className="font-medium text-gray-900 text-right">₦{Number(writeOff.debt_before).toLocaleString()}</dd></div>
            <div className="flex justify-between gap-4"><dt className="text-gray-500">Debt After</dt><dd className="font-bold text-gray-900 text-right">₦{Number(writeOff.debt_after).toLocaleString()}</dd></div>
            <div className="flex justify-between gap-4"><dt className="text-gray-500">Journal Reference</dt><dd className="font-mono text-xs text-gray-700 text-right">{writeOff.journal_entry_reference || '-'}</dd></div>
          </dl>
        </div>
        <div className="bg-white p-6 rounded-xl shadow-sm border border-gray-200">
          <h3 className="font-bold text-gray-800 border-b pb-2 mb-4">Reason</h3>
          <p className="text-sm text-gray-700 whitespace-pre-wrap leading-relaxed">{writeOff.reason}</p>
        </div>
      </div>

      {/* History */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        <div className="bg-white rounded-xl shadow-sm border border-gray-200 overflow-hidden">
          <div className="bg-blue-50 p-4 border-b border-blue-100 flex justify-between items-center">
            <h3 className="font-bold text-blue-900">Reversal History</h3>
            <span className="text-xs font-bold text-blue-700">{writeOff.reversals.length} record(s)</span>
          </div>
          <div className="divide-y divide-gray-100">
            {writeOff.reversals.length === 0 ? (
              <div className="p-6 text-sm text-gray-400 text-center italic">No reversals recorded.</div>
            ) : (
              writeOff.reversals.map((rev) => (
                <div key={rev.id} className="p-4">
                  <div className="flex justify-between items-start gap-3">
                    <div>
                      <div className="text-sm font-bold text-gray-900">₦{Number(rev.amount).toLocaleString()}</div>
                      <div className="text-xs text-gray-500 mt-0.5">{new Date(rev.created_at).toLocaleString()} • {rev.created_by_name || 'System'}</div>
                      <div className="text-xs text-gray-600 mt-2">{rev.reason}</div>
                    </div>
                    <div className="text-right text-[10px] text-gray-400 font-mono">
                      {rev.journal_entry_reference && <div>JE: {rev.journal_entry_reference}</div>}
                      {rev.branch_name && <div>{rev.branch_name}</div>}
                    </div>
                  </div>
                </div>
              ))
            )}
          </div>
        </div>

        <div className="bg-white rounded-xl shadow-sm border border-gray-200 overflow-hidden">
          <div className="bg-green-50 p-4 border-b border-green-100 flex justify-between items-center">
            <h3 className="font-bold text-green-900">Recovery History</h3>
            <span className="text-xs font-bold text-green-700">{writeOff.recoveries.length} record(s)</span>
          </div>
          <div className="divide-y divide-gray-100">
            {writeOff.recoveries.length === 0 ? (
              <div className="p-6 text-sm text-gray-400 text-center italic">No recoveries recorded.</div>
            ) : (
              writeOff.recoveries.map((rec) => (
                <div key={rec.id} className="p-4">
                  <div className="flex justify-between items-start gap-3">
                    <div>
                      <div className="text-sm font-bold text-gray-900">₦{Number(rec.amount).toLocaleString()} <span className="text-xs font-medium text-gray-500">via {rec.method}</span></div>
                      <div className="text-xs text-gray-500 mt-0.5">{new Date(rec.created_at).toLocaleString()} • {rec.received_by_name || 'System'}</div>
                      <div className="text-xs text-gray-500 font-mono mt-1">Ref: {rec.reference_number}</div>
                      {rec.notes && <div className="text-xs text-gray-600 mt-2">{rec.notes}</div>}
                    </div>
                    <div className="text-right text-[10px] text-gray-400 font-mono">
                      {rec.journal_entry_reference && <div>JE: {rec.journal_entry_reference}</div>}
                      {rec.branch_name && <div>{rec.branch_name}</div>}
                    </div>
                  </div>
                </div>
              ))
            )}
          </div>
        </div>
      </div>
    </div>
  );
};

export default BadDebtWriteOffDetail;
