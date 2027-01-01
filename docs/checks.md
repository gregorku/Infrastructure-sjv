# Kontroly a testy

Stav: aktuální práce probíhá na produkčním VPS · evidence 31. 12. 2026. Hostname `sjv-monitoring` sám o sobě prostředí neurčuje. Zdrojový kód má Alembic head `0043_decode_d5_allowlist`. Řetěz `0001`–`0043` je lineární. Dne 30. 12. 2026 úspěšně proběhl izolovaný integrační testovací běh až do 0039 · **IMPLEMENTOVÁNO · IZOLOVANĚ OVĚŘENO**. Izolované testy nejsou důkazem nasazení na živou databázi a nedokládají head 0043. Alembic head produkční databáze je **NEOVĚŘENO**. SQL kontrola 31. 12. 2026 doložila 2 699 uložených telegramů z 90 různých měřidel a head tím nedoložila. Historický poslední doložený stav živé testovací DB `sjv` je `0034_provision_role` · ověřeno 28. 12. 2026; tento údaj se na produkční databázi nepřenáší. Izolované ověření 30. 12. 2026 živou databázi neověřuje. Migrace 0035–0043 na produkční databázi jako aplikované doložené nejsou. Historický izolovaný běh 29. 12. 2026 patřil tehdejšímu headu 0036. Runtime Sontex decoder/writer a ukládání skutečných HCA telegramů stále nejsou implementované. Registry 48–65 představují historický profil, nikoliv denní odečty nebo měsíční spotřebu. Nesmí se automaticky používat jako installation `initial_value` ani jako denní kumulativní odečet. Migrace 0034 je historicky provozně aplikovaná na testovací DB k 28. 12. 2026, nikoli automaticky na produkci. Role `sjv_provision` na historické živé testovací DB existovala · provozně ověřeno 28. 12. 2026. Stav produkční databáze je **NEOVĚŘENO**. Historické izolované ověření `0032_building_entrances` zůstává datované 22. 12. 2026. Historická provozní migrace živé testovací DB na `0033_meter_registry_api` zůstává datovaná 26. 12. 2026. Historické schéma 0031 a K1 migrace živé testovací DB 20. 12. 2026 zůstávají datované. Collector je IMPLEMENTOVÁNO a v Compose includovaný. Dne 28. 12. 2026 byl na historickém testovacím VPS nasazený. Dne 31. 12. 2026 collector na produkčním VPS zpracoval zprávy z `esp32-test`, dokončil TX1 a TX2 a publikoval Application ACK · **PROVOZNĚ OVĚŘENO**. SQL kontrola doložila 2 699 uložených telegramů z 90 různých měřidel. Aktuální stav běžícího collectoru zůstává samostatně ověřitelný stav. Izolovaný PASS není provozní ověření celého sběrového řetězce. Migrace 0034 tento řetězec nedokončuje. `./scripts/test.sh` spouští recovery, ACK sweep a meter-key testy v dočasném Docker image. `docker compose config` se spustí jen když je CLI k dispozici a nic nespouští. Poslední doložený VPS `test.sh` 19. 12. 2026: **1017 passed, 0 failed, 1 skipped**. Poslední doložený izolovaný MQTT harness včetně E3: 20. 12. 2026 PASS.

Pracovní postup: ChatGPT analyzuje, navrhuje změny a kontroluje výsledky. Cursor na notebooku upravuje zdrojové soubory a dokumentaci a testy nespouští. Notebook kontroluje diff a Git stav. Integrační testy a ověření běží na VPS. Commit a push až po kontrole a výslovném schválení. Tabulka níže popisuje, kde lze skript technicky spustit; skutečně používaný postup testuje na VPS.

## Přehled

| Příkaz | Kde | Mění soubory | Účel |
| --- | --- | --- | --- |
| `./scripts/test.sh` | VPS s Dockerem; `python3` a `shellcheck` na hostiteli | jen `.test-tmp/` a vlastní dočasné backend unit-test objekty | statika, env, skripty, dynsec, backup logika, ingest kontrakt, recovery, ACK sweep, meter-key, registry, decode, D5 |
| `app/backend/tests/isolated-backend-unit-test.sh` | volané z `test.sh`; VPS s Dockerem | jen objekty s labely tohoto běhu | dočasný `Dockerfile.test` image pro recovery, ACK sweep, meter keys, registry, decode a `test_sjv_decode_d5.py` |
| `app/backend/tests/isolated-schema-test.sh` | VPS s Dockerem; technicky i jiný stroj s Dockerem | jen vlastní dočasné Docker objekty a `sjv-alembic-itest.*` | jednorázový integrační test migrací a recovery |
| `app/backend/tests/isolated-mqtt-collector-test.sh` | VPS s Dockerem; technicky i jiný stroj s Dockerem | jen vlastní dočasné Docker objekty, image a `/tmp/sjv-mqtt-collector-*` | jednorázový izolovaný test MQTT collectoru proti disposable PostgreSQL a Mosquitto |
| `./scripts/shellcheck.sh` | kde je ShellCheck | ne | lint Bash |
| `sudo ./scripts/check-env.sh` | aktuální VPS, na kterém se skripty spouštějí | ne | ověření runtime `.env` a práv |

`test.sh` nepotřebuje root ani `/docker-data`. Recovery, ACK sweep a meter-key testy potřebují lokální Docker daemon a sestaví dočasný image z `Dockerfile.test` a `uv.lock`. `isolated-backend-unit-test.sh prepare STATE_DIR` chybějící pracovní adresář bezpečně vytvoří s právy 700. Existující bezpečný adresář použije. Symlink, nebezpečnou cestu a existující cestu, která není adresářem, odmítne. `run` a `cleanup` dál vyžadují už připravený existující adresář. Hostitelské `uv` ani Python balíčky `psycopg` / `cryptography` se neinstalují. Ingest kontrakt dál běží hostitelským `python3`. Skončí nenulovým kódem, pokud selže kterýkoli test. Přeskočené testy vypíše jako `SKIP` s důvodem a nepočítá je jako úspěšné.

