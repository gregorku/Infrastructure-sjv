# Návrh implementace R39 — S0a / S0b

**Stav dokumentu:** schválený návrhový text (6. revize). Pravidla R39 / Q* se nemění.
Datum textu: 2026-12-02 (doplnění §3.1b). **Aktuální stav kódu: 31. 12. 2026** (zdrojový head `0041_meter_installation_display`). Historický stav tabulky 22. 12. 2026 zůstává níže jako tehdejší evidence. Historický stav kódu 2026-12-03 zůstává v §1. Historické izolované výsledky 19. 12. 2026 patřily headu `0031`.
Závazné zdroje: [data-contract.md](data-contract.md), [decisions.md](decisions.md) (R39), [database-design.md](database-design.md), [data-ingestion.md](data-ingestion.md), [next-steps.md](next-steps.md), [project-state.md](project-state.md).

Tento dokument **nemění** společný datový kontrakt. Implementace probíhá po krocích §9 (M1…).
Zachována je osa 5./6. revize (trigger ≠ invalidace).

### Stav implementace (aktuální evidence 22. 12. 2026)

| Etapa | Stav |
| --- | --- |
| M1 `meter_daily_values` + trigger (`0008`) | **HOTOVO v kódu** |
| M1b fronta + enqueue (`0009`), Q12 B | **HOTOVO v kódu** (writer enqueue zatím ne) |
| M2 `raw_telegram_daily` (`0010`), commit `867b17a` | **HOTOVO v kódu** |
| Q11 COMMIT per meter (A) | **schváleno** |
| M3 close + consumer (`0011`) | **HOTOVO v kódu**; izolované PG IT 19. 12. 2026 PASS; provozní scheduler ne |
| Alembic head | historický stav tabulky 2026-12-03: **`0018_close_meter_day_select`**. Historický head 19. 12. 2026: `0031_ingest_rejections_mqtt_delivery`. Aktuální zdrojový kód má Alembic head `0041_meter_installation_display` · **IMPLEMENTOVÁNO · NEOVĚŘENO**. Izolovaný běh 30. 12. 2026 zůstal na `0039_install_initial_lock_all` · **IMPLEMENTOVÁNO · IZOLOVANĚ OVĚŘENO**. Izolované ověření není nasazení na živou databázi a nedokládá head 0041. Alembic head produkční databáze je **NEOVĚŘENO**. SQL kontrola 31. 12. 2026 doložila 2 699 uložených telegramů z 90 různých měřidel a head tím nedoložila. Historický poslední doložený stav živé testovací DB zůstává `0034_provision_role` · ověřeno 28. 12. 2026. Migrace 0035–0041 na produkční databázi jako aplikované doložené nejsou |
| Izolované PG IT | **IZOLOVANĚ OVĚŘENO 22. 12. 2026** na head `0032` podle doložených výsledků v [project-state.md](project-state.md). Historický PASS 19. 12. 2026 byl na headu `0031`. Historický stav 2026-12-03: NEOVĚŘENO na 0011 |
| M3 předimplementační revize | **HOTOVO** |
| Writer reading→enqueue | nezačato (mimo M3). Provozní close scheduler chybí |
| M4 36m retence keepra | SQL funkce `sjv_retain_raw_telegram_daily` existuje. Provozní scheduler chybí. Unikátní `raw_telegrams` mají v SQL 24měsíční mazání |

§1 níže je **historický snapshot** analýzy (kolem head 0007 / před M1). Kde koliduje s tabulkou výše, platí tabulka a [project-state.md](project-state.md). Návrhová pravidla §3–§14 zůstávají závazná.

---

## 1. Shrnutí historického stavu (ověřeno v kódu k 2026-12-03)

Aktuální stav je v tabulce nahoře. TX2 dnes zapisuje `raw_telegrams`. Tento oddíl zůstává historickým snapshotem.

### 1.1 Alembic

| Revize | Soubor |
| --- | --- |
| Head **`0007_source_time_uint`** (tehdejší snapshot) | řetěz `0001`…`0007`. Pozdější historický head po M3: `0011_meter_daily_close`. Aktuální head je v tabulce nahoře |

Tabulky vznikají z `app/backend/sjv_db/metadata.py` přes `0001_ingest_schema` (ne z DDL v `0001_post.sql`); M1–M2 přidávají objekty v 0008–0010.

### 1.2 `raw_telegrams` (`metadata.py`)

- PK `(id, partition_month)`; partition `RANGE (partition_month)`.
- `partition_month = date_trunc('month', anchor_at AT TIME ZONE 'UTC')::date`.
- Sloupce mimo jiné: `meter_key`, `meter_id` (nullable FK → `meters`), `access_number`, `canonical_frame`, `frame_hash`, `anchor_at`, `time_source`, `first_server_received_at`, `decode_status`, `receipt_count`, `capture_device_ids`.
- **Žádný** sloupec kalendářního dne, **žádný** „daily keeper“ příznak, **žádný** `created_at` na raw.
- Indexy mimo PK: žádné.

### 1.3 `telegram_dedup_keys`

- Exclusion `ex_telegram_dedup_keys_window` na `(meter_key, access_number, frame_hash, dedup_window &&)`.
- FK na `raw_telegrams (id, partition_month)`.
- Retence 60 dní (docs); mazání v kroku před `raw_telegrams`.

### 1.4 `meter_readings` / `reading_provenance`

- Implementovány v metadata; trigger `sjv_meter_readings_protect` povolí UPDATE jen `receipt_count`, `capture_device_ids`, `superseded_at`.
- `quality ∈ {valid, suspect, invalid}`; `reading_kind`; `source_key` UNIQUE.
- `raw_telegram_id` / `decoded_observation_id` **bez** FK (souhrn, ne vazba na retenci).
- `reading_provenance`: 1:1 na `reading_id`, trvale.

### 1.5 `meter_daily_values`

- **Historicky (snapshot):** nebylo v migracích 0001–0007 (docs `first_value`/`last_value`/…).
- **Historicky (2026-12-03):** tabulka + trigger v **0008** (M1). Close + consumer v **0011** (M3, kód; IT tehdy NEOVĚŘENO). Aktuální izolovaný M3 PASS 19. 12. 2026 je v tabulce nahoře.

### 1.6 Retence `sjv_retain_ingest_month` (`0003_post.sql`)

- Komentář a cutoff: **výhradně `interval '24 months'`** (UTC month trunc v `sjv_retention_month_ok`).
- Historický snapshot §1.6 popisuje stav před `0021`. Aktuální SQL: `0021_post.sql` drží 24měsíční mazání `raw_telegrams` a 36měsíční `sjv_retain_raw_telegram_daily`. Scheduler chybí.
- Top-level procedura `sjv_retain_ingest_month` / `sjv_retention_record_failure` běží **právy volajícího** (bez `SECURITY DEFINER`, bez `SET`) — nutné kvůli `COMMIT` uvnitř.
- Mazání / detach / zápis `retention_log` dělají helpery **`SECURITY DEFINER`**, owner `sjv_owner`, `SET search_path = public`.
- `EXECUTE` na veřejné retenční procedury: jen `sjv_maintenance` (+ vlastník). `PUBLIC` revoked.
- Kroky: `message_keys` → … → `telegram_dedup_keys` → `raw_telegrams`.
- Odklad: `decode_queue`, `decoded_without_reading`, `payload_references`.

### 1.7 Runtime zápis

- `evaluator.py` / `payloads.py`: **ne** INSERT do `raw_telegrams` ani `meter_readings`.
- Žádná logika `Europe/Prague` day v `app/backend` SQL/Python (jen UTC pro partition/retenci).

### 1.8 Role a granty (ověřeno)

**Existující role** (`postgresql/docker-entrypoint-initdb.d/20-roles.sql`):
`sjv_owner`, `sjv_api`, `sjv_collector`, `sjv_worker`, `sjv_maintenance`, `sjv_readonly` (+ `pgbackrest`).
`ALTER DEFAULT PRIVILEGES FOR ROLE sjv_owner` → `SELECT` na nové tabulky/sekvence pro `sjv_readonly`.

**Existující granty relevantní pro S0a/S0b** (`0001_post.sql`, `0003_post.sql`, `0006_post.sql`):

| Role | Co má dnes (relevantní) |
| --- | --- |
| `sjv_collector` | `SELECT, INSERT` na `raw_telegrams`, `telegram_dedup_keys`, …; **nemá** grant na `meter_readings` / `reading_provenance` |
| `sjv_api` | `INSERT` na `decode_queue`; (snapshot) denní tabulky tehdy neexistovaly. Později SELECT na M1/M2 daily; aktuální stav je v tabulce nahoře |
| `sjv_worker` | jen `decode_queue` SELECT/UPDATE pokusů/DELETE; **v migracích 0001–0007 nemá INSERT na `meter_readings`** (cíl docs: worker zapisuje odečty — grant **zatím chybí**) |
| `sjv_maintenance` | `EXECUTE` retence + `sjv_create_month_partition` |
| `sjv_readonly` | default `SELECT` na tabulky vlastníka |
| `sjv_owner` | vlastník schématu, Alembic, DEFINER funkcí |

