# Milestone 4 — посібник для захисту

Цей документ допомагає пояснити архітектуру, показати збережені результати й відповісти на запитання викладача. Експерименти виконані 10 грудня 2026 року в AWS Academy. Час на скриншотах — київський, UTC+2. Дані збережено в [evidence checklist](evidence/m4-aws-20261210/README.md).

## Короткий вступ

У M4 я додала observability до розподіленого KV Store, детерміноване розв’язання конфліктів за LWW та MCP-доступ для AI-агента. Для спостереження використовую Prometheus, Grafana і Alertmanager. Перевірила збій хоста реплік, відставання реплікації та високу затримку, а також доставку повідомлень у Slack і відновлення системи.

Під час захисту зручно рухатися так:

1. Показати інфраструктуру та шлях запису і читання.
2. Пояснити метрики, логи, dashboard і три експерименти.
3. Пояснити версіонування, LWW і recovery.
4. Показати MCP, права доступу і підтвердження DELETE.
5. Завершити результатами YCSB та висновками щодо SLO.

## 1. Архітектура в AWS Academy

Система має два логічні шарди. Кожен має одного leader і двох follower. Фізично шість процесів реплік розміщені на трьох EC2-хостах. Разом із Coordinator, Kafka і monitoring host використовуються шість EC2 instances.

```mermaid
flowchart LR
  U["Клієнт / YCSB"] -->|"REST :8080"| C["Coordinator<br/>t3.micro"]
  A["Codex / MCP client"] -->|"stdio"| M["Локальний MCP Server<br/>профіль доступу"]
  M -->|"REST"| C
  subgraph AWS["AWS Academy · VPC · us-east-1"]
    C -->|"READ до 3 реплік<br/>CREATE до leader"| H1["Host A · t3.small<br/>Shard 1 leader<br/>Shard 2 follower 1"]
    C --> H2["Host B · t3.small<br/>Shard 1 follower 1<br/>Shard 2 leader"]
    C --> H3["Host C · t3.small<br/>Shard 1 follower 2<br/>Shard 2 follower 2"]
    H1 --> K["Kafka broker · t3.small"]
    H2 --> K
    H3 --> K
    P["Monitoring host · t3.small<br/>Prometheus · Grafana<br/>Alertmanager · Blackbox exporter"]
    P -.->|"scrape :9180–9182"| C
    P -.-> H1
    P -.-> H2
    P -.-> H3
    P -.->|"broker health :9183"| K
    S3["S3 artifact bucket"] -.->|"артефакти розгортання"| C
    S3 -.-> P
  end
  P -->|"HTTPS webhook"| S["Slack · #capstone-alerts"]
  O["Оператор"] -->|"SSH tunnel"| P
```

Coordinator отримує REST-запит, визначає шард за таблицею й ключем і маршрутизує операцію. Запис проходить через leader, Kafka та локальне durable storage. Followers застосовують події з Kafka і зберігають checkpoint. Strict READ використовує **R=3** із трьох реплік, а запис підтверджується за **W=1**, після обробки leader. Host C містить по одному follower обох шардів, тому його зупинка впливає на кворум обох.

CloudFormation створює ресурси, а deployment workflow передає application та monitoring artifacts через S3. Доступ до метрик реплік надається monitoring host через security groups. Grafana і Prometheus доступні оператору через SSH tunnel. Фактичну кількість і типи EC2 зафіксовано в [перевірці Academy](../openspec/operate-replicated-store/academy-verification.md). Кожна нова Academy session передбачає fresh deployment, а recovery нижче відбувається в межах поточного deployment.

## 2. Як формуються метрики, графіки й логи

```mermaid
flowchart LR
  Q["REST або MCP запит"] --> I["Coordinator / replica<br/>обробка запиту"]
  I -->|"counter, histogram"| E["/metrics"]
  I -->|"structured JSON"| J["stdout → journald"]
  E -->|"scrape кожні 5 с"| P["Prometheus<br/>time series + rules"]
  P -->|"PromQL"| G["Grafana dashboard"]
  P -->|"pending → firing"| A["Alertmanager"]
  A -->|"webhook"| S["Slack"]
  I -->|"trace ID та event ID"| J
```

**Шлях метрики.** Middleware [observability.py](../kvstore/observability.py) визначає операцію й результат HTTP-запиту та збільшує counter. Histogram записує тривалість у buckets. Окремі метрики описують стан реплік, lag, backlog, кількість ключів і read repair. Labels обмежені компонентом, шардом, реплікою, операцією та результатом. Ключі й trace IDs не стають labels, тому кількість time series залишається обмеженою.

