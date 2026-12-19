# Stav implementace podle oblastí

Kontrola E1 + R42: 2026-12-19 · historický checkout této kontroly `4142a85` (`corsor E1`). Aktuální HEAD pracovního stromu je `7d3527a` (`cursor`). Izolovaný test E1 z 19. 12. 2026 **prošel** na databázích `sjv` a `sjv_repeat`. Aktuální Alembic head je `0031_ingest_rejections_mqtt_delivery`.
Historická kontrola níže: 2026-12-16 (K4 MQTT/TLS veřejný endpoint) · tehdejší Git HEAD `5866387`.
Výchozí shrnutí: [project-state.md](project-state.md). Datový kontrakt: [data-contract.md](data-contract.md). R39 plán: [data-model-r39-implementation-plan.md](data-model-r39-implementation-plan.md). Prostředí: aktuální VPS `sjv-monitoring` je **testovací** ([R42](decisions.md)). Stavy: HOTOVO / OTESTOVÁNO / NASAZENO / PROVOZOVÁNO / ČÁSTEČNĚ / PŘIPRAVENO / PLÁNOVÁNO / BLOKOVÁNO / NEOVĚŘENO.
Pracovní postup: ChatGPT analyzuje, navrhuje změny a kontroluje výsledky. Cursor na notebooku upravuje zdrojové soubory a dokumentaci a testy nespouští. Notebook kontroluje diff a Git stav. Testy a integrační ověření se spouštějí na VPS. Commit a push až po kontrole a výslovném schválení.

## E2.2.6 — Migrace 0031 ingest_rejections MQTT delivery

| | |
| --- | --- |
| Stav | **HOTOVO · OVĚŘENO IZOLOVANÝMI TESTY** |
| Implementováno | `0031_ingest_rejections_mqtt_delivery` (`down_revision` `0030_ingest_raw_queue`); fail-closed preflight; unikátní index `uq_ingest_rejections_mqtt_delivery_sha256`; shodná definice v `sjv_db.metadata`; rozšíření `alembic_version.version_num` na `VARCHAR(64)` kvůli 36znakovému revision ID; izolované testy `ingest_rejections_migration_tests.py` |
| Chybí | Provozní a ověřený collector. Zdrojový kód collectoru je v E2.4.2-B/C a zůstává neověřený |
| Nemění se | MQTT envelope, topics, TX1/TX2, R7, R39, R41, R42, historická data |

## E2.4.2-B — MQTT collector

| | |
| --- | --- |
| Stav | **IMPLEMENTOVÁNO · TESTY PŘIPRAVENY · NEOVĚŘENO**. Implementační etapa E2.4.2-B sama testy nespouštěla |
| Implementováno | `paho-mqtt==2.2.0`; `sjv_collector` s `CallbackAPIVersion.VERSION2`, `manual_ack=True`, QoS 1, persistent session, pevným `client_id`, subscribe jen `sjv/v1/dev/+/telegrams`; omezená fronta; jedno DB spojení na workera; TX1/rejection COMMIT před `client.ack(mid, 1)`; TX2 přes existující orchestrátor; Application ACK se jen sestaví; R7 all-reject bez PUBACK; recovery před MQTT |
| Testy připravené | Unit `tests/test_collector.py`; izolované P1–P10 `tests/mqtt_collector_tests.py` + `tests/isolated-mqtt-collector-test.sh` proti disposable Mosquitto a PostgreSQL |
| Spuštění harnessu | Pozdější první běh `isolated-mqtt-collector-test.sh` na VPS skončil během Alembic migrace 0007. MQTT testy collectoru v tom běhu nedoběhly |
| Úspěšný průchod migrací | v tom běhu ne |
| Testy úspěšně ověřené | žádné |
| Chybí | Úspěšné provedení MQTT testů collectoru na VPS; Application ACK publish (E3); Compose collector není v `compose.yml` ani v `deploy.sh` |
| Nemění se | MQTT envelope, topics, Dynsec ACL, Mosquitto conf, TX1/TX2, R7, R39, R42, schéma DB |

## E2.4.2-C — Oprava MQTT collector

