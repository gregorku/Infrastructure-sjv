# Stav projektu Infrastructure-sjv

**Výchozí bod pro každou novou práci.** Aktuální evidence: 2026-12-31. Aktuální práce probíhá na produkčním VPS. Hostname `sjv-monitoring` sám o sobě prostředí neurčuje. Tento dokumentační zápis testy nespouštěl, Docker nespouštěl, PostgreSQL nespouštěl, backup ani restore nespouštěl a na VPS nic neměnil. Nové připojení k živé databázi tato revize neprovedla. Přebírá doložený produkční příjem a uložení telegramů z 31. 12. 2026 na aktuálním produkčním VPS, doložené sestavení image wmbusmeters a neúspěšný `test-wmbusmeters.sh` z téhož dne, doložený úspěšný izolovaný integrační běh z 30. 12. 2026 na tehdejším headu `0039_install_initial_lock_all` a dřívější historickou provozní evidenci testovacího prostředí z 28. 12. 2026. Dne 31. 12. 2026 collector zpracoval zprávy z `esp32-test`, dokončil databázové transakce TX1 a TX2 a publikoval Application ACK. Produkční databáze měla podle SQL kontroly 2 699 uložených telegramů z 90 různých měřidel. Testovací databázové počty se do této produkční evidence nepřenášejí. Historický izolovaný běh 29. 12. 2026 patřil tehdejšímu headu 0036 a zůstává historickou evidencí. Historické evidence níže nejsou aktuálním stavem. Alembic head produkční databáze zůstává **NEOVĚŘENO**. SQL kontrola počtů telegramů head 0043 nedokládá.

## Aktuální stav 2026-12-31

