import { createContext, useCallback, useContext, useEffect, useState } from "react";
import { api, clearImageCache } from "@/lib/api";
import { resetAllFilterCache } from "@/lib/filterStorage";

const Ctx = createContext(null);

export const UserProvider = ({ children }) => {
  const [user, setUser] = useState(null);
  const [loading, setLoading] = useState(true);

  const load = useCallback(async () => {
    try {
      const me = await api.get("/me");
      setUser(me.data);
    } catch {
      clearImageCache();
      resetAllFilterCache();
      setUser(null);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  useEffect(() => {
    const onUnauthorized = () => {
      resetAllFilterCache();
      setUser(null);
    };
    window.addEventListener("r39:unauthorized", onUnauthorized);
    return () => window.removeEventListener("r39:unauthorized", onUnauthorized);
  }, []);

  const login = async (mobile, password) => {
    resetAllFilterCache();
    const { data } = await api.post("/auth/login", { mobile, password });
    setUser(data.user);
    return data.user;
  };

  const logout = async () => {
    try {
      await api.post("/auth/logout");
    } catch {
      // Ignore if the session has already expired
    }
    clearImageCache();
    resetAllFilterCache();
    setUser(null);
  };

  const hasRole = (...roles) => !!user && roles.includes(user.role);

  return (
    <Ctx.Provider value={{ user, loading, login, logout, hasRole, reloadUser: load }}>
      {children}
    </Ctx.Provider>
  );
};

export const useUser = () => useContext(Ctx);
