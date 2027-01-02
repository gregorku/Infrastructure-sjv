# Stav implementace podle oblastí

Kontrola 2026-12-31. Aktuální práce probíhá na produkčním VPS. Hostname `sjv-monitoring` sám o sobě prostředí neurčuje. Tento dokumentační zápis testy, Docker ani PostgreSQL nespouštěl. Přebírá doložený produkční příjem a uložení telegramů z 31. 12. 2026 na aktuálním produkčním VPS, doložené sestavení image wmbusmeters a neúspěšný `test-wmbusmeters.sh` z téhož dne, doložený úspěšný izolovaný integrační běh z 30. 12. 2026 na tehdejším headu `0039_install_initial_lock_all` a dřívější historické výsledky testovacího prostředí z 28. 12. 2026. Dne 31. 12. 2026 collector zpracoval zprávy z `esp32-test`, dokončil databázové transakce TX1 a TX2 a publikoval Application ACK. Produkční databáze měla podle SQL kontroly 2 699 uložených telegramů z 90 různých měřidel. Testovací databázové počty se do této produkční evidence nepřenášejí. Zdrojový head je nyní `0043_decode_d5_allowlist` · **IMPLEMENTOVÁNO · NEOVĚŘENO**. Alembic head produkční databáze zůstává **NEOVĚŘENO**. SQL kontrola počtů telegramů head 0043 nedokládá. Historický izolovaný běh 29. 12. 2026 patřil tehdejšímu headu 0036. Níže je aktuální evidence. Historické kontroly 2026-12-29, 2026-12-28, 2026-12-27, 2026-12-26, 2026-12-22, 2026-12-21, 2026-12-20 a 2026-12-16 zůstávají v oddílech níže. Výchozí shrnutí projektu: [project-state.md](project-state.md). Datový kontrakt: [data-contract.md](data-contract.md). R39 plán: [data-model-r39-implementation-plan.md](data-model-r39-implementation-plan.md). Historické rozhodnutí R42 popisovalo tehdejší testovací prostředí. Stavy: IMPLEMENTOVÁNO / NEIMPLEMENTOVÁNO / IZOLOVANĚ OVĚŘENO / PROVOZNĚ OVĚŘENO / NASAZENO / NEOVĚŘENO. Starší zápisy HOTOVO, ČÁSTEČNĚ a IZOLOVANĚ OTESTOVÁNO zůstávají v historických oddílech; v aktuálním stavu znamenají IZOLOVANĚ OVĚŘENO. Izolovaný PASS není provozní ověření ani nasazení.

## Aktuální evidence 2026-12-31

