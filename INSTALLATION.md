# Instalační a provozní příručka

Příručka říká, co se dnes na VPS skutečně spouští, v jakém pořadí a jak poznat, že krok doběhl. Podrobnosti adresářů, politiky `.env`, CrowdSec a ověřené obnovy pgBackRest jsou v [docs/operations.md](docs/operations.md). Tahle stránka je neopakuje.

Aktuální stav projektu: [docs/project-state.md](docs/project-state.md). Datový kontrakt (R39): [docs/data-contract.md](docs/data-contract.md).

Aktuální práce probíhá na produkčním VPS. Hostname `sjv-monitoring` sám o sobě prostředí neurčuje; testovací a produkční server mohou mít stejný hostname. Historické rozhodnutí [R42](docs/decisions.md) popisovalo tehdejší testovací prostředí a zůstává datované. Testovací data se do produkce nepřenášejí. Dne 31. 12. 2026 collector na produkčním VPS zpracoval zprávy z `esp32-test`, dokončil TX1 a TX2 a publikoval Application ACK. SQL kontrola doložila 2 699 uložených telegramů z 90 různých měřidel. Alembic head produkční databáze je **NEOVĚŘENO**. Úspěšný test na VPS sám o sobě neověřuje Alembic head produkční databáze. Veřejný MQTT hostname je samostatný údaj runtime `.env`; tato příručka ho nepřejmenovává a DNS nemění.

Stav: aktuální práce na produkčním VPS. Historické označení B2 zůstává u zálohovacích skriptů. `deploy.sh` spouští Traefik, CrowdSec a `sjv-backup`. `sjv-postgresql`, `sjv-mosquitto` a collector jsou v Compose (`compose/40-postgresql.yml`, `compose/50-mosquitto.yml`, `compose/60-collector.yml` v `include:`); `deploy.sh` je nespouští. Include collectoru neznamená spuštění. Zdrojový kód `app/backend` v repozitáři je. Backend a web v Compose provozu nejsou. Zdrojový kód má Alembic head `0043_decode_d5_allowlist`. Migrace 0042 a 0043 jsou ve zdrojovém kódu · **IMPLEMENTOVÁNO · NEOVĚŘENO**. Dne 30. 12. 2026 úspěšně proběhl izolovaný integrační testovací běh až do 0039 · **IMPLEMENTOVÁNO · IZOLOVANĚ OVĚŘENO**. Izolované ověření není nasazení na živou databázi a nedokládá head 0043. Alembic head produkční databáze je **NEOVĚŘENO**. SQL kontrola 31. 12. 2026 doložila 2 699 uložených telegramů z 90 různých měřidel a head tím nedoložila. Historický poslední doložený stav živé testovací databáze `sjv` je `0034_provision_role` · ověřeno 28. 12. 2026; tento údaj se na produkční databázi nepřenáší. Historické izolované ověření `0032_building_entrances` zůstává datované 22. 12. 2026. `upgrade.sh`, `restore.sh`, `maintenance.sh` a jeho timer v repozitáři nejsou. Decode worker chybí. `scripts/restore-test.sh` je N2 test. `scripts/backup.sh` vytváří dump v lokální přípravě.

## A. Přehled

Vývojová kontrola je `./scripts/test.sh`. Nepotřebuje root. Recovery, ACK sweep a meter-key testy potřebují lokální Docker daemon a sestaví dočasný image z `app/backend/Dockerfile.test`; hostitelské `uv` ani balíčky `psycopg` / `cryptography` se neinstalují. Ingest kontrakt běží hostitelským `python3`. Jednorázová izolovaná kontrola schématu a recovery je `app/backend/tests/isolated-schema-test.sh`: sestaví dočasný Python test image z `app/backend/Dockerfile.test`, spustí dočasné PostgreSQL 19.0 ve vlastní Docker síti, uvnitř image provede Alembic i Python testy a po běhu odstraní jen objekty označené vlastním run ID. Odmítne `/docker-data` i zděděné `SJV_DATABASE_URL`. Provozní `init.sh` / `deploy.sh` na produkčním Debianu `uv`, Alembic, SQLAlchemy ani Python testovací závislosti nepotřebují. Samostatná pozdější příprava D5 venv `uv` 0.14.0 z `.uv-version` vyžaduje. Ani jeden z těchto běhů není instalace na VPS.

Provozní instalace je ruční postup v Debian Incus kontejneru, ve kterém se spouštějí skripty SJV. Aktuální práce probíhá na produkčním VPS. Hostname `sjv-monitoring` sám o sobě prostředí neurčuje. `init.sh`, `update-env.sh`, `check-env.sh`, `deploy.sh`, `init-backup.sh`, `post-deploy.sh`, `reload.sh`, `create-dashboard-user.sh` a `rotate-traefik-logs.sh` chtějí root a mountpointy `/docker-data` a `/docker-zaloha`. `shellcheck.sh` root nechce. Repozitář DNS, HAProxy, Incus ani firewall nemění.

Pořadí první instalace, jak ho skripty samy vypisují:

1. `sudo ./scripts/init.sh`
2. `sudo ./scripts/build-wmbusmeters.sh`
3. V Debian prostředí, ve kterém se spouštějí skripty SJV, nainstalovat hostitelský `jq`:
   ```bash
   sudo apt-get update
   sudo apt-get install -y jq
   ```
4. `sudo ./scripts/test-wmbusmeters.sh`
5. `sudo ./scripts/update-env.sh`
6. úprava runtime `.env` mimo Git
7. `sudo ./scripts/check-env.sh`
8. `sudo ./scripts/create-dashboard-user.sh`
9. `sudo ./scripts/deploy.sh`
10. `sudo ./scripts/init-backup.sh`
11. `sudo ./scripts/post-deploy.sh`
12. Mosquitto / Dynsec (samostatně, mimo `deploy.sh`): `init-mosquitto-dynsec.sh` → `check-mosquitto-dynsec.sh` (doporučeno `--expect-from-env`) → ruční start `sjv-mosquitto` s exportem `TRAEFIK_PROXY_ADDRESS` (viz část D a [docs/operations.md](docs/operations.md))

Aktualizace konfigurace a znovuspuštění Traefiku / CrowdSec / `sjv-backup` je jiný postup a je v části G. Databázové migrace do tohoto pořadí nepatří, protože je žádný instalační skript nespouští. PostgreSQL se stejně jako Mosquitto spouští až samostatným krokem (mimo `deploy.sh`).

Související dokumenty:

| Dokument | K čemu |
| --- | --- |
| [docs/operations.md](docs/operations.md) | adresáře, politika `.env`, první instalace, logy, záloha a obnova |
| [docs/architecture.md](docs/architecture.md) | sítě, porty, co je na VPS a co tento repozitář nemění |
| [docs/database-design.md](docs/database-design.md) | schéma, role, retence |
| [docs/backup-strategy.md](docs/backup-strategy.md) | návrh záloh |
| [docs/checks.md](docs/checks.md) | co které testy pokrývají a co je přeskočené |
| [docs/security.md](docs/security.md) | bezpečnostní model |
| [docs/external-changes.md](docs/external-changes.md) | změny mimo repozitář, dosud neschválené |
| [docs/implementation-plan.md](docs/implementation-plan.md) | co ještě není hotové |

## B. Předpoklady

### Pravidlo instalace programů

Do runtime kontejneru služby patří jen programy potřebné pro běh dané služby nebo její provozní funkce. Vývojářské, testovací a build-only nástroje do runtime image nepatří. Samotné použití programu v testu nebo instalačním skriptu není důvod k instalaci do runtime kontejneru. Aktuální práce probíhá na produkčním VPS. Hostname `sjv-monitoring` sám o sobě prostředí neurčuje. Pojem „runtime image“ označuje image běžící služby, nikoli označení prostředí.

Klasifikace:

| Klasifikace | Význam | Kam patří |
| --- | --- | --- |
| Runtime | nutný za běhu služby | příslušný runtime image služby |
| Build-time | jen při sestavení image | build vrstva; do runtime jen když je potřeba i za běhu |
| Test | jen pro testy | testovací prostředí / `Dockerfile.test` |
| Development | vývojové nástroje | vývojový hostitel |
| Host tooling | správa a nasazení na hostiteli | hostitel; ne do aplikačního kontejneru |

`uv sync --frozen` na vývojovém hostiteli nebo v buildu `Dockerfile.test` není instalace do runtime kontejneru. Runtime backendový image v repozitáři zatím není.

### Verze `uv`

Požadovaná verze hostitelského D5: `.uv-version` obsahuje 0.14.0. Tuto hodnotu čte `scripts/install-decode-d5-runtime.sh`. Notebook používá systémový `uv` z NixOS. Cursor nesmí přednostně používat vlastní nekompatibilní binárku. NixOS konfigurace musí být připnutá na revizi Nixpkgs, která obsahuje `uv` 0.14.0. Konkrétní revize Nixpkgs v tomto checkoutu doložená není.

Ověřená instalace: tento zápis instalaci hostitelského `uv` na VPS neověřoval. VPS v Debian Incus kontejneru `sjv-monitoring` musí mít `uv` 0.14.0 před instalací D5 runtime.

Sestavení Docker image je samostatný mechanismus. `app/backend/Dockerfile.test`, `app/backend/Dockerfile.import` a `app/collector/Dockerfile` při buildu kopírují `uv` z pinu v Dockerfile, dnes `ghcr.io/astral-sh/uv:0.9.7` s digestem, a spouštějí `uv sync --frozen`. Runtime stage `uv` neobsahuje. Tento zápis Docker pin neměnil a netvrdí, že Docker buildy používají 0.14.0, dokud nebude ověřena konkrétní image a digest.

Skutečné nasazení: D5 instalátor jinou hostitelskou verzi `uv` odmítne. Instalátor `uv` automaticky nestahuje ani neaktualizuje. `uv.lock` musí být synchronizovaný s `pyproject.toml`. Hostitelská instalace D5 závislostí používá `--frozen`. `uv` není potřeba instalovat do aplikačních Docker kontejnerů. Runtime D5 používá připravený venv a `uv` při běžném běhu nevyžaduje. **OVĚŘENO:** `uv.lock` pomocí `uv` 0.14.0 a `uv lock --check`. **NAINSTALOVÁNO:** venv `/opt/sjv-decode-d5/venv` na VPS. URL přípravná jednotka a D5 systemd jednotka zatím nainstalované nejsou. Instalace a aktualizace jednotek, až k ní dojde: `sudo ./scripts/install-decode-d5-systemd.sh`. Skript jednotky nepovolí, nespustí a nerestartuje. **NEPROVEDENO:** skutečné dekódování telegramů `3082` a `7447`. Runtime kopie `.env.example` se na VPS lišila od Git šablony a `update-env.sh` proto odmítl pokračovat. Šablonu srovná `init.sh`; samotný `update-env.sh` tento rozdíl nevyřeší.

### Důležité programy