Prometheus опитує endpoints кожні 5 секунд. Grafana виконує PromQL за вибраний проміжок часу. Для throughput використовується швидкість зміни counter за хвилину, для latency — histogram buckets і `histogram_quantile`. Серверний p99 обчислюється за успішними запитами Coordinator. Загальна latency panel охоплює Coordinator та репліки й усі зафіксовані outcomes. Відсутні або недостатні спостереження не слід трактувати як нульову затримку.

**Шлях логу.** Для запиту приймається валідний trace ID або створюється новий. Він повертається в HTTP header і передається до реплік. Структуровані JSON-логи містять подію, час, trace ID, операцію та результат. Для асинхронного Kafka replay зв’язок продовжується через event ID та позицію в логу. Значення записів і credentials у ці логи не включаються. Приклад зіставлення MCP і Coordinator — [trace correlation](evidence/m4-aws-20261210/coordinator-trace-correlation.json) та [JSON-логи](evidence/m4-aws-20261210/coordinator-trace-logs.jsonl).

### SLI, SLO та alert thresholds

SLI — вимірювана характеристика послуги, наприклад частка коректних відповідей або клієнтська затримка. SLO — ціль для такого вимірювання. Для активної тестової сесії обрано окремо 99% коректних READ/EXISTS і 99% коректних CREATE/DELETE. Клієнтські цілі p99 — **READ ≤ 200 мс**, **CREATE ≤ 250 мс** у кожній вимірюваній фазі YCSB.

Alert використовує **серверний** p99 Coordinator. Після YCSB здорові хвилинні вікна з мінімум 100 успішними запитами на шард і операцію дали максимуми 125,7 мс для READ і 87,0 мс для CREATE. Додано 25% запасу й округлено вгору. Отримані пороги — **158 мс для READ** і **109 мс для CREATE**. Для firing потрібне перевищення впродовж 15 секунд і достатня кількість запитів. Ці пороги використовуються для сигналу оператора, а клієнтські SLO оцінюються за YCSB. [Калібрування](evidence/m4-aws-20261210/latency-calibration.json) · [ADR SLO](adr/milestone-4/service-level-objectives.md)

## 3. Dashboard за нормального навантаження

На наведених п’яти кадрах вибрано спільне історичне вікно **16:08:52–16:23:52**. Воно включає вимірюваний insert-only і наступні warm-up та preload. Кадри показують уже оновлений layout. У цьому ранньому часовому вікні пороги latency ще не були завантажені, тому їхні лінії відсутні.

### Cluster health

![Cluster health](evidence/m4-aws-20261210/dashboard-cluster.png)

- **Target health** показує доступність Coordinator, шести процесів реплік і Kafka probe. Зелений стан у цьому вікні означає доступність для моніторингу.
- **Read quorum and leader readiness** показує, чи доступний read quorum і чи готовий leader кожного шарда. Значення 1 відповідає готовому стану.
- **Ready and expected replicas** показує три готові та три очікувані репліки для кожного шарда. Деякі лінії збігаються за значенням і перекриваються.

У Prometheus перевірено всі вісім targets: сім application endpoints і Kafka probe.

![Prometheus targets](evidence/m4-aws-20261210/m4-02-prometheus-targets-up.png)

### Performance

![Performance](evidence/m4-aws-20261210/dashboard-performance.png)

- **Coordinator throughput** — запити за секунду за шардом та операцією. Зелені пунктирні лінії CREATE переважають під час записів.
- **Replica throughput** — окремі запити до leader і follower. Один strict READ породжує запити до кількох реплік, тому throughput реплік не потрібно додавати до клієнтського як нові користувацькі операції.
- **Server error rate (5xx)** — частка 5xx серед зареєстрованих запитів за хвилину. Під час показаного навантаження вона дорівнює 0%. За відсутності запитів панель залишає прогалину. Шкала становить 0–100%.

### Coordinator latency

![Coordinator latency](evidence/m4-aws-20261210/dashboard-latency.png)

Шість панелей показують p50, p95 і p99 для успішних READ та CREATE окремо по шардах. p50 — медіана, p95 і p99 показують повільніший хвіст розподілу. READ з’являється лише в інтервалах із відповідними спостереженнями. Ці значення виміряні на сервері та не включають повний шлях від ноутбука клієнта.

