# Další kroky

Priorita vychází z aktuálního stavu v [project-state.md](project-state.md), ne z původního fázového plánu 1:1. Aktuální pořadí etapy A je v oddílu **Nejbližší úkoly**.
Aktuální práce probíhá na produkčním VPS. Hostname `sjv-monitoring` sám o sobě prostředí neurčuje. Historické rozhodnutí [R42](decisions.md) popisovalo tehdejší testovací prostředí. Veřejný MQTT hostname `sjv-mqtt.serveftp.org` popisuje aktuální runtime jméno.
Shrnutí: [project-state.md](project-state.md) · milníky: [session-log.md](session-log.md) · datový kontrakt: [data-contract.md](data-contract.md).

**Historické etapy A–D (potvrzeno 20. 12. 2026):** plán tehdy popisoval dokončení datové části na testovacím VPS, čistou instalaci, samostatný provozní VPS a web až potom. Tento historický plán zůstává v decisions.md. Aktuální práce probíhá na produkčním VPS. Izolované testy se nezaměňují za provozní ověření celého sběrového řetězce. Úspěšný test na VPS není povolením produkčního spuštění.

**Testovací data (rozhodnutí 20. 12. 2026):** historická testovací data se do produkce nepřenášejí. Testovací databáze se do produkce nepřenáší. Detail: [decisions.md](decisions.md#doplnění-20-12-2026-testovací-data-se-do-produkce-nepřenášejí). Termín R33 1. 1. 2027 se tím nemění. Dne 31. 12. 2026 byl produkční příjem a uložení telegramů **PROVOZNĚ OVĚŘENO**. Alembic head produkční databáze je **NEOVĚŘENO**.

**Historické interní etapy z 15. 12. 2026:** A audit (hotovo) → **B** zálohy + R31 DB model (N1 diagnostika hotová 15. 12. 2026; lokální příprava, full backup a denní snapshoty doložené 20. 12. 2026; N2 restore test HOTOVO · PROVOZNĚ OVĚŘENO NA TESTOVACÍM VPS 20. 12. 2026; `restic check` a `pgbackrest verify` PROVOZNĚ OVĚŘENO 20. 12. 2026; obnova celého Restic snapshotu otevřená) → **C** PG start runbook → **D** import výrobních čísel/AES → **E** Mosquitto (K2–K4 hotové: interní broker + veřejný TLS/Dynsec healthcheck; ESP/E2E telegramy otevřené) → **F** collector (zdroj IMPLEMENTOVÁNO · IZOLOVANĚ OVĚŘENO; E3 ACK publish IZOLOVANĚ OVĚŘENO 20. 12. 2026 · tehdejší NENASAZENO · PROVOZNĚ NEOVĚŘENO) → **G** E2E T3S3 → **H** dekód vodoměrů → **I** writer/M4/API. Tyto názvy **nejsou** dlouhodobé etapy A–D. Aktuální evidence 31. 12. 2026 je v oddílu **Nejbližší úkoly**.
Bez schválení: produkční migrace, commit/push, import CLI, mazání testovací instalace, produkční nasazení.

Pracovní postup: ChatGPT analyzuje, navrhuje změny a kontroluje výsledky. Cursor na notebooku upravuje zdrojové soubory a dokumentaci a testy nespouští. Notebook kontroluje diff a Git stav. Testy a integrační ověření se spouštějí na VPS. Commit a push až po kontrole a výslovném schválení.

Před změnou HW/firmware/transportu/backendu/DB/UI načti [data-contract.md](data-contract.md) (R39).

## Pořadí práce na zálohách (N1 → N2 → Restic → obnova)

1. **N1** — diagnostika příčiny (chybějící příprava, nečitelné zdroje, práva mountů). **Diagnostika HOTOVO 15. 12. 2026** podle [troubleshooting.md](troubleshooting.md#restic-daily-zero-files).
2. **Lokální příprava** — `sudo ./scripts/backup.sh run` vytváří jen lokální přípravu a Restic snapshot nespouští. `backup.sh status` s `restic: not_run` není selhání vzdálené zálohy. **Doloženo 27. 12. 2026:** příprava `20261227T203228Z-1087011-15826`. Historicky 20. 12. 2026: příprava `20261220T065832Z-3913888-20855`. Marker sám obnovitelnost nedokazuje.
3. **Denní Restic** — samostatná odpovědnost `sjv-backup`. Ruční spuštění: `docker exec sjv-backup /usr/local/bin/sjv-backup run daily`. **Doloženo 27. 12. 2026:** snapshot `44f173ce63914881a13e495b45893d6a0d55d4331e989f78baf6d31165471f16`, tag `sjv-daily-prep-20261227T203228Z-1087011-15826`. Jde o úspěšnou přípravu a vytvoření snapshotu, ne o uzavření DR/restore testů. Historicky 20. 12. 2026: starší částečný snapshot `6ed56e7ca14702e44cac0d1483ef29e4a27ef5c39e7d186824264882dc5ba951` a novější snapshot `b482eacc955644452a2b35200bc22b5257eec36e0432ad6a687400d95c90f015` se starší přípravou `20261220-120257F`. `backup-last-restic.json` scheduler neaktualizuje. Přítomnost souborů ve snapshotu není obnova celého Restic snapshotu.
4. pgBackRest **full backup**. **Doloženo 20. 12. 2026:** label `20261220-075833F`. Stanza a WAL archivace full backup nenahrazují. Full backup obnovu nenahrazuje. N2 obnovil pozdější lokální zálohu `20261220-120257F`.
5. Kontrola integrity repository. **PROVOZNĚ OVĚŘENO 20. 12. 2026:** `restic check` PASS, 1116/1116 snapshotů, bez chyb; `pgbackrest --stanza=sjv --repo=1 verify` PASS. Kontrola konkrétního WAL rozsahu v Restic snapshotu zůstává samostatná a tyto kontroly repository ji nenahrazují. Kontroly repository nejsou obnova.
6. Ověření **obnovitelnosti** databáze. **N2 20. 12. 2026:** fyzická obnova zálohy `20261220-120257F`, `pg_amcheck` a logická obnova dumpu jsou **HOTOVO · PROVOZNĚ OVĚŘENO NA TESTOVACÍM VPS**, run_id `20261220T132156Z-368518`. N2 neověřuje automaticky obnovu celého Restic snapshotu. Skutečná obnova celého Restic snapshotu do izolovaného prostředí, obnova ze vzdálené Restic kopie na domácím PC, PITR na zvolený čas a produkční `restore.sh` zůstávají otevřené.
7. Postup obnovy po výpadku, provozní restore runbook a potřebné projektové skripty. **Nedokončeno.**

Zálohování je součást etapy A a musí být dokončené před produkčním přechodem. Samostatně se eviduje: lokální příprava, Restic a skutečný obsah, pgBackRest full backup a archivace WAL, retenční politika, kontrola integrity, ověřená obnova a postup obnovy po výpadku.

**N2 je HOTOVO · PROVOZNĚ OVĚŘENO NA TESTOVACÍM VPS.** Lokální příprava, denní snapshot i `last-restorable` toto ověření samy nenahrazují. N2 není dokončení celé zálohovací strategie a není obnova celého Restic snapshotu.

Marker `current`, snapshot ID ani `last-restorable` **neznamenají** ověřenou obnovitelnost. Skutečná data se ukládají až po ověřené záloze.

## E2.2.8 — Migrace 0033

- **Stav:** evidence ověření je v [project-state.md](project-state.md). Zbývající práce registrace je bod 1 v **Nejbližší úkoly**.
- **Hotovo v kódu:** `0033_meter_registry_api`, knihovna `sjv_registry`.

## E2.2.9 — Migrace 0034

- **Stav:** historicky migrace 0034 a základní ověření role **HOTOVO** · **PROVOZNĚ OVĚŘENO NA TESTOVACÍM VPS** 28. 12. 2026. Historická živá testovací DB `sjv` tehdy byla na `0034_provision_role`. Výsledná revize byla ověřena dotazem na `alembic_version`. Role `sjv_provision` tehdy existovala. Ověřené atributy: `rolsuper=false`, `rolcreatedb=false`, `rolcreaterole=false`, `rolinherit=false`, `rolcanlogin=true`, `rolbypassrls=false`. Role nemá žádné členství v jiných rolích. Přímá oprávnění: `devices` INSERT a SELECT; `ingest_sources` INSERT a SELECT; `ingest_endpoints` SELECT. Heslo bylo nastaveno a přihlášení bylo samostatně úspěšně ověřeno. Heslo ani hash se nezapisují. Ověření se týkalo tehdejšího testovacího prostředí. Alembic head produkční databáze je **NEOVĚŘENO**.
- **Hotovo v kódu:** `0034_provision_role`, role `sjv_provision`. Compose předává `POSTGRES_SJV_PROVISION_PASSWORD` z `PG_PROVISION_PASSWORD`. `.env.example` obsahuje `PG_PROVISION_PASSWORD`. Init kontrola proměnnou ověřuje.
- **Historicky později 28. 12. 2026:** společný endpoint `esp-mqtt` a databázová registrace `esp32-test` byly na tehdejší testovací DB doložené. Testovací identifikátory se do produkční evidence nepřenášejí. Dne 31. 12. 2026 collector na produkčním VPS zpracoval zprávy z `esp32-test`. Aktuální stav těchto objektů jako samostatně ověřený stav zůstává otevřený. Vytvoření endpointu je samostatná administrativní operace, protože `sjv_provision` má na `ingest_endpoints` pouze SELECT. Migrace 0034 endpoint nezakládá. `PG_PROVISION_PASSWORD` v runtime `.env` heslo již inicializované role nemění. Schválený provozní postup vytvoření endpointu zůstává otevřený.

## E2.2.7 — Migrace 0032

- **Stav:** **historicky IMPLEMENTOVÁNO · IZOLOVANĚ OVĚŘENO 22. 12. 2026**. Před migrací 0033 byla živá DB na této revizi.
- **Hotovo v kódu:** `0032_building_entrances`, vchody, mapování bytů, testy `building_entrances_migration_tests.py`.
- **Doloženo:** `PASS alembic head 0032_building_entrances`; `sjv_repeat`; izolovaný ingest migration test na dvou prázdných databázích; `TARGET_MODEL_TESTS_OK`.
- **Není:** aplikační mapování, nasazení. Historicky 22. 12. 2026 nebyla provozní migrace živé DB doložená.

## E2.2.6 — Migrace 0031

- **Stav:** **historicky HOTOVO · IZOLOVANĚ OVĚŘENO** na tehdejším headu.
- **Hotovo v kódu:** `0031_ingest_rejections_mqtt_delivery`, SQLAlchemy index, testy, dokumentace.

## E2.3 — MQTT rejection writer

- **Stav:** **IMPLEMENTOVÁNO · IZOLOVANĚ OVĚŘENO 19. 12. 2026** v úspěšném `isolated-schema-test.sh` na `sjv` a `sjv_repeat`. Historický isolated běh skončil chybou identity sequence; oprava E2.3.9 je ve zdrojovém kódu. Izolovaný test writeru sám collector nenasazuje. Dne 31. 12. 2026 collector na produkčním VPS zpracoval produkční telegramy. Aktuální stav běžícího collectoru zůstává samostatně ověřitelný stav.
- **Hotovo v kódu:** hash, idempotentní zápis i bez identity, klasifikace pre-TX1, limity s `NULL` = bez limitu, dokumentace. Isolated testy writeru běží jako `sjv_collector` a samy odmítnou jinou než izolovanou DB. Identity test čte `last_value` a `is_called` přímo ze sekvence.
- **Otevřené:** schéma nemá CHECK pro nulu a záporné `max_payload_bytes` / `max_batch_items`. Knihovna je nebere jako bez limitu a TX1 nespustí. Izolovaný test writeru sám collector nenasazuje. Dne 31. 12. 2026 collector na produkčním VPS zpracoval produkční telegramy. Aktuální stav běžícího collectoru zůstává samostatně ověřitelný stav.

## E2.4.2-B — MQTT collector

- **Stav:** **IMPLEMENTOVÁNO · IZOLOVANĚ OVĚŘENO 19. 12. 2026**. Historický stav k 19. 12. 2026: **NENASAZENO · PROVOZNĚ NEOVĚŘENO**. Dne 31. 12. 2026 collector na produkčním VPS zpracoval produkční telegramy · **PROVOZNĚ OVĚŘENO**. Aktuální stav běžícího collectoru zůstává samostatně ověřitelný stav. Izolované MQTT testy P1–P10 a R7.
- **Hotovo v kódu:** `paho-mqtt==2.2.0`, callback bez DB, bounded workers, PUBACK až po TX1 nebo durable rejection, R7 all-reject bez PUBACK, recovery před subscribe. Application ACK publish je samostatná etapa E3.
- **Compose definice:** `compose.yml` includuje `compose/60-collector.yml`. `DEPLOY_ITEMS` synchronizuje Dockerfile a build context. `deploy.sh` collector nespouští. Historický stav k 19. 12. 2026: collector **NENASAZENO · PROVOZNĚ NEOVĚŘENO**. Historicky 28. 12. 2026 byl collector na testovacím VPS nasazený. Dne 31. 12. 2026 collector na produkčním VPS zpracoval produkční telegramy. Aktuální stav běžícího collectoru zůstává samostatně ověřitelný stav.

## E2.4.2-C — Oprava MQTT collector

- **Stav:** **IMPLEMENTOVÁNO · IZOLOVANĚ OVĚŘENO 19. 12. 2026**. Historický stav k 19. 12. 2026: **NENASAZENO · PROVOZNĚ NEOVĚŘENO**. Dne 31. 12. 2026 collector na produkčním VPS zpracoval produkční telegramy · **PROVOZNĚ OVĚŘENO**. Aktuální stav běžícího collectoru zůstává samostatně ověřitelný stav. První běh `isolated-mqtt-collector-test.sh` na VPS skončil během Alembic migrace 0007; to zůstává historií. Opakovaný běh harness úspěšně dokončil.
- **Hotovo v kódu:** rejection durability jen v aktuálním a předchozím UTC měsíci; SQL chyba ověření = FAIL_CLOSED bez PUBACK; worker handshake před MQTT; MQTT ready až po SUBACK QoS 1; dohled workerů; SIGTERM bez PUBACK nedokončeného jobu. Cleanup izolovaného MQTT testu při selhání vypíše diagnostiku před úklidem. Migrace 0007 nahrazuje `CREATE FUNCTION pg_temp.sjv_ensure_check()` za `CREATE OR REPLACE FUNCTION`.
- **Další:** E3 izolovaně uzavřené 20. 12. 2026. Dne 31. 12. 2026 collector na produkčním VPS zpracoval produkční telegramy · **PROVOZNĚ OVĚŘENO**. Aktuální stav běžícího collectoru zůstává samostatně ověřitelný stav. Izolované testy collectoru nenahrazují kompletní dekódování telegramů.

## E3 — Application ACK publish

- **Stav:** historicky **IMPLEMENTOVÁNO · IZOLOVANĚ OVĚŘENO 20. 12. 2026**. Ověření tehdy proběhlo na VPS v izolovaném testovacím harnessu. Dne 31. 12. 2026 na produkčním VPS collector po TX2 publikoval Application ACK · **PROVOZNĚ OVĚŘENO**. Aktuální stav běžícího collectoru zůstává samostatně ověřitelný stav.
- **Hotovo v kódu:** po úspěšné TX2 collector publikuje existující sestavený ACK na `sjv/v1/dev/{device}/ack`, QoS 1, retain false. None ACK, výjimka TX2, neúplná TX2, pre-TX1 rejection a R7 all-reject Application ACK nepublikují. `crc_error` zůstává interní; ACK používá `invalid`. Opakované doručení ACKuje původní `keys.outcome`. Radio dedup stejného rámce s novým `msg_key` ACKuje `duplicate`. Selhání publish TX2 neruší. FAIL_CLOSED může zadržet Hop B PUBACK a Application ACK se pokusí publikovat jen pokud MQTT umožňuje. Recovery ACK není součástí E3.
- **Oprava fixture:** první izolovaný běh selhal na kolizi rádiového rámce. MQTT `msg_key` se lišil, `frame_hash` byl stejný. Oprava pouze v `app/backend/tests/mqtt_collector_tests.py`. Produkční deduplikace se neměnila.
- **Ověření 20. 12. 2026:** VPS `isolated-mqtt-collector-test.sh` včetně E3 scénářů a `mqtt_collector_tests` PASS. Izolovaný PASS není provozní E2E.

## Nejbližší úkoly

Jediné aktuální pořadí etapy A:

1. **Registrace měřidel** — registr měřidel je implementovaný v databázovém modelu a v knihovně `sjv_registry`. Ve zdrojovém checkoutu je jednorázový importní nástroj `sjv_meter_import`; provozní registrace a administrátorské UI zůstávají neověřené. Označení a pořadí měřicí pozice patří instalaci; importní manifest proto vyžaduje `display_name` a `display_order`. `location` zůstává fyzické umístění. Import 97 měřidel zatím blokuje 35 kolizí `display_order` v rámci bytů. Jde o nevyřešenou závislost mezi samostatným pořadím topení a vody a schváleným unikátním indexem `(apartment_id, display_order)` pro otevřené instalace. Index se kvůli tomu nemění a pořadí se automaticky nepřepisuje. `initial_value` smí být NULL jen na první historické instalaci měřidla; další instalace a výměna vyžadují číselnou hodnotu. První historická instalace Sontex 868: `2018-01-01`, `initial_value = NULL`. První historická instalace Apator: `2023-01-01`, `initial_value = 0`. HCA tabulky a migrace 0036 jsou ve zdrojovém kódu a izolovaně ověřené 30. 12. 2026. Izolované ověření není produkční nasazení ani důkaz, že tyto objekty existují na živé DB. Migrace 0036 poskytuje HCA úložiště, sama však nezavádí runtime writer pro ukládání dekódovaných Sontex telegramů. Runtime Sontex decoder/writer a ukládání skutečných HCA telegramů stále nejsou implementované. Snapshot odděluje `current_consumption_hca`, `consumption_at_set_date_hca` a registry 48–65. Profil 48–65 není měsíční spotřeba, nesmí plnit installation `initial_value` a nesmí se zapisovat jako kumulativní nebo intervalové odečty. Nulové historické hodnoty zůstávají platné údaje.
2. **Migrace a databáze** — zdrojový kód má Alembic head `0043_decode_d5_allowlist`. Migrace 0042 a 0043 jsou ve zdrojovém kódu · **IMPLEMENTOVÁNO · NEOVĚŘENO**. Dne 30. 12. 2026 úspěšně proběhl izolovaný integrační testovací běh až do 0039 · **IMPLEMENTOVÁNO · IZOLOVANĚ OVĚŘENO**. Izolované ověření není nasazení na živou databázi a nedokládá head 0043. Alembic head produkční databáze je **NEOVĚŘENO**. SQL kontrola 31. 12. 2026 doložila 2 699 uložených telegramů z 90 různých měřidel a head tím nedoložila. Historický poslední doložený stav živé testovací DB je `0034_provision_role` k 28. 12. 2026; tento údaj se na produkční databázi nepřenáší. Historicky 28. 12. 2026 byly na testovacím VPS doložené migrace 0034, role `sjv_provision`, endpoint `esp-mqtt` a databázová registrace `esp32-test`. Testovací databázové počty a identifikátory se do produkční evidence nepřenášejí. Dne 31. 12. 2026 collector na produkčním VPS zpracoval zprávy z `esp32-test` a SQL kontrola doložila 2 699 uložených telegramů z 90 různých měřidel. Alembic head produkční databáze zůstává **NEOVĚŘENO**. MQTT účet spravuje `scripts/mqtt-users.sh`. Společný endpoint musí vzniknout oprávněnou administrativní cestou. Zařízení a `ingest_sources` registruje `sjv_provision`. Collector zařízení ani endpoint nevytváří.
3. **Decode worker a důvěryhodný čas `device_boots`** — souběžně. Decode worker: **NEIMPLEMENTOVÁNO** jako runtime. Dekódovací provoz zůstává **NENASAZENO**. Dne 31. 12. 2026 byl vlastní image `infrastructure-sjv/wmbusmeters:3.1.1-sontex868` sestaven na aktuálním produkčním VPS po opravě závislosti Zlib a chyby SIGPIPE 141. Sestavení včetně upstream testů prošlo. Samostatný `test-wmbusmeters.sh` zatím neprošel: smoke test, kontrola verze a driver `sontex868` prošly, veřejný telegram selhal na `set_date` s `BAD_RULE_SET_DAY(...)` místo očekávaného `01.07.`. Hexadecimální mapa `SET_DAY` je NEOVĚŘENO. Skutečné SJV telegramy tento test kompletně neověřil. Samotná image není funkční integrační pipeline. Před dalším během testu musí být v Debian prostředí skriptů SJV hostitelský `jq`: `sudo apt-get update` a `sudo apt-get install -y jq`. Instalace nepatří automaticky na fyzický NixOS hostitel. `jq` není závislost runtime image wmbusmeters. Skript `jq` sám neinstaluje.
4. **Denní historie**. Historické denní počítání spotřeby vody se zakládá až pro rok 2027. Zpětná denní historie za roky 2023–2026 se nevytváří. `initial_value = 0` u první historické instalace Apator zůstává údajem instalace a není příkazem k vytvoření zpětné denní historie.
5. **Údržba a retence**.
6. **Aktuální stav collectoru a dekódování**. Historicky 28. 12. 2026 byl collector na testovacím VPS nasazený. Dne 31. 12. 2026 na produkčním VPS collector zpracoval zprávy z `esp32-test`, dokončil TX1 a TX2 a publikoval Application ACK · **PROVOZNĚ OVĚŘENO**. SQL kontrola doložila 2 699 uložených telegramů z 90 různých měřidel. Ověření prvního úspěšného uložení produkčních telegramů už není budoucí úkol. Aktuální stav běžícího collectoru zůstává samostatně ověřitelný stav. Kompletní dekódování telegramů, runtime decode worker a ukládání dekódovaných odečtů a Sontex HCA zůstávají **NEIMPLEMENTOVÁNO**.
7. **Obnova celého Restic snapshotu**. Záloha 27. 12. 2026 je úspěšná příprava a vytvoření snapshotu, ne uzavření DR/restore testů.
8. **Dokumentace provozu, instalace a obnovy**.

Etapy B–D se nespouštějí, dokud etapa A není dokončená a schválená. Webovou administraci nyní nezačínat.

K1 start, migrace testovací PostgreSQL na `0031`, healthy PostgreSQL, stanza `sjv` a WAL archivace jsou doložené 20. 12. 2026. N2 restore test 20. 12. 2026 je HOTOVO · PROVOZNĚ OVĚŘENO NA TESTOVACÍM VPS. To **není** dokončení etapy A.

### N1 — Diagnostika denní Restic zálohy na VPS

- **Stav:** **diagnostika HOTOVO 15. 12. 2026**. Příčina je zapsaná v [troubleshooting.md](troubleshooting.md#restic-daily-zero-files) a v [session-log.md](session-log.md) (Etapa B1 N1, Etapa B oprava C). Image `sjv-backup` po variantě C skipuje bez platné přípravy. Pozdější lokální příprava a denní snapshot N1 nenahrazují a obnovitelnost nedokazují.
- **Co:** Zjistit konkrétní příčinu selhání: chybějící `preparations/current`, obsah/práva přípravy, čitelnost `pgbackrest`/`preparations` v kontejneru, logy `sjv-backup`, stavové JSON.
- **Proč:** Report 2. 12. 2026: 0 souborů / nečitelný zdroj; bez funkční zálohy nelze bezpečně spouštět PostgreSQL s ostrými daty.
- **Předem:** Přístup k testovacímu `sjv-monitoring`, runtime stack; výslovné zadání zásahu na VPS.
- **Hotovo když:** Známá konkrétní příčina zapsaná v [troubleshooting.md](troubleshooting.md#restic-daily-zero-files) (opravu a Restic úspěch řeší až další kroky níže).
- **Ověření N1:** Zápis příčiny + důkazy z logů/`ls`/práv; bez spekulací vydávaných za jistotu.
- **Až po N1+N2 (mimo rozsah samotné diagnostiky):** denní úloha úspěšná, **>0** souborů, aktualizovaný `sjv-backup-last-restorable.json`; pak ověření obnovitelnosti. Snapshot ID samo o sobě neplatí.

### N2 — Obnovit / vytvořit lokální přípravu

- **Stav 20. 12. 2026:** **HOTOVO · PROVOZNĚ OVĚŘENO NA TESTOVACÍM VPS**. Restore test `scripts/restore-test.sh` skončil `PASS`. run_id `20261220T132156Z-368518`. backup_label `20261220-120257F`. WAL `00000001000000000000001A`–`00000001000000000000001B`. `physical_restore: ok`, `dump_restore: ok`, `pg_amcheck: ok`, `cleanup: ok`. Živý Alembic `0031_ingest_rejections_mqtt_delivery`, `live_tables: 92`. Fyzická obnova, kontrola integrity obnoveného clusteru a logická obnova dumpu jsou oddělené doložené části téhož běhu. Lokální příprava `20261220T065832Z-3913888-20855` zůstává dřívějším doložením a sama N2 nedokončila.
- **Co:** Lokální přípravu vytváří jen `sudo ./scripts/backup.sh run` (dle `--help`: jen `run|status`); denní Restic nespouští. N2 restore test obnovil schválenou zálohu do dočasných clusterů a živý cluster ani repository nezměnil.
- **Proč:** Denní Restic čte `/backup/preparations/<id>` (+ `pgbackrest`), ne kořenové `dumps/`/`files` mount. N2 ověřuje obnovu z lokálního pgBackRest a logického dumpu.
- **Předem:** **N1 dokončená** (splněno 15. 12. 2026). Prakticky také běžící PostgreSQL, protože `backup.sh run` provádí pgBackRest a `pg_dump` v kontejneru PostgreSQL. Politika `app-kek`: soubor se kopíruje jen když existuje a má 32 bajtů; pokud chybí a `meters.aes_key_enc` už obsahuje záznam, příprava je neúplná. Výslovné zadání zásahu na VPS.
- **Hotovo jako lokální příprava:** `preparations/current` → immutable `<id>` s manifestem a očekávanými soubory. Doloženo 20. 12. 2026.
- **Hotovo jako N2:** splněno 20. 12. 2026 na testovacím VPS. N2 neověřuje automaticky obnovu celého Restic snapshotu a není dokončením celé zálohovací strategie.
- **Ověření přípravy:** `sudo ./scripts/backup.sh status` + `readlink`/`ls` na `preparations/current` a cílový `<id>`.
- **Poznámka:** Platný marker `current` je vstup pro plánovač, **ne** důkaz úspěšné vzdálené zálohy. `backup-last-restic.json` denní snapshot nepotvrzuje. `sjv-backup-last-restorable.json` potvrzuje kontrolu snapshotu, nikoli obnovitelnost.

### N3 — Aktualizovat `project-state.md` po zásahu na VPS

- **Co:** Datum, commit VPS, výsledek zálohy; aktualizovat i `implementation-status.md` a `session-log.md`.
- **Proč:** Další chat musí mít pravdu o provozu.
- **Předem:** Po N1 (a dle rozsahu N2 / Restic).
- **Hotovo když:** Text odpovídá `docker ps`, state JSON a Git checkoutu na VPS.
- **Ověření:** Tabulka „nasazeno“ bez NEOVĚŘENO tam, kde existuje přímý důkaz z daného dne.

## Krátkodobé úkoly

### K1 — Start testovací PostgreSQL

- **Stav 20. 12. 2026:** migrace testovací PostgreSQL na Alembic `0031_ingest_rejections_mqtt_delivery` úspěšně dokončená. V okamžiku K1 měla databáze `sjv` 91 uživatelských tabulek. PostgreSQL je running a healthy. Stanza `sjv` je vytvořená a kontrola úspěšná. WAL archivace je úspěšná. Pozdější lokální příprava a full backup jsou doložené. Pozdější N2 restore test je HOTOVO · PROVOZNĚ OVĚŘENO NA TESTOVACÍM VPS; při tom běhu měl živý cluster 92 uživatelských tabulek.
- **Co původně:** Explicitní provozní postup startu `sjv-postgresql` (mimo současný `deploy.sh` seznam) + první stanza-create.
- **Proč:** Bez DB nemá smysl WAL Restic ani pozdější nasazení collectoru.
- **Neznamená:** dokončenou etapu A, dokončení celé zálohovací strategie, nasazený collector ani produkční připravenost.
- **Ověření:** doložení 20. 12. 2026 v [project-state.md](project-state.md) a [session-log.md](session-log.md). Tento zápis testy nespouštěl.

### K2 — Mosquitto Dynsec tooling a příprava po R40 — **HOTOVÉ** (repo)

| Stav | K2 (2026-12-16) |
| --- | --- |
| Dynsec tooling implementováno | ano (`init` / `check` / `lib/mosquitto/*`) |
| Offline validace provedena | ano (viz session-log) |
| Commit | `8a0eb58` |

### K3 — Mosquitto runtime bootstrap + start — **HOTOVÉ** (2026-12-16 VPS)

| Stav | K3 |
| --- | --- |
| Runtime JSON / check / Mosquitto healthy | **ano** |
| Veřejný MQTT/TLS | dokončeno v **K4** (níže) |

### K4 — Veřejný MQTT/TLS + Dynsec healthcheck — **HOTOVÉ** (2026-12-16)

| Krok | Výsledek |
| --- | --- |
| K4.1 DNS | `sjv-mqtt.serveftp.org` → `45.83.105.123` (veřejné jméno aktuálního testovacího VPS; R42 hostname nemění); staré `mqtt.sjv.serveftp.org` se nepřekládá |
| K4.2 Git | `b55db97` docs; `5866387` static bez exclude `test-static.sh` (žádné slepé místo; FQDN parametrizovaný) |
| K4.3 Runtime VPS | jen `MQTT_HOSTNAME`; záloha `.env.bak.20261216-184718`; `--render-only` → HostSNI nového jména; Docker nespouštěn |
| K4.4 Traefik | restart jen `sjv-traefik` → healthy; Mosquitto nerestartováno; OpenSSL TLS 1.3, CN OK, Verification OK (`testovaci`) |
| K4.5 MQTT | `sjv-healthcheck` CONNECT/SUBSCRIBE `$SYS` PASS; neg. MQTT 5 SUB/PUB → `0x87` PASS (`testovaci`) |

**Neověřeno K4 (16. 12. 2026):** ESP32, ESP ACL v provozu, ingest telegramů, provozní collector/ACK, E2E rádio→DB. Izolované collector testy 19. 12. 2026 K4 nenahrazuje.

- **Další:** aktuální pořadí etapy A je v **Nejbližší úkoly**.

## Dokončené (dokumentace)

### K3 (historické jméno) — Srovnat Alembic head / PG verzi v dokumentaci — **HOTOVÉ** (2026-12-02; head od té doby posunut)

- Historicky sjednoceno na head `0007_source_time_uint` + PostgreSQL 19.0 (R33).
- **Historický head pracovního stromu 2026-12-15:** `0018_close_meter_day_select` (R31); kotva main bez R31: `d6b219b` / `0011`.
- **Aktuální head podle migračního řetězce:** `0043_decode_d5_allowlist`. Řetěz `0001`–`0043` je lineární. Migrace 0042 a 0043 jsou ve zdrojovém kódu · **IMPLEMENTOVÁNO · NEOVĚŘENO**. Dne 30. 12. 2026 úspěšně proběhl izolovaný integrační testovací běh až do 0039 · **IMPLEMENTOVÁNO · IZOLOVANĚ OVĚŘENO**. Doloženo: migrace a testovací model až do 0039; `SCHEMA_TESTS_OK`; `TARGET_MODEL_TESTS_OK`; `sjv_meter_import_db_tests`; `r31_meter_registry_tests`; `building_entrances_migration_tests`; `hca_storage_migration_tests`; `meter_ingress_filter_db_tests`; `meter_ingress_concurrency_tests`; `meter_ingress_ack_db_tests`; `mqtt_rejection_tests`; integrační sady na izolovaných klonech; migrace ověřena na dvou prázdných izolovaných databázích. Ověření `initial_value` pokrývá první instalaci s NULL, první instalaci s nulou, odmítnutí NULL u druhé instalace, souběžné pokusy o první NULL instalaci a zákaz NULL hodnot při výměně měřidel. Izolované ověření není nasazení na živou databázi. Poslední doložený stav živé testovací DB: `0034_provision_role` · ověřeno 28. 12. 2026 dotazem na `alembic_version` na testovacím VPS. Migrace 0035–0043 na živé DB jako aplikované doložené nejsou. Historický úspěšný izolovaný běh 29. 12. 2026 patřil tehdejšímu headu 0036: unit testy prošly; migrace `sjv` na 0036 proběhla; template `sjv_tpl` na headu 0036 byla vytvořena; integrační sady prošly v první větvi; HCA integrační sada `hca_storage_migration_tests.py` prošla; `TARGET_MODEL_TESTS_OK`; integrační sady prošly také ve větvi `sjv_repeat`; migrace ingest schématu byla ověřena na `sjv` a `sjv_repeat`; celý harness doběhl úspěšně. Předchozí neúspěšný běh byl způsoben chybějícími názvy HCA databází v allowlistu. Následně byl allowlist opraven a nový běh prošel. Izolované testy nejsou důkazem nasazení na živou databázi. Tento historický testovací výpis živou databázi neověřoval a ověření 0037–0039 nedokládal. Historicky 27. 12. 2026 zůstával poslední známý živý head `0033_meter_registry_api`. Historický head 22. 12. 2026 byl `0032_building_entrances`. Historický head 19.–20. 12. 2026 byl `0031_ingest_rejections_mqtt_delivery`.
- Záznam: [session-log.md](session-log.md).

**Trvalé ověřovací pravidlo (po každé nové migraci / změně PG pinu):**  
`ls app/backend/alembic/versions/` a grep docs/`INSTALLATION.md` — text head a PG verze musí odpovídat kódu a R33; žádné zastaralé „aktuální head = 0007/0010/0011“ jako současný stav.

## R39 datový model — dokončené schema etapy a M3

Plán: [data-model-r39-implementation-plan.md](data-model-r39-implementation-plan.md). Rozhodnutí R39 / Q12 / Q13 / kontrakt se **nemění**.

### Dokončeno v kódu (main)

| Etapa | Obsah | Migrace | Commit (kotva) |
| --- | --- | --- | --- |
| M1 | `meter_daily_values`, integritní trigger, granty | `0008_meter_daily_values` | před M2 |
| M1b | fronta + `sjv_meter_daily_recompute_enqueue` (LEAST, failed→pending, in_progress) | `0009_meter_daily_recompute` | před M2 |
| M2 | `raw_telegram_daily`, soft provenience, kopie frame, IT nezávislosti | `0010_raw_telegram_daily` | `867b17a` |
| M3 | close + queue consumer (Q11 A) | `0011_meter_daily_close` | **`d6b219b`** |
| R31 | buildings…registry | `0012`…`0018_close_meter_day_select` | `f792256` |

### Otevřené kolem M1–M3 / R31 (izolované testy 19. 12. 2026 PASS)

- Izolovaný `./app/backend/tests/isolated-schema-test.sh` 19. 12. 2026: **PASS** na `sjv` a `sjv_repeat`, head `0031_ingest_rejections_mqtt_delivery`. To je historický výsledek. Historické izolované doložení 22. 12. 2026 je na headu `0032_building_entrances`. Izolovaný PASS není provozní ověření ani nasazení.
- `./scripts/test.sh` 19. 12. 2026: **1017 passed, 0 failed, 1 skipped**.
- Import CLI a produkční migrace **nezačaty**. Writer reading→enqueue a M4 zůstávají otevřené.

### S0a — denní keeper / 36m retence

- **Schema M2:** HOTOVO (`raw_telegram_daily`).
- **Keeper 36m:** funkce `sjv_retain_raw_telegram_daily` v `0021_post.sql` existuje. Provozní scheduler `maintenance.sh` **NEIMPLEMENTOVÁNO**.
- `raw_telegrams`: **schváleno R39** = poslední za den / 36m; SQL unikáty stále 24m = otevřený implementační nesoulad. Kontrakt se bez samostatného rozhodnutí nemění.

### S0b / M3 — denní uzávěrka

- **Q11:** **schválena varianta A** (COMMIT per meter) — [decisions.md](decisions.md); Q12 fronta zachována; Q13 filtr `source_time` mimo eligible.
- **M3 implementace:** **HOTOVO v kódu** (`0011`) — `sjv_close_meter_day`, `sjv_meter_daily_close_meter`, claim/complete/fail, `sjv_process_meter_daily_recompute`.
- **M3 PG IT:** izolovaně **OTESTOVÁNO 19. 12. 2026** (`meter_daily_close_tests.py` v `isolated-schema-test.sh`). Provozní close scheduler **není NASAZENO**.
- Writer reading→enqueue **mimo** M3 (samostatný úkol). Navazuje až po funkčním decode workeru; viz **Nejbližší úkoly**.

### Historický další krok po R31 DB kódu (head 0018, 15. 12. 2026)

Tento seznam je historický. R31 je commitnutý v `f792256`. Aktuální pořadí je v **Nejbližší úkoly** výše.

1. Schválit R31 databázový model (tento report) → teprve potom commit.
2. **Etapa D** — importní CLI výrobních čísel (nameplate) + bezpečný AES import vodoměrů (až po schválení).
3. **Etapa C** — runbook startu PG; produkční migrace jen po schválení.
4. Writer hook a M4 až v Etapě I (po ingest/decode).

### S1 — Produkční obal migrací Alembic

- **Další krok:** Runbook s `SJV_DATABASE_URL`, zálohou před `upgrade head`; bez nového `upgrade.sh`, dokud není schválen.
- **Ověření:** `alembic_version` = aktuální head na cílové DB + záznam v session-log.

### S2 — Collector / ingest runtime

- **Stav 22. 12. 2026:** E2.3 writer izolovaně ověřený 19. 12. 2026. E3 Application ACK publish **IMPLEMENTOVÁNO · IZOLOVANĚ OVĚŘENO** 20. 12. 2026 v izolovaném MQTT harnessu na VPS. `compose.yml` collector includuje. Include neznamená spuštění. `deploy.sh` collector nespouští. Collector tehdy **NENASAZENO · PROVOZNĚ NEOVĚŘENO**. Provozní E2E tehdy chybělo. Collector `device_boots` nezapisuje. Decode worker tehdy **NEIMPLEMENTOVÁNO**.
- **Další krok:** aktuální pořadí etapy A je v **Nejbližší úkoly**.
- **Ověření:** izolovaný MQTT test publish E3 prošel 20. 12. 2026. Izolovaný PASS E2E nenahrazuje.

### S3 — Backend API + admin cesty

- **Stav:** NEIMPLEMENTOVÁNO. Web se teď neimplementuje.
- **Další krok:** etapa D po ověřené datové části a po etapě C. Požadavky budoucí administrace: registrace měřidla, výrobní číslo, rádiová identita, AES, instalace, ukončení instalace, výměna, ověření, auditované opravy, import, správa budov/vchodů/bytů, uživatelé a oprávnění, historie instalací a odečtů, seznamy připravených, aktivních a historických měřidel i přijímačů. Připravené má `status = active` a dosud nemá žádnou instalaci. Aktivní má `status = active` a otevřenou instalaci a má přednost před historií předchozích instalací. Historické má `status = retired`, nebo `status = active`, již bylo instalováno a nyní nemá otevřenou instalaci. Priorita: nejprve `retired` → historické; jinak `active` s otevřenou instalací → aktivní; jinak `active` bez instalace → připravené; jinak `active` s minulou instalací bez otevřené instalace → historické. `retired` má přednost před ostatními kategoriemi. NULL nebo neplatný `status` se nezařadí do žádné z těchto kategorií. Nově registrované měřidlo bez instalace není historické. Vyřazení identitu nemaže ([R44](decisions.md)). Denní historie spotřeby zůstává podle R39. Ostatní provozní a technická data mají vlastní cyklickou retenci. R39 se nemění. Tyto pohledy zatím nejsou implementované. Rozlišuje se databázová podpora, aplikační API a budoucí UI.
- **Ověření:** Health endpoint přes Traefik; autentizace dle decisions.

### S4 — Obnova: `restore.sh` / runbook Restic+pgBackRest

- **Stav 20. 12. 2026:** N2 restore test je HOTOVO · PROVOZNĚ OVĚŘENO NA TESTOVACÍM VPS. run_id `20261220T132156Z-368518`, backup_label `20261220-120257F`. Fyzická obnova, `pg_amcheck` a logická obnova dumpu prošly. Denní snapshoty, `restic check` a `pgbackrest verify` jsou doložené. N2 neověřuje automaticky obnovu celého Restic snapshotu. `restore.sh` a provozní restore runbook chybí.
- **Další krok:** Skutečná obnova celého Restic snapshotu do izolovaného prostředí. PITR na zvolený čas, obnova ze vzdálené kopie na domácím PC a produkční restore runbook zůstávají oddělené. Dynsec/secrets politika zůstává součástí obnovy.
- **Ověření:** Obnova do izolovaného clusteru z denního snapshotu. `last-restorable`, N2, `restic check` ani `pgbackrest verify` toto ověření nenahrazují.

## Dlouhodobé úkoly

### D1 — ESP32 firmware (868 MHz, Ethernet+LTE fronta)

- **Další krok:** Dle [firmware-design.md](firmware-design.md); žádný firmware kód v repo.
- **Ověření:** Build + brown-out testy dle R37 (mimo tento repo, dokud nepřibude kód).

### D2 — Web UI, správa měřidel, ACRIOS adaptér v provozu

- **Další krok:** UI až v etapě D. Registrace měřidel v etapě A zůstává bez webu.
- **Ověření:** Admin umí klíč měřidla až po existenci aplikační operace. Tabulka sama správcovskou funkci nedělá. ACRIOS PoC dle implementation-plan.

### D3 — CI pipeline, monitoring/alerting, expire/prune politika (vědomě dnes vypnutá)

- **Další krok:** CI bez secretů; alerting po stabilních zálohách; expire/prune jen po schválení.
- **Ověření:** CI zelené na PR; alert při selhání denní zálohy; dokumentovaná retence.

## Co teď nedělat

- Nevkládat `init-repository` do `init.sh` / `post-deploy.sh`.
- Neměnit datový kontrakt ESP bez zápisu do decisions.
- Nerozšiřovat produkční image o testovací nástroje.
- Neprohlašovat zálohu za úspěšnou jen kvůli existenci snapshotu nebo markeru `preparations/current`.
