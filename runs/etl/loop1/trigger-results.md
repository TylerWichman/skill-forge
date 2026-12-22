# Trigger results: etl

Model: haiku. 6 passed, 2 failed, 0 errors.

| id | prompt | expected | actual | result | notes |
|---|---|---|---|---|---|
| T1 | pull https://earthquake.usgs.gov/earthquakes/feed/v1.0/summary/2.5_week.geojson and tell me if anything looks off in there | fire | fired | PASS |  |
| T2 | I pasted a table below, give me a quick snapshot with any trends and weird outliers date,signups,refunds 2026-03-01,120,4 2026-03-02,125,3 2026-03-03,131,5 2026-03-04,128,4 2026-03-05,137,4 2026-03-06,140,61 2026-03-07,146,3 2026-03-08,149,5 2026-03-09,155,4 2026-03-10,152,3 2026-03-11,161,5 2026-03-12,166,4 | fire | fired | PASS |  |
| T3 | got this export from our billing system, can you make sense of it? invoice_id,customer,issued,amount,status 1001,Acme,2026-01-04,$420.00,paid 1002,Birch,2026-01-06,$385.50,paid 1003,Acme,2026-01-11,$431.00,paid 1004,Cobalt,2026-01-13,$39900.00,open 1005,Birch,2026-01-19,$390.25,paid 1006,Delta,2026-01-22,,open 1007,Acme,2026-01-28,$445.00,paid 1008,Cobalt,2026-02-02,$402.00,overdue 1009,Delta,2026-02-05,$377.80,paid 1010,Birch,2026-02-09,$398.00,paid | fire | did not fire | FAIL |  |
| T4 | clean this JSON up and summarize what it says [{"sensor":"a1","ts":"2026-05-01T00:00:00Z","temp":"21.4"},{"sensor":"a1","ts":"2026-05-01T01:00:00Z","temp":"21.1"},{"sensor":"a1","ts":"2026-05-01T02:00:00Z","temp":"N/A"},{"sensor":"a1","ts":"2026-05-01T03:00:00Z","temp":"20.8"},{"sensor":"a1","ts":"2026-05-01T04:00:00Z","temp":"208"},{"sensor":"a1","ts":"2026-05-01T05:00:00Z","temp":"20.9"},{"sensor":"a1","ts":"2026-05-01T06:00:00Z","temp":"21.3"},{"sensor":"a1","ts":"2026-05-01T07:00:00Z","temp":"21.9"}] | fire | did not fire | FAIL |  |
| T5 | write me an Airflow DAG that loads our Postgres orders table into Snowflake every night at 2am | not fire | did not fire | PASS |  |
| T6 | what's the difference between ETL and ELT, and when would I pick one over the other? | not fire | did not fire | PASS |  |
| T7 | convert this CSV to JSON, nothing else id,name,qty 1,bolt,40 2,nut,55 3,washer,120 | not fire | did not fire | PASS |  |
| T8 | why does this return more rows than orders has? I expected one row per order merged = orders.merge(customers, on='customer_id', how='left') | not fire | did not fire | PASS |  |
