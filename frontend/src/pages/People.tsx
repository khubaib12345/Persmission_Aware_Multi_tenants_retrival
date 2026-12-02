import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Plus, Search, ShieldCheck, UserPlus, Users } from "lucide-react";
import { useState } from "react";
import { ApiFailure, api, type Paged } from "../lib/api";
import { useAuth } from "../lib/auth";
import {
  Badge,
  EmptyState,
  ErrorBanner,
  Field,
  Loading,
  Modal,
  PageHeader,
  Pagination,
  Panel,
  formatDate,
  statusTone,
} from "../components/ui";

type UserSummary = {
  id: string;
  email: string;
  display_name: string;
  status: string;
  external_ref: string | null;
  is_platform_admin: boolean;
  last_login_at: string | null;
};

type UserDetail = UserSummary & {
  department: string | null;
  title: string | null;
  membership_status: string | null;
  roles: string[];
  groups: string[];
  permissions: string[];
  permission_version: number | null;
};

type Role = {
  id: string;
  name: string;
  description: string | null;
  is_system: boolean;
  permissions: string[];
};

type Permission = { code: string; description: string; category: string };
type Group = {
  id: string;
  name: string;
  description: string | null;
  member_count: number;
  external_ref: string | null;
};

export function PeoplePage() {
  const { can } = useAuth();
  const [tab, setTab] = useState<"users" | "roles" | "groups">("users");
  return (
    <div className="space-y-5">
      <PageHeader
        eyebrow="Identity & access"
        title="People, roles and groups"
        description="Membership, role assignment and group access are resolved from PostgreSQL on every request; client-supplied roles are never trusted."
      />
      <div className="flex gap-1 rounded-control border border-hairline bg-abyss/40 p-1">
        {(["users", "roles", "groups"] as const).map((value) => (
          <button
            key={value}
            onClick={() => setTab(value)}
            className={`flex-1 rounded-[6px] px-3 py-1.5 text-[12px] font-medium capitalize transition-colors ${
              tab === value ? "bg-white/[0.06] text-ink" : "text-ink-faint hover:text-ink-muted"
            }`}
          >
            {value}
          </button>
        ))}
      </div>
      {tab === "users" && <UsersTab canManage={can("users.manage")} canRoles={can("roles.manage")} />}
      {tab === "roles" && <RolesTab canManage={can("roles.manage")} />}
      {tab === "groups" && <GroupsTab canManage={can("roles.manage")} />}
    </div>
  );
}

