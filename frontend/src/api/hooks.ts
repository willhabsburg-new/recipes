import { useQuery } from "@tanstack/react-query";

import { get } from "./client";
import type { AuthStatus, ModerationQueue, Tag, Units, User } from "./types";

export function useAuth() {
  return useQuery({ queryKey: ["auth"], queryFn: () => get<AuthStatus>("/auth/status"), staleTime: Infinity });
}

/** The signed-in user. Only use below the auth gate in App, where it is guaranteed. */
export function useMe(): User {
  const { data } = useAuth();
  return data!.user!;
}

/** Whether the signed-in user may upload pictures and files. */
export function useCanUpload(): boolean {
  const user = useAuth().data?.user;
  return Boolean(user && (user.can_upload || (user.is_admin && !user.needs_two_factor)));
}

/** Hidden and reported recipes and new ingredient names. Admins only. */
export function useModerationQueue(enabled: boolean) {
  return useQuery({ queryKey: ["moderation"], queryFn: () => get<ModerationQueue>("/admin/moderation"), enabled });
}

/** Whether the signed-in user can use admin features right now. */
export function useIsAdmin(): boolean {
  const user = useAuth().data?.user;
  return Boolean(user?.is_admin && !user.needs_two_factor);
}

export function useUnits() {
  return useQuery({ queryKey: ["units"], queryFn: () => get<Units>("/units"), staleTime: Infinity });
}

export function useTags() {
  return useQuery({ queryKey: ["tags"], queryFn: () => get<Tag[]>("/tags") });
}
