import { useMutation, useQuery } from "@tanstack/react-query";

import { api } from "../api/client";
import type { User } from "../api/types";
import { ErrorNotice } from "../ui/ErrorNotice";

/** Dev "log in as" one of the seeded test identities (no production identity system). */
export function LoginScreen({ onLoggedIn }: { onLoggedIn: () => void }) {
  const users = useQuery({
    queryKey: ["users"],
    queryFn: () => api<User[]>("GET", "/api/auth/users"),
  });
  const login = useMutation({
    mutationFn: (userId: string) => api<User>("POST", "/api/auth/login", { user_id: userId }),
    onSuccess: onLoggedIn,
  });

  return (
    <section>
      <h2>Log in as</h2>
      <p>Test identities only; each sees the trips they belong to.</p>
      {users.isPending && <p>Loading…</p>}
      <ErrorNotice error={users.error ?? login.error} />
      <ul className="plain">
        {users.data?.map((u) => (
          <li key={u.id}>
            <button disabled={login.isPending} onClick={() => login.mutate(u.id)}>
              {u.display_name}
            </button>
          </li>
        ))}
      </ul>
    </section>
  );
}