`isolated-schema-test.sh` je jednorázová kontrola, ne produkční služba. Sestaví dočasný image z `app/backend/Dockerfile.test` (zamčené závislosti z `uv.lock`), spustí dočasné PostgreSQL 19.0 ve vlastní síti a Alembic i Python testy provede jen uvnitř toho image. Hostitelský Debian neinstaluje `uv`, Alembic, SQLAlchemy ani testovací Python balíčky. Po běhu maže jen objekty s vlastním run ID.

Provozní skripty `python3` ani `shellcheck` nevolají a `check_environment` je nevyžaduje. Kompletní běh `test.sh` na Debianu 13 potřebuje na **hostiteli** `python3`, `shellcheck` a lokální Docker daemon (ne v produkčním kontejneru):

```bash
apt-get install python3 shellcheck
```

`Dockerfile.test` používají `isolated-schema-test.sh`, `isolated-mqtt-collector-test.sh` i dočasný backend unit-test image v `test.sh`. Hostitelské `.venv` pro tyto unit testy není potřeba.

Chybějící `python3` ukončí krok kontraktu ingestu chybou a text pojmenuje balíček `python3`. Chybějící `shellcheck` nechá `shellcheck.sh` skončit kódem 3 a doporučí `apt-get install shellcheck`. `test.sh` tento krok přeskočí a dál doporučí `apt-get install python3 shellcheck`. Ostatní testy a bezpečnostní kontroly pokračují.

## Co ověřuje `test.sh`

### Statické kontroly

- `bash -n` všech shell souborů.
- Hlavička `#!/usr/bin/env bash`; vstupní skripty mají `set -Eeuo pipefail`, chybový trap a jsou spustitelné.
- Zakázané konstrukce: `eval`, `set -x`, `curl | sh`, `chmod` zapisovatelný pro všechny nebo rekurzivní, `sudo`, příkazy `docker`, `zfs`, `zpool`, `incus`, `nixos-rebuild`, `restic`, `rest-server`, `wg`, `nft`, `iptables`, `systemctl`, výpis proměnných `*PASSWORD*`, `*SECRET*`, `*TOKEN*`, `source` souboru `.env`, rekurzivní `rm` mimo úklid v `test.sh`. Každý detektor se nejdřív ověří na vzorku, který musí zachytit.
- Hygiena repozitáře: žádný `.env` ani soubory podobné tajemstvím v checkoutu, `.gitignore` je pokrývá, názvy dokumentů malými písmeny, žádný tag `latest` v `.env.example` a `config.sh`.
- `.env.example`: dá se načíst, má stejné klíče jako `ENV_POLICY`, neobsahuje tajemství ani skutečnou doménu. `SJV_DOMAIN` a `MQTT_HOSTNAME` jsou uživatelské a v šabloně mají `example.com` a `mqtt.example.com`. Čtyři projektové podsítě jsou `172.20.0.0/24` až `172.23.0.0/24`. Validátor šablonu odmítne a po doplnění ostatních hodnot odmítne i samotná dokumentační jména.

### Knihovna `.env`

- Parser: duplicitní klíč, `export`, malá písmena v klíči, řádek bez `=`, CRLF, nebezpečné znaky a symlink jsou odmítnuté. Hodnota `$(…)` se nespustí.
- Sítě: platné a neplatné CIDR, překryvy, privátní a veřejné adresy.
- Validace: chybějící a neznámé proměnné, placeholdery, dokumentační hostname, obecné DNS jméno, pevné hodnoty, čtyři projektové sítě a brány, překryv s `10.10.10.0/24`, `10.100.101.0/24`, `10.110.110.0/24`, `10.120.120.0/24` a `172.17.0.0/16`, allowlist, režimy TLS a PROXY protokolu, publikace administrace Traefiku, účty PostgreSQL a MQTT, hesla, retence ingestu, restic, SMTP, logy, odkazy na image s digestem, `POSTGRES_IMAGE` jen jako `postgres:19.0` s digestem a `PGBACKREST_VERSION` jen `2.60.1`. Chybové zprávy neobsahují tajné hodnoty.
- Synchronizace: vytvoření s právy 600, generování různých tajemství bez výpisu, opakovaný běh bez přepisu a bez zálohy, zachování uživatelských hodnot a tajemství, obnovení hodnot `framework` po záloze, zúžení práv `.env` a záloh, odmítnutí nečitelného `.env`, symlinku, zapisovatelného adresáře a vadného `.env.example`.

### Skripty v testovacím režimu