| Program | Účel | Kde musí být | Instalace / připnutí |
| --- | --- | --- | --- |
| Docker + Compose plugin | deploy, post-deploy, init-backup, dynsec hash, IT, build a test wmbusmeters | hostitel `sjv-monitoring` / vývojový stroj | balíčky hostitele; skripty je neinstalují |
| `htpasswd` | heslo Traefik dashboardu | hostitel | Debian: `apt-get install apache2-utils` |
| `python3` | dynsec skripty; offline a IT helpery | hostitel (test / dynsec), ne runtime image služby | Debian: `apt-get install python3` |
| `shellcheck` | lint Bash | vývojový hostitel | Debian: `apt-get install shellcheck` |
| hostitelský `uv` + `.uv-version` | příprava D5 venv | vývojový hostitel při práci s lockfile; Debian VPS jen před přípravou D5 venv | závazná hostitelská verze je `.uv-version`; D5 instalátor jinou verzi odmítne a `uv` neinstaluje ani neaktualizuje |
| `uv` v Docker buildu | `uv sync --frozen` při sestavení image | build vrstva `Dockerfile.test`, `Dockerfile.import` a `app/collector/Dockerfile` | pin v Dockerfile, dnes `uv` 0.9.7 s digestem; do runtime kontejneru `uv` nepatří; tento zápis netvrdí, že Docker buildy používají 0.14.0 |
| `alembic` | migrace schématu | **dnes:** IT v `Dockerfile.test` a ruční `alembic` s `SJV_DATABASE_URL`; **budoucí** runtime backend image; **dnes žádný runtime backend image** | lockfile |
| `cryptography` | AES-GCM (`sjv_keys`, `app-kek`) | **dnes:** dočasný `Dockerfile.test` image / IT; **budoucí** runtime backend image; **dnes žádný runtime backend image** | lockfile |
| `psycopg` | PostgreSQL klient (`sjv_ingest`, recovery, IT) | **dnes:** dočasný `Dockerfile.test` image / IT; **budoucí** runtime backend image; **dnes žádný runtime backend image** | lockfile |
| `sqlalchemy` | metadata (`sjv_db`) a Alembic env | **dnes:** migrace / IT / metadata v testech; **budoucí** runtime backend image; **dnes žádný runtime backend image** | lockfile |
| restic 0.19.1 | vzdálená záloha | runtime image `sjv-backup` | `backup/Dockerfile` (SHA256 pin) |
| bash, jq, tzdata, util-linux, ca-certificates | plánovač a `flock` v `sjv-backup` | runtime image `sjv-backup` | `apk` v `backup/Dockerfile` |
| `jq` | povinná kontrola JSON veřejného telegramu v `test-wmbusmeters.sh` | Debian prostředí, ve kterém se spouštějí skripty SJV; ne runtime image wmbusmeters a ne automaticky fyzický NixOS hostitel | `sudo apt-get update` a `sudo apt-get install -y jq`; skript balíček neinstaluje a bez `jq` skončí chybou |
| `bzip2` | `bunzip2` archivu `restic_*.bz2` při sestavení | **build-time**; v image zůstává (`apk add --no-cache`), plánovač ho za běhu nevolá | `backup/Dockerfile`; odstranění by byla samostatná změna Dockerfile (např. `apk del` po instalaci restic) |
| pgBackRest 2.60.1 | lokální WAL / záloha PostgreSQL | runtime image `sjv-postgresql` | sestavení v `postgresql/Dockerfile`; build toolchain se maže |
| Traefik / CrowdSec | proxy, WAF | Compose aktuálního VPS; spouští `deploy.sh`. Hostname `sjv-monitoring` sám o sobě prostředí neurčuje | digest pin v `.env.example` / runtime `.env` |
| postgres / Mosquitto | DB / MQTT broker | Compose aktuálního VPS (`40-postgresql.yml`, `50-mosquitto.yml` v `include:`); **`deploy.sh` je nespouští** | `POSTGRES_IMAGE` / `MOSQUITTO_IMAGE` v `.env.example` |
| `mosquitto_passwd` | hash MQTT hesel při dynsec bootstrapu | jednorázový `docker run --rm --network none --read-only` připnutého `MOSQUITTO_IMAGE` (ne běžící broker) | helper `docker_mosquitto_passwd_u`; neinstalovat Mosquitto na hostitele |

### Provoz

Skripty `init.sh`, `update-env.sh`, `check-env.sh`, `deploy.sh`, `init-backup.sh` a `post-deploy.sh` volají `check_environment`. Ta vyžaduje root a příkazy `awk`, `base64`, `cmp`, `cp`, `date`, `find`, `findmnt`, `flock`, `head`, `install`, `mktemp`, `sort`, `stat` a `tr`. `deploy.sh` a `post-deploy.sh` navíc chtějí `docker` a fungující `docker compose`. `build-wmbusmeters.sh` a `test-wmbusmeters.sh` chtějí Docker CLI a dostupný Docker daemon. `test-wmbusmeters.sh` navíc chce hostitelský `jq` v Debian prostředí skriptů SJV. Instalace se provádí před testem: `sudo apt-get update` a `sudo apt-get install -y jq`. Skript `jq` neinstaluje. `init-backup.sh` je chce jen tehdy, když je vzdálený repozitář vyplněný a běží mimo testovací režim. `create-dashboard-user.sh` chce `htpasswd`. `init-mosquitto-dynsec.sh` chce hostitelský `python3` a `docker`; `mosquitto_passwd -U` běží jednorázově přes `docker run --rm --network none --read-only` připnutého `MOSQUITTO_IMAGE`, ne v běžícím `sjv-mosquitto` a ne instalací Mosquitta na hostitele. `rotate-traefik-logs.sh` chce root, `gzip`, `truncate`, `sync`, `date`, `find`, `cp` a `mktemp`. `shellcheck` mezi provozními příkazy není. Provozní instalace bez vývojových testů `shellcheck` nepotřebuje.

### Vývoj a testování

Rozlišují se tři režimy:

| Režim | Příkaz | Co potřebuje | Co nedělá |
| --- | --- | --- | --- |
| Vývojová sada `test.sh` | `./scripts/test.sh` | `python3`, `shellcheck`, lokální Docker daemon pro recovery/ACK sweep/meter-key | nespouští databázi ani produkční Compose; neinstaluje hostitelské `uv` ani Python testovací balíčky |
| Jednorázový izolovaný integrační test | `app/backend/tests/isolated-schema-test.sh` | Docker démon, host `python3` jen pro lock/secrets/cesty | neinstaluje Python závislosti do hostitelského Debianu; Alembic a testy běží v dočasném image |
| Provozní instalace na aktuálním produkčním VPS | `init.sh` / `deploy.sh` / … | root, `/docker-data`, `/docker-zaloha`, Docker Compose | nevyžaduje `uv`, Alembic, SQLAlchemy ani testovací Python balíčky. Samostatná pozdější příprava D5 venv `uv` 0.14.0 z `.uv-version` vyžaduje; tento řádek D5 runtime nenasazuje |

Kompletní `./scripts/test.sh` na Debianu 13 potřebuje balíčky `python3` a `shellcheck`. Na VPS se neinstalují kvůli `init.sh` ani `deploy.sh`.

```bash
apt-get install python3 shellcheck
```

Recovery, ACK sweep a meter-key testy berou `cryptography` a `psycopg` z dočasného image `Dockerfile.test`. Hostitelské `.venv` pro `test.sh` není potřeba.

Chybějící `python3` ukončí krok kontraktu ingestu chybou a text pojmenuje balíček `python3`. Chybějící `shellcheck` nechá `./scripts/shellcheck.sh` skončit kódem 3 a doporučí `apt-get install shellcheck`. Python k tomu není potřeba. `test.sh` tento krok přeskočí, ostatní testy a bezpečnostní kontroly doběhnou a dál doporučí `apt-get install python3 shellcheck`.

Cílová databáze v Compose je PostgreSQL 19.0 s pgBackRest 2.60.1. Image je `POSTGRES_IMAGE` v `.env.example`, tag `19.0` a index digest. Tag `19` ani `latest` validace nepřijme. Služba `sjv-postgresql` nepublikuje port a je jen v síti `sjv-internal`.

Veřejné HTTP a HTTPS jdou na Traefik, porty 80 a 443. Veřejné MQTT TLS také na Traefik, port 8883 (TCP router → Mosquitto `1883` uvnitř sítě). Dashboard je port 8443 a jen tehdy, když existuje soubor hesel mimo Git. V šabloně je publikace `10.10.10.20:8443:8443`. MQTT broker je v `compose/50-mosquitto.yml` (bez host portu, konfig `configs/mosquitto/mosquitto.conf`, image `MOSQUITTO_IMAGE`); `deploy.sh` ho nespouští. Backend a web v Compose zatím nejsou.

`/docker-data` musí být samostatný mountpoint. `/docker-zaloha` musí být mountpoint samostatného Incus storage volume. Když některý z nich chybí nebo není mountpoint, `init.sh`, `update-env.sh` a `check-env.sh` skončí chybou a adresář ani `.env` nezaloží. Zálohy se nesmí začít ukládat na kořenový souborový systém kontejneru. Git checkout má být mimo `/docker-data` i `/docker-zaloha`. Konvence `/incus-dir/git/Infrastructure-sjv` v dokumentaci pořád není potvrzená. Aplikační data, stav a secrets zůstávají pod `/docker-data/infrastructure-sjv`. Lokální zálohy patří pod `/docker-zaloha/backups/infrastructure-sjv`.

