const FIELD_LABELS: Record<string, string> = {
  amount: 'Amount',
  reason: 'Reason',
  branch_id: 'Branch',
  allocations: 'Branch allocation',
  posting_date: 'Posting date',
  method: 'Payment method',
  notes: 'Notes',
  approved_by_id: 'Approver',
  non_field_errors: '',
};

const PRIORITY_KEYS = ['error', 'message', 'detail', 'non_field_errors'];

const isTechnicalMessage = (message: string) =>
  /request failed with status code|network error|timeout of|internal server error|traceback|exception value|exception type/i.test(
    message
  );

const looksLikeHtml = (message: string) =>
  /<!doctype|<html|<head|<body|<div|<pre|<style|<script|<\/?[a-z][^>]*>/i.test(message);

const isUnsafeMessage = (message: string) =>
  !message ||
  looksLikeHtml(message) ||
  isTechnicalMessage(message) ||
  message.length > 600;

const collectMessages = (value: unknown, label = '', seen = new Set<string>()): string[] => {
  if (value === null || value === undefined) return [];

  if (typeof value === 'string') {
    const message = value.trim();
    if (isUnsafeMessage(message) || seen.has(message)) return [];
    seen.add(message);
    return [label ? `${label}: ${message}` : message];
  }

  if (Array.isArray(value)) {
    return value.flatMap((item) => collectMessages(item, label, seen));
  }

  if (typeof value === 'object') {
    const record = value as Record<string, unknown>;
    const messages: string[] = [];

    for (const key of PRIORITY_KEYS) {
      if (key in record) {
        messages.push(...collectMessages(record[key], FIELD_LABELS[key] ?? '', seen));
      }
    }

    for (const [key, nested] of Object.entries(record)) {
      if (PRIORITY_KEYS.includes(key)) continue;
      messages.push(...collectMessages(nested, FIELD_LABELS[key] ?? '', seen));
    }

    return messages;
  }

  return [];
};

export const getApiErrorMessage = (
  error: any,
  fallback = 'Something went wrong. Please try again.'
): string => {
  const response = error?.response;

  if (error?.code === 'ERR_NETWORK' || error?.code === 'ECONNABORTED') {
    return 'We could not reach the server. Check your connection and try again.';
  }

  if (response?.status >= 500) {
    // Only trust structured JSON errors from our own API; never show Django/HTML
    // debug pages or raw server tracebacks to the user.
    if (response?.data && typeof response.data === 'object' && !Array.isArray(response.data)) {
      const messages = collectMessages(response.data);
      if (messages.length > 0) return messages.join(' ');
    }
    return 'Something went wrong on our side. Please try again or contact support.';
  }

  if (response?.data) {
    const messages = collectMessages(response.data);
    if (messages.length > 0) return messages.join(' ');
  }

  if (response?.status === 403) {
    return 'You do not have permission to perform this action.';
  }

  if (response?.status === 404) {
    return 'The requested record could not be found.';
  }

  if (typeof error?.message === 'string' && !isUnsafeMessage(error.message.trim())) {
    return error.message;
  }

  return fallback;
};
