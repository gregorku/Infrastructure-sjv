# Databázový návrh

PostgreSQL 19.0, databáze `sjv`, schéma `public`, je centrální a jediný dlouhodobý zdroj pravdy pro data SJV (rozhodnutí 15–30, R31, R33 a **R39** v [decisions.md](decisions.md)). Přijímače jsou zařízení v `devices` podle [R43](decisions.md). Identita jednou zavedeného měřidla a přijímače zůstává trvale podle [R44](decisions.md). Okamžité odmítání nepovolených přijímačů a rádiových měřidel je v [R45](decisions.md). Rozlišení přijímačů `disabled` a `revoked` je v [doplnění 28. 12. 2026](decisions.md#doplnění-28-12-2026-evidence-přijímačů-disabled-a-revoked). Terminálnost `retired` a `revoked` je v [doplnění 28. 12. 2026 o terminálních stavech](decisions.md#doplnění-28-12-2026-terminální-stavy-retired-a-revoked). Pravidla `remove_meter`, `replace_meter` a zachování historických dat jsou v [doplnění 28. 12. 2026](decisions.md#doplnění-28-12-2026-ukončení-instalací-výměna-měřidel-a-zachování-historických-dat). `sjv_registry` registruje měřidla, ne přijímače. Konkrétní model ACRIOS, jeho firmware ani protokol tvar tabulek nemění. ACRIOS je kód partnera a adaptéru, ne předpona tabulek.

**Datový kontrakt (pole, wire, retence R39):** [data-contract.md](data-contract.md).

- ORM SQLAlchemy 2 s psycopg 3, migrace Alembic.
- Rozšíření `btree_gist` (exclusion constrainty) a `citext` (e-maily).
- Časy jsou `timestamptz` v UTC. Kalendářní dny (agregace, členství) se počítají v `Europe/Prague`.

## Vrstvy dat a dlouhodobá použitelnost

Změna backendu nebo webového rozhraní MUST NOT vyžadovat změnu významu historicky uložených dat. Vztah vrstev:

| Vrstva | Kde | Účel |
| --- | --- | --- |
| Původní přijatý payload | `ingest_payloads` / `ingest_payload_items` | nezměněné bajty obálky a položek |
| Původní binární telegram | `ingest_receipts.original_frame` a `raw_telegram_daily.original_frame` | přesné přijaté bajty včetně CRC |
| Kanonický telegram | `raw_telegrams.canonical_frame` | rámec po ověření CRC, bez CRC bloků, s přepočítaným L; vstup dekódování |
| Metadata příjmu | `ingest_receipts`, časy, transport, RSSI/… | kdy/jak dorazilo |
| Identita koncentrátoru | `devices`, `device_external_ids`, `ingest_sources` | kdo přijal / kdo doručil |
| Identita měřidla | `meters`, `meter_external_ids`, `meter_key` | ke kterému měřidlu patří |
| Normalizované odečty | `meter_readings` + `reading_provenance` | trvalá projekce spotřeby |
| Denní historie (R39) | `meter_daily_values` + `raw_telegram_daily` + close (`0008`–`0011`) | dešifrované trvale + carry-forward; raw poslední/den 36m; unknown radio **ne** |
| Audit | `audit_logs`, opravy | kdo změnil projekci |

**Nesoulady / mezery vs R39 / provoz:** aktuální práce probíhá na produkčním VPS. Hostname `sjv-monitoring` sám o sobě prostředí neurčuje. Zdrojový kód má Alembic head `0043_decode_d5_allowlist`. Řetěz `0001`–`0043` je lineární. Migrace 0042 a 0043 jsou ve zdrojovém kódu · **IMPLEMENTOVÁNO · NEOVĚŘENO**. Dne 30. 12. 2026 úspěšně proběhl izolovaný integrační testovací běh až do 0039 · **IMPLEMENTOVÁNO · IZOLOVANĚ OVĚŘENO**. Historický izolovaný běh 29. 12. 2026 patřil tehdejšímu headu 0036. Izolované testy nejsou důkazem nasazení na živou databázi a nedokládají head 0043. Alembic head produkční databáze je **NEOVĚŘENO**. SQL kontrola 31. 12. 2026 doložila 2 699 uložených telegramů z 90 různých měřidel a head tím nedoložila. Historický poslední doložený stav živé testovací databáze `sjv` je `0034_provision_role` · ověřeno 28. 12. 2026; tento údaj se na produkční databázi nepřenáší. Migrace 0035–0043 na produkční databázi jako aplikované doložené nejsou. Tento zápis testy, Docker ani databázi nespouštěl. Historicky 26. 12. 2026 byla živá DB na `0033_meter_registry_api` · **IMPLEMENTOVÁNO · PROVOZNĚ OVĚŘENO NA TESTOVACÍM VPS**. Předchozí živá revize před 0033 byla `0032_building_entrances`. Historické izolované ověření 0032 je 22. 12. 2026. Schema denní historie a uzávěrky je v migracích `0008`–`0011`; historické izolované PG IT včetně M3 **prošly 19. 12. 2026** na `sjv` a `sjv_repeat`. Writer reading→enqueue chybí. Historicky 28. 12. 2026 byl collector na testovacím VPS nasazený. Dne 31. 12. 2026 collector na produkčním VPS zpracoval zprávy z `esp32-test`, dokončil TX1 a TX2 a publikoval Application ACK · **PROVOZNĚ OVĚŘENO**. SQL kontrola doložila 2 699 uložených telegramů z 90 různých měřidel. Aktuální stav běžícího collectoru zůstává samostatně ověřitelný stav. `raw_telegrams` v SQL dál drží unikáty 24 měsíců; denní keeper `raw_telegram_daily` drží poslední platný telegram dne a retenci 36 měsíců (`sjv_retain_raw_telegram_daily`). Nesoulad 24m/36m je otevřený implementační problém; schválený R39 kontrakt se tímto zápisem nemění. TX2 `evaluate_item` zapisuje `raw_telegrams`, `telegram_dedup_keys`, `raw_telegram_daily` a `decode_queue`. Dekódovací worker není. Collector nezapisuje `device_boots`. Detaily toku: [data-ingestion.md](data-ingestion.md#tok-ingest--raw--decode_queue-implementovaný-stav).

## Partitioning a globální unikátnost

### Omezení PostgreSQL

1. Unikátní constraint a primární klíč na partitionované tabulce musí obsahovat všechny sloupce partition klíče. Unikátnost se vynucuje jen uvnitř jedné partition. PostgreSQL 19 nemá globální indexy.
2. Partition klíč v unikátním constraintu musí být prostý sloupec, ne výraz.
3. Exclusion constraint na partitionované tabulce je možný od PostgreSQL 17, ale jen se sloupci partition klíče porovnávanými přes `=`. Působí tedy také jen uvnitř partition.
4. Cizí klíč na partitionovanou tabulku je možný, ale musí odkazovat na unikátní klíč včetně partition klíče.
5. `ON CONFLICT` na partitionované tabulce vyžaduje unikátní index s partition klíčem. `ON CONFLICT DO NOTHING` bez cíle respektuje i exclusion constraint a při souběhu čeká na dokončení konkurenční transakce.
6. Partition, na jejíž řádky odkazuje cizí klíč, nejde odpojit ani smazat, dokud odkazující řádky existují.

### Řešení

1. **Partitionují se jen tabulky s časovou retencí po měsících:** `ingest_payloads`, `ingest_payload_items` a `ingest_receipts` (36 měsíců), `device_telemetry` (36 měsíců), `ingest_dedup_candidates`, `ingest_rejections`, `decoded_observations` a `raw_telegrams` (**SQL dnes 24 měsíců**; R39 cíl poslední za den / **36 měsíců** — nesoulad) a `device_events` (12 měsíců). Důvodem je levné mazání celé partition. `ingest_fragment_sets` a `ingest_fragments` partition nemají, protože jedinečnost otevřené sady a prvního řádku `(fragment_set_id, fragment_index)` musí platit přes hranici měsíce. Fragmenty se mažou `DELETE` 24 měsíců od `received_at`, sady až potom, když na ně fragment neukazuje. Dřívější `telegram_receipts` je sloučená do `ingest_receipts`.
2. **Globální idempotence a deduplikace jsou v malých tabulkách bez partitioningu:**
   - `ingest_message_keys` s `PRIMARY KEY (ingest_source_id, msg_key_namespace, msg_key, item_index)`. Všechny složky jsou `NOT NULL`. Řádek je prokázaná položka, ne celá zpráva bez rozlišení položek. Hash těla klíčem není. `device_id` v klíči není, protože import a platforma zařízení nemají.
   - `telegram_dedup_keys` s exclusion constraintem přes časové okno. Potvrzená shoda rámce platí jen uvnitř okna s důvěryhodnou kotvou.

   Klíče mají retenci 60 dní. Ingest odmítne zprávy starší než `INGEST_MAX_MESSAGE_AGE` (30 dní). Opakování prokázaného identifikátoru, které se ještě vejde do stáří, narazí na existující klíč. Stejný hash bez identifikátoru na klíč nenarazí.
3. **Trvalé tabulky se nepartitionují** a mají globální `UNIQUE`: `meter_readings`, `meter_daily_values`, `audit_logs`, `ingest_sources`, `reading_provenance`, `meter_replacement_events`, `meter_verifications`, kmenová data.
4. **`partition_month` je klíč partition.** Je to `date`, první den měsíce v UTC. Čas, kdy bajty dorazily, je vždy samostatný sloupec `received_at` nebo `server_received_at`.
   - `ingest_payloads.partition_month` je měsíc `received_at`.
   - `ingest_receipts.partition_month`, `ingest_dedup_candidates.partition_month` a `decoded_observations.partition_month` jsou měsíc `server_received_at`. Retence `ingest_receipts` je 36 měsíců, retence kandidátů a pozorování 24 měsíců od tohoto měsíce, ne od stáří telegramu, na který odkazují.
   - `ingest_payload_items.partition_month` je měsíc `received_at` příslušného payloadu a má stejnou 36měsíční hranici jako `ingest_payloads`.
   - `raw_telegrams.partition_month` je měsíc kotvy, ne měsíc pozdějšího příjmu. Pozdější příjem telegram do své partition nestěhuje a cizím klíčem ho nedrží.
   - `device_events.partition_month` je měsíc `received_at` v UTC. `received_at` je povinné. `occurred_at` je volitelný čas události a měsíc partition neurčuje.
   - Pozorování a položka mají `CHECK`, že měsíc payloadu je měsíc řádku, a cizí klíč `(payload_id, payload_partition_month)` na `ingest_payloads`. Fragment, odmítnutí a složený payload sady mají stejný cizí klíč. Příjem má `payload_id`, `payload_partition_month` a `CHECK` shody měsíce s `partition_month`, ale cizí klíč na payload nemá. Odmítnutí a sada mohou ukazovat na payload jiného měsíce. Retenční funkce proto před odstraněním payloadu sama spočítá zbývající odkazy.
5. **Trvalé odečty nemají cizí klíč na tabulky s retencí.** Odkaz na telegram nebo pozorování je jen historický údaj. Smazání telegramu tak nikdy neovlivní odečet ([retence](#retence-a-vazby)).

## Kmenová data

### `buildings`

`id`, `name`, `street`, `city`, `postal_code`, `deleted_at NULL`, `created_at`, `updated_at`

### `building_entrances`

`id`, `entrance_number`, `created_at`, `updated_at`, `deleted_at NULL`, `has_apartment_assignment`

- `UNIQUE (entrance_number)`
- Migrace `0032_building_entrances` zakládá vchody `1275` a `1276`. Existující byty zůstávají nemapované. Cutover se neprovádí.
- Přiřazení vchodu po mapování je neměnné. Soft delete přiřazeného vchodu je chráněný.
- `sjv_api` má `SELECT` a omezené `INSERT`/`UPDATE` sloupců vchodu. Mapování bytů tím není běžná aplikační funkce.

### `apartments`

`id`, `building_id → buildings`, `entrance_id → building_entrances NULL`, `unit_number`, `floor`, `note`, `deleted_at NULL`

- Částečný unikát `uq_apartments_building_unit_unmapped` na `(building_id, unit_number)` jen když `entrance_id IS NULL`. Nepřiřazené byty jedné budovy tedy nesmějí sdílet `unit_number`.
- Částečný unikát `uq_apartments_entrance_unit_partial` na `(entrance_id, unit_number)` jen když `entrance_id IS NOT NULL`. Stejné `unit_number` je v jedné budově povolené ve dvou různých vchodech.
- Trigger `trg_apartments_unit_uniqueness` odmítne smíšený stav: v jedné budově nesmí existovat nepřiřazený byt se stejným `unit_number` jako jiný byt této budovy, který už má `entrance_id`. Soft-smazané byty číslo dál obsazují. Porovnání `unit_number` je přesný text, takže `01` a `1` jsou různé hodnoty.
- Souběžné `INSERT` a mapování stejné budovy a `unit_number` serializuje transakční advisory zámek `sjv_apartments_unit_lock_key`. Mapovací funkce `sjv_map_apartment_entrance` a její pořadí zámků se nemění.
- Každý byt s `entrance_id IS NOT NULL` musí mít při commitu odpovídající řádek v `apartment_entrance_map`. `apartment_entrance_map.entrance_number` musí odpovídat `building_entrances.entrance_number` přiřazeného vchodu. Byt s `entrance_id IS NULL` nesmí mít mapovací řádek. Kontrolu provádějí odložené triggery `trg_apartments_map_required` a `trg_apartment_entrance_map_required`, takže byt a mapa mohou vzniknout v jedné transakci.
- `sjv_api` smí po 0032 `INSERT` sloupců `building_id`, `entrance_id`, `unit_number`, `floor`, `note`, `deleted_at` a `UPDATE` jen `floor`, `note`, `deleted_at`. Identita bytu po vložení se nemění. Přímý `INSERT` s vyplněným `entrance_id` bez auditní mapy se při commitu odmítne.

### `apartment_entrance_map`

`apartment_id PK → apartments`, `entrance_number → building_entrances.entrance_number`, `mapped_at`, `mapped_by`, `note NULL`

- Mapování provádí funkce `sjv_map_apartment_entrance`. `EXECUTE` není udělené aplikační roli.
- Aplikační role nemají na tabulku mapování `SELECT` ani zápis. Mapování není hotová funkce správce.
- Každý přiřazený byt musí mít auditní mapu. Mapa je append-only: `UPDATE` a `DELETE` zůstávají zakázané.
- Nový nepřiřazený byt lze založit a auditovaně namapovat v jedné transakci vlastníka: `INSERT` bez `entrance_id`, potom `sjv_map_apartment_entrance`. Druhý byt stejného `unit_number` v jiném vchodu už nelze založit jako nepřiřazený, protože smíšený stav je zakázaný. Vlastník ho založí s cílovým `entrance_id` a ve stejné transakci zapíše řádek `apartment_entrance_map`. `sjv_api` mapovací funkci nespouští a mapu nezapisuje.

### `users`

`id`, `email citext UNIQUE`, `display_name`, `password_hash` (argon2id), `status` (`invited`, `active`, `disabled`, `anonymized`), `mfa_totp_secret_enc`, `mfa_enabled`, `failed_login_count`, `locked_until`, `last_login_at`, `created_at`

Uživatel se nemaže. Kvůli vazbám a auditu se anonymizuje: e-mail a jméno se nahradí, `status = anonymized`.

### RBAC

| Tabulka | Sloupce |
| --- | --- |
| `roles` | `code` (`admin`, `member`, `board`, `technician`), `is_assignable` (`board` a `technician` = `false`) |
| `permissions` | `code` |
| `role_permissions` | `role_code`, `permission_code` |
| `user_roles` | `user_id`, `role_code`, `granted_by`, `granted_at` |

Seznam oprávnění je v [security.md](security.md). Trigger brání vložit do `user_roles` roli s `is_assignable = false`.

## Historie bytu: přístup oddělený od spotřeby

Dvě nezávislé osy:

- **Spotřeba** patří bytu a měřidlu: `meter_installations`, `meter_readings`, `meter_daily_values`. Odečty nikdy neodkazují na uživatele.
- **Přístup** patří uživateli: `apartment_members`. Určuje jen, které časové úseky spotřeby smí uživatel vidět.

Změna vlastníka proto nemění ani nepřesouvá data spotřeby, jen ukončí jedno členství a založí jiné. Administrátor vidí obě osy v `/admin/apartments/{id}/history`.

### `apartment_members`

`id`, `apartment_id`, `user_id`, `relation` (`owner`, `co_owner`, `representative`), `valid_from date`, `valid_to date NULL`, `created_by`, `created_at`, `ended_by NULL`, `ended_at NULL`

- `CHECK (valid_to IS NULL OR valid_to > valid_from)`
- `EXCLUDE USING gist (apartment_id WITH =, user_id WITH =, daterange(valid_from, valid_to, '[)') WITH &&)`
- Datum se vykládá jako kalendářní den v `Europe/Prague`. Členství platí od 00:00 `valid_from` do 00:00 `valid_to`.
- Řádky se nemažou. Změny jdou do `audit_logs`. Více současných členů (spoluvlastníci) je povoleno.

### Pravidlo viditelnosti pro člena

Odečet nebo denní hodnota je pro uživatele U viditelná, právě když platí obojí:

1. měřidlo bylo v čase odečtu instalováno v bytě B (`meter_installations`),
2. U měl v bytě B členství a čas leží v `[valid_from, valid_to)`.

Důsledky:

- Nový vlastník nevidí nic z doby před svým `valid_from`. Předchozí vlastník po `valid_to` nevidí nic nového.
- Kdo byl členem ve dvou oddělených obdobích, vidí obě období, ale ne mezeru mezi nimi.
- Spotřeba za měsíc, který členství pokrývá jen částečně, se počítá z denních hodnot uvnitř členství a je označená jako částečná.
- Aktuální stav ukazuje kumulativní hodnotu počítadla, stejnou jako na displeji měřidla. Je označená jako celkový stav měřidla, ne jako osobní spotřeba, protože zahrnuje i spotřebu před členstvím. Historické odečty a vypočítaná spotřeba zůstávají jen za období členství. Administrátor vidí kompletní historii. Schváleno jako R15 v [decisions.md](decisions.md). Bere se poslední kumulativní primární hodnota přiřazeného streamu. Intervalová hodnota ani událost ji nenahrazují.

Pravidlo vynucuje repozitářová vrstva backendu jedním společným predikátem. Pokrývají ho testy ([security.md](security.md)).

## Měřidla a instalace

### `meters`

`id`, `manufacturer_code char(3)`, `wmbus_id char(8)`, `wmbus_version smallint`, `wmbus_type smallint`, `meter_key bytea UNIQUE` (normalizované M-field 2 B + A-field ID 4 B, celkem 6 B), `driver`, `model` (volitelný text), `medium` (`cold_water`, `hot_water`, `heat`, `heat_cost_allocator`), `primary_register`, `unit`, `aes_key_fingerprint NULL`, `dedup_window interval NULL`, `max_flow_per_hour numeric NULL`, `status` (`active`, `retired`), `note`

Identity se nesmí zaměňovat:

- výrobce rádiové identity je `manufacturer_code`;
- rádiové A-field ID je textový identifikátor `wmbus_id char(8)`: osm lowercase hex znaků čtyř bajtů A-field v kanonickém pořadí, opačném vůči přijatému `frame[4:8]`;
- výrobní číslo z typového štítku je v `meter_external_ids` na streamu `nameplate`, nikoli ve sloupci `meters`;
- složený `meter_key bytea` má přesně 6 bajtů: normalizované M-field (2 B, little-endian) + A-field ID (4 B v kanonickém pořadí);
- `wmbus_version` a `wmbus_type` jsou samostatná metadata a do `meter_key` nevstupují;
- AES klíč už není sloupec `meters`. Autorita je tabulka `meter_aes_keys`.

Bajtové pořadí `meter_key`:

- M-field je ve Wireless M-Bus rámci na `frame[2:4]` jako little-endian 16bitová hodnota. Normalizace smaže bit 15 maskou `0x7FFF` a výsledek zapíše znovu jako 2 bajty little-endian. Soft-address a hard-address M-field stejného výrobce proto dávají stejné 2 bajty identity. Původní bajty telegramu se nemění.
- Přijaté A-field ID jsou 4 bajty `frame[4:8]` v pořadí rámce. Kanonické pořadí v DB je opačné. Příklad: `70 68 78 04` → `04786870`.
- Převod: čtyři přijaté bajty se otočí a zapíšou jako 8 lowercase hex znaků. `meter_key` ukládá tytéž 4 bajty v kanonickém pořadí.
- Text `wmbus_id` je hex zápis kanonických čtyř bajtů. Binární `meter_key` je jiný sloupec a jiný typ. Původní bajty telegramu se nemění.

- Partial UNIQUE `uq_meters_wmbus_id` na `wmbus_id WHERE wmbus_id IS NOT NULL`. Samostatný DB příznak „ověřeno“ **není**. Registrace a instalace jsou dvě operace. Historická databázová podpora registru po 0033 byla 26. 12. 2026 na tehdejší živé testovací DB. Aktuální existence těchto objektů na produkční databázi je **NEOVĚŘENO**. Knihovna `sjv_registry` je ve zdrojovém kódu. Ve zdrojovém checkoutu je jednorázový importní nástroj `sjv_meter_import`. Provozní registrace a webová administrace zůstávají neověřené. **Příjem (2. stupeň, R7 a R45):** implementovaný filtr bere `manufacturer_code` + `wmbus_id`, stav `active` a otevřenou instalaci. **Neznámá / nepovolená ID se odmítnou a jejich nové telegramy se do DB neukládají**. ESP/přijímač filtruje jen výrobce (1. stupeň). Kód: `meter_ingress_filter` reject před TX1. Historické měřidlo zůstává v `meters` a v historickém pohledu; nový telegram se odmítne. Není to neznámé měřidlo. R45 nezavádí novou tabulku pro neznámá měřidla, archivní tabulku, evidenci odmítnutých rádiových telegramů, trvalé receipts pro nepovolené telegramy, nový deduplikační mechanismus ani novou retenční kategorii. Výměna nemaže starý řádek `meters`, nepřepisuje jeho identitu a nepřenáší jeho AES klíč na nové měřidlo. Historie instalací a výměn zůstává.
- Identita měřidla je trvalá ([R44](decisions.md)). `meters.id`, `meter_key`, `wmbus_id` a řádky `meter_external_ids` se vyřazením, výměnou ani ukončením instalace nemažou.
- Cílové rozlišení evidence, nikoli hotová funkce administrace. Kategorie jsou vzájemně výlučné: **připravené** má `status = active` a dosud nemá žádnou instalaci; **aktivní** má `status = active` a otevřenou instalaci (`removed_at IS NULL`); **historické** má `status = retired`, nebo `status = active`, již bylo instalováno a nyní nemá otevřenou instalaci. Priorita: nejprve `retired` → historické; jinak `active` s otevřenou instalací → aktivní; jinak `active` bez instalace → připravené; jinak `active` s minulou instalací bez otevřené instalace → historické. Aktivní kategorie má přednost před historií předchozích instalací. `retired` má přednost před ostatními kategoriemi, i kdyby zůstala otevřená instalace. NULL nebo neplatný `status` se nezařadí do žádné z těchto kategorií. Nově registrované měřidlo bez instalace není historické. `install_meter` dovolí znovu nainstalovat totéž měřidlo se stavem `active` po ukončení předchozí instalace. To není návrat z `retired`. `remove_meter` ukončí aktuální instalaci vyplněním `removed_at` a `meters.status` nemění. `replace_meter` ukončí instalaci původního měřidla, zachová ho v `meters` a založí instalaci nového měřidla. Původní měřidlo automaticky do `retired` nepřevádí. Allowlist příjmu vyžaduje `active` a otevřenou instalaci, takže připravené i historické měřidlo příjem nepustí. `retired` je terminální stav trvalého vyřazení. Běžná aktivace ho na `active` nevrací. Trvalé vyřazení stavem `retired` knihovna zatím nemá. `sjv_api` nemá `UPDATE` ani `DELETE` na `meters`. Fyzické `DELETE` identity není administrativní operace. Detail: [decisions.md](decisions.md#doplnění-28-12-2026-terminální-stavy-retired-a-revoked), [ukončení instalací a historická data](decisions.md#doplnění-28-12-2026-ukončení-instalací-výměna-měřidel-a-zachování-historických-dat).
- Obálka AES klíče zůstává formát verze `0x01`: jeden bajt verze, 12 bajtů nonce, ciphertext a 16bajtový tag AES-256-GCM z knihovny `cryptography`. AAD je bajt verze. Klíč měřidla má 16 nebo 32 bajtů. Formát se nemění. Od migrace 0040 se obálka ukládá jen do `meter_aes_keys.aes_key_enc`. `sjv_api` obálku nečte a do tabulky přímo nezapisuje. `aes_key_fingerprint` `sjv_api` také nečte.
- Zámky řádků `meters` pro registr provádí `public.sjv_registry_lock_meters(bigint[])`. Funkce je `SECURITY DEFINER`, vlastník `sjv_owner`, pevný `search_path = public, pg_temp`. `EXECUTE` má jen `sjv_api`.
- `aes_key_fingerprint` ve schématu zůstává a aplikace do něj nezapisuje. Obyčejný hash klíče by umožnil slovníkové ověření. Replay registrace a rotace proto používá keyed MAC v `meter_aes_keys.replay_mac`. MAC klíč se odvozuje z existujícího `app-kek` doménovým štítkem `sjv-meter-aes-replay-mac-v1`. Nové tajemství se nezavádí. MAC není v auditu, `sjv_api` ho čte jen přes `EXECUTE` na `sjv_meter_aes_key_replay_mac` a sloupec tabulky nečte. Migrace 0040 existující obálky nedešifruje, proto mají migrované řádky `replay_mac` NULL.
- Odečty v `meter_readings` ani ostatní provozní sloupce se tímto KEK nešifrují. Zálohu šifruje Restic heslem `restic-key-password`. To je jiné tajemství než `app-kek`. Bez `app-kek` obálku klíče nerozbalí ani obnovená databáze.

### `meter_aes_keys`

`id`, `meter_id`, `aes_key_enc`, `valid_from`, `valid_to`, `created_at`, `validity_certainty`, `validity_origin`, `previous_key_id`, `replay_mac`

Tato tabulka je ve zdrojovém kódu od migrace `0040_meter_aes_key_history` jediným autoritativním úložištěm AES klíčů měřidel a jejich historie. Historická živá testovací DB ji k 28. 12. 2026 neměla; poslední doložený testovací head zůstává `0034_provision_role`. Alembic head produkční databáze je **NEOVĚŘENO**. Migrace 0040 ve zdrojovém kódu je · **IMPLEMENTOVÁNO · NEOVĚŘENO**. Izolovaný běh 30. 12. 2026 zůstal na headu 0039 a migraci 0040 nedokládá.

- `aes_key_enc` je šifrovaná obálka, nikdy plaintext.
- Intervaly doložené platnosti jsou polouzavřené `[valid_from, valid_to)`. Pro důvěryhodný čas `t` platí `valid_from <= t AND (valid_to IS NULL OR t < valid_to)`.
- `validity_certainty` je `documented` nebo `undocumented`. `documented` vyžaduje `valid_from`. `undocumented` má `valid_from` i `valid_to` NULL.
- `validity_origin` je `register`, `rotate`, `migrated` nebo `documented`.
- Nedoložený počátek se nesmí nahradit datem instalace, importu ani migrace. Existující nebo nově uložený klíč bez doloženého počátku zůstává v tabulce, ale lookup ho pro telegram nepoužije.
- Explicitní operace `document_meter_aes_validity` nastaví doložený počátek, až je známý. Rotace vyžaduje už doložený otevřený klíč a explicitní `valid_from` nového klíče.
- Databáze vynucuje `valid_from < valid_to`, nejvýše jeden otevřený interval na měřidlo a exclusion constraint proti překryvu doložených intervalů. Extension `btree_gist` existuje od 0001.
- Migrace 0040 zkopíruje případné `meters.aes_key_enc` beze změny obálky jako `undocumented`/`migrated` a sloupec z `meters` odstraní. Historický počátek se nevymýšlí.
- Lookup `sjv_meter_aes_key_for_raw_telegram(bigint, date)` a knihovní `lookup_meter_aes_key_enc` vyberou právě jednu doloženou verzi podle uloženého raw telegramu. Funkce sama načte `meter_id` a přes `sjv_raw_telegram_capture_time()` i `captured_at`, `time_source` a `time_uncertainty_ms`. Worker lookupu nepředává vlastní čas ani nejistotu. Vnitřní `sjv_meter_aes_key_for_time` odmítne NULL nebo zápornou nejistotu, nepodporovaný `time_source`, nedoloženou platnost a interval nejistoty, který překročí hranici platnosti vybrané verze. Při nenulové nejistotě musí stejná verze platit ve středním čase i na obou hranicích intervalu. Python wrapper čas zachycení neurčuje. Decode worker zůstává **NEIMPLEMENTOVÁNO**.
- Replay stejného `request_id` u `register_meter` a `rotate_meter_aes_key` porovná keyed MAC předloženého AES klíče s uloženým `replay_mac`. Jiný klíč se stejným `request_id` skončí `request_id_conflict`. Porovnání běží po advisory zámku `request_id`, takže souběžné opakování je serializované. Plaintext klíče se neukládá.
- Historická registrace s AES klíčem před migrací 0040 nemá audit `meter.aes.insert` a migrovaný řádek má `replay_mac` NULL. Identitu původního AES klíče proto nelze bezpečně ověřit. Opakování takového `request_id` po 0040 skončí `request_id_conflict`. Replay nepoužije nechráněný hash, plaintext z auditu ani dešifrování historické obálky. Uložená obálka se nemění.
- Replay MAC je odvozen od KEK. Budoucí změna KEK vyžaduje bezpečné přepočítání `replay_mac` u všech klíčů, které MAC mají, a atomickou konzistenci s přebalenými obálkami. Bez dokončeného postupu rotace KEK se KEK nesmí měnit. Rotace KEK teď není implementovaná.
- Audit `meter.aes.rotate` obsahuje ID předchozí verze, ID nové verze, původní interval a jeho uzavření, nový interval, důvod a aktéra. AES klíč, KEK, obálka ani `replay_mac` v auditu nejsou. Rotace a audit jsou jedna transakce.
- Budoucí decode worker potřebuje kromě času zachycení také `time_uncertainty_ms` a `time_source`. `raw_telegrams` má `anchor_at` a `time_source`, `time_uncertainty_ms` je jen na zakládajícím receiptu `ingest_receipts`. Současné granty workerovi `SELECT` na `ingest_receipts` nedávají. Minimální bezpečné rozhraní pro čas je `EXECUTE` na `SECURITY DEFINER` `sjv_raw_telegram_capture_time(bigint, date)`, které vrátí `captured_at`, `time_source` a `time_uncertainty_ms` jen při právě jednom receiptu `accepted` a shodě času s telegramem. Výběr AES obálky jde přes `sjv_meter_aes_key_for_raw_telegram(bigint, date)`, které capture time volá uvnitř a workeru čas ani nejistotu k lookupu nepředává. Worker `original_frame` ani ostatní sloupce receiptu nedostane. Worker se teď neimplementuje.
- Ingest zakládá raw telegram jen z receiptu `accepted`. Pozdější rádiová duplicita má stav `duplicate` a opakované doručení téže položky má stav `duplicate_delivery`. Oba se k témuž telegramu připojí a další `accepted` receipt nezaloží. Jeden raw telegram proto legitimně nese právě jeden `accepted` receipt. `sjv_raw_telegram_capture_time()` tento zakládající receipt vybere podmínkou `status = 'accepted'` a při nule nebo více takových řádcích čas odmítne. Výběr nepoužívá `MIN()`, `MAX()` ani pořadí řádků.

### `meter_external_ids`

`id`, `meter_id`, `source_stream_id`, `external_id`

- `UNIQUE (source_stream_id, external_id)`
- Mapuje identifikátory dodavatele na měřidlo. Výrobní číslo z typového štítku patří sem, stream `nameplate`.
- Identifikátor zůstává u měřidla i po vyřazení a výměně ([R44](decisions.md)). Tabulka nemá `valid_to`. `sjv_api` identifikátor nemaže. Unikát `(source_stream_id, external_id)` drží historickou hodnotu u původního `meter_id`.
- Po migraci 0033 má `sjv_api` na `meter_external_ids` sloupcový `INSERT (meter_id, source_stream_id, external_id)` a `SELECT (id, meter_id, source_stream_id, external_id)`. Na `meters` má sloupcový `INSERT` bez AES obálky a sloupcový `SELECT` bez `aes_key_fingerprint`. AES obálku zapisuje jen přes `EXECUTE` na `sjv_meter_aes_key_insert`, `sjv_meter_aes_key_document_validity` a `sjv_meter_aes_key_rotate`. Replay identity čte přes `EXECUTE` na `sjv_meter_aes_key_replay_mac` a metadata otevřeného klíče přes `sjv_meter_aes_key_open_meta`. Přímý zápis do `meter_aes_keys` ani obecný `UPDATE` nebo `DELETE` na `meters` `sjv_api` nemá. Default privileges dávají `sjv_readonly` SELECT na nové tabulky `sjv_owner`; migrace 0040 tento SELECT na `meter_aes_keys` odebírá. Tabulka sama není hotová funkce správce.

### `meter_installations`

`id`, `meter_id`, `apartment_id`, `location`, `display_name NULL`, `display_order NULL`, `installed_at`, `removed_at NULL`, `initial_value`, `final_value NULL`, `reason`, `seal_number`, `created_by`

- `EXCLUDE USING gist (meter_id WITH =, tstzrange(installed_at, removed_at, '[)') WITH &&)`
- Výměna = ukončení instalace s `final_value` a nová instalace nového fyzického měřidla s `initial_value`. Obě instalace spojí `meter_replacement_events` v jedné transakci a s auditem (R31).
- `remove_meter` uzavře otevřenou instalaci vyplněním `removed_at`. Řádek instalace zůstává. `apartment_id`, `location`, `display_name`, `display_order`, `installed_at` a `meter_id` se touto operací nemění. `meters.status` se nemění.
- `replace_meter` uzavře instalaci původního měřidla a založí instalaci nového měřidla ve stejném bytě. Historická instalace původního měřidla zůstává včetně svého původního `display_name` a `display_order`. Nová instalace standardně převezme stejné označení měřicí pozice. Explicitní změna názvu nebo pořadí při výměně se validuje a audituje. Pokud původní instalace nemá `display_name` nebo `display_order`, výměna nesmí založit novou instalaci s neúplným označením: chybějící hodnoty se doplní explicitně, jinak operace skončí `RegistryError` a nic nezapíše. Odečty, provenience a denní hodnoty původního měřidla se na nové měřidlo nepřepisují ani neslučují. Běžná výměna nemění `meters.status` na `retired`.
- `display_name` je správcovský název měřicí pozice. `display_order` je pořadí měřicí pozice v bytě. `location` zůstává fyzické umístění a s názvem pozice se nezaměňuje. Migrace 0041 sloupce přidává jako NULL a existující názvy neodvozuje ze sériových čísel.
- Pokud je `display_name` vyplněný, nesmí být prázdný. Pokud je `display_order` vyplněný, musí být kladný. Otevřené instalace téhož bytu s vyplněným pořadím nesmějí sdílet `display_order`. Import 97 měřidel zatím blokuje 35 kolizí `display_order` v rámci bytů. Jde o nevyřešenou závislost mezi samostatným pořadím topení a vody a schváleným unikátním indexem `(apartment_id, display_order)` pro otevřené instalace. Index se kvůli tomu nemění a pořadí se automaticky nepřepisuje.
- Historické zobrazení určuje, které měřidlo bylo v daném období v bytě, z `meter_installations` podle `apartment_id`, `installed_at` a `removed_at`. Samostatná tabulka odběrného místa v návrhu není. Soft delete bytu (`apartments.deleted_at`) řádek bytu nemaže, takže historická vazba `apartment_id` zůstává dohledatelná.
- Pozdější auditovaný `UPDATE` už uzavřené instalace smí v současném návrhu měnit sloupce včetně `apartment_id` a `location`. Zda taková oprava smí změnit historickou vazbu na byt nebo umístění, zůstává otevřený bod. Ukončení, výměna ani vyřazení tuto vazbu samy rušit nesmějí.
- `initial_value` smí být NULL jen na první historické instalaci měřidla. NULL znamená nedoložený stav při montáži a nesmí být nahrazen nulou. Každá další instalace téhož měřidla vyžaduje číselnou hodnotu. Číselná nula je platný doložený stav počítadla. Migrace 0037 sloupec zpřístupnila pro NULL, 0038 omezila NULL na první instalaci a 0039 zamyká řádek `meters` před kontrolou `initial_value`. `install_meter` stejné pravidlo vynucuje v knihovně.
- První historická instalace Sontex 868 má datum `2018-01-01` a `initial_value = NULL`. První historická instalace Apator má datum `2023-01-01` a `initial_value = 0`. Nula u Apator je doložený stav při montáži a zůstává údajem instalace. Tento zápis neověřuje, že tyto instalace už jsou v živé databázi.
- `final_value` smí být NULL, dokud instalace není původní stranou servisní výměny. Číselná nula je v `final_value` platný stav počítadla.
- `initial_value`, `final_value` a `seal_number` zůstávají jen na tomto řádku.
- Spotřeba různých fyzických měřidel v bytě (kuchyň, koupelna, staré a nové po výměně) se sčítá. Jde o různá počítadla, ne o dva zdroje téhož počítadla.
- Zákaz `DELETE` této tabulky je v odstavci Zákaz DELETE.

### `meter_replacement_events`

Servisní zásah, který spojí ukončenou a novou instalaci. Tabulka nepočítá spotřebu a nepřebírá stavy ani plomby.

`id`, `performed_at timestamptz`, `performed_by`, `reason`, `old_installation_id → meter_installations`, `new_installation_id → meter_installations`, `note NULL`, `created_by → users`, `created_at`

- `CHECK (old_installation_id <> new_installation_id)`
- `UNIQUE (old_installation_id)` a `UNIQUE (new_installation_id)`. Jedna instalace vystupuje nejvýš v jedné výměně jako původní a nejvýš v jedné jako nová.
- Oba cizí klíče jsou `ON DELETE RESTRICT`. Účinek je v odstavci Zákaz DELETE.
- `performed_by` je jméno technika nebo servisní firmy. Není to uživatelský účet a roli `technician` nezakládá. Ta zůstává nepřiřaditelná (rozhodnutí 8).
- `created_by` je administrátor, který záznam uložil. `created_at` je čas uložení a od `performed_at` se liší.

Důvod výměny je `meter_replacement_events.reason`. `reason` původní instalace se při výměně nemění, protože nese důvod jejího založení. Nová instalace dostane do svého povinného `reason` stejný text jako událost.

**Kontrola integrity**

`CHECK` ani cizí klíč neumí porovnat byt, měřidlo a časy dvou odkazovaných řádků, pokud se `apartment_id` a `meter_id` neuloží podruhé. Druhá kopie se nezakládá. Shodu hlídá jeden odložený constraint trigger. PostgreSQL 19 ho umí a nové rozšíření kvůli němu není potřeba. Trigger je odložený na konec transakce, takže vidí všechny její zápisy.

Trigger integrity je na dvou tabulkách:

- `meter_replacement_events` při `INSERT` a `UPDATE`,
- `meter_installations` při `UPDATE` řádku, na který po této transakci nějaká servisní událost odkazuje jako na původní nebo novou instalaci.

Tento trigger `DELETE` neodmítá. Samostatný trigger pro `DELETE` na `meter_installations`, `meter_replacement_events` ani `meter_verifications` definovaný není. Zákaz `DELETE` u těchto tří tabulek vynucuje oprávnění role `sjv_api`, ne aplikační kontrola a ne trigger. `UPDATE` tím zakázán není.

Při `UPDATE` události se kontrola řídí `old_installation_id` a `new_installation_id` tak, jak jsou po změně. Načte obě aktuálně odkazované instalace a ověří na nich celou vazbu, i když se změnil jen jeden odkaz a i když se řádek nově odkazované instalace v téže transakci sám nemění. Instalace, na kterou událost po změně už neodkazuje, do kontroly této události nepatří.

`INSERT` instalace sám událost nevyžaduje. První instalace a odebrání bez náhrady jím procházejí. Když stejná transakce vloží i událost, kontrola na konci obě strany spojí.

Kontrola načte událost a obě instalace a vyžaduje současně:

- obě instalace existují a jejich `id` se liší,
- obě mají stejné `apartment_id`,
- `meter_id` obou se liší,
- `removed_at` původní instalace a `installed_at` nové instalace se rovnají `performed_at`,
- `removed_at` původní instalace je pozdější než její `installed_at`,
- `final_value` původní instalace není NULL,
- `initial_value` nové instalace není NULL,
- `reason` nové instalace se rovná `reason` události.

Nula v `final_value` nebo `initial_value` kontrolou projde. `reason` původní instalace se s událostí neporovnává. `location` se nekopíruje a shoda místa se nevyžaduje. Umístění zůstává samostatným údajem každé instalace a jeho změna je přípustná. `display_name` a `display_order` patří instalaci. Uzavřená instalace si ponechá původní označení. Nová instalace výměny standardně převezme označení měřicí pozice. Chybí-li zděděné označení, nová instalace je přijme jen jako explicitní doplnění obou hodnot.

**Oprava už uložené výměny**

Stejná kontrola se zopakuje, když se později změní událost nebo kterákoli z obou instalací. Transakce, která vazbu poruší, se nepotvrdí.

| Změna | Důsledek |
| --- | --- |
| `old_installation_id` nebo `new_installation_id` | kontrola použije oba odkazy po změně a vyžaduje na nich celou sadu podmínek. Neplatná nová dvojice se nepotvrdí. Platná oprava odkazu se potvrdí a dřívější instalace už podmínkám této události nepodléhá |
| `apartment_id` jedné instalace | potvrzení selže, když se byty rozcházejí |
| `meter_id` tak, že obě instalace míří na stejné měřidlo | potvrzení selže |
| `installed_at` nové instalace nebo `removed_at` původní | potvrzení selže, když se čas nerovná `performed_at`. Oprava času mění událost i instalaci v jedné transakci |
| `final_value` původní instalace na NULL | potvrzení selže. Jiné číslo včetně nuly projde |
| `initial_value` nové instalace na NULL | potvrzení selže. Jiné číslo včetně nuly projde |
| `reason` nové instalace nebo `reason` události | potvrzení selže, když se texty liší. Oprava důvodu mění oba řádky v jedné transakci |
| `reason` nebo `initial_value` původní instalace | výměnu samy nerozbijí. `initial_value` původní instalace smí zůstat NULL, pokud jde o první historickou instalaci měřidla. Nula je platná. Nová instalace výměny dál vyžaduje číselný `initial_value` |
| `location` původní nebo nové instalace | výměnu nerozbije. Místo se nekopíruje, shoda se nevyžaduje a změna umístění je přípustná |
| `removed_at` nové instalace | původní výměnu nemění. Pozdější ukončení nové instalace je další zásah nebo odebrání |

Každá taková oprava zapíše ve stejné transakci audit s hodnotou před změnou, po změně a s důvodem. `created_by` a `created_at` události se nemění.

**Transakce**

PostgreSQL při chybě vrátí celou otevřenou transakci. Nepozná, že uzavření instalace v jednom požadavku a založení jiné instalace v dalším požadavku měly být jedna výměna. Odebrání bez náhrady a první instalace jsou samostatné platné operace a řádek `meter_replacement_events` nezakládají.

Výměna je jedna transakce:

1. uzavření původní instalace (`removed_at`, `final_value`; `reason` původního řádku se nemění),
2. vložení nové instalace nového fyzického měřidla, včetně povinného čísla `initial_value`, `seal_number` a `reason`,
3. vložení `meter_replacement_events`,
4. vložení `audit_logs` k oběma instalacím a k události.

Nový řádek `meters` vzniká v téže transakci, pokud fyzické měřidlo ještě neexistuje. Odložený trigger doběhne až na konci, takže pořadí těchto zápisů uvnitř transakce není podmínka. Selhání kteréhokoli kroku nic z transakce neponechá. Všechny auditní řádky zásahu mají stejné `request_id`.

Oprava je `UPDATE` ve stejné transakci jako nový auditní řádek s `before`, `after` a povinným `reason`. `created_by` a `created_at` se nemění. Předchozí podoba zůstane v řetězu `audit_logs`.

**Zákaz DELETE**

Zákaz `DELETE` u těchto tří tabulek vynucuje databázové oprávnění role `sjv_api`. Aplikační kontrola ho nenahrazuje. Trigger pro `DELETE` na nich není. `UPDATE` zůstává povolený a je auditovaný. Zákaz `DELETE` ho neruší.

- `meter_installations`. `sjv_api` smí `INSERT` a auditovaný `UPDATE`. `DELETE` nemá u žádného řádku, ať na něj výměna odkazuje, nebo ne. `ON DELETE RESTRICT` z `meter_replacement_events` navíc brání smazat instalaci, na kterou nějaká výměna odkazuje. Instalaci bez takové vazby tento cizí klíč nechrání. Její `DELETE` pro `sjv_api` odmítá oprávnění role.
- `meter_replacement_events`. `sjv_api` smí `INSERT` a auditovaný `UPDATE`. `DELETE` nemá. Oprávnění role je vynucení tohoto zákazu. `ON DELETE RESTRICT` na `old_installation_id` a `new_installation_id` brání smazat odkazovanou instalaci. Řádek výměny tím nechrání.
- `meter_verifications`. `sjv_api` smí `INSERT` a auditovaný `UPDATE`. `DELETE` nemá. Oprávnění role je vynucení tohoto zákazu, trigger ne. `meter_id` po vložení zůstává neměnný. Oprava ostatních sloupců zůstává auditovaný `UPDATE`. Cizí klíč `meter_id → meters` s `ON DELETE RESTRICT` brání smazat měřidlo, dokud na něj ověření odkazuje. Řádek ověření tím nechrání.

### `meter_verifications`

Historie ověření, kalibrací a kontrol jednoho fyzického měřidla.

`id`, `meter_id → meters`, `verification_type` (`verification`, `calibration`, `inspection`), `performed_at date`, `valid_from date NULL`, `valid_until date NULL`, `result` (`passed`, `failed`, `not_assessed`), `provider`, `note NULL`, `created_by → users`, `created_at`

- `verification` je ověření, `calibration` je kalibrace a `inspection` je kontrola. Jsou to tři různé typy úkonů. Záznam jednoho typu neukončuje ani nenahrazuje záznam jiného typu.
- `CHECK (valid_until IS NULL OR valid_from IS NOT NULL)`
- `CHECK (valid_until IS NULL OR valid_until >= valid_from)`. `valid_until` je poslední kalendářní den, který se ještě počítá jako platný. Den se vykládá v `Europe/Prague`.
- `result` je provozní označení záznamu: `passed` kladný, `failed` nekladný, `not_assessed` když podklad kladný ani nekladný výsledek neuvádí. Není to právní klasifikace. Systém z `failed` neoznačí měřidlo jako právně nezpůsobilé, neukončí ani nezruší jiné metrologické záznamy, nezakáže používání měřidla, nepočítá náhradní spotřebu a nevyvozuje sankce ani jiné právní důsledky. Platí pro `verification`, `calibration` i `inspection`. O důsledcích rozhoduje SJV.
- `provider` je organizace nebo osoba, která úkon provedla. `created_by` je administrátor, který záznam uložil.
- Cizí klíč na `meters` je `ON DELETE RESTRICT`. Účinek je v odstavci Zákaz DELETE. Měřidlo se vyřazuje stavem `retired`. `retired` je terminální stav a záznam v `meters` nemaže.
- `meter_id` po vložení měnit nejde, aby se historie nedala přenést na jiné měřidlo. Oprava ostatních sloupců je auditovaný `UPDATE`. Skončená platnost řádek nemaže.
- Pro čtení historie stačí index `(meter_id, verification_type, performed_at)` a částečný index na `valid_until` tam, kde je vyplněné. Index termíny nehlídá.

Každý řádek patří konkrétnímu `meter_id`. Výměna historii starého měřidla na nové nekopíruje. Nové měřidlo má vlastní řádky, i kdyby zatím žádné nemělo.

Druhy měřidel už rozlišuje `meters.medium`. Historie ani platnost se mezi nimi nesdílí:

| `medium` | Význam |
| --- | --- |
| `cold_water`, `hot_water` | vodoměry. Každé fyzické měřidlo má vlastní historii |
| `heat` | měřič tepla |
| `heat_cost_allocator` | indikátor topných nákladů |

Měřič tepla a indikátor topných nákladů jsou různá měřidla. Společnou platnost nemají.

Systém `valid_until` sám nedopočítá a lhůtu neodvozuje podle druhu ani konstrukce měřidla. Metrologické lhůty sleduje SJV mimo systém. Administrátor může `performed_at`, `valid_from` a `valid_until` zapsat ručně, když údaje zná. Prázdné `valid_until` znamená, že konec platnosti v systému není určený. Systém uložené údaje zobrazuje a povinnost dalšího úkonu z nich nedělá. Upozornění na blížící se nebo prošlý metrologický termín nevytváří a odpovědnost za sledování těchto termínů nepřebírá.

Administrátor vidí u každého záznamu dvě samostatné informace. Systém je neskládá do jednoho stavu, ve kterém by `result = failed` vypadal jako úspěšné platné ověření jen proto, že dnešek leží mezi `valid_from` a `valid_until`.

- **Výsledek úkonu** je uložený `result`: `passed`, `failed` nebo `not_assessed`.
- **Časové pokrytí** se počítá jen z dat a jen když jsou obě vyplněná. Den je v `Europe/Prague` a `valid_until` se do intervalu počítá. `in_force` znamená `valid_from` ≤ dnešek ≤ `valid_until`, `not_yet_valid` znamená `valid_from` až po dnešku, `expired` znamená `valid_until` před dneškem. Chybí-li `valid_from` nebo `valid_until`, pokrytí je `undated` a o platnosti se nic netvrdí.

Souhrn pro jedno fyzické měřidlo a jeden `verification_type` se bere jen z řádků s oběma daty. Řádky `undated` souhrn nepřepíší a zůstávají v historii vidět:

- aspoň jeden řádek je `in_force`: souhrn času je `in_force`. U každého takového řádku zůstává jeho vlastní `result`. Liší-li se výsledky, zobrazí se všechny. Žádný se nezahodí a žádný `failed` se nepřejmenuje na úspěch,
- žádný řádek není `in_force` a aspoň jeden je `not_yet_valid`: souhrn času je `not_yet_valid`. Starší `expired` zůstane v historii a neříká, že nová platnost už běží,
- žádný řádek není `in_force` ani `not_yet_valid` a aspoň jeden je `expired`: souhrn času je `expired`,
- žádný řádek nemá obě data: souhrn času je `unknown`.

Pořadí úkonů určuje `performed_at`. `created_at` je čas vložení záznamu do systému a pořadí úkonů nemění. Pozdější zápis historického úkonu proto souhrn ani jeho doplnění nepřesune. Oprava `performed_at` pořadí přepočítá.

`undated` záznam souhrn času nemění. K souhrnu se přidá jako pozdější úkon bez určené platnosti jen tehdy, když je jeho `performed_at` pozdější než `performed_at` každého datovaného řádku téhož měřidla a téhož typu. Stejné `performed_at` pozdější úkon není. Souhrn času se dál řídí jen `valid_from`, `valid_until` a dneškem.

`result = failed` zůstává označením výsledku konkrétního úkonu. Uvnitř vyplněného datového intervalu se nezobrazuje jako úspěšné ověření. Nezakládá právní nezpůsobilost, zákaz používání, náhradní spotřebu, sankci ani ukončení jiných záznamů. Časové pokrytí a výsledek zůstávají oddělené. O důsledcích rozhoduje SJV podle konkrétního úkonu a jeho podkladů. Metrologický termín notifikaci nezaloží. Obecné notifikace ostatních provozních událostí tím nemizí.

### Dokumenty a fotografie

Fotografie měřidel se do systému nenahrávají. Servisní a předávací protokoly se do systému nenahrávají. Systém neukládá odkazy na tyto dokumenty ani jejich metadata. Tabulka příloh, dokumentů ani úložiště nevzniká. Dokumenty fyzicky uchovává předseda SJV mimo systém. Z výměny a z metrologické historie se ukládá jen text ve sloupcích popsaných výše.

## Zdroje odečtů

### `source_streams`

`id`, `code UNIQUE`, `kind` (`radio`, `vendor_decoded`, `manual`, `import`), `description`

- Po migraci 0033 má `sjv_api` na `source_streams` jen `SELECT (id, code)`.

| Stream | Obsah |
| --- | --- |
| `radio` | všechny wM-Bus rámce. Vlastní ESP i libovolný koncentrátor, který rámec skutečně předá, včetně ACRIOS, tvoří jeden stream. Deduplikace je slučuje na úrovni telegramu |
| `vendor:<kód>` | dekódované hodnoty jednoho partnera, když rámec nepředává. Pro ACRIOS je kód `vendor:acrios`. Řádek streamu není tabulka a neříká, které transporty model umí. Jiný výrobce dostane vlastní kód, ne sloupec v tabulkách ACRIOS |
| `manual` | ruční odečet zadaný v administraci |
| `import` | souborový import (CSV a další formát, pro který existuje adaptér) |

`devices.source_stream_id` určuje jen to, kam patří dekódovaná data tohoto zařízení. Surový rámec jde vždy do `radio`, i když ho poslalo zařízení, které jindy posílá jen JSON. Import se do spotřeby dostane až explicitním přiřazením streamu, stejně jako každý jiný přechod zdroje.

### `meter_source_assignments` (preferovaný zdroj)

`id`, `meter_id`, `source_stream_id`, `valid_from`, `valid_to NULL`, `handover_from_reading_id NULL`, `handover_to_reading_id NULL`, `handover_status` (`initial`, `pending`, `verified`, `admin_confirmed`), `reason`, `created_by`, `created_at`

- `EXCLUDE USING gist (meter_id WITH =, tstzrange(valid_from, valid_to, '[)') WITH &&)`
- Každé aktivní měřidlo má v každém okamžiku od první instalace právě jedno přiřazení. Založení měřidla bez počátečního přiřazení API nepřijme a `maintenance.sh` hlásí každou mezeru.

### Efektivní řada a výpočet spotřeby

- Efektivní řada měřidla E(t) se skládá jen z odečtů streamu, který je v čase t přiřazený, a jen z `reading_kind = cumulative`, plus z číselných hraničních hodnot instalací (`initial_value`, `final_value`). NULL `initial_value` není číselná hranice a nesmí se číst jako nula. Profil Sontex 48–65 do E(t) nevstupuje.
- Spotřeba v intervalu ⟨a, b⟩ uvnitř jedné instalace je `E(b) − E(a)`, tedy rozdíl dvou absolutních hodnot téhož počítadla. Intervalové hodnoty a události se do rozdílu nezapočítávají.
- Spotřeba se počítá samostatně v jedné instalaci a na jednom fyzickém měřidle. Rozdíl `final_value` starého měřidla a `initial_value` nového měřidla se jako spotřeba nepoužije. Výměna historické řádky `meter_readings` nemění. Sloupec `installation_id` v `meter_readings` zůstává nepřítomný (R8). R15 se nemění. Ukončení instalace, výměna ani vyřazení historické odečty, `reading_provenance` ani `meter_daily_values` nemažou.
- **Nikdy se nesčítají přírůstky ze dvou streamů za stejné období.** Odečty nepřiřazeného streamu se do spotřeby nepromítnou. Slouží jen ke korelaci a kontrole.
- Mezera v přiřazeném streamu se nedoplňuje z jiného streamu. Spotřeba přes mezeru se spočítá z nejbližších odečtů přiřazeného streamu, protože počítadlo je kumulativní. Hranice měsíce se pak označí jako nepřesná, s uvedením skutečného času použitých odečtů.
- Pokles E(t) bez výměny měřidla je anomálie. Do spotřeby se nezapočte a čeká na rozhodnutí administrátora.

### Přechod na jiný zdroj

Přechod je vždy explicitní akce administrátora (`POST /admin/meters/{id}/source-assignments`). Systém sám zdroj nepřepíná. Když přiřazený stream mlčí déle než nastavená doba a jiný stream měřidlo přijímá, jen navrhne přechod a zobrazí anomálii.

1. Administrátor zadá cílový stream, čas přechodu T (výchozí teď) a důvod. T v minulosti vyžaduje výslovné potvrzení a přepočet.
2. Navázání:
   - `handover_from` = poslední odečet starého streamu ≤ T, hodnota V1,
   - `handover_to` = první odečet nového streamu ≥ T, hodnota V2.

   Když nový stream ještě nedodal odečet, přiřazení vznikne se stavem `pending` a spotřeba se po T nepočítá, dokud odečet nepřijde.
3. Kontroly:
   - stejný registr a jednotka po normalizaci adaptérem,
   - `V2 ≥ V1`,
   - `V2 − V1 ≤ max_flow_per_hour × (t2 − t1)`, pokud je limit nastaven,
   - u měření obou streamů s blízkým časem musí rozdíl hodnot ležet v toleranci. To odhalí posun nebo jiné měřítko.
4. Výsledek: `verified`, nebo zablokování. Zablokovaný přechod může administrátor potvrdit (`admin_confirmed`) jen s důvodem. Systém nikdy sám neopravuje posun ani měřítko.
5. Uložení v jedné transakci:
   - ukončit staré přiřazení (`valid_to = T`) a založit nové,
   - zapsat odkazy na hraniční odečty,
   - zapsat `audit_logs` s hodnotami V1, V2, výsledkem kontrol a důvodem,
   - naplánovat přepočet `meter_daily_values` od t1.

## Zařízení

Identita zařízení a identita měřidla jsou dvě osy. Měřidlo nemá sloupec koncentrátoru. Kdo ho zachytil, plyne z příjmů.

### `devices`

`id`, `code UNIQUE` (`ESP-SJV-001`, `ACRIOS-SJV-001`), `kind` (`esp32`, `concentrator`, `import_channel`), `vendor NULL`, `model NULL`, `hardware_revision NULL`, `adapter NULL`, `source_stream_id NULL`, `status` (`active`, `disabled`, `revoked`), `last_seen_at`, `last_ip`, `clock_offset_ms NULL`, `clock_checked_at NULL`, `created_at`

- `id` je interní surrogate klíč. Po INSERT se nemění, po vyřazení zařízení se znovu nepřidělí a řádek se nemaže.
- `code` je stabilní kód SJV a u MQTT zároveň uživatelské jméno. Není to IMSI, IMEI, sériové číslo ani identifikátor platformy.
- Aktivní provoz přijímače vyžaduje `status = active`. Schéma dál povoluje `disabled` a `revoked`. `disabled` je dočasná deaktivace. `revoked` je trvalé vyřazení. Stavy nejsou zaměnitelné. Deaktivace sama o sobě není trvalé vyřazení. Resolver oba neaktivní stavy odmítne. Ani jeden stav není fyzické odstranění identity ([R44](decisions.md)). Dočasně deaktivovaný přijímač zůstává v `devices` a patří do samostatného administrativního seznamu, nikoli do historického pohledu. Trvale vyřazený přijímač zůstává v `devices` a patří do historického pohledu přijímačů. Historická evidence není samostatná tabulka. Přechod do `revoked` je samostatná administrativní operace. `revoked` je terminální stav. Běžná aktivace ho zpět do aktivního provozu nepřevádí. Opětovná aktivace dočasně deaktivovaného (`disabled`) přijímače zůstává samostatná administrativní operace. Aplikační operace změny `devices.status` zatím není. Zachování identity neznamená zachování oprávnění k MQTT komunikaci ani k příjmu nových dat. `sjv_collector` smí měnit jen `last_seen_at`. Detail: [decisions.md](decisions.md#doplnění-28-12-2026-evidence-přijímačů-disabled-a-revoked), [terminální stavy](decisions.md#doplnění-28-12-2026-terminální-stavy-retired-a-revoked).
- `vendor`, `model` a `hardware_revision` jsou popis. Jejich změna jde do `audit_logs` a `id` nemění. Nevyplňují se odhadem, dokud nejsou známé.
- `adapter` je výchozí adaptér pro nové zprávy tohoto zařízení. Zpráva si verzí adaptéru uloženou na příjmu pamatuje, čím byla rozdělena. Pozdější změna adaptéru staré payloady nepřepisuje.
- Jedno zařízení může mít víc transportů. Sloupec `protocol` ani `payload_kind` proto v tabulce není. Schopnosti jsou v `device_capabilities`.
- Výměna hardwaru je nové `devices.id`. Staré zařízení se odvolá. Měřidla se nepřepisují, protože na koncentrátor vazbu nemají.
- Přijímač je samostatné aplikační zařízení v `devices` ([R43](decisions.md)). Není to měřidlo a `sjv_registry` ho neregistruje. MQTT `devices.code` musí odpovídat MQTT username a Client ID.
- R45: přijímač smí předávat data jen s aktivní identitou v `devices` a jednoznačnou platnou vazbou na `ingest_sources` a povolený endpoint. Nepovolený, deaktivovaný (`disabled`) nebo vyřazený (`revoked`) přijímač data do ingest tabulek neukládá a `resolve_trusted_auth` ho nepustí. Identita deaktivovaného i vyřazeného zařízení se nemaže a řádek se nepřesouvá do archivní tabulky ([R44](decisions.md)). Dočasně deaktivovaný přijímač zůstává v `devices` a v samostatném administrativním seznamu. Historický, tedy trvale vyřazený přijímač zůstává v `devices` a v historickém pohledu administrace. `revoked` je terminální stav a běžná aktivace ho nevrací. Dosavadní telemetrie, události a vazby zůstávají podle příslušných retenčních pravidel. Samotný MQTT účet databázovou identitu nenahrazuje.

### `device_external_ids` (historie identifikátorů)

`id`, `device_id → devices`, `kind` (`imsi`, `imei`, `iccid`, `serial`, `platform_id`, `mqtt_client_id`, `mac`, `esp_instance`, `other`), `value`, `valid_from`, `valid_to NULL`, `origin` (`admin`, `heartbeat`, `api`, `import`, `collector`), `created_at`

- Částečný exclusion constraint. `kind` je v klíči, takže zařízení má v jednu chvíli nejvýš jedno IMSI a nejvýš jedno IMEI a tyto druhy se navzájem neblokují:

```sql
EXCLUDE USING gist (
    device_id WITH =,
    kind WITH =,
    tstzrange(valid_from, valid_to, '[)') WITH &&
) WHERE (kind IN ('imsi', 'imei', 'iccid', 'esp_instance'))
```

  `serial`, `platform_id`, `mac` a `other` mohou být souběžně víc hodnot. Aktivní unikátnost hodnoty drží index níže.
- `CREATE UNIQUE INDEX ON device_external_ids (kind, value) WHERE valid_to IS NULL`
- IMSI, IMEI ani ICCID nejsou primární klíč. Výměna SIM: otevřené řádky `imsi` a `iccid` dostanou `valid_to` a vloží se nové hodnoty se stejným `device_id`. Historie zařízení zůstane na původním `id`. IMEI se při výměně SIM nemění.
- Stejná aktivní hodnota nesmí patřit dvěma zařízením. Když autentizované zařízení ohlásí identifikátor, který drží jiné aktivní zařízení, řádek se nepřesune. Vznikne událost `external_id_conflict` a zásah zůstane na administrátorovi.
- Nové zařízení se z dosud neznámého IMSI, IMEI ani identifikátoru v těle zprávy nezakládá.
- `origin` u tohoto řádku: `admin` (administrátorská operace), `heartbeat`, `api` (běžná API operace), `import`, `collector` (operace důvěryhodného collectoru). `collector` je technický původ, nikoli admin role ([R37-O4 U3](decisions.md)).
- `esp_instance` je `instance_id` firmwaru ESP. Nové `instance_id` vzniká **pouze** při autorizovaném factory provisioningu P0–P11 ([R37-O3](decisions.md)). Vymazání NVS/flash u již provisionovaného zařízení **MUST NOT** automaticky vytvořit novou identitu; při `provisioned_once=1` a chybějící nebo poškozené NVS identitě nastává `IDENTITY_LOST` / `UNSAFE`. Rotace identity A→B je samostatný proces dle [R37-O3](decisions.md): zařízeníový drain a `rotation_prepare`/`pending`/`apply` / L1–L5 **plus** výslovné schválení administrátorem vázané na autentizované `D`, `A`, `B` a `rotation_id` (O3 §3a). Zařízení ani VPS nesmí rotaci schválit samy; bez platného admin schválení server **MUST NOT** změnit aktivní řádek `device_external_ids`; odmítnutá/neschválená rotace se nesmí samovolně aktivovat. `origin = collector` rotaci **neschvaluje**. Krátkodobá vazba na epochu bootu zůstává v `device_boots`. Registrace a konfliktní zápis řídí R37 §6: zámek `devices.id FOR UPDATE`, pořadí zámků, ochrana UNIQUE `uq_device_external_ids_active_value` (23505) a exclusion `ex_device_external_ids_active_kind` (23P01), bez automatického převzetí cizí aktivní identity. Při aktivní `A` a uplinku `B ≠ A` zůstane `proof_basis` NULL, dokud není administrátorem schválená rotace. Automatická rotace jen proto, že uplink poslal jinou `instance_id`, není schválena. Persistence/API/ověření schválení a wire literály zůstávají otevřené pod [R37-O4](decisions.md). Produkční první registrace volné hodnoty ([R37-O4](decisions.md) O4-B / U3): výhradně `sjv_esp_instance_register_free(device_id, value)` (`SECURITY DEFINER`, OWNER `sjv_owner`, `EXECUTE` jen `sjv_collector`, bez parametrů `kind`/`origin`/`valid_to`; funkce hardcoduje `origin = 'collector'`). `sjv_collector` **nedostane** obecné `INSERT` ani `UPDATE` na `device_external_ids`. Pojistka P4 při INSERT položky s `proof_basis = esp_queue_v1`: INVOKER trigger volá `sjv_esp_p4_assert(device_id, instance_id)` (DEFINER, bez zápisu), která zamkne `devices D` a aktivní `esp_instance` zařízení D v pořadí §6 a ověří `value = V`. PostgreSQL vyžaduje pro `FOR UPDATE` i `UPDATE` privilege; zámky jdou přes DEFINER. U3 kontrakt je schválený; CHECK/enum `collector` a funkce/trigger v migracích zatím nejsou.

### `device_firmware_history`

`id`, `device_id → devices`, `firmware_version`, `valid_from`, `valid_to NULL`, `origin` (`heartbeat`, `api`, `admin`)

- `EXCLUDE USING gist (device_id WITH =, tstzrange(valid_from, valid_to, '[)') WITH &&)`
- Otevřený řádek je aktuální firmware. Nová verze z heartbeatu nebo API uzavře předchozí řádek a vloží nový v jedné transakci, s auditem. `devices` sloupec firmware nemá, aby nevznikly dva zdroje.

### `device_placements` (historie umístění koncentrátoru a ostatních zařízení)

`id`, `device_id → devices`, `building_id NULL → buildings`, `location NULL`, `valid_from`, `valid_to NULL`, `reason`, `created_by`

- `EXCLUDE USING gist (device_id WITH =, tstzrange(valid_from, valid_to, '[)') WITH &&)`
- Je to historie instalace samotného zařízení, ne přiřazení měřidel. Výměna SIM umístění nemění. `devices.building_id` by tuto historii smazal, proto v `devices` není.

### `device_capabilities`

`id`, `device_id → devices`, `capability` (`mqtt`, `udp_dtls`, `https`, `platform_api`, `raw_wmbus`, `decoded_json`, `csv`, `fragmentation`), `detail jsonb NULL`, `valid_from`, `valid_to NULL`, `origin` (`admin`, `observed`, `vendor_doc`)

- `EXCLUDE USING gist (device_id WITH =, capability WITH =, tstzrange(valid_from, valid_to, '[)') WITH &&)`
- Záznam vzniká z administrace, z dokumentace po PoC, nebo z toho, co zařízení skutečně poslalo. Z názvu ACRIOS se schopnost neodvozuje. Dva modely téhož výrobce mohou mít různou sadu řádků.
- `detail` smí obsahovat třeba prefix topicu, až je známý. Tajemství do něj nepatří.

### `device_credentials`

`id`, `device_id → devices`, `kind` (`mqtt_password`, `api_token`, `client_cert`, `dtls_psk`), `secret_hash NULL`, `cert_fingerprint NULL`, `created_at`, `revoked_at NULL`

- Příchozí tajemství je hash nebo otisk. Otevřená hodnota v tabulce není.
- Metoda se vybírá podle toho, co daný kus hardwaru umí. ESP používá heslo MQTT. U ACRIOS metoda není vybraná, dokud ji neukáže PoC. Jedno zařízení může mít víc řádků.
- Pravidla odvolání a rotace jsou v [security.md](security.md).
- Současný resolver `sjv_ingest.auth_resolve.resolve_trusted_auth` tuto tabulku nečte. Současná MQTT autentizace přijímače je účet v Mosquitto Dynamic Security. Naplnění `device_credentials` proto není podmínkou současné ruční registrace přijímače ([R43](decisions.md)). Heslo se do této tabulky v plaintextu neukládá.

### `device_boots` (bez partitioningu, retence 60 dní)

`device_id`, `instance_id`, `boot_counter`, `epoch_est`, `epoch_uncertainty_ms`, `first_seen_at`, `last_seen_at`

- `PRIMARY KEY (device_id, instance_id, boot_counter)`
- `epoch_est` je odhad času startu zařízení v UTC. Používá se pro výpočet času zachycení ([data-ingestion.md](data-ingestion.md)).
- Platí pro zařízení, která posílají referenci bootu (vlastní ESP). Koncentrátor bez této reference řádek nemá a čas se bere z jeho vlastních údajů, nebo jako `server_only`. Chybějící `rx_uptime` se nedoplňuje.

## Ingest

Čtyři vrstvy z [data-ingestion.md](data-ingestion.md) sedí na těchto tabulkách. Názvy ze zadání, které by se s už existujícím modelem bily, jsou přejmenované:

| Zadání | V návrhu | Proč |
| --- | --- | --- |
| `device_external_ids` | `device_external_ids` | beze změny významu |
| `device_capabilities` | `device_capabilities` | beze změny významu |
| `ingest_endpoints` | `ingest_endpoints` | konfigurace příjmu, ne přijatá data |
| `ingest_sources` | `ingest_sources` | identita příjmového zdroje pro idempotenci. Není to `source_streams` ani `devices.id`. Payload zůstává v `ingest_payloads` |
| `ingest_fragments` | `ingest_fragments` a `ingest_fragment_sets` | sada drží úplnost, timeout a hranici mezi zprávami. Samotný fragment by to neuměl |
| `ingest_rejections` | `ingest_rejections` | odmítnutá obálka. Výsledek jednotlivé položky zůstává na `ingest_receipts`, aby jeden příjem nebyl ve dvou tabulkách |
| dřívější `telegram_receipts` | `ingest_receipts` | jeden tvar příjmu pro všechny transporty |

Žádná tabulka odečtů se nejmenuje podle výrobce ani podle transportu. Všechny cesty končí v `meter_readings`.

R45 zachovává stávající tabulky a jejich historickou identitu. Vyřazení měřidla nebo přijímače je přesun z aktivní evidence do historického pohledu administrace, nikoli fyzické smazání nebo přesun řádku. Dočasná deaktivace přijímače (`disabled`) přijímač do historického pohledu nepřesouvá; přijímač zůstává v `devices` a v samostatném administrativním seznamu. Identita měřidla zůstává v `meters`, identita přijímače v `devices`. Historická evidence je kategorie nebo pohled, nikoli nová databázová tabulka. R45 nezavádí novou tabulku pro neznámá měřidla, archivní tabulku, evidenci odmítnutých rádiových telegramů, trvalé receipts pro nepovolené telegramy, nový deduplikační mechanismus ani novou retenční kategorii. Historické odečty, provenience, instalace a výměny zůstávají podle R39/R44. `unknown_meter_sightings` zůstává legacy tabulkou a radio ingress ji neplní.

### `ingest_endpoints` (bez partitioningu)

`id`, `code UNIQUE`, `transport` (`mqtt`, `https`, `udp_dtls`, `platform_api`, `file_import`), `adapter`, `status` (`planned`, `active`, `disabled`), `max_payload_bytes`, `max_batch_items NULL`, `config jsonb`, `description`. `NULL` u obou limitů znamená bez limitu. Kladná hodnota je aktivní limit. Schéma nemá CHECK proti nule ani záporné hodnotě.

- `config` popisuje vazbu bez tajemství: filtr topiců, cestu HTTP, interval dotazu, číslo portu. Hesla, tokeny a klíče jsou v `endpoint_credentials`.
- Katalog počítá s kódy `esp-mqtt`, `esp-https`, `acrios-mqtt`, `acrios-udp`, `acrios-https`, `acrios-platform-api` a `import-csv`. Řádky ACRIOS zůstávají `planned`, dokud PoC nevyplní skutečnou konfiguraci. Prázdné topic názvy se nevymýšlejí.
- MQTT přijímače sdílejí jeden endpoint `esp-mqtt` s `transport = mqtt`. Endpoint se nezakládá znovu pro každý přijímač. Resolver vyžaduje právě jeden aktivní řádek tohoto kódu ([R43](decisions.md)). Migrace tento řádek nezakládají. Historicky 28. 12. 2026 na tehdejší testovací DB byl společný endpoint `esp-mqtt` doložený po dřívější kontrole téhož dne, která ho ještě nenašla. Aktuální stav endpointu na produkční databázi je **NEOVĚŘENO**. Jeho vytvoření je samostatná administrativní operace, protože `sjv_provision` má na `ingest_endpoints` pouze SELECT.
- Vypnutý koncový bod data nepřijímá. Pokus se zapíše do `ingest_rejections` s důvodem `endpoint_disabled`, pokud už spojení došlo tak daleko.

### `endpoint_credentials`

`id`, `endpoint_id → ingest_endpoints`, `kind` (`bearer`, `basic`, `client_cert`, `dtls_psk`), `storage` (`hash`, `kek_enc`), `secret_hash NULL`, `secret_enc NULL`, `cert_fingerprint NULL`, `created_at`, `revoked_at NULL`

- `CHECK` drží kombinaci `kind`, `storage` a vyplněného sloupce. `bearer` a `basic` mají `storage = hash` a jen `secret_hash`. `client_cert` má `storage = hash` a jen `cert_fingerprint`. `dtls_psk` má `storage = kek_enc` a jen `secret_enc`.
- Příchozí ověření je hash nebo otisk. Opakovaně použitelný DTLS PSK je šifrovaný AES-256-GCM hlavním klíčem aplikace, stejně jako klíče měřidel. Rozšifruje se jen v paměti procesu, který ho oprávněně potřebuje. UDP/DTLS listener není přiřazený `sjv_collector`, `sjv_api` ani `sjv_worker`, proto migrace těmto rolím `SELECT` na `secret_enc` nedává. Kdo bude PSK číst, určí až návrh toho listeneru.
- `sjv_readonly` slouží `restore-test.sh` a `backup-verify.sh`. Ty kontrolují obnovená data a řetězec auditu, ne uložené tajemství. Výchozí `SELECT` vlastníka by na této tabulce zahrnulo `secret_enc`, proto ho migrace po vzniku tabulky odebere a ponechá čtení jen `id`, `endpoint_id`, `kind`, `storage`, `created_at` a `revoked_at`. `secret_hash`, `cert_fingerprint` a `secret_enc` v tom seznamu nejsou.
- Hodnota se neloguje a do `ingest_endpoints.config` ani do `ingest_payloads` se nekopíruje. Odchozí token platformy v `endpoint_credentials` není. Jeho uložení je mimo Etapu 1 a vyžaduje samostatné rozhodnutí. Nový sloupec ani `kind` se pro něj nezakládá.

### `ingest_payloads` (měsíční partitions, 36 měsíců) — vrstva A

`id` (sekvence), `partition_month`, `ingest_source_id NOT NULL`, `endpoint_id`, `device_id NULL`, `transport`, `received_at`, `content_kind` (`wmbus_batch`, `wmbus_frame`, `json`, `csv`, `udp_datagram`, `api_response`, `opaque`), `mqtt_topic NULL`, `payload bytea`, `payload_sha256`, `size_bytes`, `origin` (`received`, `assembled`), `fragment_set_id NULL`, `metadata jsonb`

- `PRIMARY KEY (id, partition_month)`
- `partition_month` je měsíc `received_at` v UTC. U `origin = assembled` je to měsíc složení.
- `ingest_source_id → ingest_sources`. Vyplněné vždy, i když `device_id` chybí.
- `payload` jsou bajty, které přišly, bez překódování a bez ořezu. Topic MQTT je vedle nich, protože do těla zprávy nepatří, ale k příjmu ano.
- `origin = assembled` vznikne jen z úplné sady fragmentů a odkazuje na ni. Původní fragmenty v tabulce zůstávají. Složený payload je jejich spojení v daném pořadí, ne náhrada.
- `metadata` smí nést jméno souboru, identifikátor stránky API nebo netajné hlavičky. Autorizační hlavička se neukládá.
- Dekódovaná hodnota bez wM-Bus rámce má `content_kind` `json` nebo `csv` a nevytvoří řádek `raw_telegrams`.
- `opaque` znamená uložené bajty bez zařazení do známého formátu. Když formát ještě není známý bez dalšího vyhodnocení, vloží se `opaque`. Druh se volí při vložení.
- Tělo nad `max_payload_bytes` se sem nezapíše. Odmítnutí je jen v `ingest_rejections`, aby velké odmítnuté zprávy plnily disk.

### `ingest_payload_items` (měsíční partitions, 36 měsíců)

`partition_month`, `payload_id`, `payload_partition_month`, `item_index`, `original bytea NOT NULL`, `message_kind`, `msg_key`, `msg_key_namespace`, `proof_basis`, `identifier_proven boolean NOT NULL`, časové údaje položky, bajty a označení rámce, `group_key`, `fragment_index`, `source_message_ref`, `external_message_id`

Časové údaje položky (shoda s Python uint rozsahy / migrace `0007_source_time_uint`):

- `rx_boot bigint` — CHECK `NULL OR 0 … 4294967295` (uint32)
- `rx_uptime_ms`, `device_rx_unix_ms`, `age_ms`, `tx_uptime_ms` — `numeric(20,0)` — CHECK `NULL OR 0 … 18446744073709551615` (uint64)
- `tx_boot bigint` — CHECK `NULL OR 0 … 4294967295` (uint32); jen na items, ne na receipts
- `tx_instance_id`, `rx_instance_id` text; `tx_at` timestamptz

- `PRIMARY KEY (partition_month, payload_id, item_index)`. Měsíc je v klíči, protože partitionovaný unikátní klíč ho vyžaduje. `CHECK` drží `payload_partition_month = partition_month`, takže identita `(payload_id, payload_partition_month, item_index)` je stejná trojice.
- `FOREIGN KEY (payload_id, payload_partition_month) REFERENCES ingest_payloads (id, partition_month)`
- `CHECK (payload_partition_month = partition_month)` a `CHECK (item_index >= 0)`
- Identita položky v doručení je `(payload_id, payload_partition_month, item_index)`. Čísluje se od nuly v pořadí zdrojové obálky. `item_index = -1` patří jen příjmu prázdné obálky a v této tabulce není.
- `original` jsou bajty této položky. `ingest_payloads.payload` jsou bajty celé obálky. Jedny druhé nenahrazují. Neznámý druh se uloží jako text a `CHECK` příjmu se na něj nepoužije, aby bajty nezmizely.
- `msg_key` a `msg_key_namespace` jsou text, který zdroj poslal. `identifier_proven` je uložený vstupní boolean a načtení ho vrátí; důkaz identity to není. `proof_basis` se z něj nevyplní. Pro vlastní ESP na MQTT schválilo [R37](decisions.md) bázi `esp_queue_v1` (R20 `item_index` pro tuto bázi je vždy 0) a [R37-O4](decisions.md) produkční cestu: obecná `accept()` ukládá `proof_basis` NULL; `trusted_esp_accept` v TX1 ukládá konečnou `esp_queue_v1` nebo NULL. Cílový BEFORE INSERT trigger (`SECURITY INVOKER`) při `esp_queue_v1` ověří mqtt transport/namespace, kanonický `msg_key` a zavolá `sjv_esp_p4_assert`; přímý INSERT bez platné vazby D↔V musí selhat. Trigger neprokazuje P2 ACL. Současný `accept` stále ukládá `proof_basis` prázdnou; SQL pojistka není v head migraci. Hash tu není a nový sloupec pro immutable otisk R37 nezavádí.
- Řádek je uložený vstup, ne výsledek. Příjem vzniká až vyhodnocením. Prázdná obálka má nula těchto řádků.
- Retence je retence payloadu. Partition položek měsíce M se odpojí dřív než `ingest_payloads` měsíce M.

### `ingest_sources` (bez partitioningu, trvale)

`id`, `code UNIQUE`, `kind` (`device`, `platform`, `import`), `msg_key_scope` (`transport`, `device`), `device_id NULL → devices`, `endpoint_id NULL → ingest_endpoints`

- `id` je identita příjmového zdroje. Po založení se nemění. Není to `devices.id` a nesmí se jím nahradit.
- `CHECK ((kind = 'device' AND device_id IS NOT NULL AND endpoint_id IS NULL) OR (kind <> 'device' AND device_id IS NULL AND endpoint_id IS NOT NULL))`
- Fyzické zařízení má právě jeden řádek `kind = device`. Unikátní index je `UNIQUE (device_id) WHERE kind = 'device'`. MQTT a HTTPS téhož zařízení sdílejí tento řádek jako původce, ne jako společný prostor `msg_key`.
- Každý fyzický přijímač má vlastní `ingest_sources` typu `device`. Collector tento řádek při příjmu jen čte. Registraci přijímače collector nezakládá ([R43](decisions.md)). Bez této vazby přijímač podle R45 do aplikačního příjmu nevstoupí.
- Provozní konvence [R44](decisions.md): u fyzického přijímače `ingest_sources.code = devices.code`. Resolver `ingest_sources.code` nečte. Tabulka nemá `status`. Deaktivace ani vyřazení přijímače zdroj nemaže, protože na `ingest_sources.id` odkazují historické příjmy a provenience.
- `msg_key_scope = transport` je výchozí. `msg_key_namespace` v klíči zprávy je pak název transportu. Stejný text `msg_key` na MQTT a na HTTPS jsou dvě doručení.
- `msg_key_scope = device` smí být jen u zdroje, jehož kontrakt prokáže jeden prostor identifikátorů napříč transporty. `msg_key_namespace` je potom konstanta `device`. Firmware ESP popisuje `msg_key` jako vlastnost záznamu fronty při opakovaném odeslání. Nepopisuje, že MQTT a HTTPS jsou jeden prostor. Dokud to firmware výslovně nezaručí, ESP zůstává `transport`.
- Platforma a import mají povinné `endpoint_id`. Unikátní index je `UNIQUE (endpoint_id) WHERE kind <> 'device'`. Účet platformy není zařízení. Koncentrátor uvnitř odpovědi se na `devices` namapuje jen přes už uložené `device_external_ids` a na klíč idempotence se tím nepřesune.
- Budoucí zdroj bez fyzického zařízení je další `kind` a další řádek s vlastním `id`. Klíč prokázané položky zůstává `(ingest_source_id, msg_key_namespace, msg_key, item_index)`.
- Stejný text `msg_key` dvou různých `ingest_source_id` jsou dvě zprávy. Sloučení by schovalo doručení z druhého zdroje.

### `ingest_message_keys` (bez partitioningu, 60 dní)

`ingest_source_id NOT NULL → ingest_sources`, `msg_key_namespace text NOT NULL`, `msg_key text NOT NULL`, `item_index int NOT NULL`, `message_kind` (`telegram`, `decoded`, `telemetry`, `event`, `heartbeat`, `import_row`), `first_received_at`, `last_received_at`, `delivery_count`, `outcome`, `receipt_id NULL`, `receipt_partition_month NULL`

- `PRIMARY KEY (ingest_source_id, msg_key_namespace, msg_key, item_index)`. NULL v klíči není. `item_index` patří do klíče, protože jedna zpráva má víc položek. Klíč bez něj by druhou položku prvního doručení označil jako opakované doručení celé zprávy a odečet by nevznikl.
- Zpráva s jednou položkou má `item_index = 0`. Pořadí bere adaptér ze zdroje. Když zdroj pořadí nemá, dostane ho položka podle pořadí v payloadu a to pořadí se uloží. Skutečné položky se číslují od nuly.
- `ingest_receipts.item_index = -1` patří jen příjmu obálky, která žádnou položku nemá. Není to položka, řádek `ingest_message_keys` pro něj nevznikne a s čísly `0 .. n-1` se nepotká.
- Řádek vznikne jen tehdy, když zdroj poslal identifikátor a je prokázané, že se během 60denní retence klíče neopakuje. `sha256` těla se do `msg_key` neukládá.
- `msg_key_namespace` je transport, nebo `device` při `msg_key_scope = device`. Stejný text v jiném namespace není stejná zpráva.
- `outcome` je uložený výsledek této položky, jeden ze stavů ACK ([data-ingestion.md](data-ingestion.md)). Není to stav ostatních položek.
- `delivery_count` je počet doručení této položky. Evidence doručení jsou řádky `ingest_receipts` s týmž klíčem a `item_index`. Samotný počet je nenahrazuje.
- `FOREIGN KEY (receipt_id, receipt_partition_month) REFERENCES ingest_receipts (id, partition_month)` míří na první příjem této položky.
- První doručení zprávy zpracuje každou položku. Opakované doručení narazí na klíč téže položky, přidá příjem `duplicate_delivery` a odečet znovu nezaloží.
- Bez prokázaného identifikátoru klíč nevznikne. Každé doručení každé položky zůstane vlastní příjem a vlastní pozorování.
- ESP má vlastní `msg_key` na položku fronty; při `proof_basis = esp_queue_v1` je R20 `item_index` vždy 0 (R37). R20 vzniká i při terminálním `invalid`, pokud je důkaz a COMMIT (R37-O1 D6). TX1 `ingest_payload_items.item_index` zůstává pořadím v obálce. U ACRIOS důkazní báze schválená není a do PoC se nedoplňuje.

### `telegram_dedup_keys` (bez partitioningu, 60 dní)

```sql
CREATE TABLE telegram_dedup_keys (
    id                   bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    meter_key            bytea       NOT NULL,  -- M (2 B) + A (4 B), celkem 6 B
    access_number        smallint    NOT NULL,  -- -1, pokud rámec ACC nemá
    frame_hash           bytea       NOT NULL,  -- sha256 kanonického rámce
    anchor_at            timestamptz NOT NULL,  -- odhad času zachycení prvního příjmu
    dedup_window         tstzrange   NOT NULL,  -- [anchor_at - W/2, anchor_at + W/2)
    raw_telegram_id      bigint      NOT NULL,
    raw_partition_month  date        NOT NULL,
    created_at           timestamptz NOT NULL DEFAULT now(),
    EXCLUDE USING gist (
        meter_key     WITH =,
        access_number WITH =,
        frame_hash    WITH =,
        dedup_window  WITH &&
    )
);
CREATE INDEX ON telegram_dedup_keys (meter_key, access_number, frame_hash);
```

- Chybějící `access_number` se ukládá jako `-1`. V dokumentaci postupu se sloupec nejmenuje `acc`. ACC je jen název pole wM-Bus, které se do sloupce ukládá.
- `anchor_at` ani `dedup_window` se po zápisu nemění, takže okna se neřetězí.
- Druhý index slouží k vyhledání stejného obsahu v retenci klíče. Nález mimo `dedup_window` není potvrzená duplicita. U kotvy `server_only` se podle něj telegramy neslučují ([data-ingestion.md](data-ingestion.md#kotva-server_only)).
- `raw_telegram_id` a `raw_partition_month` ukazují na telegram, který okno založil. Pseudokód ingestu používá tato jména, ne `raw_id` a `partition_month` bez rozlišení.

### `raw_telegrams` (měsíční partitions; návrh retence 24 měsíců — viz R39)

`id` (sekvence `raw_telegrams_id_seq`, hodnota se alokuje před vložením), `partition_month`, `meter_key` (stejných 6 B jako `meters.meter_key`: normalizované M-field 2 B + A-field ID 4 B), `meter_id NULL`, `access_number`, `ci_field`, `encryption_mode`, `canonical_frame bytea`, `frame_hash`, `normalizer_version`, `anchor_at`, `time_source`, `first_server_received_at`, `receipt_count`, `capture_device_ids bigint[]`, `decode_status` (`pending`, `decoded`, `failed`, `no_key`, `suspect_replay`, `needs_review`, `ambiguous`), `decode_error NULL`, `decoder_version NULL`

**Historie:** původní návrh = všechny telegramy / 24 měsíců. **Platné R39:** poslední telegram měřidla za kalendářní den / retence **36 měsíců**; původní binární payload + metadata.
**Současný návrh/SQL:** unikátní telegramy (dedup v okně) v měsíčních partitions s retencí **24 měsíců** kotvy; denní výběr / 36 měsíců **není**. To je **nesoulad** — kód se nemění ([decisions.md](decisions.md) R39, [data-contract.md](data-contract.md)).

- `PRIMARY KEY (id, partition_month)`
- **R7 / R45:** řádky jen pro **evidovaná a povolená** měřidla po úspěšném ingressu. Nové telegramy neznámých ani jinak nepovolených ID se sem (ani do jiných ingest tabulek) neukládají. Identita historického měřidla v `meters` zůstává.
- Řádek vznikne jen ze skutečného wM-Bus rámce. JSON, CSV ani odpověď API sem nepatří a fiktivní rámec se pro ně nevytváří.
- **R39 cíl:** dlouhodobá denní evidence je `raw_telegram_daily` (poslední platný telegram dne / 36 měsíců), ne nekonečná sada unikátů v `raw_telegrams`.
- `canonical_frame` je kanonická podoba po ověření CRC. Původní bajty obálky jsou v `ingest_payloads`, vyříznutý rámec včetně CRC v `ingest_receipts.original_frame` a v denním keeperu. Kanonická podoba původní data nenahrazuje.
- `raw_telegram_daily` není zdroj `decode_queue`. Fronta ukazuje na jednotlivý `raw_telegrams` řádek se `decode_status = pending`.
- `receipt_count` je počet rádiových příjmů připojených k telegramu. První přijetí ho nastaví na 1, potvrzená duplicita uvnitř okna ho zvýší o 1. `duplicate_delivery` stejné R20 položky `receipt_count` nemění.
- `capture_device_ids` je seznam přijímačů, které tento telegram zachytily. Potvrzená duplicita doplní `device_id` nového příjmu, pokud v seznamu ještě není. Opakované doručení stejné položky seznam nemění.
- Potvrzená duplicita vznikne jen při překryvu uložených oken `telegram_dedup_keys.dedup_window`. Shodný obsah mimo tento překryv se k původnímu telegramu nepřipojí.
- `needs_review` a `ambiguous` rámec ukládají a do `decode_queue` ho nedávají. `ambiguous` se nepřipojí k staršímu telegramu se stejným `access_number` a `frame_hash`. Starší řádek se kvůli němu nemění. Osmibitové `access_number` se ve 60 dnech přetočí, takže shoda mimo `dedup_window` není důkaz stejného vysílání.

### `ingest_receipts` (měsíční partitions, 36 měsíců) — vrstva B

`id` (sekvence), `partition_month`, `server_received_at`, `payload_id`, `payload_partition_month`, `content_hash bytea NOT NULL`, `item_index NOT NULL`, `ingest_source_id NOT NULL → ingest_sources`, `endpoint_id`, `device_id NULL`, `device_attribution` (`authenticated`, `mapped`, `unattributed`), `message_kind` (`raw_wmbus`, `decoded`, `telemetry`, `event`, `heartbeat`, `import_row`), `msg_key NULL`, `msg_key_namespace NULL`, `external_message_id NULL`, `transport` (`mqtt`, `https`, `udp_dtls`, `platform_api`, `file_import`), `device_rx_unix_ms NULL`, `rx_instance_id NULL`, `rx_boot NULL`, `rx_uptime_ms NULL`, `age_ms NULL`, `tx_at NULL`, `tx_uptime_ms NULL`, `captured_at_est`, `time_source` (`boot_epoch`, `device_clock`, `server_only`), `time_uncertainty_ms`, `time_flags text[]`, `rssi NULL`, `frame_format NULL`, `original_frame bytea NULL`, `fragment_set_id NULL`, `raw_telegram_id NULL`, `raw_partition_month NULL`, `decoded_observation_id NULL`, `decoded_partition_month NULL`, `status`

Časové sloupce receipts (migrace `0006_esp_o4b` + `0007_source_time_uint`): `rx_boot bigint` uint32 CHECK; `rx_uptime_ms`, `device_rx_unix_ms`, `age_ms`, `tx_uptime_ms` — `numeric(20,0)` uint64 CHECK. Sloupec `tx_boot` na receipts **není**.

- `PRIMARY KEY (id, partition_month)`
- `partition_month` je první den měsíce `server_received_at` v UTC. `CHECK (payload_partition_month = partition_month)`. Tento `CHECK` není cizí klíč.
- Na `ingest_payloads` cizí klíč není. Stejný měsíc payloadu a příjmu drží jen `CHECK`. Retenční funkce se na neexistující klíč nespoléhá a před odstraněním payloadu zbývající příjmy spočítá.
- Na `raw_telegrams` a `decoded_observations` cizí klíč není. `raw_telegram_id` s `raw_partition_month` a `decoded_observation_id` s `decoded_partition_month` jsou odkaz pořízený v okamžiku zápisu. Telegram z ledna smí být smazaný dřív než příjem z prosince. Cizí klíč by buď příjem smazal s lednovou partition, nebo by lednový telegram držel až do retence prosincového příjmu. Ani jedno neodpovídá retenci 24 měsíců od skutečného přijetí.
- Příklad: telegram má kotvu v lednu 2027 a jeho partition se maže, když je leden 2027 starší než 24 měsíců. Další koncentrátor doručí svůj příjem v prosinci 2028. Příjem leží v partition prosince 2028 a maže se, až když je prosinec 2028 starší než 24 měsíců. Sloupce `raw_telegram_id` a `raw_partition_month` dál nesou lednovou identitu. Po smazání lednové partition se z nich řádek nenačte. To není porušený cizí klíč, protože cizí klíč tam není.
- `status`: `new_telegram`, `duplicate`, `probable_duplicate`, `needs_review`, `duplicate_delivery`, `content_mismatch`, `uncertain`, `id_collision`, `suspect_replay`, `unknown_meter`, `unknown_device`, `crc_error`, `invalid`, `too_old`, `accepted`, `unresolved`, `conflict`. Hodnoty `unknown_meter` a `unknown_device` zůstávají v historickém schématu. Radio ingress podle R7/R45 pro odmítnutý nepovolený telegram nový receipt nezakládá. `duplicate` je jen potvrzená shoda uvnitř `dedup_window`. `duplicate_delivery` je jen prokázaný identifikátor se shodným immutable obsahem (R37-O1: jen receipt, ne application ACK literál). `content_mismatch` je stejný R20 klíč s jiným `esp_queue_immutable_v1` (R37-O1 D1); `ingest_message_keys` se při něm nemění. `uncertain` je stejný `content_hash` bez prokázané identity. `id_collision` je stejný text `msg_key` v jiném namespace téhož zdroje. Ani jeden z nich není tiché sloučení. Kontrakt R37-O1 schvaluje `content_mismatch`; CHECK enum v migraci ho **zatím nepřidává** — implementační krok.
- `ingest_source_id` je povinné. `device_id` je fyzická atribuce a smí být NULL. Tělo zprávy ho nepřepíše. Nové zařízení z těla nevznikne.
- `content_hash` je `sha256` kanonického těla položky. Není to identifikátor zprávy ani primární klíč. U příjmu s `item_index = -1` tělo položky není, takže `content_hash` je `sha256` původních bajtů celé obálky. Ani tento hash identita zprávy není.
- Identita doručení je `(id, partition_month)`. Identita prokázané položky je `(ingest_source_id, msg_key_namespace, msg_key, item_index)`. Bez prokázaného `msg_key` je položka totožná s tímto doručením a s řádkem pozorování, který z něj vznikl.
- Prokázané opakované doručení se shodným immutable obsahem vloží další příjem `duplicate_delivery` do měsíce svého `server_received_at`, zvýší `delivery_count` a nevloží telegram, pozorování ani odečet. Odkaz na původní výsledek jsou sloupce bez cizího klíče (`keys.outcome` beze změny). Při jiném immutable hashu vznikne receipt `content_mismatch` bez změny keys (R37-O1).
- Každý příjem má vlastní řádek `ingest_receipts`. Sloupce `device_id`, `server_received_at`, `captured_at_est`, `time_source`, `time_uncertainty_ms` a `time_flags` patří tomuto doručení. Připojení k existujícímu `raw_telegrams` ani `duplicate_delivery` je nepřepisují hodnotami dřívějšího příjmu.
- `original_frame` je vyříznutý wM-Bus rámec. U dekódovaného JSON zůstane NULL. Chybějící rámec se nevytváří.
- Údaje času od zařízení se ukládají, jen když je zdroj poslal. Chybějící `rx_uptime` se nevymýšlí.
- `device_attribution` je `authenticated` z účtu zařízení, `mapped` přes `device_external_ids`, nebo `unattributed`, když platforma pošle identifikátor, který v evidenci není. Poslední případ zařízení nezaloží.

### `ingest_dedup_candidates` (měsíční partitions, 24 měsíců)

`receipt_id`, `receipt_partition_month`, `candidate_raw_telegram_id`, `candidate_partition_month`

- `PRIMARY KEY (receipt_id, receipt_partition_month, candidate_raw_telegram_id, candidate_partition_month)`
- `FOREIGN KEY (receipt_id, receipt_partition_month) REFERENCES ingest_receipts (id, partition_month)`
- Na `raw_telegrams` cizí klíč není. Kandidát smí ležet v jiném měsíci a retence staršího telegramu nečeká na nevyřešenou shodu.
- Řádek znamená jen podobnost uloženého rámce s dřívějším telegramem. Kandidáta nepřepisuje, jeho `receipt_count` nezvedá a odečet nezakládá. Maže se s příjmem.

### `ingest_fragment_sets` (bez partitioningu, mazání nejdřív po fragmentech a ne dřív než 24 měsíců od `first_received_at`)

`id`, `ingest_source_id NOT NULL → ingest_sources`, `endpoint_id`, `group_key`, `message_ref NULL`, `expected_count NULL`, `received_count`, `status` (`collecting`, `complete`, `timed_out`, `conflict`, `isolated`), `first_received_at`, `deadline_at NULL`, `assembled_payload_id NULL`, `assembled_payload_partition_month NULL`

- `PRIMARY KEY (id)`. `id` je identita jednoho pokusu o složení. `group_key` jí není.
- `group_key` posílá zdroj. Jak dlouho ho neopakuje, PoC neví. Návrh ho proto nepovažuje za globálně jedinečný, ani za jedinečný v měsíci nebo po dobu života zařízení. Adaptér k němu nepřidává vymyšlenou předponu. `group_key`, hash payloadu, časová blízkost příjmu ani `source_message_ref` nejsou důkazem identity zprávy.
- `message_ref` není identita zprávy, dokud ACRIOS PoC neprokáže jeho rozsah. Prokázaný rozsah může být užší než současná jedinečnost mezi všemi endpointy, transporty, restarty a v čase. Příkladem je rozsah pouze v rámci transportu. Do výsledku PoC zůstane `message_ref` NULL. Text, který zdroj poslal, zůstane ve `source_message_ref` na fragmentu a `message_ref` sady nevyplní. Konkrétní sloupec ani jiná změna schématu se před výsledkem PoC nevybírá.
- Když PoC prokáže rozsah jen v rámci transportu, musí být transportní namespace reprezentován přímo v databázovém modelu a v odpovídajícím unikátním omezení. `endpoint_id` se za transportní namespace automaticky nepovažuje. Běžný unikátní index PostgreSQL transport JOINem z `ingest_endpoints` nezíská.
- Dokud rozsah není prokázán a reprezentován v databázovém modelu, skládání a příslušné unikátní omezení pro daný zdroj se nezapínají. Ostatní části schématu tím nejsou blokovány. Unikátní index pro `message_ref` se před tímto výsledkem nezavádí.
- Skládání do `collecting` je možné až po tomto prokázání. Fragment se připojí jen ke `collecting` před `deadline_at` a jen se stejným prokázaným `message_ref`. K `complete`, `timed_out`, `conflict` a `isolated` se nepřipojí.
- Každé nové doručení fragmentu bez prokázaného `message_ref` vždy vytvoří vlastní novou sadu `isolated`, vlastní payload a právě jeden řádek `first`. U `isolated` se nikdy nepoužívá `repeat` ani `conflict`. Žádná dodatečně odvozená identita logického fragmentu ani shoda jakýchkoliv údajů, včetně `group_key`, `source_message_ref`, `fragment_index`, `content_hash`, času a identity jednoho transportního přenosu, doručení k existující sadě nepřiřadí. Odlišný hash je další nová sada `isolated`. Původní sada se nezmění, změněný obsah nepřijme a oba payloady zůstanou. `isolated` je konečný stav a nikdy nepřejde do `collecting`, `complete`, `conflict` ani `timed_out`. Neskládá se a dekodér ji nedostane.
- `BEFORE UPDATE` trigger na `ingest_fragment_sets` hlídá jen změnu `status` vůči `isolated`. Odmítne příkaz, když `OLD.status = 'isolated'` a `NEW.status` se liší: z `isolated` nelze přejít do `collecting`, `complete`, `conflict` ani `timed_out`. Odmítne i příkaz, když `NEW.status = 'isolated'` a `OLD.status` se liší: existující sadu z jiného stavu nelze na `isolated` převést. Nová sada `isolated` vzniká jen `INSERT` pro doručení bez prokázaného `message_ref`. `UPDATE`, který `status` nemění, trigger pustí. U řádku, který zůstává `isolated`, tak lze upravit ostatní povolené údaje, pokud řádek dál splní `CHECK`.
- Stav a identita sady drží jeden `CHECK`: `((status = 'isolated' AND message_ref IS NULL AND deadline_at IS NULL) OR (status IN ('collecting', 'complete', 'timed_out', 'conflict') AND message_ref IS NOT NULL AND btrim(message_ref) <> '' AND deadline_at IS NOT NULL))`. `isolated` má `message_ref IS NULL`. `collecting`, `complete`, `conflict` a `timed_out` vyžadují identifikátor, který po odstranění okolních mezer není prázdný. Samotné `IS NOT NULL` nestačí, prázdný řetězec ani řetězec z mezer neprojde.
- `deadline_at` je u skládané sady `collecting` s prokázaným `message_ref` rovno `first_received_at + INGEST_FRAGMENT_TIMEOUT`. Číslo doplní PoC. U `complete`, `conflict` a `timed_out` zůstává lhůta, kterou sada měla jako `collecting`. `CHECK` a trigger jsou invarianty uloženého řádku a změny stavu. Neřídí samy, které řádky timeout proces načte. Timeout proces smí vybrat jen `status = 'collecting' AND message_ref IS NOT NULL AND btrim(message_ref) <> '' AND deadline_at IS NOT NULL`. `isolated`, `complete`, `conflict` a `timed_out` se znovu nezpracovávají.
- Nové doručení s prokázaným `message_ref`, jehož sada je už `timed_out`, se k ní nepřipojí a její stav ani obsah nezmění. Nevznikne `isolated`, protože `CHECK` u `isolated` vyžaduje `message_ref IS NULL`, a nevznikne nová `collecting` se stejným `message_ref`. Payload v `ingest_payloads` zůstane. Doručení se neskládá a dekodér ho nedostane. Má se evidovat jako nepřiřazené a vyžadující samostatné vyhodnocení, dokud samostatný PoC neprokáže bezpečné zacházení a nebude přijato nové rozhodnutí. Tato větev se vyhodnotí dřív než doručení k sadě `complete` nebo `conflict`. Na ty se R32 nevztahuje. Fragment se k nim nepřipojí. Jak se takové doručení dál eviduje, schválená pravidla neurčují. Je to otevřená otázka, ne nové rozhodnutí a ne změna schématu.
- Současné tabulky toto nepřiřazené doručení jednoznačně neevidují. `ingest_fragments` bez `fragment_set_id` nevznikne. Žádný stav `ingest_fragment_sets` nepřiřazené doručení neoznačuje a vazba na původní `timed_out` sadu by ho k ní připojila. `ingest_receipts` umí uložit `payload_id` s prázdným `fragment_set_id`, ale žádný jeho `status` neznamená „prokázaný `message_ref` po `timed_out`, bez skládání a bez dekódování“. `ingest_rejections.reason` takový důvod nemá. Chybí schválený záznam nepřiřazeného doručení s vazbou na `payload_id` a bez sady. To je implementační předpoklad před touto cestou. Schéma se zde nenavrhuje.
- `FOREIGN KEY (assembled_payload_id, assembled_payload_partition_month) REFERENCES ingest_payloads (id, partition_month)` jen při `complete`. Měsíc složeného payloadu je měsíc složení.

### `ingest_fragments` (bez partitioningu, mazání 24 měsíců od `received_at`)

`id`, `fragment_set_id → ingest_fragment_sets`, `fragment_index int NOT NULL`, `payload_id`, `payload_partition_month`, `content_hash bytea NOT NULL`, `source_message_ref NULL`, `received_at`, `delivery_role` (`first`, `repeat`, `conflict`)

- `PRIMARY KEY (id)`
- `CREATE UNIQUE INDEX ON ingest_fragments (fragment_set_id, fragment_index) WHERE delivery_role = 'first'`. První přijatý kus indexu je jeden. Stejný index v jiné sadě je jiný fragment.
- `FOREIGN KEY (payload_id, payload_partition_month) REFERENCES ingest_payloads (id, partition_month)`. Payload zůstává v měsíční partition podle `received_at` tohoto doručení.
- Každý řádek je jedno doručení. Eviduje `payload_id`, `received_at` a `delivery_role` (`first`, `repeat`, `conflict`), spolu se sadou a indexem. Agregovaný počet se neukládá a evidenci nenahrazuje.
- `repeat` a `conflict` jsou možné pouze u sady `collecting` s prokázaným `message_ref`. U `isolated` se nepoužívají. Trigger `BEFORE INSERT OR UPDATE OF delivery_role` to kontroluje v okamžiku vložení nebo změny role. `UPDATE`, který `delivery_role` nemění, trigger znovu nezkoumá. `collecting` už vyžaduje neprázdné `message_ref` a vyplněné `deadline_at`. Unikátní index `message_ref` ani skládání se tím nezavádí.
- Jiný `content_hash` na stejném indexu sady `collecting` s prokázaným `message_ref` uloží řádek `conflict`, přepne sadu na `conflict` a původní řádek `first` nemění. Dekodér se nevolá a chybějící kus se nulami nedoplní.
- Fragment není odečet. Dekodér dostane až složený payload sady `complete`. Skládá se z řádků `first`.

### `ingest_rejections` (měsíční partitions, 24 měsíců)

`id` (sekvence), `partition_month`, `received_at`, `ingest_source_id NULL`, `endpoint_id NULL`, `device_id NULL`, `transport`, `reason` (`auth_failed`, `payload_too_large`, `replay`, `stale`, `fragment_timeout`, `fragment_conflict`, `fragment_unidentified`, `unparseable`, `endpoint_disabled`, `rate_limited`), `payload_id NULL`, `payload_partition_month NULL`, `fragment_set_id NULL`, `detail jsonb`

- `PRIMARY KEY (id, partition_month)`
- `partition_month` je měsíc `received_at`.
- Sem patří obálka, ze které nevznikla položka. CRC, `too_old` a konflikt hodnoty jsou stavy `ingest_receipts`, ne druhý zápis sem. Neznámé nebo jinak nepovolené rádiové měřidlo podle R7/R45 nevytváří `ingest_receipts` ani `ingest_rejections`. Historický text, že neznámé měřidlo je stav receiptu, pro radio ingress neplatí.
- `detail` nemá hesla, tokeny ani tělo, které bylo odmítnuté kvůli velikosti. U `payload_too_large` se uloží jen `size_bytes` a identifikátor volajícího (kód zařízení nebo kód koncového bodu).
- `FOREIGN KEY` na payload je vyplněný, jen když se obálka vešla do limitu a přesto byla odmítnutá (třeba nečitelný formát nebo timeout fragmentů).
- MQTT pre-TX1 rejection smí mít `device_id`, `ingest_source_id` a `endpoint_id` NULL. FK se vyplní jen při jednoznačné vazbě. Nejednoznačnost FK nevynechá zápis.
- Migrace `0031_ingest_rejections_mqtt_delivery` přidává částečný unikátní index `uq_ingest_rejections_mqtt_delivery_sha256` na `(partition_month, (detail->>'delivery_sha256'))` jen pro `transport = 'mqtt' AND detail ? 'delivery_sha256'`. Unikátnost platí uvnitř jedné `partition_month`. Stejný hash ve dvou měsících index sám nezachytí. Historické řádky bez klíče `delivery_sha256` zůstávají. Stav 0031: **HOTOVO · OVĚŘENO IZOLOVANÝMI TESTY**. E2.3 writer hash hledá v aktuálním i předchozím UTC měsíci a index nechává jako poslední ochranu souběhu. Writer partition nezakládá.

### `unknown_meter_sightings` (bez partitioningu)

`meter_key` (stejných 6 B: normalizované M-field 2 B + A-field ID 4 B), `first_seen_at`, `last_seen_at`, `sighting_count`, `last_device_id`, `last_rssi`

- `PRIMARY KEY (meter_key)`
- **R7 / R45 (schváleno):** radio neznámá měřidla se **neukládají** — ani sem, ani do raw/ingest. Tabulka zůstává ve schématu jako **legacy** (legacy granty/retence 90 dní), dokud nebude samostatně zrušena; **radio ingress ji neplní.** Reprocess neznámých není cíl. R45 novou tabulku evidence odmítnutých telegramů, archivní tabulku ani novou retenční kategorii nezavádí. Historické měřidlo zůstává v `meters`, nikoli v této tabulce.

### `decoded_observations` (měsíční partitions, 24 měsíců)

`id` (sekvence), `partition_month`, `ingest_source_id NOT NULL`, `msg_key NULL`, `msg_key_namespace NULL`, `item_index NOT NULL`, `content_hash bytea NOT NULL`, `device_id NULL`, `source_stream_id`, `external_meter_ref`, `meter_id NULL`, `source_measured_at`, `source_time_kind` (`meter_clock`, `concentrator_rx`, `platform_time`, `unknown`), `server_received_at`, `access_number NULL`, `measurement_ref NULL`, `values jsonb`, `vendor_payload jsonb NULL`, `payload_id`, `payload_partition_month`, `adapter`, `adapter_version`, `status` (`accepted`, `unresolved`, `conflict`, `uncertain`, `unknown_meter`, `invalid`)

- `PRIMARY KEY (id, partition_month)`
- `partition_month` je měsíc `server_received_at`. `CHECK (payload_partition_month = partition_month)`.
- `FOREIGN KEY (payload_id, payload_partition_month) REFERENCES ingest_payloads (id, partition_month)`
- Prokázaná zpráva je `(ingest_source_id, msg_key_namespace, msg_key)`. Prokázaná položka je tatáž trojice plus `item_index` a je to primární klíč `ingest_message_keys`. Bez prokázaného `msg_key` je identita položky `id` tohoto pozorování. Čas měření, hodnota ani `content_hash` identita nejsou.
- `content_hash` je `sha256` kanonického těla položky. Stejný hash druhé pozorování nesmaže a neoznačí jako `duplicate`.
- `measurement_ref` se vyplní jen identifikátorem, který zdroj skutečně poslal. Unikátní index na něm není. PoC teprve ukáže, jestli ho ACRIOS má a v jakém rozsahu je jedinečný. Do té doby se podle něj neslučuje.
- Nová položka vloží nové pozorování, i když `source_measured_at`, hodnota nebo `content_hash` už v databázi jsou. Pozorování se nepřepisuje a nemaže kvůli shodě ani kvůli `meter_readings_vendor_time_guard`.
- `accepted` znamená, že z položky vznikl odečet. `unresolved` znamená stejný čas a stejnou hodnotu jako aktivní kumulativní odečet. `conflict` znamená stejný čas a jinou hodnotu. `uncertain` znamená stejný `content_hash` bez prokázané identity zprávy. Ani jeden stav není `duplicate` a původní pozorování nemaže.
- `vendor_payload` je původní JSON položky, když obálka není právě ta položka. Jinak stačí `payload_id`. Rámec se kvůli tomu nevytváří.
- `source_time_kind = platform_time` je čas, o kterém adaptér ví jen to, že ho přidala platforma. Jestli ho ACRIOS posílá, ukáže PoC. Do spotřeby jako hraniční hodnota se nepoužije.
- `device_id` smí být NULL. `ingest_source_id` ne.

### `decode_queue` (bez partitioningu)

`raw_telegram_id`, `raw_partition_month`, `attempts`, `next_attempt_at`, `locked_by NULL`, `locked_at NULL`, `last_error NULL`

- `PRIMARY KEY (raw_telegram_id, raw_partition_month)`
- `FOREIGN KEY (raw_telegram_id, raw_partition_month) REFERENCES raw_telegrams (id, partition_month)`. Cizí klíč záměrně brání smazání partition, ve které ještě čekají telegramy na dekódování.
- Řádek vkládá přijímající proces ve stejné transakci jako nový telegram, a jen při výsledku `pending`. `sjv_collector` a `sjv_api` mají jen `INSERT`. `sjv_worker` řádek nevkládá.
- Worker bere úlohy přes `FOR UPDATE SKIP LOCKED`. K tomu má `SELECT` a sloupcový `UPDATE` u `attempts`, `next_attempt_at`, `locked_by`, `locked_at` a `last_error`. Po N neúspěších (nastavitelné) dostane telegram `decode_status = failed` a úloha se smaže. `DELETE` fronty má jen worker. Zápis `decode_status` a vznik odečtu tato migrace workerovi nedává.

## Odečty

### `meter_readings` (bez partitioningu, trvale)

`id`, `meter_id`, `source_stream_id`, `source_key text NOT NULL`, `source_kind` (`radio`, `vendor_decoded`, `manual`, `correction`, `import`), `reading_kind` (`cumulative`, `interval`, `event`), `quality` (`valid`, `suspect`, `invalid`), `raw_telegram_id NULL`, `decoded_observation_id NULL`, `measured_at`, `time_basis` (`meter_clock`, `capture_estimate`, `source_time`, `manual`), `time_source`, `primary_value numeric(18,6) NULL`, `unit NULL`, `quantity NULL`, `values jsonb`, `status_flags text[]`, `decoder_version NULL`, `adapter NULL`, `adapter_version NULL`, `normalizer_version NULL`, `frame_hash NULL`, `access_number NULL`, `receipt_count`, `capture_device_ids bigint[]`, `corrects_reading_id NULL → meter_readings`, `accepted_at NULL`, `accepted_by NULL`, `superseded_at NULL`, `created_at`, `created_by NULL`

Constrainty a indexy:

- `UNIQUE (source_key)` je globální idempotence. Formát klíče:
  - `raw:<raw_telegram_id>`
  - `vobs:<decoded_observation_id>`
  - `manual:<uuid>`
  - `correction:<uuid>`
  - `import:<dávka>:<řádek>`
- `CHECK (reading_kind <> 'cumulative' OR primary_value IS NOT NULL)`
- `CREATE UNIQUE INDEX meter_readings_vendor_time_guard ON meter_readings (meter_id, source_stream_id, measured_at) WHERE source_kind = 'vendor_decoded' AND reading_kind = 'cumulative' AND superseded_at IS NULL`
  Index chrání jen aktivní kumulativní projekci: v jednom streamu není druhý bod ve stejném čase. Není to identita měření a není to důvod smazat pozorování. Insert odečtu, který na index narazí, se vrátí jen pro řádek `meter_readings`. `decoded_observations` už v téže transakci zůstane.
- Postup dvou vendor payloadů se stejným `measured_at`:
  1. Oba payloady a oba příjmy se uloží. Každý má vlastní `content_hash`.
  2. Vloží se dvě pozorování. Druhé se nevloží příkazem `ON CONFLICT DO NOTHING` a první se neaktualizuje.
  3. První položka smí založit odečet, když není `uncertain` ani `conflict`.
  4. Druhá položka se stejnou hodnotou dostane `unresolved`. S jinou hodnotou dostane `conflict`. Se stejným hashem a bez prokázaného identifikátoru zprávy dostane `uncertain`, i když čas náhodou sedí.
  5. Druhý odečet se nezaloží. Původní odečet se nepřepíše. Administrátor dostane upozornění.
  6. Rozhodnutí administrátora je v auditu. Potvrzení, že jde o jedno měření, pozorování nemaže. Potvrzení, že jde o dvě měření, smí první odečet označit `superseded_at` a z druhého pozorování vložit opravu. Dva aktivní kumulativní body ve stejném čase index dál nepustí. Obě pozorování zůstanou do své retence.
- `(meter_id, measured_at)`, `(meter_id, source_stream_id, measured_at)`, BRIN na `measured_at`.
- Trigger povolí `UPDATE` jen u `receipt_count`, `capture_device_ids` a `superseded_at` (R8). Hodnota, čas, měřidlo, druh, kvalita, zdroj ani verze dekodéru se nemění. `accepted_at` a `accepted_by` trigger měnit nepovolí. `receipt_count` a `capture_device_ids` se mění jen u potvrzeného dalšího příjmu (`duplicate` uvnitř okna nebo `duplicate_delivery`), ne u `probable_duplicate`.
- `reading_kind = cumulative` je stav počítadla. `interval` je přírůstek za období dodaný zdrojem. `event` je událost bez kumulativní hodnoty (`primary_value` smí být NULL). Do spotřeby vstupuje jen kumulativní primární hodnota. R15 dál ukazuje poslední takovou hodnotu přiřazeného streamu. Odečet, který nevznikl, ji nemění.
- `quality` se nastaví při vložení. `suspect` se do spotřeby nepočítá. `invalid` se nepřijme. R8 povoluje pozdější `UPDATE` jen u `receipt_count`, `capture_device_ids` a `superseded_at`, takže jím nelze vyplnit `accepted_at` ani `accepted_by`. Jak se má přijetí `suspect` odečtu zachytit, aniž by se rozsah R8 rozšířil, je otázka k samostatnému rozhodnutí.
- `values` nese další registry téže zprávy, každý s `quantity`, `kind`, `value`, `unit` a `quality`. Nejsou to další řádky `meter_readings` a do spotřeby samy nevstupují.
- `quantity` je veličina primární hodnoty (objem, energie, jednotky poměrového měřiče a další až podle měřidla).
- `capture_device_ids` jsou jen fyzická zařízení. U importu a u platformy bez namapovaného koncentrátoru je pole prázdné. Není to úplná provenience.
- Na `raw_telegrams`, `decoded_observations` ani `ingest_payloads` není cizí klíč. Trvalý původ odečtu je řádek `reading_provenance` spolu s `frame_hash`, verzemi, `receipt_count` a `capture_device_ids`. Detailní příjmy a payloady mají retenci a po jejich smazání se nedají zrekonstruovat.

### Opravy

Postup v jedné transakci:

1. vloží se nový řádek se `source_kind = 'correction'`, stejným `source_stream_id` a `corrects_reading_id`,
2. původní řádek dostane `superseded_at`,
3. `audit_logs` dostane starou a novou hodnotu a povinný důvod,
4. naplánuje se přepočet dotčených dnů.

### `reading_provenance` (bez partitioningu, trvale)

`reading_id PK → meter_readings`, `ingest_source_id NOT NULL → ingest_sources`, `message_id NULL`, `msg_key_namespace NULL`, `item_index NULL`, `content_hash bytea NOT NULL`, `transport`, `endpoint_code`, `first_server_received_at`, `confirmed_source_ids bigint[]`

- Jeden řádek na odečet. Není to kopie příjmu ani payloadu.
- Rozsah je zdroj, který odečet založil: `ingest_source_id`, prokázané `message_id` (jinak NULL), `item_index`, `transport`, kód koncového bodu v době zápisu a `first_server_received_at`. `content_hash` je hash těla, které odečet založilo. Není to identita zprávy a není to cizí klíč.
- `confirmed_source_ids` je souhrn dalších `ingest_sources`, jejichž příjem byl potvrzená duplicita (`duplicate` uvnitř okna nebo `duplicate_delivery` prokázaného identifikátoru). `uncertain`, `id_collision`, `probable_duplicate`, `conflict`, `unresolved` a izolovaný fragment se do pole nepřidají. Není to seznam všech přijímačů, které poslaly podobný obsah.
- Fyzická zařízení potvrzených příjmů zůstávají v `meter_readings.capture_device_ids`. Verze, `frame_hash`, `access_number` a `receipt_count` zůstávají na odečtu.
- Sloupce neobsahují `receipt_id`, `payload_id`, `raw_telegram_id` ani `decoded_observation_id`. Po retenci by to byly odkazy na smazané řádky. Cizí klíče vedou jen na `meter_readings` a `ingest_sources`, které se nemažou. `endpoint_code` je textový snímek, ne cizí klíč.
- `receipt_count` je počet potvrzených příjmů. Není to seznam časů doručení. Po retenci se jednotlivé časy a bajty nedají obnovit.
- `probable_duplicate`, `needs_review` a `uncertain` odečet nezaloží, takže sem řádek nedostanou. Jejich detail zůstane v příjmu a payloadu po dobu jejich vlastní retence.
- Ruční odečet a oprava mají `message_id` rovné `source_key`. Import má `transport = file_import`. Ruční zápis a oprava mají `transport = manual`.

### `meter_daily_values` (bez partitioningu, trvale)

**DDL (migrace `0008`, metadata):** `PRIMARY KEY (meter_id, day)`; `value numeric NOT NULL`; `value_origin` (`observed` \| `carried_forward`); `quality` (`valid`); `source_reading_id → meter_readings`; `carried_from_day` (NULL u observed; `< day` u carried_forward); `measured_at` (čas skutečného měření); `unit`, `quantity`; `computed_at`; `computation_reason`; `row_version`.

- Kalendářní den v `Europe/Prague`.
- Počítá se z efektivní řady (přiřazené streamy). Přepočet: fronta `meter_daily_recompute_requests` + close (`0011`, Q11 A / Q12). Po výměně přepočet uvnitř měřidla; hranice `final_value`/`initial_value` do spotřeby nevstupuje (R31). NULL `initial_value` se do denní řady jako nula nezapisuje.
- Historické denní počítání spotřeby vody se zakládá až pro rok 2027. Zpětná denní historie za roky 2023–2026 se nevytváří. `initial_value = 0` u první historické instalace Apator zůstává údajem instalace a není příkazem k vytvoření zpětné denní historie.

#### Závazná pravidla denní historie (R39) — dešifrovaná data

1. Jedna hodnota / měřidlo / den = **poslední platná** toho dne; více platných → poslední.
2. Uchování **bez časového omezení**; pravidelná záloha s DB.
3. Žádné hodinové řady pro web.
4. Den bez nového platného odečtu → **carry-forward** poslední známé platné hodnoty (`value_origin = carried_forward`); ne nula; ne falešný řádek, pokud měřidlo ještě nikdy nemělo platnou hodnotu.
5. Převzatá ≠ nové měření: `value_origin`, `carried_from_day`, `measured_at` (datum posledního skutečného měření) vs `day` (datum denního záznamu).
6. Neplatný telegram / CRC / odečet MUST NOT přepsat platnou denní hodnotu.
7. **Spotřeba** = rozdíl stavů na hranicích období, **ne** součet denních stavů. Statistiky ze souvislé denní řady (včetně převzatých dnů).
8. Web zobrazí poslední známou hodnotu i při nekomunikaci měřidla v daný den.

Detail: [decisions.md](decisions.md) R39. Stav implementace 22. 12. 2026: schema M1–M3 IMPLEMENTOVÁNO; historické izolované PG IT M3 19. 12. 2026 na `sjv` a `sjv_repeat`. Writer reading→enqueue chybí. Provozní close scheduler NEIMPLEMENTOVÁNO. Historicky 20. 12. 2026 byl testovací PostgreSQL running. Historicky 26. 12. 2026 byla živá testovací DB na `0033_meter_registry_api`. Poslední doložený stav živé testovací DB 28. 12. 2026 je `0034_provision_role`. Izolované ověření 30. 12. 2026 tento historický údaj nemění. Alembic head produkční databáze je **NEOVĚŘENO**. Aktuální zdrojový head je `0043_decode_d5_allowlist`.

### `raw_telegram_daily` (bez partitioningu; keeper má v SQL 36měsíční retenci; scheduler chybí)

**DDL (`0010`):** `PRIMARY KEY (meter_id, day)`; `canonical_frame bytea NOT NULL`; `frame_hash`; `access_number`; `time_source`; `anchor_at`; `first_server_received_at`; soft provenience `source_raw_telegram_id` + `source_partition_month` (bez tvrdého FK na `raw_telegrams`, aby 24m mazání raw neblokovalo keepra); `capture_device_ids`. Jen známé `meter_id` (FK na `meters`).

Účel: **poslední přijatý platný** původní telegram dne jako důkazní podklad (reklamace), bez dešifrování. Odděleno od `meter_daily_values`.

#### Analýza schématu vs závazná pravidla (bez migrace v tomto úkolu)

| Požadavek | Stav schématu |
| --- | --- |
| Denní unikátnost měřidla (dešifrovaná) | **OK** — PK `(meter_id, day)` na `meter_daily_values` |
| Denní unikátnost raw | **OK** — PK `(meter_id, day)` na `raw_telegram_daily` |
| Nahrazení novější hodnotou / souběh | **Částečně** — close + `row_version` + fronta; provozní ověření a reading→enqueue chybí |
| Carry-forward + odlišení | **OK ve DDL** — `value_origin`, `carried_from_day`, `measured_at` |
| Oddělení raw vs dešifrované | **OK** — dvě tabulky |
| Původní telegram včetně CRC | **OK** — `0020` přidalo `original_frame` / `frame_format` / `crc_included`; writer TX2 je plní |
| CRC gate před platným raw | **OK v TX2** — `evaluate_item` + `wmbus_crc`; vadný CRC nezaloží raw ani frontu |
| Retence raw 36 měsíců | **Keeper 36 měsíců**; `raw_telegrams` unikáty zůstávají 24 měsíců jako provozní vrstva dekódování |
| Evidence unknown radio | **Není cíl** — nezavádět; reject bez uložení nového telegramu (R7, R45). Identita historického měřidla v `meters` zůstává. `unknown_meter_sightings` zůstává legacy a radio ingress ji neplní |
| Záloha denní historie | **OK koncepčně** — trvalé tabulky v pgBackRest / Restic; provozní ověření zálohy otevřené |

## Provoz a audit

### `device_telemetry` (měsíční partitions, 36 měsíců)

Normalizovaná provozní telemetrie **přijímače** (R36). Tabulka je obecná, nikoli pouze bateriová; `payload` může nést napájení, signál, teplotu nebo jiné hodnoty společného kontraktu. Není to diagnostika měřidel (R41/M7).

`id`, `partition_month`, `device_id`, `ingest_source_id`, `msg_key_namespace`, `msg_key`, `item_index`, `measured_at`, `received_at`, `instance_id`, `boot_counter`, `uptime_ms`, `time_source`, `time_uncertainty_ms`, `payload jsonb`, volitelně nullable `receipt_id`, `receipt_partition_month`

- `PRIMARY KEY (id, partition_month)`.
- `partition_month` je první den měsíce `received_at` v UTC a `CHECK` vyžaduje shodu s tímto měsícem.
- `device_id → devices` je povinná autentizovaná identita zdroje.
- **R41/M4:** řádek MUST nést úplnou stabilní identitu `(ingest_source_id, msg_key_namespace, msg_key, item_index)` konzistentně s `ingest_message_keys`. Deduplikace položky zajišťuje pouze keys (R20/R36), ne unikát na telemetrii. Nullable soft odkaz `(receipt_id, receipt_partition_month)` je povolen bez tvrdého retenčního řetězení na 36m partitions receipts.
- `measured_at` je čas měření v UTC; `received_at` je skutečný čas příjmu. `time_source` používá `boot_epoch`, `device_clock` nebo `server_only`.
- `instance_id`, `boot_counter` a `uptime_ms` jsou reference zařízení, pokud je zařízení poskytlo. `time_uncertainty_ms` je nezáporná nejistota odhadu.
- Jeden řádek představuje jeden kompletní telemetrický vzorek zařízení. `payload` může obsahovat současně skupiny `power`, teploty, signálu i dalších stavových hodnot; nový sloupec `kind` se pro tyto skupiny nezavádí. `message_kind = telemetry` označuje ingestovanou položku. `payload` obsahuje normalizované hodnoty kontraktu, nikoli tajemství.
- Indexy: `(device_id, measured_at)`, `(ingest_source_id, msg_key_namespace, msg_key, item_index)` a BRIN na `received_at`.
- Cizí klíč na `devices` je `ON DELETE RESTRICT`. Cizí klíč na retenční payload se nepřidává.

`sjv_collector` a `sjv_api` vkládají pouze přes společný ingestovací postup, `sjv_readonly` smí číst a `sjv_maintenance` spravuje partitions a retenci. Žádná aplikační role nemá `UPDATE` ani `DELETE` provozních řádků. **Migrace `device_telemetry` zatím není** (R36/R41 dokumentační cíl).

### `device_events` (měsíční partitions, 12 měsíců)

`id` (sekvence), `partition_month`, `device_id`, `msg_key NULL`, `kind`, `occurred_at NULL`, `received_at NOT NULL`, `payload jsonb`

- `PRIMARY KEY (id, partition_month)`
- `partition_month` je první den měsíce `received_at` v UTC. `CHECK` jiný měsíc odmítne. `occurred_at` smí chybět a smí ležet v jiném měsíci. Měsíc partition neurčuje.
- `FOREIGN KEY (device_id) REFERENCES devices`. Zařízení se nemažou, jen vyřazují.
- Heartbeat aktualizuje `devices` a `device_boots`. Do událostí se zapíše jen změna stavu a hodinový vzorek. Nová verze firmware založí řádek `device_firmware_history`. Původní tělo heartbeatu je v `ingest_payloads` a má příjem `message_kind = heartbeat`, odečet nezakládá.
- **R41/M1:** `device_events` jsou provozní **fakta**, ne lifecycle ticketu. Není tabulka pro každý telemetrický vzorek.
- **R41/N4:** `kind` má dokumentovaný katalog povolených hodnot (např. `battery_low`, `battery_critical`, `power_source_changed`, `charging_changed`, `battery_sensor_fault` a další schválené). Rozšíření katalogu bez zásadní změny schématu (`kind` text). Neznámé `kind` MUST NOT být tiše mapovány na platné alerty. `payload jsonb` nese vendor/HW specifické údaje.
- Vyhodnocení alertů (lifecycle) je v `alert_instances` po COMMIT faktů (R41/M2, M16), ne přepisem eventů.

### `meter_coverage_expectations` (návrh R41/N1)

Evidence očekávaného rádiového pokrytí měřidel přijímači. **Žádná pevná vazba meter→jeden device.**

- Skupinové pokrytí (budova/zóna) i individuální `(meter_id, device_id)`.
- Individuální konfigurace **má přednost** před skupinovou.
- Historie platnosti `valid_from` / `valid_to`.
- Rozlišovat vrstvy: **očekávané pokrytí**, **historicky ověřené zachycení**, **aktuálně dostupný přijímač**.
- Online přijímač sám o sobě **nedokazuje** rádiové pokrytí.
- Multi-capture zůstává v `capture_device_ids` na odečtech/raw.

### `meter_diagnostic_state` / `meter_diagnostic_history` (návrh R41)

Diagnostika **evidovaných** měřidel SJV (R7/M5). Oddělená od ESP telemetrie (M7).

- Current stav (`meter_diagnostic_state`) MUST zůstat dostupný po celou evidenci **aktivního** měřidla; nemaže se retencí historie (N3).
- Historie: výchozí retence **36 měsíců**, nezávisle na raw (N3); provenience a čas původního měření povinné.
- Kotvy M17 (odděleně): poslední přijatý telegram; poslední validní s CRC; poslední úspěšně dešifrovaný. Monitoring MUST NOT vyžadovat neomezené raw (M6, N5); dlouhodobý přehled respektuje R39 M4.
- Položky nesou stav rozpoznání M18: `decoded` \| `raw_uninterpreted` \| `unsupported` \| `invalid`. Neinterpretovaná data nejsou ověřený stav.
- Rozšiřitelnost: `extras` / `undecoded` jsonb pro položky, které zatím neumíme dekódovat.

### `alert_rules` / `alert_instances` (návrh R41/M2)

- `alert_rules`: `code`, `kind` (taxonomie M9), `severity`, `enabled`, `params jsonb` (prahy, okna, hysteréze — M10), `notify_on_resolve` (M13), retenční parametr resolved (N2).
- `alert_instances`: subjekt (`device` / `meter` / `system`), `state` (`open` / `acked` / `resolved`), fingerprint, `opened_at`, `resolved_at`, `suppressed_until`, `context jsonb`; volitelná vazba na spouštěcí `device_event` / diagnostiku.
- Open a acked bez resolve se **automaticky nemažou** (N2). Resolved: výchozí 12 měsíců od `resolved_at`, konfigurovatelné. Admin uzavření MUST být auditovatelné.
- Automatické alerty na růst ESP fronty se **nezavádějí** (M11, R37-O2).
- Metrologie (R31) sem nepatří (M15).

### `notifications` (bez partitioningu)

`id`, `alert_instance_id NOT NULL`, `kind`, `recipient`, `subject`, `body`, `status` (`pending`, `sent`, `failed`), `attempts`, `created_at`, `sent_at NULL`

- **R41/M3:** každá notifikace MUST být dohledatelná k `alert_instances`.
- Odesílá worker přes SMTP (`sjv-egress`). Odeslané a neúspěšné řádky se mažou po 90 dnech (návrh).
- Recovery mail jen pokud pravidlo má `notify_on_resolve` (M13).

### `audit_logs` (bez partitioningu, dlouhodobě)

`id`, `occurred_at`, `actor_kind` (`user`, `device`, `system`), `actor_id NULL`, `action`, `entity_type`, `entity_id`, `before jsonb`, `after jsonb`, `reason NULL`, `ip NULL`, `request_id NULL`, `prev_hash`, `row_hash`

- Žádná aplikační role nemá `UPDATE` ani `DELETE`.
- `row_hash = sha256(prev_hash || kanonický JSON řádku)`. Zápis je serializovaný přes `pg_advisory_xact_lock` s pevným klíčem.
- Odkazy na entity jsou bez cizích klíčů. Audit přežije anonymizaci uživatele i vyřazení zařízení.
- Migrace 0033 přidává částečný unikátní index `uq_audit_logs_meter_register_request_id` na `request_id` pro `action = 'meter.register' AND request_id IS NOT NULL`. Historické auditní řádky se nepřepisují.

### Ostatní

| Tabulka | Retence |
| --- | --- |
| `sessions` (hash id, expirace) | po expiraci |
| `login_attempts` | 90 dní (návrh k potvrzení) |
| `password_reset_tokens`, `invitations` (hash tokenu, expirace) | po expiraci |

## Retence a vazby

| Data | Retence | Způsob |
| --- | --- | --- |
| `meter_readings`, `meter_daily_values`, `reading_provenance`, `ingest_sources` | trvale | nemažou se. Ukončení instalace, výměna ani vyřazení je neodstraňují. Cyklická retence provozních dat je nesmí nahradit |
| `meter_replacement_events`, `meter_verifications`, `meter_installations` | trvale | retence je neodstraňuje. Historická instalace zůstává i po `removed_at` |
| `audit_logs` | dlouhodobě | nemažou se |
| `ingest_payloads`, `ingest_payload_items`, `ingest_receipts` | 36 měsíců stáří měsíce přijetí (`received_at` nebo `server_received_at`) | odpojení a smazání partition. Položky dřív než jejich payload |
| `device_telemetry` | 36 měsíců stáří měsíce `received_at` | odpojení a smazání partition (R36; identita R41/M4) |
| `alert_instances` (resolved) | výchozí 12 měsíců od `resolved_at` (konfigurovatelné) | `DELETE` jen uzavřených; open/acked se auto-nemazají (R41/N2) |
| `meter_diagnostic_history` | výchozí 36 měsíců | nezávisle na raw; current stav aktivního měřidla se nemaže (R41/N3) |
| `ingest_dedup_candidates`, `ingest_rejections`, `decoded_observations` | 24 měsíců stáří měsíce přijetí | odpojení a smazání partition. Položky dřív než jejich payload |
| `raw_telegrams` | SQL/historie: 24 měsíců unikátů; **R39 platné:** poslední za den / **36 měsíců** | dnes partition dle 24 měsíců; denní 36m sada neimplementována |
| `ingest_fragment_sets` | 24 měsíců od `first_received_at`, ale ne dřív než poslední fragment | `DELETE` až když na sadu žádný fragment neukazuje |
| `ingest_fragments` | 24 měsíců od `received_at` | `DELETE` dřív než sada |
| `device_events` | 12 měsíců stáří měsíce `received_at` | odpojení a smazání partition. `partition_month` je měsíc UTC hodnoty `received_at` |
| `ingest_message_keys`, `telegram_dedup_keys`, `device_boots` | 60 dní | `DELETE` v dávkách |
| `device_external_ids`, `device_firmware_history`, `device_placements`, `device_capabilities` | trvale s historií | řádky se neuzavírají mazáním, jen `valid_to` |
| `unknown_meter_sightings` | 90 dní od posledního zachycení | `DELETE` (radio ingress neplní — R7/R41) |
| `login_attempts`, `notifications` | 90 dní (návrh) | `DELETE` |
| `meter_coverage_expectations` | trvale s historií `valid_from`/`valid_to` | R41/N1 |

`sjv_retain_ingest_month(M)` vyhodnotí retenční hranici před každým krokem, nikoli jednou pro celý měsíc. Běh má samostatnou 24měsíční větev (kandidáti, odmítnutí, dekódovaná pozorování, telegramy a fragmenty), 36měsíční payloadovou větev (payloady, položky, příjmy a `device_telemetry`) a samostatné 60denní odstranění klíčů. `device_events` má 12 měsíců, ale zůstává mimo tuto funkci. Každá větev může skončit nezávisle: odložení 24měsíční větve neodkládá 36měsíční větev a naopak. Úspěšné dokončení jedné větve proto pokračuje, i když druhá větev byla odložena. Krok, jehož tabulka ještě nedosáhla vlastní hranice, je no-op a nesmí odstranit partition. Chyba při provádění kroku zastaví další kroky pouze příslušné větve; předchozí potvrzené kroky zůstávají. Odložená větev se při dalším běhu znovu vyhodnotí stejnými podmínkami. `DETACH` a `DROP` jednoho potomka jsou jedna transakce; opakované spuštění je idempotentní.

1. Vstupní kontrola 24měsíční větve ověří, že v `decode_queue` neexistuje řádek s `raw_partition_month = M`. Pokud existuje, zapíše se odložení této větve; 36měsíční payloadová větev tím není automaticky odložena.
2. Kontrola, že telegram měsíce M ve stavu `decoded` má odečet `source_key = raw:<id>`, patří pouze 24měsíční větvi. Chybějící odečet odloží tuto větev. Stavy `needs_review`, `ambiguous`, `pending`, `failed`, `no_key` a `suspect_replay` bez odečtu retenci neblokují.
3. Kontrola odkazů se provádí zvlášť pro právě plánovanou větev. Odkaz, který stejný běh odstraní ve stejné větvi, měsíc neodkládá. Odkaz z jiného měsíce nebo z tabulky, která ještě musí být uchována, odloží jen větev, která by odkaz porušila; příslušný krok zapíše důvod a data nemaže. Příjem na payload cizí klíč nemá, proto se počítá zvlášť.
4. `DELETE` z `ingest_message_keys`, kde `receipt_partition_month = M`, pouze pokud konkrétní příjmy dosáhly 60denní hranice.
5. `DETACH` a `DROP` `ingest_dedup_candidates` měsíce M pouze po dosažení 24měsíční hranice.
6. `DETACH` a `DROP` `ingest_receipts` měsíce M pouze po dosažení 36měsíční hranice.
7. `DETACH` a `DROP` `ingest_rejections` měsíce M pouze po dosažení 24měsíční hranice.
8. `DETACH` a `DROP` `decoded_observations` měsíce M pouze po dosažení 24měsíční hranice.
9. `DELETE` fragmentů s `received_at` v měsíci M pouze po dosažení jejich 24měsíční hranice.
10. `DELETE` sady jen když současně platí jejich vlastní stáří od `first_received_at`, není žádný zbývající fragment a složený payload sady buď chybí, nebo je v měsíci M a nedrží ho odkaz, který tento běh nechá. Sada s pozdním fragmentem zůstane.
11. `DETACH` a `DROP` `ingest_payload_items` měsíce M pouze po dosažení 36měsíční hranice.
12. Před payloadovou větví se znovu spočítají odkazy podle kroků skutečně plánovaných v tomto běhu. Nenulový odkaz, který by po odstranění 36měsíčních položek, příjmů nebo odmítnutí zůstal, zastaví běh před odpojením payloadu. Odkaz z 24měsíční tabulky, která již byla odstraněna při dřívějším běhu, není požadován.
13. `DETACH` a `DROP` `ingest_payloads` měsíce M pouze po dosažení 36měsíční hranice.
14. `DETACH` a `DROP` `device_telemetry` měsíce M pouze po dosažení 36měsíční hranice; tato větev není podmíněna odstraněním payloadové partition.
15. `DELETE` z `telegram_dedup_keys`, které ukazují do měsíce M, pouze podle jejich vlastního 60denního pravidla.
16. `DETACH` a `DROP` `raw_telegrams` měsíce M pouze po dosažení 24měsíční hranice kotvy.

Úspěšný skutečně provedený krok se zapíše do `retention_log` ve stejné transakci jako změna dat. Odložení se zapisuje s důvodem pro konkrétní krok/měsíc; z dokumentace není doloženo, že `retention_log` má samostatný sloupec pro název větve, proto se větev určuje podle kroku a tabulky. Krok přeskočený pouze kvůli vlastní retenční hranici je no-op a nesmí být vydáván za úspěšné odstranění. Neúspěšný krok úspěšný záznam nenechá. Chyba v jedné větvi neinvaliduje již potvrzené kroky jiné větve, ale neúspěšná větev se musí znovu pokusit při dalším běhu. `retention_log` není `audit_logs`. Příjem z pozdějšího měsíce na telegram cizí klíč nemá a tento běh ho nemaže. Opakované spuštění nesmí vytvořit druhé odstranění ani nekonzistentní záznam.

`sjv_retain_ingest_month` potvrdí každý hotový krok příkazem `COMMIT` a pak pokračuje dalším. PostgreSQL v proceduře označené `SECURITY DEFINER` nebo klauzulí `SET` tento příkaz nepovolí. Procedura proto běží s právy volajícího, bez `SET`, a volá jen objekty schématu `public`. Mazání, odpojení partition a zápis protokolu provádějí funkce vlastníka `sjv_owner` s `SECURITY DEFINER`. `sjv_maintenance` do `retention_log` přímo nezapisuje. Volání musí být mimo otevřený transakční blok.

Session zámek `83422027` drží jeden běh přes jeho kroky, takže dva běhy nesmějí retenci provádět současně. Kontrolu měsíce, vyhodnocení odkladu a zápis `deferred` dělá `sjv_retention_capture_gate`. Když po získání zámku nastane zachytitelná chyba, zámek uvolní a chybu předá dál. Chyba před získáním zámku cizí zámek téže session nespouští. Chyba kroku v `sjv_retention_apply_one` uvolní zámek; probíhající krok se vrátí a dříve potvrzené kroky zůstávají. První `COMMIT` procedury je ještě před zámkem, aby volání uvnitř jiného transakčního bloku skončilo dřív, než zámek vznikne. `COMMIT` po získání zámku tato procedura zachytit neumí, protože blok `EXCEPTION` by `COMMIT` zakázal. Selže-li až tento `COMMIT`, zámek v session zůstane. `sjv_retention_release_lock` běží jako `sjv_owner` a odemyká `83422027` jen v této session, dokud ho drží. `sjv_retention_record_failure` zámek nebere, aby nečekal na běžící retenci a neuvolnil zámek, který nezískal. Záznam `failed` přijme jen první den měsíce staršího než 24 měsíců, jeden z dvanácti retenčních kroků a důvod, který po ořezání mezer není prázdný.

Funkce a procedury retence vlastní `sjv_owner`. Pomocné funkce s `SECURITY DEFINER` mají `search_path = public`. Dynamické SQL v `sjv_retention_detach` skládá identifikátory přes `format` s `%I` a jen pro vyjmenované rodiče. `device_events` mezi nimi není. `CREATE` ve schématu `public` má jen `sjv_owner`, ostatní aplikační role mají `USAGE`. `sjv_collector`, `sjv_api` a `sjv_readonly` retenci nespouštějí. `sjv_maintenance` nemá `EXECUTE` na `sjv_retention_month_ok`, `sjv_retention_defer_reason`, `sjv_retention_detach`, `sjv_retention_apply_step`, `sjv_retention_log_deferred` ani `sjv_retention_lock_held`. Má je na veřejné procedury a také na `sjv_retention_capture_gate`, `sjv_retention_apply_one` a `sjv_retention_log_failed`: procedura s právy volajícího tyto interní objekty zavolá jen tehdy, když na ně má `EXECUTE` i volající.

Vyřazení měřidla nebo přijímače retenční mazání nespouští ([R44](decisions.md)). Totéž platí pro `remove_meter` a `replace_meter`. Identita, identifikátory, instalace, výměny, `meter_readings` a `reading_provenance` zůstávají. Denní historie spotřeby zůstává v `meter_daily_values` podle R39: poslední platná hodnota za kalendářní den, včetně carry-forward, bez časového omezení. Telegramy, payloady, receipts, boot záznamy, telemetrie a diagnostické události mají vlastní schválenou cyklickou retenci. R44 nevyžaduje neomezené uchování všech provozních telegramů. Cyklická retence provozních dat nesmí odstranit údaje nezbytné pro historické statistiky a zobrazení spotřeby. R39 a ostatní retenční rozhodnutí zůstávají beze změny.

Smazání nemůže poškodit odečty, protože `meter_readings` a `reading_provenance` nemají cizí klíče na mazané tabulky. `source_key` zůstává unikátní, protože se sekvence neopakují. Po smazání zůstane souhrn původu na odečtu a v `reading_provenance`. Bajty, jednotlivé časy doručení a kandidáti podobnosti zmizí. Telegram ve stavu `ambiguous`, `needs_review` nebo `suspect_replay`, který se do odečtu neuvolnil, trvalý řádek nemá a s partition zmizí. Retence se kvůli němu neprodlužuje a do spotřeby se dodatečně nedostane.

Partitions se zakládají předem pro aktuální a 3 následující měsíce. DEFAULT partition se nepoužívá. `partition_month` payloadu, položky payloadu, příjmu, kandidáta a pozorování je měsíc přijetí. U `device_telemetry` je to měsíc `received_at` v UTC, u telegramu měsíc kotvy a u `device_events` měsíc `received_at` v UTC. Hodnota mimo existující partitions je chyba, která se má projevit. Pro `device_telemetry` je toto cílový návrh R36, nikoli tvrzení o současné migraci.

## Odhad objemu

Počet měřidel (N), interval vysílání v sekundách (i) a průměrný počet přijímačů na telegram (R) zatím nejsou známé.

- unikátní telegramy za den = `N × 86400 / i`
- příjmy za den = `telegramy × R`, plus heartbeat každého zařízení a případné obálky API
- odečty za rok ≈ `telegramy za den × 365` (jen skutečné odečty; opakované doručení a druhý koncentrátor počet odečtů nezvýší)
- objem `ingest_payloads` závisí na velikosti obálek. Heartbeat se ukládá celý. Čísla se dosadí až s počtem zařízení, ne odhadem pro ACRIOS.

Před fází 4 se dosadí skutečné hodnoty. Kdyby trvalé uchování všech odečtů bylo objemově neúnosné, ztenčování starých odečtů vyžaduje samostatné rozhodnutí, protože mění rozhodnutí „trvale“.

## Databázové role

| Role | Práva |
| --- | --- |
| `sjv_bootstrap` | superuser z image. Doložená migrace 26. 12. 2026 se k databázi přihlásila jako `sjv_bootstrap` a sama provedla `SET ROLE sjv_owner` |
| `sjv_owner` | vlastník schématu. Používá jen Alembic |
| `sjv_api` | čtení podle udělených grantů. Zápis budov, bytů v rozsahu 0032, členství, instalací, výměn, metrologické historie, přiřazení zdrojů, alertů, uživatelů a relací podle migrací. INSERT do auditu a notifikací. U `meter_installations`, `meter_replacement_events` a `meter_verifications` smí `INSERT` a `UPDATE` a `DELETE` nemá. Podrobnosti jsou v odstavci Zákaz DELETE. Po 0033 má sloupcový `INSERT` a `SELECT` na `meters` a `meter_external_ids` a `SELECT (id, code)` na `source_streams`. `INSERT` na `meters` AES obálku nezapisuje. `SELECT` na `meter_aes_keys.aes_key_enc` ani `meters.aes_key_fingerprint` nemá. Obecný `UPDATE` ani `DELETE` na `meters` nemá. Přímý zápis do `meter_aes_keys` nemá. Zámky měřidel má přes `EXECUTE` na `public.sjv_registry_lock_meters(bigint[])`. První klíč, doložení platnosti a rotace jdou přes `EXECUTE` na `sjv_meter_aes_key_insert`, `sjv_meter_aes_key_document_validity` a `sjv_meter_aes_key_rotate`. Replay identity a metadata otevřeného klíče jdou přes `EXECUTE` na `sjv_meter_aes_key_replay_mac` a `sjv_meter_aes_key_open_meta`. Mapování bytů a `EXECUTE` `sjv_map_apartment_entrance` nemá. Do `decode_queue` smí jen `INSERT`. `secret_enc` a AES obálky nečte. Migrace nedávají `sjv_api` `INSERT` na `devices`, `ingest_sources` ani `ingest_endpoints`. Granty registru měřidel nejsou oprávnění k registraci přijímačů. Tabulka sama není hotová funkce správce |
| `sjv_provision` | ruční registrace přijímače. Navržené atributy: `LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOBYPASSRLS`. Historicky na živé testovací DB 28. 12. 2026 ověřeno: `rolsuper=false`, `rolcreatedb=false`, `rolcreaterole=false`, `rolinherit=false`, `rolcanlogin=true`, `rolbypassrls=false`. Aktuální stav role na produkční databázi je **NEOVĚŘENO**. Role nemá žádné členství v jiných rolích. Není vlastník tabulek. Má `CONNECT` na `sjv`, `USAGE` na `public`, `INSERT` a `SELECT` na `devices` a `ingest_sources`, a `SELECT` na `ingest_endpoints`. Přímá oprávnění ověřená 28. 12. 2026: `devices` INSERT a SELECT; `ingest_sources` INSERT a SELECT; `ingest_endpoints` SELECT. Nemá `UPDATE`, `DELETE` ani `TRUNCATE`. Nemá `INSERT` ani `UPDATE` na `ingest_endpoints`, práva k `device_credentials`, registru měřidel, payloadům collectoru ani práva `sjv_api`. Společný endpoint `esp-mqtt` touto rolí nezakládá; smí ho jen číst. MQTT účet nezakládá. Není to collector, API ani Alembic. Heslo bylo na tehdejší testovací DB nastavené; přihlášení bylo ověřené. Heslo není v SQL, Gitu ani v dokumentaci. Aktuální stav hesla a přihlášení na produkční databázi je **NEOVĚŘENO**. |
| `sjv_collector` | zápis do ingest tabulek včetně payloadů, fragmentů, kandidátů deduplikace a odmítnutí, `device_telemetry`, `device_boots`, `unknown_meter_sightings`, `device_events`, pozorované schopnosti a firmware z heartbeatu, aktualizace `devices.last_seen_at`. Na `devices` má `SELECT` a sloupcové `UPDATE (last_seen_at)`, nikoli `INSERT`. Na `ingest_endpoints` má jen `SELECT`. Na `ingest_sources` má `SELECT` a `INSERT`. Tento existující `INSERT` grant není schválený provisioning přijímače a collector jím nezakládá kompletní registraci fyzického přijímače: bez řádku v `devices` a bez společného endpointu `esp-mqtt` registrace nevznikne a collector tyto řádky vytvářet nesmí. Resolver potřebné vazby jen čte. Provisioning přijímače je administrativní operace ([R43](decisions.md)). Grant na `device_boots` není runtime zápis; aktuální collector `device_boots` nezapisuje. Do `decode_queue` smí jen `INSERT`, a jen ve stejné transakci jako telegram se stavem `pending`. Na `device_external_ids` má jen `SELECT` (žádné `UPDATE`). Cílové R37-O4: `EXECUTE` na `sjv_esp_p4_assert` a `sjv_esp_instance_register_free` (DEFINER, OWNER `sjv_owner`); široké ani sloupcové `UPDATE` na `device_external_ids` kvůli `FOR UPDATE` nedostane. Dekódování a odečty nezapisuje a `secret_enc` nečte |
| `sjv_worker` | `decode_queue` čte, bere `FOR UPDATE SKIP LOCKED`, aktualizuje sloupce pokusu a zámku a po vyčerpání pokusů řádek smaže. Řádek fronty nevkládá. Od 0040 nemá `SELECT` na `meter_aes_keys`. Obálku získá jen `EXECUTE` na `SECURITY DEFINER` `sjv_meter_aes_key_for_raw_telegram(bigint, date)`. Přímý časový lookup `sjv_meter_aes_key_for_time` worker volat nesmí. Čas zachycení pro jiné účely může číst `EXECUTE` na `sjv_raw_telegram_capture_time`. Má také sloupcový `SELECT` na potřebné sloupce `raw_telegrams` včetně `anchor_at` a `time_source`. `ingest_receipts` přímo nečte. Klíče měnit nesmí. Runtime decode worker dál chybí. Timeout fragmentů, INSERT `meter_readings`, `notifications`, agregace jsou cíl role, ne běžící proces. Klíč AES by dešifroval jen v paměti. `secret_enc` nečte |
| `sjv_maintenance` | partitions, retence, přepočty, INSERT auditu. AES klíče měnit nesmí a `meter_aes_keys` nečte |
| `sjv_readonly` | jen čtení, pro `restore-test.sh` a `backup-verify.sh`. Na `endpoint_credentials` čte jen `id`, `endpoint_id`, `kind`, `storage`, `created_at` a `revoked_at`. `secret_enc` nečte. `meter_aes_keys` ani AES obálky nečte |
| `sjv_decode_d5` | offline D5 validace uložených telegramů. Atributy: `LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOBYPASSRLS`. Nemá členství v jiné roli a žádná role není jejím členem. Nevlastní databázi, schéma, publikaci, default ACL ani jiné objekty. Po 0043 má `CONNECT` jen na aktuální databázi bez `GRANT OPTION`, `USAGE` na `public` bez `GRANT OPTION` a `EXECUTE` bez `GRANT OPTION` jen na `public.sjv_decode_d5_load_telegram(bigint)` a `public.sjv_decode_d5_aes_key_for_raw_telegram(bigint, date)`. Na ostatních databázích nemá přímá oprávnění. Nemá přímý `SELECT` ani DML na `raw_telegrams`, `meters`, `meter_aes_keys`, `decode_queue`, `meter_readings`, `reading_provenance`, HCA tabulky ani allowlist. Nemá `EXECUTE` na obecnou funkci `sjv_meter_aes_key_for_raw_telegram`. Přímé `EXECUTE` na jiné funkce nemá. Oprávnění zděděná jen přes `PUBLIC` se od přímého `GRANT` liší. Veřejné `EXECUTE` pěti existujících triggerových funkcí migrace 0042 ani 0043 nemění. Historické granty z 0042 jsou popsány u migrace 0042 |
| `pgbackrest` | lokální přístup pro zálohy |

Role se zakládají jako v referenci: heslo jde přes `\getenv` a nikdy není v argumentu procesu. `sjv_provision` na nové instalaci čte `POSTGRES_SJV_PROVISION_PASSWORD` stejným způsobem. Compose předává tuto proměnnou z runtime `PG_PROVISION_PASSWORD`. `.env.example` obsahuje `PG_PROVISION_PASSWORD`. Init kontrola `POSTGRES_SJV_PROVISION_PASSWORD` ověřuje před založením rolí. Nová instalace heslo použije při inicializaci PostgreSQL. Existující PGDATA se znovu neinicializuje a samotná změna Compose heslo existující role nenastaví. Existující databáze roli dostane migrací 0034 bez hesla v SQL. `sjv_decode_d5` na nové instalaci čte `POSTGRES_SJV_DECODE_D5_PASSWORD` stejným `\getenv` postupem. Compose předává tuto proměnnou z runtime `PG_DECODE_D5_PASSWORD`. `.env.example` obsahuje `PG_DECODE_D5_USER` a `PG_DECODE_D5_PASSWORD`. Init kontrola `POSTGRES_SJV_DECODE_D5_PASSWORD` ověřuje před založením rolí. Existující databáze dostane roli migrací 0042 bez hesla v SQL. Heslo existující role se nenastaví změnou Compose ani opakováním init skriptů. `PG_DECODE_D5_PASSWORD` se do existujícího runtime `.env` doplní přes `update-env.sh`. Nastavení hesla provede `./scripts/set-decode-d5-password.sh`: hodnota se načte parserem runtime `.env`, role se ověří podle migrace 0042 a heslo se předá `psql` přes stdin příkazu `\password sjv_decode_d5` uvnitř kontejneru `sjv-postgresql`. Heslo nesmí být v argumentu příkazu, SQL souboru ani logu. Historicky na testovací DB bylo heslo role 28. 12. 2026 nastavené a přihlášení bylo samostatně ověřené. Heslo ani hash se nezapisují. Role byla na tehdejším testovacím VPS základně provozně ověřená. Historicky 28. 12. 2026 byly na testovací DB doložené společný endpoint `esp-mqtt` a databázová registrace `esp32-test`. Aktuální stav těchto objektů na produkční databázi je **NEOVĚŘENO**. Row-Level Security je případná pozdější druhá vrstva. Role `pgbackrest` zůstává `LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOBYPASSRLS`. Členství v `pg_checkpoint`, `pg_read_all_settings` a `pg_read_all_stats` má `INHERIT TRUE`, protože PostgreSQL 19 jinak tato členství nezdědí. Členství v `pg_checkpoint` není totéž co právo spouštět zálohovací funkce. V PostgreSQL 19.0 mají `pg_backup_start(text, boolean)`, `pg_backup_stop(boolean)`, `pg_create_restore_point(text)` a `pg_switch_wal()` právo `EXECUTE` jen pro bootstrap superuser, dokud se neudělí zvlášť roli `pgbackrest`. Bez toho `pgbackrest check` a plná záloha končí chybou `permission denied`, i když je `inherit_option` členství true.

## Migrace

- Alembic v `app/backend/alembic/`, jen dopředné migrace. Před každou migrací `deploy.sh` vynutí čerstvou zálohu pgBackRest, takže se místo `downgrade` počítá s obnovou.
- Konvence pojmenování constraintů v SQLAlchemy `MetaData`. Tabulky, klíče, `CHECK`, exclusion constrainty a částečné indexy vznikají z tohoto metadat, aby je `alembic check` viděl. Měsíční partitions, triggery a granty jsou v SQL migrace.
- **Aktuální head kódu:** `0043_decode_d5_allowlist`. Řetěz `0001`–`0043` je lineární. Migrace 0042 a 0043 jsou ve zdrojovém kódu · **IMPLEMENTOVÁNO · NEOVĚŘENO**. Dne 30. 12. 2026 úspěšně proběhl izolovaný integrační testovací běh až do 0039 · **IMPLEMENTOVÁNO · IZOLOVANĚ OVĚŘENO**. Historický izolovaný běh 29. 12. 2026 patřil tehdejšímu headu 0036. Izolované ověření není důkazem nasazení na živou databázi a nedokládá head 0043. **Alembic head produkční databáze:** **NEOVĚŘENO**. SQL kontrola 31. 12. 2026 doložila 2 699 uložených telegramů z 90 různých měřidel a head tím nedoložila. **Historická živá testovací DB:** poslední doložený stav `0034_provision_role` · ověřeno 28. 12. 2026. Migrace 0034 je historicky na testovací DB provozně aplikovaná. Migrace 0035–0043 na produkční databázi jako aplikované doložené nejsou. Tento historický údaj se na produkční databázi nepřenáší. Historicky 26. 12. 2026 byla živá DB na `0033_meter_registry_api` · **IMPLEMENTOVÁNO · PROVOZNĚ OVĚŘENO NA TESTOVACÍM VPS**. Historická migrace 0032 je **IMPLEMENTOVÁNO · IZOLOVANĚ OVĚŘENO** 22. 12. 2026. Historický výsledek 19. 12. 2026 patřil headu `0031_ingest_rejections_mqtt_delivery`. Revision ID 0031 má 36 znaků, proto 0031 rozšířila `alembic_version.version_num` z `VARCHAR(32)` na `VARCHAR(64)`. `test.sh` databázi nespouští; živý běh je `app/backend/tests/isolated-schema-test.sh`.
- Migrace obsahuje ingest, referenční tabulky, R39 objekty, R31 registr, RBAC, pozdější 0019–0031, 0032 vchody, 0033 databázovou podporu registru, 0034 roli `sjv_provision`, 0035 jedinečnost bytů podle vchodu, 0036 úložiště Sontex HCA, 0037–0039 pravidlo NULL `initial_value`, 0040 verzovanou historii AES klíčů, 0041 označení a pořadí měřicí pozice, 0042 roli `sjv_decode_d5` a 0043 D5 allowlist. `device_telemetry` je v migraci `0022`.
- Migrace 0043: odebírá `sjv_decode_d5` sloupcový `SELECT` a obecný AES lookup. Před změnami i na konci ověří přes `pg_auth_members`, že `sjv_decode_d5` není členem jiné role a že žádná jiná role není členem `sjv_decode_d5`. Neočekávané členství migraci zastaví fail-closed a 0043 členství automaticky neodebírá. Zakládá allowlist `sjv_decode_d5_telegram_allowlist` a SECURITY DEFINER funkce `sjv_decode_d5_load_telegram` a `sjv_decode_d5_aes_key_for_raw_telegram`. `sjv_worker` si ponechá `EXECUTE` na `sjv_meter_aes_key_for_raw_telegram`. Stav: ve zdrojovém kódu · **IMPLEMENTOVÁNO · NEOVĚŘENO**.
- Migrace 0042: zakládá roli `sjv_decode_d5` pro offline D5 validaci. `CREATE ROLE` běží před `SET ROLE sjv_owner`. Role dostane jen `CONNECT` na aktuální databázi, `USAGE` na `public`, sloupcový `SELECT` na schválené sloupce `raw_telegrams` a `meters` a `EXECUTE` na `sjv_meter_aes_key_for_raw_telegram(bigint, date)`, vše bez `GRANT OPTION`. Migrace ověří úplné vlastnictví včetně `pg_publication` a `pg_default_acl.defaclrole` a zastaví se, pokud je role grantor nebo grantee default ACL. Přímá ACL se kontrolují jen jako `GRANT` roli `sjv_decode_d5`, včetně sloupců v `pg_attribute.attacl`, všech databází v clusteru, typů, jazyků, tablespace, FDW, foreign serverů, large objects a parametrů. Oprávnění přes `PUBLIC` se za přímý grant nepovažuje. Sloupcová oprávnění na relacích `sjv_owner` se odebírají explicitně. Cizí přímá oprávnění, která `sjv_owner` nemůže odebrat, migraci zastaví. Vlastnictví se nepřevádí a oprávnění ostatních SJV rolí se neodebírají. `PUBLIC EXECUTE` pěti existujících triggerových funkcí se nemění. Heslo role SQL neobsahuje. Stav: ve zdrojovém kódu · **IMPLEMENTOVÁNO · NEOVĚŘENO**. Alembic head produkční databáze je **NEOVĚŘENO**.
- Migrace 0040: zakládá `meter_aes_keys` jako jedinou autoritu AES klíčů, zkopíruje případné `meters.aes_key_enc` beze změny obálky jako nedoložený počátek a starý sloupec odstraní. Zavádí integritní omezení, DEFINER funkce a granty. Decode worker nezavádí. Stav: ve zdrojovém kódu · **IMPLEMENTOVÁNO · NEOVĚŘENO**. Historická živá testovací DB zůstává na `0034_provision_role`. Alembic head produkční databáze je **NEOVĚŘENO**.
- Migrace 0041: přidává `meter_installations.display_name` a `meter_installations.display_order` jako NULL. Existující historické i otevřené instalace se nemění a názvy se neodvozují ze sériových čísel. CHECK zakazuje prázdný vyplněný název a nekladné vyplněné pořadí. Částečný unikát `uq_meter_installations_open_apartment_display_order` platí pro otevřené instalace s vyplněným pořadím. Granty `sjv_api` se nemění. Downgrade je forward-only. Stav: ve zdrojovém kódu · **IMPLEMENTOVÁNO · NEOVĚŘENO**. Historická živá testovací DB zůstává na `0034_provision_role`. Alembic head produkční databáze je **NEOVĚŘENO**.
- Migrace 0035: odstraňuje `uq_apartments_building_unit` až po založení náhradního unikátu a ochrany smíšeného stavu. Ponechává `uq_apartments_entrance_unit_partial`. Při commitu vyžaduje, aby každý přiřazený byt měl odpovídající auditní mapu. Nemění `apartments.id`, mapovací funkci, append-only charakter auditní mapy, vazbu instalací ani globální unikát `building_entrances.entrance_number`. Původní `0032_post.sql` zůstává beze změny. Stav 30. 12. 2026: **IMPLEMENTOVÁNO · IZOLOVANĚ OVĚŘENO** v běhu až do 0039 včetně `building_entrances_migration_tests`. Historické izolované ověření 29. 12. 2026 patřilo tehdejšímu headu 0036. Historická živá testovací DB zůstává na posledním doloženém stavu `0034_provision_role`. Migrace 0035 na historické testovací DB ani na produkční databázi jako aplikovaná doložená není. Alembic head produkční databáze je **NEOVĚŘENO**.
- Migrace 0036: zakládá trvalé tabulky `meter_hca_telegram_frames`, `meter_hca_telegram_snapshots` a `meter_hca_monthly_history`, zámkové funkce, ochranné triggery a granty. Writer ani decode worker 0036 nezavádí. Migrace 0036 poskytuje HCA úložiště, sama však nezavádí runtime writer pro ukládání dekódovaných Sontex telegramů. Stav: ve zdrojovém kódu a **IMPLEMENTOVÁNO · IZOLOVANĚ OVĚŘENO** 30. 12. 2026 včetně `hca_storage_migration_tests`. Historický úspěšný běh 29. 12. 2026 prošel HCA sadu `hca_storage_migration_tests.py` na `sjv` i `sjv_repeat` na tehdejším headu 0036. Předchozí neúspěšný běh téhož dne byl způsoben chybějícími názvy HCA databází v allowlistu. Následně byl allowlist opraven a nový běh prošel. Izolované ověření není důkazem nasazení na živou databázi, produkčního nasazení ani existence těchto objektů na živé DB. Registr měřidel je implementovaný v databázovém modelu a v knihovně `sjv_registry`. Ve zdrojovém checkoutu je jednorázový importní nástroj `sjv_meter_import`; provozní registrace a administrátorské UI zůstávají neověřené. Runtime Sontex decoder/writer a ukládání skutečných HCA telegramů stále nejsou implementované. Snapshot odděluje `current_consumption_hca`, `consumption_at_set_date_hca` a registry 48–65. Registry 48–65 jsou historický profil, nikoliv denní odečty, kumulativní odečty, intervalové odečty ani měsíční spotřeba. Profil nesmí plnit `meter_installations.initial_value` a nesmí se zapisovat jako kumulativní nebo intervalové odečty do `meter_readings`. Nulové historické hodnoty zůstávají platné údaje.
  - INSERT bere zámek v pořadí `meters` `FOR UPDATE`, potom telegram advisory lock, potom kontrolu raw telegramu. `sjv_hca_begin_telegram_write` stejné pořadí používá před čtením raw řádku.
  - PostgreSQL zamkne cílový řádek UPDATE dřív, než spustí BEFORE UPDATE. UPDATE triggery snapshotu a historie proto znovu neberou meter ani telegram lock. Dál vynucují neměnnou identitu a povolený přechod `active → superseded` včetně `superseded_at`. Odložené kontroly 18 registrů, právě jednoho aktivního snapshotu a shody `superseded_at` mezi snapshotem a historií zůstávají.
  - Aplikační role včetně `sjv_worker` nemají na HCA tabulkách `INSERT`, `UPDATE` ani `DELETE`. `sjv_worker` má `SELECT` a `EXECUTE` na `sjv_hca_begin_telegram_write`. Session proměnná nastavitelná klientem zápis nepovoluje.
  - Budoucí writer, až vznikne mimo 0036, musí být `SECURITY DEFINER` s vlastníkem `sjv_owner`, pevným `search_path`, `EXECUTE` jen pro dekódovací roli a bez `EXECUTE` pro `PUBLIC`. Writer nejdřív zavolá `sjv_hca_begin_telegram_write` a teprve potom provede INSERT nebo UPDATE. Přímé DML aplikační roli zůstane odepřené.
  - Snapshot se váže na zakládající trusted receipt se stavem `accepted`. `duplicate` a `duplicate_delivery` jsou pozdější doručení téhož raw telegramu. `source_stream_id` musí být jediný stream `code=radio` `kind=radio`. `ingest_source_id` musí odpovídat tomu jednomu accepted receipt. Schéma nemá unikátní founding-receipt constraint; kontrola proto vyžaduje právě jeden accepted receipt a při nule nebo více řádcích INSERT odmítne. Výběr nepoužívá `MIN`/`MAX` ani pořadí řádků. Ingest writer a jeho statusy 0036 nemění.
- Migrace 0037: `meter_installations.initial_value` smí být NULL. NULL znamená nedoložený stav při montáži a nenahrazuje se nulou. Číselná nula zůstává platný doložený stav.
- Migrace 0038: NULL `initial_value` je povolený jen na první historické instalaci měřidla. Každá další instalace vyžaduje číselnou hodnotu. Výměna dál vyžaduje číselný `initial_value` nového měřidla a číselný `final_value` starého měřidla.
- Migrace 0039: každý `INSERT`/`UPDATE` sloupce `initial_value` nebo `meter_id` zamyká řádek `meters` `FOR UPDATE` před kontrolou `initial_value`. Číselná první instalace se tak serializuje se souběžnou NULL první instalací téhož měřidla. NULL zůstává povolený jen na první historické instalaci. Nula zůstává platná doložená hodnota. Migrace 0037–0039 jsou ve zdrojovém kódu a izolovaně ověřené 30. 12. 2026. Ověření `initial_value` pokrývá první instalaci s NULL, první instalaci s nulou, odmítnutí NULL u druhé instalace, souběžné pokusy o první NULL instalaci a zákaz NULL hodnot při výměně měřidel. Izolované ověření není nasazení na živou databázi.
- Migrace 0034: rozšiřuje databázový model oprávnění a provisioningovou vrstvu přijímačů. Nezavádí nové měřicí tabulky ani nová měřicí data. Založí `sjv_provision`, pokud ještě neexistuje, nastaví schválené atributy a udělí jen `CONNECT`, `USAGE`, `INSERT`/`SELECT` na `devices` a `ingest_sources` a `SELECT` na `ingest_endpoints`. Role nemá `UPDATE`, `DELETE`, `TRUNCATE`, oprávnění zakládat nebo měnit `ingest_endpoints`, přístup k `device_credentials`, oprávnění k registru měřidel a payloadům collectoru, členství v `sjv_owner`, superuser ani oprávnění vytvářet role nebo databáze. `CREATE ROLE` běží před `SET ROLE sjv_owner`, protože `sjv_owner` nemá `CREATEROLE`. Granty provádí vlastník tabulek. Migrace nemění oprávnění `sjv_collector` ani `sjv_api` a nepřevádí vlastnictví. Heslo role neobsahuje. Nová instalace bere heslo z `POSTGRES_SJV_PROVISION_PASSWORD`. Existující databáze dostane roli bez hesla. `PG_PROVISION_PASSWORD` a Compose heslo již inicializované role nezmění. Živá testovací DB je 28. 12. 2026 na `0034_provision_role`. Role existuje, heslo je nastaveno a základní atributy i uvedená přímá oprávnění byly ověřeny. Migrace endpoint `esp-mqtt` nezakládá. Provozní zápisový runbook tím není hotový. Historicky 27. 12. 2026 zůstával poslední známý živý head `0033_meter_registry_api`.
- Migrace 0033: `sjv_api` dostává sloupcové granty na `meters`, `meter_external_ids` a `source_streams` podle `0033_post.sql`. Funkce `public.sjv_registry_lock_meters(bigint[])` je `SECURITY DEFINER`, vlastník `sjv_owner`, `search_path = public, pg_temp`, `EXECUTE` jen pro `sjv_api`, `PUBLIC` bez `EXECUTE`. Index `uq_audit_logs_meter_register_request_id` je částečný unikát na `request_id` pro `action = 'meter.register' AND request_id IS NOT NULL`. Granty collectoru tato migrace nemění. Ověření, že `sjv_collector` nemá registrační oprávnění, je čekající kontrola.
- Historický text, že migrace neobsahuje uživatele, RBAC, budovy, byty, členství, instalace, výměny a metrologii, popisuje stav před `0012`–`0024` a není aktuální.
- `message_ref` unikátní omezení nemá. Skládání fragmentů, spojování podle `group_key` a evidence doručení po `timed_out` implementované nejsou.
- V existující migraci `sjv_collector` dostává `SELECT` na `devices`, `ingest_endpoints` a `device_external_ids`, `UPDATE (last_seen_at)` na `devices`, `SELECT` a `INSERT` do implementovaných ingest tabulek včetně payloadů, položek payloadů, příjmů, odmítnutí, klíčů, fragmentů, sad, kandidátů, `telegram_dedup_keys`, `raw_telegrams`, `decoded_observations`, `unknown_meter_sightings`, `device_boots`, `device_events`, `device_firmware_history` a `device_capabilities`, sloupcové `UPDATE` jen u sloupců, které schválený postup mění (od `0004` `UPDATE (status)` na `ingest_receipts`; od `0030` také `raw_telegram_id`, `raw_partition_month`, `captured_at_est`, `time_source`, `time_uncertainty_ms`, `time_flags` a `UPDATE (receipt_count, capture_device_ids)` na `raw_telegrams`; `EXECUTE` na `sjv_ensure_raw_telegram_partition` a `sjv_raw_telegram_daily_upsert`), a `SELECT` sloupců `meters` kromě `aes_key_fingerprint`. AES obálky v `meter_aes_keys` collector nečte. `USAGE` a `SELECT` má na sekvenci `raw_telegrams`. Na `decode_queue` má jen `INSERT`. Na `device_external_ids` **nemá** `UPDATE` (ani sloupcové); budoucí R37-O4 zámky P4 a první registraci zajišťují DEFINER funkce, ne grant `UPDATE` collectoru. `endpoint_credentials`, `device_credentials`, `meter_readings` a `reading_provenance` nedostává. Zařízení nezakládá, dekódování a odečty nezapisuje a `secret_enc` nečte. `sjv_api` dostává na `decode_queue` jen `INSERT`; cílové oprávnění k `device_telemetry` je součástí R36, nikoli aktuální migrace. `sjv_worker` dostává na `decode_queue` `SELECT`, sloupcový `UPDATE` u `attempts`, `next_attempt_at`, `locked_by`, `locked_at` a `last_error` a `DELETE`. Od 0040 smí číst šifrované AES obálky a volat lookup podle času. Klíče měnit nesmí. `INSERT` do fronty, `secret_enc`, `meter_readings` a zápis `raw_telegrams.decode_status` nedostává. `sjv_maintenance` smí spouštět `sjv_create_month_partition`, `sjv_retain_ingest_month`, `sjv_retention_record_failure` a `sjv_retention_release_lock`. Do `retention_log` přímo nezapisuje. `sjv_readonly` má na `endpoint_credentials` jen sloupcové `SELECT` metadat řádku a `secret_enc` nečte.
