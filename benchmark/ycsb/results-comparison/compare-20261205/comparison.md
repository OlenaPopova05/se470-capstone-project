# Fresh M2 versus M3 YCSB comparison

Experiment `compare-20261205` uses exactly one selected run per scenario and
milestone. All eight measured phases completed 10,000/10,000 operations with
zero errors. Warm-up and preload are excluded. Historical results in
`benchmark/ycsb/results/` and two diagnostic M2 insert-only repeats are not
part of this comparison.

## Throughput

| Scenario | M2 (ops/s) | M3 (ops/s) | M3 versus M2 |
| --- | ---: | ---: | ---: |
| Insert-only | 31.54 | 28.49 | −9.66% |
| Read-only | 30.56 | 30.99 | +1.41% |
| Read-heavy, 95% READ / 5% INSERT | 30.44 | 31.16 | +2.35% |
| Balanced, 50% READ / 50% INSERT | 31.19 | 29.79 | −4.48% |

These are scenario-level throughputs, not separate throughputs for READ and
INSERT in mixed scenarios. Actual mixed operation counts differed slightly:
Read-heavy M2 9,485 READ / 515 INSERT, M3 9,514 / 486; Balanced M2
5,019 / 4,981, M3 5,072 / 4,928.

## Per-operation latency

All values are milliseconds. Percentiles are computed within each operation
type, not pooled across READ and INSERT.

| Scenario / operation | M2 average | M3 average | M2 p95 | M3 p95 | M2 p99 | M3 p99 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Insert-only / INSERT | 124.23 | 140.12 | 135.81 | 151.17 | 160.51 | 170.24 |
| Read-only / READ | 130.62 | 128.85 | 151.55 | 135.94 | 208.77 | 160.51 |
| Read-heavy / READ | 129.27 | 126.08 | 148.74 | 132.86 | 200.70 | 158.34 |
| Read-heavy / INSERT | 131.09 | 141.16 | 153.98 | 148.22 | 208.38 | 185.34 |
| Balanced / READ | 125.52 | 126.01 | 155.65 | 137.60 | 218.11 | 157.57 |
| Balanced / INSERT | 126.07 | 140.12 | 153.98 | 154.62 | 214.91 | 180.61 |

## Conditions and interpretation

Both milestones used the same macOS laptop to reach a public Coordinator API,
Java 21,
YCSB 0.17.0 HTTP binding, runner and binding source hashes, 4 threads,
10,000 measured operations, ten 100-byte fields, Zipfian reads, unique tables
and mixed INSERT keys, and the same warm-up/preload protocol. The selected
runs are in the same scenario order. M2 and M3 used the same Amazon Linux AMI
and a `t3.micro` Coordinator. The Coordinator had 4.94 CPU credits near the
first M2 measurement and 4.93 at the start of the M3 suite. During both
suites, Coordinator CPU credits increased rather than depleting. Full
deployment details and credit observations are in [M2 conditions](m2/conditions.md)
and [M3 conditions](m3/conditions.md).

The M3 stack has three `t3.small` replica hosts and a `t3.small` Kafka broker,
while M2 has two `t3.micro` shards. M3 uses `N=3,W=1,R=3`; M2 is sharded
without replication. The runs also occurred at different times, and each
deployment's global data set accumulated between scenarios. M2 had two extra
diagnostic Insert-only repeats before Read-only; although excluded from the
measured results, their records remained in that deployment. Thus the observed
differences describe these two end-to-end deployments; they do not isolate
the effect of replication, quorum, or a particular server resource. With one
run per scenario, variability and statistical significance are not measured.

Full latency metrics, actual counts, raw YCSB logs, exact workloads, and
per-run metadata are in the [M2 results](m2/summary.md) and
[M3 results](m3/summary.md) directories.

## Висновок для звіту

Milestone 2 розподіляв записи між двома шардами та зберігав їх у пам'яті.
Milestone 3 додав до кожного логічного шарда лідера і дві репліки, Kafka-журнал
та довговічне локальне сховище. За конфігурації `N=3, W=1, R=3` запис
підтверджується після публікації в Kafka і збереження на лідері, не чекаючи
followers; читання паралельно запитує всі три репліки та порівнює версії.
Отже, M3 додає механізми реплікації й відновлення, але має складніший шлях
операцій та більше серверних ресурсів. Сам бенчмарк перевіряє продуктивність,
а не відмовостійкість чи гарантії консистентності.

У свіжих прогонах із тим самим клієнтом, 4 потоками й однаковим навантаженням
Insert-only throughput M3 був на 9,66% нижчим за M2, а середня затримка
INSERT — на 12,79% вищою. Це узгоджується з додатковими кроками публікації
та довговічного запису в M3, але не вимірює їхній окремий внесок. Read-only
throughput зріс на 1,41%, а p95 READ зменшився зі 151,55 до 135,94 мс;
Read-heavy зріс на 2,35%, Balanced знизився на 4,48%. Читання трьох реплік
виконується паралельно, тому їхні затримки не додаються послідовно, але
строгий `R=3` все одно чекає найповільнішу відповідь. Нижча виміряна
затримка READ не доводить, що її зменшила саме реплікація.

У всіх восьми вибраних прогонах було 10 000 успішних операцій без помилок;
CPU credits під час вимірювань не виснажувалися. Водночас M3 мав потужніші
replica hosts (`t3.small` проти `t3.micro` shard hosts у M2), додатковий
Kafka broker і іншу кількість вузлів; прогони відбулися в різний час, а
M2 мав два додаткові діагностичні прогони до Read-only. Оскільки кожний
сценарій повторено лише один раз, дані показують продуктивність цих двох
конкретних розгортань, але не дають статистично надійної оцінки впливу
самої реплікації. Загальний результат: M3 реалізував інший шлях збереження
й читання з близькою пропускною здатністю за цього навантаження, із
помітним уповільненням чистого запису в одному спостереженні.
