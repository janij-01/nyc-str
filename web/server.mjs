import http from 'node:http';
import {readFile} from 'node:fs/promises';
import {fileURLToPath} from 'node:url';
import path from 'node:path';
import {queryReadOnly} from './lib/database.mjs';
const root=path.resolve(fileURLToPath(new URL('./public/',import.meta.url)));
const types={'.html':'text/html; charset=utf-8','.css':'text/css','.js':'text/javascript'};
export async function bootstrap(){
 const [snapshots,neighborhoods,metrics,residential,sources,adjacency]=await Promise.all([
 queryReadOnly(`SELECT l.snapshot_date::text AS date,s.date_basis,s.date_note FROM rental.listing_snapshots l JOIN rental.source_files s USING(source_key) WHERE s.status='ready' GROUP BY l.snapshot_date,s.date_basis,s.date_note ORDER BY date`),
 queryReadOnly(`SELECT neighborhood_id AS id,neighborhood_name AS name,borough,area_km2,ST_AsGeoJSON(ST_SimplifyPreserveTopology(boundary,0.00012))::json AS geometry FROM rental.neighborhoods n JOIN rental.source_files s USING(source_key) WHERE s.status='ready' ORDER BY neighborhood_id`),
 queryReadOnly(`SELECT l.snapshot_date::text AS date,l.neighborhood_id AS id,l.room_type,count(*)::integer AS listing_count,count(l.nightly_price)::integer AS priced_count,
 CASE WHEN n.area_km2>=0.05 THEN count(*)/n.area_km2 END AS listings_per_km2,
 CASE WHEN count(l.nightly_price)>=10 THEN percentile_cont(0.5) WITHIN GROUP (ORDER BY l.nightly_price::double precision) END AS median_nightly_price,
 CASE WHEN count(l.nightly_price)>=10 THEN percentile_cont(0.25) WITHIN GROUP (ORDER BY l.nightly_price::double precision) END AS price_p25,
 CASE WHEN count(l.nightly_price)>=10 THEN percentile_cont(0.75) WITHIN GROUP (ORDER BY l.nightly_price::double precision) END AS price_p75
 FROM rental.listing_snapshots l JOIN rental.source_files s USING(source_key) JOIN rental.neighborhoods n USING(neighborhood_id)
 WHERE s.status='ready' AND l.minimum_nights BETWEEN 1 AND 29 AND l.room_type IN ('Private room','Entire home/apt')
 GROUP BY l.snapshot_date,l.neighborhood_id,l.room_type,n.area_km2`),
 queryReadOnly(`SELECT borough,month::text AS month,median_asking_rent,listing_inventory FROM rental.residential_latest WHERE area_type='borough' AND bedroom_category='one' AND month>='2022-01-01' ORDER BY month`),
 queryReadOnly(`SELECT provider,dataset_kind,collected_on::text,imported_at,date_basis,date_note FROM rental.source_files WHERE status='ready'`),
 queryReadOnly(`WITH edges AS (
 SELECT a.neighborhood_id AS id,b.neighborhood_id AS neighbor_id,
 ST_Length(ST_Intersection(ST_Boundary(a.boundary),ST_Boundary(b.boundary))::geography) AS shared_meters
 FROM rental.neighborhoods a JOIN rental.neighborhoods b ON a.neighborhood_id<b.neighborhood_id AND a.boundary && b.boundary
 WHERE ST_Relate(a.boundary,b.boundary,'F***1****'))
 SELECT * FROM edges WHERE shared_meters>1 ORDER BY id,shared_meters DESC,neighbor_id`)]);
 return{snapshots,neighborhoods,metrics,residential,sources,adjacency};
}
const server=http.createServer(async(req,res)=>{
 const url=new URL(req.url,'http://localhost');
 res.setHeader('X-Content-Type-Options','nosniff');res.setHeader('Referrer-Policy','no-referrer');
 if(req.method!=='GET'){res.writeHead(405);res.end();return;}
 if(url.pathname==='/api/bootstrap'){
  res.setHeader('Content-Type','application/json');res.setHeader('Cache-Control','no-store');
  try{res.end(JSON.stringify(await bootstrap()));}catch(e){console.error('Database request failed:',e.code||'DATABASE_ERROR');res.writeHead(503);res.end(JSON.stringify({error:'The database is unavailable. Please retry or check the server connection.'}));}return;
 }
 const pathname=url.pathname==='/'?'/index.html':url.pathname;
 const file=path.resolve(root,'.'+pathname);
 if(!file.startsWith(root+path.sep)){res.writeHead(403);res.end();return;}
 try{const data=await readFile(file);res.setHeader('Content-Type',types[path.extname(file)]||'application/octet-stream');res.end(data);}catch{res.writeHead(404);res.end('Not found');}
});
server.listen(Number(process.env.PORT||3000),'127.0.0.1',()=>console.log('NYC Rental Explorer: http://127.0.0.1:'+(process.env.PORT||3000)));
