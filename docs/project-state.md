# Stav projektu Infrastructure-sjv

**Výchozí bod pro každou novou práci.** Datum kontroly: 2026-12-03.
Git commit tohoto checkoutu (poslední commitnutý): `867b17a9ce334751408c0da91fb66ba46b8f511d` (M2). **Pracovní strom** obsahuje necommitnuté M3 (`0011_meter_daily_close`) + docs Q11/M3.
Poslední reportovaný VPS checkout (2. 12. 2026): `952da4e` (`oprava`) — provozní tvrzení z reportu zůstávají **NEOVĚŘENO** tímto checkoutem.

Související: [data-contract.md](data-contract.md) · [implementation-status.md](implementation-status.md) · [next-steps.md](next-steps.md) · [data-model-r39-implementation-plan.md](data-model-r39-implementation-plan.md) · [operations.md](operations.md) · [troubleshooting.md](troubleshooting.md) · [session-log.md](session-log.md) · [INSTALLATION.md](../INSTALLATION.md) · [decisions.md](decisions.md)

## Účel

Informační systém SJV: sběr Wireless M-Bus odečtů (ESP32 a další koncentrátory), dlouhodobé uložení v PostgreSQL, aplikace pro členy a správu, zálohy. Stack běží jako Docker Compose v Incus kontejneru `sjv-monitoring` s daty na `/docker-data`.

## Aktuální fáze

**B2** — v repozitáři existuje implementace lokální přípravy záloh (`scripts/backup.sh`) a trvalého Restic plánovače (`sjv-backup`).
To **neznamená** provozně dokončené zálohování:

- úspěšný provozní denní Restic běh na VPS **není ověřen** (report 2. 12. 2026: selhání, 0 souborů);
- obnovitelnost produkční zálohy na VPS **není ověřena**.

**B1b** = historický Traefik/CrowdSec základ (jen historie, ne popis „teď“).

Cílová databáze: **PostgreSQL 19.0** (R33). Rozhodnutí č. 1 (PostgreSQL 18.x) je historický záznam; data na 18 nevznikla.
Alembic head v kódu (pracovní strom): **`0011_meter_daily_close`** (řetěz `0001`…`0011`).

**R39 (závazné):** data jsou nejcennější aktivum; PostgreSQL = dlouhodobý zdroj pravdy nezávislý na transportu/UI; denní historie pro web (poslední platná / převzatá, bez hodin); původní wM-Bus telegramy (**platné:** poslední za den / **36 měsíců**; vrstva A `raw_telegrams` zůstává 24m unikátů — 36m retence keepra je M4). Dvě záložní umístění (VPS + PC rest-server).
Trvalá reference: [data-contract.md](data-contract.md) · rozhodnutí: [decisions.md](decisions.md) · implementační plán: [data-model-r39-implementation-plan.md](data-model-r39-implementation-plan.md).

### R39 schema etapy (kód)

| Etapa | Stav | Důkaz |
| --- | --- | --- |
| **M1** `meter_daily_values` + integritní trigger (0008) | HOTOVO v kódu | migrace + IT suite v repo |
| **M1b** fronta + enqueue (0009); Q12 strategie B | HOTOVO v kódu | migrace + IT souběhu v repo |
| **M2** `raw_telegram_daily` (0010) | HOTOVO v kódu · commit `867b17a` | migrace + IT v repo |
| **Q11** COMMIT per meter (varianta A) | **schváleno** 2026-12-03 | [decisions.md](decisions.md) |
| **M3** `sjv_close_meter_day` + queue consumer (0011) | **HOTOVO v kódu** (necommitnuto) | migrace + `meter_daily_close_tests.py` |
| **Kompletní izolované PG IT M1–M3** (head 0011) | **NEOVĚŘENO** | Docker CLI/daemon chybí; static 998/0/6 + `git diff --check` OK |
| **M3** předimplementační revize | HOTOVO | 2026-12-03 |
| Writer reading→enqueue | **nezačato** (mimo M3) | — |
| **M4** 36m retence keepra | nezačata | — |

## Architektura (stručně)

- Čtyři Docker sítě: `sjv-proxy`, `sjv-internal`, `sjv-mqtt`, `sjv-egress`.
- Edge: Traefik (file provider, bez `docker.sock`) + CrowdSec.
- Data: PostgreSQL 19.0 + pgBackRest 2.60.1 — Compose ano; **`deploy.sh` nespouští**.
- MQTT: Mosquitto 2.1.2 Alpine — Compose + conf + dynsec tooling; **`deploy.sh` nespouští**.
- Záloha A (VPS): `/docker-data/backups/infrastructure-sjv` — příprava + pgBackRest.
  Záloha B (PC): Restic → `rest-server` na `domaPcServer` (návrh E5/E6).
  **Snapshot ≠ úspěšná záloha; obnova na VPS/PC neověřena.**
- Aplikace: zdroj `app/backend` (ingest, klíče, Alembic); **žádný** produkční backend/collector/web Compose.

