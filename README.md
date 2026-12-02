# Infrastructure-sjv

Informační systém SJV: sběr odečtů měřidel (wM-Bus), aplikace pro členy a správu, zálohy. Běží jako Docker stack v Incus kontejneru `sjv-monitoring`. Veřejné jméno je hodnota `SJV_DOMAIN` v runtime `.env`.

Stav: etapa B2 (bezpečná lokální příprava a vzdálený plánovač). `deploy.sh` spouští Traefik, CrowdSec a `sjv-backup`; PostgreSQL zůstává vypnuté. `scripts/backup.sh` publikuje přípravu pod `preparations/<preparation_id>` a jediným vlastníkem denního Restic snapshotu je plánovač. Aplikace a MQTT zatím nejsou implementované. Cílová databáze je PostgreSQL 19.0.

## Dokumentace

| Dokument | Obsah |
| --- | --- |
| [docs/decisions.md](docs/decisions.md) | rozhodnutí 1–32, revize R1–R32, R33–R35 a otevřené body |
| [docs/architecture.md](docs/architecture.md) | služby, sítě, adresáře, tok dat |
| [docs/database-design.md](docs/database-design.md) | schéma PostgreSQL a role |
| [docs/data-ingestion.md](docs/data-ingestion.md) | jednotný příjem: ESP, ACRIOS, další koncentrátory a importy |
| [docs/security.md](docs/security.md) | bezpečnostní model |
| [docs/backup-strategy.md](docs/backup-strategy.md) | zálohy a obnova |
| [docs/external-changes.md](docs/external-changes.md) | změny mimo repozitář (E1–E7) |
| [docs/firmware-design.md](docs/firmware-design.md) | návrh firmwaru ESP |
| [docs/implementation-plan.md](docs/implementation-plan.md) | fáze implementace |
| [INSTALLATION.md](INSTALLATION.md) | instalační a provozní příručka podle současných skriptů |
| [docs/operations.md](docs/operations.md) | adresáře, `.env`, CrowdSec, záloha a obnova |
| [docs/checks.md](docs/checks.md) | kontroly a testy |

## Rychlý přehled

```bash
sudo ./scripts/init.sh                  # adresáře a kopie souborů bez tajemství
sudo ./scripts/update-env.sh            # vytvoří nebo doplní runtime .env
sudo ./scripts/check-env.sh             # ověří .env, nic nemění
sudo ./scripts/create-dashboard-user.sh # heslo dashboardu, mimo Git
sudo ./scripts/deploy.sh                # sítě, Traefik, CrowdSec a sjv-backup
sudo ./scripts/init-backup.sh           # jednorázové založení současného repozitáře, bez plánovače
sudo ./scripts/post-deploy.sh           # registrace bouncer klíče, klíč se nevypíše
sudo ./scripts/rotate-traefik-logs.sh   # copytruncate access.log, bez Dockeru
./scripts/test.sh                       # offline testy, bez rootu a bez Docker démona
```

Příručka je [INSTALLATION.md](INSTALLATION.md). Adresáře, politika `.env` a obnova pgBackRest jsou v [docs/operations.md](docs/operations.md).

## Pravidla repozitáře

- Runtime `.env`, klíče, certifikáty ani data nepatří do Gitu. Hlídá to `.gitignore` a `test.sh`.
- Veřejné domény jsou jen v runtime `.env` (`SJV_DOMAIN`, `MQTT_HOSTNAME`). V Gitu zůstávají dokumentační hodnoty `example.com` a `mqtt.example.com`.
- Do produkčního kontejneru patří jen runtime programy služby. Testovací a vývojové nástroje zůstávají na hostiteli nebo v `Dockerfile.test`. Matice je v [INSTALLATION.md](INSTALLATION.md#důležité-programy).
- Dokumentace je česky, kód a komentáře anglicky, názvy souborů v `docs/` malými písmeny.
