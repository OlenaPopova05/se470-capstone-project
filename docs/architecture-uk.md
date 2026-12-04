# Архітектура сховища ключ–значення

Цей документ описує стан репозиторію на 4 грудня 2026 року. Проєкт має три етапи: базова інфраструктура AWS (M1), шардоване сховище (M2) і сховище з реплікацією (M3). M2 розгорнули та перевірили в AWS Academy ([звіт](../infra/application/README.md)). Для M3 теж збережено докази AWS-розгортання: [перевірку відмови та відновлення follower](evidence/m3-follower-recovery-20261204.md) і [YCSB-запуск](../benchmark/ycsb/results/20261203T225652Z-96178/summary.md). Кореневий [README](../README.md) переважно описує M2, тому джерелом для M3 є також [OpenSpec](../openspec/implement-replicated-store/design.md) і файли реалізації нижче.

## Загальна архітектура і режими

Зовнішній клієнт працює з одним Coordinator через REST: створює таблицю (`POST /tables`) та виконує create-only `PUT`, `GET`, `HEAD`, ідемпотентний `DELETE` для запису. Контракт — [OpenAPI](../openapi.yaml); HTTP-обробники — [kvstore/api.py](../kvstore/api.py), перевірка даних і маршрутизація — [kvstore/coordinator.py](../kvstore/coordinator.py). `partition_key` зберігається як метадані таблиці; власника визначає пара `(table_name, key)`, а не значення цього поля ([kvstore/ring.py](../kvstore/ring.py)).

| Режим `STORAGE_MODE` | Розміщення й стан | Файли реалізації |
| --- | --- | --- |
| `single-node` | Coordinator тримає таблиці й записи в пам'яті; перезапуск втрачає їх. | [API](../kvstore/api.py), [сховище](../kvstore/storage.py) |
| `sharded` (M2) | Один Coordinator, два окремі shard-процеси. Таблиці й записи — в пам'яті; кожен запис існує лише на призначеному shard. | [Coordinator](../kvstore/coordinator.py), [кільце](../kvstore/ring.py), [shard API](../kvstore/shard.py), [HTTP-клієнт](../kvstore/shard_client.py) |
| `replicated` (M3) | Два логічні шарди, у кожного один leader і два followers; окремі SQLite бази на репліках, SQLite-каталог Coordinator та Kafka-журнал. | [топологія](../kvstore/topology.py), [leader](../kvstore/leader.py), [follower](../kvstore/follower.py), [SQLite](../kvstore/sqlite_store.py), [каталог](../kvstore/catalog.py) |

M2 і M3 — **альтернативні розгортання**, а не два одночасні шари одного сервісу. Обидва workflow застосовують шаблон до стека `capstone-application` ([M2](../.github/workflows/deploy-m2.yaml), [M3](../.github/workflows/deploy-m3.yaml)). Міграції даних M2 → M3 немає ([M3 deployment guide](../infra/application/README-m3.md)).

## ADR та архітектурні рішення

Повний перелік — [docs/adr/README.md](adr/README.md). Нижче коротко наведено **всі 20 ADR** разом із місцем реалізації; історичні припущення ADR слід звіряти з поточним шаблоном. Наприклад, ADR про M2 обирає `t3.nano`, але після проблеми з пам'яттю фактичний типовий розмір став `t3.micro` ([шаблон](../infra/application/application.yaml), [опис інциденту](../infra/application/README.md)).

### M1 — основа AWS

| ADR | Рішення | Реалізація |
| --- | --- | --- |
| [Інструмент IaC](adr/milestone-1/iac-tool.md) | AWS CloudFormation; стан стеків веде AWS. | [network.yaml](../infra/network/network.yaml), [artifacts.yaml](../infra/artifacts/artifacts.yaml), [application.yaml](../infra/application/application.yaml), [application-m3.yaml](../infra/application/application-m3.yaml) |
| [Поділ стеків](adr/milestone-1/stack-layout.md) | Мережа й застосунок мають окремий життєвий цикл; значення передаються через exports/imports. Окремо додано стек артефактів. | [мережа](../infra/network/network.yaml), [артефакти](../infra/artifacts/artifacts.yaml), [M2](../infra/application/application.yaml), [M3](../infra/application/application-m3.yaml) |
| [CIDR](adr/milestone-1/cidr-addressing.md) | VPC `10.0.0.0/16`, публічна `10.0.1.0/24`, приватні `10.0.2.0/24` і `10.0.3.0/24`. | [network.yaml](../infra/network/network.yaml) |