Granty na `meter_daily_values` / `raw_telegram_daily` (SELECT) **existují** od M1/M2; close/consumer EXECUTE pro `sjv_maintenance` od **0011**; 36m EXECUTE — M4.

### 1.9 Testy

- `retention_tests.py`: 24měsíční cutoff a drop `raw_telegrams` partition; očekávaný head v suite = aktuální Alembic head (0011).

---

## 2. Rozdíly R39 vs současná implementace

| Požadavek R39 | Současný kód / metadata | Stav |
| --- | --- | --- |
| Denní historie: 1 hodnota / měřidlo / den `Europe/Prague` | tabulka chybí | chybí |
| Neomezená retence denní historie | — | chybí |
| Carry-forward + odlišitelná provenience | — | chybí |
| Nikdy nula jako náhrada chybějícího odečtu | — | chybí (pravidlo) |
| Neplatný vstup nepřepíše platnou denní hodnotu | — | chybí |
| Bez hodinové historie pro UI | žádná hodinová tabulka | OK (neexistuje) |
| Poslední wM-Bus telegram / měřidlo / den | unikátní telegramy (dedup okno), bez denního výběru | nesoulad |
| Retence telegramů 36 měsíců | `raw_telegrams` drop po 24 měsících | nesoulad |
| Původní binární payload | sloupec `canonical_frame` v schema | schema ano; runtime zápis ne |
| Spotřeba respektuje výměny R31 | `meter_installations` / replacement v `0014`/`0015` | schema HOTOVO; spotřební skládání až po writer/API |

---

## 3. Návrh cílového modelu — denní historie (S0b schema)

### 3.1 Doporučené schéma `meter_daily_values`

Nahradit dokumentovaný návrh `first_value`/`last_value` schématem přímo mapovaným na R39:

| Sloupec | Typ | Význam |
| --- | --- | --- |
| `meter_id` | `bigint NOT NULL` → `meters` | identita **fyzického** měřidla |
| `day` | `date NOT NULL` | kalendářní den **`Europe/Prague`** |
| `value` | `numeric(18,6) NOT NULL` | kumulativní stav pro zobrazení/spotřebu |
| `value_origin` | `text NOT NULL` | `observed` \| `carried_forward` |
| `quality` | `text NOT NULL` | **pouze** dokumentace uzavřené denní hodnoty; vždy `valid` (viz níže) |
| `source_reading_id` | `bigint NOT NULL` → `meter_readings` | **vždy** ID **původního skutečného validního** cumulative odečtu téhož `meter_id` |
| `carried_from_day` | `date NULL` | jen u `carried_forward`: den, **ze kterého se hodnota přebírá** |
| `measured_at` | `timestamptz NULL` | u `observed`: `meter_readings.measured_at`; u carry: čas kořenového odečtu |
| `unit` / `quantity` | `text NULL` | kopie z odečtu |
| `computed_at` | `timestamptz NOT NULL` | čas uzávěrky / přepočtu |
| `computation_reason` | `text NOT NULL` | `daily_close` \| `late_arrival` \| `correction` \| `replacement_recompute` \| … |
| `row_version` | `integer NOT NULL DEFAULT 1` | monotónní při skutečné změně odvozených polí |

**PK:** `(meter_id, day)`.

**Zdroj uzavřené denní hodnoty (R39 / close):** smí být odvozena **jen** z reading s
`quality = 'valid'` ∧ `reading_kind = 'cumulative'` ∧ `superseded_at IS NULL` (+ time eligibility §5.2).

**Sloupec `quality` na denní tabulce:** nemá vlastní životní cyklus suspect/invalid. Uzavřený den **není** místo pro nevalidní projekci.
**Doporučení:** ponechat sloupec pro explicitní kontrakt zobrazení, ale
`CHECK (quality = 'valid')` — **nepovolovat** `suspect`/`invalid` v `meter_daily_values`.
(Širší enum by umožnil uložit nevalidní denní hodnotu; to je v rozporu s R39. Důvod pro širší enum **není** — zamítnuto.)

**CHECK (návrh — provenience + quality):**

```text
quality = 'valid'
value_origin IN ('observed', 'carried_forward')

value_origin = 'observed'
  → source_reading_id IS NOT NULL
  → carried_from_day IS NULL

value_origin = 'carried_forward'
  → source_reading_id IS NOT NULL
  → carried_from_day IS NOT NULL
  → carried_from_day < day
```

**Co CHECK / FK vynutí a co ne:**

| Pravidlo | Vynutitelné? |
| --- | --- |
| `quality = 'valid'` | ano CHECK |
| `source_reading_id` NOT NULL | ano |
| `carried_from_day` jen u carry a `< day` | ano |
| reading existuje | FK → `meter_readings(id)` |
| reading patří **stejnému** `meter_id` | **ne** samostatnými FK — viz §3.1b |
| reading je valid/cumulative/not superseded | **ne** čistě FK — trigger §3.1b + close M3 |
| hodnota = `primary_value` kořene | procedura close + IT |

### 3.1b Shoda `meter_id` se zdrojovým reading (integrita)

**Ověřeno v `metadata.py`:** `meter_readings.meter_id` → `meters.id` (NOT NULL); `meter_readings.id` je samostatné PK.
Samostatné FK `daily.meter_id → meters` a `daily.source_reading_id → meter_readings(id)` **nezaručují** `readings.meter_id = daily.meter_id`.

| Varianta | Popis | Mění `meter_readings`? | Verdikt |
| --- | --- | --- | --- |
| Složená FK `(meter_id, source_reading_id) → meter_readings(meter_id, id)` | vyžaduje UNIQUE/PK `(meter_id, id)` nebo `(id, meter_id)` na readings | **ano** (nový unique index) | odložit (Q14); ne v M1 |
| **BEFORE INSERT/UPDATE trigger** na `meter_daily_values` | ověří při zápisu denního řádku podmínky níže | **ne** | **doporučeno v M1** |
| Jen kontrola v `sjv_close_meter_day` | chrání happy-path; nechrání přímý DML ownera | ne | doplněk M3, **ne** jediná pojistka |

**Co trigger v M1 ověřuje při INSERT/UPDATE `meter_daily_values`:**

1. existenci zdrojového readingu (`source_reading_id`),
2. shodu `reading.meter_id = daily.meter_id`,
3. `reading.quality = 'valid'`,
4. `reading.reading_kind = 'cumulative'`,
5. `reading.superseded_at IS NULL`.

**Oddělení odpovědnosti (trigger ≠ invalidace):**

1. Trigger zajišťuje **integritu v okamžiku zápisu** denního řádku. Nezaručuje, že zdrojový reading zůstane způsobilý po celou dobu existence denního řádku.
2. Následná změna `meter_readings.superseded_at` nebo jiné zneplatnění readingu **musí** řešit samostatný mechanismus:
   - **M1b:** trvalá invalidace přes frontu požadavků (§12),
   - **M3:** přepočet denní projekce (§5.4) a kontrola, že žádný denní řádek nezůstává závislý na neplatném nebo superseded readingu.
3. Trigger v M1 **není náhradou** za invalidaci a přepočet v M1b/M3. Rozsah M1 (DDL + trigger + granty) se tím nemění.

**Závěr pro M1:** trigger na denní tabulce (bez změny `meter_readings`) zabrání přiřazení readingu jiného měřidla i neeligible kořene při INSERT/UPDATE. Složená FK = volitelná pozdější zpřísnění (Q14).

### 3.2 Závazná sémantika carry-forward a provenience

1. **`source_reading_id` vždy** ukazuje na **původní skutečný validní** řádek `meter_readings` (`quality = 'valid'`, `reading_kind = 'cumulative'`, `superseded_at IS NULL` v okamžiku odvození).
   U řetězu carry D0(observed) → D1(carry) → D2(carry) mají D1 i D2 **stejné** `source_reading_id` (= reading z D0), **nikoli** „reading“ denní hodnoty.
