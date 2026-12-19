import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import { api } from "../api/client";
import type { Trip, User } from "../api/types";
import { ErrorNotice } from "../ui/ErrorNotice";

type Change = { userId: string; role: "editor" | "viewer" | null }; // null removes

/** Members and roles. Only the organizer gets controls; the server enforces it regardless. */
export function MembersTab({ trip }: { trip: Trip }) {
  const isOrganizer = trip.my_role === "organizer";
  const queryClient = useQueryClient();
  const users = useQuery({
    queryKey: ["users"],
    queryFn: () => api<User[]>("GET", "/api/auth/users"),
    enabled: isOrganizer,
  });
  const change = useMutation({
    mutationFn: async ({ userId, role }: Change): Promise<void> => {
      const path = `/api/trips/${trip.id}/members/${userId}`;
      await (role === null ? api("DELETE", path) : api("PUT", path, { role }));
    },
    onSettled: () => queryClient.invalidateQueries({ queryKey: ["trip", trip.id] }),
  });
  const [newUser, setNewUser] = useState("");
  const [newRole, setNewRole] = useState<"editor" | "viewer">("viewer");

  const memberIds = new Set(trip.members.map((m) => m.user.id));
  const candidates = users.data?.filter((u) => !memberIds.has(u.id)) ?? [];

  return (
    <section>
      <h3>Members</h3>
      <ErrorNotice error={change.error ?? users.error} />
      <ul className="plain">
        {trip.members.map(({ user, role }) => (
          <li key={user.id}>
            <span>{user.display_name}</span>{" "}
            {isOrganizer && role !== "organizer" ? (
              <>
                <select
                  aria-label={`Role of ${user.display_name}`}
                  value={role}
                  disabled={change.isPending}
                  onChange={(e) =>
                    change.mutate({ userId: user.id, role: e.target.value as "editor" | "viewer" })
                  }
                >
                  <option value="editor">editor</option>
                  <option value="viewer">viewer</option>
                </select>{" "}
                <button
                  disabled={change.isPending}
                  onClick={() => change.mutate({ userId: user.id, role: null })}
                >
                  Remove {user.display_name}
                </button>
              </>
            ) : (
              <span>· {role}</span>
            )}
          </li>
        ))}
      </ul>
      {isOrganizer && (
        <div className="row">
          <select
            aria-label="Add person"
            value={newUser}
            onChange={(e) => setNewUser(e.target.value)}
          >
            <option value="">add a person…</option>
            {candidates.map((u) => (
              <option key={u.id} value={u.id}>
                {u.display_name}
              </option>
            ))}
          </select>{" "}
          <select
            aria-label="New member role"
            value={newRole}
            onChange={(e) => setNewRole(e.target.value as "editor" | "viewer")}
          >
            <option value="viewer">viewer</option>
            <option value="editor">editor</option>
          </select>{" "}
          <button
            disabled={!newUser || change.isPending}
            onClick={() => change.mutate({ userId: newUser, role: newRole })}
          >
            Add
          </button>
        </div>
      )}
    </section>
  );
}
