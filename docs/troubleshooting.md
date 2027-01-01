# Troubleshooting

Evidence problémů a ověřených řešení. Domněnky nejsou potvrzené příčiny.
Související: [project-state.md](project-state.md) · [operations.md](operations.md) · [backup-strategy.md](backup-strategy.md) · [next-steps.md](next-steps.md)

Aktuální stav: aktuální práce probíhá na produkčním VPS. Hostname `sjv-monitoring` sám o sobě prostředí neurčuje. Zdrojový kód má Alembic head `0043_decode_d5_allowlist`. Migrace 0042 a 0043 jsou ve zdrojovém kódu · **IMPLEMENTOVÁNO · NEOVĚŘENO**. Dne 30. 12. 2026 úspěšně proběhl izolovaný integrační testovací běh až do 0039 · **IMPLEMENTOVÁNO · IZOLOVANĚ OVĚŘENO**. Izolované ověření není nasazení na živou databázi a nedokládá head 0043. Alembic head produkční databáze je **NEOVĚŘENO**. SQL kontrola 31. 12. 2026 doložila 2 699 uložených telegramů z 90 různých měřidel a head tím nedoložila. Historický poslední doložený stav živé testovací DB `sjv` je `0034_provision_role` · ověřeno 28. 12. 2026; tento údaj se na produkční databázi nepřenáší. Migrace 0035–0043 na produkční databázi jako aplikované doložené nejsou. Migrace 0034 je historicky provozně aplikovaná pouze na testovací DB, nikoli automaticky na produkci. Historické izolované ověření `0032_building_entrances` zůstává datované 22. 12. 2026. Historická provozní migrace živé testovací DB na `0033_meter_registry_api` zůstává datovaná 26. 12. 2026. Collector je IMPLEMENTOVÁNO a dne 28. 12. 2026 na historickém testovacím VPS NASAZENO. Dne 31. 12. 2026 collector na produkčním VPS zpracoval zprávy z `esp32-test`, dokončil TX1 a TX2 a publikoval Application ACK · **PROVOZNĚ OVĚŘENO**. SQL kontrola doložila 2 699 uložených telegramů z 90 různých měřidel. Aktuální stav běžícího collectoru zůstává samostatně ověřitelný stav. Decode worker NEIMPLEMENTOVÁNO. Ukládání dekódovaných odečtů a Sontex HCA zůstává neimplementované. Migrace 0034 celý sběrný řetězec nedokončuje. N2, `restic check` a `pgbackrest verify` nejsou obnova celého Restic snapshotu. `deploy.sh` collector nespouští. Include v Compose neznamená spuštění.

---

## restic-daily-zero-files

### Příznaky

- Kontejner `sjv-backup` běží (**healthy**).
- Denní úloha končí `failed` / exit code **3**.
- Restic **vytvoří** snapshot a zároveň varuje: `Warning: at least one source file could not be read`.
- Zpracováno **0 souborů** / **0 B**.
- Log: `/backup/dumps does not exist, skipping` a `/backup/files does not exist, skipping`.
- WAL úloha: `skipped-empty` (archiv bez souborů).
- Po neúspěchu se denní job opakuje každých **900 s** (do úspěchu téhož dne).

### Dotčená komponenta

`sjv-backup` (`backup/sjv-backup.sh`, `compose/30-backup.yml`), lokální příprava (`scripts/backup.sh`), pgBackRest archiv, vzdálený `rest-server`.

### Příčina (ověřeno 2026-12-15 na VPS `sjv-monitoring`)

**Potvrzeno více souběžných příčin:**