2. **`carried_from_day`** = den, ze kterého se při tomto výpočtu hodnota přebírá (typicky `day - 1`, pokud ten den má řádek; při mezeře může být starší den s existujícím daily řádkem — viz algoritmus). Nesmí odkazovat na budoucnost ani na sebe.
3. **Late arrival / korekce:** po vložení nového validního odečtu pro den `D` se přepočítá den `D` a **všechny následující** dny `> D` téhož `meter_id`, jejichž aktuální `value_origin = 'carried_forward'` **nebo** které by po změně kořene musely změnit `source_reading_id` / `value`.
   - Přepočet **nesmí** měnit řádky `meter_readings` ani `reading_provenance`.
   - Mění jen odvozené `meter_daily_values` (`value`, `value_origin`, `source_reading_id`, `carried_from_day`, `computed_at`, `computation_reason`, `row_version`).
4. **Chybějící historie:** pokud pro den `D` neexistuje valid cumulative reading **a** neexistuje žádný předchozí doložitelný daily/`reading` kořen → **nevkládat** řádek. **Žádný odhad, žádná nula jako filler.**
5. **Nula:** `value = 0` je přípustná **jen** jako `observed` z reading s `primary_value = 0`. Carry s nulou jen pokud kořenový reading má 0.
6. **Invalid / suspect** po platném: denní `observed` se **nepřepisuje**; invalid se do výběru „posledního platného“ nezařazuje.
7. **Superseded:** denní řádek **nesmí** zůstat s `source_reading_id` na superseded reading — §5.4 + fronta §12.

### 3.3 Výměna měřidla a hranice platnosti (R31)

- Denní řada je vázaná na **`meter_id` (fyzické měřidlo)**, ne na byt.
- **Nepřevádět** `value` ze starého `meter_id` na nové. Nové měřidlo začíná vlastní řadou; `initial_value` instalace ≠ carry ze starého počítadla.
- Carry-forward **nesmí** překročit hranici výměny: u nového měřidla před prvním valid reading **nevytvářet** carry ze starého `meter_id`.
- Spotřeba bytu skládá denní hodnoty instalovaných měřidel v období (až existují `meter_installations` — **v migracích 0001–0007 chybí**).
- Do existence instalací v DB: close jen per `meter_id`; pravidla výměny zůstávají závislostí na budoucí migraci (viz Q10).

### 3.4 Provenience na řádku vs vazební tabulka

**Doporučení:** provenience na řádku `meter_daily_values` (`value_origin` + `source_reading_id` + `carried_from_day`).
`reading_provenance` už drží trvalý souhrn pro odečet; denní řádek odkáže reading.
Volitelně později `meter_daily_value_events` pro audit přepočtů — **ne** první krok.

### 3.5 Ochrana zápisu

- Jediný zapisovatel: `sjv_close_meter_day` (a případně úzká korekční procedura) — viz §11.
- Trigger analogický `sjv_meter_readings_protect` **nebo** revoke INSERT/UPDATE/DELETE od všech aplikačních rolí kromě vlastníka + EXECUTE na proceduru.
- Aplikace / collector / API **nesmí** ad hoc UPDATE `value`.

### 3.6 Idempotence uzávěrky

- `INSERT … ON CONFLICT (meter_id, day) DO UPDATE` jen při změně odvozených polí; jinak beze změny `row_version`.
- Stejný vstup → stejný výsledek.

---

## 4. Návrh retence telegramů (S0a) a význam času

### 4.1 Časové koncepty — ověřený význam (nesměšovat)

| Koncept | Kde | Ověřený význam |
| --- | --- | --- |
| Čas zachycení rádiového rámce (odhad) | docs: `captured_at_est`; DB raw: **`anchor_at`** | Odhad času zachycení; u dedup = kotva okna. **Není** „čas pořízení z měřidla“ ani garance wall-clock. Výpočet dle priority `boot_epoch` → `device_clock` → `server_only` ([data-ingestion.md](data-ingestion.md) Časový model; [database-design.md](database-design.md): „odhad času zachycení prvního příjmu“). |
| Kvalita / druh kotvy | `raw_telegrams.time_source` / observation `time_source` | `boot_epoch` \| `device_clock` \| `server_only` (docs + návrh schema). U `server_only` je `captured_at_est = server_received_at` s neomezenou nejistotou; dedup klíč se **nevkládá**. |
| Čas koncentrátoru / zařízení | `SourceTime` v kontraktu | `device_rx_unix_ms` ← wire `rx.unix_ms`; `tx_at` ← wire `tx.at` (UTC); `rx_*` / `age_ms`. Kontrakt: „časová pole, která zdroj skutečně poslal“ ([data-contract.md](data-contract.md) §2.1; `contract.py`; `wire_esp.py`). |
| Čas přijetí VPS | `Envelope.server_received_at`; payload/receipt `server_received_at` / `received_at`; raw **`first_server_received_at`** | Autorativní čas příjmu na serveru. Wire parser normalizuje `received_at` na UTC (`wire_esp.py`). |
| Čas vytvoření DB záznamu | u raw **neexistuje** `created_at`; u readings `created_at` | Nelze použít `created_at` raw pro výběr keepra. |
| Čas odečtu pro spotřebu | `meter_readings.measured_at` + `time_basis` | Preferovaně hodiny měřidla; jinak `anchor_at` telegramu jako `capture_estimate` ([data-ingestion.md](data-ingestion.md) Dekódování). |

**Důsledek:** `anchor_at` **nesmí** být popisován jako „čas pořízení telegramu měřidlem“. Je to **odhad zachycení** s důvěryhodností podle `time_source`. Společný kontrakt **neobsahuje** pole `anchor_at`; to vzniká až při ingest/dedup logice (dnes v docs, runtime zápis raw z evaluatoru ještě není).

### 4.2 Proč ne `UNIQUE (meter_id, day)` na `raw_telegrams`

1. `meter_id` je **NULL** u neznámého měřidla.
2. Den v `Europe/Prague` v tabulce **neexistuje**; partition je UTC měsíc `anchor_at`.
3. FK `telegram_dedup_keys` → `(id, partition_month)`; mazání „staršího téhož dne“ rozbíjí dedup/decode.
4. `decode_queue` FK na raw; odklad retence.
5. R39 chce jeden **keeper** za den; vrstva A drží unikátní telegramy v dedup okně.

### 4.3 Doporučený model (dvě vrstvy)

**Vrstva A — `raw_telegrams`:** beze změny klíče/dedup; retence **24m** kotvy (stávající větev).

**Vrstva B — `raw_telegram_daily` (návrh):**

| Sloupec | Význam |
| --- | --- |
| `meter_id` / `meter_key` | identita (viz Q2) |
| `day` | kalendářní den keepra — viz §4.5 |
| `canonical_frame` | **kopie** binárního payloadu |
| `frame_hash`, `access_number`, `time_source`, … | metadata |
| `anchor_at`, `first_server_received_at`, `source_raw_telegram_id` | provenience výběru |
| `capture_device_ids` | přijímače |

### 4.4 Deterministický výběr denního keepra (návrh pravidla)

Pravidlo používá **jen existující** sloupce raw / kontraktní časy uložené do raw. **Nezavádí** nové wire pole.

Tři oddělené kroky — **nesměšovat** důvěryhodnost s chronologií:

#### A. Použitelnost časového zdroje (filtr, ne řazení)

| `time_source` | Role času | Použitelnost pro chronologii keepra |
| --- | --- | --- |
| `boot_epoch` | odhad **zachycení** (`anchor_at` = epocha + uptime) | **důvěryhodný kandidát** — `anchor_at` smí soutěžit o „nejnovější“ |
| `device_clock` | odhad **zachycení** (`anchor_at` z hodin zařízení + offset) | **důvěryhodný kandidát** — stejně; **ne** automaticky horší než `boot_epoch` |
| `server_only` | `anchor_at` ≈ **čas přijetí VPS**, ne rádiové zachycení | **není** čas zachycení; do chronologie důvěryhodných **nevstupuje** |
| `NULL` / neznámé | neurčeno | jako nedůvěryhodné — mimo chronologii důvěryhodných |

`boot_epoch` a `device_clock` jsou **oba** důvěryhodné odhady zachycení (různá metoda, ne různé pořadí „vždy lepší“). **Není správné** řadit nejdřív celou třídu `boot_epoch` před celou třídou `device_clock` bez ohledu na `anchor_at`.

#### B. Určení kalendářního dne

Jen pro důvěryhodné kandidáty (§A): mapování `day` dle §4.5 (návrh: Prague den z `anchor_at`).
Pro `server_only` nelze z kontraktu bezpečně odvodit den **rádiového** vysílání — viz **Q3** (nevybírat den odhadem; neinventovat wire pole).

**Kandidáti dne `D` pro měřidlo M:** důvěryhodné raw řádky M, jejichž spočtený `day = D`.

#### C. Chronologické pořadí „poslední“ (jen mezi důvěryhodnými téhož dne)

Sestupně, první vyhraje:

1. vyšší `anchor_at` (nejnovější důvěryhodný odhad zachycení),
2. při shodě `anchor_at`: vyšší `first_server_received_at` (NULL jako nejnižší),
3. při další shodě: vyšší `id`.