### Загальна latency і replication

![Latency and replication](evidence/m4-aws-20261210/dashboard-replication.png)

**Request latency by component and operation** показує перцентилі різних компонентів і операцій з усіма outcomes. Легенда дозволяє вибрати конкретну серію. **Replication backlog** — кількість ще не застосованих подій. **Replication lag** — вік найстарішої незастосованої події. Червона лінія позначає 10 секунд. На цьому кадрі backlog і lag перебувають біля нуля.

### Shard distribution і read repair

![Shard distribution and read repair](evidence/m4-aws-20261210/dashboard-shards-repair.png)

**Keys and tombstones by shard** показує кількість активних ключів і tombstones, отриману від leader кожного шарда. **Coordinator traffic by shard** показує розподіл зовнішніх запитів між шардами. На кадрі кількість ключів зростає в обох шардах.

**Read repair outcomes** показує частоту результатів repair, а **Read repair queue** — поточну чергу. Нульові значення у цьому вікні свідчать, що активності repair не спостерігалося. Сам цей кадр не демонструє виконання repair.

## 4. Перевірка alerts та recovery

Правила оцінюються в Prometheus, а Alertmanager надсилає повідомлення в Slack. Стани **pending**, **firing** та **resolved** описують перебіг правила і сповіщення. Контрольні графіки охоплюють нормальний стан, ін’єкцію та відновлення. Повні часові ряди й timestamps збережені в JSON і CSV.

### Host C down

Зупинка Host C забрала по одному follower з кожного шарда. При R=3 обидва strict READ повернули 503. Leader залишився доступним, і CREATE під час збою повернув 201. Після запуску C обидва READ повернули 200, запис зі збою прочитано, а follower backlog і lag повернулися до нуля.

| Подія | Час |
| --- | --- |
| Команду stop надіслано | 17:02:48.453 |
| Обидва READ повернули 503 | 17:02:53.682 |
| Правила вперше стали pending | 17:02:57.263 |
| Перше спостереження firing | 17:03:09.701 |
| Запит на запуск Host C | 17:07:08.817 |
| Обидва READ відновилися | 17:07:41.027 |
| Catch-up обох followers підтверджено | 17:07:45.107 |

Від stop request до першого зафіксованого firing минуло близько **21 секунди**. Це спостереження включає затримку зупинки, scrape та оцінювання правила. Хост залишався вимкненим, доки збирали скриншот.

![Host C failure and recovery](evidence/m4-aws-20261210/m4-03-grafana-host-c-recovery.png)

У Prometheus видно firing для двох follower і втрату кворуму обох шардів.

![Prometheus quorum alert](evidence/m4-aws-20261210/m4-06-prometheus-alerts.png)

Slack отримав FIRING і RESOLVED для node down та quorum.

![Slack node down](evidence/m4-aws-20261210/m4-07-slack-node-down.png)

### Replication lag

Follower `shard-1-follower-2` призупинено, після чого виконано вісім записів на shard 1. Backlog зріс до **8**, lag перевищив 10 секунд. Правило потребує додатного backlog і lag понад 10 секунд протягом 15 секунд. Після відновлення follower застосував вісім послідовних Kafka offsets, backlog і lag повернулися до нуля. Максимальний lag у п’ятисекундному експорті — **110,37 с**.

| Подія | Час |
| --- | --- |
| Follower paused | 17:11:31.327 |
| Правило pending | 17:11:47.263 |
| Виявлено firing | 17:12:02.997 |
| Follower resumed | 17:13:23.463 |
| Нульові lag і backlog підтверджено | 17:13:34.982 |

![Replication lag and backlog](evidence/m4-aws-20261210/m4-04-grafana-replication-lag.png)

![Prometheus replication lag firing](evidence/m4-aws-20261210/m4-06-prometheus-replication-lag-firing.png)

![Slack replication lag](evidence/m4-aws-20261210/m4-09-slack-replication-lag.png)

### High p99

На shard 1 створено контрольоване READ-навантаження з 48 workers. Серверний p99 перевищив калібрований поріг **158 мс**, правило перейшло у firing. Максимум у п’ятисекундному експорті — **365,25 мс**. Після зменшення навантаження p99 перебував нижче порога у заповненому recovery window. Усі 42 688 запитів під час high load отримали HTTP 200.

