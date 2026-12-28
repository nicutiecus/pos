import React, { useState, useEffect } from 'react';
import api from '../../api/axiosInstance';

export interface WriteOffTargetCustomer {
  id: string | number;
  name: string;
  phone?: string;
  current_debt: string | number;
}

interface Branch {
  id: string | number;
  name: string;
}

interface BadDebtWriteOffModalProps {
  isOpen: boolean;
  onClose: () => void;
  onSuccess: () => void;
  customer: WriteOffTargetCustomer | null;
  branches: Branch[];
  isLoadingBranches?: boolean;
  defaultBranchId?: string | null;
}

const BadDebtWriteOffModal: React.FC<BadDebtWriteOffModalProps> = ({
  isOpen,
  onClose,
  onSuccess,
  customer,
  branches,
  isLoadingBranches = false,
  defaultBranchId = null,
}) => {
  const today = new Date().toISOString().split('T')[0];

  const [isSubmitting, setIsSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [formData, setFormData] = useState({
    amount: '',
    branch_id: defaultBranchId || '',
    write_off_date: today,
    reason: '',
    suspend_credit: true,
  });

  useEffect(() => {
    if (customer && isOpen) {
      setError(null);
      setFormData({
        amount: String(Number(customer.current_debt) || ''),
        branch_id: defaultBranchId || '',
        write_off_date: today,
        reason: '',
        suspend_credit: true,
      });
    }
  }, [customer, isOpen, defaultBranchId, today]);

  if (!isOpen || !customer) return null;

  const maxDebt = Number(customer.current_debt);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);

    const numericAmount = Number(formData.amount);
    if (!numericAmount || numericAmount <= 0) {
      setError('Write-off amount must be greater than zero.');
      return;
    }
    if (numericAmount > maxDebt) {
      setError(`Amount cannot exceed the customer's current debt of ₦${maxDebt.toLocaleString()}.`);
      return;
    }
    if (!formData.reason.trim()) {
      setError('A reason is required to authorize a bad debt write-off.');
      return;
    }

    setIsSubmitting(true);
    try {
      const payload = {
        customer_id: String(customer.id),
        branch_id: formData.branch_id || null,
        amount: numericAmount,
        reason: formData.reason.trim(),
        write_off_date: formData.write_off_date || null,
        suspend_credit: formData.suspend_credit,
      };

      const res = await api.post('/sales/bad-debts/', payload);
      const { message, write_off, warning } = res.data;

      let alertMsg = `✅ ${message}\n\nRef: ${write_off.reference_code}\nAmount Written Off: ₦${Number(write_off.amount).toLocaleString()}`;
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
        err.response?.data?.message ||
        'Failed to process bad debt write-off.'
      );
    } finally {
      setIsSubmitting(false);
    }
  };

  return (
    <div className="fixed inset-0 bg-black/60 z-50 flex items-center justify-center p-4 backdrop-blur-sm">
      <div className="bg-white rounded-xl shadow-2xl w-full max-w-md overflow-hidden animate-fade-in-down">
        <div className="bg-red-50 p-5 border-b border-red-100 flex justify-between items-start">
          <div>
            <h3 className="font-bold text-lg text-red-900">Write Off Bad Debt</h3>
            <p className="text-sm text-red-700">Customer: {customer.name}</p>
          </div>
          <button
            onClick={onClose}
            className="text-red-500 hover:text-red-700 text-xl leading-none font-bold"
          >
            &times;
          </button>
        </div>

        <div className="p-4 bg-gray-50 border-b border-gray-100 flex justify-between items-center">
          <span className="text-xs font-bold text-gray-500 uppercase">Outstanding Debt:</span>
          <span className="text-xl font-extrabold text-red-600">₦{maxDebt.toLocaleString()}</span>
        </div>

        <form onSubmit={handleSubmit} className="p-5 space-y-4">
          {error && (
            <div className="p-3 bg-red-50 border border-red-200 text-red-700 text-xs font-bold rounded-lg">
              {error}
            </div>
          )}

          <div>
            <label className="block text-sm font-bold text-gray-700 mb-1">
              Amount to Write Off (₦) <span className="text-red-500">*</span>
            </label>
            <input
              type="number"
              required
              min="0.01"
              step="0.01"
              max={maxDebt}
              value={formData.amount}
              onChange={(e) => setFormData({ ...formData, amount: e.target.value })}
              className="w-full border border-gray-300 p-3 rounded-lg focus:ring-2 focus:ring-red-500 outline-none text-lg font-bold text-gray-900"
            />
            <p className="text-xs text-gray-500 mt-1">
              Enter full debt or a partial uncollectible amount.
            </p>
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <div>
              <label className="block text-sm font-bold text-gray-700 mb-1">Write-Off Date</label>
              <input
                type="date"
                required
                value={formData.write_off_date}
                onChange={(e) => setFormData({ ...formData, write_off_date: e.target.value })}
                className="w-full border border-gray-300 p-2.5 rounded-lg focus:ring-2 focus:ring-red-500 outline-none text-sm"
              />
            </div>

            <div>
              <label className="block text-sm font-bold text-gray-700 mb-1">Branch (Optional)</label>
              <select
                value={formData.branch_id}
                onChange={(e) => setFormData({ ...formData, branch_id: e.target.value })}
                disabled={isLoadingBranches}
                className="w-full border border-gray-300 p-2.5 rounded-lg focus:ring-2 focus:ring-red-500 outline-none text-sm bg-white"
              >
                <option value="">Corporate / HQ</option>
                {branches.map((branch) => (
                  <option key={branch.id} value={branch.id}>
                    {branch.name}
                  </option>
                ))}
              </select>
            </div>
          </div>

          <div>
            <label className="block text-sm font-bold text-gray-700 mb-1">
              Reason for Write-Off <span className="text-red-500">*</span>
            </label>
            <textarea
              required
              rows={3}
              value={formData.reason}
              onChange={(e) => setFormData({ ...formData, reason: e.target.value })}
              placeholder="e.g. Customer unreachable for 180+ days after collection notices."
              className="w-full border border-gray-300 p-2.5 rounded-lg focus:ring-2 focus:ring-red-500 outline-none text-sm"
            />
          </div>

          <label className="flex items-start gap-2.5 p-3 bg-orange-50 border border-orange-100 rounded-lg cursor-pointer">
            <input
              type="checkbox"
              checked={formData.suspend_credit}
              onChange={(e) => setFormData({ ...formData, suspend_credit: e.target.checked })}
              className="mt-0.5 h-4 w-4 text-red-600 rounded border-gray-300 focus:ring-red-500"
            />
            <span className="text-xs text-orange-900">
              <strong className="block">Freeze customer credit limit (set to ₦0)</strong>
              Prevents cashiers from issuing further credit sales to this customer.
            </span>
          </label>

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
              className="px-5 py-2 bg-red-600 text-white rounded-lg font-bold text-sm hover:bg-red-700 disabled:opacity-50 shadow-sm transition-colors"
            >
              {isSubmitting ? 'Processing...' : 'Confirm Write-Off'}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
};

export default BadDebtWriteOffModal;