**`server_only`:**

- Nesoutěží v kroku C proti důvěryhodným.
- Pokud pro `(M, D)` existuje alespoň jeden důvěryhodný kandidát → keeper je vítěz C; `server_only` se ignoruje.
- Pokud **žádný** důvěryhodný kandidát neexistuje → **nevyplňovat** keeper odhadem z `server_only` jako by šlo o čas zachycení; další postup je **Q3** (vynechat den / oddělené rozhodnutí po změně kontraktu — tento návrh to neschvaluje).

**Scénáře:**

| Situace | Chování |
| --- | --- |
| Více koncentrátorů, **stejný** frame (dedup) | jeden `raw_telegrams`; daily ukazuje na něj; `capture_device_ids` dle ingestu |
| Stejný telegram přijat víckrát | duplicate / receipt_count; keeper beze změny obsahu frame |
| **Různé** důvěryhodné telegramy téhož dne | keeper = max `anchor_at` (pak server_received, id) — bez preference třídy `boot_epoch` vs `device_clock` |
| Pozdější `device_clock` vs dřívější `boot_epoch` | vyhraje **pozdější** `anchor_at` |
| Opožděné doručení důvěryhodného raw | pokud vyhraje C pro den `D`, daily se nahradí; starý raw zůstává ve vrstvě A |
| Jen `server_only` ten den | **Q3** — nechat otevřené; nepretendovat čas zachycení |

**Denní hodnota (S0b)** se **neřídí** tímto řazením telegramů: řídí se `meter_readings.measured_at` (§5).

### 4.5 Kalendářní den keepra a otevřená mezera kontraktu

**Návrh výchozího mapování dne** (vyžaduje schválení Q3):

```text
day = (anchor_at AT TIME ZONE 'Europe/Prague')::date
```

**Omezení doložená zdroji:**

- Při `server_only` je `anchor_at` ≈ čas VPS → den může být den **doručení**, ne den rádiového vysílání.
- Kontrakt/`SourceTime` **negarantuje** wall-clock čas zachycení na rádiu bez epochy/`unix_ms`.
- **Nevymýšlet** nové pole ve wire ani v `SourceTime` bez změny [data-contract.md](data-contract.md).

Pokud schválení vyžaduje „den podle skutečného RX“, je nutná **změna kontraktu / ingestu** (otevřený bod Q3) — tento návrh ji neprovádí.

### 4.6 Retence 36 měsíců — přesný cutoff (návrh, kalendář `Europe/Prague`)

**Oddělená procedura** `sjv_retain_raw_telegram_daily(month_start date)` — **ne** změna cutoffu uvnitř `sjv_retain_ingest_month`.

Denní keeper používá kalendářní dny **`Europe/Prague`**, proto retenční měsíc keepra musí být ve **stejné** zóně. (Stávající 24m ingest větev zůstává na UTC month trunc dle `sjv_retention_month_ok` — **neměnit** v S0a.)

**Definice měsíce keepra:**

- `day` v `raw_telegram_daily` = Prague `date`.
- `month_start` = první den kalendářního měsíce v Prague: `date_trunc('month', day)::date` (u typu `date` je trunc kalendářní měsíc data; data už jsou Prague dny).
- Parametr procedury musí být první den měsíce; jinak exception (vzor 24m).

**Cutoff (návrh):**

```text
cutoff := (
  date_trunc('month', (now() AT TIME ZONE 'Europe/Prague'))
  - interval '36 months'
)::date
```

| Pravidlo | Chování |
| --- | --- |
| Zachovat | měsíce `month_start >= cutoff` (včetně **celého** měsíce cutoffu) |
| Mazat | jen `month_start < cutoff` |
| Začátek měsíce | první běh po Prague půlnoci 1. dne: `date_trunc` posune „aktuální měsíc“; cutoff posune o jeden měsíc; dříve chráněný měsíc těsně pod novým cutoffem se stane mazatelným |
| Přelom roku | stejná aritmetika interval měsíců (ne „rok − 3“) |
| Idempotence | opakovaný běh na již prázdném měsíci → 0 řádků / no-op; `month_start >= cutoff` → odmítnout (exception), data nemazat |
| DST | retence pracuje s `date` / month trunc Prague „wall“ přes `AT TIME ZONE`; nepřepočítává `timestamptz` půlnoc znovu z raw |

**Příklad:** běh když je v Prague 2026-12-02 → aktuální měsíc 2026-12-01 → cutoff = 2023-12-01 → mazatelný je **2023-11-01** a starší; **2023-12-01** zůstává celý.

**Výslovné vymezení „36 měsíců“ (návrh):**

| Tvrzení | Význam |
| --- | --- |
| Minimální doba uchování | **36 kalendářních měsíců** keepra vůči Prague month trunc „teď“ |
| Granularita | mazání **po celých kalendářních měsících** `Europe/Prague`, ne po jednotlivých dnech |
| Cutoff měsíc | celý měsíc `cutoff` **zůstává** (`month_start >= cutoff`) |
| Skutečná doba | proto **může být delší než 36 měsíců** (až téměř 37 měsíců minus 1 den podle data běhu uvnitř měsíce) — **ne** „přesně 36 měsíců“ |
| DST / přelom roku | aritmetika `interval '36 months'` na Prague month start; IT na 1. den měsíce a lednový zlom (§7) |
| `raw_telegrams` 24m UTC | **nemění se** v této fázi (stávající `sjv_retention_month_ok`) |
| `meter_daily_values` | **neomezená** retence; retenční procedura je **nesmí** mazat |

**Co zůstává 24m (UTC, stávající kód):** `sjv_retain_ingest_month` včetně `raw_telegrams`.
**Co je 36m (Prague, návrh):** pouze `raw_telegram_daily`.
**Nepřenášet** payload/receipt/observations automaticky na 36m v S0a (Q5).

### 4.7 Změny vůči `sjv_retain_ingest_month`

- **Neměnit** 24m kroky v rámci S0a.
- Přidat oddělenou 36m proceduru + vlastní advisory lock id (≠ `83422027`) + vlastní log (nebo rozšířený `retention_log` s odděleným `scope` — rozhodnutí při implementaci).
- Odklady 24m větve u raw **ponechat**.

---

## 5. Návrh denní uzávěrky (S0b)

### 5.1 Forma

**Doporučení:** SQL procedura `sjv_close_meter_day(target_day date)` (+ volitelně `sjv_close_meter_day_range` / per-meter varianta) vlastník `sjv_owner`, vzor retence:
- top-level s právy volajícího **pokud** potřebuje `COMMIT` po měřidle;
- nebo jedna TX na celý den + DEFINER helpery na zápis.

**Ne** nový Compose/scheduler v tomto návrhu.

### 5.2 `measured_at` a `time_basis` — ověřený význam

**Schema (`metadata.py`, doložené):**

| Pole | Typ / constraint | Poznámka |
| --- | --- | --- |
| `measured_at` | `timestamptz` (`TZ`), **nullable** (bez `nullable=False`) | čas použitý pro řadu odečtu |
| `time_basis` | CHECK IN (`meter_clock`, `capture_estimate`, `source_time`, `manual`) | **druh** původu `measured_at`, ne chronologické pořadí |
| `time_source` | `text` **bez** enum CHECK na `meter_readings` | u raw/observations docs: `boot_epoch`/`device_clock`/`server_only`; na readings zatím volný text |
| `primary_value` | `numeric(18,6)`; cumulative ⇒ NOT NULL (CHECK `cumulative_value`) | |

**Dokumentovaný výpočet při dekódování** ([data-ingestion.md](data-ingestion.md) Dekódování) — runtime zápis readings z evaluatoru **dosud není**:

1. čas z hodin měřidla, je-li věrohodný → `time_basis = meter_clock`;
2. jinak `anchor_at` telegramu → `time_basis = capture_estimate`.

**Vztah k telegramové kotvě (docs, ne runtime kód):**

| Situace | `measured_at` | Smí se vydávat za „čas odečtu měřidla“? |
| --- | --- | --- |
| Hodiny měřidla věrohodné | čas z telegramu | **ano** (`meter_clock`) |
| Důvěryhodný odhad zachycení (`boot_epoch` / `device_clock` → `anchor_at`) | `anchor_at` | **ne** — je to odhad zachycení (`capture_estimate`) |
| Pouze příjem VPS (`server_only`) | dle docs odečet **nevzniká** (`needs_review` / bez připojení) | **nesmí** — VPS čas ≠ odečet měřidla |

[data-contract.md](data-contract.md) pole `measured_at`/`time_basis` **nedefinuje** (společný kontrakt je Envelope/Item/SourceTime); sémantika je v ingest/DB docs + metadata.

