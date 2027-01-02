# Infrastructure-sjv

Informační systém SJV: sběr odečtů měřidel (wM-Bus), aplikace pro členy a správu, zálohy. Běží jako Docker stack v Incus kontejneru `sjv-monitoring`. Veřejné jméno je hodnota `SJV_DOMAIN` v runtime `.env`.

**Výchozí bod pro pokračování práce:** [docs/project-state.md](docs/project-state.md) — co je hotové, otestované, nasazené, co chybí a nejbližší krok.

Stav: aktuální práce probíhá na produkčním VPS. Hostname `sjv-monitoring` sám o sobě prostředí neurčuje; testovací a produkční server mohou mít stejný hostname. Historické záznamy o testovacím VPS zůstávají datované. Historické označení B2 zůstává u instalačních postupů záloh. Testovací data se do produkce nepřenášejí. `deploy.sh` spouští Traefik, CrowdSec a `sjv-backup`. PostgreSQL, Mosquitto a collector jsou v Compose, ale deploy je nespouští. Include collectoru neznamená spuštění. Zdrojový kód má Alembic head `0043_decode_d5_allowlist`. Migrace 0042 a 0043 jsou ve zdrojovém kódu · **IMPLEMENTOVÁNO · NEOVĚŘENO**. Dne 30. 12. 2026 úspěšně proběhl izolovaný integrační testovací běh až do 0039 · **IMPLEMENTOVÁNO · IZOLOVANĚ OVĚŘENO**. Izolované ověření není nasazení na živou databázi a nedokládá head 0043. Alembic head produkční databáze je **NEOVĚŘENO**. SQL kontrola počtů telegramů head 0043 nedokládá. Historický poslední doložený stav živé testovací databáze `sjv` je `0034_provision_role` · ověřeno 28. 12. 2026; tento údaj se na produkční databázi nepřenáší. Historické izolované ověření `0032_building_entrances` zůstává datované 22. 12. 2026. Doložení 20. 12. 2026: testovací PostgreSQL running a healthy, živá migrace tehdy `0031`, lokální příprava, full backup, denní snapshot, N2, `restic check` a `pgbackrest verify`. Obnova celého Restic snapshotu zůstává otevřená. Zdroj `app/backend` (ingest, klíče, Alembic, `sjv_collector`) existuje. Collector je IZOLOVANĚ OVĚŘENO. Historicky 28. 12. 2026 byl collector na testovacím VPS nasazený. Dne 31. 12. 2026 na produkčním VPS collector zpracoval zprávy z `esp32-test`, dokončil databázové transakce TX1 a TX2 a publikoval Application ACK. Produkční databáze měla podle SQL kontroly 2 699 uložených telegramů z 90 různých měřidel. Tento produkční příjem a uložení telegramů je **PROVOZNĚ OVĚŘENO** k 31. 12. 2026. Aktuální stav běžícího collectoru zůstává samostatně ověřitelný stav. Kompletní dekódování telegramů, runtime decode worker a ukládání dekódovaných odečtů a Sontex HCA zůstávají **NEIMPLEMENTOVÁNO**. Cesta příjmu končí `decode_queue`. Instalační integrace vlastního image `infrastructure-sjv/wmbusmeters:3.1.1-sontex868` je ve zdrojích. Dne 31. 12. 2026 byl image sestaven na aktuálním produkčním VPS po opravě závislosti Zlib a chyby SIGPIPE 141. Samostatný `test-wmbusmeters.sh` zatím neprošel: smoke test, kontrola verze a driver `sontex868` prošly, veřejný telegram selhal na `set_date` s `BAD_RULE_SET_DAY(...)` místo očekávaného `01.07.`. Hexadecimální mapa `SET_DAY` je NEOVĚŘENO. Samotná image není funkční integrační pipeline. Aplikační registrace měřidel chybí. Web se teď neimplementuje; UI až etapa D po etapě C. Přijímače se do té doby registrují ručně: MQTT účet přes `scripts/mqtt-users.sh` a zvlášť databázové záznamy. Historická evidence 28. 12. 2026 z testovacího VPS: MQTT účet `esp32-test` existoval a databázová registrace na tehdejší testovací DB byla ověřená. Dne 31. 12. 2026 collector na produkčním VPS zpracoval zprávy z `esp32-test`. Testovací databázové počty se do produkční evidence nepřenášejí. Identita zavedeného měřidla a přijímače zůstává trvale ([R44](docs/decisions.md)); vyřazení ji nemaže. Připravené měřidlo má `status = active` a dosud nemá žádnou instalaci. Aktivní měřidlo má `status = active` a otevřenou instalaci. Historické má `status = retired`, nebo `status = active`, již bylo instalováno a nyní nemá otevřenou instalaci. NULL nebo neplatný `status` se do těchto kategorií nezařadí. Denní historie spotřeby se řídí R39. Ostatní provozní a technická data mají vlastní cyklickou retenci. R39 se nemění. Cílová databáze je PostgreSQL 19.0. Aktuální evidence: [docs/project-state.md](docs/project-state.md). Stavy: IMPLEMENTOVÁNO · NEIMPLEMENTOVÁNO · IZOLOVANĚ OVĚŘENO · PROVOZNĚ OVĚŘENO · NASAZENO · NEOVĚŘENO.