Detail: [architecture.md](architecture.md).

## Pravidla pro pokračování práce

1. Před změnou ověř Git stav (`git status`, `git log -1`) a otevři relevantní zdrojové soubory — ne jen dokumentaci.
2. Při pokračování rozpracovaného úkolu načti související záznam v [session-log.md](session-log.md) a znovu ověř aktuální zdrojové soubory v checkoutu.
3. **Před návrhem nebo změnou hardware, firmware, transportu, backendu, databáze či webového rozhraní načti [data-contract.md](data-contract.md) a ověř, že změna zachovává společný datový kontrakt a dlouhodobou použitelnost historických dat.** Změna kontraktu vyžaduje výslovné architektonické rozhodnutí a aktualizaci související dokumentace.
4. Nezaměňuj plánovanou funkčnost za implementovanou; Compose definice ≠ běžící služba; B2 ≠ ověřený provozní denní Restic.
5. Uváděj skutečné výsledky testů včetně **data**, příkazu a rozsahu (passed/failed/skipped).
6. Po významném úkolu aktualizuj `project-state.md`, `implementation-status.md` a `session-log.md`.
7. Neprováděj změny produkční infrastruktury (VPS, `/docker-data`, živé kontejnery) bez výslovného zadání.
8. Zachovávej [decisions.md](decisions.md) a [data-contract.md](data-contract.md); změny kontraktu jen se zápisem rozhodnutí.
9. Stavy **HOTOVO / OTESTOVÁNO / NASAZENO / PROVOZOVÁNO** používej jen s důkazem; jinak **NEOVĚŘENO** nebo nižší stav.
10. Po každé nové Alembic migraci nebo změně PG pinu ověř, že dokumentace uvádí stejný head a PG 19 (R33) — viz trvalé pravidlo u dokončeného K3 v [next-steps.md](next-steps.md).

## Stav komponent (souhrn)

| Komponenta | Stav | Důkaz / poznámka |
| --- | --- | --- |
| Traefik + CrowdSec (kód, Compose, skripty) | HOTOVO | Soubory v repo |
| Traefik + CrowdSec (offline testy) | OTESTOVÁNO | `test.sh` 2026-12-02 |
| Traefik + CrowdSec + `sjv-backup` na VPS | NEOVĚŘENO | Report 2. 12. tvrdí běh; tento audit neověřil |
| `deploy.sh` start seznam | HOTOVO | Kód: `up -d traefik crowdsec sjv-backup` |
| `sjv-backup` image + plánovač (kód) | HOTOVO | `backup/`, Compose |
| `sjv-backup` offline logika | OTESTOVÁNO | `test.sh` backup sekce 2026-12-02 |
| Denní Restic na VPS (umístění A→B) | NEOVĚŘENO / report SELHÁNÍ | 0 souborů; viz troubleshooting |
| Lokální backup strom VPS | PŘIPRAVENO (layout/kód) | Cesta doložena; provozní úspěch ne |
| Vzdálený rest-server na PC | PŘIPRAVENO (návrh E5/E6) · provoz NEOVĚŘENO | LAN IP/porty k doplnění |
| Obnova ze zálohy (VPS i PC) | NEOVĚŘENO provozně | Izolovaný pgBackRest 20. 11. 2026 mimo produkci |
| Denní historie M1/M1b/M3 (R39) | HOTOVO v kódu | close + consumer 0011; writer enqueue mimo M3 |
| Denní telegram keeper schema M2 | HOTOVO v kódu | `raw_telegram_daily`; výběr keepra + 36m retence = M4 |
| Retence telegramů R39 (36m keeper) | ČÁSTEČNĚ | M2 tabulka ano; 36m procedura = M4; `raw_telegrams` stále 24m |
| `scripts/backup.sh` příprava (kód) | HOTOVO | Offline OTESTOVÁNO; VPS `current` chyběl dle reportu |
| `init-backup.sh` | HOTOVO | Oddělené od deploy; offline pokrytí |
| PostgreSQL Compose + Dockerfile | PŘIPRAVENO | Deploy nespouští |
| Mosquitto Compose + dynsec tooling | PŘIPRAVENO | Dynsec offline OTESTOVÁNO; broker start ne |
| Alembic 0001–0011 + `sjv_ingest` / `sjv_keys` | HOTOVO v kódu | Head `0011_meter_daily_close` |
| Ingest unit testy | OTESTOVÁNO | `test.sh` (static) |
| Izolovaný schema IT (head 0011) | NEOVĚŘENO | Harness + M3 suite připraveny; Docker chybí — viz otevřené #7 |
| Backend HTTP / web / collector | PLÁNOVÁNO | — |
| ESP32 firmware | PLÁNOVÁNO | Jen docs |
| CI | PLÁNOVÁNO | — |

## Co je dokončeno (v repozitáři)