**Přípustnost pro denní historii (návrh close — oddělit důvěryhodnost od chronologie):**

| Účel | `meter_clock` | `capture_estimate` (z důvěryhodné kotvy) | VPS-only / chybějící `measured_at` |
| --- | --- | --- | --- |
| 1. Přiřazení ke kalendářnímu dni Prague | ano | ano (den = den odhadu zachycení, ne nutně „tick“ měřidla) | **ne** — reading do close nevstupuje |
| 2. Chronologie „poslední platný dne“ | max `measured_at`, tie `id` | stejně mezi eligible; **ne** řadit podle `time_basis` | ne |
| 3. Spotřeba mezi dny (rozdíl kumulativů) | ano | ano, s vědomím nejistoty dne u estimate | ne |

**Doporučení close filtru (návrh):** eligible reading = §5.3 quality/kind **a** `measured_at IS NOT NULL` **a** `time_basis IN ('meter_clock', 'capture_estimate', 'manual')` **a** nikdy nepovažovat samotný server receive za `measured_at`.
`time_basis = source_time` (vendor) — otevřené **Q13**.
Pokud by někdy vznikl reading s `measured_at` odvozeným jen z VPS, close ho **nesmí** použít (obrana i při chybě upstream).

**M1:** schema denní tabulky na těchto pravidlech **nezávisí** (žádný close v M1). Q13 blokuje až runtime M3, ne M1.

### 5.3 Algoritmus (jeden měřidlo × den)

1. **Platný odečet dne (eligible):**
   `quality = 'valid'` AND `reading_kind = 'cumulative'` AND `superseded_at IS NULL` AND `primary_value IS NOT NULL`
   AND `measured_at IS NOT NULL`
   AND `time_basis IN ('meter_clock', 'capture_estimate', 'manual')`  -- viz §5.2 / Q13 pro `source_time`
   AND `(measured_at AT TIME ZONE 'Europe/Prague')::date = D`
   → max `measured_at`, tie-break max `id` (**ne** preferovat `meter_clock` před `capture_estimate` jen kvůli třídě).
2. **Observed:** upsert s `value_origin = 'observed'`, `source_reading_id = id`, `carried_from_day = NULL`.
3. **Carry:** není-li observed, najít nejbližší předchozí den s existujícím daily řádkem téhož `meter_id` (nebo kořenový eligible reading s Prague day &lt; D).
   - Žádný → **nevkládat**.
   - Ano → `value_origin = 'carried_forward'`, `value` a `source_reading_id` z **kořenového** observed reading, `carried_from_day =` den předchůdce.
4. Invalid/suspect / ne-eligible ignorovat; nepřepisovat platný observed.
5. **Late arrival:** close(`D`) + přepočet všech `day > D` dle §3.2 bod 3; `computation_reason = 'late_arrival'` / `correction`.
6. **Superseded** (§5.4): stejný přepočet od dotčeného Prague dne.
7. Opakovaný běh: idempotentní (§3.6).
8. Výměna: §3.3.
9. DST: vždy `AT TIME ZONE 'Europe/Prague'`.
10. Chyba / nedokončený přepočet: §12; obnova = idempotentní close + fronta.

### 5.3b Platný odečet (quality)

Do bohatšího workflow: **`quality = 'valid'`** + cumulative + not superseded + §5.2 time eligibility.
`suspect` do denní hodnoty ne (database-design). Přechod suspect→valid je mimo S0b (R8 omezuje UPDATE hodnot; `superseded_at` je povolený UPDATE — `sjv_meter_readings_protect`).

### 5.4 Superseded a nepoužitelný reading (návrh)

Když se u existujícího `meter_readings` nastaví `superseded_at` (nebo reading jinak přestane být eligible dle §5.3 / §5.3b), denní historie **nesmí** zůstat závislá na něm:

1. Atomicky se zápisem změny reading (nebo ve stejné TX) založí / aktualizuje požadavek na přepočet od Prague dne `(measured_at AT TIME ZONE 'Europe/Prague')::date` — viz §12.3.
2. Přepočet pro den `D` a cascade `> D`:
   - znovu vybere nejlepší zbývající eligible reading dne (§5.3 bod 1), nebo
   - pokud žádný → carry-forward z doložitelného předchozího denního / reading kořene (§3.2), nebo
   - pokud žádný kořen → denní řádek **nevznikne / se odstraní jen pokud by porušoval CHECK** (preferovat: nepřepisovat na nulu; při absenci kořene **smazat** odvozený denní řádek závislý výhradně na superseded reading je přípustné jako korekce projekce — **ne** mazat `meter_readings` / `reading_provenance`).
3. Po úspěšném přepočtu: žádný `meter_daily_values.source_reading_id` nesmí ukazovat na reading s `superseded_at IS NOT NULL` ani `quality <> 'valid'`.
4. Původní řádky `meter_readings` a `reading_provenance` se **nemění** nad rámec povolených sloupců (typicky jen `superseded_at`); provenience odečtu zůstává.

---

## 6. Migrační strategie a ochrana dat

### 6.1 Pořadí (návrh revizí po `0007`)

| Krok | Obsah | Riziko dat |
| --- | --- | --- |
| M1 | jen `meter_daily_values` — **přesný rozsah §13** | nízké |
| M1b | `meter_daily_recompute_requests` (+ index aktivních) — §12.3; **ne** součást M1 | nízké |
| M2 | `raw_telegram_daily` + unikáty + granty | nízké |
| M3 | `sjv_close_meter_day` (+ log) + consumer fronty | nízké |
| M4 | `sjv_retain_raw_telegram_daily` 36m | nízké |
| M5 | Volitelný backfill daily z **valid** readings | střední — jen doložitelné |
| M6 | Volitelný backfill telegram daily z raw | střední |
| M7 | IT + retention_tests bez změny 24m cutoff ostatních | — |

### 6.2 Historická data

- Carry přes mezery **jen** s doloženým kořenovým reading; jinak řádek nevznikne.
- **Nelze** spolehlivě rekonstruovat provenienci tam, kde chybí readings — neuvádět falešnou.
- Backfill telegram daily: jen kde frame existuje; jinak log + skip.

### 6.3 Kompatibilita ingestu

- Wire/kontrakt beze změny v této fázi.
- Až evaluator/worker píše raw/readings: háček aktualizace daily / invalidace close od dne reading (viz §12 lock order).

### 6.4 Rollback / ověření

- Forward-only + backup před upgrade; DROP nových objektů jen v dev.
- Ověřovací SQL z předchozí verze plánu (observed/carry NULL checks; unikát daily telegram) zůstává platné; doplnit:

```sql
-- carry nikdy neodkazuje na budoucnost
SELECT * FROM meter_daily_values
WHERE value_origin = 'carried_forward' AND carried_from_day >= day;

-- kořen reading stále existuje
SELECT d.* FROM meter_daily_values d
LEFT JOIN meter_readings r ON r.id = d.source_reading_id
WHERE r.id IS NULL;

-- žádná denní hodnota na superseded / ne-valid
SELECT d.* FROM meter_daily_values d
JOIN meter_readings r ON r.id = d.source_reading_id
WHERE r.superseded_at IS NOT NULL OR r.quality IS DISTINCT FROM 'valid';
```

---

## 7. Testovací plán

| Scenario | Typ | Ověření |
| --- | --- | --- |
| Poslední platný odečet dne | IT PG | max `measured_at` → observed |
| Neplatný po platném | IT | invalid neovlivní daily |
| Den bez odečtu | IT | carry nebo žádný řádek; **ne** 0 |
| Carry provenience | IT | stejné `source_reading_id` v řetězu; `carried_from_day` |
| Cascade po late arrival | IT | dny > D přepočteny; readings beze změny |
| Nula vs chybějící | IT | observed 0 OK; chybějící ≠ insert 0 |
| Opožděný telegram/reading | IT | late_arrival |
| Duplicitní telegram | IT | dedup + daily stabilní |
| Více koncentrátorů | IT | jeden keeper / den |
| Keeper: pozdější device_clock vs dřívější boot_epoch | IT | vyhraje vyšší `anchor_at` |
| Keeper: server_only vs důvěryhodný | IT | důvěryhodný vyhraje; samotný server_only dle Q3 |
| Výměna měřidla | IT až instalace / docs do té doby | oddělené `meter_id` |
| Půlnoc / DST Prague | IT | správné `day` |
| Retence daily 36m cutoff (Prague) | IT | měsíc == cutoff refused; cutoff−1m ok; repeat idempotent |
| Hranice roku / 1. dne měsíce (Prague) | IT | posun cutoff po Prague month boundary |
| Binární frame | IT | shoda kopie |
| Opakovaný close | IT | idempotence `row_version` |
| Opakovaná 24m retence | IT | stávající retention_tests |
| Souběh close × insert reading | IT | viz §12; bez deadlocku |
| Insert reading + pád přepočtu | IT | fronta zůstane pending; retry uzavře daily |
| Supersede jediného reading dne | IT | daily přepne na jiný valid / carry / drop projekce; reading+provenance beze změny hodnoty |
| Supersede kořene carry řetězu | IT | cascade; žádný `source_reading_id` na superseded |
| Migrace M1–M4 | IT upgrade | 24m větev nezměněna |