1. **Chybí lokální příprava:** `/docker-zaloha/backups/infrastructure-sjv/preparations/` je prázdný; marker `preparations/current` **neexistuje**. `scripts/backup.sh run` tedy ještě nevytvořil platnou přípravu (a bez běžícího PostgreSQL nelze dokončit pgBackRest/`pg_dump` větev).
2. **Běžící image je zastaralý:** image `infrastructure-sjv/sjv-backup:0.19.1` Created **2026-11-22**; kontejner Up since **2026-12-02**. Skript v kontejneru denně zálohuje `/backup/pgbackrest` + **`/backup/dumps`** + **`/backup/files`**. Compose mountuje jen `pgbackrest` a `preparations` — `dumps`/`files` v kontejneru **nejsou**. Aktuální kód v repo už zálohuje `pgbackrest` + `preparations/<id>` (po validaci `current`), ale **není nasazený** v běžícím kontejneru. VPS git checkout: `e0e4c71` (za lokálním `abb2290` / `d6b219b`).
3. **Prázdný obsah `pgbackrest`:** jen prázdný `archive/`; žádná stanza/backup data. `sjv-postgresql` **neběží** (žádný kontejner) → není co zálohovat do pgBackRest ani WAL.
4. **Restic exit 3** při chybějících zdrojích (`dumps`/`files`) → stav `failed`, přesto vzniká **prázdný snapshot** (append-only remote). K 15. 12. 2026 odpoledne: řádově **~1073** snapshotů tag `daily`, size **0 B**, path jen `/backup/pgbackrest`.
5. **`app-kek` na VPS neexistuje** → nemůže být v přípravě ani ve snapshotu. Soubor `sjv-backup-last-restorable.json` **chybí**.

Healthy heartbeat ≠ úspěšná záloha. Snapshot ID ≠ restorable data.

**Stav 20. 12. 2026:** výše uvedená příčina z 15. 12. 2026 zůstává historií. Doložení 20. 12. 2026: testovací PostgreSQL je running a healthy, stanza `sjv` je vytvořená a kontrola úspěšná, WAL archivace je úspěšná. Lokální příprava `20261220T065832Z-3913888-20855`, full backup `20261220-075833F` a denní snapshot po opravě GID 999 jsou doložené. `last-restorable` potvrzuje základní kontrolu snapshotu, nikoli obnovitelnost. Pozdější doložení téhož dne: N2 HOTOVO · PROVOZNĚ OVĚŘENO NA TESTOVACÍM VPS; `restic check` a `pgbackrest verify` PROVOZNĚ OVĚŘENO. Historický mezistav před N2: N2 OPEN. Obnova celého Restic snapshotu zůstává otevřená. Stanza a WAL archivace úspěšnou denní zálohu nenahrazují. Snapshot a `last-restorable` ověřenou obnovu nenahrazují. N2 ani kontroly repository nejsou obnova celého Restic snapshotu.

Pozdější provozní nález 20. 12. 2026: `sjv-backup` s `cap_drop: ALL` bez doplňkové skupiny GID 999 nečetl pgBackRest adresáře. Oprava přidala `group_add: "999"` do `compose/30-backup.yml`. Po nasazení scheduler hlásí denní zálohu `status: ok`. Tento zápis VPS znovu nekontroloval.

### Diagnostika (provedeno 2026-12-15)

1. `docker ps` / `docker inspect sjv-backup` — running, healthy; mounty dle Compose.
2. `docker logs sjv-backup` — opakované daily failed + 0 files + unreadable warning.
3. `state/sjv-backup-daily.json` → `{"status":"failed","exit_code":3,...}`; wal → `skipped-empty`.
4. `ls preparations/` — prázdné; `current` missing.
5. `restic snapshots` (s username split dle issue 22035) — stovky prázdných daily snapshotů; remote `rest:https://…@10.100.101.12:8000/…` dosažitelné.
6. Secrets: `restic-key-password`, `restic-rest-server.crt` přítomny; `app-kek` chybí.

### Další krok (oprava — čeká na schválení)

Návrh pořadí (bez forget/prune/mazání snapshotů v prvním kroku):

1. Zastavit/zmírnit produkci prázdných snapshotů (dočasně idle scheduler / nenasazovat forget; volba po schválení).
2. Nasadit aktuální `sjv-backup` image ze současného repo (preparations-based daily + validace `current`).
3. Až bude dávat smysl: start PostgreSQL → `backup.sh run` (N2) → platný `current` včetně politiky `app-kek`.
4. Teprve poté očekávat daily `ok` s **>0** soubory a `last-restorable`.
5. Ověřit obnovu **izolovaně** (ne přes produkční PGDATA); produkční `restore.sh` stále chybí.