| Položka | Stav |
| --- | --- |
| Alembic head kódu | `0043_decode_d5_allowlist`. Řetěz `0001`–`0043` je lineární. Migrace 0042 zakládá roli `sjv_decode_d5`. Migrace 0043 omezí D5 AES lookup na allowlist · **IMPLEMENTOVÁNO · NEOVĚŘENO**. Migrace 0041 přidává `meter_installations.display_name` a `display_order` · **IMPLEMENTOVÁNO · NEOVĚŘENO**. Migrace 0040 zavádí verzovanou historii AES klíčů v `meter_aes_keys` · **IMPLEMENTOVÁNO · NEOVĚŘENO**. Migrace 0035 a 0036 jsou ve zdrojovém kódu. Migrace 0036 zavádí Sontex HCA úložiště. Migrace 0037–0039 obsahují pravidla instalací měřidel, včetně povolení `initial_value = NULL` pouze pro první historickou instalaci a databázového zámku chránícího toto pravidlo před souběhem |
| Head produkční DB | **NEOVĚŘENO**. SQL kontrola 31. 12. 2026 doložila 2 699 uložených telegramů z 90 různých měřidel a Alembic head tím nedoložila. Zdrojový head 0043 ani izolovaný běh 30. 12. 2026 na headu 0039 verzi produkční databáze nedokládají |
| Produkční příjem telegramů | Dne 31. 12. 2026 na produkčním VPS collector zpracoval zprávy z `esp32-test`, dokončil databázové transakce TX1 a TX2 a publikoval Application ACK · **PROVOZNĚ OVĚŘENO**. SQL kontrola doložila 2 699 uložených telegramů z 90 různých měřidel. Nejde o izolovaný test ani o historický provoz na testovacím VPS. Aktuální stav běžícího collectoru zůstává samostatně ověřitelný stav. Kompletní dekódování telegramů, runtime decode worker a ukládání dekódovaných odečtů a Sontex HCA zůstávají **NEIMPLEMENTOVÁNO** |
| Head živé testovací DB | historický poslední doložený stav `0034_provision_role` · **PROVOZNĚ OVĚŘENO NA TESTOVACÍM VPS** 28. 12. 2026. Výsledná revize byla ověřena dotazem na `alembic_version`. Ověření se týkalo tehdejšího testovacího prostředí. Izolované ověření 30. 12. 2026 živou databázi neověřuje. Tento historický údaj se na produkční databázi nepřenáší |
| Izolovaný běh 30. 12. 2026 | úspěšný izolovaný integrační testovací běh až do 0039 · **IMPLEMENTOVÁNO · IZOLOVANĚ OVĚŘENO**. Doloženo: migrace a testovací model až do 0039; `SCHEMA_TESTS_OK`; `TARGET_MODEL_TESTS_OK`; `sjv_meter_import_db_tests`; `r31_meter_registry_tests`; `building_entrances_migration_tests`; `hca_storage_migration_tests`; `meter_ingress_filter_db_tests`; `meter_ingress_concurrency_tests`; `meter_ingress_ack_db_tests`; `mqtt_rejection_tests`; integrační sady na izolovaných klonech; migrace ověřena na dvou prázdných izolovaných databázích. Ověření `initial_value` pokrývá první instalaci s NULL, první instalaci s nulou, odmítnutí NULL u druhé instalace, souběžné pokusy o první NULL instalaci a zákaz NULL hodnot při výměně měřidel. Izolované ověření není nasazení na živou databázi. Historický izolovaný běh 29. 12. 2026 na tehdejším headu 0036 zůstává historickou evidencí |
| Registr měřidel a Sontex HCA | Registr měřidel je implementovaný v databázovém modelu a v knihovně `sjv_registry`. Ve zdrojovém checkoutu je jednorázový importní nástroj `sjv_meter_import`; provozní registrace a administrátorské UI zůstávají neověřené. Označení a pořadí měřicí pozice patří instalaci (`display_name`, `display_order`). `location` zůstává fyzické umístění. Výměna přebírá označení měřicí pozice. Historická instalace uchovává své původní označení. Pokud původní instalace označení nemá, výměna vyžaduje explicitní doplnění obou hodnot. Import 97 měřidel zatím blokuje 35 kolizí `display_order` v rámci bytů. Jde o nevyřešenou závislost mezi samostatným pořadím topení a vody a schváleným unikátním indexem `(apartment_id, display_order)` pro otevřené instalace. Index se kvůli tomu nemění a pořadí se automaticky nepřepisuje. Běžná výměna nemění stav fyzického měřidla na `retired`. `initial_value` smí být NULL jen na první historické instalaci měřidla; další instalace a výměna vyžadují číselnou hodnotu. První historická instalace Sontex 868: `2018-01-01`, `initial_value = NULL`. První historická instalace Apator: `2023-01-01`, `initial_value = 0`. HCA tabulky a migrace 0036 jsou ve zdrojovém kódu a izolovaně ověřené 30. 12. 2026. Izolované ověření není produkční nasazení ani důkaz, že tyto objekty existují na živé DB. Migrace 0036 poskytuje HCA úložiště, sama však nezavádí runtime writer pro ukládání dekódovaných Sontex telegramů. Runtime Sontex decoder/writer a ukládání skutečných HCA telegramů stále nejsou implementované. Snapshot odděluje `current_consumption_hca`, `consumption_at_set_date_hca` a registry 48–65. Profil 48–65 není měsíční spotřeba, nesmí plnit installation `initial_value` a nesmí se zapisovat jako kumulativní nebo intervalové odečty. Nulové historické hodnoty zůstávají platné údaje. Historické denní počítání spotřeby vody se zakládá až pro rok 2027; zpětná denní historie 2023–2026 se nevytváří |
| Role `sjv_provision` | historicky na živé testovací DB existovala · **PROVOZNĚ OVĚŘENO NA TESTOVACÍM VPS** 28. 12. 2026. Aktuální stav na produkční databázi je **NEOVĚŘENO**. Atributy tehdejšího ověření: `rolsuper=false`, `rolcreatedb=false`, `rolcreaterole=false`, `rolinherit=false`, `rolcanlogin=true`, `rolbypassrls=false`. Role nemá žádné členství v jiných rolích. Přímá oprávnění: `devices` INSERT a SELECT; `ingest_sources` INSERT a SELECT; `ingest_endpoints` SELECT. Heslo bylo nastaveno a přihlášení bylo samostatně úspěšně ověřeno. Heslo ani hash se nezapisují |
| Nová instalace PostgreSQL | init čte `POSTGRES_SJV_PROVISION_PASSWORD` a `POSTGRES_SJV_DECODE_D5_PASSWORD`. Compose předává `PG_PROVISION_PASSWORD` a `PG_DECODE_D5_PASSWORD` z runtime `.env`. Existující runtime `.env` musí nové proměnné dostat přes `update-env.sh`, ale jen když stacková kopie `.env.example` sedí s Gitem. Když se runtime kopie `.env.example` liší od Git šablony, `update-env.sh` odmítne pokračovat a šablonu srovná `init.sh`. Název role `sjv_provision` je pevný; `PG_PROVISION_USER` se nezavádí. `PG_DECODE_D5_USER` je `sjv_decode_d5` |
| Existující DB | migrace 0034 a 0042 zakládají role bez hesla v SQL. Init proměnná heslo již existující role nenastaví. Heslo `sjv_decode_d5` na existující databázi nastaví `./scripts/set-decode-d5-password.sh` z runtime `PG_DECODE_D5_PASSWORD` stejným stdin kanálem `\password` jako `set-provision-password.sh`. Hodnota nesmí být v argumentu příkazu, SQL ani logu. Stav tohoto postupu ve zdrojovém kódu je **IMPLEMENTOVÁNO · NEOVĚŘENO**. Historicky na testovací DB bylo heslo role `sjv_provision` 28. 12. 2026 nastavené. Stav produkční databáze je **NEOVĚŘENO** |
| D5 KEK | D5 načte KEK jen přes `load_d5_kek()` ze systemd credential `${CREDENTIALS_DIRECTORY}/app-kek`. Bez credential skončí fail-closed a `APP_KEK_PATH` nepoužije. Původní `/docker-data/infrastructure-sjv/secrets/app-kek` zůstává root-only. Produkční dekodér dál používá `load_kek()`. Stav ve zdrojovém kódu · **IMPLEMENTOVÁNO · NEOVĚŘENO**. Dekódování skutečných telegramů tento zápis nedokládá |
| D5 host runtime | **IMPLEMENTOVÁNO:** zdrojový kód připravuje venv `/opt/sjv-decode-d5/venv` ze skupiny `d5` v `pyproject.toml`, URL soubor `/var/lib/sjv-decode-d5/database.url`, root-only jednotku `ops/systemd/sjv-decode-d5-url.service` a jednotku `ops/systemd/sjv-decode-d5.service`. Před každým D5 během přípravný krok zjistí aktuální IPv4 `sjv-postgresql` na `sjv-internal`. `PG_DECODE_D5_HOST` a `PG_DECODE_D5_PORT` už nejsou runtime konfigurace; zůstávají `PG_DECODE_D5_USER`, `PG_DECODE_D5_PASSWORD` a `PG_DB`, port je `5432`. **OVĚŘENO:** `app/backend/uv.lock` byl ověřen pomocí `uv` 0.14.0 a `uv lock --check`. Projekt vyžaduje `uv` 0.14.0 z `.uv-version`. **NAINSTALOVÁNO:** venv `/opt/sjv-decode-d5/venv` je na VPS nainstalovaný. URL přípravná jednotka a D5 systemd jednotka zatím nainstalované nejsou. **NEPROVEDENO:** skutečné dekódování telegramů `3082` a `7447`. D5 instalátor jinou verzi `uv` odmítne a `uv` automaticky nestahuje ani neaktualizuje. Hostitelská instalace D5 závislostí používá `--frozen`. Sestavení Docker image `app/backend/Dockerfile.test`, `app/backend/Dockerfile.import` a `app/collector/Dockerfile` bere `uv` z pinu v Dockerfile, dnes 0.9.7 s digestem; runtime stage `uv` neobsahuje. Tento zápis Docker pin neměnil a netvrdí, že Docker buildy používají 0.14.0, dokud nebude ověřena konkrétní image a digest. Runtime D5 používá připravený venv a `uv` při běžném běhu nevyžaduje. NixOS konfigurace musí být připnutá na revizi Nixpkgs, která obsahuje `uv` 0.14.0; konkrétní revize v tomto checkoutu doložená není. Compose IP PostgreSQL není pevná. Po rekonstrukci kontejneru se IP může změnit; přípravný krok ji před každým D5 během znovu zjistí a při chybě D5 nespustí. Instalace a aktualizace jednotek ze zdrojů Git: `sudo ./scripts/install-decode-d5-systemd.sh`. Skript nainstaluje obě jednotky jako `root:root` s módem `0644` a provede jen `systemctl daemon-reload`. Jednotky nemají `[Install]`. Helper čte `IPAMConfig` jako strukturu a `NetworkSettings.SecondaryIPAddresses` nepoužívá. Chybu Docker inspectu ani templatu nepolyká; writer při selhání endpointu skončí nenulově a nenechá URL soubor. Runtime kopie `.env.example` se na VPS lišila od Git šablony; `update-env.sh` proto odmítl pokračovat. Šablonu srovná `init.sh`, samotný `update-env.sh` tento rozdíl nevyřeší. Tento zápis jednotky neinstaloval, nespouštěl, produkční `.env` neměnil a telegramy nedekódoval |
| Společný endpoint `esp-mqtt` | historicky na živé testovací DB založen · ověřeno 28. 12. 2026 na tehdejším testovacím VPS. `endpoint_id = 1`, `active_esp_mqtt = 1`. Aktuální stav na produkční databázi je **NEOVĚŘENO**. Vytvoření je samostatná administrativní operace, protože `sjv_provision` má na `ingest_endpoints` pouze SELECT. Migrace 0034 endpoint nezakládá. Schválený opakovatelný zápisový runbook vytvoření endpointu zůstává otevřený, protože přesný SQL příkaz založení není doložený |
| Provisioning `esp32-test` | historická databázová registrace ověřena 28. 12. 2026 na tehdejším testovacím VPS. MQTT účet byl podle `mqtt-users.sh list` `enabled`. `device_id = 1`, `ingest_source_id = 1`, `endpoint_id = 1`, `active_devices = 1`, `device_sources = 1`, `active_esp_mqtt = 1`. Resolver a topic guard přímo ověřeny v kontejneru `sjv-collector`. Testovací identifikátory se do produkční evidence nepřenášejí. Dne 31. 12. 2026 collector na produkčním VPS zpracoval zprávy z `esp32-test`, dokončil TX1 a TX2 a publikoval Application ACK · **PROVOZNĚ OVĚŘENO**. MQTT účet spravuje `scripts/mqtt-users.sh`. Zařízení a `ingest_sources` registruje `sjv_provision`. Collector zařízení ani endpoint nevytváří. Aktuální stav běžícího collectoru zůstává samostatně ověřitelný stav |
| Záloha 27. 12. 2026 | lokální příprava `20261227T203228Z-1087011-15826` a Restic snapshot `44f173ce63914881a13e495b45893d6a0d55d4331e989f78baf6d31165471f16`. Úspěšná tvorba snapshotu, ne test obnovy. DR a restore testy zůstávají otevřené |
| Ingress brána R45 | ve zdrojovém checkoutu **IMPLEMENTOVÁNO · NEOVĚŘENO · NENASAZENO**. `_on_message` vkládá jen do `ingress_jobs`. Ingress worker ověří přijímač a měřidlo před `runtime.jobs`. Testy `test_ingress_gate.py` a rozšířené `mqtt_collector_tests.py` jsou připravené a v této etapě nebyly spuštěné. Historicky nasazený collector na testovacím VPS 28. 12. 2026 tuto bránu ještě neobsahoval. Dne 31. 12. 2026 collector na produkčním VPS zpracoval produkční telegramy. Tato evidence sama o sobě nedokládá nasazení ingress brány R45. Aktuální stav běžícího collectoru zůstává samostatně ověřitelný stav |
| wmbusmeters 3.1.1 | Dne 31. 12. 2026 byl vlastní image `infrastructure-sjv/wmbusmeters:3.1.1-sontex868` sestaven na aktuálním produkčním VPS. Opravy sestavení zahrnovaly závislost Zlib a odstranění chyby SIGPIPE 141 v `wmbusmeters/build.sh`. `build-wmbusmeters.sh` dokončil sestavení včetně upstream testů driveru. Samostatný `test-wmbusmeters.sh` zatím neprošel: smoke test, kontrola verze a dostupnost driveru `sontex868` prošly, veřejný telegram selhal na `set_date` s výstupem `BAD_RULE_SET_DAY(...)` místo očekávaného `01.07.`. Hexadecimální zápis mapy `SET_DAY` je **NEOVĚŘENO**. Skutečné SJV telegramy tento test kompletně neověřil. Runtime decode worker **NEIMPLEMENTOVÁNO**. Dekódovací provoz **NENASAZENO**. Samotná image není funkční integrační pipeline. Detail: [wmbusmeters-sontex.md](wmbusmeters-sontex.md) |

## Historická evidence 2026-12-29

Tento oddíl popisuje stav zapsaný 29. 12. 2026. Není aktuálním stavem. Tehdejší zápis přebíral úspěšný testovací výpis `bash ./app/backend/tests/isolated-schema-test.sh` z 29. 12. 2026 na tehdejším headu 0036.

| Položka | Stav k 29. 12. 2026 |
| --- | --- |
| Alembic head kódu | `0039_install_initial_lock_all`. Řetěz `0001`–`0039` je lineární. Migrace 0036 zůstávala v historické izolované evidenci z 29. 12. 2026 **IMPLEMENTOVÁNO · IZOLOVANĚ OVĚŘENO**. Migrace 0037–0039 byly v checkoutu. Tehdejší zápis testy, Docker ani databázi nespouštěl a nové izolované ani provozní ověření 0037–0039 nedoplňoval. Izolované ověření nebylo důkazem nasazení na živou databázi |
| Head živé testovací DB | `0034_provision_role` · **PROVOZNĚ OVĚŘENO NA TESTOVACÍM VPS** 28. 12. 2026. Poslední dříve doložený stav živé databáze byl Alembic 0034 dne 28. 12. 2026. Migrace je na testovací DB provozně aplikovaná. Výsledná revize byla ověřena dotazem na `alembic_version`. Ověření se týká testovacího VPS `sjv-monitoring`. Nový testovací výpis 29. 12. 2026 živou databázi neověřoval. Migrace 0035–0039 na živé DB jako aplikované doložené nebyly a produkční migrace 0036–0039 nebyla provedena |
| Izolovaný běh 29. 12. 2026 | Historický úspěšný běh `bash ./app/backend/tests/isolated-schema-test.sh` na tehdejším headu 0036. Unit testy prošly. Migrace `sjv` na 0036 proběhla. Template `sjv_tpl` na headu 0036 byla vytvořena. Integrační sady prošly v první větvi. HCA integrační sada `hca_storage_migration_tests.py` prošla. `TARGET_MODEL_TESTS_OK`. Integrační sady prošly také ve větvi `sjv_repeat`. Migrace ingest schématu byla ověřena na `sjv` a `sjv_repeat`. Celý harness doběhl úspěšně. Předchozí neúspěšný běh byl způsoben chybějícími názvy HCA databází v allowlistu. Následně byl allowlist opraven a nový běh prošel. Izolované testy nejsou důkazem nasazení na živou databázi. Tento výpis živou databázi neověřoval a ověření 0037–0039 nedokládal |

