import { drizzle } from "drizzle-orm/node-postgres";
import { Pool } from "pg";
import * as schema from "./schema";

const connectionString = process.env.DATABASE_URL;

if (!connectionString) {
  throw new Error("DATABASE_URL is required to save early-access signups.");
}

const globalForDatabase = globalThis as typeof globalThis & { rowVaultPool?: Pool };
const pool = globalForDatabase.rowVaultPool ?? new Pool({ connectionString, max: 5 });

if (process.env.NODE_ENV !== "production") {
  globalForDatabase.rowVaultPool = pool;
}

export const db = drizzle(pool, { schema });
