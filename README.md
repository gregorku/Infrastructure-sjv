# Infrastructure-sjv

Informační systém SJV: sběr odečtů měřidel (wM-Bus), aplikace pro členy a správu, zálohy. Běží jako Docker stack v Incus kontejneru `sjv-monitoring`. Veřejné jméno je hodnota `SJV_DOMAIN` v runtime `.env`.

**Výchozí bod pro pokračování práce:** [docs/project-state.md](docs/project-state.md) — co je hotové, otestované, nasazené, co chybí a nejbližší krok.

Stav: etapa **A** na testovacím VPS. Historické označení B2 zůstává u instalačních postupů záloh. Testovací data se do produkce nepřenášejí. `deploy.sh` spouští Traefik, CrowdSec a `sjv-backup`. PostgreSQL, Mosquitto a collector jsou v Compose, ale deploy je nespouští. Include collectoru neznamená spuštění. Zdrojový kód má Alembic head `0039_install_initial_lock_all`. Dne 30. 12. 2026 úspěšně proběhl izolovaný integrační testovací běh až do 0039 · **IMPLEMENTOVÁNO · IZOLOVANĚ OVĚŘENO**. Izolované ověření není nasazení na živou databázi. Poslední doložený stav živé testovací databáze `sjv` je `0034_provision_role` · ověřeno 28. 12. 2026. Migrace 0035–0039 na živé DB jako aplikované doložené nejsou. Historické izolované ověření `0032_building_entrances` zůstává datované 22. 12. 2026. Doložení 20. 12. 2026: testovací PostgreSQL running a healthy, živá migrace tehdy `0031`, lokální příprava, full backup, denní snapshot, N2, `restic check` a `pgbackrest verify`. Obnova celého Restic snapshotu zůstává otevřená. Zdroj `app/backend` (ingest, klíče, Alembic, `sjv_collector`) existuje; collector je IZOLOVANĚ OVĚŘENO a NENASAZENO. Decode worker chybí. Cesta příjmu končí `decode_queue`. Instalační integrace vlastního image `infrastructure-sjv/wmbusmeters:3.1.1-sontex868` je ve zdrojích. Image zůstává NESESTAVENO a NEOVĚŘENO. Aplikační registrace měřidel chybí. Web se teď neimplementuje; UI až etapa D po etapě C. Přijímače se do té doby registrují ručně: MQTT účet přes `scripts/mqtt-users.sh` a zvlášť databázové záznamy. MQTT účet `esp32-test` existuje; databázová registrace tohoto přijímače zůstává otevřená. Identita zavedeného měřidla a přijímače zůstává trvale ([R44](docs/decisions.md)); vyřazení ji nemaže. Připravené měřidlo má `status = active` a dosud nemá žádnou instalaci. Aktivní měřidlo má `status = active` a otevřenou instalaci. Historické má `status = retired`, nebo `status = active`, již bylo instalováno a nyní nemá otevřenou instalaci. NULL nebo neplatný `status` se do těchto kategorií nezařadí. Denní historie spotřeby se řídí R39. Ostatní provozní a technická data mají vlastní cyklickou retenci. R39 se nemění. Cílová databáze je PostgreSQL 19.0. Aktuální evidence: [docs/project-state.md](docs/project-state.md). Stavy: IMPLEMENTOVÁNO · NEIMPLEMENTOVÁNO · IZOLOVANĚ OVĚŘENO · PROVOZNĚ OVĚŘENO · NASAZENO · NEOVĚŘENO.

## Dokumentace

| Dokument | Obsah |
| --- | --- |
| [docs/project-state.md](docs/project-state.md) | **aktuální stav projektu** (začni zde) |
| [docs/implementation-status.md](docs/implementation-status.md) | stav podle oblastí |
| [docs/next-steps.md](docs/next-steps.md) | konkrétní další úkoly |
| [docs/troubleshooting.md](docs/troubleshooting.md) | problémy a diagnostika |
| [docs/session-log.md](docs/session-log.md) | milníky |
| [docs/operations.md](docs/operations.md) | adresáře, instalace, záloha, diagnostika, ruční registrace přijímačů |
| [INSTALLATION.md](INSTALLATION.md) | instalační příručka podle skriptů |
| [docs/architecture.md](docs/architecture.md) | služby, sítě, adresáře, tok dat |
| [docs/decisions.md](docs/decisions.md) | architektonická rozhodnutí |
| [docs/database-design.md](docs/database-design.md) | schéma PostgreSQL a role |
| [docs/data-contract.md](docs/data-contract.md) | **trvalý datový kontrakt** (HW, firmware, transport, DB) |
| [docs/data-ingestion.md](docs/data-ingestion.md) | jednotný příjem (ESP, ACRIOS, …) |
| [docs/security.md](docs/security.md) | bezpečnostní model |
| [docs/backup-strategy.md](docs/backup-strategy.md) | návrh záloh a obnovy |
| [docs/checks.md](docs/checks.md) | co pokrývají testy |
| [docs/implementation-plan.md](docs/implementation-plan.md) | dlouhodobý fázový plán |
| [docs/firmware-design.md](docs/firmware-design.md) | návrh firmwaru ESP |
| [docs/external-changes.md](docs/external-changes.md) | změny mimo repozitář (E1–E7) |

## Rychlý přehled

```bash
sudo ./scripts/init.sh                  # adresáře a kopie souborů bez tajemství
sudo ./scripts/build-wmbusmeters.sh     # vlastní image z runtime build contextu; službu nespouští
sudo ./scripts/test-wmbusmeters.sh      # jednorázová kontrola sestaveného image
sudo ./scripts/update-env.sh            # vytvoří nebo doplní runtime .env
sudo ./scripts/check-env.sh             # ověří .env, nic nemění
sudo ./scripts/create-dashboard-user.sh # heslo dashboardu, mimo Git
sudo ./scripts/deploy.sh                # sítě, Traefik, CrowdSec a sjv-backup
sudo ./scripts/init-backup.sh           # jednorázové založení Restic repozitáře (ne start plánovače)
sudo ./scripts/post-deploy.sh           # registrace bouncer klíče, klíč se nevypíše
sudo ./scripts/rotate-traefik-logs.sh   # copytruncate access.log, bez Dockeru
./scripts/test.sh                       # testy; recovery/ACK sweep/meter-key v dočasném Docker image
```

## Pravidla repozitáře

- Runtime `.env`, klíče, certifikáty ani data nepatří do Gitu. Hlídá to `.gitignore` a `test.sh`.
- Konfigurační zdroj veřejných jmen je jen runtime `.env` (`SJV_DOMAIN`, `MQTT_HOSTNAME`). Šablona má `example.com` / `mqtt.example.com`. Oficiální MQTT hostname a důvod změny: [docs/operations.md](docs/operations.md) / [docs/architecture.md](docs/architecture.md).
- Do produkčního kontejneru patří jen runtime programy služby. Testovací a vývojové nástroje zůstávají na hostiteli nebo v `Dockerfile.test`. Matice je v [INSTALLATION.md](INSTALLATION.md#důležité-programy).
- PostgreSQL je dlouhodobý zdroj pravdy; uchovávají se původní telegramy. ESP nešifruje AES klíče měřidel.
- Dokumentace je česky, kód a komentáře anglicky, názvy souborů v `docs/` malými písmeny.
- Pracovní postup: ChatGPT analyzuje, navrhuje změny a kontroluje výsledky. Cursor na notebooku upravuje zdrojové soubory a dokumentaci a testy nespouští. Notebook kontroluje diff a Git stav. Testy a integrační ověření se spouštějí na VPS. Commit a push až po kontrole a výslovném schválení.