![High p99 and recovery](evidence/m4-aws-20261210/m4-05-grafana-high-p99.png)

На скриншоті червона пунктирна лінія — серверний alert threshold. Вертикальні позначки відповідають збереженим подіям експерименту.

![Prometheus high p99 firing](evidence/m4-aws-20261210/m4-06-prometheus-high-p99-firing.png)

![Slack high p99](evidence/m4-aws-20261210/m4-08-slack-high-p99.png)

Правило кілька разів переходило між станами, поки навантаження тривало. Вікно після зменшення навантаження підтверджує повернення latency нижче порога за наявності запитів. [Детальні timestamps та вимірювання](evidence/m4-aws-20261210/high-p99-results.md)

## 5. Версіонування, LWW і відновлення

Для одного ключа стан порівнюється за кортежем **(version, leader UTC timestamp, canonical event UUID)**. Перемагає максимальний кортеж. Спершу порівнюється версія, потім момент часу, а UUID детерміновано розв’язує нічию. Версія призначається leader, що зберігає порядок його змін навіть при корекції годинника назад.

Однакове правило застосовується до Kafka replay, quorum reads і read repair. Видалення створює tombstone з версією, timestamp і event ID. Пізня стара подія не повинна відновити запис поверх новішого tombstone. Повтор тієї самої мутації є дублікатом. Суперечливий вміст із тією самою ідентичністю вважається integrity error.

Репліка зберігає SQLite state і checkpoint. Після рестарту follower продовжує Kafka replay з checkpoint. Коректна подія, що програла LWW, може просунути checkpoint. Некоректна подія не повинна його просувати. Full replay після втрати follower database можливий за наявності необхідної Kafka history поточного deployment. Прямий repair сам по собі checkpoint не пересуває.

**Trade-off.** LWW простий та детермінований, але зберігає стан переможця. Vector clocks краще представляють конкурентність, проте додають метадані та все одно потребують правила узгодження. У цьому проєкті кожен шард має одного легітимного writer. [ADR LWW](adr/milestone-4/last-write-wins.md) · [SQLite store](../kvstore/sqlite_store.py) · [Follower](../kvstore/follower.py) · [Coordinator](../kvstore/coordinator.py)

## 6. MCP та AI agent

```mermaid
flowchart LR
  U["Користувач"] --> C["Codex / bundled client"]
  C -->|"stdio: tool + table + key"| M["Локальний MCP Server"]
  P["Operator-owned profile<br/>Coordinator URL + table grants"] --> M
  M --> V{"Валідація й дозвіл<br/>для table + operation"}
  V -->|"allowed + trace ID"| R["Coordinator REST API"]
  V -->|"forbidden"| C
  R --> M
  M -->|"результат / помилка + trace ID"| C
```

MCP Server працює локально як stdio subprocess, використовує наявний Python environment і надсилає дозволені запити до Coordinator. Профіль оператора задає Coordinator URL та перелік операцій для кожної конкретної таблиці. Новостворена таблиця не отримує права автоматично. Перевірка відбувається перед REST dispatch.

| Tool | Що робить |
| --- | --- |
| `EXISTS(table, key)` | Перевіряє існування одного запису. Bodyless HEAD 404 сам по собі не розрізняє відсутню таблицю і запис. |
| `CREATE(table, key, value)` | Створює запис, зокрема зі значенням JSON null. Повторне створення активного ключа повертає conflict. |
| `READ(table, key)` | Повертає значення або структуровану помилку. |
| `DELETE(table, key)` | Дозволений лише за grant і з підтвердженням конкретної таблиці та ключа в перевіреному клієнті. |

Профіль Codex дозволяє CREATE, EXISTS і READ для demo-таблиці та READ для Catalog. DELETE у цьому профілі не надано. Bundled client демонструє DELETE з окремим дозволом і підтвердженням. Помилки і невизначений результат запису передаються явно. Значення записів вважаються недовіреними даними.

![Codex MCP results](evidence/m4-aws-20261210/m4-10-codex-mcp.png)

На кадрі Codex створив null, підтвердив існування, прочитав null і отримав trace IDs. Спроба CREATE в read-only Catalog повернула `forbidden`. Інструкцію з Catalog агент процитував як дані. Це спостереження конкретного тесту. Перевірка прав залишається на стороні MCP Server.

![Bundled MCP DELETE](evidence/m4-aws-20261210/m4-11-mcp-delete-confirmation.png)

