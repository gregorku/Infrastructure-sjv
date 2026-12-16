# Další kroky

Priorita vychází z **aktuálního stavu** (selhávající denní záloha, PG ještě bez provozního startu, Mosquitto interně healthy / veřejný MQTT neověřen, připravený T3S3 s CRC telegramy), ne z původního fázového plánu 1:1.
Shrnutí: [project-state.md](project-state.md) · milníky: [session-log.md](session-log.md) · datový kontrakt: [data-contract.md](data-contract.md).

**Etapy:** A audit (hotovo) → **B** zálohy + R31 DB model → **C** PG start runbook → **D** import výrobních čísel/AES → **E** Mosquitto (K2 tooling + K3 interní runtime 16. 12.; veřejný MQTT/TLS stále otevřené) → **F** collector → **G** E2E T3S3 → **H** dekód vodoměrů → **I** writer/M4/API.
Bez schválení: produkční migrace, commit/push, import CLI.

Před změnou HW/firmware/transportu/backendu/DB/UI načti [data-contract.md](data-contract.md) (R39).

## Pořadí práce na zálohách (N1 → N2 → Restic → obnova)

1. **N1** — diagnostika příčiny (chybějící příprava, nečitelné zdroje, práva mountů).
2. **N2** — vytvoření validní přípravy a markeru `preparations/current`.
3. Úspěšný denní **Restic** běh s **nenulovým** počtem zpracovaných souborů (+ restorable evidence).
4. Ověření **obnovitelnosti** (izolovaně / dle runbooku; produkční `restore.sh` zatím chybí).

Marker `current` ani samotné snapshot ID **neznamenají** úspěšnou zálohu.

## Nejbližší úkoly

### MQTT — Runtime `MQTT_HOSTNAME` na VPS

- **Co:** V runtime `.env` nastavit `MQTT_HOSTNAME=sjv-mqtt.serveftp.org` (oficiální jméno; ne `mqtt.sjv.serveftp.org`). Pak `sudo ./scripts/check-env.sh` a `sudo ./scripts/reload.sh` (nebo `deploy.sh`) pro nový Traefik `HostSNI` + LE.
- **Proč:** DynDNS nepodporuje vnořený hostname; DNS A nového jména už míří na stejnou veřejnou IP jako `sjv.serveftp.org`.
- **Předem:** Výslovné zadání zásahu do runtime `.env` / renderu na VPS (tato dokumentační etapa runtime **nemění**).
- **Hotovo když:** Runtime hodnota sedí; vykreslený `runtime/traefik/dynamic/mqtt.yml` obsahuje HostSNI pro `sjv-mqtt.serveftp.org`; LE žádost o cert.
- **Ověření:** veřejné MQTT/TLS E2E je samostatný krok (zatím neověřeno).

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

### K2 — Mosquitto Dynsec tooling a příprava po R40 — **HOTOVÉ** (repo)

| Stav | K2 (2026-12-16) |
| --- | --- |
| Dynsec tooling implementováno | ano (`init` / `check` / `lib/mosquitto/*`) |
| Offline validace provedena | ano (viz session-log) |
| Commit | `8a0eb58` |

### K3 — Mosquitto runtime bootstrap + start — **runtime HOTOVÉ / veřejný provoz NE** (2026-12-16 VPS)

Stavy **neslučovat** s veřejným MQTT E2E:

| Stav | K3 (2026-12-16, VPS `sjv-monitoring`) |
| --- | --- |
| Runtime JSON vytvořen | **ano** (640, exclusive create) |
| `check-mosquitto-dynsec.sh` | **PASS** (argv v provozním hlášení nedoloženy; doporučeno `--expect-from-env`) |
| Mosquitto spuštěno | **ano** (2.1.2, `healthy`) |
| Interní listener / healthcheck účet | **ano** (`1883`, opakované přihlášení) |
| Pluginy Dynsec + SQLite persistence | **načteny** |
| Veřejné MQTT/TLS, DNS/cert, ESP, collector | **neověřeno** |
| Preflight na ntbLenovo tentýž den | FAIL (bez Dockeru/`/docker-data`) — historický záznam |

