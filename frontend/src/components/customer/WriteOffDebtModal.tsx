import React, { useState, useEffect } from 'react';
import { toast } from 'sonner';
import api from '../../api/axiosInstance';
import { getApiErrorMessage } from '../../utils/apiError';

interface Branch {
  id: string | number;
  name: string;
}

interface BranchDebt {
  branch_id: string;
  branch_name: string;
  debt: number | string;
}

export interface WriteOffCustomer {
  id: string | number;
  name: string;
  phone?: string | null;
  current_debt: number | string;
  branch_specific_debt?: number | string;
}

interface WriteOffDebtModalProps {
  isOpen: boolean;
  onClose: () => void;
  onSuccess: () => void;
  customer: WriteOffCustomer | null;
  isAdmin: boolean;
  branches: Branch[];
  isLoadingBranches: boolean;
  branchId: string | null;
}

const computeAutoAllocations = (
  amount: number,
  debts: BranchDebt[]
): Record<string, string> => {
  const result: Record<string, string> = {};
  const totalDebt = debts.reduce((sum, item) => sum + Number(item.debt), 0);
  if (!amount || amount <= 0 || totalDebt <= 0) return result;

  const totalCents = Math.round(amount * 100);
  const totalDebtCents = Math.round(totalDebt * 100);
  let remainingCents = totalCents;

  debts.forEach((item, index) => {
    const key = String(item.branch_id);
    const debtCents = Math.round(Number(item.debt) * 100);
    const shareCents =
      index === debts.length - 1
        ? Math.min(debtCents, remainingCents)
        : Math.min(debtCents, Math.floor((totalCents * debtCents) / totalDebtCents));
    const cents = Math.min(shareCents, remainingCents);
    result[key] = cents > 0 ? (cents / 100).toFixed(2) : '';
    remainingCents -= cents;
  });

  for (const item of debts) {
    if (remainingCents <= 0) break;
    const key = String(item.branch_id);
    const currentCents = Math.round(Number(result[key] || 0) * 100);
    const capacity = Math.max(0, Math.round(Number(item.debt) * 100) - currentCents);
    const addition = Math.min(capacity, remainingCents);
    if (addition > 0) {
      result[key] = ((currentCents + addition) / 100).toFixed(2);
      remainingCents -= addition;
    }
  }

  return result;
};