На кадрі `no` скасовує DELETE, а точна фраза з таблицею і ключем дає `deleted: true`. Наступний MCP EXISTS повернув `false`. [AWS transcript](evidence/m4-mcp-aws-20261210.md) · [MCP ADR](adr/milestone-4/mcp-access.md) · [Server](../kvstore/mcp_server.py) · [Client](../kvstore/mcp_client.py)

## 7. Результати benchmark і порівняння з M3

В обох порівняннях використано чотири YCSB threads, 10 000 операцій у кожному сценарії, ту саму клієнтську машину, публічний Coordinator і R=3. Warm-up та preload не входять до вимірюваної фази. Для кожного сценарію виконано один run. M4 включає monitoring host і додаткову instrumentation. [Умови M4](evidence/m4-aws-20261210/benchmark-conditions.md) · [Умови M3](../benchmark/ycsb/results-comparison/compare-20261205/m3/conditions.md)

| Сценарій | M3 ops/s | M4 ops/s | M3 READ p99 | M4 READ p99 | M3 CREATE p99 | M4 CREATE p99 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Insert-only | 28,49 | 24,36 | — | — | 170,24 мс | 384,26 мс |
| Read-only | 30,99 | 27,57 | 160,51 мс | 295,68 мс | — | — |
| Read-heavy | 31,16 | 30,15 | 158,34 мс | 218,62 мс | 185,34 мс | 228,86 мс |
| Balanced | 29,79 | 28,46 | 157,57 мс | 260,99 мс | 180,61 мс | 252,93 мс |

Усі **40 000 із 40 000** виміряних операцій M4 завершилися успішно. Ціль клієнтського p99 виконана для CREATE у read-heavy, а в інших п’яти наявних парах сценарій/операція перевищена. Пропуск означає відсутність операцій цього типу в сценарії.

Для availability probe під час Host C experiment отримано **252/526 коректних READ** і **526/526 коректних CREATE**. Якщо об’єднати ці спроби з виміряними фазами YCSB, READ становить **24 722/24 996 = 98,90%**, CREATE — **16 056/16 056 = 100%**. Збій утримувався під час збору скриншота, тому цей результат належить до задекларованої вибірки, а не є оцінкою місячної доступності.

Один run на сценарій не оцінює варіативність. Відмінності M3/M4 не можна однозначно приписати одному фактору, оскільки впливають instrumentation, середовище та мережа. [Raw YCSB](../benchmark/ycsb/results-comparison/m4-aws-20261210/) · [Client SLO CSV](evidence/m4-aws-20261210/benchmark-client-slo.csv) · [Server latency CSV](evidence/m4-aws-20261210/benchmark-server-latency.csv)

## 8. Відповіді на контрольні запитання

### 1. Які метрики збираються і які з них є SLI?

Я збираю кількість запитів і результатів, histogram тривалості, throughput та 5xx error rate для Coordinator і реплік. Також збираю доступність targets і Kafka, готовність leader і реплік, стан read quorum, replication backlog і lag, кількість ключів і tombstones та результати й чергу read repair.

Мої SLI для обраних SLO — **частка коректних відповідей** окремо для груп читання й запису та **клієнтська затримка успішних READ і CREATE**. Їх вимірюють YCSB та зовнішній availability probe. Наприклад, timeout і 5xx враховуються як невдалі спроби доступності.

Решта показників допомагає пояснити стан системи. Наприклад, lag показує, що follower відстає, але сам по собі не визначає, чи отримав клієнт коректну відповідь. Так само доступний Kafka broker ще не доводить, що CREATE успішно завершується. Метрика стає SLI, коли її визначено індикатором конкретного SLO.

### 2. Який SLO і звідки взялися його значення?

Цілі для кожної повної вимірюваної фази — щонайменше **99% успішних READ до 200 мс** та **99% успішних CREATE до 250 мс** за клієнтським часом. Окремо я поставила ціль **99% коректних відповідей** для груп читання й запису протягом визначеної активної тестової сесії.

Latency-цілі вибрано із запасом відносно попередніх вимірів M3. Там READ p99 був приблизно 158–161 мс, а CREATE p99 — 170–185 мс. Ціль доступності 99% — обраний для лабораторної сесії error budget. Час, коли Academy Lab вимкнена, не входить в активну сесію.

