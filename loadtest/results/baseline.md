### baseline (45s per level, host http://localhost:8000)

#### POST /documents

| users | requests | failures | req/s | p50 ms | p95 ms | p99 ms | max ms |
|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | 5 | 0 | 0.11 | 970 | 1000 | 1000 | 1045 |
| 4 | 7 | 0 | 0.20 | 460 | 1069 | 1069 | 1070 |
| 8 | 0 completed | | | | | | |
| 16 | 0 completed | | | | | | |

#### GET /documents

| users | requests | failures | req/s | p50 ms | p95 ms | p99 ms | max ms |
|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | 23 | 0 | 0.51 | 7 | 9 | 9 | 9 |
| 4 | 47 | 0 | 1.35 | 7 | 19 | 26 | 26 |
| 8 | 14 | 0 | 1.41 | 36 | 116 | 116 | 116 |
| 16 | 53 | 0 | 5.38 | 61 | 270 | 380 | 384 |

#### GET /documents/{id}

| users | requests | failures | req/s | p50 ms | p95 ms | p99 ms | max ms |
|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | 11 | 0 | 0.25 | 5 | 7 | 7 | 7 |
| 4 | 22 | 0 | 0.63 | 5 | 10 | 13 | 14 |
| 8 | 0 completed | | | | | | |
| 16 | 0 completed | | | | | | |

#### Aggregated

| users | requests | failures | req/s | p50 ms | p95 ms | p99 ms | max ms |
|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | 39 | 0 | 0.87 | 6 | 990 | 1000 | 1045 |
| 4 | 76 | 0 | 2.19 | 7 | 460 | 1069 | 1070 |
| 8 | 14 | 0 | 1.41 | 36 | 116 | 116 | 116 |
| 16 | 53 | 0 | 5.38 | 61 | 270 | 380 | 384 |