Unit: čistý výběr max reading; rozhodující je izolovaný PG IT.
Provozní ověření: **neprovedeno**.

---

## 8. Závislosti

| Komponenta | Závislost |
| --- | --- |
| Collector / evaluator zápis raw+readings | Close a daily telegram dávají smysl až tehdy |
| Grant `sjv_worker` → `meter_readings` | v migracích chybí; nutný před runtime zápisem odečtů (mimo/paralelně S0) |
| `meter_installations` / R31 | spotřeba bytu a hranice výměny |
| Backend / web | jen SELECT daily |
| Maintenance timer | volání close + 36m retence — po schválení |
| Docs 36m payload vs SQL 24m | samostatné (Q5) |

---

## 9. Malé ověřitelné implementační kroky (po schválení)

1. Schválit tvar M1 (§13) — **bez nutnosti Q3/Q10/Q12**.
2. M1 `meter_daily_values` + IT smoke + granty (§13 / §11).
3. M1b fronta (po Q12) + IT souběhu §12.5.
4. M2 `raw_telegram_daily` (po Q1–Q3) + IT.
5. M3 close + cascade + superseded IT (po Q13 filtru).
6. M4 retence 36m + hraniční IT.
7. Háček evaluator/worker (samostatný úkol).
8. Aktualizace docs po merge migrací; S0a/S0b → HOTOVO ne dříve.

---

## 10. Rizika a otevřené otázky vyžadující rozhodnutí

| # | Otázka | Dopad |
| --- | --- | --- |
| Q1 | Schválit oddělenou `raw_telegram_daily` (doporučeno) vs flag v `raw_telegrams`? | tvar migrace |
| Q2 | Unknown meter: keeper podle `meter_key`, nebo neukládat? | unikátnost |
| **Q3** | **Den keepra a postup, když pro den existují jen `server_only` (nebo žádný důvěryhodný čas).** Kontrakt nedává spolehlivý čas rádiového zachycení. Chronologie důvěryhodných je v §4.4; samotný `server_only` zůstává otevřený. Změna kontraktu/ingestu? | denní keeper; **nesmí se vymýšlet nové pole bez změny kontraktu** |
| Q4 | Po daily zkrátit TTL plných `raw_telegrams` pod 24m? | úložiště |
| Q5 | Sladit payload/receipt docs 36m se SQL 24m? | mimo S0a |
| Q6 | `suspect` → denní hodnota? (dnes ne) | produktové |
| Q7 | Backfill carry jen s doloženým řetězem observed? | doporučeno ano |
| Q8 | Log tabulka close vs rozšíření `retention_log` | kosmetika/ops |
| Q9 | Souběh — schválit lock namespace + pořadí §12? | M3 + worker |
| Q10 | Termín migrace `meter_installations` před produkčním close? | výměny |
| **Q11** | ~~Top-level close `COMMIT` per meter vs jedna TX?~~ → **schváleno A: COMMIT per meter** (2026-12-03); close+complete atomicky; chyba jednoho meter ≠ rollback jiných; Q12 fronta beze změny | M3 runtime |
| **Q12** | **Schválit doporučenou invalidaci frontou (§12.3) vs povinný same-TX close při každém reading?** | latence worker TX vs záruka |
| **Q13** | **`time_basis = source_time` (vendor) — smí vstupovat do denní uzávěrky?** Doporučení: teprve po explicitním mapování; default mimo eligible. | filtr M3; **neblokuje M1** |
| **Q14** | **Doplnit UNIQUE `(id, meter_id)` na `meter_readings` + složenou FK z daily?** Doporučení: až po M1; M1 stačí trigger §3.1b bez změny readings. | volitelné zpřísnění; **neblokuje M1** |

---

## 11. Databázová oprávnění a procedury (**návrh**, neexistující stav)

Níže **není** popis aktuálních grantů na denní objekty — ty objekty v DB nejsou. Vzor bere z `0003_post.sql` / `0006_post.sql` / `20-roles.sql`.

### 11.1 Vlastnictví a DEFINER

| Objekt (návrh) | Owner | Bezpečnost |
| --- | --- | --- |
| Tabulky `meter_daily_values`, `raw_telegram_daily`, close/retention log | `sjv_owner` | `CREATE` ve `public` jen owner |
| Helper funkce zápisu daily / detach 36m | `sjv_owner`, **`SECURITY DEFINER`**, `SET search_path = public` (stejně jako retenční helpery; **ne** `pg_temp`) | |
| Top-level `sjv_retain_raw_telegram_daily` | pokud potřebuje `COMMIT` mezi kroky → **bez** DEFINER (jako `sjv_retain_ingest_month`); jinak jedna TX + DEFINER ok | |
| Top-level `sjv_close_meter_day` | viz Q11; zapisovací jádro vždy DEFINER owner | |
| Ochrana definice | role bez `CREATE` na schema; `REVOKE ALL … FROM PUBLIC`; změny jen Alembic jako `sjv_owner` | |

### 11.2 Kdo smí co (návrh)

| Akce | Role |
| --- | --- |
| `EXECUTE` close / 36m retence | **`sjv_maintenance`** (+ owner implicitně) |
| `SELECT` `meter_daily_values`, `raw_telegram_daily` | **`sjv_readonly`**, **`sjv_api`** (čtení pro budoucí API), případně `sjv_worker` jen pokud close invalidaci spouští worker — preferovat jen maintenance EXECUTE |
| Přímý `INSERT`/`UPDATE`/`DELETE` na denní tabulky | **nikdo** z `sjv_collector`, `sjv_api`, `sjv_worker`, `sjv_readonly`, `sjv_maintenance` — jen přes DEFINER procedury |
| Zápis `raw_telegrams` (vrstva A) | stávající: `sjv_collector` INSERT (beze změny S0a) |
| Zápis `meter_readings` | cíl docs: worker; **dnes grant chybí** — doplnit samostatně; **ne** přes close proceduru |
| Mazání denní historie | **zakázáno** aplikačním rolím (neomezená retence R39); údržba jen výjimečná operace owner |

### 11.3 Omezení collectoru a API

- Collector **nesmí** dostat DML na `meter_daily_values` / `raw_telegram_daily`.
- Aktualizace keepra a daily values: role zapisující reading dostane jen cestu k **atomickému** zápisu do fronty přepočtu (DEFINER / grant na INSERT request), ne DML na `meter_daily_values`. Close provádí `sjv_maintenance` / DEFINER (§12).
- API: pouze `SELECT` daily; žádný přímý zápis spotřebních projekcí.

### 11.4 `search_path` a ochrana

- Všechny DEFINER: `SET search_path = public` (ověřený vzor `0003_post.sql`, `0006_post.sql`).
- Dynamické SQL jen s `%I` a allowlist rodičů (vzor `sjv_retention_detach`).
- `REVOKE EXECUTE FROM PUBLIC` na nových rutinách.
- Interní helpery: `EXECUTE` jen pokud top-level INVOKER musí volat (vzor retence) — jinak bez grantu maintenance.

---

## 12. Souběh a transakce (**návrh**)

### 12.1 Cíl

Denní historie musí po commit odpovídat zdrojovým valid readings; bez deadlocku a bez globálního zámku na celou DB.
**Záruka:** po INSERT/UPDATE (`superseded_at`) relevantního reading **nesmí** denní projekce zůstat trvale zastaralá jen proto, že selhala následná TX přepočtu.

**Okamžik aktuálnosti:** denní projekce měřidla je **aktuální**, až když pro daný `meter_id` neexistuje `pending`/`failed` požadavek ve frontě s `from_day` zasahujícím dotčené dny **a** poslední úspěšný close/cascade pro tyto dny doběhl COMMIT (požadavek `completed`, nebo same-TX close dle Q12). Do té doby smí být projekce dočasně stará, ale přepočet **nesmí** být ztracený.

### 12.2 Porovnání strategií přepočtu

