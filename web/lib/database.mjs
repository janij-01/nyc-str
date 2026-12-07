import pg from 'pg';
import { readFileSync } from 'node:fs';
let pool;
export function database() {
  if (!process.env.PGHOST || !process.env.PGUSER || !process.env.PGPASSWORD) {
    throw new Error('Set PGHOST, PGUSER, and PGPASSWORD in the project .env file.');
  }
  if (!pool) pool = new pg.Pool({
    host: process.env.PGHOST,
    port: Number(process.env.PGPORT || 5432),
    database: process.env.PGDATABASE || 'nyc_rental_explorer',
    user: process.env.PGUSER,
    password: process.env.PGPASSWORD,
    ssl: { rejectUnauthorized: true, ...(process.env.PGSSLROOTCERT ? { ca: readFileSync(process.env.PGSSLROOTCERT, 'utf8') } : {}) },
    max: 4, connectionTimeoutMillis: 10000,
    application_name: 'nyc-rental-explorer',
  });
  return pool;
}
export async function queryReadOnly(text, values = []) {
  const client = await database().connect();
  try {
    await client.query('BEGIN READ ONLY');
    await client.query("SET LOCAL statement_timeout = '15000ms'");
    const result = await client.query(text, values);
    await client.query('COMMIT');
    return result.rows;
  } catch (error) {
    await client.query('ROLLBACK').catch(() => {});
    throw error;
  } finally { client.release(); }
}
export async function closeDatabase() { if (pool) await pool.end(); }