| Položka | Stav |
| --- | --- |
| Správa přijímačů | Schválené [R43](decisions.md). Přijímače jsou zařízení v `devices`, každý má `ingest_sources` typu `device`, MQTT přijímače sdílejí endpoint `esp-mqtt`. Collector identitu jen ověřuje a zařízení ani endpoint nevytváří. `sjv_registry` registruje měřidla, ne přijímače |
| Trvalá identita přístrojů | Schválené [R44](decisions.md). Identita měřidla a přijímače zůstává trvale. Připravené měřidlo má `status = active` a dosud nemá žádnou instalaci. Aktivní měřidlo má `status = active` a otevřenou instalaci, i když už dříve instalaci mělo. Historické má `status = retired`, nebo `status = active`, již bylo instalováno a nyní nemá otevřenou instalaci. NULL nebo neplatný `status` se do těchto kategorií nezařadí. Denní historie spotřeby zůstává podle R39. Ostatní provozní a technická data mají vlastní cyklickou retenci. R39 se nemění. Administrativní operace vyřazení a pohledy evidence **NEIMPLEMENTOVÁNO** |
| Webová administrace přijímačů | **NEIMPLEMENTOVÁNO**. Patří do etapy D. Není registrací měřidel |
| Alembic head zdrojového kódu | `0043_decode_d5_allowlist`. Řetěz `0001`–`0043` je lineární. Migrace 0042 zakládá roli `sjv_decode_d5`. Migrace 0043 omezí D5 AES lookup na allowlist · **IMPLEMENTOVÁNO · NEOVĚŘENO**. Migrace 0041 přidává `meter_installations.display_name` a `display_order` · **IMPLEMENTOVÁNO · NEOVĚŘENO**. Migrace 0040 zavádí verzovanou historii AES klíčů v `meter_aes_keys` · **IMPLEMENTOVÁNO · NEOVĚŘENO**. Migrace 0035 a 0036 jsou ve zdrojovém kódu. Migrace 0036 zavádí Sontex HCA úložiště. Migrace 0037–0039 obsahují pravidla instalací měřidel: `initial_value = NULL` jen na první historické instalaci a databázový zámek chránící toto pravidlo před souběhem |
| Head produkční DB | **NEOVĚŘENO**. SQL kontrola 31. 12. 2026 doložila 2 699 uložených telegramů z 90 různých měřidel a Alembic head tím nedoložila. Zdrojový head `0043_decode_d5_allowlist` ani izolovaný běh 30. 12. 2026 na headu 0039 verzi produkční databáze nedokládají |
| Head živé testovací DB | historický poslední doložený stav `0034_provision_role` · **PROVOZNĚ OVĚŘENO NA TESTOVACÍM VPS** 28. 12. 2026. Výsledná revize byla ověřena dotazem na `alembic_version`. Ověření se týkalo tehdejšího testovacího prostředí. Izolované ověření 30. 12. 2026 živou databázi neověřuje. Tento historický údaj se na produkční databázi nepřenáší a nemění se na 0039, 0040 ani 0041 jen proto, že zdrojový head postoupil |
| Izolovaný běh 30. 12. 2026 | úspěšný izolovaný integrační testovací běh až do 0039 · **IMPLEMENTOVÁNO · IZOLOVANĚ OVĚŘENO**. Doloženo: migrace a testovací model až do 0039; `SCHEMA_TESTS_OK`; `TARGET_MODEL_TESTS_OK`; `sjv_meter_import_db_tests`; `r31_meter_registry_tests`; `building_entrances_migration_tests`; `hca_storage_migration_tests`; `meter_ingress_filter_db_tests`; `meter_ingress_concurrency_tests`; `meter_ingress_ack_db_tests`; `mqtt_rejection_tests`; integrační sady na izolovaných klonech; migrace ověřena na dvou prázdných izolovaných databázích. Ověření `initial_value` pokrývá první instalaci s NULL, první instalaci s nulou, odmítnutí NULL u druhé instalace, souběžné pokusy o první NULL instalaci a zákaz NULL hodnot při výměně měřidel. Izolované ověření není nasazení na živou databázi, produkční nasazení ani důkaz existence objektů 0035–0039 na živé DB. Historický izolovaný běh 29. 12. 2026 na tehdejším headu 0036 zůstává historickou evidencí |
| Registr měřidel a Sontex HCA | Registr měřidel je implementovaný v databázovém modelu a v knihovně `sjv_registry`. Ve zdrojovém checkoutu je jednorázový importní nástroj `sjv_meter_import`; provozní registrace a administrátorské UI zůstávají neověřené. Označení a pořadí měřicí pozice patří instalaci (`display_name`, `display_order`); `location` zůstává fyzické umístění. Výměna přebírá označení měřicí pozice a historická instalace si ponechá původní hodnoty. Pokud původní instalace označení nemá, výměna vyžaduje explicitní doplnění obou hodnot. Import 97 měřidel zatím blokuje 35 kolizí `display_order` v rámci bytů. Jde o nevyřešenou závislost mezi samostatným pořadím topení a vody a schváleným unikátním indexem `(apartment_id, display_order)` pro otevřené instalace. Index se kvůli tomu nemění a pořadí se automaticky nepřepisuje. Běžná výměna nemění stav fyzického měřidla na `retired`. `initial_value` smí být NULL jen na první historické instalaci měřidla. První historická instalace Sontex 868: `2018-01-01`, `initial_value = NULL`. První historická instalace Apator: `2023-01-01`, `initial_value = 0`. HCA tabulky a migrace 0036 jsou ve zdrojovém kódu a izolovaně ověřené 30. 12. 2026. Izolované ověření není produkční nasazení ani důkaz, že tyto objekty existují na živé DB. Migrace 0036 poskytuje HCA úložiště, sama však nezavádí runtime writer pro ukládání dekódovaných Sontex telegramů. Runtime Sontex decoder/writer a ukládání skutečných HCA telegramů stále nejsou implementované. Snapshot odděluje `current_consumption_hca`, `consumption_at_set_date_hca` a registry 48–65. Profil 48–65 není měsíční spotřeba, nesmí plnit installation `initial_value` a nesmí se zapisovat do `meter_readings` jako kumulativní nebo intervalové odečty. Nulové historické hodnoty zůstávají platné údaje. Historické denní počítání spotřeby vody se zakládá až pro rok 2027 |
| Role `sjv_provision` | historicky na živé testovací DB existovala · **PROVOZNĚ OVĚŘENO NA TESTOVACÍM VPS** 28. 12. 2026. Aktuální stav na produkční databázi je **NEOVĚŘENO**. Ověřené atributy: `rolsuper=false`, `rolcreatedb=false`, `rolcreaterole=false`, `rolinherit=false`, `rolcanlogin=true`, `rolbypassrls=false`. Role nemá žádné členství v jiných rolích. Přímá oprávnění: `devices` INSERT a SELECT; `ingest_sources` INSERT a SELECT; `ingest_endpoints` SELECT. Historicky bylo heslo nastaveno a přihlášení jako `sjv_provision` bylo samostatně úspěšně ověřeno na tehdejším testovacím VPS. Aktuální stav hesla a přihlášení na produkční databázi je **NEOVĚŘENO**. Heslo ani hash se nezapisují. Role zapisuje `devices` a `ingest_sources` a společný `esp-mqtt` nezakládá |
| Ruční registrace | MQTT účet: **IMPLEMENTOVÁNO** nástrojem `scripts/mqtt-users.sh`, bez zápisu do PostgreSQL. Společný endpoint vzniká oprávněnou administrativní cestou; `sjv_provision` ho nezakládá. Schválený opakovatelný zápisový runbook vytvoření endpointu zůstává otevřený, protože přesný SQL příkaz založení není doložený. Zařízení a jeho `ingest_sources` registruje `sjv_provision`. Collector zařízení ani endpoint nevytváří. Referenční transakční postup registrace zařízení je v [operations.md](operations.md#ruční-registrace-přijímače); přesné provedené SQL příkazy 28. 12. 2026 nejsou doložené. `device_credentials` současný resolver nečte |
| MQTT účet `esp32-test` | historicky podle `mqtt-users.sh list` `enabled` · ověřeno 28. 12. 2026 na tehdejším testovacím VPS. Publikování na `sjv/v1/dev/esp32-test/telegrams` bylo ověřeno dříve. Později 28. 12. 2026 collector v logu zpracoval izolované zprávy z `esp32-test`. Tyto testovací zprávy nejsou produkční evidence. Dne 31. 12. 2026 collector na produkčním VPS zpracoval zprávy z `esp32-test`. Aktuální stav účtu jako samostatně ověřený stav zůstává otevřený |
| Společný endpoint `esp-mqtt` | historicky na živé testovací DB založen · ověřeno 28. 12. 2026 na tehdejším testovacím VPS. `endpoint_id = 1`, `active_esp_mqtt = 1`. Aktuální stav na produkční databázi je **NEOVĚŘENO**. Vytvoření je samostatná administrativní operace, protože `sjv_provision` má na `ingest_endpoints` pouze SELECT. Migrace 0034 endpoint nezakládá |
| PostgreSQL registrace `esp32-test` | historická databázová registrace ověřena 28. 12. 2026 na tehdejším testovacím VPS. `device_id = 1`, `ingest_source_id = 1`, `active_devices = 1`, `device_sources = 1`. MQTT účet byl `enabled`. Tyto testovací identifikátory se do produkční evidence nepřenášejí. Dne 31. 12. 2026 collector na produkčním VPS zpracoval zprávy z `esp32-test` a dokončil TX1 a TX2. Aktuální stav registrace jako samostatně ověřený stav zůstává otevřený |
| Collector a `esp32-test` | historicky resolver a topic guard přímo ověřeny 28. 12. 2026 v kontejneru `sjv-collector` na tehdejším testovacím VPS · `RESULT: SUCCESS`, `device_id: 1`, `ingest_source_id: 1`, `endpoint_id: 1`. Později téhož dne byly v logu collectoru pozorovány izolované zprávy z `esp32-test` s `REJECTED_RAW_WMBUS_MISSING_MSG_KEY` a následným MQTT PUBACK. Tyto testovací zprávy nejsou produkční evidence. Dne 31. 12. 2026 na produkčním VPS collector zpracoval zprávy z `esp32-test`, dokončil databázové transakce TX1 a TX2 a publikoval Application ACK · **PROVOZNĚ OVĚŘENO**. Aktuální stav běžícího collectoru zůstává samostatně ověřitelný stav |
| Diagnostika `IngressFailClosedError` | v checkoutu **IMPLEMENTOVÁNO**: výjimka nese stabilní `reason_code` a collector ho zapisuje do `event=fail_closed` spolu s `cause_present`, `cause_type`, `sqlstate` a `allowlist_phase`. Kódy: `ALLOWLIST_LOOKUP_FAILED` (běžný allowlist lookup), `ALLOWLIST_LOCKED_LOOKUP_FAILED` (zamčený allowlist lookup), `REJECTED_RAW_WMBUS_MISSING_MSG_KEY` (izolace `raw_wmbus` bez platného `msg_key`, nikoli fail-closed), `ALLOWLIST_RACE_RETRIES_EXHAUSTED` (vyčerpaný souběh allowlistu), `METER_ROW_DISAPPEARED_TX2` (chybějící řádek měřidla v TX2), `UNCLASSIFIED` (kompatibilní konstrukce bez kódu). `allowlist_phase` zůstává doplňkovým údajem vedle `reason_code`. Běžné odmítnutí měřidla zůstává `unknown_meter` a collector nezastaví. Systémová chyba allowlistu zůstává fail-closed bez PUBACK. Tento zápis testy, Docker, collector ani VPS nespouštěl. Historicky 28. 12. 2026 byl v logu collectoru na testovacím VPS pozorován kód `REJECTED_RAW_WMBUS_MISSING_MSG_KEY` u izolovaných zpráv z `esp32-test`. Dne 31. 12. 2026 collector na produkčním VPS zpracoval produkční telegramy. Aktuální stav běžícího collectoru zůstává samostatně ověřitelný stav. Provozní ověření ostatní fail-closed diagnostiky zůstává **NEOVĚŘENO** |
| Řízený deploy collectoru | v checkoutu **IMPLEMENTOVÁNO**: `scripts/deploy-collector.sh` a pevné helpery v `scripts/lib/deploy/docker.sh`. Build jen z `/docker-data/stacks/infrastructure-sjv`, image `sjv-collector:local`, start jen `sjv-collector` s `--no-deps`. Pořadí: čistý Git checkout a commit, `init.sh`, kontrola synchronizovaných souborů, `deploy-collector.sh`. Dne 28. 12. 2026 byl collector na historickém testovacím VPS nasazený s `COLLECTOR_QUEUE_SIZE=64`. Dne 31. 12. 2026 collector na produkčním VPS zpracoval produkční telegramy. Aktuální stav běžícího collectoru zůstává samostatně ověřitelný stav. Výchozí počet workerů zůstává 2. Historické ověření 28. 12. 2026 na testovacím VPS: `running`, `healthy`, `Restarts=0`. Během následného pozorování se neobjevilo `queue_full` ani `ingress_stopped`. Collector zůstal v běhu bez restartu. Zvětšení fronty je provozní mitigace, nikoli definitivní řešení backpressure. Krátkodobé ověření není důkazem stability při libovolném zatížení. Tento zápis skript, testy, Docker ani Git nespouštěl |
| R7 all-reject a nepovolený přijímač | v pracovním stromu: R7 all-reject neukládá radio položky, publikuje Application ACK `unknown_meter` a PUBACK odešle až po potvrzení této publikace. Nepovolený přijímač dostane PUBACK bez Application ACK a bez DB zápisu. Systémová chyba vazby, DB, integrity nebo konfigurace zůstává fail-closed. Běžné odmítnutí collector nezastaví. Tato úprava testy nespouštěla |
| Firmware druhého přijímače | LILYGO T3S3 + SX1262: `manufacturer_filter_mode: pass_all`, `manufacturer_allowlist: []`. `pass_all` propouští CRC-validní rámce a prázdný allowlist v tomto režimu výrobce neomezuje. Aktualizace firmware ověření příjmu telegramu nenahrazuje |
| MQTT Client ID diagnostiky | každý současně připojený MQTT klient musí mít unikátní Client ID. Dne 28. 12. 2026 Mosquitto zaznamenal opakované `session taken over` u Client ID `mqtt-explorer-sjv-01`. Collector přitom zůstal `running`, `healthy`, `Restarts=0`. Po ponechání pouze jednoho Exploreru uživatel potvrdil normální chování a načítání telegramů. Diagnostické instance musí používat vlastní ID a nesmějí používat produkční ID `sjv-collector`. Kolize Client ID Explorerů se nesmí zaměňovat za restart collectoru |
| Ingress brána R45 | ve zdrojovém checkoutu **IMPLEMENTOVÁNO**: `_on_message` vkládá jen do `ingress_jobs`; ingress worker ověří přijímač a měřidlo před `runtime.jobs`; PUBACK a Application ACK jdou serializovaným MQTT I/O s generací spojení. Testy této etapy nebyly spuštěné. Historicky 28. 12. 2026 collector na testovacím VPS běžel bez této brány. Dne 31. 12. 2026 collector na produkčním VPS zpracoval produkční telegramy. Tato evidence sama o sobě nedokládá nasazení ingress brány R45. Aktuální stav běžícího collectoru zůstává samostatně ověřitelný stav. Cache allowlistu se nezavádí |
| wmbusmeters 3.1.1 | Dne 31. 12. 2026 byl vlastní image `infrastructure-sjv/wmbusmeters:3.1.1-sontex868` sestaven na aktuálním produkčním VPS. Opravy sestavení zahrnovaly závislost Zlib a odstranění chyby SIGPIPE 141 v `wmbusmeters/build.sh`. `build-wmbusmeters.sh` dokončil sestavení včetně upstream testů driveru. Samostatný `test-wmbusmeters.sh` zatím neprošel: `--help`, `--version` a dostupnost driveru `sontex868` prošly, veřejný telegram selhal na `set_date` s výstupem `BAD_RULE_SET_DAY(...)` místo očekávaného `01.07.`. Hexadecimální zápis mapy `SET_DAY` je **NEOVĚŘENO**. Skutečné SJV telegramy tento test kompletně neověřil. Runtime decode worker **NEIMPLEMENTOVÁNO**. Dekódovací provoz **NENASAZENO**. Samotná image není funkční integrační pipeline. `compose/70-wmbusmeters.yml` službu nespouští. `jq` je povinná hostitelská závislost testu, ne součást runtime image. Detail: [wmbusmeters-sontex.md](wmbusmeters-sontex.md) |
| Další krok sběru | produkční příjem a uložení telegramů je doložené k 31. 12. 2026: collector zpracoval zprávy z `esp32-test`, dokončil TX1 a TX2 a publikoval Application ACK; SQL kontrola doložila 2 699 uložených telegramů z 90 různých měřidel. Ověření prvního úspěšného uložení produkčních telegramů už není budoucí úkol. Aktuální stav běžícího collectoru zůstává samostatně ověřitelný. Kompletní dekódování telegramů, runtime decode worker a ukládání dekódovaných odečtů a Sontex HCA zůstávají **NEIMPLEMENTOVÁNO**. Alembic head produkční databáze zůstává **NEOVĚŘENO**. Novou ingress bránu je nejdřív potřeba izolovaně ověřit a teprve potom nasadit |
| Záloha 27. 12. 2026 | lokální příprava `20261227T203228Z-1087011-15826` a Restic snapshot `44f173ce63914881a13e495b45893d6a0d55d4331e989f78baf6d31165471f16` · úspěšná tvorba snapshotu a evidence identity. Není to test obnovy a neuzavírá DR testy. Detail: [backup-strategy.md](backup-strategy.md#provozní-evidence-27-12-2026) |

Stavy se rozlišují: **IMPLEMENTOVÁNO** · **NEIMPLEMENTOVÁNO** · **IZOLOVANĚ OVĚŘENO** · **PROVOZNĚ OVĚŘENO** · **NASAZENO** · **NEOVĚŘENO**. Starší zápisy mohou používat **IZOLOVANĚ OTESTOVÁNO**; v aktuálním stavu to znamená **IZOLOVANĚ OVĚŘENO**. Izolovaný PASS není provozní ověření ani nasazení. Existence kódu nebo testovacího souboru není důkaz úspěšného testu.

Aktuální práce probíhá na produkčním VPS. Hostname `sjv-monitoring` sám o sobě prostředí neurčuje. Historické záznamy o testovacím VPS zůstávají datované. Testovací data se do produkce nepřenášejí. Dne 31. 12. 2026 byl produkční příjem a uložení telegramů **PROVOZNĚ OVĚŘENO**. Alembic head produkční databáze zůstává **NEOVĚŘENO**.

## Historická evidence 2026-12-29

Tento oddíl popisuje stav zapsaný 29. 12. 2026. Není aktuálním stavem. Tehdejší dokumentační revize nové připojení k živé databázi neprovedla. Tehdejší zápis přebíral úspěšný testovací výpis `bash ./app/backend/tests/isolated-schema-test.sh` z 29. 12. 2026 na tehdejším headu 0036 a dřívější provozní evidenci z 28. 12. 2026. Head checkoutu byl tehdy `0039_install_initial_lock_all`. Migrace 0036 zůstávala v historické izolované evidenci z 29. 12. 2026 **IMPLEMENTOVÁNO · IZOLOVANĚ OVĚŘENO**. Migrace 0037–0039 byly tehdy v checkoutu bez nového izolovaného ani provozního ověření v tom zápisu. Živá testovací DB zůstávala na `0034_provision_role`. Izolovaný výpis 29. 12. 2026 živou databázi neověřoval a ověření 0037–0039 nedokládal.

| Položka | Stav k 29. 12. 2026 |
| --- | --- |
| Alembic head checkoutu | `0039_install_initial_lock_all`. Řetěz `0001`–`0039` je lineární. Migrace 0036 zůstávala v historické izolované evidenci z 29. 12. 2026 **IMPLEMENTOVÁNO · IZOLOVANĚ OVĚŘENO**. Migrace 0037–0039 byly v checkoutu. Tehdejší zápis testy ani databázi nespouštěl a nové izolované ani provozní ověření 0037–0039 nedoplňoval. Izolované ověření nebylo důkazem nasazení na živou databázi |
| Head živé testovací DB | `0034_provision_role` · **PROVOZNĚ OVĚŘENO NA TESTOVACÍM VPS** 28. 12. 2026. Poslední dříve doložený stav živé databáze byl Alembic 0034 dne 28. 12. 2026. Migrace `0034_provision_role` je na testovací DB `sjv` provozně aplikovaná. Výsledná revize byla ověřena dotazem na `alembic_version`. Ověření se týká testovacího VPS `sjv-monitoring`. Nový testovací výpis 29. 12. 2026 živou databázi neověřoval. Migrace 0035–0039 na živé DB jako aplikované doložené nebyly a produkční migrace 0036–0039 nebyla provedena |
| Izolovaný běh 29. 12. 2026 | Historický úspěšný běh `bash ./app/backend/tests/isolated-schema-test.sh` na tehdejším headu 0036. Unit testy prošly. Migrace `sjv` na 0036 proběhla. Template `sjv_tpl` na headu 0036 byla vytvořena. Integrační sady prošly v první větvi. HCA integrační sada `hca_storage_migration_tests.py` prošla. `TARGET_MODEL_TESTS_OK`. Integrační sady prošly také ve větvi `sjv_repeat`. Migrace ingest schématu byla ověřena na `sjv` a `sjv_repeat`. Celý harness doběhl úspěšně. Předchozí neúspěšný běh byl způsoben chybějícími názvy HCA databází v allowlistu. Následně byl allowlist opraven a nový běh prošel. Izolované testy nejsou důkazem nasazení na živou databázi. Tento výpis živou databázi neověřoval a ověření 0037–0039 nedokládal |

## Historická evidence 2026-12-28

Tento oddíl popisuje stav zapsaný 28. 12. 2026. Není aktuálním stavem. Tehdejší dokumentační revize nové připojení k živé databázi neprovedla. Tehdejší zápis přebíral doložené výsledky z 28. 12. 2026 na testovacím VPS `sjv-monitoring`. Migrace 0035 byla tehdy v checkoutu zapsaná jako **IMPLEMENTOVÁNO · NEOVĚŘENO**.

| Položka | Stav k 28. 12. 2026 |
| --- | --- |
| Alembic head checkoutu | `0035_apartment_unit_by_entrance`. Řetěz `0001`–`0035` je lineární. Migrace 0035 je **IMPLEMENTOVÁNO · NEOVĚŘENO**. Každý přiřazený byt musí mít auditní mapu |
| Head živé testovací DB | `0034_provision_role` · **PROVOZNĚ OVĚŘENO NA TESTOVACÍM VPS** 28. 12. 2026. Migrace `0034_provision_role` je na testovací DB `sjv` provozně aplikovaná. Výsledná revize byla ověřena dotazem na `alembic_version`. Ověření se týká testovacího VPS `sjv-monitoring`. Migrace 0035 na živé DB aplikovaná není |
| Role `sjv_provision` | na živé testovací DB existuje · **PROVOZNĚ OVĚŘENO NA TESTOVACÍM VPS** 28. 12. 2026 |
| Společný endpoint `esp-mqtt` | na živé testovací DB založen · ověřeno 28. 12. 2026 na testovacím VPS `sjv-monitoring`. `endpoint_id = 1`, `active_esp_mqtt = 1` |
| PostgreSQL registrace `esp32-test` | databázová registrace ověřena 28. 12. 2026. `device_id = 1`, `ingest_source_id = 1`. Přijímač tím není kompletně provozně ověřen |
| Collector a `esp32-test` | resolver a topic guard přímo ověřeny 28. 12. 2026 v kontejneru `sjv-collector`. Později téhož dne byly v logu collectoru izolované zprávy z `esp32-test`. Úspěšné uložení platných produkčních telegramů zůstalo neověřené |
| Ingress brána R45 | ve zdrojovém checkoutu **IMPLEMENTOVÁNO**. Testy této etapy nebyly spuštěné. Na testovacím VPS collector stále běžel z nasazení 28. 12. 2026 bez této brány |
| Záloha 27. 12. 2026 | lokální příprava `20261227T203228Z-1087011-15826` a Restic snapshot `44f173ce63914881a13e495b45893d6a0d55d4331e989f78baf6d31165471f16` |

## Historická evidence 2026-12-27

Tento oddíl popisuje stav zapsaný 27. 12. 2026. Není aktuálním stavem. Tehdejší dokumentační revize nové připojení k živé databázi neprovedla. Poslední tehdy známá read-only diagnostika živé testovací databáze `sjv` byla z 27. 12. 2026 v 12:46:36 +01:00.

| Položka | Stav k 27. 12. 2026 |
| --- | --- |
| Alembic head checkoutu | `0034_provision_role`. Řetěz `0001`–`0034` je lineární |
| Poslední známý head živé testovací DB | `0033_meter_registry_api` · doloženo 26. 12. 2026. Migrace 0034 tehdy na živé DB ještě neproběhla |
| Role `sjv_provision` | v checkoutu **IMPLEMENTOVÁNO**. Role tehdy nebyla izolovaně ani provozně ověřená a živá DB ji v tomto zápisu ještě neměla |
| Poslední známá diagnostika živé DB `sjv` | 27. 12. 2026 v 12:46:36 +01:00: `devices` 0 řádků, `ingest_sources` 0 řádků, `ingest_endpoints` 0 řádků. V tom okamžiku nebyl registrován žádný přijímač ani společný endpoint `esp-mqtt` |
| PostgreSQL registrace `esp32-test` | MQTT účet existoval. V diagnostice 27. 12. 2026 v 12:46:36 +01:00 neměl databázovou registraci: chyběly odpovídající `devices`, `ingest_sources` i společný endpoint `esp-mqtt` |
| Záloha 27. 12. 2026 | lokální příprava `20261227T203228Z-1087011-15826` a Restic snapshot `44f173ce63914881a13e495b45893d6a0d55d4331e989f78baf6d31165471f16` |

## Historická evidence 2026-12-26

| Položka | Stav |
| --- | --- |
| Alembic head kódu | `0033_meter_registry_api`. Řetěz `0001`–`0033` je lineární |
| a) Dřívější provozní migrace živé testovací DB `sjv` | z `0032_building_entrances` na `0033_meter_registry_api` · **IMPLEMENTOVÁNO · PROVOZNĚ OVĚŘENO NA TESTOVACÍM VPS**. Jednorázový kontejner z `app/backend/Dockerfile.test`; síť `sjv-internal`; login `sjv_bootstrap`; `pg_has_role(..., 'sjv_owner', 'MEMBER')` = true; migrace sama provádí `SET ROLE sjv_owner`; `alembic upgrade 0033_meter_registry_api`. Trvalý backendový kontejner nevznikl. Běžící collector ani ostatní služby se kvůli migraci neměnily |
| Doložené objekty živé DB | funkce `public.sjv_registry_lock_meters(bigint[])` existuje; `sjv_api` má `EXECUTE`; index `public.uq_audit_logs_meter_register_request_id` existuje; `sjv_api` má `INSERT` na `meters.aes_key_enc` a nemá `SELECT` na `meters.aes_key_enc`; role `sjv_collector`, `sjv_api`, `sjv_owner` a `sjv_bootstrap` existují |
| b) Pozdější izolovaný schema test | `./app/backend/tests/isolated-schema-test.sh` v `/incus-dir/git/Infrastructure-sjv`; úspěšný dokončený běh, exit 0. Migrace 0033 · **IMPLEMENTOVÁNO · IZOLOVANĚ OVĚŘENO**. Izolovaný test živou DB znovu neověřoval |
| Doložené výsledky izolovaného běhu | migrace `0033_meter_registry_api`; ověření indexu a jeho definice včetně negativních scénářů; integrační testy registru měřidel; souběžná registrace stejného požadavku; testy instalací, výměn a oprávnění; testy ingestu, CRC, deduplikace a ACK; testy retenčních procesů a denní historie; testy na izolovaných klonech s příponou `_r`; dvě prázdné databáze `sjv` a `sjv_repeat` |
| Registr měřidel | knihovna `app/backend/sjv_registry` je ve zdrojovém kódu (`register_meter`, `install_meter`, `remove_meter`, `replace_meter`). HTTP API nemá. Ve zdrojovém checkoutu je jednorázový importní nástroj `sjv_meter_import`. Aplikační funkce a databázová oprávnění registru jsou **IZOLOVANĚ OVĚŘENÉ**. Provozní registrace **NEOVĚŘENO**. Webová administrace **NEIMPLEMENTOVÁNO**. Sloupcové granty jsou v [database-design.md](database-design.md) a [security.md](security.md) |
| Decode worker | **NEIMPLEMENTOVÁNO** jako runtime. Cesta končí `raw_telegrams` → `decode_queue` |
| wmbusmeters 3.1.1 | historický stav k 26. 12. 2026: základní verze laboratorně ověřená. Zdrojový driver `sontex868` a build context `wmbusmeters/` jsou v repozitáři. Instalační mechanismus `build-wmbusmeters.sh` a `test-wmbusmeters.sh` je IMPLEMENTOVÁNO ve zdrojích. Image `infrastructure-sjv/wmbusmeters:3.1.1-sontex868` tehdy zůstával **NESESTAVENO · NEOVĚŘENO**. Runtime decode worker **NEIMPLEMENTOVÁNO**. Dekódovací provoz **NENASAZENO**. `compose/70-wmbusmeters.yml` službu nespouští. Aktuální stav po 31. 12. 2026 je v tabulce **Aktuální stav 2026-12-31**. Detail: [wmbusmeters-sontex.md](wmbusmeters-sontex.md) |
| Collector | **NENASAZENO · PROVOZNĚ NEOVĚŘENO**. `compose.yml` includuje `compose/60-collector.yml`. Include neznamená spuštění. `deploy.sh` collector nespouští |
| Provozní E2E s ESP32 | **NEOVĚŘENO** |
| Denní historie | SQL **IMPLEMENTOVÁNO**. Provozní uzávěrka **NEIMPLEMENTOVÁNO** |
| Retence R39 | kontrakt beze změny. Keeper má 36měsíční SQL. Unikátní `raw_telegrams` mají v SQL 24měsíční mazání. Nesoulad je otevřený implementační problém |
| Zálohy | N2, `restic check` a `pgbackrest verify` jsou doložené 20. 12. 2026. Obnova celého Restic snapshotu zůstává otevřená |
| Cesta příjmu | `ESP → MQTT Dynsec → collector → TX1 → TX2 → raw_telegrams → decode_queue`. Dekódování, zápis `meter_readings` a návaznost na denní historii dokončené nejsou. Collector nezapisuje `device_boots` |