| Strategie | Atomická záruka | Rizika | Verdikt návrhu |
| --- | --- | --- | --- |
| **A. Přepočet ve stejné TX jako zápis odečtu** | Reading + daily vždy konzistentní po COMMIT | Dlouhá worker TX; lock meter při ingestu; horší latence; při chybě close se vrátí i reading (nebo naopak složitý savepoint) | přípustná pro malý rozsah dní; ne jako jediná povinnost |
| **B. Trvalá fronta invalidace** | Požadavek na přepočet vznikne **ve stejné TX** jako zápis/supersede reading; close běží později idempotentně | Do dokončení close je daily dočasně stará; nutné spolehlivé opakování worker/maintenance | **doporučeno** jako základní záruka (Q12) |

**Doporučení:** strategie **B** (fronta) + volitelný best-effort close hned po COMMIT (ne náhrada fronty). Strategie A smí doplňovat krátké cesty, ale fronta zůstává pojistkou.

### 12.3 Fronta požadavků — struktura a slučování (návrh)

Objekt `meter_daily_recompute_requests` (**historicky návrh**; **aktuálně existuje** od M1b / 0009 — viz stavová tabulka nahoře).

| Sloupec | Typ (návrh) | Význam |
| --- | --- | --- |
| `id` | `bigint` Identity PK | surrogate |
| `meter_id` | `bigint NOT NULL` → `meters.id` | měřidlo |
| `from_day` | `date NOT NULL` | Prague den — přepočet od tohoto dne (včetně) cascade vpřed |
| `reason` | `text NOT NULL` | poslední důvod: `new_reading` \| `late_arrival` \| `superseded` \| `manual` \| … |
| `reasons_seen` | `text[]` NULL | volitelný audit sloučených důvodů |
| `requested_at` | `timestamptz NOT NULL` | vznik / poslední merge |
| `status` | `text NOT NULL` | `pending` \| `in_progress` \| `failed` \| `completed` |
| `attempts` | `integer NOT NULL DEFAULT 0` | |
| `last_error` | `text` | |
| `locked_by` / `locked_at` | volitelné | consumer |
| `completed_at` | `timestamptz` | jen u `completed` |

**Unikátnost a slučování (doporučení):**

- Nejvýše **jeden aktivní** řádek na `meter_id`, kde aktivní = `status IN ('pending', 'in_progress', 'failed')`.
- Unikátní index (návrh):
  `UNIQUE (meter_id) WHERE status IN ('pending', 'in_progress', 'failed')`.
- Nová invalidace při existujícím aktivním požadavku → **UPSERT** (§12.4): writer často **čeká** na `FOR UPDATE` workeru; po získání zámku `from_day = LEAST(...)`, reason update; `failed`→`pending`; u `in_progress` po odblokování buď merge (pokud řádek ještě aktivní) nebo po `completed` **nový** INSERT pending (§12.5 A).
- `completed` **není** v partial unique → nová invalidace po completed = **nový** aktivní řádek. Completed **nikdy** neznamená „enqueue přeskočit“.

**Stavy:**

| Stav | Význam |
| --- | --- |
| `pending` | čeká na zpracování |
| `in_progress` | worker drží řádek + meter lock; ještě neCOMMIT close |
| `failed` | pokus selhal; zůstává aktivní; retry |
| `completed` | close COMMIT OK; projekce pro daný požadavek hotová (dokud nepřijde nová invalidace) |

**Atomická konzistence se zápisem reading:** INSERT reading + provenance + enqueue (INSERT/merge fronty) **jedna TX**. Bez úspěšného enqueue nesmí TX uspět, pokud reading vstupuje do denní historie.

### 12.4 Locking — skutečné pořadí PostgreSQL

Konstanty (návrh; **nesrážet** s `83422027`):

| Namespace | Typ | Účel |
| --- | --- | --- |
| `83422027` | session (existující) | 24m retence — **neměnit** |
| `sjv_rtd_retain_36` → int | session | 36m `raw_telegram_daily` |
| `sjv_mdv_meter:` + `meter_id` | xact | close / cascade (až **po** zámku requestu) |
| `sjv_rtd_day:` + meter + day | xact | telegram daily (oddělená TX) |

**Částečný unikát (návrh):**
`CREATE UNIQUE INDEX … ON meter_daily_recompute_requests (meter_id) WHERE status IN ('pending','in_progress','failed')`.
Řádek `completed` v indexu **není** → nový `INSERT` pending pro totéž `meter_id` **nekonfliktuje** s completed.

**Enqueue UPSERT (návrh podmínky konfliktu):**

```text
INSERT (meter_id, from_day, status='pending', reason, …)
ON CONFLICT (meter_id) WHERE status IN ('pending','in_progress','failed')
DO UPDATE SET
  from_day = LEAST(requests.from_day, EXCLUDED.from_day),
  reason = EXCLUDED.reason,
  reasons_seen = …,
  requested_at = now(),
  status = CASE WHEN requests.status = 'failed' THEN 'pending' ELSE requests.status END
  -- nikdy nepovažovat completed za konflikt tohoto indexu
```

**Worker — průběh jedné TX (závazné pořadí):**

1. `SELECT … FOR UPDATE SKIP LOCKED` aktivní `pending`/`failed` → **drží řádkový zámek requestu do COMMIT**.
2. `status = in_progress`.
3. `pg_advisory_xact_lock(sjv_mdv_meter:meter_id)`.
4. Close/cascade (`meter_daily_values` dle `day ASC`).
5. `status = completed`, `completed_at = now()` (stále drží zámek téhož řádku).
6. COMMIT → uvolní request lock i advisory.

**Writer — průběh TX (závazné pořadí):**

1. INSERT reading / UPDATE `superseded_at` (+ provenance).
2. Enqueue (`INSERT … ON CONFLICT` výše).
   - Pokud worker drží `FOR UPDATE` na aktivním requestu, writer na konfliktním UPDATE/INSERT **čeká** (řádkový lock) — **to je správné chování PG**, ne „writer se vyhne zámku“.
3. Po získání zámku / po odblokování: musí vzniknout **aktivní** invalidace zahrnující `from_day` readingu (merge LEAST, nebo po completed čistý INSERT pending).
4. COMMIT reading+enqueue spolu.
5. Writer **nebere** meter advisory (deadlock: worker už drží request a pak meter; writer by při meter-first mohl čekat na worker a naopak).

**Po worker COMMIT nesmí writer „usnout“:**
Pokud worker mezitím dokončil přepočet **bez** writerova readingu (writer čekal na lock requestu), po odblokování:

- partial unique už **neobsahuje** completed řádek → `INSERT pending` projde jako **nový** aktivní požadavek, nebo
- pokud by ON CONFLICT omylem aktualizoval completed řádek, je to chyba návrhu — conflict target musí být **jen** partial unique aktivních stavů.

Writer **nesmí** vyhodnotit „existuje completed request“ jako důvod **vynechat** enqueue. Completed ≠ pokrytí nového readingu.

### 12.5 Transakční scénáře A–F (opravené)

**A. Nový reading během zpracování staršího požadavku (skutečné PG pořadí)**

1. Worker zamkne aktivní request (`FOR UPDATE`), `in_progress`, drží zámek do COMMIT; přepočítává od `D0`.
2. Writer vloží reading (+ provenance) a při enqueue **čeká** na zámek requestu (neběží paralelně merge „bez čekání“).
3. Worker dokončí close z dat viditelných ve své TX, nastaví `completed`, **COMMIT** (uvolní zámek). Reading writeru v této TX workeru **nemusí** být vidět (ještě necommitnutý / commit až po enqueue).
4. Writer pokračuje: conflict s aktivním už neplatí → **INSERT nový pending** s `from_day` jeho readingu (nebo UPSERT pokud mezitím vznikl jiný aktivní). Požadavek zůstane aktivní, dokud **následný** close neuspěje.
5. Nesmí nastat: writer po vidění `completed` usoudí, že invalidace není potřeba.

**B. Dva readings současně**

1. Obě TX insert reading; enqueue serializuje přes unikát aktivních / řádkový lock.
2. Výsledek: jeden aktivní request s `LEAST(from_day)` a sloučenými důvody, nebo dva po sobě jdoucí aktivní cykly — oba readings pokryty než zmizí aktivní fronta.

**C. Pád po close před `completed`**

1. Jedna TX close+completed → rollback obojího; request zůstane aktivní (`pending`/`failed`).
2. Split TX zakázán bez outbox.

**D. Pád před přepočtem**

1. Request aktivní; daily beze změny; retry.

**E. Supersede během fronty**

1. Writer: `UPDATE superseded_at` + enqueue (stejná TX); při `in_progress` **čeká** na request lock stejně jako A.
2. Po odblokování: merge do stále aktivního **nebo** nový pending po completed — `from_day` musí pokrýt den supersede; close §5.4.
3. Reading+provenance zachovány; nesmí se vynechat enqueue kvůli completed.

**F. Opakované zpracování**

1. Close idempotentní; po `failed` retry; nový reading po `completed` → vždy nový aktivní request.