## Dokumentace

| Dokument | Obsah |
| --- | --- |
| [docs/project-state.md](docs/project-state.md) | **aktuální stav projektu** (začni zde) |
| [docs/implementation-status.md](docs/implementation-status.md) | stav podle oblastí |
| [docs/next-steps.md](docs/next-steps.md) | konkrétní další úkoly |
| [docs/troubleshooting.md](docs/troubleshooting.md) | problémy a diagnostika |
| [docs/session-log.md](docs/session-log.md) | milníky |
| [docs/operations.md](docs/operations.md) | adresáře, instalace, záloha, diagnostika, ruční registrace přijímačů |
| [docs/manual-meter-reading.md](docs/manual-meter-reading.md) | ruční vložení kumulativního odečtu měřidla do PostgreSQL |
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
sudo apt-get update                     # Debian prostředí skriptů SJV, ne fyzický NixOS hostitel
sudo apt-get install -y jq              # hostitelský jq; test ho neinstaluje a bez něj skončí chybou
sudo ./scripts/test-wmbusmeters.sh      # jednorázová kontrola sestaveného image; potřebuje jq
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
- Hostitelský D5 runtime vyžaduje `uv` ve verzi z [`.uv-version`](.uv-version); aktuální hodnota je 0.14.0. Notebook používá systémový `uv` z NixOS. Cursor nesmí přednostně používat vlastní nekompatibilní binárku. NixOS konfigurace musí být připnutá na revizi Nixpkgs, která obsahuje `uv` 0.14.0; konkrétní revize v tomto checkoutu doložená není. VPS v Debian Incus kontejneru `sjv-monitoring` musí mít `uv` 0.14.0 před instalací D5 runtime. D5 instalátor jinou verzi odmítne a `uv` automaticky nestahuje ani neaktualizuje. `uv.lock` musí být synchronizovaný s `pyproject.toml`. Hostitelská instalace D5 závislostí používá `--frozen`. Sestavení Docker image `app/backend/Dockerfile.test`, `app/backend/Dockerfile.import` a `app/collector/Dockerfile` bere `uv` z pinu v Dockerfile, dnes `ghcr.io/astral-sh/uv:0.9.7` s digestem. Tento zápis ten pin neměnil a netvrdí, že Docker buildy používají 0.14.0, dokud nebude ověřena konkrétní image a digest. `uv` do runtime aplikačních kontejnerů nepatří. Runtime D5 používá připravený venv a `uv` při běžném běhu nevyžaduje. **OVĚŘENO:** `uv.lock` pomocí `uv` 0.14.0 a `uv lock --check`. **NAINSTALOVÁNO:** venv `/opt/sjv-decode-d5/venv` na VPS. URL přípravná jednotka a D5 systemd jednotka zatím nainstalované nejsou. Instalace jednotek, až k ní dojde: `sudo ./scripts/install-decode-d5-systemd.sh`. **NEPROVEDENO:** skutečné dekódování telegramů `3082` a `7447`. Runtime kopie `.env.example` se na VPS lišila od Git šablony a `update-env.sh` proto odmítl pokračovat. Šablonu srovná `init.sh`; samotný `update-env.sh` tento rozdíl nevyřeší.
- PostgreSQL je dlouhodobý zdroj pravdy; uchovávají se původní telegramy. ESP nešifruje AES klíče měřidel.
- Dokumentace je česky, kód a komentáře anglicky, názvy souborů v `docs/` malými písmeny.
- Pracovní postup: ChatGPT analyzuje, navrhuje změny a kontroluje výsledky. Cursor na notebooku upravuje zdrojové soubory a dokumentaci a testy nespouští. Notebook kontroluje diff a Git stav. Testy a integrační ověření se spouštějí na VPS. Commit a push až po kontrole a výslovném schválení.
