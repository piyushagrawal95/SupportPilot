import React, { createContext, useContext, useState, useEffect } from "react";
import { api, getToken, setToken } from "../api";
import { useIdleLogout } from "../hooks/useIdleLogout";

const AuthContext = createContext(null);

export function AuthProvider({ children }) {
  const [user, setUser] = useState(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    async function loadUser() {
      const token = getToken();
      if (!token) {
        setLoading(false);
        return;
      }
      try {
        const me = await api.getMe();
        setUser(me);
      } catch {
        setToken(null);
        setUser(null);
      } finally {
        setLoading(false);
      }
    }

    loadUser();

    const handleExpired = () => {
      setUser(null);
    };
    window.addEventListener("supportpilot_auth_expired", handleExpired);
    return () => window.removeEventListener("supportpilot_auth_expired", handleExpired);
  }, []);

  const login = async (email, password) => {
    const res = await api.login(email, password);
    if (res.mfa_required) {
      return { mfaRequired: true, mfaToken: res.mfa_token, user: res.user };
    }
    localStorage.setItem("last_activity_at", String(Date.now()));
    setToken(res.token);
    setUser(res.user);
    return res.user;
  };

  const verifyMfaLogin = async (mfaToken, code) => {
    const res = await api.verifyMfaLogin(mfaToken, code);
    localStorage.setItem("last_activity_at", String(Date.now()));
    setToken(res.token);
    setUser(res.user);
    return res.user;
  };

  const refreshUser = async () => {
    const me = await api.getMe();
    setUser(me);
    return me;
  };

  const registerAdmin = async (name, email, password) => {
    const res = await api.registerAdmin(name, email, password);
    localStorage.setItem("last_activity_at",String(Date.now()))
    setToken(res.token);
    setUser(res.user);
    return res.user;
  };

  const registerStaff = async (name, email, password) => {
    const res = await api.registerStaff(name, email, password);
    localStorage.setItem("last_activity_at", String(Date.now()));
    setToken(res.token);
    setUser(res.user);
    return res.user;
  };

  const logout = () => {
    api.logout().catch(() => {});
    localStorage.removeItem("last_activity_at");
    setToken(null);
    setUser(null);
  };

  const logoutAll = async () => {
    await api.logoutAll().catch(() => {});
    localStorage.removeItem("last_activity_at");
    setToken(null);
    setUser(null);
  };

  useIdleLogout(!!user,logout);

  const updateAvailability = async (newAvailability) => {
    await api.setAvailability(newAvailability);
    setUser((prev) => (prev ? { ...prev, availability: newAvailability } : null));
  };

  const isRole = (...roles) => {
    if (!user) return false;
    return roles.includes(user.role);
  };

  return (
    <AuthContext.Provider
      value={{
        user,
        loading,
        login,
        verifyMfaLogin,
        refreshUser,
        registerAdmin,
        registerStaff,
        logout,
        logoutAll,
        updateAvailability,
        isRole,
        isAdmin: user?.role === "admin",
        isApprover: user?.role === "approver" || user?.role === "admin",
        isAgent: user?.role === "agent" || user?.role === "admin",
        isViewer: user?.role === "viewer",
      }}
    >
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth() {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used within an AuthProvider");
  return ctx;
}
