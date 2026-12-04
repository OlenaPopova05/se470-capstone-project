# Milestone 3 AWS YCSB result and M2 comparison

Run started 2026-12-03 22:56:52 UTC against the M3 Coordinator in `us-east-1`. The same macOS arm64 client and Java 21 version used for the [M2 baseline](../20261120T001527Z-81647/summary.md) ran YCSB 0.17.0 with four threads. Both runs used the same workload and HTTP binding source hashes: 1,000 inserts with ten 100-byte fields, followed by 5,000 Zipfian reads. All 1,000 inserts and 5,000 reads completed with `Return=OK` in both runs.

| Phase | Metric | M2 | M3 | Observed change |
| --- | --- | ---: | ---: | ---: |
| INSERT | Throughput (ops/s) | 19.05 | 27.51 | +44.4% |
| INSERT | Average latency (ms) | 209.07 | 143.06 | −31.6% |
| INSERT | p95 latency (ms) | 342.53 | 156.29 | −54.4% |
| INSERT | p99 latency (ms) | 452.86 | 184.58 | −59.2% |
| READ | Throughput (ops/s) | 28.19 | 30.60 | +8.6% |
| READ | Average latency (ms) | 141.20 | 128.70 | −8.8% |
| READ | p95 latency (ms) | 192.90 | 140.29 | −27.3% |
| READ | p99 latency (ms) | 227.84 | 167.30 | −26.6% |

M3 used two logical shards with three replicas each, single-leader writes, `W=1`, `R=3`, a `t3.micro` Coordinator, three `t3.small` replica hosts, and a `t3.small` Kafka broker. The raw [load](load.txt) and [read](read.txt) outputs and [environment metadata](environment.txt) are retained with the unchanged [workload copy](workload-m2.properties).

These are **single-run observations**, not evidence that replication itself improved performance. M2's actual EC2 instance type was not independently verified in its saved metadata. The two runs also occurred on different dates with different EC2 instances and network conditions. Although client OS, Java, YCSB version, workload, binding code, operation counts, and thread count match, server placement and storage architecture changed. Both measurements include the public client-to-Coordinator path, so they are not isolated server benchmarks.

## Висновок щодо причин різниці

Виміряний факт: у цьому запуску M3 мав нижчу затримку, зокрема `INSERT p99` зменшився з **452,86 до 184,58 мс** (−59,2%), а `READ p99` — з **227,84 до 167,30 мс** (−26,6%). Різниця між середньою затримкою та p99 для `INSERT` становила **243,79 мс** у M2 і **41,52 мс** у M3. Це вказує на більший розкид затримок M2, але саме по собі не встановлює його причину.

Правдоподібні чинники — умови публічної мережі між Mac-клієнтом та `us-east-1`, різне навантаження EC2 і стан CPU credits у дні запусків. YCSB вимірював повний час HTTP-запиту, а не лише обробку на сервері; мережеву затримку й CPU credits окремо не зберегли. Інфраструктура теж відрізнялася: шаблон M2 передбачає три `t3.micro`, тоді як M3 працював на одному `t3.micro` та чотирьох `t3.small` (три replica hosts і Kafka broker). Це приблизно **3 проти 9 GiB RAM** і **6 проти 10 vCPU** за типовими конфігураціями, проте фактичний тип EC2 у збережених метаданих M2 не перевірено. Отже, це порівняння не ізолює вплив реплікації чи окремого мережевого чинника.

Асинхронні followers у M3 не додають очікування їхнього підтвердження до успішного запису; паралельні quorum-читання не чекають репліки послідовно. Водночас M3 додає публікацію в Kafka, довговічний запис SQLite з `synchronous=FULL` і читання трьох реплік при `R=3`. Оскільки M2 не мав реплікації, нижча затримка M3 **не доводить, що реплікація прискорила систему**. Коректний висновок: конкретне розгортання M3 у конкретному запуску виявилося швидшим за конкретне розгортання M2; причину ці дані не визначають.

Щоб перевірити гіпотези, варто повторити обидва benchmarks кілька разів у близький час із того самого клієнта, зафіксувати фактичні типи EC2 та CPU credits, окремо виміряти затримку `/health` і, за можливості, запустити YCSB із того самого AWS Region. Це додаткові експерименти, а не умова для інтерпретації вже збережених результатів.