### M2 — API і шардування

| ADR | Рішення | Реалізація |
| --- | --- | --- |
| [API](adr/milestone-2/api-design.md) | REST/JSON і OpenAPI для клієнта та внутрішнього HTTP. | [openapi.yaml](../openapi.yaml), [Coordinator API](../kvstore/api.py), [shard API](../kvstore/shard.py) |
| [Обчислення та мережа](adr/milestone-2/application-compute.md) | Окремі EC2: публічний Coordinator і два приватні shard-хости; доступ регулюють security groups. Поточний default — `t3.micro`, 8 GiB `gp2`. | [application.yaml](../infra/application/application.yaml), [bootstrap.sh](../infra/application/bootstrap.sh) |
| [Хеш-функція](adr/milestone-2/hash-func.md) | Стабільний SHA-256 для ключів і віртуальних вузлів. | [ring.py](../kvstore/ring.py) |
| [Ключ розподілу](adr/milestone-2/partition-key-strategy.md) | SHA-256 від однозначного кодування UTF-8 пари `(table_name, key)` із 4-байтовими довжинами. | [ring.py](../kvstore/ring.py), [event.py](../kvstore/event.py) |
| [Членство в кільці](adr/milestone-2/ring-membership-m2.md) | Нові shard дозволені лише до першого успішного або невизначеного `CREATE`; повторна реєстрація того самого shard ідемпотентна. Автоматичного перенесення записів немає. | [coordinator.py](../kvstore/coordinator.py), [shard.py](../kvstore/shard.py) |
| [Одновузлове сховище](adr/milestone-2/single-node-storage.md) | Словники в пам'яті; окремий інтерфейс для операцій над записами. JSON `null` відрізняється від відсутнього запису. | [storage.py](../kvstore/storage.py), [coordinator.py](../kvstore/coordinator.py) |
| [Віртуальні вузли](adr/milestone-2/virtual-nodes-num.md) | 100 позицій на кожен фізичний shard, без додаткових EC2. | [ring.py](../kvstore/ring.py) |

### M3 — реплікація та відновлення