- Pojistka `SJV_TEST_BASE_DIR`: jen přesně `.test-tmp/<běh>/base` uvnitř checkoutu. Cesta se neporovnává jako regulární výraz. Symlink v kterékoli složce, `atest-tmp` i `//test-tmp` jsou odmítnuté.
- `init.sh`: adresáře a práva, kopie `.env.example`, žádný `.env`, opakovaný běh beze změny, zúžení práv, odmítnutí symlinku. `postgresql` je v `DEPLOY_ITEMS`. Synchronizace zkopíruje `Dockerfile`, `pgbackrest.conf` a `docker-entrypoint-initdb.d` do stacku. Druhý běh tyto shodné soubory nemění. Compose `context: ../postgresql` po kopii míří na `/docker-data/stacks/infrastructure-sjv/postgresql`, ne do datového adresáře. `/docker-data` test nesáhne.
- `update-env.sh`: vytvoření `.env`, výpis placeholderů a dokumentačních jmen, opakovaný běh beze změny souborů i adresářů, zachování doplněných hodnot včetně `SJV_DOMAIN` a `MQTT_HOSTNAME`, záloha před obnovou hodnoty `framework`, zámek proti souběhu, odmítnutí zastaralé kopie `.env.example`.
- `update-env.sh` a `check-env.sh` volají `require_runtime_mounts` dřív, než sáhnou na `.env`. Bez mountpointu `/docker-data` nebo `/docker-zaloha` nic nezapíšou a nezaloží adresář.
- `check-env.sh`: odmítne `example.com` a `mqtt.example.com` jako produkční domény a spolu s nimi ostatní chyby, práva 644 u `.env` i záloh, osiřelý `.env.tmp.*`, visící symlink `.env` v checkoutu a nebezpečný allowlist; přijme kompletní konfiguraci; nikdy nic nezmění a nevypíše tajemství.
- Compose a konfigurace: v repozitáři není `docker.sock`, bouncer klíč není proměnná `.env`, gitová šablona admin portu nic nepublikuje. Image mají tag i digest podporované řady, plugin má verzi a sha256 katalogového zipu. `sjv-postgresql` je jen na `sjv-internal`, bez publikovaného portu, s `pg_isready`, checksums a rolemi bez superuser oprávnění. Členství `pgbackrest` v `pg_checkpoint`, `pg_read_all_settings` a `pg_read_all_stats` má `INHERIT TRUE`. Grant bez této volby test odmítne. Samostatně musí být `EXECUTE` na `pg_backup_start(text, boolean)`, `pg_backup_stop(boolean)`, `pg_create_restore_point(text)` a `pg_switch_wal()`. Jiná signatura nebo chybějící grant testem neprojde. Členství v `pg_checkpoint` toto `EXECUTE` nenahrazuje. `docker compose config` se spustí jen když je nainstalované Docker CLI.
- Plán sítí bez Docker démona: `sjv-internal` a `sjv-mqtt-admin` jsou interní, `sjv-mqtt` není interní, cizí síť se nemění, překryv zastaví vytvoření, shodná označená síť se nezakládá znovu. Traefik není na `sjv-egress`, CrowdSec není na `sjv-proxy`. PostgreSQL není na `sjv-mqtt-admin`. Mosquitto je na `sjv-internal`, `sjv-mqtt-admin` a `sjv-mqtt`, není na `sjv-proxy` ani `sjv-egress`, a diagnostický port publikuje jen jako `10.10.10.20:1883:1883`. Veřejný port `8883` Mosquitto nepublikuje. Jiná Compose služba `sjv-mqtt` nepoužívá.
- `wmbusmeters` je v `DEPLOY_ITEMS`. `init.sh` zkopíruje celý build context. `Dockerfile`, `build.sh`, `pins`, `.dockerignore` a `drivers/sontex868.xmq` se musí shodovat s checkoutem. Compose fragment používá tag `infrastructure-sjv/wmbusmeters:3.1.1-sontex868`, služba zůstává pod profilem `wmbusmeters`, nemá `build` ani publikovaný port a `deploy.sh` ji nespouští. Opakovaná synchronizace shodné soubory nemění a datový adresář nepřepisuje. `build-wmbusmeters.sh --help` projde. V testovacím režimu skript skutečný build odmítne. Chybějící nebo změněný runtime context skončí pokynem spustit `init.sh`. Izolovaný test na `/docker-data` nesáhne.
- Statické kontroly povolí `docker build` jen ve funkci `docker_build_wmbusmeters`. Nové skripty nesmí obsahovat přímý Docker příkaz. `docker_compose` zůstává omezený na `up`. `deploy.sh` nesmí obsahovat build ani wmbusmeters. Nové skripty patří do `bash -n` a ShellCheck.
- `test.sh` image nestaví a runtime smoke test ani test ovladače nespouští. Ty patří `test-wmbusmeters.sh` na aktuálním produkčním VPS po skutečném sestavení. Během sestavení image spouští `wmbusmeters/build.sh` upstream `tests/test_generated_tests.sh` a `tests/testit.sh` jen nad testy projektového driveru `sontex868`. Statický PASS není ověření image. Sestavení image, runtime smoke test, test ovladače na veřejném upstream telegramu a ověření pěti skutečných SJV telegramů jsou samostatné výsledky. Dne 31. 12. 2026 sestavení image na aktuálním produkčním VPS prošlo po opravě Zlib a SIGPIPE 141. Smoke test, kontrola verze a dostupnost driveru `sontex868` prošly. Veřejný telegram selhal na `set_date` s výstupem `BAD_RULE_SET_DAY(...)` místo očekávaného `01.07.`. Hexadecimální zápis mapy `SET_DAY` je NEOVĚŘENO. SJV telegramy v repozitáři nejsou a zůstávají NEOVĚŘENO. Samotná image není funkční integrační pipeline. `test-wmbusmeters.sh` potřebuje hostitelský `jq` v Debian prostředí skriptů SJV, ne automaticky na fyzickém NixOS hostiteli a ne v runtime image wmbusmeters. Před testem: `sudo apt-get update` a `sudo apt-get install -y jq`. Skript balíček sám neinstaluje a při chybějícím `jq` skončí chybou.
- `deploy.sh --render-only` v testovacím režimu vykreslí Traefik bez Docker provideru, s file providerem, allowlistem, limity rotace `traefik.log` a budoucími routami API a webu. Middleware bounceru chybí, dokud nevznikne soubor klíče s právy 600. Druhé vykreslení soubor nemění. `--render-only` nezaloží `access.log` a Docker nezavolá. Plný `deploy.sh` v testovacím režimu skončí před Dockerem. Jeho jediný Compose příkaz je `docker_compose up -d traefik crowdsec sjv-backup`, bez `--build` a bez PostgreSQL. `access.log` se v pořadí skriptu zakládá až po návratu `--render-only` a před tímto příkazem. Samostatná příprava chybějícího `access.log` založí prázdný soubor s právy 640, existující obsah nechá, symlink odmítne a na `/docker-data` nesáhne. `compose/30-backup.yml` a `compose/40-postgresql.yml` v `compose.yml` zůstávají.
- Healthcheck CrowdSec v Compose je `cscli lapi status`. Traefik na něj dál čeká přes `service_healthy`.
- `sjv-backup` je v `compose/30-backup.yml`, jen na `sjv-egress`, bez portu, s `pgbackrest/` a `preparations/` pouze pro čtení. `scripts/backup.sh` publikuje přípravu a denní snapshot vytváří výhradně plánovač. Testy ověřují validaci `current`, manifestu, ID, skutečných souborů, jedinečného tagu a dohledání snapshot ID i manifestu v snapshotu. Dále ověřují plán `wal`, zámky proti souběhu, zákaz `forget`, `prune` a vypnutí TLS, předání `--cacert`, nečinnost bez hesla REST serveru, přeskočení prázdného WAL archivu, heartbeat během dlouhé zálohy a ukončení procesu heartbeatu. Produkční repozitář se nekontaktuje. Sestavení image a `flock` uvnitř něj se spustí jen když je k dispozici Docker nebo Podman.
- Rotace `access.log`: práh velikosti a stáří, copytruncate se stejným inode, vlastníkem a právy, archiv 640, retence 14, odmítnutí symlinku, úklid po selhání gzipu a ponechání souboru mimo adresář logů. `traefik.log` skript nemění.
- Zápis klíče smaže jen svůj dočasný soubor. Výstup klíč neobsahuje.
- `set-decode-d5-password.sh` v izolovaném běhu používá stub Docker. Ověří stavy role `missing`, `unready`, `unset` a `set`, odmítnutí členství, předání hesla jen přes stdin, absenci hesla v argv i logu, odmítnutí extra argumentů, odmítnutí testovacího režimu a zachování chybového stavu `psql`. Statická kontrola ověří pevný kontejner `sjv-postgresql`, roli `sjv_decode_d5`, atributy migrace 0042 a zákaz obecného Docker přístupu k PostgreSQL.