| | |
| --- | --- |
| Stav | **IMPLEMENTOVÁNO · TESTY PŘIPRAVENY · NEOVĚŘENO** |
| Implementováno | `rejection_is_durable()` ověřuje hash jen v UTC měsíci `received_at` a předchozím měsíci; SQL chyba ověření je FAIL_CLOSED bez PUBACK; workeři handshake před MQTT; MQTT ready až po SUBACK QoS 1; kontrola `subscribe()`; dohled workerů; SIGTERM zastaví příjem a nenechá nedokončený job s PUBACK. Izolovaný harness `tests/isolated-mqtt-collector-test.sh` při selhání vypíše kontejnery, log PostgreSQL, log Mosquitto a Docker síť ještě před jejich odstraněním. Migrace `0007_post.sql` vytváří pomocnou funkci `pg_temp.sjv_ensure_check()` přes `CREATE OR REPLACE FUNCTION` |
| Testy připravené | Rozšířené unit testy a izolované MQTT testy: starší partition, SQL verify, start bez DB workera, pád workera, subscribe/SUBACK, P2 pořadí COMMIT→PUBACK, P3 `build_client()`, plná fronta, SIGTERM, P10 souběh |
| Spuštění harnessu | První běh `app/backend/tests/isolated-mqtt-collector-test.sh` na VPS skončil během Alembic migrace 0007 chybou `DuplicateFunction` u `pg_temp.sjv_ensure_check()`. Funkce už existovala z migrace 0006 ve stejném databázovém sezení |
| Úspěšný průchod migrací | v tom běhu ne |
| MQTT testy collectoru | v tom běhu nedoběhly |
| Testy úspěšně ověřené | žádné. Oprava `CREATE OR REPLACE FUNCTION` v `0007_post.sql` je ve zdrojovém kódu; opakovaný běh na VPS zatím není doložen |
| Chybí | Opakovaný běh izolovaného MQTT testu na VPS po opravě migrace 0007; úspěšné provedení MQTT testů collectoru; Application ACK publish (E3) |
| Nemění se | MQTT envelope, topics, TX1/TX2, rejection writer, R7, R39, R41, R42, schéma DB |

## E2.3 — MQTT rejection writer

| | |
| --- | --- |
| Stav | **IMPLEMENTOVÁNO · TESTY PŘIPRAVENY · OPRAVA E2.3.9 NEOVĚŘENA**. Isolated běh skončil chybou čtení `pg_sequences.is_called`. Oprava čtení identity sekvence je ve zdrojovém kódu a v této etapě se znovu nespouštěla |
| Implementováno | `sjv_ingest.mqtt_rejection`: SHA-256 z `UTF-8(topic) \|\| 0x00 \|\| raw`; idempotentní zápis i bez identity; klasifikace `unparseable` / `auth_failed` / `endpoint_disabled` / `payload_too_large`; limity s `NULL` = bez limitu |
| Testy připravené | Isolated `mqtt_rejection_tests.py` jako `sjv_collector` odmítne cizí DB URL, uklidí i částečný setup a ověřuje SQLSTATE `42501` / `2200H` / `P0001` / `23505`. COMMIT test nejdřív potvrdí úspěšný INSERT bez deferred triggeru. Unit `test_orchestrator.py` ověřuje pořadí persist → výjimka bez TX1; to není DB integrace |
| Testy spuštěné | Isolated harness doběhl s chybou identity sequence (`pg_sequences.is_called`). Ověření E2.3 proto nebylo úspěšné. Oprava E2.3.9 čeká na ověření a v této etapě se znovu nespouštěla. Tato chyba není chyba migrace 0007 `DuplicateFunction` MQTT collector harnessu |
| Testy úspěšně ověřené | žádné; oprava E2.3.9 zůstává neověřená |
| Chybí | Ověření opravy E2.3.9 na VPS; CHECK pro nulu a záporné limity ve schématu není. Collector je oddělená etapa E2.4.2-B/C |
| Nemění se | MQTT envelope, topics, TX1/TX2, R7, ACK, PUBACK, R39, R41, R42 |

## E1 — Application ACK pro interní `crc_error`