| ADR | Рішення | Реалізація |
| --- | --- | --- |
| [Стратегія реплікації](adr/milestone-3/replication-strategy.md) | Один leader і два followers на логічний shard; `N=3`, `W=1`, типово `R=3`. `R=1/2` — налаштовувані слабші режими. | [топологія](../kvstore/topology.py), [читання Coordinator](../kvstore/coordinator.py), [quorum.py](../kvstore/quorum.py) |
| [Синхронізація](adr/milestone-3/replica-synchronization.md) | Запис спочатку до Kafka, потім довговічно до SQLite leader; followers застосовують журнал асинхронно. | [leader.py](../kvstore/leader.py), [follower.py](../kvstore/follower.py), [kafka_log.py](../kvstore/kafka_log.py) |
| [Журнал і порядок](adr/milestone-3/log-structure-and-ordering-guarantees.md) | По одному topic з однією partition на shard; серіалізація записів leader-ом; невизначену публікацію leader зберігає й узгоджує перед новими записами. | [leader.py](../kvstore/leader.py), [event.py](../kvstore/event.py), [sqlite_store.py](../kvstore/sqlite_store.py) |
| [Схема події](adr/milestone-3/replication-event-schema.md) | Повний JSON-стан із `schema_version`, UUID `event_id`, `operation`, ідентичністю запису, версією і UTC-часом. `PUT null` не є видаленням. | [event.py](../kvstore/event.py), [models.py](../kvstore/models.py) |
| [Версії та ідемпотентність](adr/milestone-3/record-versioning-and-idempotency.md) | Версія зростає для кожного ключа; повтор тієї самої події ігнорується, конфлікт тієї самої версії зупиняє застосування. | [sqlite_store.py](../kvstore/sqlite_store.py), [leader.py](../kvstore/leader.py), [quorum.py](../kvstore/quorum.py) |
| [Видалення](adr/milestone-3/deletion-and-tombstone-strategy.md) | Постійні версіоновані tombstones; повторний DELETE повертає `204`, але може створити нову версію; повторний CREATE після видалення продовжує нумерацію. | [leader.py](../kvstore/leader.py), [sqlite_store.py](../kvstore/sqlite_store.py), [coordinator.py](../kvstore/coordinator.py) |
| [Сховище та відновлення](adr/milestone-3/replica-storage-and-recovery.md) | Незалежна SQLite база кожної репліки; WAL, `synchronous=FULL`, атомарний checkpoint наступного Kafka offset; READY після доганяння фіксованої початкової межі. | [sqlite_store.py](../kvstore/sqlite_store.py), [follower.py](../kvstore/follower.py), [leader.py](../kvstore/leader.py) |
| [Стан Coordinator](adr/milestone-3/coordinator-state-management.md) | SQLite-каталог таблиць; статична топологія логічних shard; адреси й готовність реплік — оперативний стан із періодичною реєстрацією. | [catalog.py](../kvstore/catalog.py), [topology.py](../kvstore/topology.py), [coordinator.py](../kvstore/coordinator.py), [replica.py](../kvstore/replica.py) |
| [Read Repair](adr/milestone-3/read-repair-strategy.md) | Після успішного `R=2/3` читання застарілий follower виправляється асинхронно через обмежену чергу; Kafka checkpoint не змінюється. | [read_repair.py](../kvstore/read_repair.py), [coordinator.py](../kvstore/coordinator.py), [replica.py](../kvstore/replica.py), [sqlite_store.py](../kvstore/sqlite_store.py) |
| [Kafka і довговічність](adr/milestone-3/kafka-deployment-and-durability.md) | Один KRaft broker; окрема consumer group на follower; producer `acks=all` і idempotence; topics `RF=1`, без автоматичного обмеження retention. Це спільна точка відмови. | [kafka_log.py](../kvstore/kafka_log.py), [m3-broker-setup.sh](../infra/application/m3-broker-setup.sh), [m3-create-topics.sh](../infra/application/m3-create-topics.sh) |

## Діаграми взаємодії

### M2: створення й читання запису

```mermaid
sequenceDiagram
    actor Client as Клієнт
    participant C as Coordinator
    participant R as SHA-256 кільце
    participant S as Shard-власник
    Client->>C: PUT /tables/T/records/K
    C->>R: owner(T, K)
    R-->>C: shard_id
    C->>S: PUT /internal/records/T/K
    S-->>C: 201 або 409
    C-->>Client: 201 або 409
    Client->>C: GET /tables/T/records/K
    C->>R: owner(T, K)
    C->>S: GET /internal/records/T/K
    S-->>C: значення або 404
    C-->>Client: результат або 503 при недоступності shard
```

Реалізація: [kvstore/api.py](../kvstore/api.py), [kvstore/coordinator.py](../kvstore/coordinator.py), [kvstore/ring.py](../kvstore/ring.py), [kvstore/shard_client.py](../kvstore/shard_client.py), [kvstore/shard.py](../kvstore/shard.py). Перед операціями з записами мають зареєструватися щонайменше два shard; недоступний власник дає `503` без перенаправлення на інший shard.

### M3: запис і асинхронна реплікація

```mermaid
sequenceDiagram
    actor Client as Клієнт
    participant C as Coordinator
    participant L as Leader shard
    participant K as Kafka topic shard.events
    participant D as SQLite leader
    participant F1 as Follower 1
    participant F2 as Follower 2
    Client->>C: PUT або DELETE
    C->>L: HTTP-запит до leader власного shard
    L->>D: зберегти pending event
    L->>K: опублікувати подію з версією
    K-->>L: підтверджено offset
    L->>D: застосувати подію і checkpoint атомарно
    L-->>C: успіх
    C-->>Client: 201 або 204
    par Незалежне споживання
        K-->>F1: подія
        F1->>F1: SQLite стан + checkpoint
    and
        K-->>F2: подія
        F2->>F2: SQLite стан + checkpoint
    end
```

