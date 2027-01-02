# Provoz: instalace a konfigurace

Stav: aktuální práce probíhá na produkčním VPS. Hostname `sjv-monitoring` sám o sobě prostředí neurčuje. Historické označení B2 zůstává v instalačních postupech záloh. Popisuje přípravu adresářů, runtime `.env`, bezpečné přípravy záloh, trvalý plánovač Resticu, vykreslení Traefiku a postup pro CrowdSec. `scripts/backup.sh` vytváří pouze lokální přípravu; denní Restic snapshot vytváří výhradně `sjv-backup`. PostgreSQL, Mosquitto a collector jsou v Compose (`40-postgresql.yml`, `50-mosquitto.yml`, `60-collector.yml` v `include:`), ale `deploy.sh` je nespouští. Include collectoru neznamená spuštění. Řízený start collectoru je `sudo ./scripts/deploy-collector.sh` po `init.sh`. Historicky 28. 12. 2026 collector na testovacím VPS běžel s `COLLECTOR_QUEUE_SIZE=64`. Dne 31. 12. 2026 na produkčním VPS collector zpracoval zprávy z `esp32-test`, dokončil databázové transakce TX1 a TX2 a publikoval Application ACK. Produkční databáze měla podle SQL kontroly 2 699 uložených telegramů z 90 různých měřidel. Tento produkční příjem a uložení telegramů je **PROVOZNĚ OVĚŘENO** k 31. 12. 2026. Aktuální stav běžícího collectoru zůstává samostatně ověřitelný stav. Tento dokumentační zápis deploy nespouštěl. `compose/70-wmbusmeters.yml` je v `include:` a pojmenovává image `infrastructure-sjv/wmbusmeters:3.1.1-sontex868`. Include službu nespouští. Instalační skripty `build-wmbusmeters.sh` a `test-wmbusmeters.sh` jsou ve zdrojích. Dne 31. 12. 2026 byl vlastní image sestaven na aktuálním produkčním VPS po opravě závislosti Zlib a chyby SIGPIPE 141, včetně upstream testů v buildu. Samostatný `test-wmbusmeters.sh` zatím neprošel: smoke test, kontrola verze a dostupnost driveru `sontex868` prošly, veřejný telegram selhal na `set_date` s výstupem `BAD_RULE_SET_DAY(...)` místo očekávaného `01.07.`. Hexadecimální zápis mapy `SET_DAY` je NEOVĚŘENO. `deploy.sh` image nestaví a wmbusmeters nespouští. Include nespouští decode worker. Základní wmbusmeters 3.1.1 je laboratorně ověřený. Zdrojový driver a build context jsou v repozitáři. Runtime decode worker není implementovaný ani nasazený. Samotná image není funkční integrační pipeline. Viz [wmbusmeters-sontex.md](wmbusmeters-sontex.md). Veřejné MQTT TLS ukončuje Traefik (`:8883` → `sjv-mosquitto:1883`). Dynsec JSON zakládá ruční `scripts/init-mosquitto-dynsec.sh` (start brokeru je další krok). Zdroj `app/backend` existuje včetně `sjv_collector`. Izolované MQTT testy 19. 12. 2026 a E3 ACK publish 20. 12. 2026 prošly. Zdrojový kód má Alembic head `0043_decode_d5_allowlist`. Dne 30. 12. 2026 úspěšně proběhl izolovaný integrační testovací běh až do 0039 · **IMPLEMENTOVÁNO · IZOLOVANĚ OVĚŘENO**. Izolované ověření není nasazení na živou databázi a nedokládá head 0043. SQL kontrola 31. 12. 2026 doložila 2 699 uložených telegramů z 90 různých měřidel. Alembic head produkční databáze zůstává **NEOVĚŘENO**. Historický poslední doložený stav živé testovací databáze `sjv` je `0034_provision_role` · ověřeno 28. 12. 2026; tento údaj se na produkční databázi nepřenáší. Historicky 26. 12. 2026 byla živá testovací DB na `0033_meter_registry_api`. Předchozí živá revize před 0033 byla `0032_building_entrances`. `restore.sh` chybí. N2, `restic check` a `pgbackrest verify` nejsou obnova celého Restic snapshotu.

Aktuální souhrn stavu: [project-state.md](project-state.md). Datový kontrakt: [data-contract.md](data-contract.md). Ruční odečet měřidla: [manual-meter-reading.md](manual-meter-reading.md).

## Aktuální produkční VPS a historické testovací prostředí

Aktuální práce probíhá na produkčním VPS. Hostname `sjv-monitoring` sám o sobě prostředí neurčuje; testovací a produkční server mohou mít stejný hostname. Historické rozhodnutí [R42](decisions.md) z 19. 12. 2026 popisovalo tehdejší testovací prostředí a zůstává datované.

