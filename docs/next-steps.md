# Další kroky

Priorita vychází z **aktuálního stavu** (selhávající denní záloha, PG/Mosquitto nepřipravené k provozu), ne z původního fázového plánu 1:1.  
Shrnutí: [project-state.md](project-state.md) · milníky: [session-log.md](session-log.md) · datový kontrakt: [data-contract.md](data-contract.md).

Před změnou HW/firmware/transportu/backendu/DB/UI načti [data-contract.md](data-contract.md) (R39).

## Pořadí práce na zálohách (N1 → N2 → Restic → obnova)

1. **N1** — diagnostika příčiny (chybějící příprava, nečitelné zdroje, práva mountů).
2. **N2** — vytvoření validní přípravy a markeru `preparations/current`.
3. Úspěšný denní **Restic** běh s **nenulovým** počtem zpracovaných souborů (+ restorable evidence).
4. Ověření **obnovitelnosti** (izolovaně / dle runbooku; produkční `restore.sh` zatím chybí).

Marker `current` ani samotné snapshot ID **neznamenají** úspěšnou zálohu.

## Nejbližší úkoly

### N1 — Diagnostika denní Restic zálohy na VPS

- **Co:** Zjistit konkrétní příčinu selhání: chybějící `preparations/current`, obsah/práva přípravy, čitelnost `pgbackrest`/`preparations` v kontejneru, logy `sjv-backup`, stavové JSON.
- **Proč:** Report 2. 12. 2026: 0 souborů / nečitelný zdroj; bez funkční zálohy nelze bezpečně spouštět PostgreSQL s ostrými daty.
- **Předem:** Přístup k `sjv-monitoring`, runtime stack; výslovné zadání zásahu na VPS.
- **Hotovo když:** Známá konkrétní příčina zapsaná v [troubleshooting.md](troubleshooting.md#restic-daily-zero-files) (opravu a Restic úspěch řeší až další kroky níže).
- **Ověření N1:** Zápis příčiny + důkazy z logů/`ls`/práv; bez spekulací vydávaných za jistotu.
- **Až po N1+N2 (mimo rozsah samotné diagnostiky):** denní úloha úspěšná, **>0** souborů, aktualizovaný `sjv-backup-last-restorable.json`; pak ověření obnovitelnosti. Snapshot ID samo o sobě neplatí.

### N2 — Obnovit / vytvořit lokální přípravu

- **Co:** `sudo ./scripts/backup.sh run` (dle `--help`: jen `run|status`); denní Restic nespouští.
- **Proč:** Denní Restic čte `/backup/preparations/<id>` (+ `pgbackrest`), ne kořenové `dumps/`/`files` mount.
- **Předem:** **N1 dokončená** (známá příčina; opravená práva/cesty, pokud N1 ukázala, že `run` by jinak selhal).
- **Hotovo když:** `preparations/current` → immutable `<id>` s manifestem a očekávanými soubory.
- **Ověření:** `sudo ./scripts/backup.sh status` + `readlink`/`ls` na `preparations/current` a cílový `<id>`.
- **Poznámka:** Platný marker `current` je vstup pro plánovač, **ne** důkaz úspěšné vzdálené zálohy.

### N3 — Aktualizovat `project-state.md` po zásahu na VPS

- **Co:** Datum, commit VPS, výsledek zálohy; aktualizovat i `implementation-status.md` a `session-log.md`.
- **Proč:** Další chat musí mít pravdu o provozu.
- **Předem:** Po N1 (a dle rozsahu N2 / Restic).
- **Hotovo když:** Text odpovídá `docker ps`, state JSON a Git checkoutu na VPS.
- **Ověření:** Tabulka „nasazeno“ bez NEOVĚŘENO tam, kde existuje přímý důkaz z daného dne.

## Krátkodobé úkoly

### K1 — Rozhodnutí o startu PostgreSQL

- **Co:** Explicitní provozní postup startu `sjv-postgresql` (mimo současný `deploy.sh` seznam) + první stanza-create.
- **Proč:** Bez DB nemá smysl WAL Restic ani produkční migrace.
- **Předem:** Stabilní denní/pgBackRest cesta nebo přijaté riziko; výslovné zadání.
- **Hotovo když:** Kontejner healthy, role z init skriptů, dokumentovaný start v operations.
- **Ověření:** `pg_isready` / healthcheck Compose; záznam v session-log.

### K2 — Mosquitto: PEM + dynsec + ruční start

- **Co:** Dokončit preflight certifikátů; ověřit dynsec JSON; `compose up` jen `sjv-mosquitto` (ne přes současný deploy).
- **Proč:** Compose už je v `include:`; chybí provozní aktivace.
- **Předem:** `init-mosquitto-dynsec.sh`; MQTT hesla v `.env`.
- **Hotovo když:** Healthcheck `$SYS` projde; TLS 8883.
- **Ověření:** `check-mosquitto-dynsec.sh`; mosquitto_sub health účtem.

## Dokončené (dokumentace)

### K3 — Srovnat Alembic head / PG verzi v dokumentaci — **HOTOVÉ** (2026-12-02)

- Head `0007_source_time_uint`, PostgreSQL 19.0 (R33); rozhodnutí č. 1 (18.x) jen historie.
- Opraveno v `INSTALLATION.md`, `checks.md`, `data-ingestion.md`, `database-design.md`, `decisions.md`, `project-state.md`.
- Záznam: [session-log.md](session-log.md).

**Trvalé ověřovací pravidlo (po každé nové migraci / změně PG pinu):**  
`ls app/backend/alembic/versions/` a grep docs/`INSTALLATION.md` — text head a PG verze musí odpovídat kódu a R33; žádné „aktuální head = 0004“ ani „jen 0001“ jako současný stav.

## Střednědobé úkoly

### S0a — Sladit SQL retenci / denní keeper `raw_telegrams` s R39

- **Analýza (hotová jako dokumentace, ne jako kód):** [data-model-r39-implementation-plan.md](data-model-r39-implementation-plan.md).
- **Stav:** návrh **neimplementován**; čeká na schválení (doporučení: oddělená `raw_telegram_daily`, retence 36m; `raw_telegrams` zatím 24m větev).
- **Další krok po schválení:** migrace dle plánu §9 (ne dříve).
- **Ověření hotovo když:** SQL + IT odpovídají R39; S0a neoznačovat HOTOVO bez migrací a testů.

### S0b — Denní uzávěrka / carry-forward (R39)

- **Analýza (hotová jako dokumentace, ne jako kód):** stejný plán [data-model-r39-implementation-plan.md](data-model-r39-implementation-plan.md) (§3, §5).
- **Stav:** návrh **neimplementován**; `meter_daily_values` v migracích stále chybí.
- **Další krok po schválení:** M1 schema + M3 `sjv_close_meter_day` dle plánu.
- **Ověření:** den bez odečtu ≠ nula; `value_origin` + `source_reading_id`; IT scénáře v plánu §7.

### S1 — Produkční obal migrací Alembic

- **Další krok:** Runbook s `SJV_DATABASE_URL`, zálohou před `upgrade head`; bez nového `upgrade.sh`, dokud není schválen.
- **Ověření:** `alembic_version` = aktuální head na cílové DB + záznam v session-log.

### S2 — Collector / ingest runtime

- **Další krok:** Služba MQTT → PostgreSQL dle kontraktu + Compose fragment (až po K1/K2).
- **Ověření:** Offline unit + izolovaný IT zelené; E2E zpráva → receipt v DB.

### S3 — Backend API + admin cesty

- **Další krok:** HTTP server; Traefik routy už mají cíle v návrhu.
- **Ověření:** Health endpoint přes Traefik; autentizace dle decisions.

### S4 — Obnova: `restore.sh` / runbook Restic+pgBackRest

- **Další krok:** Ověřitelná obnova včetně dynsec/secrets politiky.
- **Ověření:** Obnova do izolovaného clusteru z denního snapshotu s restorable evidencí.

## Dlouhodobé úkoly

### D1 — ESP32 firmware (868 MHz, Ethernet+LTE fronta)

- **Další krok:** Dle [firmware-design.md](firmware-design.md); žádný firmware kód v repo.
- **Ověření:** Build + brown-out testy dle R37 (mimo tento repo, dokud nepřibude kód).

### D2 — Web UI, správa měřidel, ACRIOS adaptér v provozu

- **Další krok:** Po S3; UI + ACRIOS adaptér dle data-ingestion.
- **Ověření:** Admin umí klíč měřidla; ACRIOS PoC dle implementation-plan.

### D3 — CI pipeline, monitoring/alerting, expire/prune politika (vědomě dnes vypnutá)

- **Další krok:** CI bez secretů; alerting po stabilních zálohách; expire/prune jen po schválení.
- **Ověření:** CI zelené na PR; alert při selhání denní zálohy; dokumentovaná retence.

## Co teď nedělat

- Nevkládat `init-repository` do `init.sh` / `post-deploy.sh`.
- Neměnit datový kontrakt ESP bez zápisu do decisions.
- Nerozšiřovat produkční image o testovací nástroje.
- Neprohlašovat zálohu za úspěšnou jen kvůli existenci snapshotu nebo markeru `preparations/current`.