| | |
| --- | --- |
| Stav | **HOTOVO · OTESTOVÁNO** (izolovaný test 19. 12. 2026 na `sjv` a `sjv_repeat`) |
| Implementováno | `sjv_ingest.ack` mapuje interní `crc_error` (receipt i R20 `keys.outcome`) na wire `invalid` před `_require_ack_status`. Interní stavy zůstávají `crc_error` |
| Ověřeno 19. 12. 2026 | CRC chyba interně zůstává `crc_error`. Application ACK vrací `invalid`. Opakované doručení je otestováno. Izolovaný test prošel na `sjv` i `sjv_repeat` |
| Statický audit 19. 12. 2026 | Historický audit po migraci 0030. Tehdy dohledatelné schéma 0001–0030 a TX1/TX2 knihovna. Sběrný řetězec jako celek **není** funkční. Tehdy chyběl collector ve zdrojovém kódu; ACK publish, worker, ověřená obnova a migrační obal zůstávají otevřené. K2 (`crc_error` shodí ACK dávky) je E1 uzavřené v kódu i izolovaném testu |
| Chybí | Ověřený a nasazený MQTT collector; ACK publish; provozní E2E. Collector je ve zdrojovém kódu E2.4.2-B/C a zůstává neověřený |
| Navazující | E2.4.2-B/C collector IMPLEMENTOVÁNO · TESTY PŘIPRAVENY · NEOVĚŘENO · E3 ACK publish **nezačaté** · E4 decode/odečty · E5 obnova · E6 PG/migrace · E7 maintenance · E8 epocha/recovery/close · E9 E2E |
| Nemění se | MQTT envelope, topic, `v`, ACK literály, SQL, migrace, firmware |

## 0. Domény a ochrana runtime konfigurace (R40 dodatek)

