# Implementační plán

Stav: aktuální rámec jsou etapy A–D. Historický úvodní stav fází 1–13 zůstává „čeká na schválení“ jen jako záznam původního plánu. Cílový termín zahájení ostrého sběru skutečných dat je 1. 1. 2027. Schválení dokumentace neznamená souhlas s implementací. Zápis milníku neznamená, že je splněný. Každá fáze končí ověřitelnými kritérii. Změny mimo repozitář (E1–E7 z [external-changes.md](external-changes.md)) se provádějí jen po samostatném schválení.

**Pracovní postup:** ChatGPT analyzuje, navrhuje změny a kontroluje výsledky. Cursor na notebooku upravuje zdrojové soubory a dokumentaci a testy nespouští. Notebook kontroluje diff a Git stav. Testy a integrační ověření se spouštějí na VPS. Commit a push až po kontrole a výslovném schválení.

**R42 (19. 12. 2026, historické rozhodnutí):** tehdejší VPS `sjv-monitoring` bylo označeno jako vývojové a testovací prostředí. R42 nemění R7, R31, R39, R41, MQTT kontrakt ani PostgreSQL jako zdroj pravdy. Aktuální práce probíhá na produkčním VPS. Hostname `sjv-monitoring` sám o sobě prostředí neurčuje. Produkční připravenost sběrného řetězce ani verze produkční databáze tento zápis **neoznačuje** za ověřené. Termín 1. 1. 2027 a znění R33 se nemění.

**Aktuální plán (etapy A–D):**

**Dokončení datové části:** ověřené schéma, registrace měřidel, ruční registrace přijímačů, decode worker, odečty, denní historie, důvěryhodný čas, údržba a retence, provozní E2E, zálohy a obnova, dokumentace. Aktuální práce probíhá na produkčním VPS. Zdrojový kód má Alembic head `0043_decode_d5_allowlist`. Migrace 0042 a 0043 jsou ve zdrojovém kódu · **IMPLEMENTOVÁNO · NEOVĚŘENO**. Dne 30. 12. 2026 úspěšně proběhl izolovaný integrační testovací běh až do 0039 · **IMPLEMENTOVÁNO · IZOLOVANĚ OVĚŘENO**. Izolované ověření není nasazení na živou databázi a nedokládá head 0043. Alembic head produkční databáze je **NEOVĚŘENO**. Historický poslední doložený stav živé testovací DB je `0034_provision_role` · ověřeno 28. 12. 2026; tento údaj se na produkční databázi nepřenáší. Historicky 28. 12. 2026 byly na testovacím VPS doložené migrace 0034, role `sjv_provision`, endpoint `esp-mqtt` a databázová registrace `esp32-test`. Testovací identifikátory se do produkční evidence nepřenášejí. Dne 31. 12. 2026 collector na produkčním VPS zpracoval zprávy z `esp32-test`, dokončil TX1 a TX2 a publikoval Application ACK · **PROVOZNĚ OVĚŘENO**. SQL kontrola doložila 2 699 uložených telegramů z 90 různých měřidel. Aktuální stav běžícího collectoru zůstává samostatně ověřitelný stav. Webové rozhraní v této etapě není. Přijímač se do té doby registruje ručně: MQTT účet přes `scripts/mqtt-users.sh`, společný `esp-mqtt` oprávněnou administrativní cestou a databázové záznamy `devices` a `ingest_sources` rolí `sjv_provision` ([R43](decisions.md)). Collector zařízení ani endpoint nevytváří. MQTT účet sám registraci nedokončí. Historicky 26. 12. 2026 byla živá testovací DB na `0033_meter_registry_api`. U fyzického přijímače platí `ingest_sources.code = devices.code` ([R44](decisions.md)). Identita zavedeného měřidla a přijímače se vyřazením nemaže. Denní historie spotřeby zůstává podle R39. Ostatní provozní a technická data mají vlastní schválenou cyklickou retenci. R39 R44 nemění. Dne 31. 12. 2026 byl image `infrastructure-sjv/wmbusmeters:3.1.1-sontex868` sestaven na aktuálním produkčním VPS. Samostatný test zatím neprošel. Decode worker zůstává NEIMPLEMENTOVÁNO.

**Historické etapa B — odstranění testovacího projektu a čistá instalace:** historický plán. Aktuální práce probíhá na produkčním VPS.

**Historické etapa C — samostatný provozní VPS:** historický plán z 20. 12. 2026. Aktuální práce probíhá na produkčním VPS. Dne 31. 12. 2026 byl produkční příjem a uložení telegramů **PROVOZNĚ OVĚŘENO**. Alembic head produkční databáze zůstává **NEOVĚŘENO**. Kompletní dekódování telegramů zůstává **NEIMPLEMENTOVÁNO**.

**Etapa D — webová administrace:** backendové API a UI nad ověřenou datovou částí. UI se implementuje až po etapě C. Web se teď neimplementuje. Budoucí správa přijímačů (seznam, založení, MQTT identita, databázové vazby, jednorázové zobrazení údajů, deaktivace, aktivace, rotace hesla, poslední komunikace a audit) patří sem. Není to registrace měřidel a není implementovaná. Do etapy D zůstává ruční postup z etapy A. Administrace rozliší připravená, aktivní a historická měřidla a aktivní i historické přijímače. Připravené má `status = active` a dosud nemá žádnou instalaci. Aktivní má `status = active` a otevřenou instalaci; tato kategorie má přednost před historií předchozích instalací. Historické má `status = retired`, nebo `status = active`, již bylo instalováno a nyní nemá otevřenou instalaci. Priorita: nejprve `retired` → historické; jinak `active` s otevřenou instalací → aktivní; jinak `active` bez instalace → připravené; jinak `active` s minulou instalací bez otevřené instalace → historické. `retired` má přednost před ostatními kategoriemi. NULL nebo neplatný `status` se nezařadí do žádné z těchto kategorií. Nově registrované měřidlo bez instalace není historické. U přijímače se `disabled` a `revoked` liší. Vyřazení, deaktivace a výměna identitu nemažou ([R44](decisions.md)). Fyzické `DELETE` zavedené identity není administrativní operace. Tyto pohledy zatím nejsou implementované.