- **Instalační poznatek:** holý `docker compose up -d sjv-mosquitto` vyžaduje `export TRAEFIK_PROXY_ADDRESS` z `runtime/traefik-proxy-address` (hodnota není v `.env`). Zdokumentováno v INSTALLATION / operations.
- **ESP:** jeden účet na `devices.code`; tooling add/disable zatím chybí.
- **Další:** veřejný MQTT přes Traefik `:8883` + DNS/cert; Etapa F collector; K1 PostgreSQL zůstává otevřené.

## Dokončené (dokumentace)

### K3 (historické jméno) — Srovnat Alembic head / PG verzi v dokumentaci — **HOTOVÉ** (2026-12-02; head od té doby posunut)

- Historicky sjednoceno na head `0007_source_time_uint` + PostgreSQL 19.0 (R33).
- **Aktuální head (pracovní strom 2026-12-15):** `0018_close_meter_day_select` (R31); kotva main bez R31: `d6b219b` / `0011`.
- Záznam: [session-log.md](session-log.md).

**Trvalé ověřovací pravidlo (po každé nové migraci / změně PG pinu):**  
`ls app/backend/alembic/versions/` a grep docs/`INSTALLATION.md` — text head a PG verze musí odpovídat kódu a R33; žádné zastaralé „aktuální head = 0007/0010/0011“ jako současný stav.

## R39 datový model — dokončené schema etapy a M3

Plán: [data-model-r39-implementation-plan.md](data-model-r39-implementation-plan.md). Rozhodnutí R39 / Q12 / Q13 / kontrakt se **nemění**.

### Dokončeno v kódu (main)

| Etapa | Obsah | Migrace | Commit (kotva) |
| --- | --- | --- | --- |
| M1 | `meter_daily_values`, integritní trigger, granty | `0008_meter_daily_values` | před M2 |
| M1b | fronta + `sjv_meter_daily_recompute_enqueue` (LEAST, failed→pending, in_progress) | `0009_meter_daily_recompute` | před M2 |
| M2 | `raw_telegram_daily`, soft provenience, kopie frame, IT nezávislosti | `0010_raw_telegram_daily` | `867b17a` |
| M3 | close + queue consumer (Q11 A) | `0011_meter_daily_close` | **`d6b219b`** |
| R31 | buildings…registry | `0012`…`0018_close_meter_day_select` | necommitnuto |

### Neověřené / otevřené kolem M1–M3 / R31

- Izolovaný `./app/backend/tests/isolated-schema-test.sh` na head **0018**: běh disposable IT — viz session-log / report.
- Static 2026-12-03: **998 passed, 0 failed, 6 skipped**; `git diff --check` OK.
- Import CLI a produkční migrace **nezačaty** (čekají schválení modelu).

### S0a — denní keeper / 36m retence

- **Schema M2:** HOTOVO (`raw_telegram_daily`).
- **Výběr keepra + `sjv_retain_raw_telegram_daily` 36m:** neimplementováno → **M4** (a keeper logika dle §4.4).
- `raw_telegrams`: **schváleno R39** = poslední za den / 36m; SQL unikáty stále 24m = nesoulad (M4), R31 retenci nemění.

### S0b / M3 — denní uzávěrka

- **Q11:** **schválena varianta A** (COMMIT per meter) — [decisions.md](decisions.md); Q12 fronta zachována; Q13 filtr `source_time` mimo eligible.
- **M3 implementace:** **HOTOVO v kódu** (`0011`) — `sjv_close_meter_day`, `sjv_meter_daily_close_meter`, claim/complete/fail, `sjv_process_meter_daily_recompute`.
- **M3 PG IT / provoz:** **NEOVĚŘENO** (bez Dockeru); **ne NASAZENO**.
- Writer reading→enqueue **mimo** M3 (samostatný úkol).

### Přesný další krok po R31 DB kódu (head 0018)

1. Schválit R31 databázový model (tento report) → teprve potom commit.
2. **Etapa D** — importní CLI výrobních čísel (nameplate) + bezpečný AES import vodoměrů (až po schválení).
3. **Etapa C** — runbook startu PG; produkční migrace jen po schválení.
4. Writer hook a M4 až v Etapě I (po ingest/decode).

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
