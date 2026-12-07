import { queryReadOnly, closeDatabase } from './lib/database.mjs';
try {
  const rows = await queryReadOnly(`SELECT 'neighborhoods' AS dataset,count(*)::int AS rows FROM rental.neighborhoods
    UNION ALL SELECT 'listing_snapshots',count(*)::int FROM rental.listing_snapshots
    UNION ALL SELECT 'market_areas',count(*)::int FROM rental.market_areas
    UNION ALL SELECT 'residential_monthly',count(*)::int FROM rental.residential_monthly`);
  console.table(rows);
} catch (error) {
  console.error('Database connection check failed. Code:', error.code || 'CONFIGURATION_OR_CONNECTION');
  if (!process.env.PGHOST || !process.env.PGPASSWORD) console.error('Complete the project .env file first.');
  process.exitCode = 1;
} finally { await closeDatabase(); }