## Historická evidence 2026-12-28

| Položka | Stav k 28. 12. 2026 |
| --- | --- |
| Alembic head kódu | `0035_apartment_unit_by_entrance`. Řetěz `0001`–`0035` je lineární. Migrace 0035 je v checkoutu **IMPLEMENTOVÁNO · NEOVĚŘENO**. Testy, Docker ani databáze v tomto zápisu neběžely |
| Head živé testovací DB | `0034_provision_role` · **PROVOZNĚ OVĚŘENO NA TESTOVACÍM VPS** 28. 12. 2026. Migrace je na testovací DB provozně aplikovaná. Výsledná revize byla ověřena dotazem na `alembic_version`. Ověření se týká testovacího VPS `sjv-monitoring`. Migrace 0035 na živé DB aplikovaná není |
| Role `sjv_provision` | na živé testovací DB existuje · **PROVOZNĚ OVĚŘENO NA TESTOVACÍM VPS** 28. 12. 2026 |
| Společný endpoint `esp-mqtt` | na živé testovací DB založen · ověřeno 28. 12. 2026. `endpoint_id = 1`, `active_esp_mqtt = 1` |
| Provisioning `esp32-test` | databázová registrace ověřena 28. 12. 2026. MQTT účet `enabled`. Přijímač není kompletně provozně ověřen |
| Záloha 27. 12. 2026 | lokální příprava `20261227T203228Z-1087011-15826` a Restic snapshot `44f173ce63914881a13e495b45893d6a0d55d4331e989f78baf6d31165471f16` |
| Ingress brána R45 | ve zdrojovém checkoutu **IMPLEMENTOVÁNO · NEOVĚŘENO · NENASAZENO** |

## Historická evidence 2026-12-27

| Položka | Stav k 27. 12. 2026 |
| --- | --- |
| Alembic head kódu | `0034_provision_role`. Řetěz `0001`–`0034` je lineární |
| Poslední známý head živé testovací DB | `0033_meter_registry_api` · doloženo 26. 12. 2026. Migrace 0034 tehdy na živé DB ještě neproběhla |
| Role `sjv_provision` | v checkoutu **IMPLEMENTOVÁNO**. Role tehdy nebyla izolovaně ani provozně ověřená |
| Provisioning `esp32-test` | **NEDOKONČENO**. MQTT účet existoval. Databázová registrace, společný `esp-mqtt` a provozní zápisový postup zůstávaly otevřené |

## Historická evidence 2026-12-26

| Položka | Stav |
| --- | --- |
| Alembic head kódu | `0033_meter_registry_api`. Předchozí živá revize před dřívější migrací téhož dne byla `0032_building_entrances` |
| a) Provozní ověření živé testovací DB | dřívější migrace `sjv` na `0033_meter_registry_api` · **PROVOZNĚ OVĚŘENO NA TESTOVACÍM VPS** |
| b) Izolované ověření | pozdější `./app/backend/tests/isolated-schema-test.sh` v `/incus-dir/git/Infrastructure-sjv`, exit 0. Migrace 0033 · **IMPLEMENTOVÁNO · IZOLOVANĚ OVĚŘENO**. Izolovaný test živou DB znovu neověřoval |
| Doložené výsledky izolovaného běhu | ověření indexu a jeho definice včetně negativních scénářů; integrační testy registru měřidel; souběžná registrace stejného požadavku; testy instalací, výměn a oprávnění; testy ingestu, CRC, deduplikace a ACK; testy retenčních procesů a denní historie; testy na izolovaných klonech s příponou `_r`; dvě prázdné databáze `sjv` a `sjv_repeat` |
| Registr měřidel | aplikační funkce a databázová oprávnění jsou izolovaně ověřené. Ve zdrojovém checkoutu je `sjv_meter_import`. Provozní registrace zůstává otevřená |
| Trvalá identita přístrojů | [R44](decisions.md) je zapsané v dokumentaci 27. 12. 2026 a zpřesněné podle R39. Implementace vyřazení, pohledů připravených/aktivních/historických měřidel a zákazu DELETE identity **NEIMPLEMENTOVÁNO**. Cílové kategorie: připravené = `status = active` a bez instalace; aktivní = `status = active` a otevřená instalace; historické = `status = retired`, nebo `status = active`, již instalované a nyní bez otevřené instalace. NULL nebo neplatný `status` se do kategorií nezařadí. Retence R39 se nemění |
| Decode worker | **NEIMPLEMENTOVÁNO** jako runtime |
| wmbusmeters 3.1.1 | historický stav k 26. 12. 2026: základní verze laboratorně ověřená. Zdrojový driver `sontex868` a build context jsou v repozitáři. Instalační skripty `build-wmbusmeters.sh` a `test-wmbusmeters.sh` jsou IMPLEMENTOVÁNO. Vlastní image tehdy zůstával **NESESTAVENO · NEOVĚŘENO**. Runtime decode worker **NEIMPLEMENTOVÁNO**. Dekódovací provoz **NENASAZENO**. Aktuální stav po 31. 12. 2026 je v **Aktuální evidence 2026-12-31**. Detail: [wmbusmeters-sontex.md](wmbusmeters-sontex.md) |
| Collector | **NENASAZENO · PROVOZNĚ NEOVĚŘENO** |
| Provozní E2E s ESP32 | **NEOVĚŘENO** |

Historická kontrola 2026-12-16: K4 MQTT/TLS veřejný endpoint · tehdejší Git HEAD `5866387`. Historický checkout E1: `4142a85` (`corsor E1`).
Pracovní postup: ChatGPT analyzuje, navrhuje změny a kontroluje výsledky. Cursor na notebooku upravuje zdrojové soubory a dokumentaci a testy nespouští. Notebook kontroluje diff a Git stav. Testy a integrační ověření se spouštějí na VPS. Commit a push až po kontrole a výslovném schválení.

## E2.2.9 — Migrace 0035 apartment_unit_by_entrance

| | |
| --- | --- |
| Stav | **IMPLEMENTOVÁNO · IZOLOVANĚ OVĚŘENO** 30. 12. 2026 v běhu až do 0039. Historické izolované ověření 29. 12. 2026 patřilo tehdejšímu headu 0036. Živá testovací DB zůstává na posledním doloženém stavu `0034_provision_role`. Migrace 0035 na živé DB jako aplikovaná doložená není. Izolovaný PASS není provozní ověření ani nasazení |
| Implementováno | `0035_apartment_unit_by_entrance` (`down_revision` `0034_provision_role`); částečný unikát `uq_apartments_building_unit_unmapped`; zachovaný `uq_apartments_entrance_unit_partial`; trigger smíšeného stavu a advisory zámek pro souběžné `INSERT` a mapování; odložená kontrola, že každý přiřazený byt má odpovídající auditní mapu |
| Doložené výsledky | úspěšný izolovaný běh 30. 12. 2026 až do 0039 včetně `building_entrances_migration_tests`. Historický úspěšný běh 29. 12. 2026 byl na headu `0036_sontex_hca_storage` |
| Chybí | provozní migrace živé testovací DB. Izolované ověření 30. 12. 2026 živou DB neověřuje |
| Nemění se | `0032_post.sql`; `apartments.id`; mapovací funkce a její zámky; append-only `apartment_entrance_map`; vazba `meter_installations.apartment_id`; globální unikát `building_entrances.entrance_number`; zákaz `EXECUTE` mapovací funkce pro aplikační role; zákaz zápisu `sjv_api` do mapy |

## E2.2.8 — Migrace 0033 meter_registry_api

| | |
| --- | --- |
| Stav | Viz historická evidence 2026-12-26 na začátku dokumentu |
| Implementováno | `0033_meter_registry_api` (`down_revision` `0032_building_entrances`); sloupcové granty `sjv_api` na `meters`, `meter_external_ids` a `source_streams`; funkce `public.sjv_registry_lock_meters(bigint[])`; částečný unikátní index `uq_audit_logs_meter_register_request_id` |
| Chybí | provozní CLI; administrátorské UI; import měřidel; provozní registrace |
| Nemění se | datový kontrakt, MQTT envelope, R7, R31, R39 |

## E2.2.7 — Migrace 0032 building_entrances

| | |
| --- | --- |
| Stav | **historicky IMPLEMENTOVÁNO · IZOLOVANĚ OVĚŘENO 22. 12. 2026**. Před migrací 0033 byla živá testovací DB na `0032_building_entrances` |
| Implementováno | `0032_building_entrances` (`down_revision` `0031_ingest_rejections_mqtt_delivery`); tabulky `building_entrances` a `apartment_entrance_map`; `apartments.entrance_id`; ochranné funkce a triggery; seed vchodů `1275`/`1276`; existující byty zůstávají nemapované; cutover se neprovádí |
| Doložené výsledky | `PASS alembic head 0032_building_entrances`; úspěšná migrace a integrační test na prázdné `sjv_repeat`; izolovaný ingest migration test na dvou prázdných databázích; `TARGET_MODEL_TESTS_OK` |
| Historie téhož dne | dřívější běh skončil v `scenario_concurrent_mapping()` na `deadlock_timeout`; pozdější doložený PASS tento mezistav nahrazuje |
| Chybí | aplikační mapování bytů; EXECUTE `sjv_map_apartment_entrance` není udělené aplikační roli. Historicky 22. 12. 2026 nebyla provozní migrace živé DB na 0032 doložená. Před migrací 0033 26. 12. 2026 už živá testovací DB na `0032_building_entrances` byla |
| Nemění se | datový kontrakt, MQTT envelope, R7, R31, R39 |

