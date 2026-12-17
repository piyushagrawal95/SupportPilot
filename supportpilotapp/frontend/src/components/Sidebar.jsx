import React from "react";
import {
  LayoutDashboard,
  Inbox,
  Headphones,
  CheckCircle2,
  Users,
  ScrollText,
  TrendingUp,
  Settings,
  Shield,
  UserCheck,
  User,
  Eye,
  FlaskConical,
  BookOpen,
  PanelLeftClose,
  PanelLeftOpen,
  X,
} from "lucide-react";
import { useAuth } from "../context/AuthContext";

export default function Sidebar({
  activeTab,
  setActiveTab,
  openTicketsCount = 0,
  unreadTicketsCount = 0,
  liveQueueCount = 0,
  unreadLiveMessagesCount = 0,
  pendingApprovalsCount = 0,
  collapsed = false,
  onToggleCollapse,
  mobileOpen = false,
  onCloseMobile,
}) {
  const { user } = useAuth();

  const navGroups = [
    {
      label: "Operations",
      items: [
        { id: "overview", label: "Overview", icon: LayoutDashboard },
        {
          id: "tickets",
          label: "Tickets",
          icon: Inbox,
          badge: unreadTicketsCount > 0 ? unreadTicketsCount : openTicketsCount > 0 ? openTicketsCount : null,
          badgeStyle: unreadTicketsCount > 0 ? "bg-rose-500 text-white" : "bg-[#635BFF] text-white",
        },
        {
          id: "live",
          label: "Live Chats",
          icon: Headphones,
          badge: liveQueueCount > 0 ? liveQueueCount : unreadLiveMessagesCount > 0 ? unreadLiveMessagesCount : null,
          badgeStyle: liveQueueCount > 0 ? "bg-amber-500 text-[#111827]" : "bg-emerald-500 text-white",
        },
        {
          id: "approvals",
          label: "Approvals",
          icon: CheckCircle2,
          badge: pendingApprovalsCount > 0 ? pendingApprovalsCount : null,
          badgeStyle: "bg-amber-500 text-[#111827]",
          roles: ["admin", "approver"],
        },
      ],
    },
    {
      label: "Analytics & Audit",
      items: [
        { id: "activity", label: "Activity Log", icon: ScrollText },
        { id: "performance", label: "AI Performance", icon: TrendingUp },
        { id: "decision_log", label: "Decision Log", icon: BookOpen },
      ],
    },
    {
      label: "Administration",
      items: [
        { id: "users", label: "Users & Staff", icon: Users, adminOnly: true },
        { id: "tests", label: "Test Suite", icon: FlaskConical, adminOnly: true },
        { id: "settings", label: "Settings", icon: Settings, adminOnly: true },
      ],
    },
  ];

  const roleColors = {
    admin: "bg-[#635BFF]/20 text-indigo-300 border-[#635BFF]/40",
    agent: "bg-sky-500/15 text-sky-300 border-sky-500/30",
    approver: "bg-emerald-500/15 text-emerald-300 border-emerald-500/30",
    viewer: "bg-slate-700 text-slate-300 border-slate-600",
  };

  const roleIcons = {
    admin: Shield,
    agent: Headphones,
    approver: UserCheck,
    viewer: Eye,
  };

  const UserRoleIcon = user?.role ? roleIcons[user.role] || User : User;

  const handleSelect = (id) => {
    setActiveTab(id);
    onCloseMobile?.();
  };

  const content = (
    <aside
      className={`${
        collapsed ? "w-[72px]" : "w-64"
      } bg-[#111827] text-slate-200 border-r border-slate-800 flex flex-col h-full select-none shrink-0 transition-all duration-200`}
    >
      {/* Brand Header */}
      <div className="h-16 px-4 border-b border-slate-800 flex items-center justify-between gap-2">
        <div className="flex items-center gap-3 min-w-0">
          <div className="h-9 w-9 rounded-xl bg-[#635BFF] flex items-center justify-center shadow-sm shadow-[#635BFF]/40 shrink-0">
            <span className="font-bold text-white text-base">S</span>
          </div>
          {!collapsed && (
            <div className="min-w-0">
              <div className="flex items-center gap-1.5">
                <span className="font-bold text-sm tracking-tight text-white truncate">SupportPilot</span>
                <span className="text-[10px] px-1.5 py-0.5 rounded-md font-mono font-semibold bg-[#635BFF]/20 text-indigo-300 border border-[#635BFF]/30">
                  AI
                </span>
              </div>
              <p className="text-[11px] text-slate-400 truncate">Operations Center</p>
            </div>
          )}
        </div>

        {/* Desktop collapse toggle */}
        <button
          type="button"
          onClick={onToggleCollapse}
          title={collapsed ? "Expand sidebar" : "Collapse sidebar"}
          className="hidden lg:inline-flex p-1.5 rounded-lg text-slate-400 hover:text-white hover:bg-slate-800 transition shrink-0"
        >
          {collapsed ? <PanelLeftOpen className="h-4 w-4" /> : <PanelLeftClose className="h-4 w-4" />}
        </button>

        {/* Mobile close button */}
        <button
          type="button"
          onClick={onCloseMobile}
          aria-label="Close navigation"
          className="lg:hidden p-1.5 rounded-lg text-slate-400 hover:text-white hover:bg-slate-800 transition shrink-0"
        >
          <X className="h-4 w-4" />
        </button>
      </div>

      {/* Navigation Groups */}
      <nav className="flex-1 px-3 py-4 space-y-5 overflow-y-auto">
        {navGroups.map((group) => {
          const visibleItems = group.items.filter(
            (it) => (!it.adminOnly || user?.role === "admin") && (!it.roles || it.roles.includes(user?.role))
          );
          if (visibleItems.length === 0) return null;

          return (
            <div key={group.label} className="space-y-1">
              {!collapsed && (
                <p className="px-3 pb-1 text-[10px] font-semibold uppercase tracking-wider text-slate-500">
                  {group.label}
                </p>
              )}
              {visibleItems.map((item) => {
                const Icon = item.icon;
                const isActive = activeTab === item.id;
                return (
                  <button
                    key={item.id}
                    type="button"
                    onClick={() => handleSelect(item.id)}
                    title={collapsed ? item.label : undefined}
                    className={`w-full flex items-center ${
                      collapsed ? "justify-center px-2" : "justify-between px-3"
                    } py-2.5 rounded-xl text-xs font-medium transition-all duration-150 relative ${
                      isActive
                        ? "bg-[#635BFF] text-white font-semibold shadow-sm shadow-[#635BFF]/30"
                        : "text-slate-300 hover:text-white hover:bg-slate-800/80"
                    }`}
                  >
                    <div className="flex items-center gap-3 min-w-0">
                      <Icon className={`h-4 w-4 shrink-0 ${isActive ? "text-white" : "text-slate-400"}`} />
                      {!collapsed && <span className="truncate">{item.label}</span>}
                    </div>
                    {!collapsed && item.badge !== null && item.badge !== undefined && (
                      <span
                        className={`text-[10px] px-1.5 py-0.5 rounded-full font-bold leading-none ${
                          isActive ? "bg-white/20 text-white" : item.badgeStyle || "bg-[#635BFF] text-white"
                        }`}
                      >
                        {item.badge}
                      </span>
                    )}
                    {collapsed && item.badge !== null && item.badge !== undefined && (
                      <span className="absolute top-1.5 right-1.5 h-2 w-2 rounded-full bg-amber-400" />
                    )}
                  </button>
                );
              })}
            </div>
          );
        })}
      </nav>

      {/* User profile footer */}
      <div className="p-3 border-t border-slate-800 bg-slate-900/60">
        <div className={`flex items-center ${collapsed ? "justify-center" : "gap-2.5"} overflow-hidden`}>
          <div className="h-8 w-8 rounded-lg bg-[#635BFF]/20 border border-[#635BFF]/40 flex items-center justify-center shrink-0 text-indigo-300">
            <UserRoleIcon className="h-4 w-4" />
          </div>
          {!collapsed && (
            <div className="min-w-0 flex-1">
              <p className="text-xs font-semibold text-white truncate">{user?.name || user?.email}</p>
              <span
                className={`inline-block mt-0.5 text-[10px] px-1.5 py-0.5 rounded-md font-semibold uppercase border tracking-wider ${
                  roleColors[user?.role] || roleColors.viewer
                }`}
              >
                {user?.role}
              </span>
            </div>
          )}
        </div>
      </div>
    </aside>
  );

  return (
    <>
      {/* Desktop persistent sidebar */}
      <div className="hidden lg:block h-screen shrink-0 z-20">{content}</div>

      {/* Mobile slide-over drawer */}
      {mobileOpen && (
        <div className="fixed inset-0 z-50 lg:hidden flex">
          <div
            className="fixed inset-0 bg-slate-900/50 backdrop-blur-xs"
            onClick={onCloseMobile}
            aria-hidden="true"
          />
          <div className="relative z-10 h-full">{content}</div>
        </div>
      )}
    </>
  );
}