| | |
| --- | --- |
| Stav | HOTOVO · K4.1–K4.3 OTESTOVÁNO (DNS + Git + runtime render) |
| Pravidlo | V **šablonách / Compose / skriptech / app** nesmí být veřejné FQDN natvrdo. Jediný konfigurační zdroj: `SJV_DOMAIN` / `MQTT_HOSTNAME` v runtime `.env`. Provozní dokumentace smí uvádět aktuální veřejná jména. Veřejný hostname **není** totéž co označení prostředí |
| Aktuální veřejné `MQTT_HOSTNAME` | `sjv-mqtt.serveftp.org` → veřejná IP `45.83.105.123` na **testovacím** VPS `sjv-monitoring` (R42). Hostname se tímto zápisem nepřejmenovává. Historické `mqtt.sjv.serveftp.org` DynDNS nepodporovalo (vnořený hostname) a **již se nepřekládá**. Produkční hostname po budoucím přenosu není přiřazené |
| `.env.example` | `example.com` / `mqtt.example.com` — **beze změny** |
| Runtime `.env` (VPS) | K4.3: změněna **jen** `MQTT_HOSTNAME`; záloha `.env.bak.20261216-184718`; práva 600 `root:root` (obsah do docs nepatří) |
| Render Traefik | `deploy.sh --render-only` → HostSNI pro `sjv-mqtt.serveftp.org`; entrypoint TCP `:8883`; backend `sjv-mosquitto:1883` |
| Git | `b55db97` dokumentace hostname; `5866387` odstranění `--exclude='test-static.sh'` — test nesmí mít slepé místo; veřejný hostname musí zůstat parametrizovaný |
| Statická pojistka | veřejná zóna zakázána v config/code; výjimka docs/INSTALLATION/README; vlastní `test-static.sh` se **také** prohledává |
| Chybí | — (pro hostname/DNS/render) |
| Další krok | ESP / collector / E2E telegramy (ne součást K4 healthcheck) |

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
| Stav | HOTOVO · offline OTESTOVÁNO · VPS: Traefik **healthy** po K4.4 (restart jen `sjv-traefik`); MQTT TLS **OTESTOVÁNO** z `testovaci` |
| Implementováno | `compose/10-traefik.yml` (vč. host `8883`), `20-crowdsec.yml`, render v `lib/deploy/render.sh` (HTTP app + TCP MQTT), `post-deploy.sh`, rotace `rotate-traefik-logs.sh` |
| Ověřeno K4.4 | mount runtime `dynamic`; restart `sjv-traefik` → healthy; Mosquitto **nerestartováno**, zůstalo healthy; OpenSSL `sjv-mqtt.serveftp.org:8883` → TLS 1.3, CN `sjv-mqtt.serveftp.org`, Verification OK |
| Chybí | Nasazený systemd timer rotace logů (návrh v `ops/systemd/`) |
| Další krok | ESP / collector; provozní `cscli metrics` dle potřeby |
| Závislosti | DNS/HAProxy (E2–E3); DNAT 8883 na Traefik (E4 mimo repo) |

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
| Stav | R40 HOTOVO · K3 interní runtime HOTOVO · **K4.1–K4.5 veřejný MQTT/TLS + Dynsec (healthcheck) OTESTOVÁNO** · ESP / collector / E2E telegramy **NEOVĚŘENO** |
| Implementováno | **R40:** Traefik `:8883` TCP → `sjv-mosquitto:1883`; Mosquitto jen plain 1883 / `sjv-internal`. **Dynsec:** init/check tooling; runtime JSON z K3 |
| Bootstrap klienti | admin / collector / healthcheck; role `esp-device` bez ESP klientů |
| ESP účty | Model: 1 účet = `devices.code`; **tooling chybí**; K4 je **neověřilo** |
| Ověřeno K3 (VPS) | Dynsec JSON 640; Mosquitto 2.1.2 healthy; interní `1883`; pluginy OK |
| Ověřeno K4.5 (`testovaci` → veřejný endpoint) | Účet `sjv-healthcheck`: CONNECT accepted; SUBSCRIBE `$SYS/broker/version` accepted; zpráva `mosquitto version 2.1.2`; PASS. Negativní MQTT 5: SUBSCRIBE `sjv/v1/dev/+/telegrams` → SUBACK `0x87`; PUBLISH `sjv/security-test/healthcheck-deny-probe` → PUBACK `0x87`; obojí Not authorized / PASS |
| Neověřeno | ESP32 přes veřejnou doménu; autentizace jednotlivých ESP; provozní ESP Dynsec ACL; ingest skutečných telegramů; collector + ACK; E2E rádio → DB |
| Instalace | Holý compose start Mosquitta vyžaduje export `TRAEFIK_PROXY_ADDRESS` (viz operations) |
| Chybí | ESP provisioning; collector Compose; E2E |
| Nahrazeno | TLS v Mosquittu, `cert-sync.sh`, PEM, HTTP `mqtt-cert.yml` |
| Další krok | Etapa F collector / ESP provisioning / E2E (po PG dle priority) |
| Závislosti | Traefik LE; `MQTT_HOSTNAME`; Dynsec runtime; DNAT `:8883` |

## 6. MQTT collector

| | |
| --- | --- |
| Stav | **E2.4.2-B IMPLEMENTOVÁNO · TESTY PŘIPRAVENY · NEOVĚŘENO** · **E2.4.2-C IMPLEMENTOVÁNO · TESTY PŘIPRAVENY · NEOVĚŘENO** · E3 ACK publish **nezačaté** |
| Implementováno | `app/backend/sjv_collector` volá existující `sjv_ingest` orchestrátor. E2.4.2-B je počáteční implementace collectoru. E2.4.2-C zpřesňuje rejection durability, worker handshake, SUBACK a shutdown. Image `app/collector/Dockerfile` a `compose/60-collector.yml` jsou připravené. `compose.yml` collector neincluduje a `deploy.sh` ho nespouští |
| Chybí | Úspěšné provedení izolovaných MQTT testů na VPS po opravě migrace 0007; publish Application ACK; provozní E2E; epoch wait; ostatní uplink topics. E2.3 writer má samostatný výsledek: chyba `pg_sequences.is_called`, oprava E2.3.9 neověřená |
| Další krok | Opakovat `app/backend/tests/isolated-mqtt-collector-test.sh` na VPS po opravě migrace 0007. MQTT testy ověřovat až po úspěšném průchodu migrací. Při selhání nejdřív analyzovat diagnostický výstup. Collector nesmí duplikovat `sjv_ingest`. Sběrný řetězec tím ještě není hotový |
| Závislosti | Mosquitto, PostgreSQL, datový kontrakt; E1 mapování HOTOVO · OTESTOVÁNO |