## E2.2.6 — Migrace 0031 ingest_rejections MQTT delivery

| | |
| --- | --- |
| Stav | **historicky HOTOVO · OVĚŘENO IZOLOVANÝMI TESTY** na tehdejším headu. Doložení 20. 12. 2026: testovací PostgreSQL migrovaná na `0031_ingest_rejections_mqtt_delivery` |
| Implementováno | `0031_ingest_rejections_mqtt_delivery` (`down_revision` `0030_ingest_raw_queue`); fail-closed preflight; unikátní index `uq_ingest_rejections_mqtt_delivery_sha256`; shodná definice v `sjv_db.metadata`; rozšíření `alembic_version.version_num` na `VARCHAR(64)` kvůli 36znakovému revision ID; izolované testy `ingest_rejections_migration_tests.py` |
| Chybí | aktuální stav běžícího collectoru jako samostatně ověřitelný stav; kompletní dekódování telegramů. Compose definice je v `compose.yml`; `deploy.sh` collector nespouští. Dne 31. 12. 2026 byl produkční příjem a uložení telegramů **PROVOZNĚ OVĚŘENO** |
| Nemění se | MQTT envelope, topics, TX1/TX2, R7, R39, R41, R42, historická data |

## E2.4.2-B — MQTT collector

| | |
| --- | --- |
| Stav | **IMPLEMENTOVÁNO · IZOLOVANĚ OVĚŘENO 19. 12. 2026**. Historický stav k 19. 12. 2026: **NENASAZENO · PROVOZNĚ NEOVĚŘENO**. Historicky 28. 12. 2026 byl collector na testovacím VPS nasazený. Dne 31. 12. 2026 collector na produkčním VPS zpracoval zprávy z `esp32-test`, dokončil TX1 a TX2 a publikoval Application ACK · **PROVOZNĚ OVĚŘENO**. SQL kontrola doložila 2 699 uložených telegramů z 90 různých měřidel. Aktuální stav běžícího collectoru zůstává samostatně ověřitelný stav. Implementační etapa E2.4.2-B sama testy nespouštěla |
| Implementováno | `paho-mqtt==2.2.0`; `sjv_collector` s `CallbackAPIVersion.VERSION2`, `manual_ack=True`, QoS 1, persistent session, pevným `client_id`, subscribe jen `sjv/v1/dev/+/telegrams`; omezená fronta; jedno DB spojení na workera; TX1/rejection COMMIT před `client.ack(mid, 1)`; TX2 přes existující orchestrátor; R7 all-reject bez PUBACK; recovery před MQTT. Application ACK publish je etapa E3 |
| Testy připravené | Unit `tests/test_collector.py`; izolované P1–P10 `tests/mqtt_collector_tests.py` + `tests/isolated-mqtt-collector-test.sh` proti disposable Mosquitto a PostgreSQL |
| Spuštění harnessu | První běh na VPS skončil během Alembic 0007. Opakovaný běh 19. 12. 2026 `isolated-mqtt-collector-test.sh` úspěšně dokončil |
| Úspěšný průchod migrací | v opakovaném běhu ano, head `0031_ingest_rejections_mqtt_delivery` |
| Testy úspěšně ověřené | P1–P10 PASS, R7 PASS, P10 souběh PASS; výpadek DB, restart brokeru a opakované doručení ověřené izolovaným harnessem |
| Chybí | aktuální stav běžícího collectoru jako samostatně ověřitelný stav; kompletní dekódování telegramů; runtime decode worker; ukládání dekódovaných odečtů a Sontex HCA. `compose.yml` collector includuje; `deploy.sh` ho nespouští. E3 je IZOLOVANĚ OVĚŘENO 20. 12. 2026 a 31. 12. 2026 provozně ověřené na produkčním VPS |
| Nemění se | MQTT envelope, topics, Dynsec ACL, Mosquitto conf, TX1/TX2, R7, R39, R42, schéma DB |

## E2.4.2-C — Oprava MQTT collector

| | |
| --- | --- |
| Stav | **IMPLEMENTOVÁNO · IZOLOVANĚ OVĚŘENO 19. 12. 2026**. Historický stav k 19. 12. 2026: **NENASAZENO · PROVOZNĚ NEOVĚŘENO**. Dne 31. 12. 2026 collector na produkčním VPS zpracoval produkční telegramy · **PROVOZNĚ OVĚŘENO**. Aktuální stav běžícího collectoru zůstává samostatně ověřitelný stav |
| Implementováno | `rejection_is_durable()` ověřuje hash jen v UTC měsíci `received_at` a předchozím měsíci; SQL chyba ověření je FAIL_CLOSED bez PUBACK; workeři handshake před MQTT; MQTT ready až po SUBACK QoS 1; kontrola `subscribe()`; dohled workerů; SIGTERM zastaví příjem a nenechá nedokončený job s PUBACK. Izolovaný harness `tests/isolated-mqtt-collector-test.sh` při selhání vypíše kontejnery, log PostgreSQL, log Mosquitto a Docker síť ještě před jejich odstraněním. Migrace `0007_post.sql` vytváří pomocnou funkci `pg_temp.sjv_ensure_check()` přes `CREATE OR REPLACE FUNCTION` |
| Testy připravené | Rozšířené unit testy a izolované MQTT testy: starší partition, SQL verify, start bez DB workera, pád workera, subscribe/SUBACK, P2 pořadí COMMIT→PUBACK, P3 `build_client()`, plná fronta, SIGTERM, P10 souběh |
| Spuštění harnessu | První běh skončil při migraci 0007 chybou `DuplicateFunction`. Opakovaný běh 19. 12. 2026 harness úspěšně dokončil |
| Úspěšný průchod migrací | v opakovaném běhu ano |
| MQTT testy collectoru | v opakovaném běhu doběhly; P1–P10 a R7 PASS |
| Testy úspěšně ověřené | izolované MQTT testy collectoru včetně oprav E2.4.2-C. Oprava `CREATE OR REPLACE FUNCTION` v `0007_post.sql` je tímto během ověřená |
| Chybí | aktuální stav běžícího collectoru jako samostatně ověřitelný stav; kompletní dekódování telegramů. E3 je IZOLOVANĚ OVĚŘENO 20. 12. 2026 a 31. 12. 2026 provozně ověřené na produkčním VPS |
| Nemění se | MQTT envelope, topics, TX1/TX2, rejection writer, R7, R39, R41, R42, schéma DB |

## E3 — Application ACK publish

| | |
| --- | --- |
| Stav | **IMPLEMENTOVÁNO · IZOLOVANĚ OVĚŘENO 20. 12. 2026**. Dne 31. 12. 2026 collector na produkčním VPS po TX2 publikoval Application ACK · **PROVOZNĚ OVĚŘENO**. Aktuální stav běžícího collectoru zůstává samostatně ověřitelný stav |
| Implementováno | Po úspěšné TX2 collector publikuje existující ACK na `sjv/v1/dev/{device}/ack`, QoS 1, retain false. None ACK, výjimka TX2, neúplná TX2, pre-TX1 rejection a R7 all-reject ACK nepublikují. `crc_error` zůstává interní; ACK používá `invalid`. Recovery ACK není součástí E3 |
| Testy připravené | Unit `tests/test_collector.py`; izolované E3 scénáře v `tests/mqtt_collector_tests.py` |
| Testy úspěšně ověřené | VPS 20. 12. 2026: E3 PASS včetně repeated delivery, radio dedup, mixed `unknown_meter`, R7 all-reject, pre-TX1, publish failure a FAIL_CLOSED; PASS `mqtt_collector_tests`; PASS `isolated-mqtt-collector-test` |
| Oprava fixture | pouze `mqtt_collector_tests.py`; kolize `frame_hash` mezi scénáři; produkční deduplikace se neměnila |
| Chybí | recovery ACK; kompletní dekódování telegramů. Historický stav k 20. 12. 2026: Compose definice collectoru byla připravená a collector tehdy nebyl NASAZENO. Historicky 28. 12. 2026 byl collector na testovacím VPS nasazený. Dne 31. 12. 2026 collector na produkčním VPS po TX2 publikoval Application ACK · **PROVOZNĚ OVĚŘENO**. Aktuální stav běžícího collectoru zůstává samostatně ověřitelný stav |
| Nemění se | MQTT envelope, topics, TX1/TX2, R7, R39, R42, schéma DB |

## E2.3 — MQTT rejection writer

| | |
| --- | --- |
| Stav | **IMPLEMENTOVÁNO · IZOLOVANĚ OVĚŘENO 19. 12. 2026**. `isolated-schema-test.sh` spouští `mqtt_rejection_tests.py` na `sjv` i `sjv_repeat` a harness úspěšně dokončil. Historický isolated běh skončil chybou `pg_sequences.is_called`; oprava E2.3.9 je ve zdrojovém kódu. Provozní collector tím nasazený není |
| Implementováno | `sjv_ingest.mqtt_rejection`: SHA-256 z `UTF-8(topic) \|\| 0x00 \|\| raw`; idempotentní zápis i bez identity; klasifikace `unparseable` / `auth_failed` / `endpoint_disabled` / `payload_too_large`; limity s `NULL` = bez limitu |
| Testy připravené | Isolated `mqtt_rejection_tests.py` jako `sjv_collector` odmítne cizí DB URL, uklidí i částečný setup a ověřuje SQLSTATE `42501` / `2200H` / `P0001` / `23505`. COMMIT test nejdřív potvrdí úspěšný INSERT bez deferred triggeru. Unit `test_orchestrator.py` ověřuje pořadí persist → výjimka bez TX1; to není DB integrace |
| Testy spuštěné | Historický isolated běh skončil chybou `pg_sequences.is_called`. 19. 12. 2026 `isolated-schema-test.sh` writer testy na obou prázdných databázích dokončil. Tato dřívější chyba není chyba migrace 0007 `DuplicateFunction` |
| Testy úspěšně ověřené | izolované `mqtt_rejection_tests.py` v úspěšném `isolated-schema-test.sh` 19. 12. 2026 |
| Chybí | CHECK pro nulu a záporné limity ve schématu není. Provozní collector je oddělená etapa a zůstává nenasazený |
| Nemění se | MQTT envelope, topics, TX1/TX2, R7, ACK, PUBACK, R39, R41, R42 |

