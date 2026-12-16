# Stav implementace podle oblastí

Kontrola: 2026-12-16 (MQTT hostname `sjv-mqtt.serveftp.org`) · Git HEAD `97be8de` (K3 docs) + necommitnutá změna hostname.
Výchozí shrnutí: [project-state.md](project-state.md). Datový kontrakt: [data-contract.md](data-contract.md). R39 plán: [data-model-r39-implementation-plan.md](data-model-r39-implementation-plan.md). Stavy: HOTOVO / OTESTOVÁNO / NASAZENO / PROVOZOVÁNO / ČÁSTEČNĚ / PŘIPRAVENO / PLÁNOVÁNO / BLOKOVÁNO / NEOVĚŘENO.

## 0. Domény a ochrana runtime konfigurace (R40 dodatek)

| | |
| --- | --- |
| Stav | HOTOVO · oficiální MQTT hostname zdokumentován 16. 12. 2026 |
| Pravidlo | V **šablonách / Compose / skriptech / app** nesmí být produkční FQDN. Jediný konfigurační zdroj: `SJV_DOMAIN` / `MQTT_HOSTNAME` v runtime `.env`. Provozní dokumentace smí uvádět oficiální hodnoty |
| Oficiální `MQTT_HOSTNAME` | `sjv-mqtt.serveftp.org` (nahrazuje plánované `mqtt.sjv.serveftp.org` — DynDNS nepodporuje vnořený hostname; DNS A ověřeno z notebooku na stejnou IP jako `sjv.serveftp.org`) |
| `.env.example` | `example.com` / `mqtt.example.com` (dokumentační; `check-env` je v produkci odmítne) — **beze změny** |
| Runtime `.env` | Ignorován Gitem; tuto etapu **neměníme** (správce doplní novou hodnotu na VPS + render Traefik) |
| Render Traefik | `render_app` / `render_mqtt_tcp` berou výhradně `RUNTIME_ENV[SJV_DOMAIN]` a `RUNTIME_ENV[MQTT_HOSTNAME]` → `HostSNI` + LE |
| Audit 2026-12-15 | `git grep` 0 hitů produkční zóny v celém tree (tehdy) |
| Audit 2026-12-16 | `mqtt.sjv.serveftp.org` v Gitu **0** výskytů (nikdy nebylo v tracked souborech); nový FQDN jen v docs/INSTALLATION |
| Statická pojistka | `test-static.sh`: produkční zóna zakázána v config/code; docs/INSTALLATION/README výjimka |
| Chybí | Aktualizace runtime `.env` na VPS + `deploy.sh`/`reload.sh` (render `mqtt.yml`); veřejné MQTT/TLS E2E |
| Další krok | Správce: `MQTT_HOSTNAME=sjv-mqtt.serveftp.org` v runtime `.env` → render Traefik |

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
| Implementováno | `compose.yml` + fragmenty 00–50; `scripts/lib/deploy/docker.sh` |
| Otestováno | Offline plán sítí; `docker compose config` jen pokud je CLI |
| Chybí | CI build image; automatický start PG/Mosquitto |
| Další krok | Neměnit `include:` bez aktualizace dokumentace |
| Závislosti | Docker Compose na hostiteli `sjv-monitoring` |

## 3. Traefik a CrowdSec

| | |
| --- | --- |
| Stav | HOTOVO · OTESTOVÁNO (offline) · VPS PROVOZOVÁNO: NEOVĚŘENO zde |
| Implementováno | `compose/10-traefik.yml` (vč. host `8883`), `20-crowdsec.yml`, render v `lib/deploy/render.sh` (HTTP app + TCP MQTT), `post-deploy.sh`, rotace `rotate-traefik-logs.sh` |
| Otestováno | `test.sh` Traefik/CrowdSec/MQTT render sekce |
| Chybí | Nasazený systemd timer rotace logů (jen návrh v `ops/systemd/`); provozní ACME + MQTT TLS |
| Další krok | Provozní kontrola `cscli metrics` / ACME / MQTT SNI dle INSTALLATION |
| Závislosti | DNS/HAProxy (E2–E3); DNAT 8883 na Traefik v kontejneru (E4 mimo repo) |

## 4. PostgreSQL

| | |
| --- | --- |
| Stav | PŘIPRAVENO (image/Compose/init SQL) · neběží z deploy |
| Implementováno | `postgresql/Dockerfile` (PG 19.0 + pgBackRest 2.60.1), `compose/40-postgresql.yml`, role init, checks SQL |
| Otestováno | Historicky izolovaná záloha/obnova 20. 11. 2026; schema IT přes dočasný oficiální postgres image |
| Chybí | Produkční start, stanza-create v provozu, `restore.sh` |
| Další krok | Explicitní postup startu služby + migrace (až po zálohách) |
| Závislosti | Volné `sjv-internal`; hesla v runtime `.env` |

