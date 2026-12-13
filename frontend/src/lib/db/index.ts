import { drizzle, type NodePgDatabase } from "drizzle-orm/node-postgres";
import { Pool } from "pg";
import * as schema from "./schema";

type Database = NodePgDatabase<typeof schema>;

const globalForDatabase = globalThis as typeof globalThis & {
  rowVaultPool?: Pool;
  rowVaultDb?: Database;
};

export function getDb(): Database | null {
  if (globalForDatabase.rowVaultDb) {
    return globalForDatabase.rowVaultDb;
  }

  const connectionString = process.env.DATABASE_URL;
  if (!connectionString) {
    return null;
  }

  const pool = globalForDatabase.rowVaultPool ?? new Pool({ connectionString, max: 5 });
  const db = drizzle(pool, { schema });

  globalForDatabase.rowVaultPool = pool;
  globalForDatabase.rowVaultDb = db;

  return db;
}