## 7. Ingest knihovna a datový kontrakt

| | |
| --- | --- |
| Stav | HOTOVO · OTESTOVÁNO (knihovna TX1/TX2 + E1 ACK mapování; izolovaný test 19. 12. 2026 na `sjv` a `sjv_repeat`) · historické unit/static 2026-12-03 · head kódu `0031_ingest_rejections_mqtt_delivery` (0031 HOTOVO · OVĚŘENO IZOLOVANÝMI TESTY) · E2.3 writer IMPLEMENTOVÁNO · TESTY PŘIPRAVENY · OPRAVA E2.3.9 NEOVĚŘENA |
| Implementováno | `app/backend/sjv_ingest/*` (contract, trusted_esp, evaluator, telegram persist, recovery, ack, ack_loader, ack_sweep, mqtt_rejection, …). TX2 po CRC zapisuje `raw_telegrams` / `decode_queue` / keeper. Vadný CRC ukládá `crc_error` bez těchto řádků. ACK posílá `invalid`. MQTT pre-TX1 rejection writer je v knihovně |
| Soubory | `app/backend/tests/test_application_ack.py`, `ingest_raw_queue_tests.py`, další IT suites v `app/backend/tests/` |
| Chybí | Ověřený proces collectoru a API; ACK publish; decode worker. Collector je ve zdrojovém kódu a zůstává neověřený. Celý sběrný řetězec není funkční |
| Další krok | Opakovat izolované MQTT testy collectoru na VPS. Neměnit envelope/topic bez [decisions.md](decisions.md) |
| Závislosti | PostgreSQL schema 0001–0031 (0031 HOTOVO · OVĚŘENO IZOLOVANÝMI TESTY) |

## 8. Normalizace a ukládání odečtů

| | |
| --- | --- |
| Stav | ČÁSTEČNĚ · M1–M3 + R31 schema HOTOVO v kódu · writer enqueue PLÁNOVÁNO |
| Implementováno | Alembic **0017** je dílčí historický stav etapy R31 schema, ne aktuální Alembic head; aktuální head zdrojového řetězce je `0031_ingest_rejections_mqtt_delivery`. Dále: readings/provenience; daily + trigger; fronta + enqueue; `raw_telegram_daily`; **M3** close; **R31** instalace/výměny/ověření |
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
| Implementováno | `scripts/test.sh`, `shellcheck.sh`, `isolated-schema-test.sh`, `isolated-mqtt-collector-test.sh`, dynsec/backup fixtures |
| Spuštění | Integrační ověření běží na VPS. Cursor testy nespouští. Technicky: `./scripts/test.sh` nebo `--static`; IT: `./app/backend/tests/isolated-schema-test.sh`; MQTT: `./app/backend/tests/isolated-mqtt-collector-test.sh` |
| Pokrytí | Statika, env, deploy render, dynsec, backup logika, ingest unit/IT, připravené MQTT collector testy |
| Nepokryto | Live Traefik ACME, provozní Mosquitto E2E, ESP HW, rest-server E2E, CI. E1 ACK je izolovaně otestované; collector a ACK publish ne |
| Poslední výsledek | 2026-12-19: E1 izolovaný test PASS na `sjv` a `sjv_repeat`. E2.3 isolated běh skončil chybou `pg_sequences.is_called`; oprava E2.3.9 čeká na ověření. První VPS běh izolovaného MQTT harnessu skončil při migraci 0007 chybou `DuplicateFunction`; MQTT testy collectoru nedoběhly. Oprava `CREATE OR REPLACE FUNCTION` v 0007 čeká na opakovaný běh na VPS. Historický 2026-12-03: static 998/0/6; izolovaný schema IT head 0018: viz session-log / report Etapy B |
| Další krok | Po schválení R31: commit; produkční migrace až po startu PG |
| Závislosti | Host `python3`, `shellcheck`; IT potřebuje Docker CLI + daemon |
