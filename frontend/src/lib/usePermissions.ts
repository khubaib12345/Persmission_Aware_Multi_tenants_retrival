import { useAuth } from "./auth";

export function usePermissions() {
  const { can } = useAuth();
  return { can };
}