Fáze 1–13 níže jsou **historický fázový plán**. Nejsou aktuální plán, pokud jsou v rozporu s etapami A–D. Historické záznamy se nemažou. Úspěšný test na VPS není povolením produkčního spuštění. Detail: [decisions.md](decisions.md#doplnění-20-12-2026-dlouhodobé-etapy-ad) a [next-steps.md](next-steps.md).

**Testovací data (20. 12. 2026):** data etapy A jsou výhradně testovací a do produkce se nepřenášejí. Produkční databáze vznikne novou instalací a projektovými migracemi. Historický požadavek R42 na přenos testovací databázové historie je nahrazený. Detail: [decisions.md](decisions.md#doplnění-20-12-2026-testovací-data-se-do-produkce-nepřenášejí).

## Vstupy, které blokují konkrétní fáze

| Vstup | Blokuje |
| --- | --- |
| E1 Incus kontejner, kapacita VPS | nasazení na VPS od fáze 1. Historická poznámka plánu připouštěla lokální vývoj a testy; aktuální pracovní postup testuje na VPS a Cursor testy nespouští |
| Schválení a provedení E5 a E6, dostupný domácí `rest-server`, funkční síťové propojení a přístup k repozitáři | fáze 3: vzdálená záloha proti skutečnému domácímu serveru |
| Upload domácí linky | odhad RTO před DR testem ve fázi 13 |
| Počet měřidel a intervaly vysílání | odhad objemu ve fázi 4 |
| Vzorky telegramů, typy měřidel tepla, AES klíče | fáze 6 |
| Hardware ESP | firmware (mimo tento plán, jen návrh) |
| Výsledek ACRIOS PoC (fáze 11) | fáze 12 pro adaptér ACRIOS a, pro daný zdroj, implementaci skládání fragmentů a unikátního omezení rozsahu `message_ref`. Návrh a vytvoření ostatních částí schématu neblokuje |
| E2, E3, E4 | ostrý provoz (fáze 13) |
| SMTP (E7) | odesílání notifikací (fáze 9). Do té doby zůstávají ve frontě a v administraci |

## Fáze (historický plán 1–13; aktuální rámec jsou etapy A–D)

### 1. Kostra repozitáře a skriptů

- `README.md`, `.gitignore`, `.env.example` s `set_*`.
- `scripts/config.sh`, `lib/logging.sh`, `lib/common.sh`, `lib/env/` (`ENV_POLICY`, sync, validace) převzaté z reference a upravené. Parser `.env` bez `eval`.
- `init.sh`, `update-env.sh`, `check-env.sh`, `test.sh --static`, `shellcheck.sh`.
- Compose: čtyři sítě podle [architecture.md](architecture.md), Traefik (bez `docker.sock`), CrowdSec, správa bouncer klíče převzatá z reference, včetně testů. Soubory a offline testy jsou v repozitáři od B1b. Spuštění na testovacím kontejneru tato etapa neprovádí.
- Zafixování verzí: Python, Node a rest-server. PostgreSQL 19.0 a pgBackRest 2.60.1 jsou připnuté rozhodnutím R33. Restic zůstává 0.19.1. Ověření voleb `expire-auto` v pgBackRest 2.60.1 a `manual_ack` v paho-mqtt.
- Hotovo, když:
  - `test.sh --static` a shellcheck projdou,
  - deploy v režimu `local` na testovacím kontejneru spustí Traefik, CrowdSec a `sjv-backup`,
  - kontroly z `checks.md` projdou.

### 2. PostgreSQL a lokální zálohy

- Vlastní image z připnutého `postgres:19.0` a pgBackRest 2.60.1, `--data-checksums`, archivace WAL, `expire-auto = n`. Soubory image a `compose/40-postgresql.yml` jsou v repozitáři. Izolovaný test 20. 11. 2026 dokončil `stanza-create`, `check`, plnou zálohu a obnovu. Doložení 20. 12. 2026 na testovacím VPS: PostgreSQL running a healthy, stanza `sjv` vytvořená a kontrola úspěšná, WAL archivace úspěšná, pgBackRest full backup `20261220-075833F`, `pgbackrest verify` PASS, N2 restore test PASS. PITR na zvolený čas, obnova celého Restic snapshotu a `restore.sh` doložené nejsou. Historický stav před N2: N2 OPEN. Fáze 2 jako historická fáze tím není aktuální plán; aktuální rámec je etapa A.
- Role DB přes `\getenv`, pořadí deploye „nejdřív DB“.
- `scripts/backup.sh` vytvoří jen lokální přípravu: pgBackRest backup, PostgreSQL dump a recovery soubory. Denní Restic snapshot vytváří výhradně `sjv-backup`. `backup-verify.sh`, `backup-status.sh`, `restore.sh` (lokální zdroj) a systemd timery se zámky zatím nejsou. Expire a mazání dumpů skript nedělá.
- Hotovo, když:
  - proběhne PITR obnova do izolovaného kontejneru na zvolený čas,
  - `backup-status.sh` hlásí stáří WAL do 2 minut.

### 3. Vzdálená záloha a test obnovy

- Trvale běžící kontejner `sjv-backup` (`compose/30-backup.yml`), jen na `sjv-egress` a bez publikovaného portu. Plánovač běží uvnitř kontejneru. `scripts/backup.sh` nejprve atomicky zveřejní `preparations/<preparation_id>`; jediný denní Restic vlastník pak v 03:15 ověří `preparations/current` a posílá `pgbackrest/` plus konkrétní přípravu. `wal` posílá jen `pgbackrest/archive/`, běžně po `SJV_BACKUP_WAL_SECONDS` (výchozí 300 s). VPS do vzdáleného repozitáře zapisuje a čte. `rest-server` běží na domácím serveru. Služba `forget` ani `prune` nevolá.
- Zámky: obě úlohy berou exkluzivní `restic-job.lock` bez čekání, takže dva procesy Resticu neběží zároveň. `daily` bere sdílený `backup.lock` a `repo.lock` bez čekání. `wal` `backup.lock` nebere, aby šel dál i během lokální zálohy, a bere sdílený `repo.lock` bez čekání, aby neběžel zároveň s `pgbackrest expire`.
- Při obsazeném `restic-job.lock` nebo `repo.lock` se `wal` hned přeskočí, získané zámky uvolní a další pokus je až po `SJV_BACKUP_WAL_RETRY_SECONDS` (výchozí 60 s). Po úspěchu, prázdném archivu a chybě Resticu zůstává interval 300 s. Plánovač na zámku nečeká.
- `restore-test.sh` ze vzdáleného zdroje (`daily` a přes něj `wal`), s měřením času.
- Do schválení E5 a E6 se testuje proti `rest-server --append-only --private-repos` v lokálním testovacím kontejneru.
- Testy:
  - **append-only** podle [backup-strategy.md](backup-strategy.md#chování-rest-server---append-only): `backup`, `check`, `restore` a `unlock` projdou, `forget`, `prune`, `DELETE` a přepis selžou, cizí cesta je nedostupná,
  - **konzistence:** snapshot `wal` během běžící plné zálohy a během expire. Obnova z `daily` + `wal` musí projít `pgbackrest verify` a PITR na poslední WAL,
  - atomičnost zápisu WAL segmentů v archive-push,
  - obnovovací přístup přes instanci bez `--private-repos` s uživatelem `sjv-recovery`. Účet, instance i klíče `recovery` a `maintenance` jsou NEIMPLEMENTOVANÉ.
- Hotovo, když:
  - všechny testy projdou,
  - `restore-test.sh` ze vzdáleného zdroje projde,
  - vzdálené RPO je v běžném provozu naměřené do 15 minut. Při obsazeném `restic-job.lock` nebo `repo.lock` se `wal` přeskočí a další pokus je až po `SJV_BACKUP_WAL_RETRY_SECONDS` (výchozí 60 s). Dlouhá denní úloha Resticu může 15minutový interval RPO překročit. Souběžný Restic se nespouští.
- Doložení 20. 12. 2026: denní snapshot `6ed56e7ca14702e44cac0d1483ef29e4a27ef5c39e7d186824264882dc5ba951` a `last-restorable` se `status: ok`. `last-restorable` potvrzuje základní kontrolu snapshotu, nikoli obnovitelnost. Pozdější doložení téhož dne: novější snapshot, `restic check` a `pgbackrest verify`. Historický mezistav před kontrolou integrity zůstává. Fáze 3 jako historická fáze zůstává nesplněná, dokud neproběhne obnova celého Restic snapshotu. N2 ani kontroly repository tuto obnovu nenahrazují. Aktuální rámec je etapa A.
- **Bez splnění této fáze se do systému nenahrávají skutečná data.**

### 4. Schéma databáze a migrace

**Stav 22. 12. 2026:** aktuální Alembic head kódu je `0032_building_entrances` · IMPLEMENTOVÁNO · IZOLOVANĚ OVĚŘENO. Historický stav 20. 12. 2026: schéma tehdy končilo `0031_ingest_rejections_mqtt_delivery`; izolovaný test 19. 12. 2026 prošel na `sjv` a `sjv_repeat`; K1 migrace testovací PostgreSQL na `0031` je doložená. Živá migrace na `0032` je NEOVĚŘENO. Chybí `maintenance.sh`, registrace měřidel, decode worker a provozní close. Historický text níže popisuje starší dílčí stav.

Historický dílčí stav: K 20. 11. 2026 byla hotová jen první část: migrace `0001_ingest_schema`, oprávnění přijímajících procesů k `INSERT` do `decode_queue`, spotřeba fronty rolí `sjv_worker` a izolovaný test na prázdné PostgreSQL 19.0. R34 v téže migraci drží roli fragmentu, měsíc `device_events` podle `received_at` a mapování `endpoint_credentials`. K 21. 11. 2026 je v `0003_retention` procedura `sjv_retain_ingest_month` pro ingest starší než 24 měsíců, protokol `retention_log` a izolované testy na PostgreSQL 19.0. Testy pokrývají uvolnění session zámku při zachytitelné chybě, zákaz souběžného běhu, validaci záznamu `failed` a oprávnění rolí. `COMMIT` po získání zámku procedura zachytit neumí; zbytek session odemkne `sjv_retention_release_lock`. Denní `maintenance.sh` a jeho timer hotové nejsou. Fáze 4 tím není uzavřená. Chybí kmenová data, členství, instalace, výměny, metrologie, notifikace, audit, `maintenance.sh` a testy, které na těchto tabulkách stojí. Collector, MQTT a dekodér nejsou součástí této části. `sjv_collector`, `sjv_api` a `sjv_worker` `secret_enc` nečtou. `sjv_readonly` na `endpoint_credentials` čte jen metadata řádku a `secret_enc` ne. Kdo bude DTLS PSK číst, zůstává otevřené do návrhu UDP/DTLS listeneru. Odchozí token platformy v této tabulce není a do Etapy 1 nepatří.

- Alembic podle [database-design.md](database-design.md):
  - kmenová data se soft delete, uživatelé s anonymizací, RBAC (`board` a `technician` nepřiřaditelné),
  - členství, instalace a přiřazení zdrojů s exclusion constrainty,
  - `meter_replacement_events` a `meter_verifications` podle R31. Fáze 4 a 7 nejsou uzavřené a už obsahují instalace a administraci, proto samostatná fáze nevzniká. Tabulka příloh nevzniká. Metrologické termíny systém nehlídá,
  - `source_streams` včetně `import` a `vendor:acrios` jako řádku katalogu, ne jako vlastní tabulky,
  - `devices` s neměnným `id`, `device_external_ids`, `device_firmware_history`, `device_placements`, `device_capabilities`,
  - `device_boots`, `ingest_endpoints`, `endpoint_credentials`,
  - `ingest_sources` a `reading_provenance` bez partitioningu,
  - ingest: měsíční partitions `ingest_payloads`, `ingest_receipts`, `ingest_dedup_candidates`, `ingest_rejections`, `raw_telegrams`, `decoded_observations`,
  - `ingest_fragment_sets` a `ingest_fragments` bez partitioningu,
  - `ingest_message_keys` s `PRIMARY KEY (ingest_source_id, msg_key_namespace, msg_key, item_index)` jen pro prokázaný identifikátor, `telegram_dedup_keys`, `unknown_meter_sightings`, `decode_queue` s cizím klíčem,
  - `meter_readings` s `reading_kind`, `quality`, `source_key`, indexem `meter_readings_vendor_time_guard` a triggerem proti změnám, `meter_daily_values`,
  - `notifications`, audit s hash řetězcem.
- `maintenance.sh`: zakládání partitions, retence v daném pořadí s kontrolami, mazání klíčů po 60 dnech.
- Odhad objemu podle skutečného počtu měřidel a intervalů. Objem payloadů ACRIOS se neodhaduje, dokud není vzorek z PoC.
- Schéma se nasazuje bez výsledku PoC. Tabulky ani sloupce nenesou jméno modelu ACRIOS.
- Před implementací unikátního indexu a skládání fragmentů musí být rozhodnuto a technicky ověřeno, jak bude rozsah jedinečnosti `message_ref` reprezentován přímo v databázovém modelu tak, aby jej šlo vynutit databázovým omezením. `ingest_message_keys` má klíč `(ingest_source_id, msg_key_namespace, msg_key, item_index)` a rozsah `msg_key` je podle R29 standardně transportní. U `ingest_fragment_sets` dosavadní návrh přímo použitelný údaj pro vynucení jedinečnosti `message_ref` v rámci transportu nemá. Transport nelze získat JOINem z `ingest_endpoints` uvnitř běžného unikátního indexu. Výsledek musí vyjít z ACRIOS PoC a prokázaného rozsahu identifikátoru. Když PoC prokáže rozsah jen v rámci transportu, musí být transportní namespace reprezentován přímo v databázovém modelu a v odpovídajícím unikátním omezení. `endpoint_id` se za transportní namespace automaticky nepovažuje. Konkrétní sloupec ani jiná změna schématu se před výsledkem PoC nevybírá. Neprokázaný rozsah blokuje jen skládání a příslušné unikátní omezení pro daný zdroj, nikoli návrh a vytvoření ostatních částí schématu.
- Hotovo, když:
  - `alembic upgrade head` na prázdné DB a `alembic check` projdou,
  - testy constraintů projdou (překryv členství, instalací a přiřazení, změna odečtu, zápis do auditu),
  - výměna v jedné transakci spojí dvě instalace téhož bytu a dvou různých měřidel a při chybě nezůstane částečný zápis. Trigger odmítne jiný byt, stejné měřidlo, neshodný čas, NULL v `final_value` původní instalace i NULL v `initial_value` nové instalace. Číselná nula v obou sloupcích projde. NULL `initial_value` zůstává povolený jen na první historické instalaci měřidla a výměna ho na nové instalaci nepovoluje. Neshoda `location` projde a místo se nekopíruje. Označení měřicí pozice (`display_name`, `display_order`) patří instalaci; výměna ho standardně převezme a historická instalace si ponechá původní hodnoty. Pokud původní instalace označení nemá, výměna vyžaduje explicitní doplnění obou hodnot. Stejná kontrola selže i při pozdějším `UPDATE` události nebo některé z obou instalací, který vazbu poruší. Historie ověření zůstane na původním `meter_id`,
  - změna `old_installation_id` nebo `new_installation_id` se kontroluje na obou odkazech po změně, i když se druhý odkaz nezměnil a i když se nově odkazovaná instalace v té transakci sama neupravuje. Neplatná nová dvojice se nepotvrdí. Platná oprava odkazu se potvrdí a dřívější instalace už podmínkám této události nepodléhá,
  - zobrazení metrologického záznamu drží `result` a časové pokrytí odděleně. `failed` uvnitř datového intervalu není úspěšné ověření a nezaloží právní nezpůsobilost, ukončení jiných záznamů, zákaz používání, náhradní spotřebu ani sankci. Starší prošlý záznam a novější záznam s platností v budoucnu dají souhrn `not_yet_valid`. `performed_at` je povinné datum provedení úkonu. Záznam s chybějícím `valid_from` nebo `valid_until` je `undated` a souhrn času neurčí. `undated` neznamená chybějící `performed_at`. Pořadí úkonů určuje `performed_at`: `undated` záznam s pozdějším `performed_at` souhrn nemění a jen ho doplní, záznam s dřívějším `performed_at` a pozdějším `created_at` doplnění o pozdější úkon nepřidá. Oprava `performed_at` pořadí přepočítá. Z uložených dat nevznikne upozornění na metrologický termín,
  - výměna IMSI ponechá `device_id` a uzavře starý externí identifikátor,
  - v katalogu tabulek není evidence odečtů pojmenovaná podle transportu nebo výrobce,
  - stejný `msg_key` dvou `ingest_source_id` jsou dva klíče,
  - `server_only` se shodou do 60 dní nepřipojí příjem ke staršímu telegramu a odečet nezaloží,
  - každé nové doručení fragmentu bez prokázaného `message_ref` vytvoří vlastní novou sadu `isolated` s právě jedním logickým fragmentem, právě jedním řádkem `delivery_role = first` a vlastním `payload_id`. `repeat` ani `conflict` se nepoužijí. `isolated` vzniká pouze pro takové doručení. Shoda `group_key`, `source_message_ref`, `fragment_index`, `content_hash`, času ani identity jednoho transportního přenosu nové doručení k existující sadě nepřiřadí. Odlišný hash vytvoří další `isolated`. Původní sada se na `conflict` nezmění a změněný payload nepřijme. `isolated` je konečný stav, nikdy nepřejde do `collecting`, `complete`, `conflict` ani `timed_out`, neskládá se a dekodér ji nedostane. `INGEST_FRAGMENT_TIMEOUT` se na `isolated` nevztahuje a platí jen pro skládané sady s prokázaným `message_ref`. `group_key` není identita zprávy. Jeho shoda ani rozdíl neurčují příslušnost fragmentu k sadě,
  - ukončená sada `timed_out` další fragment nepřijme a její stav ani obsah se nezmění. Nové doručení s prokázaným `message_ref` po této sadě se k ní nepřipojí, nevytvoří `isolated` ani novou `collecting` se stejným `message_ref`. Payload nového doručení zůstane. Doručení se nezařadí do skládání ani k dekodéru a eviduje se jako nepřiřazené, které vyžaduje samostatné vyhodnocení. Tato větev se v testu vyhodnotí dřív než sada `complete` nebo `conflict`. Na ty se tento test nevztahuje: fragment se k nim nepřipojí a další zacházení zůstává otevřená otázka,
  - `repeat` a `conflict` jsou možné pouze u sady `collecting` s prokázaným `message_ref`. Shodný index a shodný hash je řádek `repeat` s vlastním payloadem, rozdílný hash na stejném indexu je `conflict`,
  - souběžné zakládání `collecting` s prokázaným `message_ref` a prokázaným rozsahem nevytvoří dvě otevřené sady pro stejnou identitu a fragment nezahodí. Použije transakční zámek a unikátní omezení. Při konfliktu unikátního indexu se vyhledání opakuje a fragment se nepřipojí k nesprávné sadě,
  - dvě souběžná doručení bez prokázaného `message_ref` vytvoří dvě samostatné sady `isolated`. Není to chyba souběhu,
  - `message_ref` bez prokázaného a přímo v databázovém modelu reprezentovaného rozsahu se ke skládání nepoužije a sadu nespojí,
  - test retence na umělých datech: nejdřív kandidáti a příjmy měsíce přijetí, potom fragmenty `DELETE`, potom sada bez zbývajících fragmentů, potom payload a telegram. Sada se nesmaže, dokud na ni fragment ukazuje. Odečet a `reading_provenance` zůstanou a neobsahují cizí klíč na smazaný příjem. Retence se odloží při čekajícím dekódování. `needs_review` bez odečtu ji neblokuje. Příjem z prosince 2028 odkazující na telegram z ledna 2027 se nemaže s lednovou partition.
  - dvě položky jednoho `msg_key` se při prvním doručení obě uloží a při druhém z nich nevznikne odečet.

### 5. Ingest, čas a deduplikace

**Stav 20. 12. 2026:** knihovna ingest, E2.3 MQTT rejection writer a MQTT collector E2.4.2-B/C jsou **IMPLEMENTOVÁNO**. Izolované schema testy včetně `mqtt_rejection_tests.py` a izolované MQTT testy P1–P10 a R7 19. 12. 2026 **IZOLOVANĚ OTESTOVÁNO**. **E3** Application ACK publish je **IMPLEMENTOVÁNO · IZOLOVANĚ OTESTOVÁNO 20. 12. 2026**. Tehdejší stav k 20. 12. 2026: collector **NENASAZENO** a **PROVOZNĚ NEOVĚŘENO**. Dne 31. 12. 2026 na produkčním VPS collector zpracoval zprávy z `esp32-test`, dokončil TX1 a TX2 a publikoval Application ACK · **PROVOZNĚ OVĚŘENO**. SQL kontrola doložila 2 699 uložených telegramů z 90 různých měřidel. Aktuální stav běžícího collectoru zůstává samostatně ověřitelný stav. HTTPS ingest, heartbeat epocha a kompletní dekódování telegramů chybí. Izolovaný PASS není provozní dokončení celého sběrného řetězce. Historické odstavce níže popisují dílčí stav k datu zápisu. Aktuální etapa A k 27. 12. 2026: MQTT účet a databázová registrace přijímače jsou dvě samostatné operace ([R43](decisions.md)). Webová správa přijímačů zůstává v etapě D.

K 21. 11. 2026 ukládá `sjv_ingest.accept` podle R35 původní obálku a její položky jednou potvrzenou transakcí jako `sjv_collector`. `content_kind` je `opaque`, dokud formát není známý bez dalšího vyhodnocení. Bajty položky jsou v `ingest_payload_items.original` a bajty obálky nenahrazují. `proof_basis` zůstává prázdná (R37/O4: obecná `accept()` má NULL basis trvale; produkční ESP MQTT bázi nastaví `trusted_esp_accept`, T2). Vstupní `identifier_proven` se uloží a při načtení vrátí, klíč zprávy z něj nevznikne. Platná obálka po tomto kroku příjem nemá a čeká na vyhodnocení. `accepted` se pro neposouzené bajty nezapisuje. Prázdná obálka má nula položek a po druhé transakci jeden příjem `invalid` s `item_index = -1`. `load_envelope` z uloženého payloadu a položek složí původní `Envelope`. Samo nic nezapíše a identitu nerozhoduje.

K 27. 11. 2026 je implementované `evaluate_item`: TX2 advisory lock na TX1 identitu, short-circuit při existujícím receiptu, R20 upsert `ingest_message_keys` (včetně `delivery_count` a zachování `outcome` / `original_receipt_*`) a sloupcový `UPDATE (status)` na `ingest_receipts` pro `sjv_collector` (migrace `0004_receipt_status_update`). Od migrace `0030_ingest_raw_queue` TX2 u `raw_wmbus` s čitelnou DLL identitou ověří R7 a CRC, uloží raw telegram a při `pending` vloží `decode_queue`. `device_events` a `device_telemetry` evaluator dál nezapisuje. R20 / `proof_basis` brána je v library vrstvě implementovaná a testovaná (`_allows_r20`: R20 jen při `proof_basis = esp_queue_v1`, namespace `mqtt` a platné identitě; immutable shoda → `duplicate_delivery`, neshoda → `content_mismatch`). Hop B `manual_ack` je ve zdrojovém kódu `sjv_collector`. Izolované MQTT testy 19. 12. 2026 P1–P10 a R7 PASS. `compose.yml` collector includuje; include neznamená spuštění. `deploy.sh` collector nespouští. Collector je NENASAZENO. E3 Application ACK publish je IZOLOVANĚ OVĚŘENO 20. 12. 2026.

K 28. 11. 2026 je schváleno kontraktní [R37](decisions.md) (`esp_queue_v1`): důkaz identity položky ESP fronty, R20 `item_index` = 0 pro tuto bázi, `esp_queue_immutable_v1`, NVS boot rezervace a registrace `esp_instance`. Téhož dne je schváleno [R37-O1](decisions.md) (D1, D2, D4, D6, D7): `content_mismatch`, ACK = `keys.outcome` při S1, S3 ACK `invalid` na unikátní `msg_key`, R20 i při terminálním `invalid`, oddělení MQTT PUBACK a application ACK. Téhož dne je schváleno [R37-O4](decisions.md) (varianta B): `trusted_esp_accept`, `accept()` vždy `proof_basis` NULL, první registrace přes `sjv_esp_instance_register_free`, INVOKER BEFORE INSERT trigger + DEFINER `sjv_esp_p4_assert` (zámky §6 bez `UPDATE` grantu collectoru na `device_external_ids`), P2 jen u collectoru. K 29. 11. 2026 je schváleno [R37-O2](decisions.md) a [R37-O3](decisions.md). **Implementováno (library):** O4-B migrace `0006`, `trusted_esp_accept` (T2), `wire_esp` + `auth_resolve` (T3-B), uint typy `age_ms`/`tx_boot`/`tx_uptime_ms` migrací `0007`, pure orchestrátor T3-C.1, ACK sweep T3-C.2a/2b (`fetch_ack_candidates`, `list_ack_sweep_months`, `sweep_ack_run` + `build_application_ack`; bez MQTT publish). **Ještě ne:** provozní MQTT collector, firmware NVS/LittleFS dle O2/O3, persistence/API admin schválení rotace. Hop B `manual_ack` je ve zdrojovém kódu a izolované MQTT testy 19. 12. 2026 prošly. E3 Application ACK publish je IZOLOVANĚ OTESTOVÁNO 20. 12. 2026 a v provozu nenasazený. O3 **není** HW-otestované ani produkčně uzavřené. R37/O1/O2/O3/O4 není potvrzením produkční připravenosti.

K 27. 11. 2026 je také knihovna `sjv_ingest.recovery` a one-shot CLI `python -m sjv_ingest.recovery`: výběr `ingest_payload_items` bez odpovídajícího receiptu (hot-path aktuální a předchozí UTC měsíc, keyset pagination) a volání existujícího `evaluate_item`. **Nehotové** zůstává periodické / automatické spouštění (collector smyčka, host systemd timer) a historický backfill mimo hot-path. Idempotentní `evaluate_item` samo o sobě periodickou orchestraci nenahrazuje. Telegramová normalizace a zařazení `pending` telegramu do `decode_queue` jsou v TX2. Historický stav k 27. 11. 2026: fragmenty, MQTT/HTTPS transporty, collector a dekódovací worker tehdy zůstávaly dalšími kroky. Aktuálně je MQTT collector ve zdrojovém kódu E2.4.2-B/C. Izolované MQTT testy 19. 12. 2026 prošly. E3 ACK publish je IZOLOVANĚ OTESTOVÁNO 20. 12. 2026. Provozní nasazení chybí.

- Mosquitto jako `compose/50-mosquitto.yml` + explicitní `include` v `compose.yml` (dle [architecture.md](architecture.md)): image `2.1.2-alpine` pinned digest; veřejné MQTT TLS na Traefiku `:8883` (R40); Mosquitto jen plain 1883 na `sjv-internal`, `sjv-mqtt-admin` a `sjv-mqtt`, diagnostický publish jen `10.10.10.20:1883`; SQLite persistence plugin (ne souběžně `persistence true`), dynsec JSON z ručního `init-mosquitto-dynsec.sh` (M1.2b; mimo deploy), role `esp-device` (`%u`), collector, healthcheck, úzký dynsec-admin. Další: start brokeru. Collector (Paho `manual_ack=True`): (1) MQTT receive → (2) fáze A a COMMIT TX1 → (3) Hop B `client.ack(mid, qos)` → (4) fáze B a dokončení TX2 → (5) Application ACK publish až po terminálním COMMIT všech TX2 daného doručení. HTTPS ingest vlastního kontraktu.
- Časový model: epocha bootu z heartbeatů, zadržení dávky do heartbeatu, validace časů, `captured_at_est`.
- Normalizace rámce, neznámá měřidla, deduplikace, `suspect_replay`, ACK po COMMIT, příjem i pro `duplicate_delivery`.
- Config zařízení přes API a retained topic.
- Simulátor zařízení. Fragmenty a transporty ACRIOS se v této fázi neimplementují. Tabulky pro ně už z fáze 4 jsou.
- Hotovo, když projdou všechny testy deduplikace, času a idempotence z [data-ingestion.md](data-ingestion.md#testy), které se týkají ESP a společného kontraktu. Patří k nim paralelní transakce, pozdní doručení přes hranici měsíce, broker držící dávku během výpadku collectoru a opakované odeslání se stejným `captured_at_est`.

### 5b. R7 filtrace a R39 denní historie (závazný cíl dokumentace)

- **R7:** neznámá / nepovolená měřidla reject bez uložení (současný `meter_ingress_filter`); doplnit M-field + manufacturer v allowlistu; **nezavádět** unknown radio evidence / reprocess.
- **R39 dešifrované:** schema close/carry-forward (`meter_daily_values`) je v kódu; izolované PG IT M3 19. 12. 2026 prošly. Writer reading→enqueue, provozní scheduler a web rozlišení `observed` / `carried_forward` / `measured_at` chybí. Spotřeba = rozdíl stavů.
- **R39 raw (implementováno v TX2; historické izolované schema testy 19. 12. 2026; aktuální izolované ověření headu 0032 22. 12. 2026):** CRC gate → `raw_telegrams` + `decode_queue` pro každý `pending` telegram; denní keeper `raw_telegram_daily` drží poslední platný telegram dne včetně `original_frame`. Keeper má v SQL 36měsíční `sjv_retain_raw_telegram_daily`. Scheduler chybí. `raw_telegrams` zůstávají provozní unikáty 24 měsíců — otevřený nesoulad s R39. Heartbeat writer epochy `device_boots` zůstává otevřený. Mapování `crc_error` na Application ACK je od etapy E1 uzavřené: interní receipt i R20 `keys.outcome` zůstávají `crc_error`, Application ACK posílá existující wire literál `invalid`, nový ACK literál nevzniká a MQTT kontrakt ani firmware se nemění.
- Bez nových MQTT topics; nové tabulky jen pokud analysis v [database-design.md](database-design.md) prokáže nutnost (keeper a MDV už existují).

### 6. Dekódování (PoC na skutečných datech)

Historická fáze. Aktuálně decode worker jako runtime **NEIMPLEMENTOVÁNO**. Cesta končí `decode_queue`. Dne 31. 12. 2026 byl vlastní image wmbusmeters sestaven na aktuálním produkčním VPS. Samostatný test zatím neprošel. Dekódovací provoz zůstává **NENASAZENO**. Samotná image není funkční integrační pipeline.

- Worker s `decode_queue`, volání wmbusmeters, obálkové šifrování klíčů AES.
- Kontroly věrohodnosti (monotónnost, maximální průtok).
- Ověření na vzorcích Apator a měřidel tepla. Pravidla normalizace pro extended link layer a opakovače podle skutečných rámců.
- Hotovo, když vzorky dávají očekávané hodnoty a odečty vznikají přesně jednou na telegram.

### 7. Backend: autentizace, administrace a přístup

Historická fáze. Patří do etapy D. Web a backend API se teď **NEIMPLEMENTUJÍ**.

- Přihlášení, sezení, CSRF, argon2id, TOTP pro admin, limity pokusů, `create-admin.sh`, anonymizace účtu.
- CRUD kmenových dat, členství, instalace a výměny měřidel, zařízení (založení, odvolání, rotace přes dynsec), klíče AES, config zařízení.
- Výměny měřidel zapisuje a opravuje jen `admin`. Metrologickou historii zapisuje a opravuje jen `admin`. `member` k těmto operacím přístup nemá. `technician` zůstává nepřiřaditelná. Nová role nevzniká.
- Založení výměny jen přes `POST /admin/meter-replacements` v jedné transakci. Oprava existující události jen přes `PATCH /admin/meter-replacements/{id}`: auditovaný `UPDATE` `meter_replacement_events`. Povinný důvod opravy je důvod auditního záznamu, ne nový sloupec. Audit nese `before`, `after` a důvod. `UPDATE` a `INSERT` auditu jsou jedna transakce. Integrita výměny se ověří znovu. `created_by` a `created_at` se nemění. `DELETE` není. Měnit lze jen `performed_at`, `performed_by`, `reason`, `old_installation_id`, `new_installation_id` a `note`. Metrologická historie přes `/admin/meters/{id}/verifications`, bez mazání. Navazuje na R31 ve fázi 4.
- Preferovaný zdroj: přiřazení, přechod s kontrolami, zablokování, potvrzení administrátorem, audit, přepočet `meter_daily_values`.
- Historie bytu pro administrátora (instalace, servisní výměny, členství, přiřazení zdrojů). Metrologická historie zůstává na měřidle.
- Opravy s auditem, exporty CSV a PDF.
- Hotovo, když:
  - projdou testy oprávnění pro každý endpoint, včetně toho, že výměnu a metrologickou historii zapíše a opraví jen `admin`, `member` k nim přístup nemá a `technician` zůstává nepřiřaditelná,
  - projdou testy `PATCH /admin/meter-replacements/{id}`: úspěšná auditovaná oprava, audit obsahuje původní a nové hodnoty a důvod, selhání vrátí celou transakci, neplatná dvojice instalací je odmítnuta, platná dvojice je přijata, `created_by` a `created_at` se nemění a `DELETE` je odmítnut,
  - projdou testy výměny a ověření: audit ve stejné transakci s hodnotou před změnou, po změně a důvodem, odmítnuté mazání, neměnný `meter_id` ověření, odmítnuté NULL u `initial_value` a `final_value` při výměně, při zachované nule; NULL `initial_value` jen na první historické instalaci, odmítnutá pozdější oprava instalace, která rozbije uloženou výměnu, odmítnutá změna `old_installation_id` nebo `new_installation_id` na neplatnou dvojici, přijatá oprava na platnou dvojici, pořadí metrologických úkonů podle `performed_at` bez vlivu `created_at`, a odmítnutá fotografie, protokol, odkaz i metadata dokumentu,
  - projdou testy pravidla členství, včetně dvou oddělených období a změny vlastníka,
  - projdou testy přechodu zdroje: úspěšný, zablokovaný, do minulosti a souběh dvou streamů bez zdvojení spotřeby,
  - API testy pokryjí všechny endpointy z [architecture.md](architecture.md).

### 8. Frontend

Historická fáze. UI se implementuje až v etapě D po etapě C.

- Člen: byty, aktuální kumulativní stav měřidla podle schváleného R15 (celkový stav počítadla, ne osobní spotřeba), historie a spotřeba jen za členství, grafy po měsících a letech (ECharts), exporty.
- Administrátor: správa, přehled zařízení, telegramů, neznámých měřidel a anomálií, přechody zdroje, opravy, audit, historie bytu, výměny a u metrologických záznamů oddělené zobrazení výsledku úkonu a časového pokrytí. Pokud chybí valid_from nebo valid_until, záznam se označí jako undated.
- Hotovo, když projdou e2e testy hlavních scénářů (Playwright) a ověření, že UI nikdy nedostane data mimo členství.

### 9. Monitoring a notifikace

Schválený balík [R41](decisions.md) (M1–M18, N1–N5). R7, R31, R36, R37-O2, R39 a MQTT topics/envelope beze změny. Implementace v podetapách:

| Etapa | Obsah | Závislosti |
| --- | --- | --- |
| **E0** | Schválení R41 (hotovo dokumentací) | — |
| **E1** | Enum `telemetry` + migrace `device_telemetry` (plná identita M4) | E0; nezávislé na R39 M4 |
| **E2** | Collector: heartbeat → `devices`/`device_boots`; zápis `device_events` (katalog N4). Aktuální collector `device_boots` nezapisuje | E1 |
| **E3** | `meter_coverage_expectations` + admin (N1) | E0; meters/devices/buildings |
| **E4** | `meter_diagnostic_*` + kotvy M17 + stavy M18 (R7/R39; bez neomezeného raw) | E0; dekód známých; E3 pro `meter_silent` |
| **E5** | `alert_rules` / `alert_instances` (M9–M11, N2); **bez** auto-alertu na ESP frontu | E2; pro silence i E3(+E4) |
| **E6** | `notifications` + SMTP + povinné `alert_instance_id` + recovery flag | E5 |
| **E7** | Admin API/UI (jen admin; anomaly→alert) | E5–E6 |
| **E8** | Retence/maintenance + záloha nových objektů | DDL E1–E6 |
| **E9** | R39 M4 (36 m denní raw) — **vlastní větev**; E1–E3 na ni nečekají; dlouhodobý M17 UX ano. Historický R41 plán; keeper má v SQL 36m funkci, scheduler chybí, unikáty `raw_telegrams` dál 24m | R39 plán |

- Offline detekce přijímače, taxonomie `meter_silent` / `receiver_offline` / `uplink_degraded` / `decode_failed` / baterie (M9), věrohodnost odečtů, přehled záloh v administraci.
- Automatické alerty na růst ESP fronty se **nezavádějí** (M11). Heartbeat smí frontu reportovat. Návrhové eventy jako `boot_regression` / `clock_skew` jen po zařazení do katalogu N4 a alert rules.
- Metrologické termíny notifikace nezakládají (R31/M15). `valid_until` se nepočítá v technických alertech.
- Worker odesílá frontu `notifications`, až bude SMTP. Do té doby přehled v administraci a nenulový kód `backup-status.sh`.

### 10. Produkční TLS pro MQTT

- ~~`cert-sync.sh` / MQTT PEM do Mosquitta~~ — **nahrazeno R40:** Traefik TCP MQTT router + LE; Mosquitto bez veřejného certifikátu.
- Hotovo, když test obnovy certifikátu (vynucená změna) projde, včetně ověření servírovaného certifikátu a odolnosti klientů proti restartu brokeru.

### 11. ACRIOS PoC

Samostatná fáze před adaptérem. Ověřuje jeden konkrétní kus, ne „ACRIOS obecně“. Jiný model stejného výrobce není tímto PoC pokrytý. Databáze se podle výsledku nepřestavuje. Když vzorek nejde uložit do stávajícího modelu bez tabulky výrobce, upraví se společný kontrakt, ne schéma ACRIOS.

Před fází 12 musí být zapsané:

- konkrétní zařízení a revize hardwaru,
- firmware,
- které z transportů MQTT, UDP/DTLS, HTTPS a Platform API tento kus skutečně má,
- topics nebo tvar API, až jsou pozorované,
- ukázky surového payloadu a ukázky dekódovaného payloadu, pokud je zařízení posílá,
- jestli a jak fragmentuje (identifikátor celé zprávy, pořadí, počet, opakování, timeout, jestli se identifikátor po uzavření použije znovu a v jakém rozsahu je jedinečný),
- rozsah jedinečnosti `message_ref` a jeho reprezentace v databázovém modelu: jestli se opakuje mezi endpointy a transporty, po restartech a v čase, po jaké době a jestli patří zařízení, spojení nebo bootu, a jak bude prokázaný rozsah reprezentován přímo v modelu, aby ho šlo vynutit omezením. Když je rozsah jen v rámci transportu, musí být transportní namespace v modelu a v odpovídajícím unikátním omezení. `endpoint_id` se za transportní namespace automaticky nepovažuje. Transport nelze získat JOINem z `ingest_endpoints` uvnitř běžného unikátního indexu. Konkrétní sloupec ani změna schématu se před výsledkem PoC nevybírá. Výsledek se promítne do technického návrhu před implementací adaptéru. Dokud rozsah není prokázán a přímo v databázovém modelu reprezentován, `message_ref` identita zprávy není, fragmenty tohoto zdroje se neskládají a unikátní omezení pro tento rozsah se nezavádí. Ostatní části schématu to neblokuje,
- jak vypadá opakované doručení a jestli zpráva nese vlastní identifikátor, který se během 60 dní neopakuje,
- jaká je přesnost času dekódované hodnoty,
- jaká autentizace je dostupná (heslo, certifikát, PSK, token platformy). Metoda se v PoC vybírá podle zařízení, ne dopředu,
- jestli jde přijímat data přímým spojením bez ACRIOS Platform.

Zároveň se zapíše, co z toho plyne pro mapování, aniž by se měnily tabulky: stabilita identifikátoru přes výměnu SIM, jaký čas payload nese, jestli dekódovaná data mají ACC nebo čas měřidla, jestli jeden údaj umí i zápis konfigurace.

Hotovo, když je záznam ověření uložený u projektu, je rozhodnuté, které transporty adaptér tohoto kusu bude implementovat, a prokázaný rozsah `message_ref` je zapsaný tak, aby ho šlo před adaptérem promítnout do technického návrhu databázového omezení. Neznámá hodnota zůstane neznámá. Úspěch PoC není podmínka návrhu ani vytvoření ostatních částí schématu ve fázi 4 ani fáze 5. Blokuje implementaci skládání a příslušného unikátního omezení pro tento zdroj a fázi 12.

### 12. Adaptér koncentrátoru

Až po PoC daného zařízení. První očekávaný partner je ACRIOS, postup je stejný pro dalšího výrobce: vlastní PoC, pak adaptér, stream `vendor:<kód>` jen pro data bez rámce, testy na zaznamenaných zprávách, korelace s rádiovým streamem bez sloučení odečtů.

Adaptér zapisuje interní kontrakt. Parser jednoho modelu ACRIOS, MQTT konfigurace toho modelu a nové Compose služby vznikají v této fázi, ne dřív. Když PoC přímý UDP nepotvrdí, UDP listener se nezakládá.

Hotovo, když vzorky z PoC projdou pěti případy deduplikace, neúplná zpráva se nedekóduje a odečty jsou v `meter_readings` bez tabulky výrobce.

### 13. Hardening a ostrý provoz

- Bezpečnostní review, kontrola logů na osobní údaje, revize CrowdSec na ingestu.
- `docs/operations.md` a `docs/checks.md`.
- Obnovovací sada uložená podle [backup-strategy.md](backup-strategy.md).
- **Měřený DR test podle runbooku úplné obnovy na novém VPS, bez přístupu k původnímu VPS, s výsledkem RTO ≤ 4 h.**
- Teprve potom schválené změny E2 až E4 a přepnutí na `TRAEFIK_TLS_MODE=letsencrypt` a `PROXY_PROTOCOL_MODE=haproxy`.
- **R42 a etapy A–D (budoucí požadovaný stav, neprovedeno):** ostrý produkční sběr patří na produkční VPS až po dokončení etapy A, čisté instalaci etapy B a samostatném schválení etapy C. Testovací data zůstanou na testovacím prostředí. Produkční databáze vznikne z projektových migrací, bez obnovy testovací databáze. Produkční sběr se zahájí až po potvrzení připravenosti. Historický zápis R42 §3 o přenosu testovací databázové historie je nahrazený. DR obnova na novém VPS tento přechod nenahrazuje.

## Firmware

Jen návrh v [firmware-design.md](firmware-design.md). Implementace vyžaduje samostatné schválení a znalost hardwaru. Fáze 5 a 6 se do té doby testují simulátorem a zaznamenanými telegramy.

## Zahájení ostrého sběru 1. 1. 2027

Cíl k 1. 1. 2027 je zahájení ostrého příjmu a uchovávání skutečných dat z měřidel. Dokončení informačního systému a veřejného portálu má vlastní definici níže. Žádný řádek harmonogramu není splněný tím, že je zapsaný. Historické R42 a etapy A–D popisovaly ověření sběrné části na testovacím VPS, čistou instalaci a samostatné produkční schválení před ostrým sběrem. Aktuální práce probíhá na produkčním VPS. Produkční připravenost sběrného řetězce a verze produkční databáze zůstávají **NEOVĚŘENO**. Termín 1. 1. 2027 a znění R33 zůstávají beze změny.

Před zahájením sběru musí být funkční PostgreSQL 19, collector a příjem dat, trvalé uložení původních payloadů, evidence každého příjmu a chyb, zachování nerozpoznaných a nerozluštitelných telegramů, lokální a vzdálené zálohování, ověřená obnova a monitoring příjmu a záloh.

Zahájení sběru nevyžaduje kompletní dekódování všech měřidel tepla, dokončený webový portál, všechny administrační funkce ani SMTP notifikace. Schválená pravidla ukládání payloadů a R1–R32 zůstávají platná. Fáze 3 dál brání nahrání skutečných dat, dokud vzdálená záloha a obnova neprojdou.

| Termín | Cíl |
| --- | --- |
| do 26. 11. 2026 | databázový základ PostgreSQL 19 |
| do 6. 12. 2026 | funkční příjem a ukládání dat |
| do 14. 12. 2026 | ověření skutečných telegramů |
| do 21. 12. 2026 | funkční zálohování a test obnovy |
| do 28. 12. 2026 | integrační testy |
| 29.–31. 12. 2026 | příprava ostrého provozu |
| 1. 1. 2027 | zahájení ostrého sběru |

## Definice dokončení projektu

Aktuální dokončení se řídí etapami A–D. Historická definice níže odkazuje na fáze 1–10 a 13 a není aktuální plán. Termín 1. 1. 2027 je zahájení ostrého sběru; jeho vztah k etapám A a B zůstává otevřený.

- Všechny fáze 1–10 a 13 jsou hotové. Fáze 11 je podmínka fáze 12 pro dané zařízení. Fáze 12 se opakuje pro každého dalšího výrobce a na schéma nesahá.
- Poslední `restore-test.sh` je úspěšný a ne starší než 31 dní.
- DR test splnil RTO ≤ 4 h. Naměřené RPO ≤ 15 min se vztahuje k běžnému provozu. Při obsazeném `restic-job.lock` nebo `repo.lock` se `wal` přeskočí a další pokus je až po `SJV_BACKUP_WAL_RETRY_SECONDS` (výchozí 60 s). Dlouhá denní úloha Resticu může 15minutový interval RPO překročit. Souběžný Restic se nespouští.
- Provozní dokumentace popisuje všechny postupy, které skripty provádějí.