Реалізація: [kvstore/coordinator.py](../kvstore/coordinator.py), [kvstore/replica.py](../kvstore/replica.py), [kvstore/leader.py](../kvstore/leader.py), [kvstore/event.py](../kvstore/event.py), [kvstore/kafka_log.py](../kvstore/kafka_log.py), [kvstore/follower.py](../kvstore/follower.py), [kvstore/sqlite_store.py](../kvstore/sqlite_store.py). Leader не чекає підтверджень followers. Якщо результат публікації невідомий, клієнт одержує `503`, а leader узгоджує pending event до наступного запису. Репліка може побачити опубліковану версію ще до відповіді автору запису.

### M3: quorum-читання, Read Repair і відновлення

```mermaid
sequenceDiagram
    actor Client as Клієнт
    participant C as Coordinator
    participant L as Leader
    participant F1 as Follower 1
    participant F2 as Follower 2
    Client->>C: GET або HEAD
    par R=3 за замовчуванням
        C->>L: GET versioned state
        L-->>C: стан + версія
    and
        C->>F1: GET versioned state
        F1-->>C: стан + версія
    and
        C->>F2: GET versioned state
        F2-->>C: стан + версія
    end
    C->>C: вибрати найбільшу версію; перевірити конфлікти
    C-->>Client: значення, 404 або 503
    opt Відповів застарілий follower
        C-->>F1: POST /internal/repair через чергу
        F1->>F1: умовно оновити SQLite без зміни Kafka offset
    end
```

Під час старту follower звіряє локальний checkpoint із межами Kafka, доганяє зафіксований end offset і лише потім стає `READY`; далі споживає журнал безперервно. Leader також відтворює журнал і узгоджує pending event. Див. [follower.py](../kvstore/follower.py), [leader.py](../kvstore/leader.py), [quorum.py](../kvstore/quorum.py), [read_repair.py](../kvstore/read_repair.py), [replica.py](../kvstore/replica.py). За `R=1/2` Coordinator циклічно обирає одну репліку або пару; ці режими можуть повернути застарілу версію. Нестача потрібних відповідей або конфлікт версій дає `503` ([coordinator.py](../kvstore/coordinator.py)).

## Загальна архітектура в AWS

Нижче показано **цільовий варіант M3** з [network.yaml](../infra/network/network.yaml), [artifacts.yaml](../infra/artifacts/artifacts.yaml) і [application-m3.yaml](../infra/application/application-m3.yaml). M2 використовує ту саму VPC і S3, але інший [application.yaml](../infra/application/application.yaml): Coordinator + два приватні EC2 shard, без Kafka й SQLite реплік.

```mermaid
flowchart LR
    U[Клієнт] -->|HTTP 8080; ClientCidr| C
    G[GitHub Actions] -->|CloudFormation API| CF[CloudFormation: network / artifacts / application]
    G -->|Архіви і repair token| S3[S3 versioned artifact bucket]
    CF --> VPC
    subgraph VPC[VPC 10.0.0.0/16]
        IGW[Internet Gateway]
        subgraph PUB[Публічна subnet 10.0.1.0/24]
            C[EC2 Coordinator: REST + SQLite каталог]
        end
        subgraph P1[Приватна subnet 10.0.2.0/24]
            A[EC2 A: shard-1 leader + shard-2 follower]
            X[EC2 C: два followers]
            K[EC2 Kafka: KRaft broker]
        end
        subgraph P2[Приватна subnet 10.0.3.0/24]
            B[EC2 B: shard-1 follower + shard-2 leader]
        end
        EP[S3 Gateway Endpoint]
        PUB --> IGW
        A -->|Kafka 9092| K
        B -->|Kafka 9092| K
        X -->|Kafka 9092| K
        C -->|HTTP 8081/8082| A
        C -->|HTTP 8081/8082| B
        C -->|HTTP 8081/8082| X
        A -->|реєстрація 8080| C
        B -->|реєстрація 8080| C
        X -->|реєстрація 8080| C
        A --> EP
        B --> EP
        X --> EP
        K --> EP
    end
    EP --> S3
```