Adresáře, práva a svazky zakládá `init.sh`. Tabulka cest je v [docs/operations.md](docs/operations.md#adresáře). Data PostgreSQL jsou `/docker-data/infrastructure-sjv/postgresql`, v kontejneru `/var/lib/postgresql`, PGDATA podle image `/var/lib/postgresql/19/docker`. Repozitář pgBackRest je `/docker-zaloha/backups/infrastructure-sjv/pgbackrest`. Build context image je jiná cesta: `/docker-data/stacks/infrastructure-sjv/postgresql`. `init.sh` a `deploy.sh` ji plní z adresáře `postgresql/` v Gitu. `compose/40-postgresql.yml` má `context: ../postgresql`, takže z runtime souboru `compose/40-postgresql.yml` tato cesta vyjde. Datový adresář se při tom nepřepisuje. Stejně se kopíruje `backup/`. Jeho build context je `/docker-data/stacks/infrastructure-sjv/backup`. Používá ho `deploy.sh` při startu služby `sjv-backup` i jednorázový `init-backup.sh` (`init-repository`).

Hesla databázových rolí, MQTT a rest-server vznikají až v runtime `.env` nebo v souborech pod `/docker-data`. Do dokumentace nepatří.

## C. Příprava konfigurace

URL vzdáleného Git serveru v repozitáři není. Příručka počítá s hotovým checkoutem na stroji, kde se skripty spouštějí.

Šablona je `.env.example` v kořeni. `init.sh` ji zkopíruje do `/docker-data/stacks/infrastructure-sjv/`. Runtime soubor je `/docker-data/stacks/infrastructure-sjv/.env`. V checkoutu `.env` být nesmí. `check-env.sh` takový soubor odmítne.

`update-env.sh` šablonu nečte z Gitu napřímo. Nejdřív porovná kopii ve stacku s `.env.example`. Když se liší, skončí a chce znovu `init.sh`. Tento stav nastal na VPS: runtime kopie `.env.example` se lišila od Git šablony a `update-env.sh` odmítl pokračovat. Samotný `update-env.sh` šablonu nesrovná.

Skupiny v `.env.example`:

| Skupina | Proměnné | Poznámka |
| --- | --- | --- |
| Identita stacku | `TZ`, `COMPOSE_PROJECT_NAME`, `DATA_DIR`, `BACKUP_LOCAL_DIR` | cesty dat a záloh |
| Jména | `SJV_DOMAIN`, `MQTT_HOSTNAME` | v šabloně `example.com` a `mqtt.example.com`. **Aktuální veřejné MQTT jméno runtime:** `MQTT_HOSTNAME=sjv-mqtt.serveftp.org` (ne `mqtt.sjv.serveftp.org` — DynDNS nepodporuje vnořený hostname). Hostname `sjv-monitoring` sám o sobě prostředí neurčuje. Další `update-env.sh` existující jména nepřepíše |
| Sítě | `DOCKER_*_SUBNET`, `DOCKER_*_GATEWAY` | čtyři rozsahy `172.20.0.0/24` až `172.23.0.0/24`, brány `.1` |
| Proxy | `PROXY_PROTOCOL_MODE`, `PROXY_PROTOCOL_TRUSTED_IPS` | šablona má `haproxy` a `10.10.10.1/32`. Adresu je před spoléháním se na ni ověřit z provozu |
| Traefik | `TRAEFIK_TLS_MODE`, `TRAEFIK_ACME_EMAIL`, `TRAEFIK_ADMIN_PUBLISH`, `ADMIN_IP_ALLOWLIST` | e-mail je `set_acme_email`, dokud není režim `local` |
| Image | `TRAEFIK_IMAGE`, `CROWDSEC_IMAGE`, `CROWDSEC_BOUNCER_PLUGIN`, `CROWDSEC_BOUNCER_PLUGIN_HASH`, `POSTGRES_IMAGE`, `PGBACKREST_VERSION` | tag a digest, kategorie `framework`. `update-env.sh` ruční změnu vrátí |
| Role PostgreSQL | `PG_DB`, `PG_BOOTSTRAP_USER`, `PG_*_USER`, `PG_*_PASSWORD` | hesla v šabloně jsou `set_*`. Skript je vygeneruje a nevypíše |
| MQTT | `MQTT_*_USER`, `MQTT_*_PASSWORD`, `MOSQUITTO_IMAGE` | Compose služba `sjv-mosquitto` je v `include:`; `deploy.sh` broker nespouští. Hesla se generují pro dynsec bootstrap |
| Příjem | `INGEST_MAX_MESSAGE_AGE_DAYS`, `INGEST_KEY_RETENTION_DAYS` | v šabloně 30 a 60. Věk zprávy musí být kratší než retence klíčů |
| Vzdálená záloha | `RESTIC_REPOSITORY`, `RESTIC_REST_PASSWORD` | prázdné je varování, ne tvrdá chyba. Heslo v URL být nesmí. `RESTIC_REST_PASSWORD` je jen HTTP heslo. Šifrovací heslo je soubor, ne proměnná. `RESTIC_REST_USERNAME` a `RESTIC_PASSWORD` do `.env` nepatří |
| Pošta | `SMTP_*`, `MAIL_FROM` | prázdný `SMTP_HOST` nechá notifikace ve frontě |
| Logy Compose | `LOG_MAX_SIZE`, `LOG_MAX_FILES` | stdout kontejnerů, ne soubor `access.log` |

Politika `framework`, `user` a `generated` je v [docs/operations.md](docs/operations.md#politika-proměnných-env_policy). Hodnoty se píší bez uvozovek. `$`, zpětný apostrof, `"`, `'`, `\`, `#`, CR a mezery na okrajích `check-env.sh` odmítne. Soubor se nespouští přes `source` ani `eval`.

Tajné hodnoty jsou jen v runtime `.env` (práva 600, vlastník root) a v souborech pod `/docker-data/infrastructure-sjv/secrets/` a v souboru bouncer klíče. Skripty je netisknou. Záloha `.env` před přepisem je `.env.bak-<čas UTC>`. Při více než 20 zálohách `update-env.sh` varuje a staré nemaže. Osiřelý `.env.tmp.*` je pro `check-env.sh` chyba. Skript ho nemaže.

Před `deploy.sh` musí `sudo ./scripts/check-env.sh` skončit patičkou `Environment checks passed.` Varování, například prázdná vzdálená záloha, proces nezastaví. Je potřeba ho vědomě přijmout.

## D. Instalace

`upgrade.sh` v repozitáři není. Následující pořadí je první instalace na čistém kontejneru, ne aktualizace. Aktuální práce probíhá na produkčním VPS. Hostname `sjv-monitoring` sám o sobě prostředí neurčuje.

Před skripty musí být hotový Git checkout mimo `/docker-data` i `/docker-zaloha`, připojené oba Incus svazky a na hostiteli musí být Docker Engine a Compose plugin. Tuto přípravu skripty neinstalují. Pak:

1. `sudo ./scripts/init.sh`
2. `sudo ./scripts/build-wmbusmeters.sh`
3. V Debian prostředí skriptů SJV:
   ```bash
   sudo apt-get update
   sudo apt-get install -y jq
   ```
4. `sudo ./scripts/test-wmbusmeters.sh`
5. pokračovat `update-env.sh`, úpravou `.env`, `check-env.sh` a `deploy.sh`

`init.sh` jen připraví adresáře a zkopíruje soubory. Vlastní image nestaví. `deploy.sh` vlastní image také nestaví, protože spouští jen Traefik, CrowdSec a `sjv-backup` a nepoužívá `--build`. Nové build a test skripty jsou nutné právě proto, že sestavení a ověření image jsou samostatný krok z runtime adresáře `/docker-data/stacks/infrastructure-sjv/wmbusmeters`. `BASE_IMAGE` se bere z `pins` v tomto adresáři. Úspěšné sestavení skončí patičkou `wmbusmeters image build completed`. Dne 31. 12. 2026 toto sestavení na aktuálním produkčním VPS doběhlo včetně upstream testů driveru, po opravě závislosti Zlib a chyby SIGPIPE 141. Samostatný test zatím úspěšný není. Úspěšný test vypíše smoke test a dekódování veřejného telegramu a SJV telegramy nechá `NEOVĚŘENO`. `jq` se instaluje v Debian kontejneru/prostředí skriptů SJV, ne automaticky na fyzickém NixOS hostiteli, a není součástí runtime image wmbusmeters. Ani jeden z těchto kroků nespouští službu wmbusmeters. Samotná image není funkční integrační pipeline.

### `init.sh`

Spouští se jako první, na stroji s mounty `/docker-data` a `/docker-zaloha`. Založí adresáře, zúží příliš otevřená práva, odmítne symlink a adresář jiného vlastníka a zkopíruje soubory stacku bez tajemství: `.env.example`, Compose, `configs/`, `postgresql/` včetně `Dockerfile`, `pgbackrest.conf` a `docker-entrypoint-initdb.d`, `backup/` včetně `Dockerfile` a `sjv-backup.sh` a `wmbusmeters/` včetně `Dockerfile`, `build.sh`, `pins`, `.dockerignore` a `drivers/sontex868.xmq`. Cíle build contextu jsou `/docker-data/stacks/infrastructure-sjv/postgresql`, `/docker-data/stacks/infrastructure-sjv/backup` a `/docker-data/stacks/infrastructure-sjv/wmbusmeters`. Soubor, který už se shoduje, se nepřepíše. Existující `.env` nemění. Kontejnery ani data nemaže.

```bash
sudo ./scripts/init.sh
```

Úspěch je patička `Initialization completed. Next: ./scripts/update-env.sh`. Text patičky zůstal beze změny. Další krok čisté instalace vlastního image je ale `build-wmbusmeters.sh`, protože `init.sh` jen synchronizuje soubory. Opakovaný běh je bezpečný. Bez argumentů. `--help` vypíše použití.

`init.sh` Docker nespouští. Zkopíruje build context `wmbusmeters/` do `/docker-data/stacks/infrastructure-sjv/wmbusmeters`. Sestavení z Git checkoutu se nepoužívá. Existující `.env`, kontejnery a data nemění.

### `build-wmbusmeters.sh`

Až po `init.sh`, na aktuálním produkčním VPS. Sestaví image `infrastructure-sjv/wmbusmeters:3.1.1-sontex868` z runtime adresáře `/docker-data/stacks/infrastructure-sjv/wmbusmeters`. `BASE_IMAGE` se čte z `pins` v tomto adresáři a musí být připnutý digest `docker.io/library/debian:bookworm-slim@sha256:8fc23199a66929a35c183c2592c022cd5a99f07fd512fc0e1b9cee4b7329fe2c`. Floating tag skript odmítne. Před sestavením ověří, že adresář není symlink, že obsahuje běžné soubory `Dockerfile`, `build.sh`, `pins`, `.dockerignore` a `drivers/sontex868.xmq`, že se shodují s checkoutem a že context neobsahuje `.env`, tajné soubory ani AES klíče. Když context chybí nebo se liší, skript skončí a chce nejdřív `init.sh`.

```bash
sudo ./scripts/build-wmbusmeters.sh
```

Skript sám Docker CLI nevolá. Sestavení provede jen pevná funkce `docker_build_wmbusmeters` v `scripts/lib/deploy/docker.sh`. Volající nemůže předat image, tag, cestu ani jiný Docker příkaz. Během sestavení `wmbusmeters/build.sh` vygeneruje testy jen z projektového driveru `sontex868` a spustí upstream `tests/test_generated_tests.sh` spolu s `tests/testit.sh`. Neúspěch testu driveru sestavení zastaví. Úspěch je patička `wmbusmeters image build completed: infrastructure-sjv/wmbusmeters:3.1.1-sontex868`. Skript nespouští Compose, `deploy.sh`, databázi ani službu wmbusmeters. Existující image nemaže. Bez argumentů. `--help` vypíše použití. V testovacím režimu skutečné sestavení odmítne. Dne 31. 12. 2026 `sudo ./scripts/build-wmbusmeters.sh` na aktuálním produkčním VPS sestavení dokončil včetně upstream testů driveru. Před tímto úspěšným sestavením byly opraveny závislosti Zlib a chyba SIGPIPE 141 v `wmbusmeters/build.sh`.

`deploy.sh` tento image nestaví, protože jeho úloha je vykreslení, sítě a start jen Traefiku, CrowdSec a `sjv-backup`. Compose služba nemá `build` a `docker compose up` image samo nesestaví.

### `test-wmbusmeters.sh`

Až po úspěšném `build-wmbusmeters.sh`. Před spuštěním musí být v Debian prostředí, ve kterém se spouštějí skripty SJV, nainstalovaný hostitelský `jq`. Instalace nepatří na fyzický NixOS hostitel a `jq` není závislost runtime image wmbusmeters. `test-wmbusmeters.sh` balíček neinstaluje a při chybějícím `jq` skončí chybou.

```bash
sudo apt-get update
sudo apt-get install -y jq
sudo ./scripts/test-wmbusmeters.sh
```

Ověří už sestavený image jednorázovým během: pevný tag, `--rm`, `--network none`, `--read-only`, `--cap-drop ALL`, `no-new-privileges` a neprivilegovaný uživatel image. Nepřipojuje databázi, MQTT, produkční data ani tajemství. Dne 31. 12. 2026 smoke test `--help`, `--version` a dostupnost driveru `sontex868` prošly, veřejný telegram ale selhal na `set_date` a výstup obsahoval `BAD_RULE_SET_DAY(...)` místo očekávaného `01.07.`. Následný hexadecimální zápis mapy `SET_DAY` je NEOVĚŘENO.

Skript rozlišuje sestavení image, runtime smoke test, test ovladače na veřejném upstream telegramu a ověření pěti skutečných SJV telegramů. Smoke test kontroluje existenci image, `--help`, `--version` s commitem `80ea82184569412d53060037ed8e9bd3af1b6b05` a driver `sontex868`. Test ovladače použije veřejný telegram z driveru a CLI tvar, který upstream 3.1.1 dokumentuje: hex telegram na příkazové řádce, `--format=json` a `NOKEY`. JSON pak samostatně ověří hostitelský `jq`: `driver`, `current_consumption_hca`, `set_date`, `consumption_at_set_date_hca`, `set_year_code_counter`, všech 17 historických HCA hodnot a jejich data, a nepřítomnost `2127-07-01` i `2127-01-01`. Očekávané hodnoty bere z doloženého kontraktu projektového driveru. Telegram zůstává bez AES klíče. Pět skutečných SJV telegramů v repozitáři není; skript je nevymýšlí a jejich ověření vypíše jako `NEOVĚŘENO`. Úspěch smoke testu a veřejného dekódování je patička, která SJV testy nechá `NEOVĚŘENO`. Skript nespouští trvalou Compose službu, nemění Compose, databázi ani jiné kontejnery a image nemaže. Bez argumentů. `--help` vypíše použití. Před během musí být v Debian prostředí skriptů SJV hostitelský `jq`.

Tento krok službu wmbusmeters nespouští. Samotná image není funkční integrační pipeline. Runtime decode worker zůstává NEIMPLEMENTOVÁNO.

### `update-env.sh`

Až po `init.sh`, když kopie `.env.example` ve stacku sedí s Gitem. Vytvoří nebo doplní `.env` s právy 600. Tajemství, která už existují, nechá. Chybějící nebo `set_*` u generovaných klíčů doplní a nevypíše. Ruční změnu `framework` hodnoty vrátí, předtím udělá zálohu. Neznámé proměnné nesmaže. Přesune je na konec a `check-env.sh` je pak hlásí jako chybu, dokud je správce neodebere.

```bash
sudo ./scripts/update-env.sh
```

Patička říká, že zbývá nahradit dokumentační hostname a zbylé `set_*` a spustit `check-env.sh`. Souběh drží zámek `.env.lock` s čekáním 10 s. Opakovaný běh je bezpečný. Když se soubor nezmění, záloha nevznikne.

### Úprava `.env`

Mezi `update-env.sh` a `check-env.sh` se v runtime souboru nahradí `example.com` a `mqtt.example.com` a doplní hodnoty, které skript nevygeneroval. Pro MQTT na aktuálním VPS nastav `MQTT_HOSTNAME=sjv-mqtt.serveftp.org` (veřejné jméno runtime; Traefik `HostSNI` + Let's Encrypt berou jen tuto proměnnou). Hostname `sjv-monitoring` sám o sobě prostředí neurčuje. `TRAEFIK_ACME_EMAIL` musí být skutečný kontakt, dokud `TRAEFIK_TLS_MODE` není `local`. `ADMIN_IP_ALLOWLIST` jsou privátní CIDR oddělené mezerou.

### `check-env.sh`

Nic nezapisuje. Ověří, že `.env` není v Gitu, a že runtime `.env` projde validací. Adresáře `state`, `secrets`, záloh, `traefik/acme`, `traefik/users`, `traefik/crowdsec` a dat CrowdSec mají mít mód 700 a vlastníka aktuálního uid. `traefik/logs` a `traefik/plugins` mají mít mód 755. Chybějící adresář je varování s odkazem na `init.sh`, ne tvrdá chyba.

```bash
sudo ./scripts/check-env.sh
```

Úspěch je `Environment checks passed.` a návratový kód 0. Opakovat ho lze kdykoli. Je to kontrola, ne instalace.

### `create-dashboard-user.sh`

Až po `init.sh`, protože potřebuje adresář uživatelů Traefiku. Bez tohoto souboru se dashboard nepublikuje. Heslo se zadává do hostitelského `htpasswd` (Debian: `apache2-utils`) a skript ho nečte ani netiskne. `htpasswd` se do Traefik kontejneru neinstaluje. Uživatelské jméno je volitelné, výchozí `admin`, povolené znaky jsou písmena, číslice, tečka, podtržítko a pomlčka, nejvýš 64 znaků.

```bash
sudo ./scripts/create-dashboard-user.sh
```

Když soubor hesel už existuje, aktualizuje jen zadaný účet a ostatní nechá. Nový soubor založí s právy 600. Symlink odmítne. Opakování je bezpečné. Úspěch je hláška, že účet byl zapsán nebo aktualizován. Samostatnou patičku s dalším krokem skript nevypisuje.

### `deploy.sh`

Až po úspěšném `check-env.sh` a po souboru hesel dashboardu, pokud se má dashboard publikovat. Načte runtime `.env`, připraví layout, vykreslí Traefik (včetně `runtime/traefik/dynamic/mqtt.yml`) a založí sítě projektu, pokud nekolidují s cizí sítí. Při renderu spočítá pevnou IP Traefiku na `sjv-proxy` a zapíše ji do `/docker-data/stacks/infrastructure-sjv/runtime/traefik-proxy-address`. Tuto hodnotu předá Compose jako `TRAEFIK_PROXY_ADDRESS`; **do runtime `.env` ji nezapisuje**. Těsně před startem kontejnerů založí prázdný `/docker-data/infrastructure-sjv/traefik/logs/access.log`, když soubor chybí. Nový soubor má práva 640 a vlastníka uživatele, který skript spouští. V provozu je to root. Existující běžný soubor se nenačte znovu a jeho obsah, inode ani práva se nemění. Symlink se odmítne a cíl se neotevře. Teprve potom skript spustí služby `traefik`, `crowdsec` a `sjv-backup` přes obalené `docker compose` (soubor `traefik-proxy-address` načte automaticky) bez `--build`. Traefik a CrowdSec používají připravené obrazy. Služba `sjv-backup` má v Compose `build` i `image`; chybějící image Compose sestaví z build contextu. Tento krok spouští plánovač (`supervise`), ne `init-repository`. CrowdSec má akviziční soubor `/logs/access.log` k dispozici už při prvním startu, takže kvůli chybějícímu logu není potřeba kontejner `sjv-crowdsec` restartovat. PostgreSQL, MQTT broker ani aplikaci nespouští. Jejich Compose definice zůstávají. Cizí kontejnery a sítě nemaže.

```bash
sudo ./scripts/deploy.sh
```

`--render-only` jen zapíše runtime soubory. Docker nezavolá a `access.log` nezaloží. V testovacím režimu bez této volby skript skončí chybou dřív, než sáhne na log.

Úspěch je patička `Deploy completed. Next: ./scripts/init-backup.sh`. Opakovaný běh je bezpečný. Když se nic nezměnilo, soubory se nepřepisují. `sjv-backup` po tomto kroku běží jako plánovač; vzdálený repozitář ale zakládá až `init-backup.sh`.

### `init-backup.sh`

Až po `deploy.sh`. Z `deploy.sh` ani z `post-deploy.sh` se nevolá. Zakládá současný vzdálený repozitář jednorázovým kontejnerem. Trvalý plánovač `sjv-backup` z `deploy.sh` při tom nerestartuje.

```bash
sudo ./scripts/init-backup.sh
```

Když je `RESTIC_REPOSITORY` prázdný, Restic ani Docker se nespustí. Úspěch je hláška `Remote backup is not configured. The repository was not initialized.` a patička `Remote backup initialization skipped. Next: ./scripts/post-deploy.sh`.

Vyplněný repozitář vyžaduje:

- `RESTIC_REST_PASSWORD` v runtime `.env`. Do URL nepatří. Neplatná URL nebo krátké heslo skončí validací `.env` a Docker se nespustí.
- `/docker-data/infrastructure-sjv/secrets/restic-key-password` jako běžný neprázdný soubor, ne symlink, s právy 600 nebo 400.
- `/docker-data/infrastructure-sjv/secrets/restic-rest-server.crt` jako běžný neprázdný soubor, ne symlink. Práva 644 jsou přípustná.

Chybějící část, prázdný klíč, symlink nebo jiná práva klíče jsou chyba `Remote backup configuration is incomplete. The repository was not initialized.` Docker se nespustí. Obsah hesel se netiskne.

Úplná konfigurace spustí `docker compose run --build --rm --no-deps sjv-backup init-repository`. Obraz se sestaví ze synchronizovaného `/docker-data/stacks/infrastructure-sjv/backup`, jednorázový kontejner se po skončení smaže (`--rm`) a služby `traefik`, `crowdsec` ani trvalý `sjv-backup` z `deploy.sh` se tím nerestartují. Tento běh zakládá vzdálený repozitář; není to spuštění plánovače `supervise`.

Nejdřív se přečte konfigurace repozitáře. Když už existuje, `init` se nezavolá. `init` se spustí jen když `cat config` skončí kódem 10 a neprázdné řádky jsou přesně tři: diagnostika chybějícího `<config/>`, otázka `Is there a repository at the following location?` a adresa repozitáře po oddělení uživatele z URL. Potom se repozitář založí a konfigurace se přečte znovu. Oba úspěchy končí patičkou `Remote backup repository is ready. Next: ./scripts/post-deploy.sh`.

HTTP 401, chyba TLS, chyba sítě, chybné heslo klíče a každá jiná diagnostika `init` nespustí. Text té diagnostiky se zapíše do logu až po vynechání hesel, cesty k souboru klíče a jeho obsahu. Skript skončí nenulovým kódem a patičku o připraveném repozitáři nevypíše. Obsazený `repo.lock` také skončí chybou bez `init`. V testovacím režimu vyplněný repozitář skončí před Dockerem. Opakování existujícího repozitáře je bezpečné. Obnova po kompromitaci je jiná operace: nový repozitář a nové šifrovací heslo. `restic init` z něj založí jeden klíč ze souboru `restic-key-password`. Pojmenované klíče nejsou implementované. Postup je v [docs/backup-strategy.md](docs/backup-strategy.md#úplná-obnova-na-novém-vps).

### `post-deploy.sh`

Až když běží CrowdSec. Zaregistruje bouncer `sjv-traefik`, klíč uloží do `/docker-data/infrastructure-sjv/traefik/crowdsec/BOUNCER_KEY_sjv-traefik` a nevypíše ho. Middleware vykreslí znovu a Traefik restartuje, když se klíč změnil. Maže jen bouncer tohoto jména.

```bash
sudo ./scripts/post-deploy.sh
```

Úspěch je `Post-deploy completed. The bouncer key was not printed.` V testovacím režimu skript selže, protože bouncer registrovat neumí. Opakování je součást návrhu: do prvního běhu middleware klíč nemá, další běh stejný klíč znovu použije.

### Mosquitto / Dynsec (po `post-deploy.sh`, mimo `deploy.sh`)

Po úspěšném `deploy.sh` (běží Traefik s `mqtt.yml` a `:8883`, existuje `runtime/traefik-proxy-address`) a vyplněných `MQTT_*` v runtime `.env`:

1. `sudo ./scripts/init-mosquitto-dynsec.sh` — jednorázový exclusive create `${DATA_DIR}/mosquitto/data/dynamic-security.json` (mode 640, root:1883); jen admin / collector / healthcheck + role včetně `esp-device` ACL; **ESP klienty nevytváří**. Validní existující JSON → SKIP.
2. Offline kontrola (broker nesmí běžet kvůli této kontrole): `sudo ./scripts/check-mosquitto-dynsec.sh` ověří kontrakt JSON. Volitelně `--expect-from-env` načte z runtime `.env` jen usernames `MQTT_ADMIN_USER` / `MQTT_COLLECTOR_USER` / `MQTT_HEALTHCHECK_USER` a porovná je s klienty v JSON (hesla nečte ani netiskne). Doporučený provozní příkaz: `sudo ./scripts/check-mosquitto-dynsec.sh --expect-from-env`.
3. Start brokeru **ručně**. Holý `docker compose up -d sjv-mosquitto` bez `TRAEFIK_PROXY_ADDRESS` **selže**, protože `compose.yml` vždy načítá Traefik soubor s `${TRAEFIK_PROXY_ADDRESS:?}`. Obalené `deploy.sh` hodnotu dodá samo; pro Mosquitto samostatný wrapper v `scripts/` zatím **není**. Reprodukovatelný postup (proměnnou **nezapisovat** do `.env`):

```bash
cd /docker-data/stacks/infrastructure-sjv
export TRAEFIK_PROXY_ADDRESS="$(cat runtime/traefik-proxy-address)"
docker compose up -d sjv-mosquitto
```

**Ověřeno 16. 12. 2026 — K3 (VPS `sjv-monitoring`):** init JSON (640, exclusive create); check PASS (argv v hlášení nedoloženy); Mosquitto 2.1.2 `healthy`; pluginy Dynsec + SQLite persistence; healthcheck na interním `1883`; IPs v `sjv-internal` (pozorování): Mosquitto `172.21.0.4`, Traefik `172.21.0.3`, CrowdSec `172.21.0.2`.

**Ověřeno 16. 12. 2026 — K4 (veřejný MQTT/TLS):**

| Krok | Kde | Výsledek |
| --- | --- | --- |
| K4.1 DNS | notebook / DNS | `sjv-mqtt.serveftp.org` → `45.83.105.123`; staré `mqtt.sjv.serveftp.org` se nepřekládá |
| K4.2 Git | `origin/main` | `b55db97` docs; `5866387` static bez exclude vlastního testu (žádné slepé místo; FQDN parametrizovaný) |
| K4.3 Runtime | VPS | jen `MQTT_HOSTNAME`; záloha `.env.bak.20261216-184718`; 600 root:root; `deploy.sh --render-only` → HostSNI nového jména; Docker nespouštěn |
| K4.4 Traefik | VPS + `testovaci` | restart jen `sjv-traefik` → healthy; Mosquitto nerestartováno; OpenSSL TLS 1.3, CN `sjv-mqtt.serveftp.org`, Verification OK |
| K4.5 MQTT | `testovaci` | `sjv-healthcheck`: CONNECT + SUB `$SYS/broker/version` → `mosquitto version 2.1.2` PASS; MQTT 5 SUB `sjv/v1/dev/+/telegrams` → SUBACK `0x87`; PUBLISH deny-probe → PUBACK `0x87` PASS |

Testovací skripty byly jen v `/tmp` na `testovaci` (ne v Gitu). Hesla do dokumentace nepatří.

**Neověřeno:** aktuální stav běžícího collectoru; kompletní dekódování telegramů; runtime decode worker; ukládání dekódovaných odečtů a Sontex HCA; Alembic head produkční databáze. Historicky 28. 12. 2026 collector na testovacím VPS běžel. Dne 31. 12. 2026 byl produkční příjem a uložení telegramů **PROVOZNĚ OVĚŘENO**. Izolované MQTT testy collectoru 19. 12. 2026 a E3 ACK publish 20. 12. 2026 prošly.

### `reload.sh`

Není samostatná instalace. Předá argumenty `deploy.sh`, včetně `--render-only` a `--help`.

```bash
sudo ./scripts/reload.sh
```

### `rotate-traefik-logs.sh`

Není krok první instalace. Rotuje jen `access.log` příkazem copytruncate, když soubor dosáhne 20 MiB nebo je starší než den. Prázdný soubor nerotuje. `traefik.log` nechává Traefiku. Docker nevolá. `--force` přeskočí práh u neprázdného souboru.

```bash
sudo ./scripts/rotate-traefik-logs.sh
```

Opakování je bezpečné. Návrh timeru `ops/systemd/sjv-traefik-logrotate.service` a `.timer` v repozitáři je a do NixOS se neinstaluje.

## E. Databáze

Role vzniknou při prvním startu oficiálního entrypointu image, ze skriptů v `postgresql/docker-entrypoint-initdb.d/`. Hesla čte `\getenv` z proměnných `POSTGRES_SJV_*_PASSWORD`, které Compose plní z `PG_*_PASSWORD`. Do argumentu procesu se nepíšou. `sjv_bootstrap` zakládá image jako superuser. Ostatní role jsou `LOGIN` a nejsou superuser, nesmějí zakládat databáze ani role a nemají `INHERIT` ani `BYPASSRLS`.

| Role | K čemu dnes slouží |
| --- | --- |
| `sjv_bootstrap` | superuser image, vlastník procesu při inicializaci |
| `sjv_owner` | vlastník databáze `sjv` a schématu, Alembic a funkce `SECURITY DEFINER` |
| `sjv_collector` | zápis ingestu. Zařízení nezakládá, `secret_enc` nečte |
| `sjv_api` | do fronty dekódování jen `INSERT`. Zápis budov a bytů v rozsahu 0032 podle migrací. Grant zápisu na `meters` a `meter_external_ids` chybí. Mapování bytů není aplikační funkce |
| `sjv_worker` | čtení, aktualizace pokusu a mazání fronty dekódování |
| `sjv_maintenance` | založení měsíční partition a retence ingestu |
| `sjv_readonly` | čtení. U `endpoint_credentials` jen metadata řádku, ne `secret_enc` |
| `sjv_decode_d5` | offline D5 validace. Jen `CONNECT`, `USAGE` na `public`, sloupcový `SELECT` na schválené sloupce a `EXECUTE` na AES lookup. Heslo nové instalace jde přes `\getenv`. Na existující databázi se heslo nastaví z runtime `.env` přes stdin `\password`, ne v argumentu příkazu, SQL ani logu |
| `pgbackrest` | lokální záloha, bez hesla, `NOINHERIT` |

`CREATE` ve schématu `public` má jen `sjv_owner`. Podrobná tabulka práv je v [docs/database-design.md](docs/database-design.md#databázové-role). Text návrhu říká, že `sjv_bootstrap` používá jen `deploy.sh` a že `deploy.sh` před migrací vynutí čerstvou zálohu pgBackRest. Aktuální `deploy.sh` PostgreSQL nespouští, Alembic nespouští a pgBackRest nevolá.

Alembic je v `app/backend/alembic/`. URL není v souborech migrace. `app/backend/alembic/env.py` ji čte jen z `SJV_DATABASE_URL` a bez ní skončí. Izolovaný test ji předává takto, z adresáře `app/backend`:

```bash
SJV_DATABASE_URL="…" alembic -c alembic.ini upgrade head
SJV_DATABASE_URL="…" alembic -c alembic.ini check
```

Produkční obal, který by totéž spustil v `sjv-postgresql`, v repozitáři není. Po `upgrade head` má tabulka `alembic_version` jeden řádek **`0043_decode_d5_allowlist`**. Izolované testy to ověřují dotazem `SELECT version_num FROM alembic_version`. Dne 30. 12. 2026 úspěšně proběhl izolovaný integrační testovací běh až do 0039; migrace byla ověřena na dvou prázdných izolovaných databázích. Izolované ověření není nasazení na živou databázi a nedokládá head 0043. Alembic head produkční databáze je **NEOVĚŘENO**. Historický poslední doložený stav živé testovací DB `sjv` je `0034_provision_role` · ověřeno 28. 12. 2026; tento údaj se na produkční databázi nepřenáší. Historické doložení 26. 12. 2026 patří tehdejšímu headu `0033_meter_registry_api`. Historické doložení 22. 12. 2026 patří headu `0032_building_entrances`. Decode worker chybí.

Řetěz revizí (aktuální head = poslední řádek):

| Revize | Předchůdce | Co přidává |
| --- | --- | --- |
| `0001_ingest_schema` | žádný | ingest, referenční tabulky, role oprávnění, měsíční partitions |
| `0002_payload_items` | `0001_ingest_schema` | položky obálky `ingest_payload_items` |
| `0003_retention` | `0002_payload_items` | `retention_log` a retenční procedury |
| `0004_receipt_status_update` | `0003_retention` | `GRANT UPDATE (status)` na `ingest_receipts` pro `sjv_collector` (R20 větev `evaluate_item`) |
| `0005_receipt_content_mismatch` | `0004_receipt_status_update` | povolený stav `content_mismatch` na `ingest_receipts.status` (R37-O1) |
| `0006_esp_o4b` | `0005_receipt_content_mismatch` | O4-B: ESP `proof_basis` whitelist, uint rozsahy, P4 DEFINER helpery |
| `0007_source_time_uint` | `0006_esp_o4b` | typy/CHECK `age_ms` / `tx_boot` / `tx_uptime_ms` dle Python uint32/uint64 |
| `0008_meter_daily_values` | `0007_source_time_uint` | R39 M1: `meter_daily_values` + integritní trigger |
| `0009_meter_daily_recompute` | `0008_meter_daily_values` | R39 M1b: fronta invalidací + enqueue |
| `0010_raw_telegram_daily` | `0009_meter_daily_recompute` | R39 M2: `raw_telegram_daily` |
| `0011_meter_daily_close` | `0010_raw_telegram_daily` | R39 M3: `sjv_close_meter_day` + queue consumer (Q11 A) |
| `0012_buildings_apartments` | `0011_meter_daily_close` | R31 B1: `buildings`, `apartments` |
| `0013_users` | `0012_buildings_apartments` | Minimální `users` (FK `created_by` pro R31) |
| `0014_meter_installations` | `0013_users` | R31 B2: `meter_installations` + EXCLUDE overlap |
| `0015_meter_replacement_events` | `0014_meter_installations` | R31 B3: výměny + deferred integrity trigger |
| `0016_meter_verifications` | `0015_meter_replacement_events` | R31: `meter_verifications` + immutable `meter_id` |
| `0017_meter_registry` | `0016_meter_verifications` | R31 B4: `meters.model`, `uq_meters_wmbus_id`, seed `nameplate` |
| `0018_close_meter_day_select` | `0017_meter_registry` | M3 SELECT grant + rename legacy `uq_meters_wmbus_id_verified` → `uq_meters_wmbus_id` |
| `0019_grants_security` | `0018_close_meter_day_select` | granty a omezení tajných sloupců pro collector, worker a readonly |
| `0020_raw_telegram_daily_frame` | `0019_grants_security` | `raw_telegram_daily` uchová původní CRC-validní rámec |
| `0021_retention_tiers` | `0020_raw_telegram_daily_frame` | retenční vrstvy payloadů, klíčů, keepra a událostí |
| `0022_device_telemetry` | `0021_retention_tiers` | `device_telemetry` a telemetry message kind |
| `0023_device_events` | `0022_device_telemetry` | index dohledání `device_events` |
| `0024_rbac` | `0023_device_events` | RBAC, členství, audit, sessions |
| `0025_meter_source_assignments` | `0024_rbac` | autoritativní zdrojový tok měřidla v čase |
| `0026_meter_diagnostics` | `0025_meter_source_assignments` | diagnostický stav a historie měřidla |
| `0027_meter_coverage_expectations` | `0026_meter_diagnostics` | očekávané rádiové pokrytí měřidel přijímači |
| `0028_alerts_notifications` | `0027_meter_coverage_expectations` | pravidla alertů a notifikace |
| `0029_daily_close_gapfill` | `0028_alerts_notifications` | denní uzávěrka doplní mezery dnů |
| `0030_ingest_raw_queue` | `0029_daily_close_gapfill` | TX2 raw persist granty a `crc_error` |
| `0031_ingest_rejections_mqtt_delivery` | `0030_ingest_raw_queue` | unikátní MQTT `delivery_sha256` na `ingest_rejections` |
| `0032_building_entrances` | `0031_ingest_rejections_mqtt_delivery` | vchody, `apartments.entrance_id`, mapování bytů |
| `0033_meter_registry_api` | `0032_building_entrances` | registr měřidel, zámek registrace a audit požadavku |
| `0034_provision_role` | `0033_meter_registry_api` | role `sjv_provision` a granty provisioningu přijímačů |
| `0035_apartment_unit_by_entrance` | `0034_provision_role` | jedinečnost bytů podle vchodu a ochrana smíšeného stavu |
| `0036_sontex_hca_storage` | `0035_apartment_unit_by_entrance` | Sontex HCA úložiště bez runtime writeru |
| `0037_install_initial_nullable` | `0036_sontex_hca_storage` | sloupec `initial_value` smí být NULL |
| `0038_install_initial_null_first` | `0037_install_initial_nullable` | NULL `initial_value` jen na první historické instalaci |
| `0039_install_initial_lock_all` | `0038_install_initial_null_first` | zámek řádku `meters` před kontrolou `initial_value` |
| `0040_meter_aes_key_history` | `0039_install_initial_lock_all` | verzovaná historie AES klíčů v `meter_aes_keys` |
| `0041_meter_installation_display` | `0040_meter_aes_key_history` | `meter_installations.display_name` a `display_order` |
| `0042_decode_d5_role` | `0041_meter_installation_display` | role `sjv_decode_d5` a omezené čtecí granty pro offline D5 |
| `0043_decode_d5_allowlist` | `0042_decode_d5_role` | D5 allowlist a omezený AES lookup bez tabulkového SELECT |

Migrace `0004_receipt_status_update` nemění tabulky ani constrainty; jen udělí `sjv_collector` sloupcové `UPDATE (status)` na `ingest_receipts`. Bez ní selže R20 větev evaluatoru při `receipt_status = duplicate_delivery`. **Aktuální head je `0043_decode_d5_allowlist`:** `alembic upgrade head` musí doběhnout celý řetěz **před** nasazením kódu, který R20 UPDATE, O4-B/uint kontroly, R39 daily objekty, R31 registr a pozdější migrace 0019–0043 používá. Pořadí: běžící PostgreSQL → ruční `SJV_DATABASE_URL` → `alembic -c alembic.ini upgrade head` → teprve potom provozní role collectoru s tímto evaluatorem. Periodický recovery worker ani host timer tím nevznikají. Alembic head produkční databáze tímto popisem řetězce doložený není; zůstává **NEOVĚŘENO**. Historický poslední doložený stav živé testovací DB zůstává `0034_provision_role` k 28. 12. 2026.

Všechny revize mají `downgrade`, který vyvolá chybu a označí migraci jako forward-only. Izolovaný test očekává, že `alembic downgrade -1` selže a v hlášení bude `forward-only`. Návrat schématu je obnova ze zálohy, ne downgrade. Skript, který by před migrací zálohu vynutil, dnes není.

`alembic check` v izolovaném běhu porovná metadata s databází po `upgrade head`. Na VPS ho nemá co spustit, dokud nebude běžící PostgreSQL a ručně předané `SJV_DATABASE_URL`.

## F. Ověření instalace

Po `deploy.sh`, `init-backup.sh` a `post-deploy.sh` zůstávají z tohoto repozitáře spuštěné `sjv-traefik`, `sjv-crowdsec` a `sjv-backup`. `init-backup.sh` může jednorázově založit současný vzdálený repozitář a ten kontejner po sobě nenechá. `sjv-postgresql` tento postup nespouští. Doložení 20. 12. 2026: testovací PostgreSQL je running a healthy mimo `deploy.sh`; živá migrace tehdy `0031`; stanza `sjv` a WAL archivace úspěšné; lokální příprava, full backup, denní snapshot, N2, `restic check` a `pgbackrest verify` doložené. Obnova celého Restic snapshotu zůstává otevřená. Zdrojový kód má Alembic head `0043_decode_d5_allowlist`. Migrace 0042 a 0043 jsou ve zdrojovém kódu · **IMPLEMENTOVÁNO · NEOVĚŘENO**. Izolované ověření 30. 12. 2026 zůstalo na headu 0039 a není nasazení na živou databázi a nedokládá head 0043. Alembic head produkční databáze je **NEOVĚŘENO**. Historický poslední doložený stav živé testovací DB zůstává `0034_provision_role` k 28. 12. 2026. Migrace 0035–0043 na produkční databázi jako aplikované doložené nejsou. Historicky 22. 12. 2026 byla živá migrace na `0032` NEOVĚŘENO. `sjv-mosquitto` je samostatný krok po Dynsec bootstrapu (viz výše); K3: healthy na interním `1883`; K4: veřejný TLS/Dynsec healthcheck OTESTOVÁNO (ESP/provozní collector/E2E telegramy ne). Izolované MQTT testy collectoru 19. 12. 2026 K4 nenahrazují. Collector v Compose includovaný a nenasazený zůstává.

Kontroly, které projekt sám popisuje:

1. `sudo ./scripts/check-env.sh` skončí kódem 0.
2. `stat -c '%a %U' /docker-data/stacks/infrastructure-sjv/.env` vrátí `600 root`. To je kontrola z [docs/checks.md](docs/checks.md#kontrola-na-serveru-po-instalaci). Cesta checkoutu v tom dokumentu je nepotvrzená konvence.
3. Soubor bouncer klíče existuje a `check-env.sh` hlásí, že je soukromý. Hodnotu nečte.
4. Po startu `sjv-crowdsec` v jeho logu není `No matching files for pattern /logs/access.log`. Až Traefik zapíše alespoň jeden řádek, uvnitř kontejneru `cscli metrics show acquisition parsers` ukáže zdroj `file:/logs/access.log` s nenulovým počtem načtených a parsovaných řádků. Příkaz z hostitele je `docker exec sjv-crowdsec cscli metrics show acquisition parsers`. Prázdný soubor při startu ještě žádný řádek nemá, proto nula do první skutečné žádosti není chyba akvizice.

Kontrola databáze, oprávnění rolí a schématu na VPS hotový skript nemá. Jednorázový izolovaný test `app/backend/tests/isolated-schema-test.sh` sestaví `app/backend/Dockerfile.test`, spustí Alembic a `schema_tests.py`, `ingest_rejections_preflight_tests.py`, `ingest_accept_tests.py`, `retention_tests.py` i `recovery_tests.py` uvnitř dočasného image proti dočasnému PostgreSQL. Na databázi aktuálního VPS ani do jeho sítě nesmí sahat. Hostitelský Debian kvůli němu neinstaluje `uv`, Alembic, SQLAlchemy ani testovací závislosti.

```bash
./scripts/test.sh
```

`./scripts/test.sh --static` je totéž. Výchozí argument je `--static`. Na Debianu 13 ho doplňují balíčky `python3` a `shellcheck` příkazem `apt-get install python3 shellcheck` a lokální Docker daemon pro tři unit sady v dočasném image. Samostatný `./scripts/shellcheck.sh` bez balíčku skončí kódem 3 a doporučí `apt-get install shellcheck`.

Dostupnost HTTPS pro `SJV_DOMAIN` závisí na HAProxy a DNS mimo tento repozitář. Příkaz, který by je z checkoutu ověřil, tu není. Dashboard se publikuje jen s existujícím souborem hesel a s `ADMIN_IP_ALLOWLIST`.

Obnova produkčním `restore.sh` ověřit nejde, skript chybí. Lokální přípravu dělá `scripts/backup.sh`; denní Restic snapshot a WAL plánuje běžící `sjv-backup`. Ověřená izolovaná obnova pgBackRest je v [docs/operations.md](docs/operations.md#záloha-a-obnova-postgresql).

## G. Běžný provoz a aktualizace

Aktualizace konfigurace a znovuspuštění Traefiku, CrowdSec a `sjv-backup`:

1. V checkoutu převzít nový Git. Příkaz `git pull` a vzdálený repozitář tu nejsou určené.
2. `sudo ./scripts/init.sh`, aby se do stacku dostala nová `.env.example`, soubory Compose a build context `postgresql/`, `backup/` a `wmbusmeters/`. Po změně driveru nebo build souborů znovu `sudo ./scripts/build-wmbusmeters.sh`. Před `sudo ./scripts/test-wmbusmeters.sh` musí být v Debian prostředí skriptů SJV nainstalovaný `jq`.
3. `sudo ./scripts/update-env.sh`. Existující uživatelské hodnoty a vygenerovaná hesla nechá. `framework` hodnoty srovná se šablonou.
4. `sudo ./scripts/check-env.sh`.
5. `sudo ./scripts/deploy.sh` nebo `sudo ./scripts/reload.sh`.
6. `sudo ./scripts/init-backup.sh`.
7. `sudo ./scripts/post-deploy.sh`, když se měnil bouncer nebo Traefik middleware.

To není aktualizace schématu. Alembic se při tom nespustí. Až bude PostgreSQL běžet a má se posunout schéma, jediný popsaný příkaz je ruční `alembic -c alembic.ini upgrade head` s `SJV_DATABASE_URL`. Kdo ho spouští, z jaké sítě a po jaké záloze, repozitář neurčuje. `upgrade.sh` chybí. Návrh v `docs/database-design.md`, že `deploy.sh` před migrací vynutí zálohu pgBackRest, v `scripts/deploy.sh` není.

Když `update-env.sh` odmítne `.env`, soubor nepřepíše. Hláška obsahuje číslo řádku a ne hodnotu. Osiřelý `.env.tmp.*` se smaže jen tehdy, když pád nastane v běhu, který ten soubor sám založil. Cizí dočasný soubor zůstane a `check-env.sh` pak selže, dokud ho správce nezkontroluje a neodstraní.

Když `deploy.sh` selže uprostřed, sítě a cizí kontejnery nemaže. Opakovaný běh je určený k dorovnání. Postup návratu schématu při chybě migrace není, protože downgrade je odmítnutý a produkční obnova do původního datového adresáře není ověřená.

## H. Zálohování a obnova

Produkční `restore.sh` není. `scripts/backup.sh` vytváří jen lokální přípravu; denní Restic snapshot vlastní plánovač ve službě `sjv-backup` (`compose/30-backup.yml`). `deploy.sh` tuto službu spouští; chybějící image Compose sestaví. Současný vzdálený repozitář zakládá `sudo ./scripts/init-backup.sh` jednorázovým kontejnerem. Chyba připojení nebo autentizace repozitář nezaloží. Obnova po kompromitaci zakládá nový repozitář a nové šifrovací heslo. `restic init` z něj založí jeden klíč ze souboru `restic-key-password`. Pojmenované klíče nejsou implementované.

Příprava vzdálené zálohy je v [docs/operations.md](docs/operations.md#vzdálená-záloha). Úplný význam jednotlivých údajů je v [docs/backup-strategy.md](docs/backup-strategy.md#hesla-a-přístupové-údaje). Po `deploy.sh` běží trvalý `sjv-backup`. `init-backup.sh` po sobě jednorázový kontejner nenechá; logy plánovače jsou `docker logs sjv-backup`.

Na `sjv-monitoring` leží údaje takto:

- `RESTIC_REPOSITORY` a `RESTIC_REST_PASSWORD` v `/docker-data/stacks/infrastructure-sjv/.env`. Adresa obsahuje uživatelské jméno `infrastructure-sjv` a neobsahuje heslo. `RESTIC_REST_PASSWORD` je heslo HTTP Basic autentizace, nejméně 16 znaků, když je adresa vyplněná.
- `RESTIC_REST_USERNAME` se do `.env` nezapisuje. `prepare_repository()` ji nastaví z uživatelského jména v adrese. Neznámou proměnnou `check-env.sh` odmítne.
- `RESTIC_PASSWORD` se nepoužívá. Před Resticem se maže. Do `.env` nepatří.
- `/docker-data/infrastructure-sjv/secrets/restic-key-password` je šifrovací heslo, mód 600 nebo 400. Compose ho připojí jako `RESTIC_PASSWORD_FILE` na `/run/secrets/restic-key-password`.
- `/docker-data/infrastructure-sjv/secrets/restic-rest-server.crt` je certifikát pro TLS, ne heslo. Mód 644 je přípustný.
- `.htpasswd` REST serveru je na domácím serveru. `create-dashboard-user.sh` zapisuje jen `/docker-data/infrastructure-sjv/traefik/users/dashboard.htpasswd`.

Kopie obsahu `restic-key-password` se ukládá mimo VPS. V záloze `files/` není a záloha je tímto heslem zamčená.

### Změna hesla REST serveru

Změna HTTP hesla uživatele `infrastructure-sjv` nemění obsah `restic-key-password` ani data už uložených záloh.

Tento repozitář heslo na REST serveru nemění. Hostitel `restic-sjv` v něm není. Návrh domácího serveru v [docs/external-changes.md](docs/external-changes.md) předává rest-serveru `--htpasswd-file`. Příkaz, který by ten soubor upravil, tu není. `create-dashboard-user.sh` se pro REST server nepoužívá.

Na `sjv-monitoring` se potom upraví jen řádek `RESTIC_REST_PASSWORD` v `/docker-data/stacks/infrastructure-sjv/.env`. Soubor se nenahrazuje šablonou `.env.example` a ostatní řádky se nemění. Hodnota se nezapisuje do dokumentace ani do výstupu příkazů. Práva zůstávají 600. `update-env.sh` má tuto proměnnou jako `user`, takže existující hodnotu zachová a nové heslo z prázdné šablony nedoplní. Změna se proto píše přímo do runtime souboru.

`sudo ./scripts/check-env.sh` ověří tvar adresy a délku hesla. Shodu se serverem neověřuje.

Server volá až `sudo ./scripts/init-backup.sh`. U repozitáře, který už existuje, úspěch na terminálu obsahuje `init-repository: repository already exists` a `init` se nespustí. Špatné HTTP heslo skončí bez `init`. Když repozitář ještě neexistuje a diagnostika je přesně ta s kódem 10, stejný příkaz ho založí. Trvalý plánovač tento příkaz nespouští. Novou hodnotu čte při svém běhu.

Lokální pgBackRest má stanza `sjv`, archivaci přes `archive-push` a vypnuté `expire-auto`. Izolovaný test 20. 11. 2026 provedl `stanza-create`, `check` a plnou zálohu. Neběžel na `/docker-data` a nespustil `backup.sh`. Obnova do jiného prázdného adresáře, s repozitářem jen pro čtení a s `archive_mode=off`, je popsaná v [docs/operations.md](docs/operations.md#obnova-do-samostatného-clusteru). Přepnutí obnoveného clusteru zpět do provozního datového adresáře ověřené není. PITR, `pgbackrest verify` a obnova ze snapshotu Restic součástí toho testu nebyly.

`forget` a `prune` se na VPS nespouštějí. Denní běh a WAL se navzájem neblokují způsobem, který by druhý Restic pustil souběžně. Podrobnosti intervalů jsou v `docs/operations.md`.

## I. Retence a údržba

`sjv_retain_ingest_month(date)` je procedura s právy volajícího. Nemá `SECURITY DEFINER` ani `SET`. `EXECUTE` má `sjv_maintenance`. Vlastník `sjv_owner` ho má také, protože rutiny vlastní. `sjv_retention_month_ok` požaduje první den měsíce a měsíc starší než 24 měsíců podle UTC. Do `retention_log` role `sjv_maintenance` přímo nezapisuje. Řádky zapisují funkce `SECURITY DEFINER` vlastníka `sjv_owner`.

Procedura musí běžet mimo otevřený transakční blok. Její první příkaz je `COMMIT`. V otevřené transakci skončí `invalid transaction termination` ještě před `pg_advisory_lock(83422027)`. Zámek ani řádek protokolu při tom nevznikne.

Pak volá `sjv_retention_capture_gate`. Ta ověří měsíc, vezme session zámek a zjistí důvod odkladu. Když důvod je, `sjv_retention_log_deferred` zapíše krok `gate`, výsledek `deferred`, tento důvod a `row_count` 0. `sjv_retain_ingest_month` tuto změnu potvrdí, zámek pustí a skončí. Partitions se nemažou.

Když důvod odkladu není, pro každý krok zavolá `sjv_retention_apply_one` a hned potom `COMMIT`. Pořadí je `message_keys`, `dedup_candidates`, `receipts`, `rejections`, `observations`, `fragments`, `fragment_sets`, `payload_items`, `payload_references`, `payloads`, `telegram_dedup_keys`, `raw_telegrams`. Na konci pustí zámek. `device_events` v seznamu kroků není a `sjv_retention_detach` tuto tabulku neobsahuje.

`sjv_retention_apply_step` provede mazání nebo `DETACH` a `DROP` jen tehdy, když `sjv_retention_lock_held()` v této session vidí udělený advisory zámek s `classid` 0, `objid` 83422027 a `objsubid` 1. Bez něj krok skončí `retention lock is not held`, řádek protokolu nezapíše a data nesmaže.

Řádek `completed` vzniká ve stejné transakci jako změna kroku. Chybějící partition má výsledek `completed`, důvod `absent` a `row_count` 0. Povolené hodnoty `result` jsou `completed`, `deferred` a `failed`.

Když krok selže, `sjv_retention_apply_one` pustí zámek této session a vyvolá `retention step <krok> failed: <text>`. `sjv_retain_ingest_month` tuto chybu nezachytí, takže se aktuální transakce vrátí. Dříve potvrzené kroky zůstávají. U selhaného kroku řádek `completed` není. Řádek `failed` zapíše až pozdější volání `sjv_retention_record_failure`.

`sjv_retention_record_failure(date, text, text)` je také procedura volajícího. Zámek nebere a zámek jiné session nepouští. Zavolá `sjv_retention_log_failed` a pak `COMMIT`. Funkce přijme jeden z dvanácti kroků výše, první den měsíce staršího než 24 měsíců a důvod, který po `btrim` není prázdný. Krok `gate` odmítne. Zapíše `result` `failed` a `row_count` nechá prázdný.

`sjv_retention_release_lock()` je `SECURITY DEFINER` s `search_path` `public`. Dokud `sjv_retention_lock_held()` platí, volá `pg_advisory_unlock(83422027)`. Platí jen pro backend, který proceduru zavolal. Když zámek nedrží, `pg_advisory_unlock` se nezavolá. Použije se, když selže `COMMIT` až po získání zámku. Ten `COMMIT` je v `sjv_retain_ingest_month` mimo blok `EXCEPTION`, procedura ho nezachytí, zámek v session zůstane a neúspěšný `COMMIT` řádek protokolu neponechá. Konec session session zámek pustí.

`EXECUTE` pro `sjv_maintenance` mají `sjv_retain_ingest_month`, `sjv_retention_record_failure`, `sjv_retention_release_lock`, `sjv_retention_capture_gate`, `sjv_retention_apply_one` a `sjv_retention_log_failed`. Provozní volání jsou první tři. `capture_gate`, `apply_one` a `log_failed` mají `EXECUTE` proto, že procedury volajícího je musí zavolat. Běžný provozní vstup to není.

Bez grantu pro `sjv_maintenance` zůstávají `sjv_retention_month_ok`, `sjv_retention_defer_reason`, `sjv_retention_actual_payload_refs`, `sjv_retention_detach`, `sjv_retention_lock_held`, `sjv_retention_apply_step`, `sjv_retention_log_deferred` a `sjv_retention_log_protect`. `PUBLIC` na retenčních rutinách `EXECUTE` nemá. `sjv_collector`, `sjv_api`, `sjv_worker` a `sjv_readonly` ho také nemají.

`retention_log` je provozní protokol. Migrace `0003_retention` tabulku `audit_logs` nezakládá. Sloupce protokolu jsou `id`, `recorded_at`, `partition_month`, `step`, `result`, `reason` a `row_count`. `UPDATE` a `DELETE` zastaví trigger `trg_retention_log_protect` hláškou `retention_log is append-only`. Kontrola po běhu je čtení řádků daného `partition_month` v pořadí `id`.

Denní `maintenance.sh` a systemd timer nejsou. Automatické pravidelné spouštění retence je v plánu fáze 4 a hotové není. Tahle příručka ho nezavádí.

Pořadí mazání, odklady a cizí klíče jsou v [docs/database-design.md](docs/database-design.md) a v [docs/checks.md](docs/checks.md).

## J. Reprodukovatelnost a známé mezery instalace

Audit z prázdného VPS kontejneru (dokumentace vs kód, 16. 12. 2026):

| Krok | Závislost | Poznámka |
| --- | --- | --- |
| `init.sh` | mount `/docker-data` a `/docker-zaloha`, checkout mimo ně | zakládá stack, data i záložní adresáře; `.env` nevytváří; Docker nestaví |
| `build-wmbusmeters.sh` | synchronizovaný `/docker-data/stacks/infrastructure-sjv/wmbusmeters` | staví jen image; službu nespouští |
| `test-wmbusmeters.sh` | sestavený image a hostitelský `jq` v Debian prostředí skriptů SJV; skript `jq` neinstaluje | jednorázová kontrola smoke testu a veřejného telegramu; SJV telegramy zůstávají NEOVĚŘENO; 31. 12. 2026 test zatím neprošel |
| `update-env.sh` | stack s kopií `.env.example` | generuje hesla včetně `MQTT_*` |
| ruční úprava `.env` | dokumentační hostname / zbylé `set_*` | bez ní `check-env` selže |
| `check-env.sh` | runtime `.env` | nic nezapisuje |
| `create-dashboard-user.sh` | adresář Traefik users z `init.sh` | bez něj se dashboard nepublikuje |
| `deploy.sh` | Docker, validní `.env` | sítě, render Traefik + `runtime/traefik-proxy-address`, start Traefik/CrowdSec/backup; **ne** PG/Mosquitto |
| `init-backup.sh` | po `deploy.sh` | jednorázový Restic repo; plánovač nerestartuje |
| `post-deploy.sh` | běžící CrowdSec | bouncer klíč |
| Dynsec init/check | Docker, `python3`, MQTT hesla v `.env`, data dir Mosquitta | broker nespouští; doporučeno `check … --expect-from-env` |
| `docker compose up -d sjv-mosquitto` | **soubor** `runtime/traefik-proxy-address` + export proměnné | holý compose **ne** načte soubor sám; hodnotu **nezapisovat** do `.env` |
| PostgreSQL | samostatný runbook (K1) | mimo tento Mosquitto řetězec; `deploy.sh` nespouští |

Samostatný skript „start Mosquitto“ v `scripts/` zatím **není** (návrh: tenký wrapper přes existující `docker_compose`, nebo dokumentovaný export — zvolen dokumentovaný export, dokud nebude schválen nový skript).

## K. Řešení problémů

| Projev | Kam se dívat |
| --- | --- |
| Skript chce root | hláška `This script must be run as root inside the Incus container.` |
| `/docker-data` nebo `/docker-zaloha` není mount | skript skončí a nic nezaloží. Disky Incusu se z tohoto repozitáře nevytvářejí |
| `update-env.sh` chce nejdřív `init.sh` | chybí stack, chybí kopie `.env.example`, nebo se kopie liší od Gitu |
| `check-env.sh` hlásí `.env` v checkoutu | runtime soubor je na špatném místě nebo je to symlink |
| `check-env.sh` hlásí `.env.tmp.*` | přerušený zápis. Soubor prohlédnout a odstranit ručně. Skript ho nemaže |
| Validace `.env` | číslo řádku, bez hodnoty. Nebezpečný znak, `set_*`, dokumentační hostname nebo neznámá proměnná |
| `deploy.sh` v testu | bez `--render-only` je to záměrná chyba |
| `init-backup.sh` v testu | vyplněný repozitář skončí před Dockerem. Prázdný repozitář skončí úspěchem |
| `init-backup.sh` hlásí neúplnou konfiguraci | chybí REST heslo, soubor klíče, jeho práva 600 nebo 400, nebo certifikát. Symlink, prázdný klíč a prázdný certifikát se odmítnou. Docker se nespustí |
| `init-backup.sh` skončí při ověření repozitáře | HTTP 401, TLS, síť, heslo klíče nebo jiná diagnostika. `init` se nespustí a patička o připraveném repozitáři se nevypíše |
| po `init-backup.sh` zmizí jednorázový kontejner | očekávané; trvalý plánovač je služba z `deploy.sh`, ne z `init-backup.sh` |
| `post-deploy.sh` v testu | bouncer se v testovacím režimu neregistruje |
| CrowdSec bouncer | do prvního `post-deploy.sh` middleware klíč nemá. Logy kontejneru `sjv-crowdsec` a soukromý soubor klíče |
| `sjv-backup` po `deploy.sh` neběží | ověřit `docker compose ps` a sestavení image z `/docker-data/stacks/infrastructure-sjv/backup` |
| `docker compose …` hlásí chybějící `TRAEFIK_PROXY_ADDRESS` | hodnota není v `.env`; vzniká při `deploy.sh` do `runtime/traefik-proxy-address`. Obalené skripty ji načtou; holý compose (včetně `up -d sjv-mosquitto`) vyžaduje `export TRAEFIK_PROXY_ADDRESS="$(cat runtime/traefik-proxy-address)"` ze stacku |
| PostgreSQL na VPS neběží po `deploy.sh` | `deploy.sh` ho nespouští. Doložení 20. 12. 2026: testovací PostgreSQL je running a healthy mimo `deploy.sh`. Chybějící kontejner po samotném `deploy.sh` není chyba instalačního pořadí |
| Mosquitto po `deploy.sh` neběží | očekávané; nejdřív `init-mosquitto-dynsec.sh` + check, pak start s exportem `TRAEFIK_PROXY_ADDRESS` |
| Migrace | downgrade je odmítnutý. Produkční příkaz nasazení migrace není. Jednorázový izolovaný test je `app/backend/tests/isolated-schema-test.sh` (dočasný Python image + dočasné PostgreSQL) |
| Retence drží zámek | `COMMIT` po zámku procedura nezachytí a řádek protokolu neponechá. Na téže session `sjv_retention_release_lock` |
| Retence skončí uprostřed měsíce | hláška `retention step <krok> failed`. Řádek `failed` vznikne až voláním `sjv_retention_record_failure` |
| Přístup role | `permission denied` u `sjv_collector`, `sjv_api`, `sjv_worker` a `sjv_readonly` a u přímého volání interních funkcí včetně `sjv_retention_month_ok`. Přímý `INSERT` do `retention_log` rolí `sjv_maintenance` také |

Logy stdout kontejnerů jsou ovladač `json-file`. Soubory Traefiku jsou `/docker-data/infrastructure-sjv/traefik/logs/access.log` a `traefik.log`. Skripty na stdout píšou průběh a patičku. Tajné hodnoty tisknou jako `<hidden>` nebo je netisknou vůbec.

## Přehled skriptů

| Skript | Účel | Kdy spustit | Opakovatelnost |
| --- | --- | --- | --- |
| `scripts/init.sh` | adresáře a kopie stacku bez tajemství | první instalace a po změně souborů v Gitu | ano, existující `.env` nemění |
| `scripts/build-wmbusmeters.sh` | sestaví vlastní image z runtime contextu | po `init.sh`, před testem image | ano, existující image nemaže a službu nespouští |
| `scripts/test-wmbusmeters.sh` | jednorázová kontrola sestaveného image hostitelským `jq` | po úspěšném buildu image | ano, Compose službu nespouští |
| `scripts/update-env.sh` | vytvoří nebo doplní runtime `.env` | po testu image a po změně `.env.example` | ano, tajemství a uživatelské hodnoty nechá |
| `scripts/check-env.sh` | kontrola `.env` a práv, nic nezapisuje | před `deploy.sh` a kdykoli potom | ano |
| `scripts/create-dashboard-user.sh` | heslo dashboardu mimo Git | před publikací dashboardu | ano, ostatní účty nechá |
| `scripts/deploy.sh` | sítě, Traefik, CrowdSec a `sjv-backup` | první instalace těchto služeb a jejich aktualizace | ano, cizí sítě a kontejnery nemaže |
| `scripts/deploy.sh --render-only` | jen vykreslení, bez Dockeru | kontrola vykreslení, testovací režim | ano |
| `scripts/init-backup.sh` | prvotní založení současného vzdáleného repozitáře | po `deploy.sh`, před `post-deploy.sh` | ano, existující repozitář znovu nezakládá a plánovač nespouští |
| `scripts/post-deploy.sh` | registrace bouncer klíče | po `init-backup.sh`, když běží CrowdSec | ano, klíč netiskne |
| `scripts/init-mosquitto-dynsec.sh` | jednorázový Dynsec JSON (admin/collector/healthcheck) | po `deploy.sh`, před startem Mosquitta | ano (SKIP při validním JSON) |
| `scripts/check-mosquitto-dynsec.sh` | offline kontrola Dynsec JSON; `--expect-from-env` = usernames z `.env` | po init, před nebo bez brokeru | ano |
| `scripts/reload.sh` | totéž co `deploy.sh` | místo dalšího `deploy.sh` | ano |
| `scripts/rotate-traefik-logs.sh` | copytruncate `access.log` | ručně, dokud timer není nasazený | ano, prázdný soubor nerotuje |
| `scripts/install-decode-host.sh` | účty, skupiny, adresáře a společný zámek decode launcheru | až po `init.sh`, v Debian Incus kontejneru SJV | ano, existující účty nepřepisuje; jednotky nespouští a pin nevytváří |
| `scripts/install-decode-d5-systemd.sh` | nainstaluje D5 systemd jednotky a provede `daemon-reload` | až po kontrole, v Debian Incus kontejneru SJV | ano, jednotky nepovolí, nespustí a nerestartuje |
| `scripts/test.sh` | vývojové testy | vývoj, před změnou; na VPS s Dockerem | ano, produkční stack nemění. Debian 13: `python3`, `shellcheck`; recovery/ACK sweep/meter-key potřebují Docker |
| `scripts/shellcheck.sh` | ShellCheck skriptů | spolu s `test.sh`, nebo samostatně | ano, kód 3 doporučí `apt-get install shellcheck` |

`upgrade.sh`, `restore.sh` a `maintenance.sh` v této tabulce nejsou, protože v `scripts/` nejsou. `scripts/backup.sh` vytváří jen lokální přípravu a denní Restic snapshot nespouští.

## Hostitelský decode launcher

Tento krok není součástí první instalace stacku a nespouští produkční dekódování. Patří jen do Debian Incus kontejneru SJV. Fyzický NixOS hostitel se jím nemění.

`sudo ./scripts/install-decode-host.sh` vyžaduje root a existující `/docker-data/infrastructure-sjv`. Založí system účty bez hesla a bez přihlašovacího shellu:

| Účet nebo skupina | UID/GID | Doplňkové skupiny |
| --- | --- | --- |
| `sjv-decode-launcher` | 11001:11001 | `sjv-decode-pin`, `sjv-decode-helper`, `sjv-decode-worker` |
| `sjv-decode-offline` | 11002:11002 | `sjv-decode-candidate`, `sjv-decode-helper`, `sjv-decode-d5` |
| `sjv-decode-worker` | 11011:11011 | `sjv-decode-pin` |
| `sjv-decode-d5` | 11012:11012 | `sjv-decode-candidate` |
| `sjv-decode-pin` | GID 11021 | — |
| `sjv-decode-candidate` | GID 11022 | — |
| `sjv-decode-helper` | GID 11030 | — |

Adresáře: `decode-helper/` `root:11030` `750`, `decode/` `11001:11011` `750`, `decode-offline/` `11002:11012` `750`, `decode-pin/` `root:11021` `750`, `decode-candidate/` `root:11022` `750`, `decode-lock/` `root:11030` `750`. Soubor `decode-lock/concurrency.lock` je `root:11030` mód `0660`. Pin ani kandidátní Image ID skript nevytváří. `state/`, `secrets/` a Compose sítě nemění. Žádný účet nedává do skupiny `docker`.

Jednotky jsou `ops/systemd/sjv-decode-helper.service`, `sjv-decode-launcher.service` a `sjv-decode-launcher-offline.service`. Instalační skript je nekopíruje a `systemctl` nevolá. Operátor je nainstaluje až po kontrole. Pořadí spuštění: helper, potom produkční launcher. Offline jednotka se v běžném provozu nespouští. Helper běží jako root a jako jediný otevírá Docker Engine socket. Launchery běží pod svými účty a k `docker.sock` přístup nemají.

`ExecStart` používá `/incus-dir/git/Infrastructure-sjv/app`. `DEPLOY_ITEMS` `app/decode_launcher/` do stacku nekopíruje. Po změně kódu v checkoutu restartovat běžící jednotky. Po změně jednotky soubor znovu zkopírovat, `systemctl daemon-reload` a službu restartovat.

D5 jednotky `ops/systemd/sjv-decode-d5-url.service` a `ops/systemd/sjv-decode-d5.service` instaluje `sudo ./scripts/install-decode-d5-systemd.sh`. Skript je jen pro Debian Incus kontejner SJV, chce root, ověří oba zdrojové soubory, nainstaluje je jako `root:root` s módem `0644` a provede `systemctl daemon-reload`. Jednotky nepovolí, nespustí a nerestartuje. Zatím nainstalované nejsou.

Produkční pin zůstává prázdný, dokud neproběhne D2, D5 a samostatné schválení. Do té doby produkční launcher požadavek odmítne a produkční dekódování zůstane fail-closed.