Postup jednorázové migrace je v [operations.md](operations.md). Heslo ani URL s heslem se do dokumentace nezapisují.

## Evidence 2026-12-22 — datový audit a izolované ověření headu 0032

Tento zápis je historická evidence po read-only auditu datové části a po uživatelském doložení izolovaných výsledků 22. 12. 2026. Surové logy v checkoutu nejsou. Zápis přebírá jen doložené řetězce výsledků. Izolovaný PASS 0032 není provozní ověření registru na headu 0033.

| Položka | Stav k 22. 12. 2026 |
| --- | --- |
| Alembic head kódu | `0032_building_entrances` · **IMPLEMENTOVÁNO** |
| Migrace 0032 | **IMPLEMENTOVÁNO · IZOLOVANĚ OVĚŘENO** 22. 12. 2026 |
| Doložené výsledky 22. 12. 2026 | `PASS alembic head 0032_building_entrances`; úspěšná migrace a integrační test na prázdné databázi `sjv_repeat`; izolovaný ingest migration test na dvou prázdných databázích; `TARGET_MODEL_TESTS_OK` |
| Historický meziběh 22. 12. 2026 | dřívější běh 0032 dokončil prvních devět kontrol a skončil v `scenario_concurrent_mapping()` chybou `permission denied to set parameter "deadlock_timeout"`. Pozdější doložený PASS tento mezistav nahrazuje |
| Živá testovací DB | poslední doložení 20. 12. 2026: `0031`. Živý head po 22. 12. byl tehdy **NEOVĚŘENO**. Před migrací 0033 byla živá DB na `0032_building_entrances` |
| Collector | **IMPLEMENTOVÁNO · IZOLOVANĚ OVĚŘENO · NENASAZENO · PROVOZNĚ NEOVĚŘENO**. `compose.yml` includuje `compose/60-collector.yml`. Include neznamená spuštění. `deploy.sh` collector nespouští |
| Decode worker | **NEIMPLEMENTOVÁNO** jako runtime. Cesta končí `raw_telegrams` → `decode_queue` |
| Registr měřidel | tabulky **IMPLEMENTOVÁNO**. Provozní CLI a webová administrace **NEIMPLEMENTOVÁNO**. Věta „granty `sjv_api` na `meters` a `meter_external_ids` chybí“ popisuje stav k 22. 12. 2026 |
| Denní historie | SQL **IMPLEMENTOVÁNO**. Provozní uzávěrka **NEIMPLEMENTOVÁNO** |
| Retence R39 | kontrakt beze změny. Keeper má 36měsíční SQL. Unikátní `raw_telegrams` mají v SQL 24měsíční mazání. Nesoulad je otevřený implementační problém |
| Zálohy | N2, `restic check` a `pgbackrest verify` jsou doložené 20. 12. 2026. Obnova celého Restic snapshotu zůstává otevřená |

