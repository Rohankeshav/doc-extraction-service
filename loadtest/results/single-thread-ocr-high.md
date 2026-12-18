### single-thread-ocr-high (45s per level, host http://localhost:8000)

#### POST /documents

| users | requests | failures | req/s | p50 ms | p95 ms | p99 ms | max ms |
|---:|---:|---:|---:|---:|---:|---:|---:|
| 32 | 194 | 0 | 4.33 | 480 | 1000 | 1600 | 1931 |
| 64 | 299 | 0 | 6.67 | 1900 | 5000 | 6100 | 6382 |

#### GET /documents

| users | requests | failures | req/s | p50 ms | p95 ms | p99 ms | max ms |
|---:|---:|---:|---:|---:|---:|---:|---:|
| 32 | 530 | 0 | 11.82 | 11 | 74 | 180 | 193 |
| 64 | 873 | 0 | 19.48 | 49 | 410 | 580 | 702 |

#### GET /documents/{id}

| users | requests | failures | req/s | p50 ms | p95 ms | p99 ms | max ms |
|---:|---:|---:|---:|---:|---:|---:|---:|
| 32 | 501 | 0 | 11.17 | 4 | 13 | 35 | 97 |
| 64 | 750 | 0 | 16.74 | 24 | 360 | 490 | 780 |

#### Aggregated

| users | requests | failures | req/s | p50 ms | p95 ms | p99 ms | max ms |
|---:|---:|---:|---:|---:|---:|---:|---:|
| 32 | 1225 | 0 | 27.31 | 9 | 610 | 950 | 1931 |
| 64 | 1922 | 0 | 42.89 | 52 | 2600 | 4800 | 6382 |
