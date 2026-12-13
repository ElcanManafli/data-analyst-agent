import { pgTable, text, timestamp, uuid } from "drizzle-orm/pg-core";

export const betaSignups = pgTable("rowvault_beta_signups", {
  id: uuid("id").defaultRandom().primaryKey(),
  email: text("email").notNull(),
  createdAt: timestamp("created_at", { withTimezone: true }).defaultNow().notNull(),
});