Implementovaná cesta příjmu k 22. 12. 2026: `ESP → MQTT Dynsec → collector → TX1 → TX2 → raw_telegrams → decode_queue`. Dekódování, zápis `meter_readings` a návaznost na denní historii tehdy dokončené nebyly. Collector nezapisuje `device_boots`.

Starší záznam kontroly 2026-12-16 níže zůstává historický. Historický checkout dokumentace E1: `4142a85` (`corsor E1`). Historický checkout před E3: `67ef974` (`cursor`). Historický checkout po E3: `97838fd` (`oprava`). Historický checkout po zápisu etap A–D: `1070a88` (`docs`). Historický checkout před dokumentací auditu N2: `7d865d4` (`oprava`). Historický text o headu `0018`, `0030`, `0031` nebo `0032` popisuje starší kontrolu, ne aktuální checkout.

## Evidence 2026-12-20 — N2 restore test na testovacím VPS

Tento zápis je historická evidence po úspěšném N2 restore testu na testovacím VPS `sjv-monitoring` 20. 12. 2026. Tento dokumentační zápis testy, Docker, backup ani restore nespouštěl. Výsledek přebírá doložený běh.

| Položka | Hodnota |
| --- | --- |
| VPS checkout | `080db3b` |
| `run_id` | `20261220T132156Z-368518` |
| `backup_label` | `20261220-120257F` |
| WAL start | `00000001000000000000001A` |
| WAL stop | `00000001000000000000001B` |
| `result` | `PASS` |
| `physical_restore` | `ok` |
| `dump_restore` | `ok` |
| `pg_amcheck` | `ok` |
| `cleanup` | `ok` |
| `live_alembic` | `0031_ingest_rejections_mqtt_delivery` |
| `live_tables` | `92` |

**N2:** **HOTOVO · PROVOZNĚ OVĚŘENO NA TESTOVACÍM VPS**.

Rozlišení doloženého běhu:

1. **Fyzická obnova.** pgBackRest obnovil zálohu `20261220-120257F` do dočasného clusteru. PostgreSQL recovery dokončilo obnovu po `pg_wal_replay_resume()`.
2. **Kontrola integrity obnoveného clusteru.** Rozšíření `amcheck` bylo nainstalováno jen v dočasné obnovené databázi. `pg_amcheck` kontrolu úspěšně dokončil.
3. **Logická obnova dumpu.** Aktuální dump byl obnoven do samostatného dočasného kontejneru.
4. Živý PostgreSQL cluster a pgBackRest repository zůstaly nezměněné. Cleanup skončil úspěšně.

N2 ověřilo obnovu z lokálního pgBackRest repozitáře a logickou obnovu dumpu na testovacím VPS. N2 **neověřuje automaticky obnovu celého Restic snapshotu**. Obnova ze vzdálené Restic kopie, PITR na zvolený čas a produkční restore runbook zůstávají oddělené a tímto během uzavřené nejsou. Kontroly `restic check` a `pgbackrest verify` jsou samostatné a doložené v evidenci níže.

Toto **není** dokončení etapy A, **není** dokončení celé zálohovací strategie a **není** produkční zálohování. Collector a provozní sběr ESP32 tehdy zůstávaly nenasazené. Testovací VPS a budoucí produkce zůstávají oddělené. Skutečná data se ukládají až po ověřené záloze. Tehdejší další krok byla skutečná obnova celého Restic snapshotu do izolovaného prostředí.

Evidence kontrol integrity a Restic snapshotů je níže. Předchozí evidence auditu N2 zůstává záznamem stavu před touto obnovou.

## Evidence 2026-12-20 — kontrola integrity a Restic snapshoty

Tento zápis je historická evidence po doložení kontrol integrity a obsahu Restic snapshotů na testovacím VPS `sjv-monitoring` 20. 12. 2026. Tento dokumentační zápis testy, Docker, backup, restore ani kontroly repository nespouštěl. Výsledek přebírá uživatelské doložení.

| Kontrola | Výsledek 20. 12. 2026 | Stav |
| --- | --- | --- |
| Kontrola integrity Restic repository `restic check` | PASS, 1116/1116 snapshotů, bez chyb | **PROVOZNĚ OVĚŘENO** |
| Kontrola pgBackRest repository `pgbackrest --stanza=sjv --repo=1 verify` | PASS | **PROVOZNĚ OVĚŘENO** |
| Kontrola konkrétního WAL rozsahu v Restic snapshotu | samostatná kontrola obsahu snapshotu; `restic check` ani `pgbackrest verify` ji nenahrazují | oddělená od kontrol repository |
| Skutečná obnova celého Restic snapshotu | neprovedená | otevřená |

Starší snapshot `6ed56e7ca14702e44cac0d1483ef29e4a27ef5c39e7d186824264882dc5ba951` zůstává evidovaný. Byl částečný kvůli oprávněním.

Novější snapshot `b482eacc955644452a2b35200bc22b5257eec36e0432ad6a687400d95c90f015` vznikl po opravě přístupu backup kontejneru ke skupině GID 999. Obsahuje kompletní složku pgBackRest backupu `20261220-120257F`, `backup.info`, `backup.info.copy`, `backup.history`, logický dump `sjv-20261220T110304Z.dump` a manifest. Přítomnost těchto souborů ve snapshotu **není** ověřená obnova celého Restic snapshotu.

N2 zůstává samostatným úspěšným testem lokální pgBackRest obnovy a logického dumpu: run_id `20261220T132156Z-368518`, backup_label `20261220-120257F`, **HOTOVO · PROVOZNĚ OVĚŘENO NA TESTOVACÍM VPS**.

Tehdy otevřené: skutečná obnova celého Restic snapshotu do izolovaného prostředí, PITR na konkrétní zvolený čas, obnova ze vzdálené kopie na domácím PC, produkční restore runbook a produkční `restore.sh`, dokončení etapy A, nasazení collectoru a provozní ESP32 E2E.

## Evidence 2026-12-20 — testovací data se do produkce nepřenášejí

Výslovné rozhodnutí 20. 12. 2026: data vzniklá v etapě A na testovacím VPS jsou výhradně testovací data. Testovací databáze a její obsah se do produkce nepřenášejí. Testovací telegramy, odečty, historie, identifikátory a záznamy se nestávají produkční historií. Produkční VPS dostane vlastní novou instalaci a prázdnou produkční databázi inicializovanou projektovými migracemi. Produkční sběr začne až po samostatném schválení etapy C.

Historické znění R42 z 19. 12. 2026 zůstává dohledatelné. Požadavek přenosu testovací databázové historie je nahrazený. R39, PostgreSQL jako zdroj pravdy, ochrana produkční historie, migrace, zálohy produkční databáze, samostatné produkční secrets a zákaz souběžného produkčního sběru zůstávají. R33 a termín 1. 1. 2027 se tímto rozhodnutím nemění. Vztah termínu R33 k dokončení etap A a B zůstává otevřený.

