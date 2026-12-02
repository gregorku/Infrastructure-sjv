# Stav projektu Infrastructure-sjv

**Výchozí bod pro každou novou práci.** Datum kontroly: 2026-12-02 (UTC).  
Git commit tohoto checkoutu: `2ea5ddb` (`dokumentace`).  
Poslední reportovaný VPS checkout (2. 12. 2026): `952da4e` (`oprava`) — tento audit VPS neprohlížel → provozní tvrzení z reportu jsou **NEOVĚŘENO** tímto checkoutem.

Související: [data-contract.md](data-contract.md) · [implementation-status.md](implementation-status.md) · [next-steps.md](next-steps.md) · [operations.md](operations.md) · [troubleshooting.md](troubleshooting.md) · [session-log.md](session-log.md) · [INSTALLATION.md](../INSTALLATION.md) · [decisions.md](decisions.md)

## Účel

Informační systém SJV: sběr Wireless M-Bus odečtů (ESP32 a další koncentrátory), dlouhodobé uložení v PostgreSQL, aplikace pro členy a správu, zálohy. Stack běží jako Docker Compose v Incus kontejneru `sjv-monitoring` s daty na `/docker-data`.

## Aktuální fáze

**B2** — v repozitáři existuje implementace lokální přípravy záloh (`scripts/backup.sh`) a trvalého Restic plánovače (`sjv-backup`).  
To **neznamená** provozně dokončené zálohování:

- úspěšný provozní denní Restic běh na VPS **není ověřen** (report 2. 12. 2026: selhání, 0 souborů);
- obnovitelnost produkční zálohy na VPS **není ověřena**.

**B1b** = historický Traefik/CrowdSec základ (jen historie, ne popis „teď“).

Cílová databáze: **PostgreSQL 19.0** (R33). Rozhodnutí č. 1 (PostgreSQL 18.x) je historický záznam; data na 18 nevznikla.  
Alembic head v kódu: **`0007_source_time_uint`**.

**R39 (závazné):** data jsou nejcennější aktivum; PostgreSQL = dlouhodobý zdroj pravdy nezávislý na transportu/UI; denní historie pro web (poslední platná / převzatá, bez hodin); původní wM-Bus telegramy (**platné:** poslední za den / **36 měsíců**; historicky všechny / 24m — **nesoulad** se SQL); dvě záložní umístění (VPS + PC rest-server).  
Trvalá reference: [data-contract.md](data-contract.md) · rozhodnutí: [decisions.md](decisions.md).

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
| Denní historie pro web (R39) | PLÁNOVÁNO | Pravidla v decisions; `meter_daily_values` není v migracích |
| Retence telegramů R39 (36m / poslední za den) | NESOULAD s SQL | SQL/návrh: 24 měsíců unikátních telegramů |
| `scripts/backup.sh` příprava (kód) | HOTOVO | Offline OTESTOVÁNO; VPS `current` chyběl dle reportu |
| `init-backup.sh` | HOTOVO | Oddělené od deploy; offline pokrytí |
| PostgreSQL Compose + Dockerfile | PŘIPRAVENO | Deploy nespouští |
| Mosquitto Compose + dynsec tooling | PŘIPRAVENO | Dynsec offline OTESTOVÁNO; broker start ne |
| Alembic 0001–0007 + `sjv_ingest` / `sjv_keys` | HOTOVO | Kód v repo |
| Ingest unit testy | OTESTOVÁNO | `test.sh` 2026-12-02 |
| Izolovaný schema IT | NEOVĚŘENO zde | Harness existuje; v tomto auditu nespouštěn (bez Docker CLI) |
| Backend HTTP / web / collector | PLÁNOVÁNO | — |
| ESP32 firmware | PLÁNOVÁNO | Jen docs |
| CI | PLÁNOVÁNO | — |

## Co je dokončeno (v repozitáři)