## 5. MQTT broker a zabezpečení

| | |
| --- | --- |
| Stav | R40 Compose/render HOTOVO · Dynsec tooling HOTOVO / offline OTESTOVÁNO · **runtime JSON ANO** (16. 12. 2026 VPS) · **broker start ANO** (`healthy`) · **veřejný MQTT/TLS / ESP / collector** NEOVĚŘENO · historický K3 preflight na ntbLenovo FAIL (bez Dockeru) |
| Implementováno | **R40:** Traefik `:8883` TCP → `sjv-mosquitto:1883`; Mosquitto jen plain 1883 / `sjv-internal` (bez PEM). **Dynsec:** `init-mosquitto-dynsec.sh` (exclusive create 640; SKIP při validním JSON), `check-mosquitto-dynsec.sh`, `lib/mosquitto/{dynsec_bootstrap,assemble,validate}` |
| Bootstrap klienti | Pouze admin / collector / healthcheck z runtime `.env` (hashe `$7$` přes pinned image). Role `esp-device` s `%u` ACL **bez** ESP klientů |
| ESP účty | Model: 1 účet = `devices.code`, individuální disable/remove; **tooling chybí**; bootstrap je **nevytváří** |
| Ověřeno 16. 12. 2026 (VPS) | init → JSON 640 exclusive create; `check-mosquitto-dynsec.sh` PASS (v provozním hlášení bez doložených argv; doporučený postup viz operations); Mosquitto 2.1.2; `sjv-mosquitto` healthy; Dynsec + SQLite persistence pluginy načteny; healthcheck účet opakovaně OK; listener `1883`; IPs v `sjv-internal`: Mosquitto `172.21.0.4`, Traefik `172.21.0.3`, CrowdSec `172.21.0.2` (pozorování, ne pevný kontrakt) |
| Neověřeno | Veřejné MQTT/TLS; DNS a certifikát pro MQTT hostname; ESP připojení; collector |
| Instalace | Holý `docker compose up -d sjv-mosquitto` vyžaduje `export TRAEFIK_PROXY_ADDRESS` z `runtime/traefik-proxy-address` (viz [INSTALLATION.md](../INSTALLATION.md), [operations.md](operations.md)) |
| Chybí | ESP provisioning skript/API; provozní E2E přes Traefik `:8883`; wrapper startu Mosquitta v `scripts/` (zatím dokumentovaný ruční export) |
| Nahrazeno | TLS v Mosquittu, `cert-sync.sh`, PEM v `mosquitto/certs`, HTTP `mqtt-cert.yml` |
| Další krok | Veřejný MQTT/TLS + DNS/cert; ESP účty; collector (Etapa F) |
| Závislosti | Traefik s LE (nebo local); `MOSQUITTO_IMAGE` pin; MQTT účty v runtime `.env`; existující `runtime/traefik-proxy-address` po `deploy.sh` |

## 6. MQTT collector

| | |
| --- | --- |
| Stav | PLÁNOVÁNO |
| Implementováno | Návrh v architecture / data-ingestion; knihovna `sjv_ingest/*`; žádný `app/collector/` |
| Chybí | Služba, Compose, runtime TLS klient, publish aplikačního ACK |
| Další krok | Etapa F po Mosquitto (E) a PG (C); nesmí duplikovat `sjv_ingest` |
| Závislosti | Mosquitto, PostgreSQL, datový kontrakt |

## 7. Ingest knihovna a datový kontrakt

| | |
| --- | --- |
| Stav | HOTOVO (knihovna) · OTESTOVÁNO (unit/static 2026-12-03) · izolovaný IT na head 0018: viz session-log |
| Implementováno | `app/backend/sjv_ingest/*` (contract, trusted_esp, evaluator, recovery, ack_sweep, …) |
| Soubory | `app/backend/tests/test_ingest_contract.py`, IT suites v `app/backend/tests/` |
| Chybí | Produkční proces, který kontrakt volá (collector/API); evaluator zatím **nezapisuje** `raw_telegrams` |
| Další krok | Neměnit envelope/topic bez [decisions.md](decisions.md); ingest kontrakt beze změny po R31 |
| Závislosti | PostgreSQL schema 0001–0017 |

## 8. Normalizace a ukládání odečtů

