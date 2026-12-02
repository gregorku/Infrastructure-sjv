# Troubleshooting

Evidence problémů a ověřených řešení. Domněnky nejsou potvrzené příčiny.  
Související: [project-state.md](project-state.md) · [operations.md](operations.md) · [backup-strategy.md](backup-strategy.md) · [next-steps.md](next-steps.md)

---

## restic-daily-zero-files

### Příznaky

- Kontejner `sjv-backup` běží.
- Denní úloha končí chybou / neúspěchem.
- Restic může vytvořit snapshot a zároveň varovat, že alespoň jeden zdrojový soubor nelze přečíst.
- Zpracováno **0 souborů**.
- WAL úloha přeskočena, protože archiv neobsahuje soubory.

Zdroj: provozní hlášení VPS **2026-12-02** (commit reportován `952da4e`). Tento audit VPS znovu neprohlížel.

### Dotčená komponenta

`sjv-backup` (`backup/sjv-backup.sh`, `compose/30-backup.yml`), lokální příprava (`scripts/backup.sh`), pgBackRest archiv.

### Příčina

**NEOVĚŘENO** (více možných příčin najednou).

Hypotézy k ověření (ne potvrzené):

1. Chybí platný `preparations/current` → denní běh nemá přípravu.
2. Cesty v přípravě / `pgbackrest` nečitelné pro proces v kontejneru (uid root, ale mount `:ro` a práva hostitele).
3. Prázdný nebo nekompletní obsah zdrojů → Restic „úspěšný“ snapshot bez dat.
4. WAL skip je **očekávatelný**, pokud `sjv-postgresql` neběží a archiv je prázdný.

### Diagnostika (navrhovaný postup)

Bez změny produkčních dat:

1. `docker logs sjv-backup` — denní JSON stav v `/docker-data/infrastructure-sjv/state/`.
2. `ls -la /docker-data/backups/infrastructure-sjv/preparations/` — existence `current` a cílového `<id>`.
3. `sudo ./scripts/backup.sh status` (dle `--help`: `run|status`) — stav přípravy.
4. Oprávnění `pgbackrest/` a `preparations/` vs. root v kontejneru.
5. Nebrat samotný fakt snapshot ID jako úspěch; kontrolovat `last-restorable` / počet souborů.

### Další krok

**N1** v [next-steps.md](next-steps.md): na VPS zjistit konkrétní příčinu; paralelně **N2** (`backup.sh run`) pokud chybí `current`.

### Oprava

Zatím **neprovedena** (tento úkol je jen dokumentace).

### Ověření hotovo když

Denní běh se stavem úspěchu, **nenulový** počet zpracovaných souborů, aktualizovaný `state/sjv-backup-last-restorable.json`, opakovaný běh bez varování o nečitelných zdrojích. Samotné snapshot ID nestačí.

### Stav

**OTEVŘENO**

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