- Instalační řetězec: `init` → `update-env` → `check-env` → `create-dashboard-user` → `deploy` → `init-backup` → `post-deploy`.
- Offline `./scripts/test.sh` (statika, env, skripty, Traefik/CrowdSec, dynsec, backup, ingest unit).
- Harness `app/backend/tests/isolated-schema-test.sh` (vyžaduje Docker).
- Dynsec bootstrap (M1.2b) a offline validace.
- Pravidla instalace programů do kontejnerů ([INSTALLATION.md](../INSTALLATION.md)).

## Co je otestováno (v tomto checkoutu)

- **2026-12-02:** `./scripts/test.sh --static` → **998 passed, 0 failed, 6 skipped** (mimo jiné chybí Docker CLI, root chown, dynsec TOCTOU root). ShellCheck: bez nálezů.
- Izolovaný schema IT a živé VPS ověření: **nespuštěny** v tomto auditu.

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
| WAL Restic | přeskočen (prázdný archiv) |
| Compose mount | `pgbackrest` + `preparations` (ne kořenové `dumps`/`files`) |

## Co zatím neběží

- `sjv-postgresql`, `sjv-mosquitto` — v Compose, mimo `deploy.sh` start.
- Produkční backend/web/collector/worker.
- ESP firmware, LTE, CC1101 v kódu.
- `restore.sh`, `upgrade.sh`, `maintenance.sh`, host systemd timery denní/WAL Restic (plánovač je v kontejneru).

## Otevřené problémy

| # | Problém | Další krok | Ověření hotovo když |
| --- | --- | --- | --- |
| 1 | Denní Restic 0 souborů / nečitelný zdroj | [troubleshooting](troubleshooting.md#restic-daily-zero-files) → **N1** (diagnostika) | Známá příčina zapsaná; teprve potom N2 → Restic >0 souborů → obnova |
| 2 | Chybí `preparations/current` (report) | Po N1: **N2** (`backup.sh run`) | Marker `current` → validní `<id>` + manifest; marker ≠ úspěšná záloha |
| 3 | PG/Mosquitto neběží z deploy | Očekávané; K1/K2 až po zálohách | Explicitní runbook startu + healthy |
| 4 | Drift dokumentace vs. Alembic/PG při budoucích změnách | Trvalé pravidlo po K3 (dokončeno 2. 12. 2026) | Text = `alembic/versions` a R33 (PG 19) |
| 5 | R39 vs SQL retence `raw_telegrams` (36m / denní vs 24m unikátů) | Návrh: [data-model-r39-implementation-plan.md](data-model-r39-implementation-plan.md); migrace až po schválení | Schema/SQL a docs shodné; testy retence |
| 6 | Denní uzávěrka / carry-forward (R39) | Stejný návrhový dokument; schema + `sjv_close_meter_day` po schválení | Odlišitelná převzatá vs nová hodnota; žádná nula jako náhrada |

## Nejbližší úkoly

Viz [next-steps.md](next-steps.md): pořadí **N1 → N2 → úspěšný Restic → ověření obnovitelnosti**. Až potom start PostgreSQL/Mosquitto a nové funkce.

## Závislosti a blokace

- Domácí rest-server / WireGuard (E5–E6) — mimo repo.
- PEM + dynsec JSON před startem Mosquitta.
- Běžící PostgreSQL před produkčními migracemi.
- ACRIOS / ESP hardware mimo repo.

## Jak zahájit nový chat

1. Přečíst **tento soubor** (fáze B2 včetně limitu „implementace ≠ provozní ověření“, tabulka stavů, otevřené problémy).
2. Pro práci na datech / HW / firmware / transportu / backendu / DB / UI: načíst [data-contract.md](data-contract.md).
3. Otevřít [next-steps.md](next-steps.md) (pořadí N1…).
4. Při rozpracovaném úkolu: související řádek v [session-log.md](session-log.md) + aktuální zdrojové soubory.
5. Provozní příkazy: [operations.md](operations.md) + [INSTALLATION.md](../INSTALLATION.md).
6. Rozhodnutí: [decisions.md](decisions.md) (aktuálně PG **19** = R33; R39).
7. Před editací: `git status` a dotčené soubory v checkoutu.
