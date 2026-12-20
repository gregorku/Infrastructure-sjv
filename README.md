# Infrastructure-sjv

Informační systém SJV: sběr odečtů měřidel (wM-Bus), aplikace pro členy a správu, zálohy. Běží jako Docker stack v Incus kontejneru `sjv-monitoring`. Veřejné jméno je hodnota `SJV_DOMAIN` v runtime `.env`.

**Výchozí bod pro pokračování práce:** [docs/project-state.md](docs/project-state.md) — co je hotové, otestované, nasazené, co chybí a nejbližší krok.

Stav: etapa **B2** v historickém fázovém označení záloh zůstává; aktuální dlouhodobá práce je etapa A na testovacím VPS. Testovací data se do produkce nepřenášejí. `deploy.sh` spouští Traefik, CrowdSec a `sjv-backup`. PostgreSQL a Mosquitto jsou v Compose, ale deploy je nespouští. Doložení 20. 12. 2026: testovací PostgreSQL running a healthy, migrace `0031`, lokální příprava, full backup a denní snapshot; N2 OPEN, protože kontrola integrity a obnova chybí. Zdroj `app/backend` (ingest, klíče, Alembic, `sjv_collector`) existuje; collector je izolovaně otestovaný a v Compose startu nenasazený. Produkční aplikační služby v Compose zatím nejsou. Cílová databáze je PostgreSQL 19.0. Aktuální HEAD a evidence: [docs/project-state.md](docs/project-state.md).

## Dokumentace

| Dokument | Obsah |
| --- | --- |
| [docs/project-state.md](docs/project-state.md) | **aktuální stav projektu** (začni zde) |
| [docs/implementation-status.md](docs/implementation-status.md) | stav podle oblastí |
| [docs/next-steps.md](docs/next-steps.md) | konkrétní další úkoly |
| [docs/troubleshooting.md](docs/troubleshooting.md) | problémy a diagnostika |
| [docs/session-log.md](docs/session-log.md) | milníky |
| [docs/operations.md](docs/operations.md) | adresáře, instalace, záloha, diagnostika |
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