Etapy A–D tím nejsou dokončené. Čistá produkční instalace nezačala. Detail: [decisions.md](decisions.md#doplnění-20-12-2026-testovací-data-se-do-produkce-nepřenášejí).

## Evidence 2026-12-20 — audit N2 a provozní zálohy

Tento zápis zůstává evidencí po statickém auditu N2 a po doložení provozních záloh 20. 12. 2026, před restore testem. Pozdější úspěšný N2 restore je v evidenci výše. Pozdější kontroly integrity a novější Restic snapshot jsou v evidenci kontrol integrity výše. Testy, Docker ani VPS tento zápis nespouštěl. Podklady převzal z doložení a ze statického auditu kódu.

Rozlišení:

1. Lokální příprava zálohy vytváří jen `scripts/backup.sh`: pgBackRest backup, PostgreSQL dump a recovery soubory.
2. Denní Restic snapshot vytváří jen kontejner `sjv-backup`.
3. `backup-last-restic.json` scheduler neaktualizuje. Prázdné `restic_finished_at` není důkaz selhání ani úspěchu denního Resticu.
4. `sjv-backup-last-restorable.json` potvrzuje základní kontrolu snapshotu, nikoli ověřenou obnovitelnost.
5. V okamžiku tohoto auditu skutečná obnova dosud neproběhla a byla nutná pro dokončení N2. Pozdější N2 restore je v evidenci výše.

Provozní doložení testovacího VPS 20. 12. 2026:

- `backup.sh run` dokončil pgBackRest full backup, dump a recovery soubory.
- Příprava `20261220T065832Z-3913888-20855`.
- Label `20261220-075833F`, dump `sjv-20261220T065837Z.dump`.
- Denní snapshot `6ed56e7ca14702e44cac0d1483ef29e4a27ef5c39e7d186824264882dc5ba951`.
- `sjv-backup-last-restorable.json` má `status: ok` a stejné preparation ID.
- `backup-last-restic.json` zůstalo `{"restic_finished_at":""}`, v souladu se statickým auditem.
- Po opravě přístupu přes `group_add: "999"` scheduler hlásí denní zálohu `status: ok`.

V okamžiku tohoto auditu zůstávalo pro dokončení N2 otevřené: ověření konkrétního pgBackRest backupu a WAL ve snapshotu, `restic check`, `pgbackrest verify`, testovací obnova do samostatného PostgreSQL clusteru, obnova logického dumpu, recovery/PITR a provozní restore runbook se skripty. Obnovitelnost tehdy nebyla ověřená. Pozdější stav N2, `restic check` a `pgbackrest verify` je v evidencích výše. Tehdy zůstávaly otevřené i obnova celého Restic snapshotu, PITR, vzdálená obnova a produkční restore runbook.

Detail: [backup-strategy.md](backup-strategy.md#provozní-evidence-20-12-2026) a [operations.md](operations.md#provozní-evidence-záloh-20-12-2026).

## Evidence 2026-12-20 — K1, zálohy a dlouhodobé etapy A–D

Tento zápis zůstává evidencí po doložení K1. Pozdější provozní zálohy jsou v evidenci auditu N2 výše. Pozdější úspěšný N2 restore je v evidenci N2 restore testu výše. Pozdější kontroly integrity a novější Restic snapshot jsou v evidenci kontrol integrity výše. Testy tento zápis nespouštěl.

| Položka | Stav 20. 12. 2026 |
| --- | --- |
| **E3** Application ACK publish | **IMPLEMENTOVÁNO · IZOLOVANĚ OTESTOVÁNO** 20. 12. 2026 · **NENASAZENO · PROVOZNĚ NEOVĚŘENO** |
| **K1** migrace testovací PostgreSQL | úspěšně dokončená na Alembic revision `0031_ingest_rejections_mqtt_delivery` |
| Databáze `sjv` | **91** uživatelských tabulek |
| PostgreSQL | **running**, **healthy** |
| pgBackRest stanza `sjv` | vytvořená a kontrola úspěšná |
| WAL archivace | úspěšná |
| Lokální příprava zálohy | **provozně doložená** 20. 12. 2026: `20261220T065832Z-3913888-20855` |
| Restic záloha a skutečný obsah | v okamžiku K1 denní snapshot a základní kontrola cest přípravy **doložené**; přítomnost konkrétního pgBackRest backupu a WAL ve snapshotu **není ověřená**. Pozdější novější snapshot je v evidenci kontrol integrity výše |
| pgBackRest full backup | **doložený** `20261220-075833F`. Stanza a WAL archivace samy full backup nenahrazují |
| Retenční politika | definovaná v dokumentaci; provozní expire / prune **neověřené** |
| Kontrola integrity záloh | v okamžiku K1 **není doložená** (`restic check`, `pgbackrest verify`). Pozdější stav je v evidenci kontrol integrity výše |
| Ověřená obnova databáze | v okamžiku K1 **není doložená**. Pozdější N2 restore je v evidenci výše |
| Postup obnovy po výpadku | izolovaný pgBackRest postup z 20. 11. 2026 zůstává historií; provozní restore runbook a skripty **nejsou** |
| **N2** | v okamžiku K1 **OPEN**. Pozdější stav je v evidenci N2 restore testu výše |
| Collector | **NENASAZENO · PROVOZNĚ NEOVĚŘENO** |
| Provozní E2E celého sběrového řetězce | **PROVOZNĚ NEOVĚŘENO** |
| Etapa A | probíhá; **není dokončená** |
| Etapa B čistá instalace | **NEPROVEDENO** |
| Etapa C produkční nasazení | **NEPROVEDENO**; produkční VPS neidentifikované |
| Etapa D vývoj na testu po produkci | **NEZAČALO**; produkční přechod ještě nenastal |

Úspěšné vytvoření stanza a archivace WAL **neznamená**, že existuje plná záloha nebo že je ověřená obnova. Doložený full backup, dump a denní snapshot **neznamenají** ověřenou obnovitelnost. Izolovaný PASS **není** provozní ověření celého sběrového řetězce.

Dlouhodobý postup je [R42 a etapy A–D](decisions.md#doplnění-20-12-2026-dlouhodobé-etapy-ad). Historické interní etapy z 15. 12. 2026 níže mají jiný význam.

## Evidence 2026-12-20 — E3 Application ACK publish

Tento zápis je historická evidence E3 z 20. 12. 2026. Tento dokumentační audit testy nespouštěl. Výsledky přebírá doložený izolovaný VPS harness z 20. 12. 2026. Izolovaný PASS není provozní ověření ani nasazení.

| Položka | Stav 20. 12. 2026 |
| --- | --- |
| **E3** Application ACK publish | **IMPLEMENTOVÁNO · IZOLOVANĚ OTESTOVÁNO · NENASAZENO · PROVOZNĚ NEOVĚŘENO** |
| Topic / QoS / retain | `sjv/v1/dev/{device}/ack`, QoS 1, retain false |
| Okamžik publish | až po úspěšné TX2 všech položek doručení; payload z existujícího `ApplicationAck.to_wire()` |
| None ACK / výjimka TX2 / neúplná TX2 | Application ACK se nepublikuje |
| R7 all-reject | historický stav 20. 12. 2026: PUBACK zůstal zadržený a Application ACK se nepublikoval. Aktuální pravidlo v pracovním stromu je jiné: Application ACK `unknown_meter` se publikuje a PUBACK následuje až po potvrzení této publikace |
| Pre-TX1 rejection | Application ACK se nepublikuje |
| `crc_error` | interně zůstává `crc_error`; Application ACK používá `invalid` |
| Opakované doručení | ACK používá původní `keys.outcome` |
| Radio dedup | stejný rámec a nový `msg_key` → ACK `duplicate` |
| Mixed batch | ACK obsahuje `unknown_meter` |
| Selhání publish | TX2 zůstává committed |
| FAIL_CLOSED | TX2 zůstává; Application ACK se pokusí publikovat jen pokud MQTT umožňuje |
| Recovery ACK | není součástí E3 |
| Oprava fixture | pouze `app/backend/tests/mqtt_collector_tests.py`; MQTT `msg_key` se lišil, rádiový `frame_hash` byl stejný; produkční deduplikace se neměnila |
| VPS harness 20. 12. 2026 | PASS E3 scénáře v seznamu session-log; PASS `mqtt_collector_tests`; PASS `isolated-mqtt-collector-test` |
| Collector v Compose / `deploy.sh` | **NENASAZENO** |
| Provozní E2E na skutečných zařízeních | **PROVOZNĚ NEOVĚŘENO** |
| Produkční nasazení | **NE** |

Kód E3: `9844441` (`colector`). Oprava fixture: `97838fd` (`oprava`). Historický zápis 20. 12. 2026: collector zůstával mimo `compose.yml` a `deploy.sh`. Pozdější checkout: `compose.yml` includuje `compose/60-collector.yml`; include neznamená spuštění. `deploy.sh` collector nespouští. Historický další krok po E3 byl E6/K1. Pozdější doložení N2 je v evidenci N2 restore testu výše. N1 diagnostika je doložená 15. 12. 2026.

## Evidence 2026-12-19 — R42 testovací VPS a produkční přenos

Historické architektonické rozhodnutí [R42](decisions.md) z 19. 12. 2026: tehdejší VPS `sjv-monitoring` bylo označeno jako **vývojové a testovací** prostředí, ne cílový produkční server. Aktuální práce k 31. 12. 2026 probíhá na produkčním VPS. Hostname `sjv-monitoring` sám o sobě prostředí neurčuje.

| Položka | Stav |
| --- | --- |
| **R42** zápis rozhodnutí | **HOTOVO v dokumentaci** |
| Sběrná část ověřená na testovacím VPS | **ČÁSTEČNĚ / nekompletní**. Historické izolované testy schématu 19. 12. 2026 byly na headu `0031`. Historické izolované ověření headu `0032_building_entrances` je 22. 12. 2026. E3 Application ACK publish je IZOLOVANĚ OVĚŘENO 20. 12. 2026. K1 testovací PostgreSQL, migrace `0031`, 91 uživatelských tabulek, healthy PostgreSQL, stanza `sjv` a WAL archivace jsou doložené 20. 12. 2026. Lokální příprava, full backup a denní snapshot jsou doložené 20. 12. 2026. N2 restore test 20. 12. 2026 je PROVOZNĚ OVĚŘENO NA TESTOVACÍM VPS. `restic check` a `pgbackrest verify` jsou 20. 12. 2026 **PROVOZNĚ OVĚŘENO** |
| Produkční VPS identifikované a založené | **NE** |
| Řízený přenos dat test → produkce | historický požadavek R42 z 19. 12. 2026; **nahrazený** 20. 12. 2026. Testovací data se do produkce nepřenášejí |
| Produkční secrets / účty / zálohy / monitoring | **NEZALOŽENO** |
| Souběžný produkční sběr na testu po přechodu | zakázán R42; přechod ještě nenastal |
| R7, R31, R39, R41, MQTT kontrakt, PostgreSQL zdroj pravdy | beze změny |

R42 samo o sobě neznamená produkční připravenost. Tabulka E2–E9 níže je historický záznam po E1. Pozdější stav E2.3, E2.4.2-B a E2.4.2-C je v evidenci 19. 12. 2026 níže.

Termín ostrého sběru **1. 1. 2027** z R33 a [implementation-plan.md](implementation-plan.md) se tímto zápisem **nemění**. Jeho vztah k dokončení etap A a B vyžaduje **samostatné rozhodnutí**.

## Evidence 2026-12-19 — E1 Application ACK `crc_error`

Statický předprodukční audit po migraci 0030 (19. 12. 2026) označil mapování interního `crc_error` na Application ACK jako blokující nález K2. E1 ten nález v kódu uzavírá schváleným mapováním na existující wire literál `invalid`.

| Položka | Stav |
| --- | --- |
| **E1** mapování ACK `crc_error` → `invalid` | **HOTOVO · OTESTOVÁNO** (izolovaný test 19. 12. 2026 na `sjv` a `sjv_repeat`) |
| Interní `ingest_receipts.status` | zůstává `crc_error` |
| Interní R20 `ingest_message_keys.outcome` | zůstává `crc_error` |
| Wire Application ACK | `invalid`; `crc_error` není ACK literál |
| Opakované doručení | otestováno |
| Raw telegram / decode queue / keeper při vadném CRC | nevznikají |
| MQTT envelope, topic, `v`, firmware, SQL, migrace | beze změny |
| MQTT collector | historický stav po E1: **není hotový**. Pozdější stav je v evidenci VPS testů 19. 12. 2026 níže |
| Application ACK publish | historický stav po E1: **není hotový**. Pozdější stav je v evidenci 20. 12. 2026 výše |
| Provozní E2E ESP → MQTT → TX1/TX2 → ACK | **není hotové / NEOVĚŘENO** |

Izolovaný test E1 ověřil jen mapování ACK u `crc_error`. Celý sběrný řetězec tehdy **nebyl** funkční. Projekt **nebyl** připravený na ostrý sběr. Ověřená obnova a řízený migrační postup tehdy zůstávaly otevřené. Historický text E1 o chybějícím collectoru a ACK publish popisuje stav po E1. Pozdější E3 stav je v evidenci 20. 12. 2026 výše.

Navazující etapy po E1 — historický záznam stavu bezprostředně po E1:

| Etapa | Obsah | Stav |
| --- | --- | --- |
| **E2** | MQTT collector runtime + Hop B `manual_ack` po TX1 | historicky nezačato po E1; pozdější stav je v evidenci VPS testů 19. 12. 2026 níže |
| **E3** | Application ACK publish po TX2 | historicky nezačato po E1; pozdější stav je v evidenci 20. 12. 2026 výše |
| **E4** | Decode worker, zápis odečtů, enqueue denní close | nezačato |
| **E5** | Ověřená záloha a obnova před produkční migrací | nezačato |
| **E6** | Řízený start PostgreSQL a produkční migrační obal (historický head 0030 v tomto záznamu po E1) | nezačato |
| **E7** | Provozní maintenance: partitions, retence, keeper 36 m | nezačato |
| **E8** | Heartbeat epocha `device_boots`, recovery worker, close scheduler | nezačato |
| **E9** | Provozní E2E T3S3 → MQTT → DB → ACK | nezačato |

Historický text po E1: MQTT collector, ACK publish a provozní E2E tehdy dál chyběly. E1 samo collector nespouští. Pozdější stav collectoru je v evidenci VPS testů 19. 12. 2026 níže. Pozdější stav E3 je v evidenci 20. 12. 2026 výše.

## Evidence 2026-12-19 — VPS testy: `test.sh`, izolované schéma a MQTT collector

Tento zápis je evidence doložených běhů na VPS 19. 12. 2026. Tento dokumentační audit testy nespouštěl. Unit, izolovaný integrační test a provozní ověření se zde rozlišují. Pozdější stav E3 je v evidenci 20. 12. 2026 výše.

| Běh | Příkaz / rozsah | Výsledek 19. 12. 2026 | Co tím **není** ověřeno |
| --- | --- | --- | --- |
| Kompletní `./scripts/test.sh` | unit a statické testy; recovery, ACK sweep a meter-key v dočasném `Dockerfile.test` image; ingest kontrakt hostitelským `python3` | **1017 passed, 0 failed, 1 skipped**. ShellCheck: 49 souborů, bez nálezů. Produkční kontejnery, databáze a `/docker-data` nebyly dotčeny | provozní nasazení, E2E, záloha |
| `isolated-mqtt-collector-test.sh` | disposable PostgreSQL + Mosquitto, `alembic upgrade head`, `mqtt_collector_tests.py` včetně P6 restartu brokeru | harness úspěšně dokončen. **P1–P10 PASS. R7 PASS. P10** souběžné zpracování obou doručení PASS. Ověřeno chování při výpadku DB, restartu brokeru a opakovaném doručení | nasazení collectoru, živý broker `sjv-mosquitto`, ESP. ACK publish tehdy ještě nebyl součástí tohoto běhu; E3 je v evidenci 20. 12. 2026 |
| `isolated-schema-test.sh` | dvě prázdné databáze `sjv` a `sjv_repeat`; migrace a integrace | historický PASS 19. 12. 2026 na headu `0031_ingest_rejections_mqtt_delivery`. Historické izolované doložení 22. 12. 2026 je na headu `0032_building_entrances` | provozní PostgreSQL, produkční migrace, `maintenance.sh`, provozní registrace, decode worker, collector, E2E s ESP32 |

Historická tabulka E2–E9 výše zůstává záznamem po E1. První MQTT běh skončil při migraci 0007; to zůstává historií. Oprava `CREATE OR REPLACE FUNCTION` v `0007_post.sql` je po opakovaném úspěšném MQTT harnessu ověřená izolovaným testem.

| Položka | Stav 19. 12. 2026 |
| --- | --- |
| **E2.3** MQTT rejection writer | **IMPLEMENTOVÁNO · IZOLOVANĚ OTESTOVÁNO**. Není NASAZENO jako součást provozního collectoru. Historická chyba `pg_sequences.is_called` zůstává níže |
| **E2.4.2-B** MQTT collector | **IMPLEMENTOVÁNO · IZOLOVANĚ OTESTOVÁNO · NENASAZENO · PROVOZNĚ NEOVĚŘENO** |
| **E2.4.2-C** oprava MQTT collector | **IMPLEMENTOVÁNO · IZOLOVANĚ OTESTOVÁNO · NENASAZENO · PROVOZNĚ NEOVĚŘENO** |
| Migrace 0031 | **IMPLEMENTOVÁNO · IZOLOVANĚ OVĚŘENO** na tehdejším headu. Historický stav 19. 12. 2026: provozní PostgreSQL tehdy nenasazené. K1 evidence 20. 12. 2026: testovací PostgreSQL migrovaná na `0031_ingest_rejections_mqtt_delivery` |
| Migrace 0032 | **IMPLEMENTOVÁNO · IZOLOVANĚ OVĚŘENO** 22. 12. 2026. Mapování bytů není běžná aplikační funkce |
| MQTT collector | zdroj `app/backend/sjv_collector`; `compose.yml` includuje `compose/60-collector.yml`; `deploy.sh` collector nespouští. **NENASAZENO · PROVOZNĚ NEOVĚŘENO** |
| Application ACK / **E3** | stav 19. 12. 2026: collector ACK **sestaví** a **nepublikuje**. Pozdější stav E3 je v evidenci 20. 12. 2026 výše |
| Provozní E2E ESP → MQTT → TX1/TX2 → ACK | **PROVOZNĚ NEOVĚŘENO** |

## Evidence 2026-12-19 — E2.3, E2.4.2-B / E2.4.2-C a první izolovaný MQTT běh (historie)

Tento zápis je historický stav před opakovanými VPS běhy. E2.3, E2.4.2-B a E2.4.2-C zůstávají oddělené etapy. Chyba `pg_sequences.is_called` patří k E2.3. Chyba migrace 0007 `DuplicateFunction` patří k prvnímu izolovanému MQTT běhu E2.4.2-C. Pozdější ověření je v evidenci VPS testů 19. 12. 2026 výše.

| Položka | Stav v této historické evidenci |
| --- | --- |
| **E2.3** MQTT rejection writer | **IMPLEMENTOVÁNO · TESTY PŘIPRAVENY · OPRAVA E2.3.9 NEOVĚŘENA**. Isolated běh skončil chybou identity sequence (`pg_sequences.is_called`) |
| **E2.4.2-B** MQTT collector | **IMPLEMENTOVÁNO · TESTY PŘIPRAVENY · NEOVĚŘENO** |
| **E2.4.2-C** oprava MQTT collector | **IMPLEMENTOVÁNO · TESTY PŘIPRAVENY · NEOVĚŘENO** |
| Migrace 0031 | v této historické evidenci **HOTOVO · OVĚŘENO IZOLOVANÝMI TESTY**; tehdejší Alembic head |
| Testy ve zdrojovém kódu | unit `test_collector.py` a isolated `mqtt_collector_tests.py` jsou připravené |
| Spuštění harnessu na VPS | první běh `isolated-mqtt-collector-test.sh` proběhl |
| Úspěšný průchod migrací | v tom běhu **ne**; skončil během Alembic 0007 |
| MQTT testy collectoru | v tom běhu **nedoběhly** |
| Ověření etapy | v tom okamžiku žádná z etap B ani C nebyla ověřená |
| Příčina prvního MQTT běhu | duplicitní `CREATE FUNCTION pg_temp.sjv_ensure_check()`; funkce už existovala z migrace 0006 ve stejném sezení |
| Oprava v kódu | `0007_post.sql` používá `CREATE OR REPLACE FUNCTION` |
| Ověření opravy 0007 | v této historické evidenci opakovaný běh na VPS ještě nebyl doložen |
| MQTT collector ve zdrojovém kódu | implementováno v `app/backend/sjv_collector`; testy tehdy neověřené |
| MQTT collector v provozu | nenasazený; `compose.yml` ho neincluduje a `deploy.sh` ho nespouští |
| **E3** Application ACK publish | nezačato |

---

Datum historické kontroly: 2026-12-16 (K2 Dynsec po R40; R31 v historii). Tehdejší head, tabulka komponent, otevřené problémy a nejbližší úkoly níže zůstávají historickým záznamem této kontroly.
Git `main` tehdy: `2cb40a2` (R40). R31 migrace `0012`–`0018` jsou v commit `f792256` (předek R40).
VPS provoz k 16. 12. 2026: produkční PG/migrace **neběží**; izolované IT jen v disposable cestě.

Související: [data-contract.md](data-contract.md) · [implementation-status.md](implementation-status.md) · [next-steps.md](next-steps.md) · [data-model-r39-implementation-plan.md](data-model-r39-implementation-plan.md) · [operations.md](operations.md) · [troubleshooting.md](troubleshooting.md) · [session-log.md](session-log.md) · [INSTALLATION.md](../INSTALLATION.md) · [decisions.md](decisions.md)

## Účel

Informační systém SJV: sběr Wireless M-Bus odečtů (ESP32 a další koncentrátory), dlouhodobé uložení v PostgreSQL, aplikace pro členy a správu, zálohy. Stack běží jako Docker Compose v Incus kontejneru s daty na `/docker-data`. Aktuální práce probíhá na produkčním VPS. Hostname `sjv-monitoring` sám o sobě prostředí neurčuje. Historické rozhodnutí R42 popisovalo tehdejší testovací prostředí.

## Aktuální fáze

**B2** — v repozitáři existuje implementace lokální přípravy záloh (`scripts/backup.sh`) a trvalého Restic plánovače (`sjv-backup`).
To **neznamená** provozně dokončené zálohování:

- historický report 2. 12. 2026: selhání denního Resticu, 0 souborů; stav k 15. 12. 2026 bez nového provozního důkazu;
- doložení 20. 12. 2026: lokální příprava, full backup `20261220-075833F`, starší částečný snapshot `6ed56e7ca14702e44cac0d1483ef29e4a27ef5c39e7d186824264882dc5ba951` a novější snapshot `b482eacc955644452a2b35200bc22b5257eec36e0432ad6a687400d95c90f015` po opravě GID 999;
- `restic check` a `pgbackrest --stanza=sjv --repo=1 verify` 20. 12. 2026: **PROVOZNĚ OVĚŘENO**. To není obnova celého Restic snapshotu;
- N2 restore test 20. 12. 2026: **HOTOVO · PROVOZNĚ OVĚŘENO NA TESTOVACÍM VPS**, run_id `20261220T132156Z-368518`, backup_label `20261220-120257F`. To není obnova celého Restic snapshotu ani dokončení celé zálohovací strategie. Detail je v evidenci N2 restore testu a v evidenci kontrol integrity výše.

**B1b** = historický Traefik/CrowdSec základ (jen historie, ne popis „teď“).

Cílová databáze: **PostgreSQL 19.0** (R33). Rozhodnutí č. 1 (PostgreSQL 18.x) je historický záznam; data na 18 nevznikla.
Alembic head v této historické kontrole 16. 12. 2026: **`0018_close_meter_day_select`** (řetěz `0001`…`0018`; R39 M1–M3 + R31 B1–B4 + M3 SELECT grant). Historická kotva před R31: `d6b219b` / `0011`.

**R39 (závazné):** data jsou nejcennější aktivum; PostgreSQL = dlouhodobý zdroj pravdy nezávislý na transportu/UI; denní historie pro web (poslední platná / převzatá, bez hodin); **schválená** retence wM-Bus telegramů = **poslední za kalendářní den / 36 měsíců** (keeper); odečty, denní historie a R31 instalace/výměny/ověření = **trvale**. SQL zatím drží starší 24m větev unikátů v `raw_telegrams` — to je **nesoulad kódu**, ne schválená politika (sladění = M4). Dvě záložní umístění (VPS + PC rest-server).
Trvalá reference: [data-contract.md](data-contract.md) · rozhodnutí: [decisions.md](decisions.md) · implementační plán: [data-model-r39-implementation-plan.md](data-model-r39-implementation-plan.md) · R31 návrh: [database-design.md](database-design.md).

### R39 schema etapy (kód)

| Etapa | Stav | Důkaz |
| --- | --- | --- |
| **M1** `meter_daily_values` + integritní trigger (0008) | HOTOVO v kódu | migrace + IT suite v repo |
| **M1b** fronta + enqueue (0009); Q12 strategie B | HOTOVO v kódu | migrace + IT souběhu v repo |
| **M2** `raw_telegram_daily` (0010) | HOTOVO v kódu · commit `867b17a` | migrace + IT v repo |
| **Q11** COMMIT per meter (varianta A) | **schváleno** 2026-12-03 | [decisions.md](decisions.md) |
| **M3** `sjv_close_meter_day` + queue consumer (0011) | **HOTOVO v kódu** · commit `d6b219b` | migrace + `meter_daily_close_tests.py` |
| **R31** buildings…registry (`0012`–`0017`) | **HOTOVO** · commit `f792256` | migrace + `r31_meter_registry_tests.py` |
| **M3 SELECT grant** (`0018`) | **HOTOVO** · commit `f792256` | `sjv_maintenance` SELECT pro `sjv_close_meter_day` |
| **Kompletní izolované PG IT** (head 0018) | historický běh / viz session-log | Disposable Docker na `sjv-monitoring` (`/tmp/sjv-r31-itest`); produkční PG nedotčen. Historické izolované IT head `0031` je níže. Historické izolované ověření 22. 12. 2026 je head `0032` |
| Writer reading→enqueue | **nezačato** (mimo M3) | — |
| **M4** 36m retence keepra | SQL funkce existuje; provozní scheduler chybí | `sjv_retain_raw_telegram_daily` v `0021`. Unikátní raw telegramy dál 24m |
| Izolované PG IT head `0031` | **historicky OTESTOVÁNO 19. 12. 2026** na `sjv` a `sjv_repeat` | `isolated-schema-test.sh`; provozní PG tím nenasazené. Historické izolované doložení 22. 12. 2026 je head `0032` |

## Hardware a firmware (stav k 15. 12. 2026)

Zdroj: hlášení správce. Tento audit hardware **fyzicky neověřoval**.

| Položka | Stav | Poznámka |
| --- | --- | --- |
| LILYGO T-ETH-Elite | zprovozněný (report) | cílový MCU |
| LILYGO T-A7670E (LTE) | zprovozněný (report) | Ethernet + LTE konektivita funkční |
| LoRa Shield SX1262 868 MHz (T-ETH-Elite) | objednaný, nedodaný | neblokuje serverovou práci |
| LilyGO T3S3 + SX1262 | referenční přijímač (report) | firmware upraven: předává telegramy **se zachovaným CRC** |
| Publikace telegramů s CRC pro server | úspěšná (report 15. 12. 2026) | serverová část (broker/collector/DB) ještě neběží |
| Měřidlo `04806798` | telegram zachycen 15. 12. 2026 ~11:15 | jeden záchyt ≠ stabilní provoz; sledovat dál |
| AES klíče vodoměrů | k dispozici u správce | **ne** v Gitu; chybí bezpečný import |
| AES klíče měřičů tepla | chybí | evidence bez klíče; ingest raw bez dešifrování |
| Firmware v tomto repozitáři | **není** | jen docs; úpravy T3S3 jsou mimo repo |

Priorita práce: **server** (zálohy → PG → registr měřidel → Mosquitto → collector → E2E z T3S3). Nepřepínat na vývoj přijímače/LTE bez konkrétní překážky.

## Architektura (stručně)

- Návrh v checkoutu: pět Docker sítí `sjv-proxy`, `sjv-internal`, `sjv-mqtt`, `sjv-egress`, `sjv-mqtt-admin`. `sjv-mqtt-admin` je interní síť pro správu ESP MQTT účtů. Provozní stav VPS k 20. 12. 2026 tuto síť ani izolaci správního procesu neověřuje.
- Edge: Traefik (file provider, bez `docker.sock`) + CrowdSec.
- Data: PostgreSQL 19.0 + pgBackRest 2.60.1 — Compose ano; **`deploy.sh` nespouští**. Doložení 20. 12. 2026: na testovacím VPS **running**, **healthy**; živá migrace tehdy `0031`; stanza `sjv` a WAL archivace úspěšné; lokální příprava a full backup doložené. `pgbackrest --stanza=sjv --repo=1 verify` je **PROVOZNĚ OVĚŘENO**. N2 restore test doložil fyzickou obnovu, `pg_amcheck` a logickou obnovu dumpu. Při tom běhu měl živý cluster 92 uživatelských tabulek. Obnova celého Restic snapshotu doložená není. V repozitáři je i `scripts/restore-snapshot-test.sh`; doložený PASS tohoto skriptu v aktuální evidenci není.
- MQTT: Mosquitto 2.1.2 Alpine — Compose + conf + dynsec; **`deploy.sh` nespouští**; K3 interní healthy; **K4** veřejný TLS/Dynsec healthcheck OTESTOVÁNO (`sjv-mqtt.serveftp.org:8883`).
- Aktuální runtime `MQTT_HOSTNAME=sjv-mqtt.serveftp.org` → `45.83.105.123` (historické `mqtt.sjv.serveftp.org` se nepřekládá). Hostname `sjv-monitoring` sám o sobě prostředí neurčuje. Runtime na VPS: hodnota nastavena (K4.3). Izolované MQTT testy collectoru 19. 12. 2026 prošly. Dne 28. 12. 2026 collector na historickém testovacím VPS běžel a v logu byly izolované zprávy z `esp32-test`. Dne 31. 12. 2026 collector na produkčním VPS zpracoval zprávy z `esp32-test`, dokončil TX1 a TX2 a publikoval Application ACK. SQL kontrola doložila 2 699 uložených telegramů z 90 různých měřidel. Aktuální stav běžícího collectoru zůstává samostatně ověřitelný stav. Kompletní dekódování telegramů zůstává neimplementované.
- Záloha A (VPS): `/docker-zaloha/backups/infrastructure-sjv` — příprava + pgBackRest. `/docker-zaloha` je samostatný Incus storage volume.
  Záloha B (PC): Restic → `rest-server` na `domaPcServer` (návrh E5/E6).
  Doložení 20. 12. 2026: starší částečný snapshot `6ed56e7ca14702e44cac0d1483ef29e4a27ef5c39e7d186824264882dc5ba951` a novější snapshot `b482eacc955644452a2b35200bc22b5257eec36e0432ad6a687400d95c90f015` s kompletní složkou backupu `20261220-120257F`. `restic check` je **PROVOZNĚ OVĚŘENO**, 1116/1116 snapshotů. N2 restore test ověřil lokální pgBackRest obnovu a logický dump. **Snapshot ≠ úspěšná záloha; `last-restorable` ≠ ověřená obnovitelnost; `restic check` ≠ obnova; N2 ≠ obnova celého Restic snapshotu.**
- Aplikace: zdroj `app/backend` (ingest, klíče, Alembic, `sjv_collector`); collector je ve zdrojovém kódu, izolované MQTT testy 19. 12. 2026 prošly. Dne 28. 12. 2026 byl na testovacím VPS nasazený s `COLLECTOR_QUEUE_SIZE=64`. Dne 31. 12. 2026 collector na produkčním VPS zpracoval zprávy z `esp32-test`, dokončil TX1 a TX2 a publikoval Application ACK. `compose.yml` includuje `compose/60-collector.yml`. Include neznamená spuštění. `deploy.sh` collector nespouští. Diagnostický checkout `sjv-mqtt` neznamená nasazení collectoru. Aktuální stav běžícího collectoru zůstává samostatně ověřitelný stav. Backend a web v Compose provozu nejsou. Decode worker jako runtime proces chybí. Ukládání dekódovaných odečtů a Sontex HCA zůstává neimplementované. Základní wmbusmeters 3.1.1 je laboratorně ověřený. Dne 31. 12. 2026 byl vlastní image sestaven na aktuálním produkčním VPS. Samostatný test image zatím neprošel kvůli `set_date` / `BAD_RULE_SET_DAY(...)`. Hexadecimální mapa `SET_DAY` je NEOVĚŘENO. Dekódovací provoz není nasazený. Samotná image není funkční integrační pipeline. Viz [wmbusmeters-sontex.md](wmbusmeters-sontex.md).
- Git remote v tomto checkoutu: `origin` `git@github.com:gregorku/Infrastructure-sjv.git`.

Detail: [architecture.md](architecture.md).

## Pravidla pro pokračování práce

1. Před změnou ověř Git stav (`git status`, `git log -1`) a otevři relevantní zdrojové soubory — ne jen dokumentaci.
2. Při pokračování rozpracovaného úkolu načti související záznam v [session-log.md](session-log.md) a znovu ověř aktuální zdrojové soubory v checkoutu.
3. **Před návrhem nebo změnou hardware, firmware, transportu, backendu, databáze či webového rozhraní načti [data-contract.md](data-contract.md) a ověř, že změna zachovává společný datový kontrakt a dlouhodobou použitelnost historických dat.** Změna kontraktu vyžaduje výslovné architektonické rozhodnutí a aktualizaci související dokumentace.
4. Nezaměňuj plánovanou funkčnost za implementovanou; Compose definice ≠ běžící služba; B2 ≠ ověřený provozní denní Restic.
5. Uváděj skutečné výsledky testů včetně **data**, příkazu a rozsahu (passed/failed/skipped).
6. Po významném úkolu aktualizuj `project-state.md`, `implementation-status.md` a `session-log.md`.
7. Neprováděj změny infrastruktury aktuálního VPS (`/docker-data`, živé kontejnery) bez výslovného zadání. Aktuální práce probíhá na produkčním VPS. Hostname `sjv-monitoring` sám o sobě prostředí neurčuje.
8. Zachovávej [decisions.md](decisions.md) a [data-contract.md](data-contract.md); změny kontraktu jen se zápisem rozhodnutí.
9. Stavy **IMPLEMENTOVÁNO / NEIMPLEMENTOVÁNO / IZOLOVANĚ OVĚŘENO / PROVOZNĚ OVĚŘENO / NASAZENO / NEOVĚŘENO** používej jen s důkazem. Existence kódu nebo testovacího souboru není důkaz úspěšného testu. Izolovaný PASS není provozní ověření ani nasazení.
10. Po každé nové Alembic migraci nebo změně PG pinu ověř, že dokumentace uvádí stejný head a PG 19 (R33) — viz trvalé pravidlo u dokončeného K3 v [next-steps.md](next-steps.md).
11. Pracovní postup: ChatGPT analyzuje, navrhuje změny a kontroluje výsledky. Cursor na notebooku upravuje zdrojové soubory a dokumentaci a testy nespouští. Notebook kontroluje diff a Git stav. Testy a integrační ověření se spouštějí na VPS. Commit a push až po kontrole a výslovném schválení.

## Stav komponent (souhrn, historický záznam kontroly 16. 12. 2026)

| Komponenta | Stav | Důkaz / poznámka |
| --- | --- | --- |
| Traefik + CrowdSec (kód, Compose, skripty) | HOTOVO | Soubory v repo |
| Traefik + CrowdSec (offline testy) | OTESTOVÁNO | `test.sh` 2026-12-02 |
| Traefik + CrowdSec + `sjv-backup` na VPS | NASAZENO · Traefik po K4.4 **healthy** | Report + K4.4 restart Traefik; Dockge mimo deploy scope |
| `deploy.sh` start seznam | HOTOVO | Kód: `up -d traefik crowdsec sjv-backup` |
| `sjv-backup` image + plánovač (kód) | HOTOVO | `backup/`, Compose |
| `sjv-backup` offline logika | OTESTOVÁNO | `test.sh` backup sekce 2026-12-02 |
| Denní Restic na VPS (umístění A→B) | NEOVĚŘENO / report SELHÁNÍ | 0 souborů (2. 12.); healthy ≠ úspěšná záloha |
| Lokální backup strom VPS | PŘIPRAVENO (layout/kód) | Cesta doložena; provozní úspěch ne |
| Vzdálený rest-server na PC | PŘIPRAVENO (návrh E5/E6) · provoz NEOVĚŘENO | LAN IP/porty k doplnění |
| Obnova ze zálohy (VPS i PC) | NEOVĚŘENO provozně | Izolovaný pgBackRest 20. 11. 2026 mimo produkci |
| `app-kek` záloha/obnova | PŘIPRAVENO v kódu | `backup.sh` kopíruje existující 32 B soubor; bez KEK nelze AES klíče měřidel |
| Denní historie M1/M1b/M3 (R39) | HOTOVO v kódu · commit `d6b219b` | close + consumer 0011; writer enqueue mimo M3 |
| Denní telegram keeper schema M2 | HOTOVO v kódu | `raw_telegram_daily`; výběr keepra + 36m retence = M4 |
| Retence telegramů R39 (36m / poslední za den) | ČÁSTEČNĚ | Schváleno 36m; M2 keeper ano; 36m procedura = M4; SQL `raw_telegrams` stále 24m (nesoulad) |
| `scripts/backup.sh` příprava (kód) | HOTOVO | Offline OTESTOVÁNO; VPS `current` chyběl dle reportu 2. 12. |
| `init-backup.sh` | HOTOVO | Oddělené od deploy; offline pokrytí |
| PostgreSQL Compose + Dockerfile | NASAZENO na testovacím VPS · **running · healthy** | Doložení 20. 12. 2026. `deploy.sh` PostgreSQL nespouští. Historický report 15. 12.: tehdy neběžel |
| Mosquitto + veřejný MQTT/TLS | NASAZENO · K4 healthcheck OTESTOVÁNO | Checkout: plain 1883, diagnostický publish `10.10.10.20:1883`, sítě `sjv-internal`/`sjv-mqtt-admin`/`sjv-mqtt`. Mosquitto není na `sjv-proxy`. Traefik `:8883`; TLS+Dynsec `sjv-healthcheck` OK; ESP/collector/E2E **ne**. Diagnostický účet, publikace přes `sjv-mqtt` a WireGuard DNAT tento zápis na VPS neověřoval |
| Alembic 0001–0018 + `sjv_ingest` / `sjv_keys` | HOTOVO · R31 v `f792256` | Head `0018_close_meter_day_select` |
| Ingest unit testy | OTESTOVÁNO | `test.sh` (static) 2026-12-03 |
| Izolovaný schema IT (head 0011) | NEOVĚŘENO | Harness + M3 suite připraveny; Docker chybí v tomto checkoutu |
| Registr měřidel / import AES | ČÁSTEČNĚ (historická tabulka 16. 12. 2026) | Schema + `meter_key.py` + `create-app-kek.sh`; **chybí** importní CLI/formát |
| MQTT collector runtime | historicky PLÁNOVÁNO (kontrola 16. 12. 2026) | Tehdy: knihovna ingest ano; `app/collector/` **neexistoval**. Pozdější stav je v evidenci 19. 12. 2026 výše |
| Backend HTTP / web | PLÁNOVÁNO | — |
| ESP32 firmware (v repo) | PLÁNOVÁNO | Jen docs; HW/T3S3 práce mimo repo |
| CI | PLÁNOVÁNO | — |

## Co je dokončeno (historický záznam kontroly 16. 12. 2026)

- Instalační řetězec: `init` → `update-env` → `check-env` → `create-dashboard-user` → `deploy` → `init-backup` → `post-deploy`.
- Tehdejší `./scripts/test.sh` (statika, env, skripty, Traefik/CrowdSec, dynsec, backup, ingest unit). Běh `test.sh` 19. 12. 2026 je v evidenci VPS testů výše; recovery/ACK sweep/meter-key tehdy ještě neběžely v dočasném Docker image.
- Harness `app/backend/tests/isolated-schema-test.sh` (vyžaduje Docker) včetně M3 suite.
- Dynsec bootstrap (M1.2b) a offline validace.
- M3 denní uzávěrka v kódu (commit `d6b219b`).
- Pravidla instalace programů do kontejnerů ([INSTALLATION.md](../INSTALLATION.md)).

## Co je otestováno (historický záznam 2026-12-03 / 2026-12-15)

Doložené testy 19. 12. 2026 jsou v evidenci VPS testů výše.

- **2026-12-03 (před/commit M3):** `./scripts/test.sh --static` → **998 passed, 0 failed, 6 skipped**. `git diff --check` → exit 0 (tehdejší pracovní strom).
- **2026-12-15 (Etapa A):** static suite **nespuštěna znovu** v rámci auditu; Docker **není** k dispozici → izolovaný PG IT **NEOVĚŘENO**.
- M3 PG IT suite byla tehdy **připravena** (`meter_daily_close_tests.py`), **neprovedena**. Pozdější izolovaný PASS 19. 12. 2026 je v evidenci výše.
- Historické izolované PG IT M1/M1b **nenahrazují** pozdější kompletní běh.

Historické (není tento audit): izolovaná pgBackRest záloha/obnova 20. 11. 2026 — [operations.md](operations.md).

## Co je nasazeno / provozováno na VPS

**Zdroj:** hlášení správce **2026-12-15** (doplněno o report **2026-12-02**). Tento audit to **neověřil** → níže je report, ne PROVOZOVÁNO z tohoto checkoutu.

| Položka | Report 15. 12. 2026 | Starší (2. 12.) |
| --- | --- | --- |
| Checkout | — (tento audit nečetl VPS Git) | `/incus-dir/git/Infrastructure-sjv` @ `952da4e` |
| `docker ps` healthy | `sjv-backup`, `sjv-traefik`, `sjv-crowdsec`, `dockge` | `sjv-backup` běžel |
| PostgreSQL | **neběží** (report 15. 12.; očekávané — deploy nespouští) | — |
| Mosquitto | **healthy** (K3; K4 nerestartováno) | interní 1883 |
| Veřejný MQTT/TLS | **OTESTOVÁNO** K4.4–K4.5 z `testovaci` | TLS 1.3 + healthcheck + deny `0x87`; ESP/collector/E2E **ne** |
| Denní Restic | bez nového důkazu úspěchu | snapshot + 0 souborů → selhání |
| `preparations/current` | bez nového důkazu | neexistoval |
| Poznámka Dockge | běží (report) | Rozhodnutí 9: deploy Dockge **nespravuje**; existence ≠ součást Infrastructure-sjv deploy |

## Otevřené problémy (historický záznam kontroly 16. 12. 2026)

| # | Problém | Další krok | Ověření hotovo když |
| --- | --- | --- | --- |
| 1 | Denní Restic 0 souborů / nečitelný zdroj | [troubleshooting](troubleshooting.md#restic-daily-zero-files) → **N1** (Etapa B) | Známá příčina zapsaná; teprve potom N2 → Restic >0 |
| 2 | Chybí `preparations/current` (report 2. 12.) | Po N1: **N2** (`backup.sh run`) | Marker `current` → validní `<id>`; marker ≠ úspěšná záloha |
| 3 | PG neběží z deploy | K1 PG runbook | PG healthy + runbook |
| 4 | Drift dokumentace vs. Alembic/PG | Trvalé pravidlo po K3 | Text = `alembic/versions` a R33 (PG 19); head **0011** @ `d6b219b` |
| 5 | R39 vs SQL retence `raw_telegrams` (36m keeper vs 24m unikátů) | M4 po IT M3 | Schema/SQL a docs shodné u keepra |
| 6 | Izolované PG IT na head 0011 | Spustit harness s Dockerem (Etapa C) | Exit 0 včetně `meter_daily_close_tests` |
| 7 | Writer reading→enqueue | Samostatný úkol (mimo M3; Etapa I) | Reading+enqueue jedna TX |
| 8 | Chybí bezpečný import měřidel + AES vodoměrů | Etapa D (návrh v auditu A) | Import bez plaintext klíčů v Gitu/logu; roundtrip decrypt |
| 9 | Historicky: chybí MQTT collector runtime | Etapa F po Mosquitto | Pozdější stav je v evidenci 19. 12. 2026 výše |
| 10 | Evaluator nezapisuje `raw_telegrams` | Součást ingest pipeline / decode | Důkaz zápisu rámce včetně CRC |

## Nejbližší úkoly (historický záznam 15.–16. 12. 2026)

Pořadí schválené zadáním 15. 12. 2026 (Etapy B→I); detaily: [next-steps.md](next-steps.md).

1. **Etapa B** — diagnostika/oprava záloh (N1→N2→Restic→obnova), včetně `app-kek`.
2. **Etapa C** — izolované PG IT na 0011 + provozní postup startu PostgreSQL (migrace jen po schválení).
3. **Etapa D** — registr měřidel + bezpečný import AES vodoměrů; teplo bez klíče.
4. **Etapa E–G** — Mosquitto TLS → collector → E2E z T3S3.
5. **Etapa H–I** — dekódování vodoměrů; writer/M4/API později.

## Závislosti a blokace

- Domácí rest-server / WireGuard (E5–E6) — mimo repo.
- Dynsec JSON před startem Mosquitta; veřejné MQTT TLS na Traefiku (R40), bez PEM v Mosquittu.
- Běžící PostgreSQL před produkčními migracemi.
- Docker CLI/daemon pro izolované schema IT.
- Výrobní čísla / AES klíče: u správce, **ne** v Gitu — teprve po importním mechanismu.
- ACRIOS / produkční T-ETH SX1262 mimo aktuální serverovou větev (T3S3 stačí pro první E2E).

## Jak zahájit nový chat

1. Přečíst **tento soubor**. Aktuální souhrn stavu je v oddílu Aktuální stav 2026-12-31 na začátku dokumentu. Evidence N2, kontrol integrity, rozhodnutí o testovacích datech, auditu N2, K1, etap A–D, E3, 19. 12. 2026 a historické tabulky stavů a otevřené problémy níže zůstávají historií. Dále: fáze B2 včetně limitu „implementace ≠ provozní ověření“ a hardware 15. 12.
2. Pro práci na datech / HW / firmware / transportu / backendu / DB / UI: načíst [data-contract.md](data-contract.md).
3. Otevřít [next-steps.md](next-steps.md) (dlouhodobé etapy A–D; historické interní etapy B–I; pořadí N1…).
4. Při rozpracovaném úkolu: související řádek v [session-log.md](session-log.md) + aktuální zdrojové soubory.
5. Provozní příkazy: [operations.md](operations.md) + [INSTALLATION.md](../INSTALLATION.md).
6. Rozhodnutí: [decisions.md](decisions.md) (aktuálně PG **19** = R33; R39; Q11 A).
7. Před editací: `git status` a dotčené soubory v checkoutu.