## E1 — Application ACK pro interní `crc_error`

| | |
| --- | --- |
| Stav | **HOTOVO · OTESTOVÁNO** (izolovaný test 19. 12. 2026 na `sjv` a `sjv_repeat`) |
| Implementováno | `sjv_ingest.ack` mapuje interní `crc_error` (receipt i R20 `keys.outcome`) na wire `invalid` před `_require_ack_status`. Interní stavy zůstávají `crc_error` |
| Ověřeno 19. 12. 2026 | CRC chyba interně zůstává `crc_error`. Application ACK vrací `invalid`. Opakované doručení je otestováno. Izolovaný test prošel na `sjv` i `sjv_repeat` |
| Statický audit 19. 12. 2026 | Historický audit po migraci 0030. Tehdy dohledatelné schéma 0001–0030 a TX1/TX2 knihovna. Sběrný řetězec jako celek **není** funkční. Tehdy chyběl collector ve zdrojovém kódu; ACK publish, worker, ověřená obnova a migrační obal zůstávají otevřené. K2 (`crc_error` shodí ACK dávky) je E1 uzavřené v kódu i izolovaném testu |
| Chybí | aktuální stav běžícího collectoru jako samostatně ověřitelný stav; kompletní dekódování telegramů. Collector je ve zdrojovém kódu E2.4.2-B/C; E3 je IZOLOVANĚ OVĚŘENO 20. 12. 2026. Dne 31. 12. 2026 byl produkční příjem a uložení telegramů **PROVOZNĚ OVĚŘENO** |
| Navazující | E2.4.2-B/C collector IMPLEMENTOVÁNO · IZOLOVANĚ OVĚŘENO. Historický stav k 19. 12. 2026: NENASAZENO · PROVOZNĚ NEOVĚŘENO. Dne 31. 12. 2026 collector na produkčním VPS zpracoval produkční telegramy · **PROVOZNĚ OVĚŘENO**. E3 ACK publish IMPLEMENTOVÁNO · IZOLOVANĚ OVĚŘENO 20. 12. 2026 a 31. 12. 2026 provozně ověřené na produkčním VPS. Aktuální stav běžícího collectoru zůstává samostatně ověřitelný stav. E4 decode/odečty · E5 obnova · E6 PG/migrace · E7 maintenance · E8 epocha/recovery/close · E9 kompletní dekódování a ukládání odečtů |
| Nemění se | MQTT envelope, topic, `v`, ACK literály, SQL, migrace, firmware |

## 0. Domény a ochrana runtime konfigurace (R40 dodatek)

| | |
| --- | --- |
| Stav | HOTOVO · K4.1–K4.3 OTESTOVÁNO (DNS + Git + runtime render) |
| Pravidlo | V **šablonách / Compose / skriptech / app** nesmí být veřejné FQDN natvrdo. Jediný konfigurační zdroj: `SJV_DOMAIN` / `MQTT_HOSTNAME` v runtime `.env`. Provozní dokumentace smí uvádět aktuální veřejná jména. Veřejný hostname **není** totéž co označení prostředí |
| Aktuální veřejné `MQTT_HOSTNAME` | `sjv-mqtt.serveftp.org` → veřejná IP `45.83.105.123`. Hostname `sjv-monitoring` sám o sobě prostředí neurčuje. Hostname se tímto zápisem nepřejmenovává. Historické `mqtt.sjv.serveftp.org` DynDNS nepodporovalo (vnořený hostname) a **již se nepřekládá** |
| `.env.example` | `example.com` / `mqtt.example.com` — **beze změny** |
| Runtime `.env` (VPS) | K4.3: změněna **jen** `MQTT_HOSTNAME`; záloha `.env.bak.20261216-184718`; práva 600 `root:root` (obsah do docs nepatří) |
| Render Traefik | `deploy.sh --render-only` → HostSNI pro `sjv-mqtt.serveftp.org`; entrypoint TCP `:8883`; backend `sjv-mosquitto:1883` |
| Git | `b55db97` dokumentace hostname; `5866387` odstranění `--exclude='test-static.sh'` — test nesmí mít slepé místo; veřejný hostname musí zůstat parametrizovaný |
| Statická pojistka | veřejná zóna zakázána v config/code; výjimka docs/INSTALLATION/README; vlastní `test-static.sh` se **také** prohledává |
| Chybí | — (pro hostname/DNS/render) |
| Další krok | ověřit aktuální stav běžícího collectoru; kompletní dekódování telegramů. Produkční příjem a uložení telegramů z 31. 12. 2026 už není budoucí úkol. Compose definice collectoru je připravená. K1 PostgreSQL je doložené 20. 12. 2026. K4 healthcheck collector E2E neověřil |

## 1. Základní infrastruktura

| | |
| --- | --- |
| Stav | HOTOVO (skripty/layout) · NASAZENO/PROVOZOVÁNO na VPS: NEOVĚŘENO v tomto auditu |
| Implementováno | `scripts/init.sh`, `update-env.sh`, `check-env.sh`, `config.sh`, `lib/common.sh`, `lib/deploy/layout.sh`, ENV_POLICY |
| Soubory | `scripts/`, `.env.example`, `INSTALLATION.md` |
| Otestováno | Offline `test.sh` (script/env sekce) |
| Chybí | Potvrzení cesty checkoutu jako kontrakt; NixOS/Incus mimo repo |
| Další krok | Při práci na VPS ověřit mount `/docker-data` a práva dle `check-env.sh` |
| Závislosti | E1 Incus ([external-changes.md](external-changes.md)) |

## 2. Docker a Incus

| | |
| --- | --- |
| Stav | PŘIPRAVENO (Compose) · provoz kontejneru Incus: mimo repo / NEOVĚŘENO |
| Implementováno | `compose.yml` + fragmenty 00–60 včetně collectoru; `scripts/lib/deploy/docker.sh`. Historicky 28. 12. 2026 byl collector na testovacím VPS nasazený. Dne 31. 12. 2026 collector na produkčním VPS zpracoval produkční telegramy. Aktuální stav běžícího collectoru zůstává samostatně ověřitelný stav |
| Otestováno | Offline plán sítí; `docker compose config` jen pokud je CLI |
| Chybí | CI build image; automatický start PG/Mosquitto/collectoru. `deploy.sh` collector nespouští |
| Další krok | Neměnit `include:` bez aktualizace dokumentace |
| Závislosti | Docker Compose na hostiteli `sjv-monitoring` |

## 3. Traefik a CrowdSec

| | |
| --- | --- |
| Stav | HOTOVO · offline OTESTOVÁNO · VPS: Traefik **healthy** po K4.4 (restart jen `sjv-traefik`); MQTT TLS **OTESTOVÁNO** z `testovaci` |
| Implementováno | `compose/10-traefik.yml` (vč. host `8883`), `20-crowdsec.yml`, render v `lib/deploy/render.sh` (HTTP app + TCP MQTT), `post-deploy.sh`, rotace `rotate-traefik-logs.sh` |
| Ověřeno K4.4 | mount runtime `dynamic`; restart `sjv-traefik` → healthy; Mosquitto **nerestartováno**, zůstalo healthy; OpenSSL `sjv-mqtt.serveftp.org:8883` → TLS 1.3, CN `sjv-mqtt.serveftp.org`, Verification OK |
| Chybí | Nasazený systemd timer rotace logů (návrh v `ops/systemd/`) |
| Další krok | ověřit aktuální stav běžícího collectoru; provozní `cscli metrics` dle potřeby. Produkční příjem a uložení telegramů z 31. 12. 2026 už není budoucí úkol. Compose definice collectoru je připravená. K1 PostgreSQL je doložené 20. 12. 2026 |
| Závislosti | DNS/HAProxy (E2–E3); DNAT 8883 na Traefik (E4 mimo repo) |

## 4. PostgreSQL

| | |
| --- | --- |
| Stav | Aktuální evidence headu je na začátku dokumentu: zdrojový kód `0043_decode_d5_allowlist` · **IMPLEMENTOVÁNO · NEOVĚŘENO**; izolovaný běh 30. 12. 2026 zůstal na `0039_install_initial_lock_all` · **IMPLEMENTOVÁNO · IZOLOVANĚ OVĚŘENO**; verze produkční databáze **NEOVĚŘENO**; historický poslední doložený stav živé testovací DB `0034_provision_role` · ověřeno 28. 12. 2026. Izolované ověření 30. 12. 2026 živou databázi neověřuje a migrace 0035–0043 na produkční DB jako aplikované nedokládá. Historicky 20. 12. 2026: **running · healthy**, živá migrace tehdy `0031_ingest_rejections_mqtt_delivery`, v okamžiku K1 91 uživatelských tabulek, při N2 restore testu 92 uživatelských tabulek. `deploy.sh` PostgreSQL nespouští |
| Implementováno | `postgresql/Dockerfile` (PG 19.0 + pgBackRest 2.60.1), `compose/40-postgresql.yml`, role init, checks SQL, one-shot `scripts/restore-test.sh` |
| Otestováno | Historicky izolovaná záloha/obnova 20. 11. 2026; schema IT 19. 12. 2026. Doložení 20. 12. 2026: stanza `sjv` vytvořena a kontrola úspěšná; WAL archivace úspěšná; pgBackRest full backup `20261220-075833F` a dump v lokální přípravě. `pgbackrest --stanza=sjv --repo=1 verify` **PROVOZNĚ OVĚŘENO**. N2 restore test 20. 12. 2026: fyzická obnova `20261220-120257F`, `pg_amcheck` a logická obnova dumpu **PROVOZNĚ OVĚŘENO NA TESTOVACÍM VPS** |
| Chybí | PITR na zvolený čas, obnova celého Restic snapshotu, `restore.sh`. `scripts/restore-snapshot-test.sh` v checkoutu je; doložený PASS tohoto běhu v aktuální evidenci není. Full backup obnovitelnost nedokazuje. N2, `restic check` ani `pgbackrest verify` obnovu celého Restic snapshotu neověřují |
| Další krok | Skutečná obnova celého Restic snapshotu do izolovaného prostředí. Potom collector, evidence měřidel a ESP provisioning. Etapy B–D až po dokončení A |
| Závislosti | Volné `sjv-internal`; hesla v runtime `.env` |