const WriteOffDebtModal: React.FC<WriteOffDebtModalProps> = ({
  isOpen,
  onClose,
  onSuccess,
  customer,
  isAdmin,
  branchId,
}) => {
  const today = new Date().toISOString().split('T')[0];
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [isLoadingBranchDebts, setIsLoadingBranchDebts] = useState(false);
  const [error, setError] = useState('');
  const [confirmMessage, setConfirmMessage] = useState('');
  const [branchDebtError, setBranchDebtError] = useState('');
  const [branchDebts, setBranchDebts] = useState<BranchDebt[]>([]);
  const [allocations, setAllocations] = useState<Record<string, string>>({});
  const [form, setForm] = useState({
    amount: '',
    reason: '',
    branch_id: branchId || '',
    posting_date: today,
  });

  useEffect(() => {
    if (!customer || !isOpen) return;

    const relevantDebt = isAdmin
      ? Number(customer.current_debt)
      : Number(customer.branch_specific_debt ?? customer.current_debt);

    setError('');
    setConfirmMessage('');
    setBranchDebtError('');
    setBranchDebts([]);
    setAllocations({});
    setForm({
      amount: relevantDebt > 0 ? relevantDebt.toString() : '',
      reason: '',
      branch_id: branchId || '',
      posting_date: today,
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [customer, isOpen, isAdmin, branchId]);

  useEffect(() => {
    if (!customer || !isOpen || !isAdmin) return;

    let cancelled = false;
    const fetchBranchDebts = async () => {
      setIsLoadingBranchDebts(true);
      setBranchDebtError('');
      try {
        const res = await api.get(`/sales/customers/${customer.id}/branch-debts/`);
        if (cancelled) return;

        const list: BranchDebt[] = res.data.branch_debts || [];
        setBranchDebts(list);

        const total = list.reduce((sum, item) => sum + Number(item.debt), 0);
        const relevant = total > 0 ? total : Number(res.data.current_debt || customer.current_debt || 0);
        setForm((prev) => ({
          ...prev,
          amount: relevant > 0 ? relevant.toString() : '',
          branch_id: branchId || prev.branch_id,
        }));
        setAllocations(computeAutoAllocations(relevant, list));
      } catch (err: any) {
        if (!cancelled) {
          const message = getApiErrorMessage(
            err,
            'We could not load the branch debt breakdown. Please try again.'
          );
          setBranchDebtError(message);
          toast.error(message);
        }
      } finally {
        if (!cancelled) setIsLoadingBranchDebts(false);
      }
    };

    fetchBranchDebts();
    return () => {
      cancelled = true;
    };
  }, [customer, isOpen, isAdmin, branchId]);

  if (!isOpen || !customer) return null;

  const relevantDebt = isAdmin
    ? Number(customer.current_debt)
    : Number(customer.branch_specific_debt ?? customer.current_debt);
  const branchDebtTotal = branchDebts.reduce((sum, item) => sum + Number(item.debt), 0);
  const maxWriteOff = isAdmin && branchDebts.length > 0 ? branchDebtTotal : relevantDebt;

  const setQuickAmount = (value: number) => {
    const nextAmount = value > 0 ? value.toFixed(2) : '';
    setForm((prev) => ({ ...prev, amount: nextAmount }));
    if (isAdmin && branchDebts.length > 0) {
      setAllocations(computeAutoAllocations(value, branchDebts));
    }
  };

  const handleTotalAmountChange = (value: string) => {
    setForm((prev) => ({ ...prev, amount: value }));
    if (isAdmin && branchDebts.length > 0) {
      setAllocations(computeAutoAllocations(Number(value), branchDebts));
    }
  };

  const handleAllocationChange = (branchKey: string, value: string) => {
    const next = { ...allocations, [branchKey]: value };
    setAllocations(next);
    const total = branchDebts.reduce(
      (sum, item) => sum + Number(next[String(item.branch_id)] || 0),
      0
    );
    setForm((prev) => ({ ...prev, amount: total > 0 ? total.toFixed(2) : '' }));
  };

  const handleSubmit = async (e?: React.FormEvent, confirmLedgerOnly = false) => {
    e?.preventDefault();
    setError('');

    const amount = Number(form.amount);

    if (!amount || amount <= 0) {
      setError('Enter a write-off amount greater than zero.');
      return;
    }

    if (amount > maxWriteOff) {
      setError(`Amount cannot exceed the outstanding balance of ₦${maxWriteOff.toLocaleString()}.`);
      return;
    }

    if (!form.reason.trim()) {
      setError('A reason is required to write off debt.');
      return;
    }

    const payload: Record<string, unknown> = {
      amount,
      reason: form.reason.trim(),
    };
    if (confirmLedgerOnly) payload.confirm_ledger_only = true;
    if (form.posting_date) payload.posting_date = form.posting_date;

    if (isAdmin && branchDebts.length > 0) {
      const allocationPayload = branchDebts
        .map((item) => ({
          branch_id: String(item.branch_id),
          amount: Number(allocations[String(item.branch_id)] || 0),
        }))
        .filter((item) => item.amount > 0);

      if (allocationPayload.length === 0) {
        setError('Enter an amount for at least one branch.');
        return;
      }

      const allocatedTotal = allocationPayload.reduce((sum, item) => sum + item.amount, 0);
      if (Math.abs(allocatedTotal - amount) > 0.009) {
        setError('Branch allocation amounts must add up to the total write-off amount.');
        return;
      }

      for (const allocation of allocationPayload) {
        const branch = branchDebts.find(
          (item) => String(item.branch_id) === String(allocation.branch_id)
        );
        if (branch && allocation.amount > Number(branch.debt) + 0.001) {
          setError(
            `Amount for ${branch.branch_name} cannot exceed its branch debt of ₦${Number(branch.debt).toLocaleString()}.`
          );
          return;
        }
      }

      payload.allocations = allocationPayload;
    } else {
      if (!form.branch_id) {
        setError('Please select a branch before continuing.');
        return;
      }
      payload.branch_id = form.branch_id;
    }

    setIsSubmitting(true);
    try {
      const res = await api.post(`/sales/customers/${customer.id}/write-off/`, payload);
      const writeOffs: any[] =
        res.data.write_offs || (res.data.write_off ? [res.data.write_off] : []);

      const details = writeOffs
        .map(
          (writeOff) =>
            `• ${writeOff.branch_name || 'Branch'}: ₦${Number(writeOff.amount).toLocaleString()} (Ref: ${writeOff.reference_number || 'N/A'})`
        )
        .join('\n');
      const finalBalance = writeOffs[writeOffs.length - 1]?.debt_after ?? 0;

      const successDescription = `${details}\nNew balance: ₦${Number(finalBalance).toLocaleString()}`;
      if (res.data.warning) {
        toast.warning(res.data.message || 'Debt written off in the customer ledger only.', {
          description: `${res.data.warning}\n\n${successDescription}`,
          duration: 14000,
        });
      } else {
        toast.success(res.data.message || 'Debt written off successfully.', {
          description: successDescription,
          duration: 7000,
        });
      }

      onSuccess();
      onClose();
    } catch (err: any) {
      const message = getApiErrorMessage(
        err,
        'We could not complete the write-off. Please check the details and try again.'
      );
      if (err?.response?.data?.confirm_ledger_only_required) {
        setConfirmMessage(message);
        setError('');
        toast.warning('Please confirm this write-off before continuing.', {
          description: message,
          duration: 12000,
        });
      } else {
        setError(message);
        toast.error(message);
      }
    } finally {
      setIsSubmitting(false);
    }
  };

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/20 p-4"
      role="dialog"
      aria-modal="true"
      aria-labelledby="writeoff-modal-title"
    >
      <div className="flex max-h-[90vh] w-full max-w-lg flex-col overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-2xl animate-fade-in-down">
        {/* Header */}
        <div className="flex shrink-0 items-start justify-between gap-4 border-b border-slate-100 px-6 py-5">
          <div className="flex items-start gap-3">
            <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-red-50 text-red-600">
              <svg className="h-5 w-5" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                <path
                  strokeLinecap="round"
                  strokeLinejoin="round"
                  strokeWidth={2}
                  d="M12 9v4m0 4h.01M10.29 3.86 1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0Z"
                />
              </svg>
            </div>
            <div>
              <h3 id="writeoff-modal-title" className="text-lg font-semibold text-slate-900">
                Write Off Debt
              </h3>
              <p className="mt-0.5 text-sm text-slate-500">
                Customer: <span className="font-medium text-slate-700">{customer.name}</span>
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg p-1.5 text-slate-400 transition-colors hover:bg-slate-100 hover:text-slate-600"
            aria-label="Close write-off modal"
          >
            <svg className="h-5 w-5" fill="none" stroke="currentColor" viewBox="0 0 24 24">
              <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M6 18 18 6M6 6l12 12" />
            </svg>
          </button>
        </div>

        <form onSubmit={handleSubmit} className="flex min-h-0 flex-1 flex-col">
          <div className="space-y-5 overflow-y-auto px-6 py-5">
            {error && (
              <div className="rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-700">
                {error}
              </div>
            )}

            {/* Customer summary */}
            <div className="grid gap-3 sm:grid-cols-2">
              <div className="rounded-xl border border-slate-200 bg-slate-50 p-4">
                <p className="text-[11px] font-semibold uppercase tracking-wider text-slate-500">
                  Customer
                </p>
                <p className="mt-1 truncate text-sm font-semibold text-slate-900">{customer.name}</p>
                {customer.phone && (
                  <p className="mt-0.5 text-xs text-slate-500">{customer.phone}</p>
                )}
              </div>
              <div className="rounded-xl border border-red-100 bg-red-50/60 p-4">
                <p className="text-[11px] font-semibold uppercase tracking-wider text-red-500">
                  {isAdmin ? 'Total Outstanding' : 'Branch Outstanding'}
                </p>
                <p className="mt-1 text-xl font-bold text-red-600">
                  ₦{maxWriteOff.toLocaleString()}
                </p>
              </div>
            </div>

            {/* Branch breakdown for admins */}
            {isAdmin && (
              <div>
                <div className="mb-2 flex items-center justify-between gap-2">
                  <label className="block text-sm font-medium text-slate-700">
                    Branch Allocation
                  </label>
                  {branchDebts.length > 0 && (
                    <span className="text-xs text-slate-500">
                      Total debt: ₦{branchDebtTotal.toLocaleString()}
                    </span>
                  )}
                </div>

                {isLoadingBranchDebts ? (
                  <div className="rounded-xl border border-slate-200 bg-slate-50 px-4 py-3 text-sm text-slate-500">
                    Loading branch debt breakdown...
                  </div>
                ) : branchDebtError ? (
                  <div className="rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-800">
                    {branchDebtError}
                  </div>
                ) : branchDebts.length === 0 ? (
                  <div className="rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-800">
                    No branch-specific debt was found for this customer.
                  </div>
                ) : (
                  <div className="space-y-2">
                    {branchDebts.map((item) => {
                      const key = String(item.branch_id);
                      return (
                        <div
                          key={key}
                          className="flex items-center gap-3 rounded-xl border border-slate-200 bg-slate-50/70 p-3"
                        >
                          <div className="min-w-0 flex-1">
                            <p className="truncate text-sm font-medium text-slate-700">
                              {item.branch_name}
                            </p>
                            <p className="text-xs text-slate-500">
                              Owed: ₦{Number(item.debt).toLocaleString()}
                            </p>
                          </div>
                          <div className="relative w-36 shrink-0">
                            <span className="pointer-events-none absolute inset-y-0 left-0 flex items-center pl-2.5 text-xs font-semibold text-slate-400">
                              ₦
                            </span>
                            <input
                              type="number"
                              min="0"
                              max={Number(item.debt)}
                              step="0.01"
                              value={allocations[key] || ''}
                              onChange={(e) => handleAllocationChange(key, e.target.value)}
                              className="w-full rounded-lg border border-slate-300 bg-white py-2 pl-6 pr-2 text-right text-sm font-semibold text-slate-900 outline-none transition focus:border-red-400 focus:ring-2 focus:ring-red-100"
                              placeholder="0.00"
                            />
                          </div>
                        </div>
                      );
                    })}
                  </div>
                )}
              </div>
            )}

            {/* Amount */}
            <div>
              <div className="mb-1.5 flex items-center justify-between gap-2">
                <label className="block text-sm font-medium text-slate-700">
                  Write-Off Amount <span className="text-red-500">*</span>
                </label>
                <span className="text-xs text-slate-500">
                  Max ₦{maxWriteOff.toLocaleString()}
                </span>
              </div>
              <div className="relative">
                <span className="pointer-events-none absolute inset-y-0 left-0 flex items-center pl-3.5 text-sm font-semibold text-slate-400">
                  ₦
                </span>
                <input
                  type="number"
                  required
                  min="0.01"
                  step="0.01"
                  max={maxWriteOff}
                  value={form.amount}
                  onChange={(e) => handleTotalAmountChange(e.target.value)}
                  className="w-full rounded-xl border border-slate-300 py-2.5 pl-8 pr-3.5 text-base font-semibold text-slate-900 outline-none transition focus:border-red-400 focus:ring-2 focus:ring-red-100"
                  placeholder="0.00"
                />
              </div>
              <div className="mt-2 flex flex-wrap items-center gap-2">
                <button
                  type="button"
                  onClick={() => setQuickAmount(maxWriteOff)}
                  disabled={maxWriteOff <= 0}
                  className="rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1 text-xs font-medium text-slate-600 transition-colors hover:border-slate-300 hover:bg-slate-100 disabled:cursor-not-allowed disabled:opacity-50"
                >
                  Full balance
                </button>
                <button
                  type="button"
                  onClick={() => setQuickAmount(Number((maxWriteOff * 0.5).toFixed(2)))}
                  disabled={maxWriteOff <= 0}
                  className="rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1 text-xs font-medium text-slate-600 transition-colors hover:border-slate-300 hover:bg-slate-100 disabled:cursor-not-allowed disabled:opacity-50"
                >
                  50%
                </button>
                <button
                  type="button"
                  onClick={() => setQuickAmount(Number((maxWriteOff * 0.25).toFixed(2)))}
                  disabled={maxWriteOff <= 0}
                  className="rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1 text-xs font-medium text-slate-600 transition-colors hover:border-slate-300 hover:bg-slate-100 disabled:cursor-not-allowed disabled:opacity-50"
                >
                  25%
                </button>
              </div>
              <p className="mt-2 text-xs text-slate-500">
                {isAdmin && branchDebts.length > 0
                  ? 'The amount is split across branches automatically. You can adjust each branch amount.'
                  : 'This removes the amount from the customer\'s debt and posts it to Bad Debt Expense when accounting is set up.'}
              </p>
            </div>

            {/* Reason */}
            <div>
              <label className="mb-1.5 block text-sm font-medium text-slate-700">
                Reason <span className="text-red-500">*</span>
              </label>
              <textarea
                required
                rows={3}
                value={form.reason}
                onChange={(e) => setForm({ ...form, reason: e.target.value })}
                className="w-full resize-none rounded-xl border border-slate-300 px-3.5 py-2.5 text-sm text-slate-900 outline-none transition focus:border-red-400 focus:ring-2 focus:ring-red-100"
                placeholder="e.g. Customer relocated and is unreachable; debt approved for write-off"
              />
            </div>

            {/* Posting date */}
            <div>
              <label className="mb-1.5 block text-sm font-medium text-slate-700">
                Posting Date
              </label>
              <input
                type="date"
                value={form.posting_date}
                onChange={(e) => setForm({ ...form, posting_date: e.target.value })}
                className="w-full rounded-xl border border-slate-300 px-3.5 py-2.5 text-sm text-slate-900 outline-none transition focus:border-red-400 focus:ring-2 focus:ring-red-100"
              />
              <p className="mt-1.5 text-xs text-slate-500">
                Must fall within an open accounting period.
              </p>
            </div>

            {/* Notice */}
            <div className="flex items-start gap-2.5 rounded-xl border border-amber-200 bg-amber-50 px-4 py-3">
              <svg
                className="mt-0.5 h-4 w-4 shrink-0 text-amber-600"
                fill="none"
                stroke="currentColor"
                viewBox="0 0 24 24"
              >
                <path
                  strokeLinecap="round"
                  strokeLinejoin="round"
                  strokeWidth={2}
                  d="M13 16h-1v-4h-1m1-4h.01M12 2a10 10 0 1 0 0 20 10 10 0 0 0 0-20Z"
                />
              </svg>
              <p className="text-xs leading-relaxed text-amber-800">
                This is a direct write-off. It can only be undone by recording a full or partial
                write-off reversal. If accounting is enabled, the write-off posts to Bad Debt Expense
                and Accounts Receivable; otherwise it is recorded in the customer ledger only.
              </p>
            </div>

            {confirmMessage && (
              <div className="rounded-xl border border-amber-300 bg-amber-50 p-4">
                <p className="text-sm font-bold text-amber-900">Confirm ledger-only write-off</p>
                <p className="mt-1 text-sm leading-relaxed text-amber-800">{confirmMessage}</p>
                <div className="mt-3 flex flex-wrap justify-end gap-2">
                  <button
                    type="button"
                    onClick={() => setConfirmMessage('')}
                    disabled={isSubmitting}
                    className="rounded-lg border border-amber-300 bg-white px-3 py-2 text-sm font-medium text-amber-900 hover:bg-amber-50 disabled:opacity-50"
                  >
                    Go Back
                  </button>
                  <button
                    type="button"
                    onClick={() => handleSubmit(undefined, true)}
                    disabled={isSubmitting}
                    className="rounded-lg bg-amber-600 px-3 py-2 text-sm font-bold text-white hover:bg-amber-700 disabled:opacity-50"
                  >
                    {isSubmitting ? 'Processing...' : 'Continue Write-Off'}
                  </button>
                </div>
              </div>
            )}
          </div>

          {/* Footer */}
          <div className="flex shrink-0 items-center justify-end gap-3 border-t border-slate-100 bg-slate-50/60 px-6 py-4">
            <button
              type="button"
              onClick={onClose}
              className="rounded-xl border border-slate-300 bg-white px-4 py-2.5 text-sm font-medium text-slate-700 transition-colors hover:bg-slate-50"
            >
              Cancel
            </button>
            {confirmMessage ? (
              <button
                type="button"
                onClick={() => handleSubmit(undefined, true)}
                disabled={isSubmitting}
                className="inline-flex items-center gap-2 rounded-xl bg-amber-600 px-4 py-2.5 text-sm font-semibold text-white shadow-sm transition-colors hover:bg-amber-700 disabled:cursor-not-allowed disabled:opacity-50"
              >
                {isSubmitting ? 'Processing...' : 'Continue Write-Off'}
              </button>
            ) : (
              <button
                type="submit"
                disabled={
                  isSubmitting ||
                  !form.amount ||
                  (isAdmin && (isLoadingBranchDebts || branchDebts.length === 0))
                }
                className="inline-flex items-center gap-2 rounded-xl bg-red-600 px-4 py-2.5 text-sm font-semibold text-white shadow-sm transition-colors hover:bg-red-700 disabled:cursor-not-allowed disabled:opacity-50"
              >
                {isSubmitting && (
                  <svg className="h-4 w-4 animate-spin" fill="none" viewBox="0 0 24 24">
                    <circle
                      className="opacity-25"
                      cx="12"
                      cy="12"
                      r="10"
                      stroke="currentColor"
                      strokeWidth="4"
                    />
                    <path
                      className="opacity-75"
                      fill="currentColor"
                      d="M4 12a8 8 0 0 1 8-8v4a4 4 0 0 0-4 4H4Z"
                    />
                  </svg>
                )}
                {isSubmitting ? 'Processing...' : 'Confirm Write-Off'}
              </button>
            )}
          </div>
        </form>
      </div>
    </div>
  );
};

export default WriteOffDebtModal;