| Ресурс | Створення та призначення | Реалізація |
| --- | --- | --- |
| VPC, 3 subnets, route tables, Internet Gateway | Окрема мережева основа; лише публічна subnet має default route в Інтернет. Приватні subnets у двох AZ мають локальний маршрут. | [network.yaml](../infra/network/network.yaml) |
| S3 Gateway Endpoint | Приватні EC2 завантажують артефакти з S3 без NAT і публічних IP. | [network.yaml](../infra/network/network.yaml) |
| Versioned S3 bucket із SSE-S3 і блокуванням публічного доступу | Зберігає застосунок, Kafka archive і repair token для bootstrap та повторного запуску. | [artifacts.yaml](../infra/artifacts/artifacts.yaml), [deploy-m3.yaml](../.github/workflows/deploy-m3.yaml) |
| Security groups | Обмежують вхід: клієнт і runner → Coordinator `8080`; Coordinator → репліки `8081/8082`; репліки → Kafka `9092`; репліки → приватний Coordinator `8080`. | [application-m3.yaml](../infra/application/application-m3.yaml) |
| П'ять EC2 M3 із root EBS `gp2` | 1 Coordinator (8 GiB), 3 приватні хости по 2 процеси реплік (по 8 GiB), 1 приватний Kafka broker (16 GiB). Каталог, бази реплік і Kafka дані лишаються на root volume при звичайному рестарті/оновленні. | [application-m3.yaml](../infra/application/application-m3.yaml), [m3-setup.sh](../infra/application/m3-setup.sh), [m3-broker-setup.sh](../infra/application/m3-broker-setup.sh) |
| Kafka topics `shard-1.events`, `shard-2.events` | Один partition і `RF=1` на shard; порядок подій та відтворення стану реплік. Дані одного broker не мають копії Kafka. | [m3-create-topics.sh](../infra/application/m3-create-topics.sh), [kafka_log.py](../kvstore/kafka_log.py) |
| IAM | [readonly policy](../infra/iam/readonly-policy.yaml) і [readonly role](../infra/iam/readonly-role.yaml) **визначені як шаблони**, але workflow їх не розгортає через обмеження IAM в AWS Academy. EC2 використовують **наявний** instance profile `myS3Role`; workflow використовує тимчасові AWS credentials із GitHub Secrets. | [аналіз дозволів](../labrole-analysis.md), [application-m3.yaml](../infra/application/application-m3.yaml), [deploy-m3.yaml](../.github/workflows/deploy-m3.yaml) |

На EC2 M3 код розгортається як native `systemd`-сервіси; [m3-refresh.sh](../infra/application/m3-refresh.sh) оновлює `/opt/kvstore`, а [m3-setup.sh](../infra/application/m3-setup.sh) конфігурує процеси й зберігає дані в `/var/lib/kvstore`. Статична відповідність replica ID, ролей і портів лежить у [config/m3-topology.example.json](../config/m3-topology.example.json). На M2 аналогічний цикл забезпечують [refresh.sh](../infra/application/refresh.sh) і [bootstrap.sh](../infra/application/bootstrap.sh). Root EBS налаштовано `DeleteOnTermination: true`; заміна EC2 або видалення стека може втратити локальні дані, а втрата єдиного Kafka broker може унеможливити повне відновлення ([M3 deployment guide](../infra/application/README-m3.md)).

## CI/CD