## 5. MQTT broker a zabezpečení

| | |
| --- | --- |
| Stav | R40 HOTOVO · K3 interní runtime HOTOVO · **K4.1–K4.5 veřejný MQTT/TLS + Dynsec (healthcheck, MQTT 5) OTESTOVÁNO** · individuální ESP účet a ACL přes MQTT 3.1.1 **PROVOZNĚ OVĚŘENO 21. 12. 2026** · izolované MQTT testy collectoru včetně E3 **OTESTOVÁNO 19.–20. 12. 2026** · Dne 31. 12. 2026 byl produkční příjem a uložení telegramů **PROVOZNĚ OVĚŘENO**. Aktuální stav běžícího collectoru zůstává samostatně ověřitelný stav. Kompletní dekódování telegramů zůstává **NEIMPLEMENTOVÁNO**. Mosquitto a veřejná cesta Traefik `:8883` jsou na VPS nasazené a v uvedeném rozsahu ověřené. Nová diagnostická konfigurace `sjv-mqtt` a publikace `10.10.10.20:1883` je jen v notebookovém checkoutu, na VPS **NENASAZENO** a **PROVOZNĚ NEOVĚŘENO** |
| Implementováno | **R40 a dosavadní VPS provoz:** Traefik `:8883` TCP → `sjv-mosquitto:1883`; Mosquitto na VPS provozuje plain `1883`. Veřejná MQTT/TLS cesta ESP zůstává Traefik `:8883`. **Notebookový checkout:** nová diagnostická konfigurace připojuje Mosquitto k `sjv-internal`, `sjv-mqtt-admin` a `sjv-mqtt` a publikuje jen `10.10.10.20:1883`. Mosquitto v checkoutu není na `sjv-proxy`. Tato diagnostická konfigurace není nasazená ani provozně ověřená. **Dynsec:** init/check tooling; runtime JSON z K3. Ruční správa ESP účtů: `scripts/mqtt-users.sh`. Diagnostický účet `sjv-monitor` se zakládá ručně přes `mosquitto_ctrl` |
| Bootstrap klienti | admin / collector / healthcheck; role `esp-device` bez ESP klientů v bootstrapu |
| ESP účty | Model: 1 účet = `devices.code`, vlastní heslo, role `esp-device` s `%u`. Společný ESP účet není. Nástroj `./scripts/mqtt-users.sh` v checkoutu je. K4 individuální ESP účet neověřilo (historický výsledek). Samostatné provozní ověření účtu `esp32-test` a jeho Dynsec ACL přes MQTT 3.1.1 proběhlo úspěšně 21. 12. 2026. Podrobnosti jsou v řádku `Ověřeno 21. 12. 2026 (VPS, MQTT 3.1.1)` |
| Ověřeno K3 (VPS) | Dynsec JSON 640; Mosquitto 2.1.2 healthy; interní `1883`; pluginy OK |
| Ověřeno K4.5 (`testovaci` → veřejný endpoint) | Historický test MQTT 5 účtu `sjv-healthcheck`: CONNECT accepted; SUBSCRIBE `$SYS/broker/version` accepted; zpráva `mosquitto version 2.1.2`; PASS. Negativní MQTT 5: SUBSCRIBE `sjv/v1/dev/+/telegrams` → SUBACK `0x87`; PUBLISH `sjv/security-test/healthcheck-deny-probe` → PUBACK `0x87`; obojí Not authorized / PASS. Tento výsledek není test MQTT 3.1.1 |
| Ověřeno 21. 12. 2026 (VPS, MQTT 3.1.1) | Účet `esp32-test`, Client ID `esp32-test`, role `esp-device`, enabled. CONNECT úspěšný. SUBSCRIBE vlastního `sjv/v1/dev/esp32-test/ack` povolen, SUBACK Granted QoS 1. SUBSCRIBE cizího `sjv/v1/dev/esp32-1/ack` odmítnut, SUBACK failure. PUBLISH vlastního `sjv/v1/dev/esp32-test/status` dostal QoS 1 PUBACK. PUBLISH cizího `sjv/v1/dev/esp32-1/status` dostal PUBACK, ale pozorovatel zprávu nedostal. Pozorovatel: účet `sjv-collector`, Client ID `acl-observer-test`, MQTT 3.1.1, odběr obou status topics povolen. Doručeno jen `DELIVERED: sjv/v1/dev/esp32-test/status b'ACL-OWN-20261221'`. Payload `ACL-FOREIGN-20261221` doručen nebyl. U MQTT 3.1.1 PUBACK Success nedokazuje doručení. Produkční collector nebyl odpojen ani restartován. Nový účet ani role nevznikly. ACL, `dynamic-security.json`, konfigurace Mosquitta a zdroje se během ověření neměnily. Služby se nerestartovaly. Pomocný kontejner nezůstal. Závěrečná kontrola: běžící služby healthy. Heslo se nezapisuje |
| Neověřeno | aktuální stav běžícího collectoru; kompletní dekódování telegramů; runtime decode worker; ukládání dekódovaných odečtů a Sontex HCA; Alembic head produkční databáze. Historicky 28. 12. 2026 collector na testovacím VPS běžel. Dne 31. 12. 2026 byl produkční příjem a uložení telegramů **PROVOZNĚ OVĚŘENO**: collector zpracoval zprávy z `esp32-test`, dokončil TX1 a TX2 a publikoval Application ACK; SQL kontrola doložila 2 699 uložených telegramů z 90 různých měřidel. Ověření individuálního účtu a ACL z 21. 12. 2026 není dokončením dekódování ani celého sběrného řetězce. E3 ACK publish je IZOLOVANĚ OVĚŘENO 20. 12. 2026. Nasazení nové diagnostické konfigurace z notebookového checkoutu na VPS zatím neproběhlo. Publikace přes `sjv-mqtt` a WireGuard DNAT/firewall VPS zatím nejsou ověřené |
| Instalace | Holý compose start Mosquitta vyžaduje export `TRAEFIK_PROXY_ADDRESS` (viz operations) |
| Chybí | Dokončený ESP provisioning zařízení a firmwaru; aktuální stav běžícího collectoru jako samostatně ověřitelný stav; kompletní dekódování telegramů. Compose definice collectoru je připravená. Historicky 28. 12. 2026 byl collector na testovacím VPS nasazený. Dne 31. 12. 2026 byl produkční příjem a uložení telegramů **PROVOZNĚ OVĚŘENO**. Otevřené úkoly collectoru a ingestu zůstávají. Na VPS chybí nasazení nové diagnostické konfigurace `sjv-mqtt` / `10.10.10.20:1883` a její provozní ověření |
| Nahrazeno | TLS v Mosquittu, `cert-sync.sh`, PEM, HTTP `mqtt-cert.yml` |
| Další krok | ověřit aktuální stav běžícího collectoru; kompletní dekódování telegramů. Produkční příjem a uložení telegramů z 31. 12. 2026 už není budoucí úkol. K1 PostgreSQL je doložené 20. 12. 2026. Diagnostická konfigurace z checkoutu se na VPS teprve nasadí a ověří odděleně od dosavadní veřejné cesty Traefik `:8883` |
| Závislosti | Traefik LE; `MQTT_HOSTNAME`; Dynsec runtime; DNAT `:8883`. Diagnostický přístup navíc potřebuje nasazení checkoutové konfigurace, WireGuard DNAT `10.100.101.1:1883` → `10.10.10.20:1883` a firewall VPS mimo tento repozitář. Bind `10.10.10.20:1883` sám zdroj klienta neomezuje. Publikace přes `sjv-mqtt` a WireGuard DNAT/firewall zatím nejsou ověřené |

## 6. MQTT collector

| | |
| --- | --- |
| Stav | Viz tabulky E2.4.2-B, E2.4.2-C a E3 výše: collector i ACK publish **IMPLEMENTOVÁNO · IZOLOVANĚ OVĚŘENO**. Tabulky E2.4/E3 zůstávají historickou evidencí izolovaného ověření. Historicky 28. 12. 2026 byl collector na testovacím VPS nasazený. Dne 31. 12. 2026 collector na produkčním VPS zpracoval zprávy z `esp32-test`, dokončil TX1 a TX2 a publikoval Application ACK · **PROVOZNĚ OVĚŘENO**. SQL kontrola doložila 2 699 uložených telegramů z 90 různých měřidel. Aktuální stav běžícího collectoru zůstává samostatně ověřitelný stav. `compose.yml` collector includuje. Include neznamená spuštění |
| Implementováno | `app/backend/sjv_collector`. Image `app/collector/Dockerfile` a `compose/60-collector.yml`. `compose.yml` collector includuje. `DEPLOY_ITEMS` synchronizuje Dockerfile a build context. `deploy.sh` collector nespouští |
| Chybí | aktuální stav běžícího collectoru jako samostatně ověřitelný stav; kompletní dekódování telegramů; runtime decode worker; ukládání dekódovaných odečtů a Sontex HCA; zápis `device_boots`; ostatní uplink topics; recovery ACK. Historicky 28. 12. 2026 byl collector na testovacím VPS sestavený a spuštěný. Dne 31. 12. 2026 byl produkční příjem a uložení telegramů **PROVOZNĚ OVĚŘENO** |
| Další krok | Ověřit aktuální stav běžícího collectoru. Produkční příjem a uložení telegramů z 31. 12. 2026 už není budoucí úkol. K1 PostgreSQL je historicky doložené 20. 12. 2026. Kompletní dekódování telegramů zůstává neimplementované |
| Závislosti | Mosquitto, PostgreSQL, datový kontrakt; E1 mapování HOTOVO · IZOLOVANĚ OVĚŘENO |

