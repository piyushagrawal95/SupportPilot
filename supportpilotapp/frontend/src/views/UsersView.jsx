import React, { useState, useEffect } from "react";
import { createPortal } from "react-dom";
import {
  Users,
  Shield,
  Headphones,
  CheckCircle,
  XCircle,
  Search,
  UserCheck,
  Trash2,
  AlertCircle,
  ArrowUpRight,
  Plus,
  RefreshCw,
} from "lucide-react";
import { api } from "../api";
import { useAuth } from "../context/AuthContext";
import CustomerDetailModal from "../components/CustomerDetailModal";
import PasswordChecklist from "../components/PasswordChecklist";
import PasswordInput from "../components/PasswordInput";
import { checkPasswordRules, PASSWORD_POLICY_MESSAGE } from "../utils/passwordRules";
import { Spinner, LoadingState } from "../components/ui";

export default function UsersView({ onSelectTicket }) {
  const { user } = useAuth();
  const [data, setData] = useState({ staff: [], role_requests: [], customers: [] });
  const [loading, setLoading] = useState(true);
  const [activeTab, setActiveTab] = useState("staff"); // "staff" | "customers"
  const [search, setSearch] = useState("");
  const [busyAction, setBusyAction] = useState(null);
  const [msg, setMsg] = useState(null);
  const [selectedCustomerId, setSelectedCustomerId] = useState(null);

  // Add staff modal state
  const [addModalOpen, setAddModalOpen] = useState(false);
  const [addingStaff, setAddingStaff] = useState(false);
  const [newName, setNewName] = useState("");
  const [newEmail, setNewEmail] = useState("");
  const [newRole, setNewRole] = useState("agent");
  const [newPassword, setNewPassword] = useState("");

  // Staff invitation modal state (QA-014)
  const [invitations, setInvitations] = useState([]);
  const [inviteModalOpen, setInviteModalOpen] = useState(false);
  const [inviting, setInviting] = useState(false);
  const [inviteEmail, setInviteEmail] = useState("");
  const [inviteRole, setInviteRole] = useState("agent");
  const [createdInviteUrl, setCreatedInviteUrl] = useState("");

  const loadData = async (query = "") => {
    setLoading(true);
    try {
      const [res, invRes] = await Promise.all([
        api.getUsersOverview(query),
        api.getStaffInvitations().catch(() => ({ invitations: [] })),
      ]);
      setData(res);
      setInvitations(invRes.invitations || []);
    } catch (err) {
      setMsg({ type: "error", text: err.message || "Failed to load users data" });
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadData(search);
  }, []);

  const handleSearchSubmit = (e) => {
    e.preventDefault();
    loadData(search);
  };

  const handleDecideRole = async (requestId, decision) => {
    setBusyAction(`role-${requestId}`);
    try {
      await api.decideRoleRequest(requestId, decision);
      setMsg({ type: "success", text: `Role request ${decision} successfully!` });
      await loadData(search);
    } catch (err) {
      setMsg({ type: "error", text: err.message || `Failed to ${decision} request` });
    } finally {
      setBusyAction(null);
    }
  };

  const handleRoleChange = async (userId, role) => {
    setBusyAction(`change-${userId}`);
    try {
      await api.updateStaffRole(userId, role);
      setMsg({ type: "success", text: `Staff role updated to ${role}!` });
      await loadData(search);
    } catch (err) {
      setMsg({ type: "error", text: err.message || "Failed to update role" });
    } finally {
      setBusyAction(null);
    }
  };

  const handleDeleteStaff = async (userId, name) => {
    if (!window.confirm(`Are you sure you want to remove ${name} from the staff team?`)) return;
    setBusyAction(`del-${userId}`);
    try {
      await api.deleteStaffUser(userId);
      setMsg({ type: "success", text: `${name} has been removed from staff.` });
      await loadData(search);
    } catch (err) {
      setMsg({ type: "error", text: err.message || "Failed to delete staff" });
    } finally {
      setBusyAction(null);
    }
  };

  const handleDeleteCustomer = async (customerId, email) => {
    if (
      !window.confirm(
        `Permanently remove ${email || "this customer"}? This deletes their CloudNotes login (when Supabase Admin is configured) and SupportPilot customer record while preserving historical ticket logs.`
      )
    ) {
      return;
    }
    setBusyAction(`del-cust-${customerId}`);
    try {
      const res = await api.deleteCustomer(customerId);
      if (res?.warning) {
        setMsg({ type: "warning", text: res.warning });
      } else {
        setMsg({
          type: "success",
          text: `${email || "Customer"} and their CloudNotes login have been removed.`,
        });
      }
      await loadData(search);
    } catch (err) {
      setMsg({ type: "error", text: err.message || "Failed to delete customer" });
    } finally {
      setBusyAction(null);
    }
  };

  const handleAddStaffSubmit = async (e) => {
    e.preventDefault();
    if (addingStaff) return;
    if (!checkPasswordRules(newPassword).isValid) {
      alert(PASSWORD_POLICY_MESSAGE);
      return;
    }
    setAddingStaff(true);
    try {
      await api.addTeamMember({
        name: newName,
        email: newEmail,
        role: newRole,
        password: newPassword,
      });
      setAddModalOpen(false);
      setNewName("");
      setNewEmail("");
      setNewRole("agent");
      setNewPassword("");
      setMsg({ type: "success", text: "New staff member added successfully!" });
      await loadData(search);
    } catch (err) {
      alert(err.message || "Could not add staff member");
    } finally {
      setAddingStaff(false);
    }
  };

  const handleCreateInvitation = async (e) => {
    e.preventDefault();
    if (inviting) return;
    setInviting(true);
    setCreatedInviteUrl("");
    try {
      const res = await api.createStaffInvitation(inviteEmail.trim(), inviteRole, 48);
      setCreatedInviteUrl(res.invite_url || "");
      setMsg({ type: "success", text: `Single-use ${inviteRole} invitation created for ${inviteEmail.trim()}.` });
      setInviteEmail("");
      await loadData(search);
    } catch (err) {
      setMsg({ type: "error", text: err.message || "Could not create staff invitation" });
    } finally {
      setInviting(false);
    }
  };

  const handleRevokeInvitation = async (invId) => {
    setBusyAction(`rev-${invId}`);
    try {
      await api.revokeStaffInvitation(invId);
      setMsg({ type: "success", text: "Invitation revoked." });
      await loadData(search);
    } catch (err) {
      setMsg({ type: "error", text: err.message || "Could not revoke invitation" });
    } finally {
      setBusyAction(null);
    }
  };

  return (
    <div className="p-6 max-w-7xl mx-auto space-y-5">
      {/* Header */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
        <div>
          <h1 className="text-xl font-bold text-slate-800 flex items-center gap-2">
            <Users className="h-6 w-6 text-blue-600" />
            <span>Users & Staff Operations</span>
          </h1>
          <p className="text-xs text-slate-500 mt-1">
            SuperAdmin control plane: Review team roles, approve upgrade requests, and inspect registered CloudNotes customers.
          </p>
        </div>
        <div className="flex items-center gap-2">
          <button
            onClick={() => loadData(search)}
            className="p-2 rounded-xl bg-white border border-[#E2E8F0] text-slate-600 hover:text-slate-900 hover:bg-blue-50 transition shadow-sm"
            title="Refresh"
          >
            <RefreshCw className="h-4 w-4" />
          </button>
          <button
            onClick={() => {
              setCreatedInviteUrl("");
              setInviteModalOpen(true);
            }}
            className="px-3.5 py-2 rounded-xl bg-white border border-[#E2E8F0] hover:bg-slate-50 font-semibold text-[#111827] text-xs flex items-center gap-1.5 transition shadow-sm cursor-pointer"
          >
            <Shield className="h-4 w-4 text-[#635BFF]" />
            <span>Invite Staff</span>
          </button>
          <button
            onClick={() => setAddModalOpen(true)}
            className="px-3.5 py-2 rounded-xl bg-gradient-to-r bg-[#635BFF] hover:bg-[#5248F5] font-semibold text-white text-xs flex items-center gap-1.5 transition shadow-sm cursor-pointer"
          >
            <Plus className="h-4 w-4" />
            <span>Add Staff Member</span>
          </button>
        </div>
      </div>

      {msg && (
        <div
          className={`p-3 rounded-xl border text-xs font-medium flex items-center justify-between ${
            msg.type === "success"
              ? "bg-emerald-50 border-emerald-200 text-emerald-800"
              : msg.type === "warning"
              ? "bg-amber-50 border-amber-200 text-amber-900"
              : "bg-rose-50 border-rose-200 text-rose-800"
          }`}
        >
          <span>{msg.text}</span>
          <button onClick={() => setMsg(null)} className="text-xs opacity-70 hover:opacity-100">
            Dismiss
          </button>
        </div>
      )}

      {/* Pending Role Upgrade Requests Section (Always Visible - QA-013) */}
      <div className={`border rounded-2xl p-4 space-y-3 ${
        data.role_requests && data.role_requests.length > 0
          ? "bg-amber-50/90 border-amber-200"
          : "bg-white border-[#E2E8F0]"
      }`}>
        <div className="flex items-center justify-between gap-2">
          <div className={`flex items-center gap-2 font-semibold text-xs uppercase tracking-wider ${
            data.role_requests && data.role_requests.length > 0 ? "text-amber-800" : "text-[#64748B]"
          }`}>
            <AlertCircle className={`h-4 w-4 ${data.role_requests && data.role_requests.length > 0 ? "text-amber-600" : "text-[#64748B]"}`} />
            <span>Pending Staff Role Upgrade Requests ({data.role_requests?.length || 0})</span>
          </div>
        </div>
        {!data.role_requests || data.role_requests.length === 0 ? (
          <p className="text-xs text-[#64748B]">No pending staff role upgrade requests.</p>
        ) : (
          <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
            {data.role_requests.map((req) => (
              <div
                key={req.id}
                className="p-3.5 rounded-xl bg-white border border-amber-200 flex flex-col justify-between gap-3"
              >
                <div>
                  <div className="flex items-center justify-between mb-1">
                    <span className="text-xs font-semibold text-[#111827]">{req.staff_name}</span>
                    <span className="text-[10px] font-mono uppercase px-2 py-0.5 rounded-full bg-slate-100 text-[#64748B] border border-[#E2E8F0]">
                      Current: {req.current_role}
                    </span>
                  </div>
                  <div className="text-xs text-[#64748B] mb-2">{req.staff_email}</div>
                  <div className="text-xs text-amber-900 bg-amber-50 p-2.5 rounded-lg border border-amber-200/80">
                    <span className="font-semibold text-[#111827]">Requested Role:</span>{" "}
                    <span className="uppercase font-bold text-amber-800">{req.requested_role}</span>
                    {req.reason && <p className="text-[11px] text-[#64748B] mt-1 italic">"{req.reason}"</p>}
                  </div>
                </div>

                <div className="flex items-center gap-2 justify-end pt-1">
                  <button
                    type="button"
                    disabled={busyAction === `role-${req.id}`}
                    onClick={() => handleDecideRole(req.id, "rejected")}
                    className="px-3 py-1.5 rounded-xl bg-white hover:bg-slate-50 border border-[#E2E8F0] text-xs font-semibold text-[#111827] transition disabled:opacity-50 cursor-pointer"
                  >
                    Decline
                  </button>
                  <button
                    type="button"
                    disabled={busyAction === `role-${req.id}`}
                    onClick={() => handleDecideRole(req.id, "approved")}
                    className="px-3.5 py-1.5 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-xs font-semibold text-white transition disabled:opacity-50 cursor-pointer"
                  >
                    Approve Upgrade
                  </button>
                </div>
              </div>
            ))}
          </div>
        )}
      </div>

      {/* Tabs */}
      <div className="flex bg-[#F8FAFC] p-1 rounded-xl border border-[#E2E8F0] max-w-md text-xs font-semibold">
        <button
          type="button"
          onClick={() => setActiveTab("staff")}
          className={`flex-1 py-1.5 rounded-lg transition text-center flex items-center justify-center gap-2 cursor-pointer ${
            activeTab === "staff"
              ? "bg-white text-[#635BFF] shadow-xs"
              : "text-[#64748B] hover:text-[#111827]"
          }`}
        >
          <Shield className="h-3.5 w-3.5" />
          <span>Staff Team ({data.staff?.length || 0})</span>
        </button>
        <button
          type="button"
          onClick={() => setActiveTab("customers")}
          className={`flex-1 py-1.5 rounded-lg transition text-center flex items-center justify-center gap-2 cursor-pointer ${
            activeTab === "customers"
              ? "bg-white text-[#635BFF] shadow-xs"
              : "text-[#64748B] hover:text-[#111827]"
          }`}
        >
          <Headphones className="h-3.5 w-3.5" />
          <span>CloudNotes Users ({data.customers?.length || 0})</span>
        </button>
      </div>

      {/* Content based on Active Tab */}
      {loading ? (
        <div className="bg-white border border-[#E2E8F0] rounded-2xl shadow-[0_1px_2px_rgba(15,23,42,0.04)]">
          <LoadingState message="Loading users & staff — please wait a moment…" />
        </div>
      ) : activeTab === "staff" ? (
        <div className="bg-white border border-[#E2E8F0] rounded-2xl shadow-[0_1px_2px_rgba(15,23,42,0.04)] overflow-hidden">
          <div className="overflow-x-auto">
            <table className="w-full text-left border-collapse text-xs">
              <thead>
                <tr className="border-b border-[#E2E8F0] bg-[#F8FAFC] text-[#64748B] uppercase text-[10px]">
                  <th className="py-3 px-4">Staff Member</th>
                  <th className="py-3 px-4">Assigned Role</th>
                  <th className="py-3 px-4">Availability</th>
                  <th className="py-3 px-4">Last Seen</th>
                  <th className="py-3 px-4 text-right">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[#E2E8F0]">
                {data.staff?.map((m) => (
                  <tr key={m.id} className="hover:bg-[#F8FAFC] transition">
                    <td className="py-3 px-4">
                      <div className="font-semibold text-[#111827]">{m.name}</div>
                      <div className="text-xs text-[#64748B]">{m.email}</div>
                    </td>
                    <td className="py-3 px-4">
                      {user?.id === m.id ? (
                        <span className="px-2.5 py-1 rounded-full bg-indigo-50 text-[#635BFF] font-semibold uppercase text-[10px] border border-indigo-200">
                          {m.role} (You)
                        </span>
                      ) : (
                        <select
                          value={m.role}
                          disabled={busyAction === `change-${m.id}`}
                          onChange={(e) => handleRoleChange(m.id, e.target.value)}
                          className="bg-white border border-[#E2E8F0] rounded-xl px-2.5 py-1 text-xs font-semibold text-[#111827] focus:outline-none focus:border-[#635BFF] capitalize"
                        >
                          <option value="agent">Agent (Support)</option>
                          <option value="approver">Approver (Finance)</option>
                          <option value="admin">Admin (Manager)</option>
                          <option value="viewer">Viewer (Compliance)</option>
                        </select>
                      )}
                    </td>
                    <td className="py-3 px-4">
                      <span
                        className={`text-[10px] px-2.5 py-0.5 rounded-full font-semibold uppercase border ${
                          m.availability === "available"
                            ? "bg-emerald-50 text-emerald-700 border-emerald-200"
                            : "bg-slate-100 text-[#64748B] border-[#E2E8F0]"
                        }`}
                      >
                        {m.availability}
                      </span>
                    </td>
                    <td className="py-3 px-4 text-[#64748B] font-mono text-[11px]">
                      {m.last_seen_at ? new Date(m.last_seen_at).toLocaleTimeString() : "Never"}
                    </td>
                    <td className="py-3 px-4 text-right">
                      {user?.id !== m.id && (
                        <button
                          type="button"
                          onClick={() => handleDeleteStaff(m.id, m.name)}
                          disabled={busyAction === `del-${m.id}`}
                          className="p-1.5 rounded-lg text-rose-600 hover:text-rose-700 hover:bg-rose-50 transition inline-flex items-center gap-1 cursor-pointer"
                          title="Remove member"
                        >
                          <Trash2 className="h-3.5 w-3.5" />
                          <span className="text-[11px]">Remove</span>
                        </button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      ) : (
        <div className="space-y-4">
          <form onSubmit={handleSearchSubmit} className="flex gap-2 max-w-md">
            <div className="relative flex-1">
              <Search className="absolute left-3 top-2.5 h-4 w-4 text-[#64748B]" />
              <input
                type="text"
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                placeholder="Search customers by email or stripe ID…"
                className="w-full bg-white border border-[#E2E8F0] rounded-xl pl-9 pr-3.5 py-2 text-xs text-[#111827] placeholder-[#64748B] focus:outline-none focus:border-[#635BFF]"
              />
            </div>
            <button
              type="submit"
              className="px-4 py-2 bg-white hover:bg-slate-50 border border-[#E2E8F0] text-[#111827] rounded-xl text-xs font-semibold transition cursor-pointer"
            >
              Search
            </button>
          </form>

          <div className="bg-white border border-[#E2E8F0] rounded-2xl shadow-[0_1px_2px_rgba(15,23,42,0.04)] overflow-hidden">
            <div className="overflow-x-auto">
              <table className="w-full text-left border-collapse text-xs">
                <thead>
                  <tr className="border-b border-[#E2E8F0] bg-[#F8FAFC] text-[#64748B] uppercase text-[10px]">
                    <th className="py-3 px-4">Customer Email</th>
                    <th className="py-3 px-4">Stripe Customer ID</th>
                    <th className="py-3 px-4">Registered Date</th>
                    <th className="py-3 px-4 text-center">Support Tickets</th>
                    <th className="py-3 px-4 text-right">Actions</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[#E2E8F0] font-mono">
                  {data.customers?.length === 0 ? (
                    <tr>
                      <td colSpan={5} className="py-8 text-center text-[#64748B] font-sans">
                        No customer accounts found matching your search.
                      </td>
                    </tr>
                  ) : (
                    data.customers?.map((c) => (
                      <tr key={c.id} className="hover:bg-[#F8FAFC] transition">
                        <td className="py-3 px-4 text-[#111827] font-sans font-semibold">{c.email}</td>
                        <td className="py-3 px-4 text-[#64748B]">
                          {c.stripe_customer_id ? (
                            <span className="px-2 py-0.5 rounded-full bg-amber-50 text-amber-800 border border-amber-200 text-[11px]">
                              {c.stripe_customer_id}
                            </span>
                          ) : (
                            <span className="text-[#64748B]">None</span>
                          )}
                        </td>
                        <td className="py-3 px-4 text-[#64748B] text-[11px]">
                          {new Date(c.created_at).toLocaleDateString()}
                        </td>
                        <td className="py-3 px-4 text-center font-bold text-[#635BFF]">
                          {c.ticket_count || 0}
                        </td>
                        <td className="py-3 px-4 text-right font-sans">
                          <div className="inline-flex items-center gap-1.5">
                            <button
                              type="button"
                              onClick={() => setSelectedCustomerId(c.id)}
                              className="px-2.5 py-1 rounded-lg border border-[#E2E8F0] bg-white hover:border-[#635BFF] text-[#635BFF] text-[11px] font-semibold transition cursor-pointer"
                            >
                              Details
                            </button>
                            <button
                              type="button"
                              onClick={() => handleDeleteCustomer(c.id, c.email)}
                              disabled={busyAction === `del-cust-${c.id}`}
                              className="p-1.5 rounded-lg text-rose-600 hover:text-rose-700 hover:bg-rose-50 transition inline-flex items-center gap-1 cursor-pointer disabled:opacity-50"
                              title="Remove customer"
                            >
                              <Trash2 className="h-3.5 w-3.5" />
                              <span className="text-[11px]">Remove</span>
                            </button>
                          </div>
                        </td>
                      </tr>
                    ))
                  )}
                </tbody>
              </table>
            </div>
          </div>
        </div>
      )}

      {/* Add Staff Modal */}
      {addModalOpen &&
        createPortal(
          <div className="fixed inset-0 z-[9999] bg-slate-950/50 backdrop-blur-[2px] flex items-center justify-center p-4">
            <div className="bg-white border border-[#E2E8F0] rounded-2xl max-w-md w-full p-6 shadow-2xl text-[#111827]">
              <h3 className="text-base font-bold text-[#111827] mb-1">Add Staff Member</h3>
              <p className="text-xs text-[#64748B] mb-4">
                Create a new operational staff user with assigned role and credentials.
              </p>
              <form onSubmit={handleAddStaffSubmit} className="space-y-4 text-xs">
                <div>
                  <label className="block text-[#111827] font-medium mb-1">Full Name</label>
                  <input
                    type="text"
                    required
                    value={newName}
                    onChange={(e) => setNewName(e.target.value)}
                    placeholder="e.g. Priya Patel"
                    className="w-full bg-[#F8FAFC] border border-[#E2E8F0] rounded-xl px-3 py-2 text-[#111827] focus:outline-none focus:border-[#635BFF] focus:bg-white"
                  />
                </div>

                <div>
                  <label className="block text-[#111827] font-medium mb-1">Work Email</label>
                  <input
                    type="email"
                    required
                    value={newEmail}
                    onChange={(e) => setNewEmail(e.target.value)}
                    placeholder="priya@company.com"
                    className="w-full bg-[#F8FAFC] border border-[#E2E8F0] rounded-xl px-3 py-2 text-[#111827] focus:outline-none focus:border-[#635BFF] focus:bg-white"
                  />
                </div>

                <div>
                  <label className="block text-[#111827] font-medium mb-1">Assign Role</label>
                  <select
                    value={newRole}
                    onChange={(e) => setNewRole(e.target.value)}
                    className="w-full bg-[#F8FAFC] border border-[#E2E8F0] rounded-xl px-3 py-2 text-[#111827] focus:outline-none focus:border-[#635BFF] focus:bg-white capitalize"
                  >
                    <option value="agent">Support Agent (Live chats & tickets)</option>
                    <option value="approver">Finance Approver (Refunds & cancellations)</option>
                    <option value="admin">Administrator (Full control)</option>
                    <option value="viewer">Viewer (Compliance Audit)</option>
                  </select>
                </div>

                <div>
                  <label className="block text-[#111827] font-medium mb-1">Initial Password</label>
                  <PasswordInput
                    required
                    minLength={8}
                    value={newPassword}
                    onChange={(e) => setNewPassword(e.target.value)}
                    placeholder="••••••••"
                    className="w-full bg-[#F8FAFC] border border-[#E2E8F0] rounded-xl py-2 text-[#111827] focus:outline-none focus:border-[#635BFF] focus:bg-white"
                  />
                  <PasswordChecklist password={newPassword} />
                </div>

                <div className="flex justify-end gap-2 pt-2">
                  <button
                    type="button"
                    onClick={() => setAddModalOpen(false)}
                    className="px-4 py-2 rounded-xl text-[#64748B] hover:text-[#111827] cursor-pointer"
                  >
                    Cancel
                  </button>
                  <button
                    type="submit"
                    disabled={addingStaff}
                    className="px-4 py-2 bg-[#635BFF] hover:bg-[#5248F5] rounded-xl font-semibold text-white cursor-pointer disabled:opacity-60 inline-flex items-center gap-1.5"
                  >
                    {addingStaff && <Spinner size="xs" className="text-white" />}
                    <span>{addingStaff ? "Please wait…" : "Create Staff Account"}</span>
                  </button>
                </div>
              </form>
            </div>
          </div>,
          document.body
        )}

      {/* Invite Staff Modal (QA-014) */}
      {inviteModalOpen &&
        createPortal(
          <div className="fixed inset-0 z-[9999] bg-slate-950/50 backdrop-blur-[2px] flex items-center justify-center p-4">
            <div className="bg-white border border-[#E2E8F0] rounded-2xl max-w-lg w-full p-6 shadow-2xl text-[#111827] space-y-4">
              <div>
                <h3 className="text-base font-bold text-[#111827]">Invite Staff Member</h3>
                <p className="text-xs text-[#64748B] mt-0.5">
                  Issues a single-use, 48-hour expiring invitation link bound to the target email and role.
                </p>
              </div>
              <form onSubmit={handleCreateInvitation} className="space-y-3 text-xs">
                <div>
                  <label className="block text-[#111827] font-medium mb-1">Work Email</label>
                  <input
                    type="email"
                    required
                    value={inviteEmail}
                    onChange={(e) => setInviteEmail(e.target.value)}
                    placeholder="staff@cloudnotes.com"
                    className="w-full bg-[#F8FAFC] border border-[#E2E8F0] rounded-xl px-3 py-2 text-[#111827] focus:outline-none focus:border-[#635BFF] focus:bg-white"
                  />
                </div>
                <div>
                  <label className="block text-[#111827] font-medium mb-1">Assigned Role</label>
                  <select
                    value={inviteRole}
                    onChange={(e) => setInviteRole(e.target.value)}
                    className="w-full bg-[#F8FAFC] border border-[#E2E8F0] rounded-xl px-3 py-2 text-[#111827] focus:outline-none focus:border-[#635BFF] focus:bg-white"
                  >
                    <option value="agent">Support Agent</option>
                    <option value="approver">Finance Approver</option>
                    <option value="viewer">Viewer (Compliance Audit)</option>
                    <option value="admin">Administrator</option>
                  </select>
                </div>
                {createdInviteUrl && (
                  <div className="p-3 rounded-xl bg-emerald-50 border border-emerald-200 text-emerald-900 space-y-1">
                    <div className="font-semibold">Single-Use Invitation Link Generated:</div>
                    <div className="font-mono text-[11px] break-all select-all">{createdInviteUrl}</div>
                  </div>
                )}
                <div className="flex justify-end gap-2 pt-1">
                  <button
                    type="button"
                    onClick={() => setInviteModalOpen(false)}
                    className="px-4 py-2 rounded-xl text-[#64748B] hover:text-[#111827] cursor-pointer"
                  >
                    Close
                  </button>
                  <button
                    type="submit"
                    disabled={inviting}
                    className="px-4 py-2 bg-[#635BFF] hover:bg-[#5248F5] rounded-xl font-semibold text-white cursor-pointer disabled:opacity-60"
                  >
                    {inviting ? "Creating…" : "Send Invitation"}
                  </button>
                </div>
              </form>
              {invitations.length > 0 && (
                <div className="border-t border-[#E2E8F0] pt-3 max-h-44 overflow-y-auto space-y-2 text-xs">
                  <div className="font-semibold text-[#64748B] uppercase text-[10px]">Recent Invitations</div>
                  {invitations.slice(0, 8).map((inv) => {
                    const st = inv.used_at ? "Used" : inv.revoked_at ? "Revoked" : new Date(inv.expires_at) < new Date() ? "Expired" : "Active";
                    return (
                      <div key={inv.id} className="flex items-center justify-between gap-2 bg-[#F8FAFC] px-3 py-2 rounded-lg border border-[#E2E8F0]">
                        <div className="min-w-0">
                          <div className="font-semibold truncate">{inv.email} <span className="uppercase text-[10px] text-[#635BFF]">({inv.role})</span></div>
                          <div className="text-[11px] text-[#64748B]">Status: {st}</div>
                        </div>
                        {st === "Active" && (
                          <button
                            type="button"
                            disabled={busyAction === `rev-${inv.id}`}
                            onClick={() => handleRevokeInvitation(inv.id)}
                            className="px-2.5 py-1 rounded-lg text-rose-600 hover:bg-rose-50 border border-rose-200 font-semibold cursor-pointer"
                          >
                            Revoke
                          </button>
                        )}
                      </div>
                    );
                  })}
                </div>
              )}
            </div>
          </div>,
          document.body
        )}

      <CustomerDetailModal
        customerId={selectedCustomerId}
        onClose={() => setSelectedCustomerId(null)}
        onSelectTicket={onSelectTicket}
      />
    </div>
  );
}