**A′. Same-TX close (Q12):** beze změny vůči 4. revizi — fronta zůstává pojistkou.

**Další:** telegram keeper oddělená TX; 36m retence **nemaže** daily values / readings.

### 12.6 Aktuálnost (shrnutí)

- Projekce je **aktuální** jen po úspěšném close **a** COMMIT **a** absenci aktivního (`pending`/`in_progress`/`failed`) requestu zasahujícího historii měřidla.
- Aktivní request ⇒ **neoznačovat** projekci za aktuální (UI/API smí zobrazit data s příznakem „pending recompute“, pokud se zavede — mimo M1).

### 12.7 Nezavádět

- Globální exclusive lock na `meter_daily_values`.
- Close uvnitř `sjv_retain_ingest_month`.
- Spolehání na „noční close bez fronty“ jako jedinou záruku.
- Writer beroucí meter advisory lock před uvolněním request řádku (deadlock s workerem).

---

## 13. Přesný rozsah M1 (první implementační krok po schválení)

**M1 = pouze DDL + granty/ochrana pro prázdnou tabulku `meter_daily_values`.**
Žádný runtime close, žádná data, žádná změna ingest retence.

### 13.1 Co M1 vytváří (návrh typů dle `metadata.py`)

Ověřené referenční typy: `meters.id` / `meter_readings.id` = `bigint` Identity; `primary_value` = `Numeric(18,6)`; naming convention `ck_*` / `fk_*` / `pk_*` z `NAMING_CONVENTION`.

| Prvek | Specifikace |
| --- | --- |
| Tabulka | `meter_daily_values` (bez partitioningu, trvale) |
| PK | `(meter_id, day)` → `pk_meter_daily_values` |
| `meter_id` | `bigint NOT NULL` FK → `meters.id` (`fk_meter_daily_values_meter_id_meters`) |
| `day` | `date NOT NULL` (sémantika: kalendářní den `Europe/Prague` — typ je `date`, zóna je aplikační/uzávěrková) |
| `value` | `numeric(18,6) NOT NULL` |
| `value_origin` | `text NOT NULL` + CHECK IN (`observed`,`carried_forward`) |
| `quality` | `text NOT NULL` + **`CHECK (quality = 'valid')`** — ne `suspect`/`invalid` |
| `source_reading_id` | `bigint NOT NULL` FK → `meter_readings.id` |
| `carried_from_day` | `date` NULL + CHECK provenience §3.1 |
| `measured_at` | `timestamptz` NULL |
| `unit` / `quantity` | `text` NULL |
| `computed_at` | `timestamptz NOT NULL` |
| `computation_reason` | `text NOT NULL` |
| `row_version` | `integer NOT NULL DEFAULT 1` CHECK `> 0` |
| Integrita měřidla | BEFORE INSERT/UPDATE trigger §3.1b (reading.meter_id = daily.meter_id + eligible) |

**Indexy (zdůvodnění dotazy):**

| Index | Dotaz |
| --- | --- |
| PK `(meter_id, day)` | lookup denní hodnoty měřidla; rozsah dní pro UI |
| `ix_meter_daily_values_source_reading_id` | najít daily řádky závislé na superseded reading |
| volitelně `(day)` BRIN později | hromadné close — **ne nutný v M1** |

**Oprávnění M1 (návrh — explicitní postup; neexistující stav):**

1. `ALTER TABLE … OWNER TO sjv_owner`.
2. `REVOKE ALL ON TABLE meter_daily_values FROM PUBLIC`.
3. `GRANT SELECT ON TABLE meter_daily_values TO sjv_readonly, sjv_api`.
4. **Žádný** `GRANT INSERT/UPDATE/DELETE` pro `sjv_collector`, `sjv_api`, `sjv_worker`, `sjv_maintenance`, `sjv_readonly`.
5. Ověřit v izolovaném PG IT efektivní práva: collector/api/worker/maintenance → DML `permission denied`; readonly/api → SELECT OK; DML denied.

**Ochranný DML trigger (deny non-owner):** pro M1 **nepatří povinně** — postačují REVOKE/GRANT + IT.
Až M3 zavede DEFINER zapisovatele, doplnit protect trigger (analogie `sjv_meter_readings_protect`) nebo zůstat u „jen DEFINER + žádné DML granty“.
Integritní trigger §3.1b (shoda meter/reading) **patří do M1** — jiná role než DML-deny.

**Rollback:** v produkci forward-only + backup; DROP tabulky jen v dev/test.

### 13.2 Co M1 výslovně nedělá

- nevytváří `raw_telegram_daily` (M2),
- nemění 24měsíční retenci / `sjv_retain_ingest_month`,
- nespouští denní uzávěrku ani procedury close,
- neprovádí backfill,
- nemění `meter_readings` / `reading_provenance` / metadata readings,
- nevytváří `meter_daily_recompute_requests` (M1b),
- nemění společný datový kontrakt ani wire.

### 13.3 Závislosti rozhodnutí

| Rozhodnutí | Blokuje M1? |
| --- | --- |
| Q1 / Q2 / Q3 (telegram daily) | **ne** — M2 |
| Q10 (`meter_installations`) | **ne** |
| Q12 / fronta / opravený scénář A | **ne** — M1b/M3 |
| Q13 (`source_time` basis) | **ne** — M3 |
| Q14 složená FK na readings | **ne** — trigger §3.1b stačí v M1 |
| `quality = 'valid'` + tvar §3.1 / §13.1 + integritní trigger | **ano** (schválení schématu) |

**Závěr:** M1 = prázdná tabulka + CHECK `quality='valid'` + FK + integritní trigger §3.1b + REVOKE/GRANT; **bez** změny `meter_readings`, fronty, close, retence, kontraktu.

---

## 14. Rozhodovací přehled

| Otázka | Doporučená varianta | Blokuje M1? | M1b? | M2? | M3/M4? |
| --- | --- | --- | --- | --- | --- |
| Tvar `meter_daily_values` + `quality='valid'` | §3.1 / §13.1 | **ano** | ne | ne | ano |
| Shoda meter↔reading | trigger §3.1b v M1; složená FK = Q14 později | **ano** (trigger v rozsahu M1) | ne | ne | doplněk close |
| Q1 `raw_telegram_daily` vs flag | oddělená tabulka | ne | ne | **ano** | M4 |
| Q2 unknown meter keeper | dle Q2 | ne | ne | **ano** | ne |
| Q3 server_only den keepra | nevyplňovat jako capture | ne | ne | **ano** | ne |
| Q4 zkrátit TTL raw | ne v S0a | ne | ne | ne | ne |
| Q5 payload 36m docs↔SQL | mimo S0a | ne | ne | ne | ne |
| Q6 suspect → daily | ne (daily jen valid) | ne | ne | ne | ne |
| Q7 backfill carry | jen doložený řetěz | ne | ne | ne | M5 |
| Q8 log tabulky | libovolné | ne | ne | ne | ops |
| Q9 lock order §12.4 (writer čeká na request) | závazný průběh | ne | **ano** | ne | **ano** |
| Q10 instalace | close per meter_id | ne | ne | ne | spotřeba |
| Q11 COMMIT per meter; close+completed jedna TX | **schváleno A** | ne | ne | ne | **ano** |
| Q12 fronta vs same-TX | fronta B | ne | **ano** | ne | **ano** |
| Q13 `time_basis=source_time` | mimo eligible | ne | ne | ne | **ano** |
| Q14 UNIQUE(id,meter_id)+složená FK | volitelné po M1 | ne | ne | ne | volitelně |

**Oddělení:** M1 blokuje jen schválení schématu §13 (včetně `quality` a integritního triggeru). Q9/Q12 jsou runtime M1b/M3.

---

## Příloha A — prohlédnuté soubory (5. revize)

- `docs/data-contract.md`, `data-ingestion.md`, `database-design.md` (beze změny touto úlohou)
- `app/backend/sjv_db/metadata.py` (`meters.id`, `meter_readings.id`/`meter_id` — žádný složený unikát `(id, meter_id)` dnes)
- dříve: `0001_post.sql` / `0003_post.sql` / `20-roles.sql` (granty, default SELECT readonly)

## Příloha B — doložené vs návrhové

| Tvrzení | Status |
| --- | --- |
| Samostatné FK daily→meters a daily→readings nezaručují shodu meter_id | doložené absencí složeného unikátu na readings |
| `quality='valid'` only na daily; integritní trigger; opravený scénář A (writer čeká) | **návrh** 5. revize |
| M1 REVOKE/GRANT bez povinného DML-deny triggeru | **návrh** |
| Ostatní obsah 4. revize (keeper, retence Prague, measured_at, fronta, M1 rozsah) | zachováno |