## 7. Ingest knihovna a datový kontrakt

| | |
| --- | --- |
| Stav | IMPLEMENTOVÁNO · IZOLOVANĚ OVĚŘENO (knihovna TX1/TX2 + E1 ACK mapování). Historické běhy 19. 12. 2026 a 22. 12. 2026 zůstávají datované. E2.3 writer IMPLEMENTOVÁNO · IZOLOVANĚ OVĚŘENO 19. 12. 2026 |
| Implementováno | `app/backend/sjv_ingest/*` (contract, trusted_esp, evaluator, telegram persist, recovery, ack, ack_loader, ack_sweep, mqtt_rejection, …). TX2 po CRC zapisuje `raw_telegrams` / `decode_queue` / keeper. Vadný CRC ukládá `crc_error` bez těchto řádků. ACK posílá `invalid`. MQTT pre-TX1 rejection writer je v knihovně |
| Soubory | `app/backend/tests/test_application_ack.py`, `ingest_raw_queue_tests.py`, další IT suites v `app/backend/tests/` |
| Chybí | API, kompletní dekódování telegramů, runtime decode worker a ukládání dekódovaných odečtů a Sontex HCA. Collector je ve zdrojovém kódu a izolované MQTT testy včetně E3 prošly. Historicky 28. 12. 2026 byl collector na testovacím VPS nasazený. Dne 31. 12. 2026 byl produkční příjem a uložení telegramů **PROVOZNĚ OVĚŘENO**. Aktuální stav běžícího collectoru zůstává samostatně ověřitelný stav |
| Další krok | ověřit aktuální stav běžícího collectoru. Produkční příjem a uložení telegramů z 31. 12. 2026 už není budoucí úkol. Historicky 28. 12. 2026 byl collector na testovacím VPS nasazený. Compose definice je připravená. Neměnit envelope/topic bez [decisions.md](decisions.md). K1 PostgreSQL je historicky doložené 20. 12. 2026 |
| Závislosti | PostgreSQL schema 0001–0034 |

## 8. Normalizace a ukládání odečtů

| | |
| --- | --- |
| Stav | ČÁSTEČNĚ · M1–M3 + R31 schema HOTOVO v kódu · writer enqueue PLÁNOVÁNO |
| Implementováno | Alembic **0017** je dílčí historický stav etapy R31 schema, ne aktuální Alembic head. Dále: readings/provenience; daily + trigger; fronta + enqueue; `raw_telegram_daily`; **M3** close; **R31** instalace/výměny/ověření; 0032 vchody a mapování bytů; 0033 databázová podpora registru |
| Chybí | Runtime decode worker; AES v provozu; writer reading+enqueue; provozní close scheduler; hodinová historie záměrně **není** cílem. Migrace 0040 dává `sjv_worker` lookup a čtení obálek, worker sám ale není. Keeper má v SQL 36měsíční `sjv_retain_raw_telegram_daily`. Scheduler `maintenance.sh` chybí. Základní wmbusmeters 3.1.1 je laboratorně ověřený. Zdrojový driver `sontex868` a build context jsou v repozitáři. Vlastní image byl sestaven 31. 12. 2026 na aktuálním produkčním VPS; samostatný test zatím neprošel. Samotná image není funkční integrační pipeline. Viz [wmbusmeters-sontex.md](wmbusmeters-sontex.md) |
| Další krok | Etapa A: registrace měřidel, decode worker, writer reading→enqueue, provozní close, údržba. Historické interní názvy Etapa D/I nejsou aktuální plán. R31 schema je v `f792256` |
| Závislosti | `sjv_keys`, app-kek; plán [data-model-r39-implementation-plan.md](data-model-r39-implementation-plan.md); Q11 A; R31 |
| Retence telegramů | **Schválené R39:** poslední telegram dne / **36 měsíců** (+ keeper). **SQL dnes:** unikáty `raw_telegrams` stále 24m (`sjv_retain_ingest_month`) — otevřený implementační nesoulad. Keeper `raw_telegram_daily` má 36měsíční funkci `sjv_retain_raw_telegram_daily`. Scheduler `maintenance.sh` **NEIMPLEMENTOVÁNO**. Odečty, denní historie, instalace/výměny/ověření = trvale |

## 9. Backend API

| | |
| --- | --- |
| Stav | NEIMPLEMENTOVÁNO. Web se v etapě A neimplementuje |
| Implementováno | Žádný FastAPI/HTTP server v `app/backend` |
| Chybí | Compose služba, routy Traefik už mají stub cíle |
| Další krok | Etapa D až po ověřené datové části a etapě C. Požadavky budoucí administrace zůstávají, UI se teď nerealizuje |
| Závislosti | PostgreSQL, secrets |

## 10. Webové rozhraní

| | |
| --- | --- |
| Stav | NEIMPLEMENTOVÁNO |
| Implementováno | Traefik route šablony; žádný `app/frontend/` |
| Chybí | React/nginx image |
| Další krok | Až etapa D, po etapě C |
| Závislosti | Backend, BasicAuth/admin model |

## 11. Autentizace a autorizace

| | |
| --- | --- |
| Stav | ČÁSTEČNĚ |
| Implementováno | Traefik dashboard BasicAuth (`create-dashboard-user.sh`); DB role; MQTT dynsec role model; `auth_resolve` v ingest |
| Chybí | Aplikační uživatelé, admin API auth |
| Další krok | Navázat na backend |
| Závislosti | decisions R* k rolím |

## 12. Správa měřidel a zařízení

| | |
| --- | --- |
| Stav | Registr měřidel je implementovaný v databázovém modelu a v knihovně `sjv_registry`. Ve zdrojovém checkoutu je jednorázový importní nástroj `sjv_meter_import`; provozní registrace a administrátorské UI zůstávají neověřené. `initial_value` smí být NULL jen na první historické instalaci. HCA tabulky a migrace 0036 jsou ve zdrojovém kódu a izolovaně ověřené 30. 12. 2026. Izolované ověření není produkční nasazení ani důkaz, že tyto objekty existují na živé DB. Migrace 0036 poskytuje HCA úložiště, sama však nezavádí runtime writer. Runtime Sontex decoder/writer a ukládání skutečných HCA telegramů stále nejsou implementované. Snapshot odděluje `current_consumption_hca`, `consumption_at_set_date_hca` a registry 48–65. Profil 48–65 není měsíční spotřeba, nesmí plnit installation `initial_value` a nesmí se zapisovat jako kumulativní nebo intervalové odečty. Centrální radio filtr je v orchestrátoru |
| Implementováno | tabulky `meters` / `meter_external_ids` / instalace / výměny / ověření; `sjv_keys`; `meter_ingress_filter`; knihovna `app/backend/sjv_registry`. Výrobce rádiové identity je `meters.manufacturer_code`. Rádiové A-field ID je `meters.wmbus_id`. Výrobní číslo je `meter_external_ids` na streamu `nameplate`. Složený klíč je `meters.meter_key` o přesně 6 bajtech: normalizované M-field 2 B + A-field ID 4 B v kanonickém pořadí. Přijaté A-field ID leží na `frame[4:8]`; kanonické `wmbus_id char(8)` je 8 lowercase hex znaků těch bajtů v opačném pořadí (`70 68 78 04` → `04786870`). `wmbus_version` a `wmbus_type` do klíče nevstupují. AES klíče jsou od migrace 0040 v `meter_aes_keys`. Registrace a instalace jsou dvě operace. První klíč se ukládá atomicky s měřidlem. Rotace je samostatná operace. Import bez doloženého počátku uloží klíč jako `undocumented`. `sjv_api` AES obálky nečte a do `meter_aes_keys` přímo nezapisuje. Na `meter_external_ids` má sloupcový `INSERT (meter_id, source_stream_id, external_id)` a `SELECT (id, meter_id, source_stream_id, external_id)`. Na `source_streams` má `SELECT (id, code)`. `sjv_api` nemá obecný `UPDATE` ani `DELETE` na `meters`. Zámky měřidel provádí `SECURITY DEFINER` funkce `public.sjv_registry_lock_meters(bigint[])` vlastníka `sjv_owner` |
| Otestováno | Historicky: `test_meter_keys.py` v `./scripts/test.sh` 19. 12. 2026; `r31_meter_registry_tests.py` v `isolated-schema-test.sh` 19. 12. 2026 |
| Chybí | provozní ověření registrace a importu; administrátorské UI; provozní registrace. Ověření, auditované opravy, správa budov, vchodů a bytů a aplikační API zůstávají otevřené |
| Další krok | Pořadí etapy A je v [next-steps.md](next-steps.md). Historický název Etapa D z 15. 12. 2026 není aktuální etapa D webu |
| Závislosti | app-kek soubor (`/docker-data/infrastructure-sjv/secrets/app-kek`, mód 600/400) |

## 13. ESP32 firmware