Обидва workflow запускаються **вручну** через `workflow_dispatch` в `us-east-1` ([M2](../.github/workflows/deploy-m2.yaml), [M3](../.github/workflows/deploy-m3.yaml)). Вони використовують окремі concurrency groups, але той самий application stack; запускати їх одночасно для одного середовища не слід. Авторизація AWS — тимчасові `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, `AWS_SESSION_TOKEN` із GitHub Secrets. M3 додатково потребує `M3_REPAIR_TOKEN` ([M3 guide](../infra/application/README-m3.md)).

| Крок | M2 | M3 | Файл |
| --- | --- | --- | --- |
| 1. Checkout і Python 3.11 | Отримати код і середовище збірки. | Так само. | [deploy-m2.yaml](../.github/workflows/deploy-m2.yaml), [deploy-m3.yaml](../.github/workflows/deploy-m3.yaml) |
| 2. Статична перевірка | `bash -n` скриптів і `cfn-lint` мережі, S3, M2 application. | Те саме для M3-скриптів і M3 application. | [M2 workflow](../.github/workflows/deploy-m2.yaml), [M3 workflow](../.github/workflows/deploy-m3.yaml) |
| 3. Збірка | Архів Python-коду й сумісних Linux wheels для CPython 3.11. | Аналогічний M3 архів; додатково Kafka 4.3.2 із перевіркою SHA-512. | [build_artifact.sh](../infra/application/build_artifact.sh), [deploy-m3.yaml](../.github/workflows/deploy-m3.yaml) |
| 4. AWS context | Підключення тимчасових credentials, перевірка STS і визначення IPv4 runner як `/32`. | Так само. | [M2 workflow](../.github/workflows/deploy-m2.yaml), [M3 workflow](../.github/workflows/deploy-m3.yaml) |
| 5. IaC і публікація | Розгорнути `capstone-network`, `capstone-artifacts`; завантажити архів до S3. | Те саме + Kafka archive і зашифрований repair token. | [network.yaml](../infra/network/network.yaml), [artifacts.yaml](../infra/artifacts/artifacts.yaml), [workflows](../.github/workflows/deploy-m3.yaml) |
| 6. Application stack | Розгорнути Coordinator і 2 shard EC2; `ArtifactRevision` ініціює refresh на оновленні. | Розгорнути Coordinator, 3 replica hosts і broker; завантаження S3-артефактів через user data і `systemd`. | [application.yaml](../infra/application/application.yaml), [application-m3.yaml](../infra/application/application-m3.yaml), [m3-refresh.sh](../infra/application/m3-refresh.sh) |
| 7. Smoke check | Дочекатися `/health`; створити CI-таблицю й перевірити, що читання доходить до shard та повертає `not_found`. | Дочекатися `/health` і `/ready`; для обох логічних shard перевірити quorum-читання, `PUT` і подальше `GET`. | [deploy-m2.yaml](../.github/workflows/deploy-m2.yaml), [deploy-m3.yaml](../.github/workflows/deploy-m3.yaml) |

Workflow **не запускають повний набір Python unit/integration tests чи YCSB**: їхній автоматичний бар'єр складається зі статичної перевірки та AWS smoke check. Окремі тести реалізації розміщено в [tests/](../tests/); локальний Kafka-сценарій — [docker-compose.m3.yml](../docker-compose.m3.yml) і [scripts/create_m3_topics.sh](../scripts/create_m3_topics.sh). Методика й результати навантаження — [benchmark/ycsb/README.md](../benchmark/ycsb/README.md) та [benchmark/ycsb/results/](../benchmark/ycsb/results/).

## Межі поточної реалізації

- У M2 немає довговічного сховища, реплікації та перенесення даних при зміні кільця ([README](../README.md), [ADR](adr/milestone-2/ring-membership-m2.md)).
- У M3 топологія статична, Coordinator один, автоматичного вибору нового leader немає. `R=3` потребує відповіді всіх трьох реплік власного shard; `R=1/2` допускає застаріле читання ([ADR](adr/milestone-3/replication-strategy.md), [coordinator.py](../kvstore/coordinator.py)).
- Один Kafka broker і root volumes із `DeleteOnTermination` не забезпечують стійкості до втрати всього розгортання. Без повної Kafka-історії нова репліка не відновиться; каталог таблиць окремий від журналу записів ([ADR Kafka](adr/milestone-3/kafka-deployment-and-durability.md), [ADR стану Coordinator](adr/milestone-3/coordinator-state-management.md)).
- Докази M3 фіксують [успішний запуск і відновлення після відмови follower](evidence/m3-follower-recovery-20261204.md), але не є перевіркою поточного стану AWS-акаунта. Пункт про AWS-демонстрацію у [tasks.md](../openspec/implement-replicated-store/tasks.md) ще не позначено виконаним.
