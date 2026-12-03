# Stav implementace podle oblastí

Kontrola: 2026-12-03 · poslední commit `867b17a` (M2) · pracovní strom M3 `0011_meter_daily_close` (necommitnuto).
Výchozí shrnutí: [project-state.md](project-state.md). Datový kontrakt: [data-contract.md](data-contract.md). R39 plán: [data-model-r39-implementation-plan.md](data-model-r39-implementation-plan.md). Stavy: HOTOVO / OTESTOVÁNO / NASAZENO / PROVOZOVÁNO / ČÁSTEČNĚ / PŘIPRAVENO / PLÁNOVÁNO / BLOKOVÁNO / NEOVĚŘENO.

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
| Implementováno | `compose/10-traefik.yml`, `20-crowdsec.yml`, render v `lib/deploy/render.sh`, `post-deploy.sh`, rotace `rotate-traefik-logs.sh` |
| Otestováno | `test.sh` Traefik/CrowdSec sekce |
| Chybí | Nasazený systemd timer rotace logů (jen návrh v `ops/systemd/`) |
| Další krok | Provozní kontrola `cscli metrics` / ACME dle INSTALLATION |
| Závislosti | DNS/HAProxy (E2–E3) |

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
| Stav | PŘIPRAVENO · dynsec tooling HOTOVO/OTESTOVÁNO offline |
| Implementováno | `compose/50-mosquitto.yml`, `configs/mosquitto/mosquitto.conf`, `init-mosquitto-dynsec.sh`, `check-mosquitto-dynsec.sh`, `lib/mosquitto/*` |
| Otestováno | Dynsec contract + bootstrap v `test.sh` |
| Chybí | PEM preflight, start brokeru, cert-sync skript v provozu |
| Další krok | Po dynsec JSON + certs: ruční `compose up sjv-mosquitto` (ne přes současný deploy) |
| Závislosti | `MOSQUITTO_IMAGE` pin; účty v `.env` |

## 6. MQTT collector

| | |
| --- | --- |
| Stav | PLÁNOVÁNO |
| Implementováno | Návrh v architecture / data-ingestion; žádný `app/collector/` |
| Chybí | Služba, Compose, runtime |
| Další krok | Až po běžícím brokeru + ingest API/worker kontraktu |
| Závislosti | Mosquitto, PostgreSQL, datový kontrakt |

## 7. Ingest knihovna a datový kontrakt

| | |
| --- | --- |
| Stav | HOTOVO (knihovna) · OTESTOVÁNO (unit/static) · izolovaný IT na head 0011: NEOVĚŘENO (bez Dockeru) |
| Implementováno | `app/backend/sjv_ingest/*` (contract, trusted_esp, evaluator, recovery, ack_sweep, …) |
| Soubory | `app/backend/tests/test_ingest_contract.py`, IT suites v `app/backend/tests/` |
| Chybí | Produkční proces, který kontrakt volá (collector/API) |
| Další krok | Spustit `isolated-schema-test.sh` s Dockerem; neměnit envelope/topic bez [decisions.md](decisions.md) |
| Závislosti | PostgreSQL schema 0001–0011 |

## 8. Normalizace a ukládání odečtů

| | |
| --- | --- |
| Stav | ČÁSTEČNĚ · M1/M1b/M2/M3 HOTOVO v kódu · M3 PG IT NEOVĚŘENO · writer enqueue PLÁNOVÁNO |
| Implementováno | Alembic **0011**; readings/provenience; daily + trigger; fronta + enqueue; `raw_telegram_daily`; **M3** close + claim/complete/fail + process (Q11 A); 24m retenční procedura |
| Chybí | Worker dekodéru; AES v provozu; writer reading+enqueue; **M4** 36m retence keepra; hodinová historie záměrně **není** cílem |
| Další krok | Izolovaný PG IT na 0011; pak writer hook; M4 |
| Závislosti | `sjv_keys`, app-kek; plán [data-model-r39-implementation-plan.md](data-model-r39-implementation-plan.md); Q11 A |
| Retence telegramů | Vrstva A `raw_telegrams` = 24m (beze změny); vrstva B keeper tabulka M2 ano, 36m procedura = M4 |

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
| Stav | ČÁSTEČNĚ (schema + `sjv_keys`) |
| Implementováno | Tabulky/migrace, šifrování AES klíče měřidla (`meter_key.py`), `create-app-kek.sh` |
| Otestováno | `test_meter_keys.py` |
| Chybí | Admin API PUT klíče, UI |
| Další krok | Po backendu |
| Závislosti | app-kek soubor |

## 13. ESP32 firmware

| | |
| --- | --- |
| Stav | PLÁNOVÁNO |
| Implementováno | Docs: `firmware-design.md`, `receiver-implementation.md` |
| Chybí | Zdrojový kód firmwaru |
| Další krok | Po stabilním MQTT kontraktu na brokeru |
| Závislosti | Hardware T-ETH-Elite, wM-Bus |

## 14. Wireless M-Bus a CC1101

| | |
| --- | --- |
| Stav | PLÁNOVÁNO (868 MHz v návrhu) |
| Implementováno | Dokumentace; backend očekává původní telegramy |
| Chybí | Firmware + RF stack |
| Další krok | Součást ESP implementace |
| Závislosti | ESP32 |

## 15. LTE záložní připojení

| | |
| --- | --- |
| Stav | PLÁNOVÁNO |
| Implementováno | Návrh ve firmware docs (Ethernet primární, LTE záloha, fronta) |
| Chybí | Kód a provozní ověření |
| Další krok | Po základní ESP konektivitě |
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
| Poslední výsledek | 2026-12-03: static 998/0/6; izolovaný schema IT NEOVĚŘENO (bez Dockeru) — viz project-state |
| Další krok | Spustit izolovaný PG IT; volitelně CI bez secretů |
| Závislosti | Host `python3`, `shellcheck`; IT potřebuje Docker CLI + daemon |
