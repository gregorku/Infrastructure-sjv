# Session log

Chronologie významných milníků. Ne každá drobná úprava.  
Aktualizace: 2026-12-15.

| Datum | Oblast | Změna | Ověření | Commit | Otevřené |
| --- | --- | --- | --- | --- | --- |
| 2026-12-15 | Etapa A audit | Srovnání docs vs checkout vs VPS report; M3 již v `d6b219b`; HW/T3S3/CRC/LTE report; návrh importu měřidel/AES; docs stav | `git status` clean; head `0011`; Docker IT **NEOVĚŘENO**; VPS neověřeno tímto auditem | docs (necommitnuto); kotva kódu `d6b219b` | Etapa B zálohy; C PG IT; D import; E–G MQTT |
| 2026-12-03 | R39 Q11 + M3 | Q11 A schváleno; migrace `0011` close+consumer; IT suite `meter_daily_close_tests`; docs stav | static 998/0/6; `git diff --check`; izolovaný PG IT **NEOVĚŘENO** (bez Dockeru) | `d6b219b` (M3); kotva M2 `867b17a` | IT 0011; writer enqueue; M4 |
| 2026-12-03 | R39 M1–M2 + docs workflow | M1/M1b/M2 v kódu (head `0010`); M3 předimpl. revize; aktualizace stavových docs | static 998/0/6; `git diff --check`; izolovaný PG IT **NEOVĚŘENO** | `867b17a` (M2); docs | (navázáno M3 výše) |
| 2026-12-03 | R39 M2 | `raw_telegram_daily`, soft provenience, IT nezávislosti na DELETE raw | kód + static; PG IT v prostředí bez Dockeru nespouštěn | `867b17a` | Kompletní izolovaný IT na 0010 |
| 2026-11-20 | PostgreSQL / pgBackRest | Izolovaný test stanza-create, check, full backup + restore do jiného clusteru (PG 19.0, pgBackRest 2.60.1) | Test mimo `/docker-data` | (historie) | PITR, produkční restore.sh |
| 2026-11–12 | Edge B1b→B2 | Traefik/CrowdSec, layout, env policy, `sjv-backup` plánovač, `scripts/backup.sh` přípravy | Offline `test.sh` | řada commitů | Provozní denní Restic |
| 2026-12 | Mosquitto M1.2b | Compose `50-mosquitto.yml`, conf, dynsec bootstrap (seize/TOCTOU), offline testy | Dynsec + bootstrap v `test.sh`; root TOCTOU často SKIP | `a8b341b` a navazující | Start brokeru, PEM |
| 2026-12-02 | Dokumentace programů | Pravidlo runtime vs host/test; opravy B2, Mosquitto include, Python klasifikace | `test.sh --static` 998/0/6 | docs v pracovní větvi / `2ea5ddb` | — |
| 2026-12-02 | VPS provoz (report) | Checkout `952da4e`; `sjv-backup` denní selhání 0 souborů; chybí `preparations/current`; WAL skip | Report operátora, ne re-audit VPS | `952da4e` | [troubleshooting](troubleshooting.md#restic-daily-zero-files) |
| 2026-12-02 | Dokumentační audit | `project-state`, `implementation-status`, `troubleshooting`, `session-log`, `next-steps`; úpravy README/operations | `test.sh --static` (tento audit); `git diff --check` | (po commitu docs) | Stale zbytky v checks/data-ingestion |
| 2026-12-02 | Dokumentace — 2. kontrola | Konzistence stavů; Alembic head `0007`; PG 18≠aktuální; snapshot≠úspěch; sekce Pravidla v project-state; ověřovací kritéria N1–K3 | `git diff --check`; srovnání se skripty `deploy.sh` / `backup.sh` / `sjv-backup.sh` | (necommitnuto) | N1 denní Restic na VPS |
| 2026-12-02 | Docs K3 uzavřeno | Alembic head `0007` + PG 19 sjednoceno v docs; K3 přesunuto mezi dokončené; trvalé ověřovací pravidlo ponecháno | Grep head/`0001` vs `alembic/versions` | (necommitnuto) | N1 |
| 2026-12-02 | Docs drobná revize | B2 = implementace ≠ ověřený provoz; N1→N2→Restic→obnova; session-log při pokračování úkolu | `git diff --check` | (necommitnuto) | N1 denní Restic na VPS |
| 2026-12-02 | Docs R39 | Ochrana dat; denní historie web; telegramy denní/36m (nesoulad vs SQL 24m); dvě záložní umístění VPS+PC | Grep cest `BACKUP_LOCAL_DIR`; srovnání E5/E6; `git diff --check` | (necommitnuto) | N1; sladění retence telegramů; denní uzávěrka |
| 2026-12-02 | Docs data-contract | Nový `data-contract.md`; R39 telegramy opraveny na 36m; odkazy z decisions/architecture/ingestion/DB/firmware/receiver/project-state | Srovnání `contract.py`/`wire_esp.py`; `git diff --check` | (necommitnuto) | N1; SQL sladění R39 |
| 2026-12-02 | Docs závěrečná kontrola | Opravy odkazů (INSTALLATION/operations/backup/next-steps); upřesnění 24m=SQL vs R39 36m; S0a/S0b | `git diff --check`; srovnání `0003_post.sql` / retention_tests | (necommitnuto) | N1 |
| 2026-12-02 | Docs S0a/S0b analýza | Návrh `data-model-r39-implementation-plan.md` (denní historie, raw daily 36m, retence, close, migrace, testy); S0a/S0b neoznačeny hotové | Ověření metadata.py, 0003_post.sql, evaluator/payloads, retention_tests; `git diff --check` | (necommitnuto) | Schválení návrhu; N1 |

Při dalším milníku doplň řádek: datum, oblast, co, jak ověřeno, commit, co zbylo.