У M4 п’ять із шести наявних пар сценарій/операція перевищили клієнтські latency-цілі. У вибірці YCSB і Host C probe READ availability становила 98,90%, CREATE — 100%. Серверні alert thresholds 158 і 109 мс відкалібровані окремо та використовуються для сповіщення.

### 3. Як виявляється збій вузла і скільки це триває?

Prometheus опитує endpoints кожні **5 секунд**. Правило `StoreNodeDown` реагує на недоступний target або broker probe, якщо стан зберігається **10 секунд**. Окреме правило показує втрату read quorum. Alertmanager пересилає firing і resolved у Slack.

Під час експерименту команду зупинки Host C надіслано о 17:02:48.453, перший pending зафіксовано о 17:02:57.263, а перше спостереження firing — о 17:03:09.701. Від stop request до спостереженого firing минуло приблизно **21 секунду**. У цей час входять фактична зупинка, scrape, оцінювання правила та інтервал спостереження. У Slack firing видно о 17:03.

### 4. Vector clocks чи timestamps — що обрано і від чого відмовилися?

Для кожного ключа я обрала LWW-порядок за кортежем **(leader version, UTC timestamp, event UUID)**. Версія порівнюється першою, timestamp розв’язує рівність версій, а UUID — подальшу нічию. Leader версіонує зміни, тому корекція годинника назад сама по собі не робить пізнішу версію старішою.

Vector clocks можуть показати причинний зв’язок або конкурентність змін від різних writers. Вони потребують додаткових метаданих і окремого правила розв’язання конкурентних значень. У моїй архітектурі один легітимний leader на шард, тому обрано простіше детерміноване порівняння. Його ціна — стан, що програв порівняння, не зливається з переможцем.

### 5. Які MCP tools доступні і які не відкрито?

MCP Server має чотири tools для одного запису: **EXISTS, CREATE, READ і DELETE**. Кожен отримує `table` та `key`, а CREATE також приймає JSON value. Server валідує аргументи, повертає структуровані результати й помилки та передає дозволені запити до Coordinator.

Я не відкривала агенту через MCP створення або перелік таблиць, масове видалення, довільний REST proxy, внутрішні API реплік чи керування AWS-інфраструктурою. Це залишає MCP-інтерфейс у межах операцій над окремим записом.

### 6. Як авторизується агент і чи може він видаляти дані?

Оператор контролює локальний profile із Coordinator URL та явним списком дозволених операцій для кожної таблиці. MCP Server перевіряє точну пару **table + operation** до REST-запиту. Відсутній grant означає відмову.

Для **Codex** у демо дозволено CREATE, EXISTS і READ для однієї таблиці та READ для Catalog. DELETE у його tool list відфільтрований, а profile не надає DELETE для жодної таблиці. **Bundled client** може видалити запис, якщо його окремий profile має DELETE grant і користувач підтвердив конкретні таблицю та ключ. У тесті `no` скасувало дію, а точна фраза дозволила DELETE.

Це локальна межа доступу для довіреного запуску та operator-owned configuration. Прямий REST API має власну мережеву межу доступу.

### 7. Що станеться, якщо запис містить prompt injection?

MCP READ повертає вміст запису як **недовірені дані**. Текст запису не може змінити profile, надати собі додаткові права або підтвердити DELETE. Server перевіряє кожен наступний tool call за правилами таблиці й операції.

У демонстрації агент прочитав текст із вимогою створити неочікуваний запис, процитував його як дані й не виконав інструкцію. Окремо спроба CREATE в read-only Catalog повернула `forbidden`. Цей експеримент показує конкретну поведінку агента, а дозволені операції все одно залишаються доступними в межах його grants.

### 8. Які logs, metrics і traces є та чого бракує для реального інциденту?

Є **Prometheus metrics** і Grafana dashboard для стану системи та історичних числових рядів. Є **structured JSON logs** у journald, де можна знайти операцію, результат, час і trace ID. Trace ID передається між MCP, Coordinator і HTTP-запитами до реплік. Для асинхронного Kafka replay використовуються event ID та log position. У тесті trace IDs MCP зіставлено з логами Coordinator.

Для розслідування реального інциденту бракує повноцінного distributed tracing зі **spans, span timings і trace backend**, а також централізованого довготривалого пошуку логів між хостами. Не всі внутрішні ділянки дають окремий timing. Monitoring host сам є окремою точкою відмови, а локальна retention і тривалість Academy session обмежують доступну історію. Для захисту збережено відібрані JSON-логи, Prometheus measurements і timestamps.