- Testovací data a konfigurace musí zůstat oddělené od produkčních. Data vzniklá na historickém testovacím VPS jsou výhradně testovací. Testovací databáze a její obsah se do produkce nepřenášejí. Detail: [decisions.md](decisions.md#doplnění-20-12-2026-testovací-data-se-do-produkce-nepřenášejí).
- Historický dlouhodobý postup etap A–D zůstává v decisions.md. Aktuální práce probíhá na produkčním VPS. Dne 31. 12. 2026 byl produkční příjem a uložení telegramů **PROVOZNĚ OVĚŘENO**. Alembic head produkční databáze zůstává **NEOVĚŘENO**.
- Úspěšný test na VPS produkční spuštění sám o sobě nepovoluje. Produkce má mít vlastní secrets, účty, zálohy a monitoring. Testovací hesla se do produkce nepřenášejí.
- Historický zápis R42 §3 o řízeném přenosu dat zůstává v decisions.md dohledatelný. Požadavek přenosu testovací databázové historie je **nahrazený**.
- Tento zápis nemění Compose, `.env`, skripty ani běžící služby.

## Git checkout vs runtime

| Role | Typická cesta | Obsah |
| --- | --- | --- |
| Git checkout | `/incus-dir/git/Infrastructure-sjv` (konvence) | Zdroje, skripty, šablony Compose; **ne** runtime `.env` |
| Runtime stack | `/docker-data/stacks/infrastructure-sjv` | Kopie Compose/configs/build contextů, runtime `.env` |
| Persistentní data | `/docker-data/infrastructure-sjv` | Traefik, CrowdSec, PGDATA, Mosquitto data (bez PEM), state, secrets |
| Lokální zálohy (umístění A) | `/docker-zaloha/backups/infrastructure-sjv` | `pgbackrest/`, `preparations/`, layout `dumps/`, `files/` (`BACKUP_LOCAL_DIR`); `/docker-zaloha` je samostatný Incus storage volume |

`init.sh` synchronizuje stack **ze** checkoutu **do** `/docker-data/stacks/...`. Skripty se spouští z checkoutu a pracují s cestami z `config.sh` / runtime `.env` (`DATA_DIR`, `BACKUP_LOCAL_DIR`).

## Dvě záložní umístění

Rozlišovat: připravená infrastruktura · nakonfigurovaná záloha · úspěšně provedená záloha · ověřená obnova. Adresář ani Restic snapshot samy o sobě úspěch neznamenají (R39).

### A. Provozovaný VPS

| Položka | Hodnota | Ověření |
| --- | --- | --- |
| Cesta | `/docker-zaloha/backups/infrastructure-sjv` | Doloženo: `scripts/config.sh` (`BACKUP_LOCAL_DIR`), `.env.example`, validace `check-env.sh`, Compose `30-backup.yml` mounty `${BACKUP_LOCAL_DIR}/…`. `/docker-data` a `/docker-zaloha` jsou oddělené Incus svazky |
| Obsah | `pgbackrest/`, `preparations/` (+ layout `dumps/`, `files/`) | Layout zakládá `init.sh`; denní Restic čte `pgbackrest` + `preparations/<id>` |
| Provozní denní úspěch | — | **Neověřeno** / report selhání 0 souborů (2. 12. 2026) |
| Obnova z lokálního stromu na VPS | izolovaný pgBackRest test 20. 11. 2026 mimo `/docker-data` | Produkční obnova na VPS **neověřena**; `restore.sh` chybí |

### B. Samostatný PC server (`domaPcServer`)

| Položka | Co je doloženo | Co není doloženo / k doplnění |
| --- | --- | --- |
| Role | Vzdálený append-only `rest-server` jako cíl Restic (rozhodnutí 3; E5/E6) | Konkrétní LAN IP, porty `<P>`/`<P2>` |
| Přenos | Návrh: VPS `sjv-backup` → WireGuard → MikroTik DNAT → rest-server TLS + htpasswd | Že tunel a DNAT na živém PC běží; úspěšný přenos s >0 soubory |
| Konfigurace klienta | Proměnné `RESTIC_REPOSITORY`, `RESTIC_REST_PASSWORD`; soubory `restic-rest-server.crt`, `restic-key-password` | Naplněné produkční hodnoty v runtime `.env` tohoto auditu |
| forget/prune | Dle návrhu jen na domácím serveru, ne z VPS | Provozní běh na PC **neověřen** |
| Obnova ze vzdálené kopie | Návrh v backup-strategy | **Neověřeno**; produkční `restore.sh` chybí |

Další kopie na domácím disku mimo rest-server (rozhodnutí 4) Infrastructure-sjv **nespravuje**.

## Předpoklady

- Incus kontejner podle E1 z [external-changes.md](external-changes.md) s připojeným `/docker-data` (samostatný mountpoint, `require_runtime_mounts` jinak skript zastaví).
- Samostatný Incus storage volume připojený jako `/docker-zaloha`. Když tento mountpoint chybí, instalační skripty skončí chybou ještě před založením záložních adresářů a zálohy se nezačnou ukládat na kořenový souborový systém kontejneru.
- Git checkout mimo `/docker-data` i `/docker-zaloha`, podle konvence `/incus-dir/git/Infrastructure-sjv` (cesta ještě k potvrzení, viz [architecture.md](architecture.md)).
- Bash 5, coreutils, `findmnt`, `flock`, `awk`. Skripty kontrolují dostupnost příkazů samy.
- Instalační skripty běží jako root. `test.sh` root nepotřebuje.

## Adresáře

| Cesta | Práva | Obsah |
| --- | --- | --- |
| `/docker-data/stacks/infrastructure-sjv` | 750 | runtime `.env`, kopie `.env.example`, Compose, `configs/` a build context `postgresql/` |
| `/docker-data/infrastructure-sjv` | 755 | data služeb |
| `/docker-data/infrastructure-sjv/state` | 700 | stav skriptů |
| `/docker-data/infrastructure-sjv/secrets` | 700 | soubory s tajemstvími pro služby (od pozdějších etap) |
| `/docker-data/infrastructure-sjv/traefik/acme` | 700 | `acme.json`, práva 600 |
| `/docker-data/infrastructure-sjv/traefik/logs` | 755 | `access.log` pro CrowdSec a `traefik.log` |
| `/docker-data/infrastructure-sjv/traefik/plugins` | 755 | cache pluginu, zapisovatelná i při read-only kořeni kontejneru |
| `/docker-data/infrastructure-sjv/traefik/users` | 700 | `dashboard.htpasswd`, práva 600 |
| `/docker-data/infrastructure-sjv/traefik/crowdsec` | 700 | `BOUNCER_KEY_sjv-traefik`, práva 600, mimo Git i `.env` |
| `/docker-data/infrastructure-sjv/crowdsec/data` | 700 | data CrowdSec |
| `/docker-data/infrastructure-sjv/postgresql` | 2770, vlastník root, skupina 999 při instalaci rootem | mount `/var/lib/postgresql`. Data jsou v `19/docker` podle oficiálního image |
| `/docker-data/infrastructure-sjv/mosquitto/data` | 700, vlastník 1883:1883 při instalaci rootem | `dynamic-security.json` (0640 root:1883) a SQLite persistence; JSON zakládá `init-mosquitto-dynsec.sh`, není v Gitu. Adresář `mosquitto/certs` se nezakládá (MQTT TLS v Traefiku) |
| `/docker-zaloha/backups/infrastructure-sjv` | 700 | lokální zálohy: `pgbackrest/`, `preparations/`; `init.sh` zakládá i `dumps/` a `files/` (nejsou mountem `sjv-backup`) |
| `/docker-zaloha/backups/infrastructure-sjv/preparations` | 700 | immutable přípravy, marker `current` a manifesty |
| `/docker-zaloha/backups/infrastructure-sjv/pgbackrest` | 2770, vlastník root, skupina 999 při instalaci rootem | repozitář pgBackRest. Rodičovský adresář záloh zůstává 700 |
| `/docker-data/infrastructure-sjv/backup-locks` | 700 | zámky `sjv-backup` a budoucí lokální zálohy |
| `/docker-data/infrastructure-sjv/secrets/restic-key-password` | 600 | heslo klíče restic, až ho správce vytvoří |
| `/docker-data/infrastructure-sjv/secrets/restic-rest-server.crt` | 644 | TLS certifikát domácího `rest-server`, až ho správce uloží |
| `/docker-data/infrastructure-sjv/decode-helper` | 750, `root:11030` | helper sockety; zakládá `install-decode-host.sh`, ne `init.sh` |
| `/docker-data/infrastructure-sjv/decode` | 750, `11001:11011` | produkční socket launcheru |
| `/docker-data/infrastructure-sjv/decode-offline` | 750, `11002:11012` | offline socket launcheru |
| `/docker-data/infrastructure-sjv/decode-pin` | 750, `root:11021` | adresář produkčního pinu; soubor pinu instalace nevytváří |
| `/docker-data/infrastructure-sjv/decode-candidate` | 750, `root:11022` | adresář kandidáta; soubor kandidáta zapisuje až D2 |
| `/docker-data/infrastructure-sjv/decode-lock` | 750, `root:11030` | společný zámek `concurrency.lock` (`root:11030`, mód `0660`) |
| `/opt/sjv-decode-d5` | 755, `root:root` | rodičovský adresář D5 runtime. `install-decode-d5-runtime.sh` ověří vlastníka root a zákaz zápisu pro skupinu i ostatní; odchylku neopravuje |
| `/opt/sjv-decode-d5/venv` | 755, `root:root` | samostatné D5 venv mimo Git a mimo `/docker-data`. Existující venv musí být adresář `root`, bez zápisu pro skupinu i ostatní a bez symlinku |
| `/var/lib/sjv-decode-d5` | 750, `root:sjv-decode-d5` | adresář URL souboru D5 mimo `/docker-data`. `write-decode-d5-url.sh` ho připraví a ověří jako první krok; při odchylce skončí fail-closed ještě před odstraněním URL |
| `/var/lib/sjv-decode-d5/database.url` | 600, `sjv-decode-d5:sjv-decode-d5` | databázové URL role `sjv_decode_d5`. Konstanta `DECODE_D5_URL_FILE`. Heslo v URL je z `PG_DECODE_D5_PASSWORD`; generovaná sada `A-Z a-z 0-9 - _` je v URL userinfo bezpečná bez dalšího kódování. Host v URL je aktuální IPv4 `sjv-postgresql` na `sjv-internal`; port je pevně `5432`. Soubor zapisuje jen root-only přípravný krok |

`init.sh`, `update-env.sh` i `check-env.sh` nejdřív ověří, že `/docker-data` i `/docker-zaloha` jsou mountpointy. Když některý není, skončí chybou a nezaloží adresář ani `.env`. Záložní strom se nezakládá na kořenovém souborovém systému kontejneru. `init.sh` adresáře vytvoří, příliš otevřená práva zúží a odmítne symlinky nebo adresáře jiného vlastníka. Adresář, ve kterém leží `.env`, `update-env.sh` odmítne, když je zapisovatelný pro skupinu nebo ostatní, a práva mu nemění. Datové adresáře PostgreSQL a pgBackRest mají záměrně mód 2770. Nic nemaže. Opakované spuštění `init.sh` existující adresáře nemaže a práva neuvolňuje.

## Postup první instalace

1. `sudo ./scripts/init.sh` vytvoří adresáře a zkopíruje soubory stacku bez tajemství: `.env.example`, Compose, `configs/`, `postgresql/`, `backup/` a `wmbusmeters/`. `.env` nevytváří. Shodný soubor při dalším běhu nepřepíše. Build context PostgreSQL je `/docker-data/stacks/infrastructure-sjv/postgresql`. Compose v `compose/40-postgresql.yml` má `context: ../postgresql`, takže po synchronizaci míří sem. Build context zálohy je `/docker-data/stacks/infrastructure-sjv/backup` a `compose/30-backup.yml` má `context: ../backup`. Build context vlastního wmbusmeters je `/docker-data/stacks/infrastructure-sjv/wmbusmeters`. Compose tento image nestaví. Datový adresář `/docker-data/infrastructure-sjv/postgresql` zůstává zvlášť a skript do něj tyto soubory nekopíruje.
2. `sudo ./scripts/build-wmbusmeters.sh` sestaví image `infrastructure-sjv/wmbusmeters:3.1.1-sontex868` jen z runtime contextu. `BASE_IMAGE` čte z jeho `pins`. Službu nespouští. Dne 31. 12. 2026 sestavení na aktuálním produkčním VPS doběhlo včetně upstream testů v buildu, po opravě závislosti Zlib a chyby SIGPIPE 141.
3. Před testem nainstalovat hostitelský `jq` v Debian prostředí, ve kterém se spouštějí skripty SJV, ne automaticky na fyzickém NixOS hostiteli a ne do runtime image wmbusmeters:
   ```bash
   sudo apt-get update
   sudo apt-get install -y jq
   ```
   `test-wmbusmeters.sh` balíček neinstaluje a při chybějícím `jq` skončí chybou.
4. `sudo ./scripts/test-wmbusmeters.sh` jednorázově ověří sestavený image. SJV telegramy zůstávají NEOVĚŘENO, dokud nebudou skutečné vzorky. Dne 31. 12. 2026 tento test zatím neprošel kvůli `set_date` / `BAD_RULE_SET_DAY(...)` místo očekávaného `01.07.`.
5. `sudo ./scripts/update-env.sh` vytvoří `.env` (práva 600), vygeneruje hesla a vypíše jména proměnných, které ještě obsahují `set_*` nebo dokumentační hostname.
6. V `/docker-data/stacks/infrastructure-sjv/.env` nahraď `example.com` a `mqtt.example.com` skutečnými jmény a doplň zbylé `set_*`. Pro MQTT na aktuálním VPS použij `MQTT_HOSTNAME=sjv-mqtt.serveftp.org`. Hostname `sjv-monitoring` sám o sobě prostředí neurčuje. Hodnoty piš bez uvozovek. Existující domény další běh `update-env.sh` nepřepíše.
7. `sudo ./scripts/check-env.sh` musí skončit bez chyb. Varování (například chybějící vzdálená záloha) je třeba vědomě přijmout.
8. `sudo ./scripts/create-dashboard-user.sh` uloží heslo dashboardu. Bez tohoto kroku se dashboard nepublikuje.
9. `sudo ./scripts/deploy.sh` vykreslí Traefik, založí sítě projektu, připraví `access.log` a spustí `sjv-traefik`, `sjv-crowdsec` a `sjv-backup`. PostgreSQL se nespouští. Příkaz nepoužívá `--build`; Compose podle definice služby sestaví chybějící backup image. `--render-only` Docker nezavolá. wmbusmeters image `deploy.sh` nestaví a službu nespouští.
10. `sudo ./scripts/init-backup.sh` založí současný vzdálený repozitář, když je v `.env` vyplněný a ještě neexistuje (`compose run --build --rm --no-deps sjv-backup init-repository`). Prázdný `RESTIC_REPOSITORY` skončí úspěchem a Docker nespustí. Neúplné heslo, klíč nebo certifikát jsou chyba a Docker se nespustí. Chyba připojení, TLS, HTTP 401 nebo hesla klíče repozitář nezaloží a skript skončí chybou. Jednorázový kontejner se smaže. **Není to start plánovače** — trvalý `sjv-backup` už běží z kroku 9 a tímto se nerestartuje. Inicializace repozitáře nepatří do `init.sh` ani `post-deploy.sh`.
11. `sudo ./scripts/post-deploy.sh` zaregistruje bouncer klíč u CrowdSec, znovu vykreslí middleware a v případě potřeby restartuje Traefik. Klíč se nevypisuje.
12. **Mosquitto / Dynsec (po R40; stavy odděleně):**
   1. Traefik už běží s renderem `mqtt.yml` a host portem `8883` (TLS). Mosquitto PEM **nepoužívá**. Předpoklad: úspěšný `deploy.sh` (soubor `runtime/traefik-proxy-address` a sítě projektu existují).
   2. Runtime `.env` má vyplněné `MQTT_*_USER` / `MQTT_*_PASSWORD` a pin `MOSQUITTO_IMAGE` (ne vypisovat hesla).
   3. `sudo ./scripts/init-mosquitto-dynsec.sh` — **jednorázový** bootstrap: vytvoří `${DATA_DIR}/mosquitto/data/dynamic-security.json` (mode 640, root:1883, exclusive create) jen s účty admin/collector/healthcheck + role včetně `esp-device` ACL. **Nevytváří** ESP klienty. Existující validní JSON → SKIP; nevalidní/prázdný/symlink → odmítnutí (nepřepisuje).
   4. Offline kontrola (bez běžícího brokeru): `sudo ./scripts/check-mosquitto-dynsec.sh` — volitelně `--expect-from-env` (porovná usernames admin/collector/healthcheck z runtime `.env` s JSON; hesla nečte). Doporučeno: `sudo ./scripts/check-mosquitto-dynsec.sh --expect-from-env`. Provozní hlášení 16. 12. 2026: skript skončil PASS (argv v hlášení **nedoloženy**).
   5. Start brokeru **mimo** `deploy.sh`. Compose projekt vždy načítá i `compose/10-traefik.yml`, které vyžaduje `${TRAEFIK_PROXY_ADDRESS:?}` — hodnota **není** v `.env` a sem se **nezapisuje**. `deploy.sh` / `docker_compose` ji čtou z `runtime/traefik-proxy-address`; holý `docker compose` bez exportu selže. Reprodukovatelný postup ze stacku:

      ```bash
      cd /docker-data/stacks/infrastructure-sjv
      export TRAEFIK_PROXY_ADDRESS="$(cat runtime/traefik-proxy-address)"
      docker compose up -d sjv-mosquitto
      ```

      Healthcheck Compose: odběr `$SYS/broker/version` na interním `1883` účtem healthcheck. Ověřený běh 16. 12. 2026 na VPS: kontejner `healthy`, Mosquitto 2.1.2, pluginy Dynamic Security + SQLite persistence načteny, účet healthcheck se opakovaně přihlásil. Tehdy historicky ověřený stav listeneru byl jen `1883` na `sjv-internal`. Aktuální Compose navíc připojuje `sjv-mqtt` a publikuje diagnostický port jen jako `10.10.10.20:1883`. Mosquitto není na `sjv-proxy`. Veřejný přístup ESP zůstává Traefik `:8883`.
   6. ESP účty: po jednom (`devices.code`); ne hromadně. MQTT účet zakládá `./scripts/mqtt-users.sh`. Samotný MQTT účet přijímač v PostgreSQL neregistruje. Ruční registrace je v oddílu níže ([R43](decisions.md)).
   7. **Veřejný MQTT/TLS (K4, 16. 12. 2026) — ověřeno v uvedeném rozsahu:**
      1. Runtime: změnit jen `MQTT_HOSTNAME=sjv-mqtt.serveftp.org` (záloha `.env` před zápisem; obsah do docs nepatří; práva 600 root:root).
      2. `sudo ./scripts/deploy.sh --render-only` — Docker nespouští; `mqtt.yml` musí mít HostSNI nového jména; backend `sjv-mosquitto:1883`; entrypoint TCP `:8883`.
      3. Restart **jen** `sjv-traefik` (mount runtime `dynamic`); Mosquitto nerestartovat, pokud už je healthy.
      4. Externí stroj `testovaci`: OpenSSL na `sjv-mqtt.serveftp.org:8883` (TLS 1.3, CN shoda, Verification OK).
      5. MQTT účtem healthcheck: CONNECT + SUBSCRIBE `$SYS/broker/version` → verze brokeru; negativní MQTT 5 SUB/PUB mimo ACL → reason `0x87` (Not authorized).
      6. **Neověřeno K4 (16. 12. 2026):** ESP32, ESP ACL v provozu, ingest telegramů, provozní collector/ACK, E2E rádio→DB. Izolované MQTT testy collectoru 19. 12. 2026 K4 nenahrazují.

## Sestavení a nasazení collectoru

Runtime stack je `/docker-data/stacks/infrastructure-sjv`, nikoli Git checkout. Compose context `..` u `compose/60-collector.yml` po synchronizaci míří na tento stack. `deploy.sh` collector nestaví ani nespouští. `init.sh` jen kopíruje soubory bez tajemství a jeho účel se kvůli collectoru nemění. Tento postup platí pro aktuální VPS, na kterém se skripty spouštějí. Hostname `sjv-monitoring` sám o sobě prostředí neurčuje. Historický collector z 28. 12. 2026 byl doložený na tehdejším testovacím VPS. Dne 31. 12. 2026 collector na produkčním VPS zpracoval produkční telegramy. Aktuální stav běžícího collectoru zůstává samostatně ověřitelný stav. Tento zápis `init.sh`, build, Compose ani Docker nespouštěl.

Pořadí:

1. Ověřit čistý Git checkout a správný commit `343578334c4d0f04c79ab737bf2f0dd9f7df0db7`.
2. Spustit `sudo ./scripts/init.sh`.
3. Ověřit synchronizované soubory v `/docker-data/stacks/infrastructure-sjv`, zejména `compose.yml`, `compose/60-collector.yml`, `app/collector/Dockerfile` a backendové zdroje collectoru. Runtime `.env` se tímto krokem nemění.
4. Spustit `sudo ./scripts/deploy-collector.sh`.

`deploy-collector.sh` ověří prostředí, runtime stack, image `sjv-collector:local` a build context, sestaví image a teprve potom spustí jen `sjv-collector` přes Compose `up -d --no-deps`. PostgreSQL a Mosquitto musí už běžet; skript je nespouští ani nerestartuje. Nemění databázi, MQTT účty, persistent session, volumes, sítě ani `.env`. Nemaže staré image a nespouští `compose down` ani obecný `deploy.sh`. Stav a poslední logy vypíše bez tajných údajů. Testovací režim Docker operace odmítne.

Zdrojový checkout collectoru zavádí ingress frontu `COLLECTOR_INGRESS_QUEUE_SIZE` (výchozí 32) a `COLLECTOR_INGRESS_WORKERS` (výchozí 1). Compose předává i `COLLECTOR_WORKERS` s výchozí hodnotou 2. Tato změna zatím není nasazená. Dne 28. 12. 2026 byl na testovacím VPS `sjv-monitoring` nasazen collector s `COLLECTOR_QUEUE_SIZE=64`. Výchozí počet TX workerů zůstává 2. Po nasazení byl collector ověřen jako `running`, `healthy`, `Restarts=0`. Během následného pozorování se neobjevilo `queue_full` ani `ingress_stopped`. Collector zůstal v běhu bez restartu. Zvětšení fronty je provozní mitigace, nikoli definitivní řešení backpressure. Krátkodobé ověření není důkazem stability při libovolném zatížení. V logu collectoru byly pozorovány izolované zprávy z `esp32-test` s `REJECTED_RAW_WMBUS_MISSING_MSG_KEY` a následným MQTT PUBACK. Tyto testovací zprávy nejsou produkční evidence. Dne 31. 12. 2026 collector na produkčním VPS zpracoval zprávy z `esp32-test`, dokončil TX1 a TX2 a publikoval Application ACK. Tento dokumentační zápis deploy nespouštěl.

## Ruční registrace přijímače

Webové rozhraní zatím neexistuje. Před jeho vytvořením se přijímač registruje ručně. [R43](decisions.md) odděluje MQTT účet a PostgreSQL registraci. Tento oddíl PostgreSQL část dál dělí na společný endpoint, registraci zařízení, kontrolu databázového stavu a přímé ověření resolveru. Tento dokumentační zápis registraci, Docker, MQTT ani databázi nespouštěl. Přebírá doložené výsledky z 28. 12. 2026 na testovacím VPS `sjv-monitoring`.

### A. MQTT účet

MQTT účet se zakládá samostatně pomocí existujícího `./scripts/mqtt-users.sh`. Skript spravuje Mosquitto Dynamic Security, vytvoří MQTT účet a odpovídající oprávnění role `esp-device`. Do PostgreSQL nezapisuje. Nástroj nedostane databázové údaje. Samotné vytvoření MQTT účtu databázovou registraci nezaloží.

MQTT username = Client ID = `devices.code`. `mqtt-users.sh add` a `mqtt-users.sh password` zobrazí nově vytvořené nebo změněné heslo jednou oprávněnému operátorovi. Heslo se nesmí ukládat do dokumentace, Git repozitáře, logů ani sdílených výpisů. Při diagnostice se tajné hodnoty redigují. Samotné heslo do dokumentace nepatří.

Ověřené příkazy nástroje:

- `./scripts/mqtt-users.sh list`
- `./scripts/mqtt-users.sh add USERNAME`
- `./scripts/mqtt-users.sh disable USERNAME`
- `./scripts/mqtt-users.sh enable USERNAME`
- `./scripts/mqtt-users.sh password USERNAME`
- `./scripts/mqtt-users.sh remove USERNAME`

Username musí splnit `^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$`. Detail příkazů je v [security.md](security.md#zařízení).

Účet `esp32-test` už přes tento nástroj vznikl. Aktuálně doložený stav MQTT účtu: `enabled`, ověřeno `mqtt-users.sh list` dne 28. 12. 2026. Stav `enabled` sám o sobě neprokazuje aktuální připojení fyzického ESP32 ani aktuální publikování. Publikování na `sjv/v1/dev/esp32-test/telegrams` bylo ověřeno dříve; nejde o aktuální ověření příjmu telegramu.

### B. Společný endpoint

V databázi musí existovat právě jeden aktivní endpoint `esp-mqtt` s `transport = mqtt`. Endpoint je společný pro MQTT přijímače a nezakládá se znovu pro každé zařízení. `sjv_provision` na `ingest_endpoints` může pouze číst. Endpoint nezakládá. Vytvoření endpointu je samostatná administrativní operace. Migrace `0034_provision_role` endpoint nezakládá.

Schéma `ingest_endpoints`:

- povinné sloupce: `code`, `transport`, `status`;
- `code` je unikátní;
- `transport` je `mqtt`, `https`, `udp_dtls`, `platform_api` nebo `file_import`;
- `status` je `planned`, `active` nebo `disabled`;
- `adapter`, `max_payload_bytes`, `max_batch_items`, `config` a `description` jsou volitelné a mohou zůstat prázdné.

Resolver `resolve_trusted_auth` vyžaduje právě jeden řádek s `code = 'esp-mqtt'`, `transport = 'mqtt'` a `status = 'active'`. Opakované `INSERT` se stejným `code` není bezpečné, protože `code` je unikátní. Před případným zápisem je nutná read-only kontrola existence a stavu.

Požadované podmínky společného endpointu:

1. existuje právě jeden řádek `code = 'esp-mqtt'`;
2. tento řádek má `transport = 'mqtt'` a `status = 'active'`;
3. žádný další aktivní řádek téhož kódu nevzniká;
4. zápis provádí administrativní cesta s oprávněním k `INSERT` na `ingest_endpoints`, nikoliv `sjv_provision` a nikoliv `sjv_collector`.

Na testovací DB `sjv` byl společný endpoint `esp-mqtt` 28. 12. 2026 založen. Pozdější kontrola téhož dne ověřila `endpoint_id = 1` a `active_esp_mqtt = 1`. Přesný SQL příkaz, administrativní identita, způsob připojení a hodnoty volitelných sloupců použité při tomto založení nejsou v tomto zápisu doložené. Schválený opakovatelný zápisový runbook vytvoření endpointu proto zůstává otevřený. Níže není rekonstruovaný `INSERT` a žádný příklad se nevydává za příkaz, který byl prokazatelně použit.

Kontrolní čtení, odvozené jen ze schématu a pravidel resolveru:

```sql
SELECT id, code, transport, status
FROM ingest_endpoints
WHERE code = 'esp-mqtt';

SELECT count(*) AS active_esp_mqtt
FROM ingest_endpoints
WHERE code = 'esp-mqtt'
  AND transport = 'mqtt'
  AND status = 'active';
```

Tento `SELECT` je referenční kontrola. Není to záznam přesného příkazu, kterým se 28. 12. 2026 endpoint zakládal. Očekávaný výsledek na testovací DB po založení: právě jeden řádek, `id = 1`, `transport = mqtt`, `status = active`, `active_esp_mqtt = 1`.

### C. Databázová registrace zařízení

Pro každé zařízení musí být splněno:

- jeden aktivní řádek v `devices`;
- právě jeden řádek v `ingest_sources` s `kind = device`;
- `ingest_sources.device_id` odkazuje na příslušné zařízení;
- `ingest_sources.endpoint_id IS NULL`;
- provozní konvence [R44](decisions.md): `ingest_sources.code = devices.code`;
- `msg_key_scope = transport` podle ověřené registrace `esp32-test`.

`ingest_sources` nemá sloupec `status`. Aktivitu zařízení nese `devices.status`. Schéma `devices` vyžaduje `code`, `kind` a `status`. `code` je unikátní. `kind` je `esp32`, `concentrator` nebo `import_channel`. `status` je `active`, `disabled` nebo `revoked`. Aktivní přijímač pokračuje stávajícím příjmem. Zcela neznámý přijímač, jehož `devices.code` chybí, se odmítne bez záznamu v `ingest_rejections` a bez Application ACK; MQTT PUBACK ukončí doručení. Známý přijímač `disabled` nebo `revoked` se odmítne, zapíše se trvalý `ingest_rejections.reason = auth_failed` a MQTT PUBACK následuje až po ověření tohoto zápisu. Application ACK se nepublikuje. Selhání zápisu nebo ověření rejection je FAIL_CLOSED bez PUBACK. Auditní záznam neobsahuje původní MQTT payload ani obsah telegramu. Stav přijímače se nesmí zaměnit za stav endpointu `esp-mqtt` ani za chybu databáze. MQTT PUBACK není Application ACK. ESP přijímač v testovacích datech používá `kind = esp32`. Constraint `kind = device` vyžaduje `device_id` a `endpoint_id IS NULL`. Na `device_id` platí unikátnost pro `kind = device`. `ingest_sources.code` je unikátní. `msg_key_scope` je `transport` nebo `device`; výchozí hodnota schématu je `transport`.

Resolver `ingest_sources.code` nečte. `device_credentials` resolver nečte; její naplnění není současnou podmínkou.

Role `sjv_provision` smí zapisovat `devices` a `ingest_sources` a číst `ingest_endpoints`. Endpoint nezakládá. Přímá oprávnění: `devices` INSERT a SELECT; `ingest_sources` INSERT a SELECT; `ingest_endpoints` SELECT. Role nemá UPDATE ani DELETE na těchto tabulkách. Heslo `sjv_provision` se nevypisuje a do SQL nepatří. Registraci nesmí provádět `sjv_collector`. Migrace dávají collectorovi `SELECT` na `devices` a `ingest_endpoints` a `SELECT`/`INSERT` na `ingest_sources`; to není schválený postup registrace. `sjv_api` nemá `INSERT` na `devices`, `ingest_sources` ani `ingest_endpoints`. `sjv_owner` je vlastník schématu a dokumentace ho váže na Alembic. `sjv_bootstrap` není provozní identita provisioningu.

Na testovací DB byl `esp32-test` 28. 12. 2026 zaregistrován v `devices` a `ingest_sources`. Přesné SQL příkazy a způsob připojení použité při tomto zápisu do databáze nejsou doložené. Následující SQL je referenční postup odvozený z aktuálního schématu, constraintů, grantů migrace 0034 a izolovaného zápisu `sjv_provision`. Není to doslovný záznam již provedených příkazů. Opakované spuštění `INSERT` není bezpečné.

Referenční postup pro nové zařízení, až po existenci právě jednoho aktivního `esp-mqtt`:

1. Připojit se jako `sjv_provision`. Heslo se nevypisuje. Přesný příkaz připojení použitý 28. 12. 2026 tento zápis nedokládá.
2. Read-only ověřit, že pro daný `code` ještě neexistuje řádek v `devices` ani v `ingest_sources`, a že existuje právě jeden aktivní `esp-mqtt`.
3. Pokud zařízení nebo zdroj už existuje, nebo pokud stav není jednoznačný, zápis nespouštět a stav řešit samostatně. Částečný nebo konfliktní stav `sjv_provision` kvůli chybějícímu UPDATE sama neopraví.
4. V jedné transakci vložit zařízení a zdroj. Při chybě musí být možné provést rollback. Po commitu znovu zkontrolovat vazby.

Referenční kontrola před zápisem pro `esp32-test`:

```sql
SELECT id, code, kind, status
FROM devices
WHERE code = 'esp32-test';

SELECT id, code, kind, msg_key_scope, device_id, endpoint_id
FROM ingest_sources
WHERE code = 'esp32-test'
   OR device_id IN (SELECT id FROM devices WHERE code = 'esp32-test');
```

Referenční transakce pro nové zařízení `esp32-test`. Hodnoty odpovídají schématu a ověřené konvenci `msg_key_scope = transport`. Jde o referenční postup pro nové zařízení, nikoli o doložený historický příkaz z 28. 12. 2026. Opakované spuštění není bezpečné. Před zápisem musí proběhnout read-only kontrola existence záznamů a endpointu. Při chybě transakce musí být možné provést rollback:

```sql
BEGIN;

WITH new_device AS (
    INSERT INTO devices (code, kind, status)
    VALUES ('esp32-test', 'esp32', 'active')
    RETURNING id, code
)
INSERT INTO ingest_sources (
    code, kind, msg_key_scope, device_id, endpoint_id
)
SELECT code, 'device', 'transport', id, NULL
FROM new_device;

COMMIT;
```

Do dokumentace se nevkládá heslo ani connection string.

Na už zaregistrované testovací DB se tato transakce znovu nespouští. `esp32-test` už má `device_id = 1` a `ingest_source_id = 1`.

Compose předává `POSTGRES_SJV_PROVISION_PASSWORD` z `PG_PROVISION_PASSWORD` a `POSTGRES_SJV_DECODE_D5_PASSWORD` z `PG_DECODE_D5_PASSWORD`. `.env.example` obsahuje tyto proměnné a `PG_DECODE_D5_USER`. Hostitelské D5 bere z runtime `.env` jen `PG_DECODE_D5_USER`, `PG_DECODE_D5_PASSWORD` a `PG_DB`. Aktuální IPv4 `sjv-postgresql` zjišťuje privilegovaný přípravný krok přes Docker Engine; Compose IP `sjv-postgresql` nepřipíná a hostname ani uloženou IP z `.env` nepoužívá. Init kontrola hesla ověřuje před založením rolí. Nová instalace heslo použije při inicializaci PostgreSQL. Existující PGDATA se znovu neinicializuje a samotná změna Compose heslo existující role nenastaví. Na existující databázi se heslo `sjv_decode_d5` nastaví příkazem `sudo ./scripts/set-decode-d5-password.sh`. Skript načte `PG_DECODE_D5_PASSWORD` z runtime `.env` parserem prostředí, ověří roli podle migrace 0042 včetně atributů a obou směrů členství a heslo předá `psql` přes stdin příkazu `\password sjv_decode_d5` uvnitř kontejneru `sjv-postgresql`. Heslo nesmí být v argumentu příkazu, SQL souboru ani logu. Testovací režim heslo nenastaví. Migrace 0042 heslo neobsahuje. Vyřazení přijímače později mění provozní stav, identitu nemaže. `disabled` je dočasná deaktivace, `revoked` je trvalé vyřazení ([R44](decisions.md)).

### D. Kontrola databázového stavu

Kontrola je read-only. Nic nevkládá, nemění ani nemaže. Kontrolní čtení databáze `sjv` je v checkoutu popsané přes `docker exec -u postgres` do `sjv-postgresql` a `psql -d sjv`. Heslo se nevypisuje. Tato dokumentační revize kontrolu znovu nespouštěla.

Kontroluje se:

- aktivní zařízení podle `devices.code`;
- odpovídající `ingest_sources`;
- aktivní společný endpoint `esp-mqtt`;
- počet a vazby záznamů.

Referenční kontrola, odvozená ze schématu a pravidel resolveru. Není to doslovný záznam příkazu z 28. 12. 2026:

```sql
SELECT id, code, kind, status
FROM devices
WHERE code = 'esp32-test'
  AND status = 'active';

SELECT id, code, kind, msg_key_scope, device_id, endpoint_id
FROM ingest_sources
WHERE kind = 'device'
  AND device_id = (
      SELECT id FROM devices
      WHERE code = 'esp32-test' AND status = 'active'
  );

SELECT id, code, transport, status
FROM ingest_endpoints
WHERE code = 'esp-mqtt'
  AND transport = 'mqtt'
  AND status = 'active';

SELECT
    (SELECT count(*) FROM devices
     WHERE code = 'esp32-test' AND status = 'active') AS active_devices,
    (SELECT count(*) FROM ingest_sources
     WHERE kind = 'device'
       AND device_id = (
           SELECT id FROM devices
           WHERE code = 'esp32-test' AND status = 'active'
       )) AS device_sources,
    (SELECT count(*) FROM ingest_endpoints
     WHERE code = 'esp-mqtt'
       AND transport = 'mqtt'
       AND status = 'active') AS active_esp_mqtt;
```

Skutečný výsledek pro `esp32-test` 28. 12. 2026 na testovacím VPS `sjv-monitoring`:

- `device_id = 1`
- `ingest_source_id = 1`
- `endpoint_id = 1`
- `active_devices = 1`
- `device_sources = 1`
- `active_esp_mqtt = 1`

Tento výsledek ověřuje databázovou registraci. Není to ověření příjmu telegramu.

### E. Přímé ověření resolveru

Jde o read-only test. Připojuje se přes existující `SJV_DATABASE_URL`, hodnotu proměnné nevypisuje, nic nevkládá do databáze a neposílá MQTT zprávu. Ověřený příkaz byl spuštěn v kontejneru `sjv-collector`:

```bash
docker exec -i sjv-collector python - <<'PY'
import os
import psycopg

from sjv_ingest.auth_resolve import (
    resolve_trusted_auth,
    assert_topic_matches_device,
)

with psycopg.connect(os.environ["SJV_DATABASE_URL"]) as conn:
    identity = conn.execute(
        "SELECT current_user, current_database()"
    ).fetchone()

    print("DATABASE:", identity)

    if identity != ("sjv_collector", "sjv"):
        raise SystemExit("FAIL: unexpected database identity")

    auth = resolve_trusted_auth(conn, "esp32-test")

    print("RESOLVER: OK")
    print("device_id:", auth.device_id)
    print("ingest_source_id:", auth.ingest_source_id)
    print("endpoint_id:", auth.endpoint_id)

    topic = "sjv/v1/dev/esp32-test/telegrams"
    matched = assert_topic_matches_device(topic, "esp32-test")

    print("TOPIC:", matched)
    print("RESULT: SUCCESS")
PY
```

Skutečný výsledek:

```text
DATABASE: ('sjv_collector', 'sjv')
RESOLVER: OK
device_id: 1
ingest_source_id: 1
endpoint_id: 1
TOPIC: esp32-test
RESULT: SUCCESS
```

Test potvrzuje funkčnost resolveru a topic guardu, nikoliv skutečný příjem telegramu. Heslo role `sjv_collector` ani hodnota `SJV_DATABASE_URL` se sem nezapisují.

### F. Co následuje

Dne 28. 12. 2026 collector v logu zpracoval izolované zprávy z `esp32-test` s `REJECTED_RAW_WMBUS_MISSING_MSG_KEY` a následným MQTT PUBACK. Tyto testovací zprávy nejsou produkční evidence.

Dne 31. 12. 2026 na produkčním VPS collector zpracoval zprávy z `esp32-test`, dokončil databázové transakce TX1 a TX2 a publikoval Application ACK. Produkční databáze měla podle SQL kontroly 2 699 uložených telegramů z 90 různých měřidel. Publikování, přijetí, zpracování collectorem a ověření výsledných záznamů platných telegramů jsou k 31. 12. 2026 **PROVOZNĚ OVĚŘENO**. Ověření prvního úspěšného uložení produkčních telegramů už není budoucí úkol.

Následující kroky zůstávají samostatné. Tento zápis je nepopisuje jako dokončené:

1. aktuální stav běžícího collectoru jako samostatně ověřitelný stav;
2. kompletní dekódování telegramů;
3. runtime decode worker;
4. ukládání dekódovaných odečtů a Sontex HCA;
5. ověření Alembic headu produkční databáze.

Hostitelská příprava D3, až k ní dojde, není start produkčního dekódování:

1. `sudo ./scripts/install-decode-host.sh` založí účty, skupiny, adresáře a `concurrency.lock`. Jednotky nespustí a pin nevytvoří.
2. Operátor po kontrole zkopíruje `ops/systemd/sjv-decode-helper.service` a `ops/systemd/sjv-decode-launcher.service` do `/etc/systemd/system/`, provede `systemctl daemon-reload` a spustí helper, potom produkční launcher.
3. `sjv-decode-launcher-offline.service` se v běžném provozu nepovoluje. Patří jen k explicitnímu D5.
4. Bez souboru `decode-pin/wmbusmeters-approved-image` zůstane produkční dekódování fail-closed (`image_identity_unapproved` / `decoder_unverified`).
5. Před prvním D5 během na existující databázi musí mít role `sjv_decode_d5` heslo. Po migraci 0042 ho nastaví `sudo ./scripts/set-decode-d5-password.sh` z `PG_DECODE_D5_PASSWORD` v runtime `.env`. Skript roli nevytváří, migraci nespouští a heslo nevypisuje.
6. Hostitelský D5: zdrojový kód je **IMPLEMENTOVÁNO**. `app/backend/uv.lock` je **OVĚŘENO** pomocí `uv` 0.14.0 a `uv lock --check`. Venv `/opt/sjv-decode-d5/venv` je na VPS **NAINSTALOVÁNO**. Jednotky `sjv-decode-d5-url.service` a `sjv-decode-d5.service` zatím nainstalované nejsou. Skutečné dekódování telegramů `3082` a `7447` je **NEPROVEDENO**. Runtime kopie `.env.example` ve stacku se na VPS lišila od Git šablony. `update-env.sh` v tom stavu odmítl pokračovat hláškou `The stack copy of .env.example differs from Git. Run ./scripts/init.sh first.` Šablonu z Gitu nekopíruje. Správný postup je nejdřív `sudo ./scripts/init.sh`, který stackovou kopii srovná s Gitem, a teprve potom `sudo ./scripts/update-env.sh`. Samotný `update-env.sh` tento rozdíl šablony nevyřeší. Po srovnání šablony doplní `PG_DECODE_D5_USER` a `PG_DECODE_D5_PASSWORD`. `PG_DECODE_D5_HOST` a `PG_DECODE_D5_PORT` už nejsou součástí politiky prostředí. Pokud v existujícím runtime `.env` zůstanou, `check-env.sh` je odmítne jako neznámé proměnné; `update-env.sh` neznámé klíče ponechá. Tento zápis produkční runtime `.env` neměnil. Instalace závislostí používá `--frozen --no-dev --no-install-project --only-group d5`. Hostitelské D5 `uv` je oddělené od `uv` při sestavení Docker image. `app/backend/Dockerfile.test`, `app/backend/Dockerfile.import` a `app/collector/Dockerfile` při buildu berou `uv` z pinu v Dockerfile, dnes 0.9.7 s digestem. Runtime stage `uv` neobsahuje. Tento zápis Docker pin neměnil a netvrdí, že Docker buildy používají 0.14.0, dokud nebude ověřena konkrétní image a digest. Runtime D5 používá připravený venv a `uv` při běžném běhu nevyžaduje. URL soubor zapíše root-only jednotka `ops/systemd/sjv-decode-d5-url.service`, která spustí verzovaný `scripts/write-decode-d5-url.sh` z Git checkoutu. Příprava nejdřív ověří cílový adresář, odmítne symlink URL a odstraní předchozí regulérní URL soubor. Teprve potom kontroluje prostředí, runtime mounty, dostupnost Dockeru a aktuální IP. Při jakémkoliv následném selhání starý URL soubor nezůstane použitelný. Instalace a aktualizace obou jednotek ze zdrojů Git, až k ní dojde: `sudo ./scripts/install-decode-d5-systemd.sh`. Skript patří jen do Debian Incus kontejneru SJV, chce root, ověří oba zdrojové unit soubory, nainstaluje je jako `root:root` s módem `0644` a provede `systemctl daemon-reload`. Jednotky nepovolí, nespustí a nerestartuje a nemění jiné služby. Při chybě skončí fail-closed. Jednotky nemají `[Install]` a `enable` se nepoužívá. Tento zápis jednotky neinstaloval, `daemon-reload` nespouštěl a jednotky nestartoval. D5 klient je `/opt/sjv-decode-d5/venv/bin/python -m sjv_decode.d5 --url-file /var/lib/sjv-decode-d5/database.url`. Běží jen jako účet `sjv-decode-d5` (UID/GID `11012`). Otevírá jen `/docker-data/infrastructure-sjv/decode-offline/launcher.sock`, čte jen kandidátní evidenci D2 a nepoužívá produkční socket ani produkční pin. Před AES lookupem provede preflight bez telegramu a bez klíče. Telegramy `3082` a `7447` načte jen přes `sjv_decode_d5_load_telegram()` jako role `sjv_decode_d5`. AES obálku bere jen z `sjv_decode_d5_aes_key_for_raw_telegram()`. D5 nemá přímý `SELECT` na telegramové a měřidlové tabulky a nemá obecný AES lookup workeru. KEK načte jen `load_d5_kek()` ze systemd credential `${CREDENTIALS_DIRECTORY}/app-kek`. Jednotka `ops/systemd/sjv-decode-d5.service` předá credential přes `LoadCredential=app-kek:/docker-data/infrastructure-sjv/secrets/app-kek`. Bez `CREDENTIALS_DIRECTORY`, při prázdné hodnotě nebo bez credential souboru skončí fail-closed a `APP_KEK_PATH` nepoužije. Původní soubor `/docker-data/infrastructure-sjv/secrets/app-kek` zůstává root-only; účet `sjv-decode-d5` ho přes skupiny ani ACL nedostane. JSONL jde launcheru v IPC paměti; launcher ho předá na stdin dekodéru. Výstup obou telegramů tiskne odděleně, bez hex telegramu a bez AES klíče. D5 nemění `raw_telegrams`, `decode_queue`, `meter_readings`, HCA tabulky, `decode_status` ani produkční pin. Databázové heslo patří jen do `/var/lib/sjv-decode-d5/database.url`, ne do argumentu a ne do systemd `Environment`. Compose PostgreSQL port nepublikuje a `sjv-postgresql` nemá v Compose pevnou IP. Před každým spuštěním D5 zjistí root-only oneshot `sjv-decode-d5-url.service` aktuální IPv4 kontejneru `sjv-postgresql` na síti `sjv-internal`. Ověří, že kontejner existuje, běží a je připojen právě k této síti, a odmítne prázdnou, neplatnou nebo nejednoznačnou adresu. `NetworkSettings.Networks` je mapa jména sítě na `EndpointSettings`. `IPAMConfig` je struktura s `IPv4Address`, ne seznam; helper ji neprochází přes `range`. Chybějící `IPAMConfig` odpovídá nepřišpendlené Compose adrese a je přijatelná. Přítomná `IPAMConfig` musí mít platnou IPv4 shodnou s přidělenou adresou. Helper nečte `NetworkSettings.SecondaryIPAddresses`, protože aktuální Docker toto pole neposkytuje. Chyba Docker inspectu nebo templatu skončí fail-closed, writer zkontroluje návratový kód endpoint helperu a nevytvoří falešný úspěch. Při tomto selhání nezůstane starý ani nový URL soubor. Port zůstává `5432` z `scripts/config.sh`. Příprava nenačítá hostname ani IP z `.env` a nemá zálohu na historické adresy `172.21.0.4` nebo `172.21.0.5`. Po rekonstrukci kontejneru se IP může změnit; další příprava ji znovu zjistí. Docker socket smí použít jen tento root-only krok. Jednotka D5 má `Requires=` a `After=` na přípravný krok; obě jednotky mají `RemainAfterExit=no`, takže opakované spuštění D5 přípravu znovu provede. D5 socket Dockeru nedostane. URL a heslo se nevypisují. Adresář `secrets/` má mód `700`. Tato zdrojová úprava práva KEK ani obsah `secrets/` nemění. Spojení D5 se nejdřív nastaví jako read-only a až potom provede `SELECT current_user`. Allowlist v `sjv_decode_d5_telegram_allowlist` povoluje jen ID `3082` a `7447`. Access number se čte z vráceného `canonical_frame` existujícím ingest parserem: u `3082` musí být `13`, u `7447` musí být `22`. HCA očekávání zůstávají doložené hodnoty z porovnání v `docs/wmbusmeters-sontex.md`. Tento zápis D5 na VPS nespouštěl. Skutečné dekódování telegramů `3082` a `7447` zůstává **NEPROVEDENO**.

Notebook při práci s lockfile používá systémový `uv` z NixOS. Cursor nesmí přednostně používat vlastní nekompatibilní binárku. NixOS konfigurace musí být připnutá na revizi Nixpkgs, která obsahuje `uv` 0.14.0. Konkrétní revize Nixpkgs v tomto checkoutu doložená není a tento zápis systémovou NixOS konfiguraci nemění. Instalace D5 patří jen do Debian Incus kontejneru SJV, ne na fyzický NixOS hostitel. `ExecStart` čte `/incus-dir/git/Infrastructure-sjv/app`, protože `DEPLOY_ITEMS` `app/decode_launcher/` nekopíruje. Po změně kódu v checkoutu stačí restartovat už nainstalované jednotky. Aktualizace jednotek ze zdrojů Git zopakuje `sudo ./scripts/install-decode-d5-systemd.sh`. Jednotky se tímto zápisem neinstalovaly a nespouštěly.

### Stav `esp32-test`

Historicky 28. 12. 2026 na tehdejším testovacím VPS byl MQTT účet podle `mqtt-users.sh list` `enabled`. Společný endpoint `esp-mqtt` existoval. Databázová registrace `esp32-test` byla ověřená: `device_id = 1`, `ingest_source_id = 1`, `endpoint_id = 1`. Přímé vyhodnocení identity resolverem a topic guardem v kontejneru `sjv-collector` skončilo `RESULT: SUCCESS`. Později téhož dne byly v logu collectoru pozorovány izolované zprávy z `esp32-test` s `REJECTED_RAW_WMBUS_MISSING_MSG_KEY` a následným MQTT PUBACK. Tyto testovací zprávy nejsou produkční evidence. Dne 31. 12. 2026 collector na produkčním VPS zpracoval zprávy z `esp32-test`, dokončil TX1 a TX2 a publikoval Application ACK. SQL kontrola doložila 2 699 uložených telegramů z 90 různých měřidel. Aktuální stav běžícího collectoru zůstává samostatně ověřitelný stav.

Dřívější read-only kontrola téhož dne ještě našla chybějící endpoint a chybějící registraci. Ten stav pozdější založení a registrace nahradily. Historicky 27. 12. 2026 v 12:46:36 +01:00 měly tabulky `devices`, `ingest_sources` a `ingest_endpoints` po 0 řádcích. Collector při chybějící registraci odmítá zprávy zcela neznámého přijímače bez záznamu v `ingest_rejections`. Známý deaktivovaný nebo vyřazený přijímač zapisuje auditní `auth_failed`. To není chyba CRC ani MQTT autentizace. Aktualizace firmware a `pass_all` registrační vazby nenahrazují. Collector zařízení ani endpoint nevytváří. Tato dokumentační revize nové připojení k databázi neprovedla.

## Ruční odečet měřidla

Kumulativní ruční odečet se zapisuje přímo do PostgreSQL podle [manual-meter-reading.md](manual-meter-reading.md). Postup není rádiový příjem telegramu, není import souboru a není implementované administrační API `POST /admin/readings/manual`. Dne 31. 12. 2026 byl na produkční databázi tímto SQL postupem uložen ruční odečet vodoměru `04806798`. Historický příklad se znovu nespouští beze změny identifikace měřidla, času, hodnoty, důvodu a `source_key`.

## Diagnostický MQTT přístup

Účel: MQTT Explorer na administračním notebooku čte topic `sjv/v1/dev/esp32-test/telegrams` bez veřejné MQTT/TLS cesty přes Traefik. ESP32 zůstává připojené vlastním Client ID `esp32-test` přes `:8883`.

Každý současně připojený MQTT klient musí mít unikátní Client ID. Při připojení druhého klienta se stejným ID Mosquitto ukončí předchozí spojení (`session taken over`). Automatické opakované připojování obou klientů se stejným ID může způsobit cyklus vzájemného odpojování. Diagnostické instance MQTT Exploreru musí používat vlastní ID. Diagnostický klient nesmí používat produkční ID `sjv-collector`. Kolize Client ID Explorerů se nesmí zaměňovat za restart collectoru.

Cesta spojení:

```text
MQTT Explorer → WireGuard → 10.100.101.1:1883 → DNAT na VPS → 10.10.10.20:1883 → Docker → Mosquitto
```

Veřejný MQTT/TLS přístup ESP je `MQTT_HOSTNAME:8883` a končí v Traefiku. Diagnostická cesta je plain MQTT `1883` a smí jít jen přes WireGuard. Projekt Infrastructure-sjv DNAT ani firewall VPS nespravuje. Předpoklad mimo Compose, sladěný s E8: DNAT `10.100.101.1:1883` na `10.10.10.20:1883`; firewall povolí diagnostický TCP port `1883` pouze při vstupu přes WireGuard rozhraní `wg1`; zdrojová síť musí být `10.100.101.0/24`; veřejné rozhraní `ens3` nesmí port `1883` přijímat ani přesměrovávat; ostatní přístupové cesty k diagnostickému portu mají být standardně zakázány, pokud nejsou samostatně výslovně schváleny; veřejný DNAT `8883` zůstává beze změny. Dne 28. 12. 2026 po ponechání pouze jednoho Exploreru uživatel potvrdil načítání telegramů. Úplná kontrola vstupního rozhraní `wg1`, zdrojové sítě a zákazu přístupu z `ens3` tím není uzavřená. Viz [external-changes.md](external-changes.md#e8-diagnostický-mqtt-přes-wireguard).

Checkout připravuje Compose tak, aby publikoval jen `10.10.10.20:1883:1883`. Mosquitto zůstává na `sjv-internal` a `sjv-mqtt-admin` a je připojené k `sjv-mqtt`, protože Docker na tomto serveru port z čistě interních sítí nepublikoval. `sjv-mqtt` je samostatná neinterní síť jen pro tuto publikaci. Mosquitto není na `sjv-proxy`, takže s Traefikem, backendem ani webem tuto síť nesdílí. Neinterní síť umožňuje odchozí konektivitu, kterou interní sítě nemají. Bind `10.10.10.20:1883` omezuje adresu publikace, nikoli zdrojové adresy klientů. Skutečné omezení na WireGuard musí zajistit firewall a DNAT VPS podle E8: vstup jen přes `wg1`, zdrojová síť `10.100.101.0/24` a zákaz příjmu i přesměrování `1883` na `ens3`. Traefik a collector dál používají `sjv-mosquitto:1883` na `sjv-internal`. Veřejná MQTT/TLS cesta ESP přes Traefik `:8883` zůstává beze změny.

Tyto čtyři stavy se nesmějí zaměnit:

- změna v checkoutu: Compose a dokumentace jsou v pracovním stromu;
- nasazení Compose: samostatný krok na VPS, tento zápis ho neprovádí;
- ověření publikace portu přes `sjv-mqtt`: samostatná provozní kontrola, dosud neuzavřená tímto zápisem;
- ověření WireGuard DNAT a firewallu: samostatná kontrola mimo tento repozitář, dosud neuzavřená tímto zápisem.

Dne 28. 12. 2026 Mosquitto zaznamenal opakované `session taken over` u Client ID `mqtt-explorer-sjv-01` a po ponechání pouze jednoho Exploreru uživatel potvrdil načítání telegramů. To není úplné ověření publikace portu, DNAT ani firewallu.

Dynamická konfigurace je v `/docker-data/infrastructure-sjv/mosquitto/data/dynamic-security.json`. Existující uživatele a role tento postup nepřepisuje. Bootstrap `init-mosquitto-dynsec.sh` účet `sjv-monitor` nezakládá.

Admin údaje se načtou na hostiteli ze souboru runtime `.env` příkazy `set -a`, `. /docker-data/stacks/infrastructure-sjv/.env` a `set +a`. Tím se `MQTT_ADMIN_USER` a `MQTT_ADMIN_PASSWORD` stanou proměnnými prostředí hostitele. Do kontejneru se předají přes `docker exec -e MQTT_ADMIN_USER -e MQTT_ADMIN_PASSWORD`, tedy jako prostředí procesu v kontejneru, ne jako literál v dokumentaci. Uvnitř kontejneru `mosquitto_ctrl` dostane jméno přes `-u "$MQTT_ADMIN_USER"` a heslo přes `-P "$MQTT_ADMIN_PASSWORD"`. Přepínač `-P` předá heslo jako argument procesu `mosquitto_ctrl`, takže heslo je v argv tohoto procesu uvnitř kontejneru. Heslo se nevypisuje a do dokumentace ani do Gitu se nezapisuje. Nepoužívej `set -x`, protože by shell vypsal expandované hodnoty včetně hesla. `createClient` se spouští bez `-p`, takže nové heslo účtu `sjv-monitor` se zadá interaktivně.

Příkazy na hostiteli Incus kontejneru `sjv-monitoring`:

```bash
set -a
. /docker-data/stacks/infrastructure-sjv/.env
set +a
docker exec -it \
  -e MQTT_ADMIN_USER \
  -e MQTT_ADMIN_PASSWORD \
  sjv-mosquitto \
  sh
```

Příkazy uvnitř kontejneru `sjv-mosquitto`:

```bash
mosquitto_ctrl -h 127.0.0.1 -p 1883 -u "$MQTT_ADMIN_USER" -P "$MQTT_ADMIN_PASSWORD" dynsec createRole monitor-readonly
mosquitto_ctrl -h 127.0.0.1 -p 1883 -u "$MQTT_ADMIN_USER" -P "$MQTT_ADMIN_PASSWORD" dynsec addRoleACL monitor-readonly subscribeLiteral sjv/v1/dev/esp32-test/telegrams allow
mosquitto_ctrl -h 127.0.0.1 -p 1883 -u "$MQTT_ADMIN_USER" -P "$MQTT_ADMIN_PASSWORD" dynsec addRoleACL monitor-readonly publishClientReceive sjv/v1/dev/esp32-test/telegrams allow
mosquitto_ctrl -h 127.0.0.1 -p 1883 -u "$MQTT_ADMIN_USER" -P "$MQTT_ADMIN_PASSWORD" dynsec createClient sjv-monitor -i mqtt-explorer-sjv-01
mosquitto_ctrl -h 127.0.0.1 -p 1883 -u "$MQTT_ADMIN_USER" -P "$MQTT_ADMIN_PASSWORD" dynsec addClientRole sjv-monitor monitor-readonly
mosquitto_ctrl -h 127.0.0.1 -p 1883 -u "$MQTT_ADMIN_USER" -P "$MQTT_ADMIN_PASSWORD" dynsec getRole monitor-readonly
mosquitto_ctrl -h 127.0.0.1 -p 1883 -u "$MQTT_ADMIN_USER" -P "$MQTT_ADMIN_PASSWORD" dynsec getClient sjv-monitor
exit
```

Po `createClient` zadej nové heslo účtu `sjv-monitor` na výzvu. Admin heslo se znovu nezadává, protože je v `-P`. Po návratu na hostitele spusť `unset MQTT_ADMIN_USER MQTT_ADMIN_PASSWORD`.

`getRole` musí ukázat jen ty dvě ACL. `getClient` musí ukázat username `sjv-monitor`, Client ID `mqtt-explorer-sjv-01` a roli `monitor-readonly`.

MQTT Explorer:

- Host: `10.100.101.1`
- Port: `1883`
- Protocol: MQTT
- TLS: vypnuto
- Username: `sjv-monitor`
- Client ID: `mqtt-explorer-sjv-01`
- Topic: `sjv/v1/dev/esp32-test/telegrams`

Dne 28. 12. 2026 Mosquitto zaznamenal opakované `session taken over` u Client ID `mqtt-explorer-sjv-01`. Collector přitom zůstal `running`, `healthy`, `Restarts=0`. Po ponechání pouze jednoho Exploreru uživatel potvrdil normální chování a načítání telegramů.

Negativní kontrola: účet smí zprávy jen přijímat. Publikace `sjv-monitor` na stejný topic se nesmí dostat k odběrateli. U MQTT 3.1.1 samotný PUBACK doručení nedokazuje, proto se kontroluje skutečné doručení autorizovaným pozorovatelem. Odběr jiného topicu musí selhat.

Obnova: po znovuvytvoření kontejneru Compose znovu připojí sítě a publikuje `10.10.10.20:1883`. Persistentní `dynamic-security.json` zachová účet, pokud datový adresář zůstal. Při nové instalaci nejdřív bootstrap provozních účtů a start Mosquitta, potom výše uvedený postup `sjv-monitor`. DNAT a firewall na VPS se obnovují mimo tento repozitář. Heslo účtu se z Gitu neobnovuje.

Opakované spuštění je bezpečné. Pokud se nic nezměnilo, soubory se nepřepisují a nevzniká záloha. `reload.sh` volá stejný `deploy.sh`. V testovacím režimu `deploy.sh` bez `--render-only` skončí chybou a Docker nezavolá.

## Hodnoty k doplnění

| Proměnná | Kdy | Poznámka |
| --- | --- | --- |
| `SJV_DOMAIN` | před nasazením | uživatelská hodnota, platné DNS jméno. V šabloně je `example.com`. `check-env.sh` ho odmítne |
| `MQTT_HOSTNAME` | před nasazením / K4.3 | **Aktuální testovací hodnota (R42):** `sjv-mqtt.serveftp.org` → `45.83.105.123` (jediný konfigurační zdroj; Traefik HostSNI + LE). Šablona: `mqtt.example.com`. Historické `mqtt.sjv.serveftp.org` DynDNS nepodporovalo a již se nepřekládá. VPS 16. 12. 2026: hodnota nastavena; záloha `.env.bak.20261216-184718`; `--render-only` + restart Traefik; veřejný healthcheck OTESTOVÁNO (viz krok 9.7). Produkční hostname po přenosu není přiřazené |
| `DOCKER_*_SUBNET`, `DOCKER_*_GATEWAY` | v šabloně, kategorie `user` | `172.20.0.0/24`, `172.21.0.0/24`, `172.22.0.0/24`, `172.23.0.0/24`, brány `.1`. Bez překryvu navzájem ani s `10.10.10.0/24`, `10.100.101.0/24`, `10.110.110.0/24`, `10.120.120.0/24` a `172.17.0.0/16`. Existující hodnotu sync ponechá |
| `ADMIN_IP_ALLOWLIST` | před nasazením | privátní CIDR oddělené mezerou, nikdy `0.0.0.0/0` |
| `TRAEFIK_ACME_EMAIL` | před `TRAEFIK_TLS_MODE=letsencrypt` | v režimu `local` může zůstat placeholder |
| `TRAEFIK_IMAGE`, `CROWDSEC_IMAGE` | v šabloně | tag a index digest, kategorie `framework` |
| `POSTGRES_IMAGE` | v šabloně | `postgres:19.0` a index digest, kategorie `framework`. Tag `19` ani `latest` validace nepřijme |
| `PGBACKREST_VERSION` | v šabloně | přesně `2.60.1`, kategorie `framework`. Samostatný image pgBackRest nevzniká |
| `PG_DECODE_D5_USER`, `PG_DECODE_D5_PASSWORD`, `PG_DB` | před D5 | D5 runtime z `.env` čte jen tyto přihlašovací údaje. Host se bere z aktuální IPv4 `sjv-postgresql` na `sjv-internal`. Port je pevně `5432`. `PG_DECODE_D5_HOST` a `PG_DECODE_D5_PORT` už v šabloně nejsou |
| `CROWDSEC_BOUNCER_PLUGIN` | v šabloně | verze pluginu `v1.8.1`, ne API klíč |
| `CROWDSEC_BOUNCER_PLUGIN_HASH` | v šabloně | sha256 zipu z `plugins.traefik.io`, ne API klíč |
| `PROXY_PROTOCOL_TRUSTED_IPS` | před `PROXY_PROTOCOL_MODE=haproxy` | `10.10.10.1/32` je očekávaná zdrojová adresa HAProxy. Před spolehnutím se na ni se potvrdí skutečným provozem z kontejneru |
| `RESTIC_REPOSITORY`, `RESTIC_REST_PASSWORD` | před ostrými daty | závisí na E5, E6; prázdné = varování |
| `SMTP_*`, `MAIL_FROM` | fáze 9 | závisí na E7; prázdný `SMTP_HOST` = notifikace zůstávají ve frontě |

## Politika proměnných (`ENV_POLICY`)

Definice je v `scripts/lib/env/policy.sh`. Každá proměnná v `.env.example` musí mít politiku a naopak.

| Politika | Chování `update-env.sh` |
| --- | --- |
| `framework` | hodnota vždy podle `.env.example`; ruční změnu vrátí (po záloze) |
| `user` | existující hodnotu ponechá; chybějící doplní z `.env.example` |
| `generated` | existující tajemství ponechá; chybějící nebo `set_*` vygeneruje (48 znaků, URL-safe) a nevypíše |

Proměnné, které v `.env` jsou, ale politika je nezná, se nemažou. Přesunou se na konec souboru pod komentář a `check-env.sh` je hlásí jako chybu, dokud je správce neodstraní.

## Bezpečnost `.env`

- `.env` leží jen v `/docker-data/stacks/infrastructure-sjv/`, nikdy v Git checkoutu (`check-env.sh` to kontroluje).
- Práva 600, vlastník root. Hodnoty bez uvozovek; znaky `$`, `` ` ``, `"`, `'`, `\`, `#`, CR a mezery na okrajích jsou odmítnuté. Soubor se nikdy nespouští přes `source` ani `eval`.
- Před každým přepsáním vznikne záloha `.env.bak-<UTC čas>`. Nejdřív se zapíše do dočasného souboru s právy 600 a teprve potom se přejmenuje, takže pod konečným názvem není ani krátce čitelná pro skupinu. Obsah se porovná se zdrojovým `.env`. Nový `.env` se stejně zapisuje do `.env.tmp.*` a přejmenuje. Když zápis spadne nebo dostane signál, smaže se jen ten dočasný soubor, který běh sám založil.
- Osiřelý `.env.tmp.*` je pro `check-env.sh` chyba. Skript ho nemaže.
- Zálohy se nemažou automaticky. Při více než 20 zálohách skript varuje, staré zálohy odstraňuje správce ručně.
- Nečitelný `.env` (duplicitní klíč, řádek bez `=`, nebezpečná hodnota) ani symlink se nepřepíše. Skript skončí chybou s číslem řádku, bez hodnoty.
- Souběžné spuštění `update-env.sh` brání zámek `.env.lock` (čekání 10 s).
- Výstupy skriptů obsahují jen jména proměnných. Citlivé hodnoty se zobrazují jako `<hidden>`.

## Testovací režim

`SJV_TEST_BASE_DIR` přesměruje `/docker-data` i `/docker-zaloha` jen do adresáře `.test-tmp/<běh>/base` uvnitř checkoutu. Porovnání je textové, ne regulární výraz, a symlink v kterékoli složce cesty je odmítnutý. V testovacím režimu se přeskočí kontrola rootu a mountpointu. Používá ho jen `test.sh`, ruční použití není potřeba.

## Sítě a bouncer

`deploy.sh` před vytvořením sítě zkontroluje, že nekoliduje s už existující sítí Dockeru. Síť, kterou projekt nezaložil, se nepřepisuje. `sjv-internal` a `sjv-mqtt-admin` jsou interní. `sjv-proxy`, `sjv-mqtt` a `sjv-egress` interní nejsou, protože Traefik potřebuje ACME, stažení pluginu a publikaci portů včetně MQTT `:8883`, Mosquitto potřebuje `sjv-mqtt` k publikaci diagnostického `10.10.10.20:1883`, a CrowdSec hub potřebuje egress. `sjv-mqtt` je samostatná neinterní síť bez Traefiku, backendu a webu. `sjv-mqtt-admin` slouží jen správě ESP MQTT účtů a Mosquittu; PostgreSQL na ni nepatří.

Bouncer klíč není v `.env` ani v Gitu. Vznikne až v běžícím CrowdSec a uloží se do `/docker-data/infrastructure-sjv/traefik/crowdsec/BOUNCER_KEY_sjv-traefik`. Do prvního `post-deploy.sh` Traefik middleware bounceru nemá. `post-deploy.sh` maže jen bouncer jména `sjv-traefik`.

## Logy Traefiku

Limit `json-file` v Compose omezuje jen stdout kontejneru. Soubory `traefik.log` a `access.log` se jím nerotují.

- `traefik.log` rotuje proces Traefiku: 20 MB, 14 záloh, 14 dní, gzip. Signál USR1 tento soubor znovu neotevírá, proto ho skript nepřesouvá.
- `deploy.sh` před `docker compose up` založí prázdný `access.log` s právy 640, když soubor ještě není. CrowdSec tak při prvním startu najde `/logs/access.log` a kvůli chybějícímu souboru se nerestartuje. Existující obsah se nepřepisuje. Symlink se odmítne. `--render-only` soubor nezakládá.
- `access.log` Traefik sám nerotuje. `sudo ./scripts/rotate-traefik-logs.sh` udělá copytruncate: zkopíruje obsah, po úspěšném gzipu zkrátí původní soubor na nulu a ponechá inode, vlastníka i práva. CrowdSec dál čte `/logs/access.log`. Řádky zapsané mezi kopií a zkrácením mohou chybět. Při přerušení před zkrácením zůstane původní soubor a smaže se jen nedokončený dočasný soubor. Archivů se drží 14, práva 640. Prázdný soubor se nerotuje. `--force` přeskočí práh 20 MB a 24 hodin, prázdný soubor stejně nechá být.
- Návrh hodinového timeru je `ops/systemd/sjv-traefik-logrotate.service` a `.timer`. Cesta checkoutu v jednotce je pořád nepotvrzená konvence. Jednotky se do NixOS neinstalují. Než timer běží, strop `access.log` nastane až po ručním spuštění skriptu.

## Vzdálená záloha

Služba `sjv-backup` je v `compose/30-backup.yml`; `deploy.sh` ji spouští bez PostgreSQL a Compose ji při chybějícím image sestaví. `sudo ./scripts/backup.sh run` vytváří jen lokální přípravu: pgBackRest zálohu, kontrolu WAL archivace, logický SQL dump, kopii runtime a recovery souborů, manifest `backup-manifest.json` a atomické zveřejnění přes `preparations/current`. Restic snapshot nespouští. `sudo ./scripts/backup.sh status` ukazuje stav lokální přípravy; `restic: not_run` je očekávané a není selháním vzdálené zálohy. Denní snapshot vytváří program `/usr/local/bin/sjv-backup` v kontejneru `sjv-backup`, buď plánovačem `supervise`, nebo jednorázově `run daily`. Cesta `/usr/local/bin/sjv-backup.sh` v image není. `init-backup.sh` zůstává jednorázové založení repozitáře a plánovač nespouští.

1. `sudo ./scripts/init.sh` založí `postgresql/`, `pgbackrest/`, `pgbackrest/archive/`, `preparations/` a `backup-locks/`. Adresáře, do kterých zapisuje uživatel image PostgreSQL, mají mód 2770 a při běhu `init.sh` jako root skupinu 999.
2. Do runtime `.env` zapiš obě proměnné. Heslo v URL být nesmí. `RESTIC_REST_PASSWORD` je HTTP heslo REST serveru. Šifrovací heslo je až soubor v dalším kroku. `RESTIC_REST_USERNAME` a `RESTIC_PASSWORD` se do `.env` nezapisují. Rozdíl a změna HTTP hesla jsou v [INSTALLATION.md](../INSTALLATION.md#změna-hesla-rest-serveru) a [backup-strategy.md](backup-strategy.md#hesla-a-přístupové-údaje).

```bash
RESTIC_REPOSITORY=rest:https://infrastructure-sjv@10.100.101.12:8000/infrastructure-sjv/
RESTIC_REST_PASSWORD=<heslo uživatele rest-server>
```

3. Heslo šifrovacího klíče ulož mimo `.env`. Příkaz hodnotu nevypisuje; soubor otevři v editoru.

```bash
install -m 600 /dev/null /docker-data/infrastructure-sjv/secrets/restic-key-password
```

4. Certifikát domácího serveru ulož jen pro čtení služby. Soubor smí mít práva 644, protože nejde o heslo.

```bash
install -m 644 /cesta/k/rest-server.crt /docker-data/infrastructure-sjv/secrets/restic-rest-server.crt
```

5. `sudo ./scripts/check-env.sh` a teprve potom schválené `sudo ./scripts/deploy.sh`. To spustí Traefik, CrowdSec a `sjv-backup`, ale ne PostgreSQL.
6. `sudo ./scripts/init-backup.sh` jednorázově ověří současný repozitář a založí ho jen tehdy, když ještě neexistuje. Heslo REST, soubor klíče a certifikát musí být na místě. Chyba připojení, TLS, HTTP 401 nebo hesla klíče `init` nespustí a skript skončí chybou. Příkaz plánovač nespustí a kontejner po sobě nenechá.
7. Po deployi lze stav kontrolovat v `docker logs sjv-backup`, healthcheckem `docker inspect sjv-backup` a soubory `state/sjv-backup-daily.json`, `state/sjv-backup-wal.json`, `state/sjv-backup-last-attempt.json`, `state/sjv-backup-last-restorable.json` a `state/sjv-backup-daily.date`. Healthcheck ověřuje heartbeat plánovače, nikoli úspěch snapshotu.
8. Ruční denní snapshot: `docker exec sjv-backup /usr/local/bin/sjv-backup run daily`. Použije prostředí kontejneru, secrets, CA certifikát a interní zámky. Nepoužívá se `docker exec restic` ani ruční předávání hesel. `sjv-backup supervise` je trvalý plánovač. `sjv-backup run wal` je jednorázový WAL snapshot. Pokud denní marker už patří stejnému kalendářnímu dni, nová lokální příprava sama nový naplánovaný denní snapshot nezaručí. Čerstvá záloha po nové přípravě vyžaduje samostatné `run daily`. Kontrola porovná `preparations/current`, `backup-manifest.json`, `/state/sjv-backup-daily.json` a `/state/sjv-backup-last-restorable.json`. Rozhoduje shoda `preparation_id` a snapshot tagu.
9. Při `failed` se záloha za úspěšnou nepovažuje. Plánovač pokračuje. Další `wal` je až po 300 s. Přeskočení kvůli obsazenému `restic-job.lock` nebo `repo.lock` má vlastní stav a další pokus po 60 s (`SJV_BACKUP_WAL_RETRY_SECONDS`). Čas posledního pokusu je `state/sjv-backup-wal.epoch`, čas dalšího pokusu `state/sjv-backup-wal.next`. Restart se řídí tím druhým a nespouští sérii pokusů. `wal` na zámky nečeká. Dlouhá denní úloha může interval `wal` překročit; druhý Restic se nespouští. `forget` a `prune` se na VPS nespouštějí.

### Co provozní stavy potvrzují

Lokální přípravu potvrzují `backup.json`, `backup-last-success.json`, `backup-last-preparation.json`, manifest `ready` a marker `preparations/current`. `backup.sh run` denní Restic nespouští. `backup.sh status` s `restic: not_run` popisuje jen lokální přípravu.

Denní Restic potvrzují `sjv-backup-daily.json` se `status: ok` a `sjv-backup-last-restorable.json`. `sjv-backup-last-attempt.json` drží poslední denní pokus a počet selhání. `sjv-backup-daily.date` je denní marker plánovače. `sjv-backup-wal.json` je poslední WAL úloha. `last-restorable` je lokální stavová evidence úspěšně vytvořeného snapshotu a kontroly: jeden snapshot dané `preparation_id`, manifest, dump, `runtime.env`, zkopírované recovery soubory, shodné kopie `backup.info`, `backup.manifest` a `archive.info`, konkrétní backup podle `pgbackrest_label` a celý WAL rozsah od `backup-archive-start` do `backup-archive-stop`, včetně názvu, archive ID z `archive.info` a SHA1 dekomprimovaného obsahu každého segmentu. Název markeru zůstává kvůli kompatibilitě. Není náhradou za skutečný test obnovy a nenahrazuje `restic check` ani `pgbackrest verify`. Datum markeru ani `backup.sh status` samy nestačí; rozhoduje shoda `preparation_id` a snapshot tagu.

`backup-last-restic.json` scheduler neaktualizuje. Prázdné `restic_finished_at` proto samo o sobě neznamená selhání denního Resticu a není důkazem jeho úspěchu.

Rozlišovat:

1. kontrola snapshotu — implementováno ve zdrojovém kódu `sjv-backup`: celý WAL rozsah backupu, u každého segmentu název, archive ID z `archive.info` a SHA1 dekomprimovaného WAL. Úspěšný snapshot 27. 12. 2026 a `last-restorable` tuto evidenci identity potvrzují. Nejsou testem obnovy;
2. kontrola integrity celého repozitáře — `restic check` a `pgbackrest verify` jsou **PROVOZNĚ OVĚŘENO** 20. 12. 2026. Tento zápis je znovu nespouštěl;
3. skutečná obnova — N2 20. 12. 2026 ověřil lokální pgBackRest obnovu a logický dump. Obnova celého Restic snapshotu a PITR zůstávají otevřené.

Při neúspěšné kontrole snapshotu se nový `last-restorable` nezapisuje a předchozí marker zůstává. Detail je v [backup-strategy.md](backup-strategy.md#kontrola-obsahu-denního-snapshotu).

### Provozní evidence záloh 27. 12. 2026

Podle doložení z testovacího VPS. Tento zápis VPS znovu nekontroloval a evidenci neslučuje se snapshotem 20. 12. 2026.

Lokální příprava: 27. 12. 2026, preparation ID `20261227T203228Z-1087011-15826`, manifest `status=ready`, pgBackRest label `20261227-213228F`, typ `full`, WAL archivace `ok`, dump `sjv-20261227T203240Z.dump`, runtime config `ok`, `app_kek` `not_required`. ACME, dashboard htpasswd a CrowdSec bouncer key byly zkopírovány. Dokončení přípravy `2026-12-27T20:32:40Z`.

Restic: spuštění `2026-12-27T20:35:29Z`, dokončení `2026-12-27T20:35:54Z`, stejné preparation ID, tag `sjv-daily-prep-20261227T203228Z-1087011-15826`, snapshot ID `44f173ce63914881a13e495b45893d6a0d55d4331e989f78baf6d31165471f16`, status `ok`, exit code `0`. Zpracováno 16 408 souborů, 625,036 MiB. Přírůstek po deduplikaci 25,213 MiB. `last-restorable` potvrzuje stejnou preparation ID, tag a snapshot ID. `consecutive_failures=0`. Po ručním spuštění zůstal kontejner `running`, health `healthy`, scheduler procesy běžely a denní marker byl `2026-12-27`.

Jde o úspěšnou přípravu a vytvoření Restic snapshotu s evidencí identity. Není to test obnovy.

### Provozní evidence záloh 20. 12. 2026

Podle doložení z testovacího VPS, tento zápis VPS znovu nekontroloval:

- lokální příprava `20261220T065832Z-3913888-20855` vznikla po úspěšném `backup.sh run`;
- pgBackRest full backup `20261220-075833F` a dump `sjv-20261220T065837Z.dump` jsou v `backup-last-success.json`;
- denní snapshot `6ed56e7ca14702e44cac0d1483ef29e4a27ef5c39e7d186824264882dc5ba951` a `last-restorable` se `status: ok`;
- `backup-last-restic.json` zůstalo prázdné, v souladu se statickým auditem;
- po opravě přístupu `sjv-backup` přes `group_add: "999"` scheduler hlásí denní zálohu `status: ok`.

Oficiální image PostgreSQL používá UID/GID 999. pgBackRest vytváří adresáře 0750 a soubory 0640. Kontejner `sjv-backup` běží jako UID 0 s `cap_drop: ALL`, takže bez doplňkové skupiny nemohl číst pgBackRest adresáře. Provozní oprava přidala do `compose/30-backup.yml` `group_add: "999"`. Vlastníci a oprávnění pgBackRest se neměnili. Po nasazení je denní běh ověřený jako `status: ok`.

Historický zápis v okamžiku této evidence: N2 zůstával OPEN. Pozdější doložení 20. 12. 2026: N2, `restic check` a `pgbackrest verify`. Obnova celého Restic snapshotu zůstává otevřená. N2 ani kontroly repository tuto obnovu nenahrazují.

## Záloha a obnova PostgreSQL

Běžná záloha a obnova do samostatného clusteru jsou různé operace. První start obnoveného clusteru je další krok po příkazu `pgbackrest restore`. Návrat do provozu se rozhoduje až po něm.

### Běžná záloha

Izolovaný test 20. 11. 2026 na PostgreSQL 19.0 a pgBackRest 2.60.1 provedl v pořadí `pgbackrest --stanza=sjv stanza-create`, `pgbackrest --stanza=sjv check` a `pgbackrest --stanza=sjv --type=full backup`. Repozitář byl zapisovatelný mount `/backup/pgbackrest`, `archive_mode=on` a `archive_command` posílal WAL přes `pgbackrest --stanza=sjv archive-push %p`. Plná záloha `20261120-212608F` měla 30,3 MB a 1 273 souborů. Archiv obsahoval WAL `000000010000000000000001` až `000000010000000000000005`. `expire-auto` zůstalo vypnuté a `pgbackrest expire` se nespustil.

Tento test neběžel na `/docker-data`, nespustil `backup.sh` a nevytvořil rozdílovou zálohu ani vzdálenou Restic kopii. Produkční adresáře pro stejné cesty v kontejneru jsou `/docker-data/infrastructure-sjv/postgresql` a `/docker-zaloha/backups/infrastructure-sjv/pgbackrest`.

### Obnova do samostatného clusteru

Postup ověřený izolovaným testem. Obnova zapisovala do vlastního prázdného datového adresáře. Původní cluster a původní stanza zůstaly nedotčené.

1. Původní databázová služba se před návratem obnoveného clusteru do jejího datového adresáře zastaví. Izolovaný test ji nezastavoval, protože obnovoval do jiného adresáře a jiného kontejneru. Příkaz produkčního zastavení ani přepnutí adresářů ověřený není.
2. Připraví se samostatný prázdný datový adresář. V testu to bylo `/tmp/sjv-pg-itest/restore`, v kontejneru mount `/var/lib/postgresql`. Původní PGDATA se znovu nepoužije.
3. Původní repozitář pgBackRest musí být dostupný na `/backup/pgbackrest`. V testu to byl `/tmp/sjv-pg-itest/repo`.
4. Při `pgbackrest restore` i při prvním startu obnoveného clusteru se repozitář připojí jen pro čtení. Zkoušený postup jiný režim nevyžadoval.
5. Obnovu provede `pgbackrest --stanza=sjv --pg1-path=/var/lib/postgresql/19/docker restore`. V testu příkaz skončil `restore command end: completed successfully`, obnovil sadu `20261120-212608F` a zapsal `postgresql.auto.conf`.
6. Dokončení příkazu `pgbackrest restore` ještě neznamená, že obnovený PostgreSQL cluster nastartuje. První pokus spustil cluster bez repozitáře. Recovery potřebovalo WAL, `archive-get` nenašel `/backup/pgbackrest/archive/sjv/archive.info` a server skončil na `could not locate required checkpoint record`. Repozitář proto zůstane dostupný i během recovery a prvního startu.
7. Obnovený cluster nesmí zapisovat WAL do původní stanza. V testu tomu bránil mount repozitáře `ro`. Seznam souborů archivu se během obnovy a startu nezměnil.
8. Obnovený cluster se spouští s `postgres -c archive_mode=off`. V testu `current_setting('archive_mode')` vrátilo `off`.
9. Po startu se ověří, že recovery doběhlo, `pg_isready` databázi `sjv` přijímá, verze je PostgreSQL 19.0 a data sedí se zdrojem. V testu byly obnovené řádky `1|alpha`, `2|beta`, `3|gamma` a jejich `md5` `998376a4d170c152ed7f47c9168b3281` stejný jako ve zdroji.
10. Teprve po těchto kontrolách se rozhoduje, zda obnovený cluster přejde do provozu. Přepnutí na původní datový adresář, zapnutí `archive_mode=on` a další archivace do původní stanza ověřené nejsou.

PITR na zvolený čas, `pgbackrest verify`, obnova ze vzdáleného Restic snapshotu a skript `restore.sh` součástí tohoto izolovaného testu 20. 11. 2026 nebyly. Pozdější `pgbackrest verify` 20. 12. 2026 je kontrola repository, ne obnova celého Restic snapshotu.

## Řízený start testovacího PostgreSQL (K1)

Tento oddíl je připravený postup. Audit 20. 12. 2026 PostgreSQL nespouštěl, migrace nespouštěl a na VPS nic neměnil. Pozdější doložení téhož dne je v oddílu výsledku níže. Tento dokumentační zápis na VPS nic nespouštěl.

Uživatel 20. 12. 2026 schválil pokračování K1 na **testovacím** VPS i při nedokončeném N2. Schválení platí jen pro testovací PostgreSQL a tento řízený postup. Neopravňuje k práci s produkčními daty, k nasazení collectoru, k `backup.sh run` (N2) ani k Alembic migraci.

**Přijaté riziko v okamžiku schválení K1:** N2 tehdy nebylo dokončené. Tehdy doložená platná `preparations/current` ani úspěšná Restic záloha s nenulovým počtem souborů neexistovaly. `stanza-create` zálohu nenahrazuje. Existence adresáře nebo repository pgBackRest obnovitelnost nedokazuje. Start testovací databáze není důkaz úspěšné zálohy. Pozdější N2, `restic check` a `pgbackrest verify` jsou v evidenci záloh výše a nejsou obnovou celého Restic snapshotu.

`deploy.sh` PostgreSQL nespouští. Pomocné `docker_compose` v `scripts/lib/deploy/docker.sh` umí `up`, ale žádný skript `sjv-postgresql` nespouští. Start je ruční `docker compose` ze stacku, stejně jako u Mosquitta. Holý `docker compose` bez `TRAEFIK_PROXY_ADDRESS` selže, protože projekt includuje `compose/10-traefik.yml`.

Konfigurace:
- služba a kontejner `sjv-postgresql`, image `infrastructure-sjv/sjv-postgresql:19.0`, základ `POSTGRES_IMAGE` (`postgres:19.0` + digest), pgBackRest `2.60.1` — `compose/40-postgresql.yml`, `postgresql/Dockerfile`, `.env.example`
- data `/docker-data/infrastructure-sjv/postgresql` → `/var/lib/postgresql`, PGDATA `/var/lib/postgresql/19/docker`
- repository `/docker-zaloha/backups/infrastructure-sjv/pgbackrest` → `/backup/pgbackrest`
- síť jen `sjv-internal`, bez publikovaného portu
- healthcheck `pg_isready` na `PG_DB` a `PG_BOOTSTRAP_USER`
- role vznikají jen při prvním startu prázdného PGDATA ze `postgresql/docker-entrypoint-initdb.d/`
- stanza `sjv` v `postgresql/pgbackrest.conf`; image `stanza-create` sám nespouští
- start **nezávisí** na `preparations/current`

Zákazy při provádění: nemazat a znovu neinicializovat existující datový adresář; nespouštět `deploy.sh` jako náhradu startu PG; nespouštět collector; nespouštět N2; hesla nevypisovat.

### Předstartovní kontrola

Provádět na testovacím `sjv-monitoring`. Při jakékoli odchylce zastavit.

```bash
hostname
findmnt /docker-data
findmnt /docker-zaloha
sudo ./scripts/check-env.sh
sudo stat -c '%a %U %G %n' \
  /docker-data/infrastructure-sjv/postgresql \
  /docker-zaloha/backups/infrastructure-sjv/pgbackrest \
  /docker-zaloha/backups/infrastructure-sjv/pgbackrest/archive
sudo ls -la /docker-data/infrastructure-sjv/postgresql
sudo ls -la /docker-zaloha/backups/infrastructure-sjv/pgbackrest
sudo test ! -e /docker-zaloha/backups/infrastructure-sjv/preparations/current && echo 'N2: current missing (expected until N2)'
docker network inspect sjv-internal >/dev/null
docker inspect sjv-postgresql --format '{{.State.Status}} {{.State.Health.Status}}' || true
test -f /docker-data/stacks/infrastructure-sjv/runtime/traefik-proxy-address
test -f /docker-data/stacks/infrastructure-sjv/compose/40-postgresql.yml
```

Očekávání: `/docker-data` i `/docker-zaloha` jsou mountpointy; `check-env.sh` skončí bez chyby; datový adresář a pgBackRest mají mód `2770`; `sjv-internal` existuje. Chybějící `preparations/current` je stav N2, ne důvod mazat data.

Rozhodnutí o PGDATA:
- prázdný nebo chybějící `.../postgresql/19/docker` → první start smí inicializovat cluster a spustit init role
- existuje `PG_VERSION` → start existujícího clusteru; init skripty se znovu nespustí
- adresář obsahuje cizí soubory bez `PG_VERSION` → **zastavit**, nic nemazat

Pokud se stacková kopie `postgresql/` liší od Gitu, nejdřív `sudo ./scripts/init.sh`. `init.sh` data nemaže a kontejnery nespouští.

### Start PostgreSQL

Vyžaduje výslovné schválení provedení po kontrole tohoto postupu.

```bash
cd /docker-data/stacks/infrastructure-sjv
export TRAEFIK_PROXY_ADDRESS="$(cat runtime/traefik-proxy-address)"
docker compose up -d --build sjv-postgresql
```

`--build` sestaví image, pokud ještě není. Nespouštět `docker compose up -d` bez jména služby. Nespouštět `docker compose down`. Datový adresář nemazat.

Po startu, dokud neproběhne `stanza-create`, může `archive_command` selhávat. WAL zůstává v `pg_wal`. `stanza-create` proto následuje hned po healthy stavu.

### Ověření healthchecku a rolí

```bash
docker inspect sjv-postgresql --format '{{.State.Health.Status}} {{.Config.Image}}'
docker exec -u postgres -e LC_ALL=C sjv-postgresql pg_isready -d sjv -U sjv_bootstrap
docker exec -u postgres -e LC_ALL=C sjv-postgresql psql -d sjv -v ON_ERROR_STOP=1 -c "SELECT version();"
docker exec -u postgres -e LC_ALL=C sjv-postgresql psql -d sjv -v ON_ERROR_STOP=1 -c "SHOW data_checksums; SHOW archive_mode; SHOW archive_command;"
docker exec -u postgres -e LC_ALL=C sjv-postgresql psql -d sjv -v ON_ERROR_STOP=1 -c "SELECT rolname, rolsuper, rolcanlogin, rolinherit, rolcreatedb, rolcreaterole, rolbypassrls FROM pg_roles WHERE rolname IN ('sjv_bootstrap','sjv_owner','sjv_api','sjv_collector','sjv_worker','sjv_maintenance','sjv_readonly','pgbackrest') ORDER BY rolname;"
docker exec -u postgres -e LC_ALL=C sjv-postgresql psql -d sjv -v ON_ERROR_STOP=1 -c "SELECT pg_get_userbyid(datdba) AS owner FROM pg_database WHERE datname = 'sjv';"
docker exec -i -u postgres -e LC_ALL=C sjv-postgresql psql -d sjv -v ON_ERROR_STOP=1 < "$CHECKOUT/postgresql/checks/pgbackrest-membership.sql"
docker exec -i -u postgres -e LC_ALL=C sjv-postgresql psql -d sjv -v ON_ERROR_STOP=1 < "$CHECKOUT/postgresql/checks/pgbackrest-execute.sql"
docker port sjv-postgresql
```

`CHECKOUT` je skutečná cesta Git checkoutu na VPS; dokumentovaná konvence `/incus-dir/git/Infrastructure-sjv` zatím není potvrzená. Před přesměrováním SQL souborů cestu ověřit. Health musí být `healthy`, `pg_isready` přijímat, verze PostgreSQL 19.0, checksums zapnuté, `archive_mode=on`. `sjv_bootstrap` je superuser. Ostatní uvedené role jsou LOGIN, nejsou superuser. Vlastník databáze `sjv` je `sjv_owner`. Membership a EXECUTE kontroly musí projít. `docker port` nesmí ukázat publikovaný port. Hesla se v těchto příkazech nevypisují.

### stanza-create

Až po healthy PostgreSQL. Nespouštět `backup.sh`. Nepoužívat `--force`.

```bash
docker exec -u postgres -e LC_ALL=C sjv-postgresql pgbackrest --stanza=sjv info
docker exec -u postgres -e LC_ALL=C sjv-postgresql pgbackrest --stanza=sjv stanza-create
docker exec -u postgres -e LC_ALL=C sjv-postgresql pgbackrest --stanza=sjv check
docker exec -u postgres -e LC_ALL=C sjv-postgresql pgbackrest --stanza=sjv info
```

Pokud `info` už hlásí existující stanza, `stanza-create` znovu nespouštět; jen `check` a `info`. Stejné příkazy v kontejneru používá `scripts/backup.sh` přes `docker_postgres_exec`.

### Ověření výsledku K1

```bash
docker inspect sjv-postgresql --format '{{.State.Health.Status}}'
docker exec -u postgres -e LC_ALL=C sjv-postgresql pgbackrest --stanza=sjv check
sudo ls -la /docker-zaloha/backups/infrastructure-sjv/pgbackrest
docker logs --tail 80 sjv-postgresql
```

Hotovo pro tuto etapu startu: kontejner healthy, role ověřené, stanza `sjv` existuje, `check` prošel. To **není** plná záloha, **není** N2, **není** Restic s >0 soubory a **není** ověřená obnova. Po archivaci WAL může `sjv-backup` spustit úlohu `wal`; v okamžiku K1 denní Restic dál přeskočil bez platné přípravy. WAL snapshot sám o sobě není úspěšná denní záloha. Pozdější lokální příprava a denní Restic jsou v evidenci záloh výše.

### Doložený výsledek K1 20. 12. 2026

Podle doložení z 20. 12. 2026:

- migrace testovací PostgreSQL na Alembic revision `0031_ingest_rejections_mqtt_delivery` úspěšně dokončená,
- databáze `sjv`: 91 uživatelských tabulek,
- PostgreSQL: running, healthy,
- pgBackRest stanza `sjv`: vytvořená a kontrola úspěšná,
- WAL archivace: úspěšná,
- plná záloha a ověřená obnova: v okamžiku zápisu K1 ještě nedoložené,
- N2: v okamžiku zápisu K1 OPEN.

Úspěšné vytvoření stanza a archivace WAL **neznamená**, že existuje plná záloha nebo že je ověřená obnova. Pozdější doložení lokální přípravy, full backupu a denního Resticu je v [Provozní evidence záloh 20. 12. 2026](#provozní-evidence-záloh-20-12-2026). Historický stav v okamžiku K1: N2 OPEN. Pozdější N2 restore, `restic check` a `pgbackrest verify` jsou doložené 20. 12. 2026 a nejsou obnovou celého Restic snapshotu. Tento zápis testy, Docker ani VPS nespouštěl. Historický připravený postup výše zůstává záznamem auditu.

### Migrace Alembic na head `0031` (připravený postup auditu; doložené provedení výše)

Tento oddíl je historický záznam K1. Aktuální zdrojový kód má Alembic head `0043_decode_d5_allowlist`. Izolovaný běh 30. 12. 2026 zůstal na `0039_install_initial_lock_all` · **IMPLEMENTOVÁNO · IZOLOVANĚ OVĚŘENO** a nedokládá head 0043. Alembic head produkční databáze je **NEOVĚŘENO**. Historický poslední doložený stav živé testovací DB je `0034_provision_role` · ověřeno 28. 12. 2026. Izolované ověření není nasazení na živou databázi. Historicky doložená migrace 26. 12. 2026 na `0033_meter_registry_api` je v oddílu níže.

Migrace **nebyla** součástí původního schválení startu K1. Vyžadovala další výslovné schválení. Izolované testy ji ověřily na dočasné databázi. `upgrade.sh` chybí. Downgrade je forward-only; návrat je obnova ze zálohy. Doložení 20. 12. 2026: migrace testovací PostgreSQL na `0031_ingest_rejections_mqtt_delivery` je úspěšně dokončená. Plná záloha před touto migrací **není** doložená. Pozdější lokální příprava a full backup jsou v evidenci záloh výše. Historický stav v okamžiku toho zápisu: N2 OPEN. Pozdější N2 a kontroly repository nejsou obnova celého Restic snapshotu. Následující body zůstávají záznamem připraveného postupu auditu.

Předpoklady po schválení: K1 start a stanza ověřené; role existují; host nemá publikovaný port 5432, proto Alembic musí běžet v jednorázovém kontejneru na `sjv-internal`. `isolated-schema-test.sh` se na VPS nespouští: zakládá vlastní dočasnou databázi a odmítá `/docker-data`.

Ověřený izolovaný harness se připojuje jako `sjv_bootstrap`. `0001_pre.sql` vytváří `btree_gist` a pak `SET ROLE sjv_owner`. `sjv_owner` není superuser, proto provozní migrace nemá jít jako `sjv_owner`. Heslo se do argv nedává; URL patří do souboru `600`, stejně jako izolovaný test.

Připravený postup auditu (historický záznam; doložené provedení je výše):

1. Ověřit healthy `sjv-postgresql` a že `alembic_version` ještě neexistuje, nebo že aktuální verze je známá.
2. Sestavit dočasný image z `app/backend/Dockerfile.test` v checkoutu. Není to produkční služba.
3. Sestavit `SJV_DATABASE_URL` jako `postgresql+psycopg://sjv_bootstrap:<heslo>@sjv-postgresql:5432/sjv` do souboru mimo Git, práva `600`. Heslo číst z runtime `.env` bez výpisu.
4. Jednorázově na síti `sjv-internal`: `alembic -c alembic.ini upgrade head`.
5. Ověřit `SELECT version_num FROM alembic_version` = `0031_ingest_rejections_mqtt_delivery`.
6. `alembic check` je volitelná kontrola metadat; na provozní DB ho spustit jen spolu s migrací po schválení.
7. Soubor s URL smazat. Collector nenasazovat.

### Migrace Alembic na head `0033` (doložené provedení 26. 12. 2026)

Tento oddíl zaznamenává jednorázovou migraci živé testovací databáze `sjv` na testovacím VPS `sjv-monitoring`. Tento dokumentační zápis migraci nespouštěl. Heslo ani URL obsahující heslo se sem nezapisují.

Doložený postup:

1. Runtime `.env` byl nalezen v `/docker-data/stacks/infrastructure-sjv/.env`. Potřebné údaje byly načteny bez vypisování hesla.
2. Byl sestaven dočasný image z `app/backend/Dockerfile.test`. Není to produkční služba a trvalý backendový kontejner nevznikl.
3. Kontejner byl připojen do sítě `sjv-internal`.
4. Byla ověřena databáze `sjv`, login role `sjv_bootstrap` a předchozí Alembic revize `0032_building_entrances`. Bylo ověřeno `pg_has_role(..., 'sjv_owner', 'MEMBER')` = true. Migrace sama provádí `SET ROLE sjv_owner`.
5. Bylo spuštěno `alembic upgrade 0033_meter_registry_api`.
6. Následně byla ověřena výsledná revize `0033_meter_registry_api` a databázové objekty: funkce `public.sjv_registry_lock_meters(bigint[])`, `EXECUTE` pro `sjv_api`, index `public.uq_audit_logs_meter_register_request_id`, `INSERT` `sjv_api` na `meters.aes_key_enc`, absence `SELECT` `sjv_api` na `meters.aes_key_enc` a existence rolí včetně `sjv_collector`, `sjv_api`, `sjv_owner` a `sjv_bootstrap`.
7. Dočasný image a soubory byly odstraněny. Běžící collector ani ostatní služby se kvůli migraci neměnily.

Bezpečnostní poznámka: při tomto běhu byl dočasný soubor s databázovým URL před připojením do kontejneru změněn na mód `644`. Tento postup není standard. Standard zůstává omezená oprávnění tajného souboru, stejně jako u souboru URL v historickém postupu výše. Do budoucna musí tajný soubor zachovat omezená oprávnění po celou dobu své existence.

Migrace 0033 není dokončením provozního CLI, administrátorského UI, importu měřidel, provozní registrace, kompletního integračního ověření operací registru ani doloženého ověření, že `sjv_collector` nemá registrační oprávnění. Ověření oprávnění collectoru zůstává čekající kontrola.

### Ověření živé testovací DB 28. 12. 2026

Tento oddíl zaznamenává dřívější read-only kontrolu živé testovací databáze `sjv` na testovacím VPS `sjv-monitoring` téhož dne. Tento dokumentační zápis kontrolu nespouštěl. Heslo ani hash se sem nezapisují.

Doložené výsledky dřívější kontroly:

1. Dotaz na `alembic_version` ověřil revizi `0034_provision_role`. Migrace je na testovací DB provozně aplikovaná.
2. Role `sjv_provision` existuje. Atributy: `rolsuper=false`, `rolcreatedb=false`, `rolcreaterole=false`, `rolinherit=false`, `rolcanlogin=true`, `rolbypassrls=false`. `rolpassword IS NOT NULL`. Role nemá žádné členství v jiných rolích.
3. Přímá oprávnění: `devices` INSERT a SELECT; `ingest_sources` INSERT a SELECT; `ingest_endpoints` SELECT.
4. Heslo je nastaveno. Přihlášení jako `sjv_provision` bylo samostatně úspěšně ověřeno.
5. V okamžiku této dřívější kontroly endpoint `esp-mqtt` v `ingest_endpoints` chyběl. Migrace 0034 ho nezakládá. `sjv_provision` má na `ingest_endpoints` pouze SELECT, proto je vytvoření endpointu samostatná administrativní operace.
6. MQTT účet `esp32-test` byl podle `mqtt-users.sh list` enabled. V okamžiku této dřívější kontroly databázová registrace ještě chyběla: chyběl `devices.code='esp32-test'` i odpovídající `ingest_sources`.

Později téhož dne 28. 12. 2026 na testovacím VPS `sjv-monitoring` byl společný endpoint `esp-mqtt` založen a `esp32-test` byl zaregistrován v `devices` a `ingest_sources`. Ověřený výsledek: `device_id = 1`, `ingest_source_id = 1`, `endpoint_id = 1`, `active_devices = 1`, `device_sources = 1`, `active_esp_mqtt = 1`. Resolver a topic guard byly přímo ověřeny v kontejneru `sjv-collector`. Ještě později téhož dne collector v logu zpracoval izolované zprávy z `esp32-test` s `REJECTED_RAW_WMBUS_MISSING_MSG_KEY` a následným MQTT PUBACK. Tato evidence zůstává historickým stavem testovacího VPS. Dne 31. 12. 2026 na produkčním VPS collector zpracoval zprávy z `esp32-test`, dokončil TX1 a TX2 a publikoval Application ACK. SQL kontrola doložila 2 699 uložených telegramů z 90 různých měřidel. Testovací databázové počty se do produkční evidence nepřenášejí. Podrobnosti jsou v oddílu [Ruční registrace přijímače](#ruční-registrace-přijímače). Schválený opakovatelný zápisový runbook vytvoření endpointu zůstává otevřený, protože přesný SQL příkaz založení není doložený.

## Spouštění a diagnostika služeb

| Akce | Příkaz / poznámka |
| --- | --- |
| Nasazení edge + plánovač | `sudo ./scripts/deploy.sh` → `traefik`, `crowdsec`, `sjv-backup` |
| Jen vykreslení | `sudo ./scripts/deploy.sh --render-only` |
| Init vzdáleného Restic | `sudo ./scripts/init-backup.sh` (jednorázový `run … init-repository`) |
| Stav kontejnerů | `docker compose -f /docker-data/stacks/infrastructure-sjv/compose.yml ps` (z working dir stacku dle zvyklosti hostitele) |
| Logy plánovače | `docker logs sjv-backup` |
| Stav zálohy | lokální příprava: `sudo ./scripts/backup.sh status`, `state/backup.json`, `backup-last-success.json`, `backup-last-preparation.json`; denní Restic: `docker exec sjv-backup /usr/local/bin/sjv-backup run daily`, `state/sjv-backup-*.json` a `sjv-backup-daily.date`. `backup.sh status` s `restic: not_run` není selhání vzdálené zálohy. `backup-last-restic.json` scheduler neaktualizuje. `sjv-backup-last-restorable.json` je evidence úspěšného snapshotu, nikoli test obnovy |
| PostgreSQL / Mosquitto / collector / wmbusmeters | v Compose; **nespouští** je aktuální `deploy.sh`. Mosquitto: ruční start výše. PostgreSQL: postup [K1](#řízený-start-testovacího-postgresql-k1). Collector: řízený postup [Sestavení a nasazení collectoru](#sestavení-a-nasazení-collectoru); `deploy.sh` ho nespouští; tento zápis `deploy-collector.sh` nespouštěl. Historicky 28. 12. 2026 collector na testovacím VPS běžel. Dne 31. 12. 2026 collector na produkčním VPS zpracoval produkční telegramy a SQL kontrola doložila 2 699 uložených telegramů z 90 různých měřidel. Aktuální stav běžícího collectoru zůstává samostatně ověřitelný stav. wmbusmeters: include `compose/70-wmbusmeters.yml` s profilem `wmbusmeters`; instalační skripty image jsou ve zdrojích; vlastní image byl sestaven 31. 12. 2026 na aktuálním produkčním VPS po opravě Zlib a SIGPIPE 141; samostatný test zatím neprošel kvůli `set_date` / `BAD_RULE_SET_DAY(...)` místo `01.07.`; hexadecimální mapa `SET_DAY` je NEOVĚŘENO; `deploy.sh` ho nestaví ani nespouští; decode worker není implementovaný ani nasazený; samotná image není funkční integrační pipeline. Doložení 20. 12. 2026: testovací PostgreSQL running a healthy, živá migrace tehdy `0031`, stanza `sjv`, WAL archivace. Historicky 26. 12. 2026 byla živá databáze `sjv` na `0033_meter_registry_api`. Doložení 28. 12. 2026: poslední doložený stav živé testovací DB je `0034_provision_role`. Zdrojový kód má Alembic head `0043_decode_d5_allowlist`. Izolovaný běh 30. 12. 2026 zůstal na `0039_install_initial_lock_all` · **IMPLEMENTOVÁNO · IZOLOVANĚ OVĚŘENO**. Izolované ověření není nasazení na živou databázi a nedokládá head 0043. Alembic head produkční databáze zůstává **NEOVĚŘENO**. Historický poslední doložený stav živé testovací DB zůstává `0034_provision_role` k 28. 12. 2026. Lokální příprava a Restic snapshot 27. 12. 2026 jsou doložené. N2, `restic check` a `pgbackrest verify` z 20. 12. 2026 zůstávají historickou evidencí. Obnova celého Restic snapshotu zůstává otevřená |

Aktualizace image: po změně v Gitu znovu `init.sh` (sync contextů), `check-env.sh`, `deploy.sh`. Backup image Compose sestaví při potřebě; `init-backup.sh` používá `--build`. Po změně `wmbusmeters/` znovu `init.sh`, `build-wmbusmeters.sh` a `test-wmbusmeters.sh`. Před testem musí být v Debian prostředí skriptů SJV hostitelský `jq`: `sudo apt-get update` a `sudo apt-get install -y jq`. Instalace nepatří automaticky na fyzický NixOS hostitel. `jq` není závislost runtime image wmbusmeters. Skript `jq` sám neinstaluje. `deploy.sh` vlastní wmbusmeters image nestaví.

## Mimo aktuální provozní rozsah (B2)

- Produkční `restore.sh`, FastAPI/React, decode worker a ESP firmware v kódu nejsou. wmbusmeters není runtime služba. Základní verze 3.1.1 je laboratorně ověřená. Zdrojový build context a instalační skripty vlastního image jsou v repozitáři. Image byl sestaven 31. 12. 2026 na aktuálním produkčním VPS; samostatný test zatím neprošel; dekódovací provoz není nasazený. Samotná image není funkční integrační pipeline. Viz [wmbusmeters-sontex.md](wmbusmeters-sontex.md). Collector je ve zdrojovém kódu `app/backend/sjv_collector`; izolované MQTT testy 19. 12. 2026 a E3 ACK publish 20. 12. 2026 prošly. Historicky 28. 12. 2026 byl na testovacím VPS nasazený s `COLLECTOR_QUEUE_SIZE=64` a ověřený jako `running`, `healthy`, `Restarts=0`. Dne 31. 12. 2026 collector na produkčním VPS zpracoval zprávy z `esp32-test`, dokončil TX1 a TX2 a publikoval Application ACK. SQL kontrola doložila 2 699 uložených telegramů z 90 různých měřidel. Aktuální stav běžícího collectoru zůstává samostatně ověřitelný stav. Kompletní dekódování telegramů zůstává neimplementované. `scripts/restore-snapshot-test.sh` v checkoutu je; doložený PASS tohoto běhu v aktuální evidenci není.
- Mosquitto, PostgreSQL a collector jsou v Compose, ale nejsou součástí `deploy.sh` start seznamu. Doložení 20. 12. 2026: testovací PostgreSQL běží mimo `deploy.sh`. Řízený start collectoru je v checkoutu přes `deploy-collector.sh`. Historicky 28. 12. 2026 collector na testovacím VPS běžel a v logu byly izolované zprávy z `esp32-test`. Dne 31. 12. 2026 byl produkční příjem a uložení telegramů **PROVOZNĚ OVĚŘENO**. Aktuální stav běžícího collectoru zůstává samostatně ověřitelný stav.
- Instalace systemd jednotek do NixOS (návrh rotace logů v `ops/systemd/` není nasazení).
- Změny NixOS, Incus, HAProxy, MikroTik, DNS nebo WireGuard (viz [external-changes.md](external-changes.md)).
- Obnova po kompromitaci Restic: nový repozitář a nové šifrovací heslo; pojmenované klíče nejsou.