| | |
| --- | --- |
| Stav | ČÁSTEČNĚ · M1–M3 + R31 schema HOTOVO v kódu · writer enqueue PLÁNOVÁNO |
| Implementováno | Alembic **0017**; readings/provenience; daily + trigger; fronta + enqueue; `raw_telegram_daily`; **M3** close; **R31** instalace/výměny/ověření |
| Chybí | Worker dekodéru; AES v provozu; writer reading+enqueue; **M4** 36m retence keepra; hodinová historie záměrně **není** cílem |
| Další krok | Schválení R31 modelu → import CLI (Etapa D); writer hook; M4 (Etapa I) |
| Závislosti | `sjv_keys`, app-kek; plán [data-model-r39-implementation-plan.md](data-model-r39-implementation-plan.md); Q11 A; R31 |
| Retence telegramů | **Schválené R39:** poslední telegram dne / **36 měsíců** (+ keeper). **SQL dnes:** unikáty `raw_telegrams` stále 24m (`sjv_retain_ingest_month`) — nesoulad; M2 keeper tabulka ano; 36m procedura = **M4**. R31 migrace 0012–0018 retenci **nemění**. Odečty, denní historie, instalace/výměny/ověření = trvale |

## 9. Backend API

| | |
| --- | --- |
| Stav | PLÁNOVÁNO |
| Implementováno | Žádný FastAPI/HTTP server v `app/backend` |
| Chybí | Compose služba, routy Traefik už mají stub cíle |
| Další krok | Až po DB + autentizaci dle plánu |
| Závislosti | PostgreSQL, secrets |

## 10. Webové rozhraní

| | |
| --- | --- |
| Stav | PLÁNOVÁNO |
| Implementováno | Traefik route šablony; žádný `app/frontend/` |
| Chybí | React/nginx image |
| Další krok | Po API |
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
| Stav | ČÁSTEČNĚ (R31 schema + `sjv_keys`; import CLI nezačato; centrální radio filtr v orchestrátoru) |
| Implementováno | `meters` / `meter_external_ids` / `sjv_keys`; R31 instalace/výměny; `meter_ingress_filter` + orchestrátor pre-TX1 + TX1 `FOR SHARE`; REJECT→ACK `unknown_meter`; `wmbus_crc` gate před raw; fail-closed |
| Otestováno | `test_meter_keys.py`; `r31_meter_registry_tests.py` (izolovaný PG) |
| Chybí | Bezpečný offline/import CLI (výrobní čísla + AES vodoměrů); Admin API PUT klíče / výměny; UI |
| Další krok | Po schválení DB modelu: Etapa D — importní formát bez plaintext AES v Gitu; teplo bez klíče |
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
| Další krok | První reálné odečty přes T3S3 → MQTT → collector (Etapa G) |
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
| Stav | HOTOVO (repo implementace) · OTESTOVÁNO offline · VPS denní běh SELHAL (report) · vzdálený PC NEOVĚŘENO |
| Implementováno | `scripts/backup.sh`, `backup/sjv-backup.sh`, `compose/30-backup.yml`, `init-backup.sh`, pgBackRest v PG image |
| Umístění A (VPS) | `/docker-data/backups/infrastructure-sjv` — layout/kód ano; provozní úspěch ne |
| Umístění B (PC) | Návrh `domaPcServer` + rest-server (E5/E6); klientské proměnné ano; živý přenos/obnova neověřeny |
| Denní Restic zdroje | `/backup/pgbackrest` + `/backup/preparations/<id>` (ne kořenové `dumps`/`files`) |
| WAL Restic | `/backup/pgbackrest/archive`; skip při prázdném archivu |
| Obnova | Izolovaný pgBackRest postup v operations; produkční `restore.sh` chybí |
| Chybí | Úspěšná provozní denní záloha; restorable na VPS; dynsec v preparations; doložené PC IP/porty |
| Další krok | [troubleshooting.md](troubleshooting.md#restic-daily-zero-files) — nejdřív příprava/`current` a čitelnost |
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
| Implementováno | `scripts/test.sh`, `shellcheck.sh`, `isolated-schema-test.sh`, dynsec/backup fixtures |
| Spuštění | `./scripts/test.sh` nebo `--static`; IT: `./app/backend/tests/isolated-schema-test.sh` |
| Pokrytí | Statika, env, deploy render, dynsec, backup logika, ingest unit/IT |
| Nepokryto | Live Traefik ACME, produkční Mosquitto, ESP HW, rest-server E2E, CI |
| Poslední výsledek | 2026-12-03: static 998/0/6; izolovaný schema IT head 0018: viz session-log / report Etapy B |
| Další krok | Po schválení R31: commit; produkční migrace až po startu PG |
| Závislosti | Host `python3`, `shellcheck`; IT potřebuje Docker CLI + daemon |