### Oprava (2026-12-15, varianta C)

1. Zastaven celý kontejner `sjv-backup` (oddělený stop jen denního jobu v běžícím starém image nebyl bezpečně dostupný).
2. Image přestavěn ze **stack** build contextu `/docker-data/stacks/infrastructure-sjv/backup` (skript sha256 `bad9a62b…` = Git blob `c9fdf394…` na VPS HEAD `e0e4c71` i lokálním `abb2290`; **bez** automatického merge checkoutů).
3. Kontejner znovu spuštěn; běžící skript má `skipped-invalid-preparation` a sources `pgbackrest` + `preparations/<id>`.
4. Ověřeno: `sjv-backup run daily` → `daily skipped: current preparation is invalid or incomplete`; state `skipped-invalid-preparation`; počet Restic snapshotů **nezměněn** (1073); žádné nové prázdné snapshoty.
5. Produkční `backup.sh run` / plný Restic s daty **neproveden** (chybí PostgreSQL a platná příprava) — záměrně.

### Ověření hotovo když

Denní běh `ok`, **nenulový** počet zpracovaných souborů, aktualizovaný `state/sjv-backup-last-restorable.json`, příprava s manifestem `ready`, opakovaný běh bez varování o nečitelných zdrojích. Samotné snapshot ID nestačí.

### Stav

**PŘÍČINA OVĚŘENA** 15. 12. 2026 · image opraven (skip bez přípravy) · lokální příprava a denní snapshot 20. 12. 2026 doložené · `restic check` a `pgbackrest verify` PROVOZNĚ OVĚŘENO 20. 12. 2026 · N2 HOTOVO · PROVOZNĚ OVĚŘENO NA TESTOVACÍM VPS 20. 12. 2026 · obnova celého Restic snapshotu zůstává otevřená. Historický stav v době N1: N2 OPEN.

---

## deploy-does-not-start-postgres-mosquitto

### Příznaky

Očekávání, že `deploy.sh` spustí databázi nebo MQTT.

### Příčina

Potvrzeno kódem: `docker compose up -d traefik crowdsec sjv-backup` v `scripts/deploy.sh` (řádek s tímto příkazem; help text totéž).

### Další krok

Doplnit explicitní runbook startu až v **K1** / **K2** ([next-steps.md](next-steps.md)) — až po stabilních zálohách, ne přes současný `deploy.sh`.

### Ověření hotovo když

Dokumentovaný postup startu + `healthy` kontejneru; `deploy.sh` dál nespouští PG/Mosquitto (očekávané).

### Stav

**OČEKÁVANÉ CHOVÁNÍ** — není bug; dokumentováno v INSTALLATION / operations / project-state.

---

## restic-snapshot-not-success

### Příznaky

Operátor považuje existenci Restic snapshotu za úspěšnou zálohu.

### Příčina (kontrakt projektu)

Kód denního běhu (`backup/sjv-backup.sh`) zálohuje `/backup/pgbackrest` + `/backup/preparations/<id>` (ne kořenové `dumps`/`files` mounty). Vyžaduje validní zdroje a restorable evidenci. Snapshot s 0 soubory / failed stavem není úspěch. `scripts/backup.sh` vytváří jen lokální přípravu (`run` / `status`); denní Restic vlastní výhradně plánovač.

### Další krok

Při každém incidentu záloh kontrolovat počet souborů a `last-restorable`, ne jen snapshot ID. Viz N1.

### Ověření hotovo když

Provozní checklist / dokumentace (project-state, operations) konzistentně rozlišuje snapshot vs. úspěšnou zálohu; incident uzavřen jen s restorable evidencí.

### Stav

**PRAVIDLO** — připomenout při každém incidentu záloh.