### Kontrakt ingestu, TX1 recovery, ACK sweep a meter-key (unit)

- `app/backend/tests/test_ingest_contract.py` běží přes hostitelský `python3` a standardní `unittest`. Pytest v projektu není. Test neotevírá PostgreSQL ani kontejner. Selhání kteréhokoli případu ukončí `test.sh` nenulovým kódem. Chybějící příkaz `python3` skončí stejnou chybou a text pojmenuje balíček `python3`. Výstup nepíše bajtkód do repozitáře.
- `app/backend/tests/test_recovery.py`, `test_ack_sweep.py` a `test_meter_keys.py` běží v dočasném `Dockerfile.test` kontejneru: `--network none`, checkout jen pro čtení, závislosti z image venv. Hostitelský Python tyto tři sady nespouští. `test_recovery.py` ověřuje SQL stránkování / keyset, klasifikaci výjimek a SQLSTATE, validaci `batch_size` a CLI exit kódy. Periodickou orchestraci recovery netestuje — ta v repozitáři není.

## Testy, které `test.sh` nespustí

| Test | Důvod | Jak ověřit |
| --- | --- | --- |
| `.env` jiného vlastníka | `test.sh` ho spustí, jen když běží jako root | jinak je poctivě přeskočený |
| ShellCheck | balíček `shellcheck` chybí | `./scripts/shellcheck.sh` skončí kódem 3 a doporučí `apt-get install shellcheck`. `test.sh` krok přeskočí |
| `require_mountpoint` v testovacím režimu | testovací režim ho přeskakuje | bez `SJV_TEST_BASE_DIR` a bez `/docker-data` musí `init.sh`, `update-env.sh` i `check-env.sh` skončit chybou a nic nevytvořit. Chybějící nebo nepřipojený `/docker-zaloha` se odmítne stejně; záložní adresář se na kořenovém souborovém systému nezaloží |
| Izolovaná záloha a obnova pgBackRest | `test.sh` nespouští databázový kontejner | ruční běh jen v dočasném adresáři, mimo `/docker-data`. Poslední úspěch je 20. 11. 2026 a postup je v [operations.md](operations.md#záloha-a-obnova-postgresql) |
| Sestavení a ověření wmbusmeters | `test.sh` image nestaví a runtime image nespouští | na aktuálním produkčním VPS po `init.sh`: `sudo ./scripts/build-wmbusmeters.sh`, v Debian prostředí skriptů SJV `sudo apt-get update` a `sudo apt-get install -y jq`, potom `sudo ./scripts/test-wmbusmeters.sh`. Build spouští upstream testy driveru `sontex868`. Lab skript odděluje runtime smoke test a test veřejného upstream telegramu hostitelským `jq`. `jq` není součást runtime image wmbusmeters a test ho neinstaluje. Dne 31. 12. 2026 build prošel; samostatný test zatím selhal na `set_date` / `BAD_RULE_SET_DAY(...)` místo `01.07.`. Statický test ověří jen synchronizaci a bezpečnostní omezení. Pět skutečných SJV telegramů zůstává NEOVĚŘENO |
| Ingest migrace PostgreSQL 19.0 | `test.sh` nespouští databázový kontejner | `app/backend/tests/isolated-schema-test.sh`: dočasný Python image (`Dockerfile.test`) + dočasné PostgreSQL 19.0 ve vlastní Docker síti. Alembic a Python testy neběží na hostitelském Debianu. Maže jen objekty s vlastním run ID. Kontroluje `alembic upgrade head` (aktuální zdrojový head `0043_decode_d5_allowlist` · **IMPLEMENTOVÁNO · NEOVĚŘENO**; izolovaný běh 30. 12. 2026 zůstal na `0039_install_initial_lock_all` · **IMPLEMENTOVÁNO · IZOLOVANĚ OVĚŘENO**), `alembic check`, schema/ingest/retention/O4b/uint, R39 suites, `r31_meter_registry_tests`, `target_model_tests.py`, `building_entrances_migration_tests.py`, `hca_storage_migration_tests.py`, `sjv_meter_import_db_tests`, `meter_ingress_filter_db_tests`, `meter_ingress_concurrency_tests`, `meter_ingress_ack_db_tests` a `mqtt_rejection_tests`. Historický doložený běh 19. 12. 2026 byl na headu `0031`. Historické izolované doložení 22. 12. 2026 je na headu `0032`. Izolované ověření 26. 12. 2026 je na headu `0033_meter_registry_api`. Historický úspěšný běh 29. 12. 2026 byl na tehdejším headu 0036: unit testy prošly; migrace `sjv` na 0036 proběhla; template `sjv_tpl` na headu 0036 byla vytvořena; integrační sady prošly v první větvi; HCA integrační sada `hca_storage_migration_tests.py` prošla; `TARGET_MODEL_TESTS_OK`; integrační sady prošly také ve větvi `sjv_repeat`; migrace ingest schématu byla ověřena na `sjv` a `sjv_repeat`; celý harness doběhl úspěšně. Předchozí neúspěšný běh téhož dne byl způsoben chybějícími názvy HCA databází v allowlistu. Následně byl allowlist opraven a nový běh prošel. Úspěšný izolovaný běh 30. 12. 2026 pokryl migrace a testovací model až do 0039, `SCHEMA_TESTS_OK`, `TARGET_MODEL_TESTS_OK` a integrační sady na izolovaných klonech. Migrace byla ověřena na dvou prázdných izolovaných databázích. Izolované testy nejsou důkazem nasazení na živou databázi. Viz [session-log.md](session-log.md) |
| Retence ingestu staršího než 24 měsíců | `test.sh` nespouští databázový kontejner | Stejný izolovaný běh uvnitř test image, `tests/retention_tests.py`, rolí `sjv_maintenance`. Odklad kvůli `decode_queue` a kvůli `decoded` bez odečtu `raw:<id>`. Stavy `needs_review`, `ambiguous`, `pending`, `failed`, `no_key` a `suspect_replay` samy retenci neblokují. Odkaz na payload, který běh nechá, měsíc odloží. Odkaz odstraněný v tomtéž běhu payload pustí. Položky se odpojí před payloadem. `telegram_dedup_keys` se mažou před `raw_telegrams`. Příjem jiného měsíce a `device_events` zůstávají. `DETACH` a `DROP` jednoho potomka jsou jedna transakce a úspěch v `retention_log` je v ní. Chyba další krok měsíce nespustí a úspěšný záznam tohoto kroku nenechá. Zachytitelná chyba odkladu, kroku i vyhodnocení důvodu uvolní session zámek a další běh ho získá. Cizí zámek téže session odmítnutí mladého měsíce neuvolní. Dva běhy současně retenci neprovádějí. Volání uvnitř otevřené transakce skončí před získáním zámku. `COMMIT` po získání zámku procedura nezachytí; `sjv_retention_release_lock` pak uvolní jen zámek této session. Neplatný měsíc, krok nebo prázdný důvod `failed` nezapíšou. Vlastník funkcí je `sjv_owner`. `sjv_collector`, `sjv_api` a `sjv_readonly` retenci nespouštějí a `CREATE` ve schématu `public` nemá nikdo kromě `sjv_owner`. `ingest_receipts` na payload cizí klíč nemá |
| TX1 recovery (izolované) | `test.sh` nespouští databázový kontejner | Stejný izolovaný běh uvnitř test image, `tests/recovery_tests.py`: výběr položek bez receiptu, volání existujícího `evaluate_item`, souběh / opakovaný běh, oprávnění `sjv_collector`. Periodický worker, host timer ani historický backfill se netestují — v repozitáři nejsou |
| MQTT collector (izolované) | `test.sh` nespouští databázový ani MQTT kontejner collectoru | `app/backend/tests/isolated-mqtt-collector-test.sh`: disposable PostgreSQL 19.0 a Mosquitto, `alembic upgrade head`, potom `tests/mqtt_collector_tests.py`. Není produkční Compose stack. Doložený úspěšný běh 19. 12. 2026: P1–P10 PASS, R7 PASS. Doložený úspěšný běh 20. 12. 2026: E3 ACK publish PASS včetně `mqtt_collector_tests` |

## Izolovaný integrační test databáze

Jednorázový běh `app/backend/tests/isolated-schema-test.sh`. Není součástí `test.sh` a není produkční služba. Sestaví image z `app/backend/Dockerfile.test` (kontext omezuje `app/backend/.dockerignore`), spustí dočasné PostgreSQL 19.0 a veškeré Alembic i Python kontroly provede jen uvnitř toho image.

### Účel

Ověřit na dvou prázdných databázích migrace Alembic, výsledné schéma a oprávnění, příjem ingest obálky včetně raw payloadů, deduplikaci a idempotenci evaluatoru, souběh, TX1 recovery a retenci starších měsíců — bez zásahu do runtime databáze projektu.

### Rozsah kontrol

Pořadí ve skriptu:

1. `tests/test_recovery.py` — unit kontroly TX1 recovery bez databáze (SQL stránkování / keyset, klasifikace chyb, `batch_size`, CLI exit kódy). Běží v test image; hostitelský `python3` slouží jen zámku, tajemstvím a zápisu URL souboru.
2. `alembic upgrade head`, `alembic check` a odmítnutí `alembic downgrade -1` jako forward-only (aktuální zdrojový head `0043_decode_d5_allowlist` · **IMPLEMENTOVÁNO · NEOVĚŘENO**; izolovaný běh 30. 12. 2026 zůstal na `0039_install_initial_lock_all` · **IMPLEMENTOVÁNO · IZOLOVANĚ OVĚŘENO**).
3. `tests/schema_tests.py` — tabulky a partitiony, role a granty (`sjv_collector`, fragmenty, `decode_queue`, `device_events`, `endpoint_credentials` včetně zákazu čtení `secret_enc` pro `sjv_readonly` a jiné ne-owner role), sloupcové `UPDATE (status)` na `ingest_receipts` pro R20, přesné granty `sjv_decode_d5` po 0043, allowlist a izolované negativní scénáře 0042: cizí přímý `GRANT`, vlastnictví objektu, default ACL, neočekávaný sloupcový `GRANT`, `GRANT OPTION` a přímá oprávnění na jiné databáze. Tyto scénáře běží jen na klonech `sjv_t_schema` a `sjv_t_schema_r`. Allowlist a SECURITY DEFINER chování D5 ověřuje `tests/decode_d5_allowlist_tests.py` na klonech `sjv_t_d5_acl` a `sjv_t_d5_acl_r`. Tyto testy tento zápis nespouštěl.
4. `tests/ingest_rejections_preflight_tests.py` — SELECT-only preflight nad `tests/ingest_rejections_preflight.sql`. Scénáře partitions, cílového indexu, child indexů, hashů a souhrnu `99_preflight_summary` běží v transakci s ROLLBACK.
5. `tests/ingest_accept_tests.py` — `accept` obálky jako `sjv_collector`, uložení payloadu a položek, prázdná obálka / chybové stavy, deduplikace a idempotence `evaluate_item`, transakční rollback, souběžní evaluátoři.
6. `tests/retention_tests.py` — retence měsíců starších než 24 měsíců rolí `sjv_maintenance` (odklady, pořadí mazání, zámky, chybové cesty). Detaily kritérií jsou ve sloupci „Jak ověřit“ výše u retence.
7. `tests/recovery_tests.py` — výběr nedokončených položek, volání `evaluate_item`, souběh recovery s evaluátorem, oprávnění `sjv_collector`, simulace pádu a opakovaný běh. Periodický worker ani host timer v repozitáři nejsou.
8. Další sady ve stejném harnessu včetně R39, `r31_meter_registry_tests.py`, `target_model_tests.py`, `building_entrances_migration_tests.py`, `hca_storage_migration_tests.py`, `sjv_meter_import_db_tests`, `meter_ingress_filter_db_tests`, `meter_ingress_concurrency_tests`, `meter_ingress_ack_db_tests` a `mqtt_rejection_tests`. Existence testovacího souboru není důkaz PASS. Sada HCA pokrývá UPDATE bez obráceného pořadí zámků, odmítnutí přímého DML aplikační rolí a founding receipt `accepted` proti `duplicate`, `duplicate_delivery` a nejednoznačné provenance. Historický úspěšný běh 29. 12. 2026 HCA sadu spustil a prošel na tehdejším headu 0036. Úspěšný izolovaný běh 30. 12. 2026 HCA sadu i sady 0037–0039 ověřil až na headu 0039. Ověření `initial_value` pokrývá první instalaci s NULL, první instalaci s nulou, odmítnutí NULL u druhé instalace, souběžné pokusy o první NULL instalaci a zákaz NULL hodnot při výměně měřidel.

Celá sada běží dvakrát: na databázi `sjv` a na samostatně vytvořené prázdné `sjv_repeat`. Úspěch vypíše `Isolated ingest migration passed on two empty databases (sjv, sjv_repeat).`

### Izolace

- PostgreSQL `postgres:19.0` s digestem zapsaným ve skriptu; data jen na `--tmpfs`, init role z `postgresql/docker-entrypoint-initdb.d` jen pro čtení.
- Dvě prázdné databáze (`sjv`, pak `sjv_repeat` s `OWNER sjv_owner` a stejnými granty CONNECT/USAGE jako produkční model).
- Docker síť s `--internal` a labely běhu; kontejnery (PostgreSQL i ephemeral Python) jsou jen na této síti, bez publikovaného portu na hostitele.
- Žádný Compose stack, `init.sh`, `/docker-data`, runtime `.env` ani `SJV_DATABASE_URL` z prostředí hostitele (skript je odmítne). Checkout pod `/docker-data` odmítne.
- Testovací image `Dockerfile.test`: build přes `uv sync --frozen` z `uv.lock`, runtime bez `uv`/`pip`, běh jako uid `10001` (`sjvtest`). `.dockerignore` vynechá `.venv/`, bytecode, `.git/` a `*.md`.
- Hesla se generují do `sjv-alembic-itest.*/secret-*` (mode 600). URL se předává bind-mountem souboru `url-*` do kontejneru (dočasně 644 pro uid 10001, po běhu zpět 600); heslo není v `docker run -e` ani v `Config.Env` testovacího kontejneru. PostgreSQL dostane `--env-file` jen z tohoto dočasného `env.file`.

Vyžaduje lokální Docker daemon (unix/fd endpoint; vzdálený `DOCKER_HOST` / kontext skript odmítne) a hostitelský `python3` pro pomocné kroky. Síťový přístup hostitele k balíčkům je potřeba jen při `docker build` / `docker pull`.

### Spuštění

Z kořene checkoutu:

```bash
./app/backend/tests/isolated-schema-test.sh
```

Úspěch vypíše `Isolated ingest migration passed on two empty databases (sjv, sjv_repeat).` a skončí kódem 0. Historický doložený běh 19. 12. 2026: `sjv` i `sjv_repeat`, head `0031_ingest_rejections_mqtt_delivery`. Historické uživatelské doložení 22. 12. 2026: `PASS alembic head 0032_building_entrances`; úspěšná migrace a integrační test na prázdné `sjv_repeat`; izolovaný ingest migration test na dvou prázdných databázích; `TARGET_MODEL_TESTS_OK`. Izolované ověření 26. 12. 2026 je na headu `0033_meter_registry_api`: úspěšný dokončený běh `./app/backend/tests/isolated-schema-test.sh`, exit 0, dvě prázdné databáze `sjv` a `sjv_repeat`. Historický úspěšný běh 29. 12. 2026 je na tehdejším headu `0036_sontex_hca_storage`: unit testy prošly; migrace `sjv` na 0036 proběhla; template `sjv_tpl` na headu 0036 byla vytvořena; integrační sady prošly v první větvi; HCA integrační sada `hca_storage_migration_tests.py` prošla; `TARGET_MODEL_TESTS_OK`; integrační sady prošly také ve větvi `sjv_repeat`; migrace ingest schématu byla ověřena na `sjv` a `sjv_repeat`; celý harness doběhl úspěšně. Předchozí neúspěšný běh byl způsoben chybějícími názvy HCA databází v allowlistu. Následně byl allowlist opraven a nový běh prošel. Úspěšný izolovaný integrační testovací běh 30. 12. 2026 je na headu `0039_install_initial_lock_all` · **IMPLEMENTOVÁNO · IZOLOVANĚ OVĚŘENO**. Doloženo: migrace a testovací model až do 0039; `SCHEMA_TESTS_OK`; `TARGET_MODEL_TESTS_OK`; `sjv_meter_import_db_tests`; `r31_meter_registry_tests`; `building_entrances_migration_tests`; `hca_storage_migration_tests`; `meter_ingress_filter_db_tests`; `meter_ingress_concurrency_tests`; `meter_ingress_ack_db_tests`; `mqtt_rejection_tests`; integrační sady na izolovaných klonech; migrace ověřena na dvou prázdných izolovaných databázích. Izolované testy nejsou důkazem nasazení na živou databázi. Poslední doložený stav živé databáze zůstává Alembic `0034_provision_role` dne 28. 12. 2026. Tento izolovaný výpis živou databázi neověřuje. Tento dokumentační zápis testy nespouštěl. Selhání kteréhokoli kroku ukončí skript nenulovým kódem; relevantní log z `sjv-alembic-itest.*` se po redakci hesel vypíše na stderr. Souběžné běhy serializuje flock na `/tmp/sjv-isolated-schema-test.lock`.

### Úklid

EXIT handler maže jen objekty označené labely `sjv.isolated-schema-test=1` a `sjv.isolated-schema-test.run=<RUN_ID>` tohoto běhu: ephemeral Python kontejner, PostgreSQL kontejner, `--internal` síť a image Id zaznamenané po úspěšném buildu. Cizí kontejner, síť ani image neodstraní. Při selhání `docker rm` / inspect / daemonu tracking jméno nebo Id nevymaže a nastaví `CLEANUP_FAILED`. Pokud testy samy prošly (`status` 0), ale úklid selhal, skript skončí kódem 1. Tajné soubory pod `TEST_ROOT` se před případným smazáním adresáře zúží na mode 600; při neúspěšném testu se `TEST_ROOT` ponechá kvůli logům.

### Omezení testu

Test neověřuje:

- skutečný rádiový příjem Wireless M-Bus;
- firmware ESP32 a CC1101;
- fyzické připojení Ethernet/LTE;
- reálnou komunikaci MQTT/TLS s ESP32;
- produkční nasazení a provozní zatížení.

## Provozní ověření MQTT 3.1.1 individuálního ESP účtu

Tento scénář je ruční provozní kontrola proti běžícímu Mosquitto 2.1.2. Není součástí `./scripts/test.sh`, izolovaného MQTT harnessu ani automatizovaného testu v repozitáři. Historický K4.5 zůstává testem MQTT 5 účtu `sjv-healthcheck` a tímto scénářem se nemění.

Již provedené provozní ověření 21. 12. 2026 na testovacím VPS:

1. MQTT 3.1.1 CONNECT účtem `esp32-test` a Client ID `esp32-test` musí uspět.
2. SUBSCRIBE vlastního `sjv/v1/dev/esp32-test/ack` musí být povolené, SUBACK Granted QoS 1.
3. SUBSCRIBE cizího `sjv/v1/dev/esp32-1/ack` musí být odmítnuté, SUBACK failure.
4. PUBLISH do vlastního `sjv/v1/dev/esp32-test/status` musí dostat QoS 1 PUBACK a autorizovaný pozorovatel musí zprávu skutečně přijmout.
5. PUBLISH do cizího `sjv/v1/dev/esp32-1/status` se nesmí hodnotit jen podle PUBACK. U MQTT 3.1.1 může broker po ACL odmítnutí zprávu zahodit a PUBACK přesto potvrdit. Negativní PUBLISH je úspěšný jen tehdy, když autorizovaný pozorovatel cizí payload nedoručí.

Pozorovatel při ověření 21. 12. 2026 použil účet `sjv-collector`, Client ID `acl-observer-test` a MQTT 3.1.1. Měl povolený odběr `sjv/v1/dev/esp32-test/status` i `sjv/v1/dev/esp32-1/status`. Zaznamenal jen `DELIVERED: sjv/v1/dev/esp32-test/status b'ACL-OWN-20261221'`. Payload `ACL-FOREIGN-20261221` nedorazil. Produkční collector se při takovém ověření neodpojuje a nerestartuje. Heslo se do výstupu ani dokumentace nezapisuje. Tento výsledek není automatizovaný test repozitáře a není dokončením collectoru, ESP provisioning ani E2E.

## Diagnostický MQTT přístup přes WireGuard

Tato kontrola není součástí `./scripts/test.sh`. Compose v checkoutu publikuje Mosquitto jen jako `10.10.10.20:1883` a připojuje `sjv-mqtt` vedle `sjv-internal` a `sjv-mqtt-admin`. Mosquitto není na `sjv-proxy`. Bind omezuje adresu publikace, ne zdroj klienta. Veřejný Traefik `:8883` zůstává. Ověření síťového firewallu a DNAT je oddělené od ověření MQTT ACL. Samotné připojení MQTT Exploreru nedokazuje správné omezení všech síťových cest.

Ruční provozní kontrola MQTT ACL po nasazení Compose a po vytvoření účtu:

1. MQTT Explorer: host `10.100.101.1`, port `1883`, MQTT bez TLS, username `sjv-monitor`, Client ID `mqtt-explorer-sjv-01`, topic `sjv/v1/dev/esp32-test/telegrams`.
2. ESP32 zůstává připojené jako `esp32-test`.
3. `getRole monitor-readonly` ukáže jen `subscribeLiteral` a `publishClientReceive` pro tento topic.
4. Publikace účtem `sjv-monitor` se nesmí dostat k odběrateli. PUBACK sám o sobě nestačí.
5. Odběr jiného topicu musí být odmítnutý.

Ruční provozní kontrola síťového firewallu a DNAT, oddělená od MQTT ACL:

1. Provoz na diagnostický port `1883` přichází přes WireGuard rozhraní `wg1`.
2. Zdrojová adresa je ze sítě `10.100.101.0/24`.
3. Přístup na TCP `1883` přes veřejné rozhraní `ens3` je odmítnut.
4. Ostatní přístupové cesty k portu `1883` nejsou povolené.
5. DNAT `10.100.101.1:1883` na `10.10.10.20:1883` je samostatná síťová kontrola. Úspěšné MQTT přihlášení Exploreru tuto kontrolu nenahrazuje.

Heslo se do výstupu ani dokumentace nezapisuje. DNAT a firewall VPS tento repozitář neprovádí.

## Izolovaný test MQTT collectoru

Jednorázový běh `app/backend/tests/isolated-mqtt-collector-test.sh`. Není součástí `test.sh` a není produkční služba. Spouští vlastní dočasné PostgreSQL 19.0 a Mosquitto, sestaví test image z `app/backend/Dockerfile.test` a Alembic i `tests/mqtt_collector_tests.py` provede jen uvnitř toho image. Nepoužívá projektový Compose stack, živý broker `sjv-mosquitto`, produkční databázi ani runtime `.env`. Skutečný postup spouští tento harness na VPS. Cursor testy nespouští.

První doložený běh na VPS skončil během Alembic migrace 0007 chybou `DuplicateFunction`. To zůstává historií. Opakovaný běh 19. 12. 2026 harness úspěšně dokončil: P1–P10 PASS, R7 PASS, P10 souběh PASS; ověřeny výpadek DB, restart brokeru a opakované doručení. E2.4.2-B i E2.4.2-C jsou IMPLEMENTOVÁNO · IZOLOVANĚ OVĚŘENO. Tehdejší stav nasazení k 19. 12. 2026 zůstává historií. Dne 28. 12. 2026 byl collector na testovacím VPS nasazený. Dne 31. 12. 2026 collector na produkčním VPS zpracoval zprávy z `esp32-test`, dokončil TX1 a TX2 a publikoval Application ACK · **PROVOZNĚ OVĚŘENO**. SQL kontrola doložila 2 699 uložených telegramů z 90 různých měřidel. E2.3 writer je IMPLEMENTOVÁNO · IZOLOVANĚ OVĚŘENO. Izolovaný PASS není provozní E2E. `isolated-schema-test.sh` téhož dne prošel na `sjv` a `sjv_repeat` včetně `mqtt_rejection_tests.py` na tehdejším headu 0031. Historické izolované doložení 22. 12. 2026 je na headu 0032. Izolované ověření 26. 12. 2026 je na headu `0033_meter_registry_api`. E3 ACK publish je IMPLEMENTOVÁNO · IZOLOVANĚ OVĚŘENO 20. 12. 2026 v témže harnessu. Tehdejší stav nasazení E3 k 20. 12. 2026 zůstává historií. Dne 31. 12. 2026 collector na produkčním VPS po TX2 publikoval Application ACK · **PROVOZNĚ OVĚŘENO**. Aktuální stav běžícího collectoru zůstává samostatně ověřitelný stav. Oprava fixture byla jen v `mqtt_collector_tests.py`. Existence testovacího souboru není důkaz PASS.

Skript odmítne checkout pod `/docker-data`, `SJV_DATABASE_URL` z prostředí a host `MQTT_HOST=sjv-mosquitto`. Role hesla PostgreSQL generuje jen pro daný běh a do logu je nevypisuje.

### Cleanup a diagnostika

`cleanup()` běží přes `trap` při ukončení. Nejdřív uloží návratový kód testu do `rc`. Při nenulovém `rc` vypíše kontejnery běhu, log PostgreSQL, log Mosquitto a Docker síť. Diagnostika proběhne před `docker rm` kontejnerů a před `docker network rm`. Potom odstraní kontejnery, síť, test image a dočasný `WORKDIR`. Původní návratový kód vrátí přes `return "$rc"`. Úklid maže jen objekty tohoto běhu.

Úspěch vypíše `PASS isolated-mqtt-collector-test` a skončí kódem 0.

## Kontrola na serveru po instalaci

1. `sudo ./scripts/check-env.sh` skončí kódem 0.
2. `findmnt /docker-data` a `findmnt /docker-zaloha` ukážou samostatné mountpointy. `/docker-zaloha` je Incus storage volume pro lokální zálohy.
3. `stat -c '%a %U' /docker-data/stacks/infrastructure-sjv/.env` vrátí `600 root`.
4. `git -C /incus-dir/git/Infrastructure-sjv status --short` neukazuje `.env` ani jiné runtime soubory.