- Instalační řetězec: `init` → `update-env` → `check-env` → `create-dashboard-user` → `deploy` → `init-backup` → `post-deploy`.
- Offline `./scripts/test.sh` (statika, env, skripty, Traefik/CrowdSec, dynsec, backup, ingest unit).
- Harness `app/backend/tests/isolated-schema-test.sh` (vyžaduje Docker) včetně M3 suite.
- Dynsec bootstrap (M1.2b) a offline validace.
- Pravidla instalace programů do kontejnerů ([INSTALLATION.md](../INSTALLATION.md)).

## Co je otestováno (v tomto checkoutu)

- **2026-12-03 (M3 pracovní strom):** `./scripts/test.sh --static` → **998 passed, 0 failed, 6 skipped**. `git diff --check` → exit 0.
- **`./app/backend/tests/isolated-schema-test.sh`:** **nespuštěn** — `docker is required` (CLI i sock chybí). Integrační ověření M1–M3 na head 0011 **není** uzavřené.
- Historické izolované PG IT M1/M1b **nenahrazují** aktuální kompletní běh na 0011.
- M3 PG IT suite je **připravena** (`meter_daily_close_tests.py`), **neprovedena**.

Historické (není tento audit): izolovaná pgBackRest záloha/obnova 20. 11. 2026 — [operations.md](operations.md).

## Co je nasazeno / provozováno na VPS

**Zdroj:** hlášení správce **2026-12-02**. Tento audit to **neověřil** → níže je report, ne PROVOZOVÁNO z tohoto checkoutu.

| Položka | Report |
| --- | --- |
| Checkout | `/incus-dir/git/Infrastructure-sjv` @ `952da4e` |
| Stack / `.env` | `/docker-data/stacks/infrastructure-sjv` |
| Data / zálohy | `/docker-data/infrastructure-sjv`, `/docker-data/backups/infrastructure-sjv` |
| `sjv-backup` | běžel (root); denní Restic: snapshot + varování nečitelný zdroj → **0 souborů** → selhání |
| `preparations/current` | neexistoval |

## Otevřené problémy

| # | Problém | Další krok | Ověření hotovo když |
| --- | --- | --- | --- |
| 1 | Denní Restic 0 souborů / nečitelný zdroj | [troubleshooting](troubleshooting.md#restic-daily-zero-files) → **N1** | Známá příčina zapsaná; teprve potom N2 → Restic >0 |
| 2 | Chybí `preparations/current` (report) | Po N1: **N2** (`backup.sh run`) | Marker `current` → validní `<id>`; marker ≠ úspěšná záloha |
| 3 | PG/Mosquitto neběží z deploy | Očekávané; K1/K2 až po zálohách | Explicitní runbook startu + healthy |
| 4 | Drift dokumentace vs. Alembic/PG | Trvalé pravidlo po K3 | Text = `alembic/versions` a R33 (PG 19); aktuálně head **0011** |
| 5 | R39 vs SQL retence `raw_telegrams` (36m keeper vs 24m unikátů) | M4 po IT M3 | Schema/SQL a docs shodné u keepra |
| 6 | ~~Denní uzávěrka~~ | M3 v kódu (0011); **IT NEOVĚŘENO** | Zelený `isolated-schema-test.sh` na 0011 |
| 7 | Izolované PG IT na head 0011 | Spustit harness s Dockerem | Exit 0 včetně `meter_daily_close_tests` |
| 8 | Writer reading→enqueue | Samostatný úkol (mimo M3) | Reading+enqueue jedna TX |
| 9 | Commit/push M3 | Jen na výslovné zadání | — |

## Nejbližší úkoly

1. Spustit izolované PG IT na head **0011** (Docker).
2. Provozní priorita záloh: **N1 → N2 → Restic → obnova** — [next-steps.md](next-steps.md).
3. Writer hook a M4 až po IT M3 / schválení.

## Závislosti a blokace

- Domácí rest-server / WireGuard (E5–E6) — mimo repo.
- PEM + dynsec JSON před startem Mosquitta.
- Běžící PostgreSQL před produkčními migracemi.
- Docker CLI/daemon pro izolované schema IT.
- ACRIOS / ESP hardware mimo repo.

## Jak zahájit nový chat

1. Přečíst **tento soubor** (fáze B2 včetně limitu „implementace ≠ provozní ověření“, tabulka stavů, otevřené problémy).
2. Pro práci na datech / HW / firmware / transportu / backendu / DB / UI: načíst [data-contract.md](data-contract.md).
3. Otevřít [next-steps.md](next-steps.md) (pořadí N1…).
4. Při rozpracovaném úkolu: související řádek v [session-log.md](session-log.md) + aktuální zdrojové soubory.
5. Provozní příkazy: [operations.md](operations.md) + [INSTALLATION.md](../INSTALLATION.md).
6. Rozhodnutí: [decisions.md](decisions.md) (aktuálně PG **19** = R33; R39; Q11 A).
7. Před editací: `git status` a dotčené soubory v checkoutu.
