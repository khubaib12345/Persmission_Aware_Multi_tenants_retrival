import { execFileSync } from "node:child_process";

/** Read-only SQL against the live PostgreSQL container (synthetic dataset only). */
export function psql(sql: string): string {
  return execFileSync(
    "docker",
    ["exec", "securerag-db-1", "psql", "-U", "securerag", "-d", "securerag", "-tAc", sql],
    { encoding: "utf8" },
  ).trim();
}

/** Run SQL as the restricted runtime role to prove RLS applies. */
export function psqlRuntime(sql: string): string {
  return execFileSync(
    "docker",
    [
      "exec",
      "-e",
      "PGPASSWORD=securerag_app_password",
      "securerag-db-1",
      "psql",
      "-U",
      "securerag_app",
      "-d",
      "securerag",
      "-tAc",
      sql,
    ],
    { encoding: "utf8" },
  ).trim();
}
