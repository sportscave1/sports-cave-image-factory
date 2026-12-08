// Synthetic, memory-only PostgreSQL fixture. Never imports the app or loads .env.
import {PGlite} from './fixtures/ai/node_modules/@electric-sql/pglite/dist/index.js';
import {readFileSync} from 'node:fs';
import http from 'node:http';
const db=new PGlite();
await db.exec('CREATE ROLE anon; CREATE ROLE authenticated;');
await db.exec(readFileSync('migrations/20261101213735_os_ai_automation.sql','utf8'));
await db.exec(`
CREATE TABLE dashboard_tasks(id uuid primary key default gen_random_uuid(),title text,section text,design_style text,status text default 'open',metadata jsonb,created_at timestamptz default now());
CREATE TABLE audit_logs(id bigserial primary key,event_type text,entity_type text,entity_id text,new_value jsonb,reason text,actor text,source text);
CREATE TABLE customer_support_threads(id uuid primary key default gen_random_uuid(),support_status text,assigned_user_id uuid,needs_approval boolean default false,last_handled_by uuid,last_handled_at timestamptz,updated_at timestamptz default now());
CREATE TABLE shopify_orders(shopify_order_id text primary key,order_name text,total_price text,currency text,financial_status text,cancelled_at timestamptz,processed_at timestamptz,created_at timestamptz,synced_at timestamptz,raw_json jsonb);
CREATE TABLE shopify_order_lines(id bigserial primary key,shopify_order_id text,shopify_product_id text,product_title text,quantity int,assignment_status text,updated_at timestamptz,synced_at timestamptz);
CREATE TABLE edition_products(shopify_product_id text primary key,product_title text,edition_total int,next_edition_number int,edition_status text,updated_at timestamptz);
CREATE TABLE meta_ad_accounts(account_id text primary key,currency text,timezone_name text);
CREATE TABLE meta_ad_insights_daily(date date,account_id text,campaign_id text,campaign_name text,ad_id text,ad_name text,spend numeric,purchases numeric,purchase_value numeric,impressions int,clicks int,synced_at timestamptz,country text,placement text);
CREATE TABLE ads_sync_logs(id bigserial primary key,source text,status text,started_at timestamptz,finished_at timestamptz,rows_fetched int,rows_upserted int,context jsonb);
CREATE TABLE crm_marketing_sends(status text,updated_at timestamptz,created_at timestamptz,test_send boolean default false);
CREATE TABLE crm_marketing_events(event_type text,occurred_at timestamptz);
`);
let queue=Promise.resolve();
const server=http.createServer(async(req,res)=>{
 if(req.method!=='POST'||req.headers['x-fixture-token']!==process.env.AI_FIXTURE_TOKEN){res.writeHead(403).end();return;}
 let body='';for await(const part of req){body+=part;if(body.length>1000000){res.writeHead(413).end();return;}}
 const run=async()=>{try{const {sql,args=[]}=JSON.parse(body);const result=await db.query(sql,args);res.writeHead(200,{'content-type':'application/json'}).end(JSON.stringify({rows:result.rows,fields:result.fields}));}
 catch(error){res.writeHead(400,{'content-type':'application/json'}).end(JSON.stringify({error:error.message}));}};
 queue=queue.then(run,run);
});
server.listen(0,'127.0.0.1',()=>console.log(JSON.stringify({port:server.address().port})));
process.on('SIGTERM',()=>server.close(()=>db.close()));