| | |
| --- | --- |
| Stav | ČÁSTEČNĚ mimo repo (report 15. 12. 2026) · v tomto repo PLÁNOVÁNO |
| Implementováno | Docs: `firmware-design.md`, `receiver-implementation.md`; T3S3 firmware (mimo repo) předává telegramy se CRC |
| Chybí | Zdrojový kód firmwaru **v tomto** repozitáři; produkční fronta/ACK na cílovém T-ETH |
| Další krok | Serverová větev neblokovat; E2E nejdřív s T3S3; T-ETH SX1262 Shield až po dodání |
| Závislosti | Hardware T-ETH-Elite / T3S3, wM-Bus |

## 14. Wireless M-Bus a rádio

| | |
| --- | --- |
| Stav | ČÁSTEČNĚ (report) · CC1101 návrh; SX1262 referenčně na T3S3 |
| Implementováno | Dokumentace; backend očekává původní telegramy včetně CRC; T3S3+SX1262 publikuje CRC telegramy (report) |
| Chybí | LoRa Shield SX1262 pro T-ETH-Elite (objednán); produkční RF stack v repo |
| Další krok | ověřit aktuální stav běžícího collectoru. Produkční příjem a uložení telegramů z 31. 12. 2026 už není budoucí úkol. Kompletní dekódování telegramů zůstává neimplementované. Historický název Etapa G není aktuální plán |
| Závislosti | Přijímač, broker, collector |

## 15. LTE záložní připojení

| | |
| --- | --- |
| Stav | ČÁSTEČNĚ (report: T-A7670E zprovozněn) · kód v repo PLÁNOVÁNO |
| Implementováno | Návrh ve firmware docs (Ethernet primární, LTE záloha, fronta); HW konektivita reportována funkční |
| Chybí | Firmware/kód v repo; provozní failover ověření vůči MQTT kontraktu |
| Další krok | Nepřepínat sem, dokud serverová větev neblokuje |
| Závislosti | Modem, SIM, politiky |

## 16. Zálohování a obnova

| | |
| --- | --- |
| Stav | HOTOVO (repo implementace) · 27. 12. 2026 doložená lokální příprava a Restic snapshot, nikoli obnova · N2 **HOTOVO · PROVOZNĚ OVĚŘENO NA TESTOVACÍM VPS** 20. 12. 2026 · `restic check` a `pgbackrest verify` **PROVOZNĚ OVĚŘENO** · `last-restorable` je evidence úspěšného snapshotu, nikoli test obnovy |
| Implementováno | `scripts/backup.sh` vytváří jen lokální přípravu; denní Restic vlastní `sjv-backup`; kontrola snapshotu ověřuje přípravu, pgBackRest label, shodné kopie metadat včetně `archive.info`, archive ID a SHA1 celého WAL rozsahu backupu; `scripts/restore-test.sh` je one-shot N2 test; `compose/30-backup.yml` včetně `group_add: "999"`; `init-backup.sh`; pgBackRest v PG image |
| Umístění A (VPS) | cílová cesta `/docker-zaloha/backups/infrastructure-sjv` na samostatném Incus volume. Historicky doložená lokální příprava 27. 12. 2026 `20261227T203228Z-1087011-15826` vznikla ještě na `/docker-data/backups/infrastructure-sjv`. Historicky 20. 12. 2026 příprava `20261220T065832Z-3913888-20855`; N2 obnovil zálohu `20261220-120257F` z lokálního pgBackRest. `pgbackrest --stanza=sjv --repo=1 verify` PASS |
| Umístění B (PC) | aktuálně doložený snapshot 27. 12. 2026 `44f173ce63914881a13e495b45893d6a0d55d4331e989f78baf6d31165471f16`, tag `sjv-daily-prep-20261227T203228Z-1087011-15826`. Historicky 20. 12. 2026: starší částečný snapshot `6ed56e7ca14702e44cac0d1483ef29e4a27ef5c39e7d186824264882dc5ba951` a novější snapshot `b482eacc955644452a2b35200bc22b5257eec36e0432ad6a687400d95c90f015` se starší přípravou. `restic check` PASS, 1116/1116. Obnova ze vzdálené kopie neověřená; LAN IP/porty dál k doplnění |
| Denní Restic zdroje | `/backup/pgbackrest` + `/backup/preparations/<id>` (ne kořenové `dumps`/`files`). `backup.sh` denní snapshot nespouští |
| WAL Restic | `/backup/pgbackrest/archive`; skip při prázdném archivu |
| Stavové soubory | `backup-last-success.json` potvrzuje lokální přípravu. `backup-last-restic.json` scheduler neaktualizuje. `sjv-backup-last-restorable.json` potvrzuje kontrolu snapshotu včetně pgBackRest labelu, archive ID a SHA1 celého WAL rozsahu backupu; obnovitelnost nepotvrzuje |
| Obnova | N2 20. 12. 2026: fyzická obnova, `pg_amcheck` a logická obnova dumpu na testovacím VPS. Produkční `restore.sh` chybí. N2 neověřuje automaticky obnovu celého Restic snapshotu. `restic check` a `pgbackrest verify` jsou kontroly repository, ne obnova |
| Chybí | Obnova celého Restic snapshotu do izolovaného prostředí; PITR na zvolený čas; obnova ze vzdálené kopie na domácím PC; produkční restore runbook a `restore.sh`; dynsec v preparations; doložené PC IP/porty |
| Další krok | Skutečná obnova celého Restic snapshotu do izolovaného prostředí. N2, `restic check` a `pgbackrest verify` jsou dokončené a celou zálohovací strategii neuzavírají. [troubleshooting.md](troubleshooting.md#restic-daily-zero-files) |
| Závislosti | rest-server, secrets, běžící plánovač; PG pro smysluplný WAL |

**Pravidlo:** vznik Restic snapshotu ≠ úspěšná záloha (musí být zpracované zdroje + restorable evidence). Rozlišovat připraveno / nakonfigurováno / provedeno / obnoveno (R39).

## 17. Monitoring a alerting

| | |
| --- | --- |
| Stav | ČÁSTEČNĚ |
| Implementováno | Compose healthchecks; heartbeat `sjv-backup`; CrowdSec metrics příkazy v docs |
| Chybí | `backup-status.sh --alert`, SMTP notifikace, produktové timery |
| Další krok | Po stabilních zálohách |
| Závislosti | E7 SMTP |

## 18. Testování a CI

| | |
| --- | --- |
| Stav | HOTOVO (lokální sady) · CI PLÁNOVÁNO |
| Implementováno | `scripts/test.sh`, `shellcheck.sh`, `isolated-backend-unit-test.sh`, `isolated-schema-test.sh`, `isolated-mqtt-collector-test.sh`, dynsec/backup fixtures |
| Spuštění | Integrační ověření běží na VPS. Cursor testy nespouští. Technicky: `./scripts/test.sh` nebo `--static`; IT: `./app/backend/tests/isolated-schema-test.sh`; MQTT: `./app/backend/tests/isolated-mqtt-collector-test.sh` |
| Pokrytí | Statika, env, deploy render, dynsec, backup logika, ingest unit v dočasném image, izolované schema IT, izolované MQTT collector testy |
| Nepokryto | Live Traefik ACME, provozní Mosquitto E2E, ESP HW, rest-server E2E, CI, aktuální stav běžícího collectoru. Historicky 28. 12. 2026 collector na testovacím VPS běžel. Dne 31. 12. 2026 byl produkční příjem a uložení telegramů **PROVOZNĚ OVĚŘENO** |
| Poslední výsledek | Aktuální evidence je na začátku dokumentu: zdrojový head `0043_decode_d5_allowlist`, Alembic head produkční databáze **NEOVĚŘENO**, image wmbusmeters sestavený 31. 12. 2026, produkční příjem a uložení telegramů **PROVOZNĚ OVĚŘENO** 31. 12. 2026 se SQL kontrolou 2 699 uložených telegramů z 90 různých měřidel. Historická evidence 28. 12. 2026: živá testovací DB `0034_provision_role`, role `sjv_provision` ověřená na tehdejším testovacím VPS, společný endpoint `esp-mqtt` založený, databázová registrace `esp32-test` ověřená a resolver s topic guardem přímo ověřený v `sjv-collector`. Záloha 27. 12. 2026 zůstává poslední doloženou historickou přípravou a snapshotem testovacího prostředí. Historicky: 2026-12-27 evidence checkoutu 0034 při živé DB 0033. 2026-12-26 evidence headu 0033. 2026-12-22 izolované ověření headu `0032_building_entrances`. 2026-12-20 VPS: N2 restore test PASS, run_id `20261220T132156Z-368518`, backup_label `20261220-120257F`. `restic check` PASS, 1116/1116. `pgbackrest --stanza=sjv --repo=1 verify` PASS. Téhož dne E3 izolovaný MQTT harness PASS. 2026-12-19: `test.sh`, schema IT na headu 0031. Viz [project-state.md](project-state.md) |
| Další krok | Skutečná obnova celého Restic snapshotu do izolovaného prostředí. Záloha 27. 12. 2026 tento restore test nenahrazuje. Potom evidence měřidel, dekódování a ověření aktuálního stavu běžícího collectoru. Produkční příjem a uložení telegramů z 31. 12. 2026 už není budoucí úkol. Historicky 28. 12. 2026 jsou na testovacím VPS doložené migrace 0034, ověření role, založení `esp-mqtt` a databázová registrace `esp32-test`. Testovací databázové počty se do produkční evidence nepřenášejí. Alembic head produkční databáze zůstává **NEOVĚŘENO**. Schválený opakovatelný runbook vytvoření endpointu zůstává otevřený. N2, `restic check` a `pgbackrest verify` jsou historicky doložené 20. 12. 2026. Testovací PostgreSQL je historicky doložená 20. 12. 2026 |
| Závislosti | Host `python3`, `shellcheck`; IT potřebuje Docker CLI + daemon |
