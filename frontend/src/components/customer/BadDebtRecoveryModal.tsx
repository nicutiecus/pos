import React, { useState, useEffect } from 'react';
import api from '../../api/axiosInstance';

export interface BadDebtWriteOffRecord {
  id: number;
  reference_code: string;
  customer: string;
  customer_name: string;
  customer_phone?: string;
  branch: string | null;
  branch_name: string | null;
  amount: string | number;
  recovered_amount: string | number;
  remaining_unrecovered: string | number;
  write_off_date: string;
  reason: string;
  status: 'Active' | 'Partially Recovered' | 'Fully Recovered' | 'Reversed';
  approved_by_name: string;
  journal_entry: number | null;
  reversal_reason?: string | null;
  reversed_at?: string | null;
  created_at: string;
}

interface Branch {
  id: string | number;
  name: string;
}

interface BadDebtRecoveryModalProps {
  isOpen: boolean;
  onClose: () => void;
  onSuccess: () => void;
  writeOff: BadDebtWriteOffRecord | null;
  isAdmin: boolean;
  branches: Branch[];
  defaultBranchId: string | null;
}

const BadDebtRecoveryModal: React.FC<BadDebtRecoveryModalProps> = ({
  isOpen,
  onClose,
  onSuccess,
  writeOff,
  isAdmin,
  branches,
  defaultBranchId,
}) => {
  const today = new Date().toISOString().split('T')[0];

  const [isSubmitting, setIsSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [formData, setFormData] = useState({
    branch_id: defaultBranchId || '',
    amount: '',
    method: 'Cash' as 'Cash' | 'Transfer' | 'POS',
    recovery_date: today,
    notes: '',
  });

  useEffect(() => {
    if (writeOff && isOpen) {
      setError(null);
      setFormData({
        branch_id: defaultBranchId || writeOff.branch || '',
        amount: String(Number(writeOff.remaining_unrecovered) || ''),
        method: 'Cash',
        recovery_date: today,
        notes: '',
      });
    }
  }, [writeOff, isOpen, defaultBranchId, today]);

  if (!isOpen || !writeOff) return null;

  const remaining = Number(writeOff.remaining_unrecovered);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);

    if (!formData.branch_id) {
      setError('A branch must be selected to record the payment inflow.');
      return;
    }

    const numericAmount = Number(formData.amount);
    if (!numericAmount || numericAmount <= 0 || numericAmount > remaining) {
      setError(`Enter a valid amount between ₦0.01 and ₦${remaining.toLocaleString()}.`);
      return;
    }

    setIsSubmitting(true);
    try {
      const res = await api.post(`/sales/bad-debts/${writeOff.id}/recover/`, {
        branch_id: formData.branch_id,
        amount: numericAmount,
        method: formData.method,
        recovery_date: formData.recovery_date || null,
        notes: formData.notes.trim(),
      });

      const { message, receipt_no, warning } = res.data;
      let alertMsg = `✅ ${message}\n\nReceipt #: ${receipt_no}\nRecovered: ₦${numericAmount.toLocaleString()}`;
      if (warning) {
        alertMsg += `\n\n⚠️ Accounting Warning: ${warning}`;
      }
      alert(alertMsg);

      onSuccess();
      onClose();
    } catch (err: any) {
      setError(
        err.response?.data?.error ||
        err.response?.data?.detail ||
        'Failed to record bad debt recovery.'
      );
    } finally {
      setIsSubmitting(false);
    }
  };

  return (
    <div className="fixed inset-0 bg-black/60 z-50 flex items-center justify-center p-4 backdrop-blur-sm">
      <div className="bg-white rounded-xl shadow-2xl w-full max-w-md overflow-hidden animate-fade-in-down">
        <div className="bg-green-50 p-5 border-b border-green-100 flex justify-between items-start">
          <div>
            <h3 className="font-bold text-lg text-green-900">Record Bad Debt Recovery</h3>
            <p className="text-xs text-green-700 font-mono">
              {writeOff.reference_code} • {writeOff.customer_name}
            </p>
          </div>
          <button
            onClick={onClose}
            className="text-green-600 hover:text-red-500 text-xl leading-none font-bold"
          >
            &times;
          </button>
        </div>

        <div className="p-4 bg-gray-50 border-b border-gray-100 flex justify-between items-center">
          <span className="text-xs font-bold text-gray-500 uppercase">Unrecovered Balance:</span>
          <span className="text-xl font-extrabold text-orange-600">₦{remaining.toLocaleString()}</span>
        </div>

        <form onSubmit={handleSubmit} className="p-5 space-y-4">
          {error && (
            <div className="p-3 bg-red-50 border border-red-200 text-red-700 text-xs font-bold rounded-lg">
              {error}
            </div>
          )}

          {(isAdmin || !defaultBranchId) && (
            <div>
              <label className="block text-sm font-bold text-gray-700 mb-1">
                Receiving Branch <span className="text-red-500">*</span>
              </label>
              <select
                required
                value={formData.branch_id}
                onChange={(e) => setFormData({ ...formData, branch_id: e.target.value })}
                className="w-full border border-gray-300 p-2.5 rounded-lg focus:ring-2 focus:ring-green-500 outline-none text-sm bg-white"
              >
                <option value="" disabled>-- Select Branch --</option>
                {branches.map((b) => (
                  <option key={b.id} value={b.id}>
                    {b.name}
                  </option>
                ))}
              </select>
            </div>
          )}

          <div>
            <label className="block text-sm font-bold text-gray-700 mb-1">
              Amount Recovered (₦) <span className="text-red-500">*</span>
            </label>
            <input
              type="number"
              required
              min="0.01"
              step="0.01"
              max={remaining}
              value={formData.amount}
              onChange={(e) => setFormData({ ...formData, amount: e.target.value })}
              className="w-full border border-gray-300 p-3 rounded-lg focus:ring-2 focus:ring-green-500 outline-none text-lg font-bold text-gray-900"
            />
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <div>
              <label className="block text-sm font-bold text-gray-700 mb-1">Payment Method</label>
              <select
                value={formData.method}
                onChange={(e) =>
                  setFormData({ ...formData, method: e.target.value as 'Cash' | 'Transfer' | 'POS' })
                }
                className="w-full border border-gray-300 p-2.5 rounded-lg focus:ring-2 focus:ring-green-500 outline-none text-sm bg-white"
              >
                <option value="Cash">Cash</option>
                <option value="Transfer">Bank Transfer</option>
                <option value="POS">POS / Card</option>
              </select>
            </div>

            <div>
              <label className="block text-sm font-bold text-gray-700 mb-1">Recovery Date</label>
              <input
                type="date"
                required
                value={formData.recovery_date}
                onChange={(e) => setFormData({ ...formData, recovery_date: e.target.value })}
                className="w-full border border-gray-300 p-2.5 rounded-lg focus:ring-2 focus:ring-green-500 outline-none text-sm"
              />
            </div>
          </div>

          <div>
            <label className="block text-sm font-bold text-gray-700 mb-1">Notes (Optional)</label>
            <input
              type="text"
              value={formData.notes}
              onChange={(e) => setFormData({ ...formData, notes: e.target.value })}
              placeholder="e.g. Partial settlement via bank transfer"
              className="w-full border border-gray-300 p-2.5 rounded-lg focus:ring-2 focus:ring-green-500 outline-none text-sm"
            />
          </div>

          <div className="pt-2 flex justify-end space-x-3">
            <button
              type="button"
              onClick={onClose}
              className="px-4 py-2 border border-gray-300 rounded-lg text-gray-700 hover:bg-gray-50 font-medium text-sm"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={isSubmitting}
              className="px-5 py-2 bg-green-600 text-white rounded-lg font-bold text-sm hover:bg-green-700 disabled:opacity-50 shadow-sm transition-colors"
            >
              {isSubmitting ? 'Recording...' : 'Confirm Recovery'}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
};

export default BadDebtRecoveryModal;