function UsersTab({ canManage, canRoles }: { canManage: boolean; canRoles: boolean }) {
  const queryClient = useQueryClient();
  const [search, setSearch] = useState("");
  const [offset, setOffset] = useState(0);
  const [selected, setSelected] = useState<string | null>(null);
  const [createOpen, setCreateOpen] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const limit = 20;

  const users = useQuery({
    queryKey: ["users", search, offset],
    queryFn: () =>
      api.get<Paged<UserSummary>>(
        `/users?limit=${limit}&offset=${offset}${search ? `&search=${encodeURIComponent(search)}` : ""}`,
      ),
  });
  const detail = useQuery({
    queryKey: ["user", selected],
    queryFn: () => api.get<UserDetail>(`/users/${selected}`),
    enabled: Boolean(selected),
  });
  const roles = useQuery({ queryKey: ["roles"], queryFn: () => api.get<Role[]>("/roles") });

  const [roleSelection, setRoleSelection] = useState<string[] | null>(null);
  const saveRoles = useMutation({
    mutationFn: ({ id, names }: { id: string; names: string[] }) =>
      api.put<UserDetail>(`/users/${id}/roles`, { role_names: names }),
    onSuccess: (data) => {
      setRoleSelection(null);
      void queryClient.invalidateQueries({ queryKey: ["user", data.id] });
      void queryClient.invalidateQueries({ queryKey: ["users"] });
    },
    onError: (err) => setError(err instanceof ApiFailure ? err.error.message : "Role update failed."),
  });

  const setStatus = useMutation({
    mutationFn: ({ id, action }: { id: string; action: "suspend" | "activate" }) =>
      api.post<UserDetail>(`/users/${id}/${action}`),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["user", selected] });
      void queryClient.invalidateQueries({ queryKey: ["users"] });
    },
    onError: (err) => setError(err instanceof ApiFailure ? err.error.message : "Status change failed."),
  });

  return (
    <div className="space-y-3">
      {error && <ErrorBanner message={error} />}
      <Panel className="flex items-center gap-2 p-3">
        <div className="relative flex-1">
          <Search size={13} className="absolute left-2.5 top-1/2 -translate-y-1/2 text-ink-faint" />
          <input
            className="field py-1.5 pl-7 text-[12.5px]"
            placeholder="Search name or email"
            value={search}
            onChange={(event) => {
              setSearch(event.target.value);
              setOffset(0);
            }}
            aria-label="Search users"
          />
        </div>
        {canManage && (
          <button className="btn btn-primary" onClick={() => setCreateOpen(true)}>
            <UserPlus size={14} /> Add user
          </button>
        )}
      </Panel>

      <Panel className="overflow-hidden">
        {users.isLoading ? (
          <Loading />
        ) : users.data && users.data.items.length > 0 ? (
          <>
            <div className="overflow-x-auto">
              <table className="w-full min-w-[720px] text-left text-[12.5px]">
                <thead className="text-ink-faint">
                  <tr className="border-b border-hairline">
                    <th className="px-4 py-2.5 font-medium">Person</th>
                    <th className="px-3 py-2.5 font-medium">Status</th>
                    <th className="px-3 py-2.5 font-medium">External ref</th>
                    <th className="px-4 py-2.5 font-medium">Last login</th>
                  </tr>
                </thead>
                <tbody>
                  {users.data.items.map((user) => (
                    <tr
                      key={user.id}
                      onClick={() => {
                        setSelected(user.id);
                        setRoleSelection(null);
                      }}
                      className="row-hover cursor-pointer border-b border-hairline/60 last:border-0"
                    >
                      <td className="px-4 py-2.5">
                        <p className="font-medium text-ink">{user.display_name}</p>
                        <p className="text-[10.5px] text-ink-faint">{user.email}</p>
                      </td>
                      <td className="px-3 py-2.5">
                        <Badge tone={statusTone(user.status)}>{user.status}</Badge>
                      </td>
                      <td className="px-3 py-2.5 mono text-ink-faint">{user.external_ref ?? "—"}</td>
                      <td className="px-4 py-2.5 text-ink-faint">{formatDate(user.last_login_at)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <Pagination total={users.data.total} limit={limit} offset={offset} onChange={setOffset} />
          </>
        ) : (
          <EmptyState icon={Users} title="No users found" description="Adjust the search or invite a user." />
        )}
      </Panel>

      <Modal
        open={Boolean(selected)}
        onClose={() => setSelected(null)}
        title={detail.data?.display_name ?? "User"}
        description={detail.data?.email}
        footer={
          canManage && detail.data ? (
            detail.data.status === "ACTIVE" ? (
              <button
                className="btn btn-danger"
                onClick={() => setStatus.mutate({ id: detail.data!.id, action: "suspend" })}
                disabled={setStatus.isPending}
              >
                Suspend account
              </button>
            ) : (
              <button
                className="btn btn-primary"
                onClick={() => setStatus.mutate({ id: detail.data!.id, action: "activate" })}
                disabled={setStatus.isPending}
              >
                Activate account
              </button>
            )
          ) : null
        }
      >
        {detail.isLoading || !detail.data ? (
          <Loading />
        ) : (
          <div className="space-y-4">
            <div className="grid grid-cols-2 gap-2 text-[12px]">
              <Info label="Department" value={detail.data.department ?? "—"} />
              <Info label="Membership" value={detail.data.membership_status ?? "—"} />
              <Info label="Permission version" value={String(detail.data.permission_version ?? "—")} />
              <Info label="Groups" value={detail.data.groups.join(", ") || "—"} />
            </div>
            <div>
              <div className="mb-1.5 flex items-center justify-between">
                <p className="label">Effective permissions</p>
                <Badge tone="accent">{detail.data.permissions.length}</Badge>
              </div>
              <div className="flex flex-wrap gap-1">
                {detail.data.permissions.map((permission) => (
                  <span key={permission} className="mono rounded border border-hairline px-1.5 py-0.5 text-[10px] text-ink-muted">
                    {permission}
                  </span>
                ))}
              </div>
            </div>
            <div>
              <div className="mb-1.5 flex items-center justify-between">
                <p className="label flex items-center gap-1.5">
                  <ShieldCheck size={11} /> Roles
                </p>
                {canRoles && roleSelection === null && (
                  <button className="btn btn-ghost px-2 py-1 text-[11px]" onClick={() => setRoleSelection(detail.data!.roles)}>
                    Edit
                  </button>
                )}
              </div>
              {roleSelection === null ? (
                <div className="flex flex-wrap gap-1">
                  {detail.data.roles.length === 0 ? (
                    <span className="text-[12px] text-ink-faint">No roles assigned.</span>
                  ) : (
                    detail.data.roles.map((role) => (
                      <Badge key={role} tone="accent">
                        {role}
                      </Badge>
                    ))
                  )}
                </div>
              ) : (
                <div className="space-y-2">
                  <div className="flex flex-wrap gap-1.5">
                    {(roles.data ?? []).map((role) => {
                      const active = roleSelection.includes(role.name);
                      return (
                        <button
                          key={role.name}
                          aria-pressed={active}
                          onClick={() =>
                            setRoleSelection((previous) =>
                              previous?.includes(role.name)
                                ? previous.filter((item) => item !== role.name)
                                : [...(previous ?? []), role.name],
                            )
                          }
                          className={`rounded-full border px-2.5 py-1 text-[10.5px] font-medium ${
                            active ? "border-accent/40 bg-accent/10 text-accent" : "border-hairline text-ink-faint"
                          }`}
                        >
                          {role.name}
                        </button>
                      );
                    })}
                  </div>
                  <div className="flex justify-end gap-2">
                    <button className="btn btn-ghost" onClick={() => setRoleSelection(null)}>
                      Cancel
                    </button>
                    <button
                      className="btn btn-primary"
                      disabled={saveRoles.isPending}
                      onClick={() =>
                        saveRoles.mutate({ id: detail.data!.id, names: roleSelection })
                      }
                    >
                      Save roles
                    </button>
                  </div>
                </div>
              )}
            </div>
          </div>
        )}
      </Modal>

      <CreateUserModal
        open={createOpen}
        onClose={() => setCreateOpen(false)}
        onCreated={() => {
          setCreateOpen(false);
          void queryClient.invalidateQueries({ queryKey: ["users"] });
        }}
      />
    </div>
  );
}

function CreateUserModal({ open, onClose, onCreated }: { open: boolean; onClose: () => void; onCreated: () => void }) {
  const [email, setEmail] = useState("");
  const [name, setName] = useState("");
  const [department, setDepartment] = useState("Operations");
  const [role, setRole] = useState("EMPLOYEE");
  const [error, setError] = useState<string | null>(null);
  const create = useMutation({
    mutationFn: () =>
      api.post("/users", { email, display_name: name, department, role_names: [role] }),
    onSuccess: onCreated,
    onError: (err) => setError(err instanceof ApiFailure ? err.error.message : "Could not create user."),
  });
  return (
    <Modal
      open={open}
      onClose={onClose}
      title="Add a member"
      description="Creates (or reuses) the person record and adds an active membership in this organization."
      footer={
        <>
          <button className="btn btn-secondary" onClick={onClose}>
            Cancel
          </button>
          <button
            className="btn btn-primary"
            onClick={() => create.mutate()}
            disabled={create.isPending || !email || !name}
          >
            Add member
          </button>
        </>
      }
    >
      <div className="space-y-3">
        {error && <ErrorBanner message={error} />}
        <Field label="Email">
          <input className="field" type="email" value={email} onChange={(event) => setEmail(event.target.value)} />
        </Field>
        <Field label="Display name">
          <input className="field" value={name} onChange={(event) => setName(event.target.value)} />
        </Field>
        <div className="grid grid-cols-2 gap-3">
          <Field label="Department">
            <input className="field" value={department} onChange={(event) => setDepartment(event.target.value)} />
          </Field>
          <Field label="Initial role">
            <select className="field" value={role} onChange={(event) => setRole(event.target.value)}>
              {["EMPLOYEE", "MANAGER", "HR", "FINANCE", "ENGINEERING", "OPERATIONS", "COMPLIANCE", "LEGAL", "EXECUTIVE", "TENANT_ADMIN"].map(
                (value) => (
                  <option key={value}>{value}</option>
                ),
              )}
            </select>
          </Field>
        </div>
      </div>
    </Modal>
  );
}

function RolesTab({ canManage }: { canManage: boolean }) {
  const [error, setError] = useState<string | null>(null);
  const [editing, setEditing] = useState<Role | null>(null);
  const roles = useQuery({ queryKey: ["roles"], queryFn: () => api.get<Role[]>("/roles") });
  const permissions = useQuery({ queryKey: ["permissions"], queryFn: () => api.get<Permission[]>("/permissions") });
  return (
    <div className="space-y-3">
      {error && <ErrorBanner message={error} />}
      {roles.isLoading ? (
        <Loading />
      ) : (
        <div className="grid gap-3 md:grid-cols-2">
          {(roles.data ?? []).map((role) => (
            <Panel key={role.id} className="p-4">
              <div className="flex items-start justify-between gap-2">
                <div>
                  <p className="text-sm font-semibold text-ink">{role.name}</p>
                  <p className="mt-0.5 text-[11.5px] text-ink-faint">{role.description ?? "No description"}</p>
                </div>
                <div className="flex items-center gap-1.5">
                  {role.is_system && <Badge tone="neutral">system</Badge>}
                  {canManage && (
                    <button className="btn btn-ghost px-2 py-1 text-[11px]" onClick={() => setEditing(role)}>
                      Edit
                    </button>
                  )}
                </div>
              </div>
              <div className="mt-3 flex flex-wrap gap-1">
                {role.permissions.map((permission) => (
                  <span key={permission} className="mono rounded border border-hairline px-1.5 py-0.5 text-[10px] text-ink-muted">
                    {permission}
                  </span>
                ))}
              </div>
            </Panel>
          ))}
        </div>
      )}
      <RoleEditorModal
        role={editing}
        permissions={permissions.data ?? []}
        onClose={() => setEditing(null)}
        onError={setError}
        onSaved={() => {
          setEditing(null);
          void roles.refetch();
        }}
      />
    </div>
  );
}

function RoleEditorModal({
  role,
  permissions,
  onClose,
  onSaved,
  onError,
}: {
  role: Role | null;
  permissions: Permission[];
  onClose: () => void;
  onSaved: () => void;
  onError: (message: string) => void;
}) {
  const [selected, setSelected] = useState<string[]>([]);
  const [initialised, setInitialised] = useState<string | null>(null);
  if (role && initialised !== role.id) {
    setInitialised(role.id);
    setSelected(role.permissions);
  }
  const save = useMutation({
    mutationFn: () => api.patch<Role>(`/roles/${role?.id}`, { permission_codes: selected }),
    onSuccess: onSaved,
    onError: (err) => onError(err instanceof ApiFailure ? err.error.message : "Could not save role."),
  });
  return (
    <Modal
      open={Boolean(role)}
      onClose={onClose}
      title={`Edit ${role?.name ?? "role"}`}
      description="Changing a role's permissions immediately bumps the permission version for every holder."
      footer={
        <>
          <button className="btn btn-secondary" onClick={onClose}>
            Cancel
          </button>
          <button className="btn btn-primary" onClick={() => save.mutate()} disabled={save.isPending}>
            Save permissions
          </button>
        </>
      }
    >
      <div className="max-h-[52vh] space-y-1 overflow-y-auto pr-1">
        {permissions.map((permission) => {
          const active = selected.includes(permission.code);
          return (
            <label
              key={permission.code}
              className="flex cursor-pointer items-start gap-2 rounded-control border border-hairline px-2.5 py-2 hover:bg-white/[0.02]"
            >
              <input
                type="checkbox"
                checked={active}
                onChange={() =>
                  setSelected((previous) =>
                    previous.includes(permission.code)
                      ? previous.filter((item) => item !== permission.code)
                      : [...previous, permission.code],
                  )
                }
                className="mt-0.5 accent-[#46d9c7]"
              />
              <span>
                <span className="mono block text-[11.5px] text-ink">{permission.code}</span>
                <span className="block text-[10.5px] text-ink-faint">{permission.description}</span>
              </span>
            </label>
          );
        })}
      </div>
    </Modal>
  );
}

function GroupsTab({ canManage }: { canManage: boolean }) {
  const [error, setError] = useState<string | null>(null);
  const [name, setName] = useState("");
  const queryClient = useQueryClient();
  const groups = useQuery({ queryKey: ["groups"], queryFn: () => api.get<Group[]>("/groups") });
  const create = useMutation({
    mutationFn: () => api.post<Group>("/groups", { name, description: null }),
    onSuccess: () => {
      setName("");
      void queryClient.invalidateQueries({ queryKey: ["groups"] });
    },
    onError: (err) => setError(err instanceof ApiFailure ? err.error.message : "Could not create group."),
  });
  return (
    <div className="space-y-3">
      {error && <ErrorBanner message={error} />}
      {canManage && (
        <Panel className="flex items-center gap-2 p-3">
          <input
            className="field flex-1"
            placeholder="New group name (e.g. FINANCE_REVIEWERS)"
            value={name}
            onChange={(event) => setName(event.target.value)}
            aria-label="New group name"
          />
          <button
            className="btn btn-primary"
            disabled={!name.trim() || create.isPending}
            onClick={() => create.mutate()}
          >
            <Plus size={14} /> Create group
          </button>
        </Panel>
      )}
      <Panel className="overflow-hidden">
        {groups.isLoading ? (
          <Loading />
        ) : (groups.data ?? []).length === 0 ? (
          <EmptyState icon={Users} title="No groups" description="Groups can be referenced by document ACLs." />
        ) : (
          <table className="w-full text-left text-[12.5px]">
            <thead className="text-ink-faint">
              <tr className="border-b border-hairline">
                <th className="px-4 py-2.5 font-medium">Group</th>
                <th className="px-3 py-2.5 font-medium">Description</th>
                <th className="px-3 py-2.5 font-medium text-right">Members</th>
                <th className="px-4 py-2.5 font-medium">External ref</th>
              </tr>
            </thead>
            <tbody>
              {(groups.data ?? []).map((group) => (
                <tr key={group.id} className="border-b border-hairline/60 last:border-0">
                  <td className="px-4 py-2.5 font-medium text-ink">{group.name}</td>
                  <td className="px-3 py-2.5 text-ink-muted">{group.description ?? "—"}</td>
                  <td className="px-3 py-2.5 text-right mono">{group.member_count}</td>
                  <td className="px-4 py-2.5 mono text-ink-faint">{group.external_ref ?? "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Panel>
    </div>
  );
}

function Info({ label, value }: { label: string; value: string }) {
  return (
    <div className="rounded-control border border-hairline bg-abyss/40 p-2">
      <p className="label">{label}</p>
      <p className="mt-1 truncate text-ink">{value}</p>
    </div>
  );
}
