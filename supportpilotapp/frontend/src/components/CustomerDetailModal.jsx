import React, { useEffect, useState } from "react";
import { createPortal } from "react-dom";
import { X, CreditCard, Ticket, User, AlertTriangle } from "lucide-react";
import { api } from "../api";
import { LoadingState, StatusBadge } from "./ui";

export default function CustomerDetailModal({ customerId, onClose, onSelectTicket }) {
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);

  useEffect(() => {
    if (!customerId) return;
    let active = true;
    setLoading(true);
    setError(null);
    api
      .getCustomerDetails(customerId)
      .then((res) => {
        if (active) setData(res);
      })
      .catch((err) => {
        if (active) setError(err.message || "Could not load customer details.");
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [customerId]);

  if (!customerId) return null;

  return createPortal(
    <div
      role="dialog"
      aria-modal="true"
      aria-label="Customer Profile Details"
      className="fixed inset-0 z-[9999] bg-slate-950/55 backdrop-blur-[2px] overflow-y-auto p-4 flex items-center justify-center"
    >
      <div className="bg-white border border-[#E2E8F0] rounded-2xl max-w-3xl w-full shadow-2xl overflow-hidden my-auto text-[#111827]">
        <div className="px-6 py-4 border-b border-[#E2E8F0] bg-[#F8FAFC] flex items-center justify-between gap-3">
          <div className="flex items-center gap-2.5 min-w-0">
            <div className="h-9 w-9 rounded-xl bg-indigo-50 border border-indigo-200 text-[#635BFF] flex items-center justify-center shrink-0">
              <User className="h-4 w-4" />
            </div>
            <div className="min-w-0">
              <h3 className="text-sm font-bold text-[#111827] truncate">
                {data?.customer?.email || `Customer #${customerId}`}
              </h3>
              <p className="text-[11px] text-[#64748B] truncate">
                Verified Customer Subscription, Payment &amp; Ticket Profile
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close customer details"
            className="p-1.5 rounded-lg text-[#64748B] hover:text-[#111827] hover:bg-slate-200/60 transition cursor-pointer"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="p-6 max-h-[78vh] overflow-y-auto space-y-5 text-xs">
          {loading ? (
            <LoadingState message="Loading customer profile & Stripe facts…" />
          ) : error ? (
            <div className="p-4 rounded-xl bg-rose-50 border border-rose-200 text-rose-800">{error}</div>
          ) : (
            <>
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                <div className="p-4 rounded-xl bg-[#F8FAFC] border border-[#E2E8F0] space-y-2">
                  <p className="text-[10px] font-semibold uppercase tracking-wider text-[#64748B]">Account Identity</p>
                  <div className="space-y-1">
                    <p><span className="text-[#64748B]">Email:</span> <strong>{data.customer.email || "—"}</strong></p>
                    <p className="font-mono text-[11px] truncate">
                      <span className="text-[#64748B] font-sans">User ID:</span> {data.customer.cloudnotes_user_id || "—"}
                    </p>
                    <p className="font-mono text-[11px] truncate">
                      <span className="text-[#64748B] font-sans">Stripe ID:</span> {data.customer.stripe_customer_id || "Not linked"}
                    </p>
                    <p>
                      <span className="text-[#64748B]">Registered:</span>{" "}
                      {data.customer.created_at ? new Date(data.customer.created_at).toLocaleString() : "—"}
                    </p>
                  </div>
                </div>

                <div className="p-4 rounded-xl bg-[#F8FAFC] border border-[#E2E8F0] space-y-2">
                  <p className="text-[10px] font-semibold uppercase tracking-wider text-[#64748B]">Subscription Status</p>
                  <div className="flex items-center justify-between">
                    <strong className="text-sm text-[#111827]">{data.subscription.plan}</strong>
                    <span
                      className={`px-2 py-0.5 rounded-full text-[10px] font-semibold uppercase border ${
                        data.subscription.status === "past_due"
                          ? "bg-rose-50 text-rose-700 border-rose-200"
                          : data.subscription.cancel_at_period_end
                          ? "bg-amber-50 text-amber-800 border-amber-200"
                          : data.subscription.subscribed
                          ? "bg-emerald-50 text-emerald-700 border-emerald-200"
                          : "bg-slate-100 text-[#64748B] border-[#E2E8F0]"
                      }`}
                    >
                      {data.subscription.cancel_at_period_end ? "Scheduled Cancel" : data.subscription.status || "none"}
                    </span>
                  </div>
                  <p className="text-[#64748B]">
                    Rate: <strong className="text-[#111827]">{data.subscription.price}</strong>
                  </p>
                  {data.subscription.period_end_ts && (
                    <p className="text-[#64748B]">
                      {data.subscription.cancel_at_period_end ? "Access ends:" : "Current period ends:"}{" "}
                      <strong className="text-[#111827]">
                        {new Date(data.subscription.period_end_ts * 1000).toLocaleDateString()}
                      </strong>
                    </p>
                  )}
                </div>
              </div>

              {data.stripe_error && (
                <div className="p-3 rounded-xl bg-amber-50 border border-amber-200 text-amber-900 flex items-center gap-2">
                  <AlertTriangle className="h-4 w-4 text-amber-600 shrink-0" />
                  <span>Stripe API lookup warning: {data.stripe_error}</span>
                </div>
              )}

              <div className="space-y-2">
                <div className="flex items-center gap-2">
                  <CreditCard className="h-4 w-4 text-[#635BFF]" />
                  <h4 className="font-semibold text-[#111827] uppercase tracking-wider text-[11px]">
                    Payment History ({data.payments?.length || 0})
                  </h4>
                </div>
                {(!data.payments || data.payments.length === 0) ? (
                  <p className="text-[#64748B] italic p-3 rounded-xl border border-[#E2E8F0] bg-[#F8FAFC]">
                    No Stripe charges found for this customer.
                  </p>
                ) : (
                  <div className="border border-[#E2E8F0] rounded-xl overflow-hidden">
                    <table className="w-full text-left border-collapse">
                      <thead>
                        <tr className="bg-[#F8FAFC] border-b border-[#E2E8F0] text-[10px] uppercase text-[#64748B]">
                          <th className="py-2 px-3">Charge ID</th>
                          <th className="py-2 px-3">Amount</th>
                          <th className="py-2 px-3">Refunded</th>
                          <th className="py-2 px-3">Status</th>
                          <th className="py-2 px-3">Date</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-[#E2E8F0] font-mono text-[11px]">
                        {data.payments.map((p) => (
                          <tr key={p.id}>
                            <td className="py-2 px-3 truncate max-w-[160px]">{p.id}</td>
                            <td className="py-2 px-3 font-semibold">
                              ${(p.amount_cents / 100).toFixed(2)} {p.currency}
                            </td>
                            <td className="py-2 px-3 text-amber-700">
                              ${(p.refunded_cents / 100).toFixed(2)}
                            </td>
                            <td className="py-2 px-3 font-sans">
                              <span className="px-2 py-0.5 rounded-full bg-slate-100 text-[#111827] text-[10px] font-semibold">
                                {p.disputed ? "disputed" : p.status}
                              </span>
                            </td>
                            <td className="py-2 px-3 text-[#64748B]">
                              {p.created ? new Date(p.created * 1000).toLocaleDateString() : "—"}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </div>

              <div className="space-y-2">
                <div className="flex items-center gap-2">
                  <Ticket className="h-4 w-4 text-emerald-600" />
                  <h4 className="font-semibold text-[#111827] uppercase tracking-wider text-[11px]">
                    Support Tickets ({data.tickets?.length || 0})
                  </h4>
                </div>
                {(!data.tickets || data.tickets.length === 0) ? (
                  <p className="text-[#64748B] italic p-3 rounded-xl border border-[#E2E8F0] bg-[#F8FAFC]">
                    No support tickets recorded for this customer.
                  </p>
                ) : (
                  <div className="space-y-2">
                    {data.tickets.map((t) => (
                      <div
                        key={t.id}
                        className="p-3 rounded-xl border border-[#E2E8F0] bg-[#F8FAFC] flex items-center justify-between gap-3"
                      >
                        <div className="min-w-0">
                          <div className="flex items-center gap-2 flex-wrap">
                            <span className="font-mono font-bold text-[#111827]">#{t.id}</span>
                            <StatusBadge status={t.status} />
                            <span className="text-[11px] text-[#64748B] capitalize">
                              {(t.use_case || t.source || "chat").replaceAll("_", " ")}
                            </span>
                          </div>
                          {t.last_message && (
                            <p className="text-[11px] text-[#64748B] truncate mt-1">{t.last_message}</p>
                          )}
                        </div>
                        {onSelectTicket && (
                          <button
                            type="button"
                            onClick={() => {
                              onClose();
                              onSelectTicket(t.id);
                            }}
                            className="px-2.5 py-1 rounded-lg bg-white border border-[#E2E8F0] hover:border-[#635BFF] text-[#635BFF] font-semibold shrink-0 cursor-pointer"
                          >
                            Open
                          </button>
                        )}
                      </div>
                    ))}
                  </div>
                )}
              </div>
            </>
          )}
        </div>
      </div>
    </div>,
    document.body
  );
}
