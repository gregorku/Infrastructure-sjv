# Strategie zálohování

Zálohování je kritická část projektu. Projekt nelze označit za dokončený bez úspěšného testu obnovy a bez měřeného DR testu, který splní RTO.
Závazný rámec dvou umístění a rozlišení stavů ověření: **R39** v [decisions.md](decisions.md) a [data-contract.md](data-contract.md). Aktuální provozní stav: [project-state.md](project-state.md).
Oddělení testovacího a produkčního prostředí: historické **R42** v [decisions.md](decisions.md). Aktuální práce probíhá na produkčním VPS. Hostname `sjv-monitoring` sám o sobě prostředí neurčuje.

## Testovací a produkční zálohy

- Aktuální práce probíhá na produkčním VPS. Historické zálohy z 20. a 27. 12. 2026 patří tehdejšímu testovacímu VPS a zůstávají datované. Samy o sobě nedokládají aktuální produkční zálohování.
- Produkční prostředí má mít **vlastní** zálohování. Produkční databáze nesmí být závislá na historické testovací databázi. Stav produkčního zálohování k 31. 12. 2026 je **NEOVĚŘENO**.
- Testovací a produkční záložní stromy, restic identity a secrets musí zůstat oddělené. Produkční secrets se z testovacích hesel neodvozují přenosem.
- Zálohování musí zůstat samostatně evidované: lokální příprava, Restic a skutečný obsah, pgBackRest full backup a archivace WAL, retenční politika, kontrola integrity, ověřená obnova a postup obnovy po výpadku.
- Testovací záloha se do produkce neobnovuje. Produkční databáze vzniká z projektových migrací. Historický požadavek R42 na obnovení testovací databáze v produkci je nahrazený rozhodnutím z 20. 12. 2026 v [decisions.md](decisions.md#doplnění-20-12-2026-testovací-data-se-do-produkce-nepřenášejí).
- Runbook [Úplná obnova na novém VPS](#úplná-obnova-na-novém-vps) řeší ztrátu nebo kompromitaci hostitele. **Není** totéž co historický produkční přechod podle R42 a etap A–D.
- **Historický stav záloh 27. 12. 2026:** lokální příprava `20261227T203228Z-1087011-15826` a navazující Restic snapshot `44f173ce63914881a13e495b45893d6a0d55d4331e989f78baf6d31165471f16` jsou doložené na tehdejším testovacím VPS. Jde o úspěšnou tvorbu snapshotu a evidenci jeho identity. Není to test obnovy a neuzavírá DR testy. Aktuální stav produkčního zálohování je **NEOVĚŘENO**. Detail: [Provozní evidence 27. 12. 2026](#provozní-evidence-27-12-2026).
- **Stav 20. 12. 2026:** PostgreSQL je running a healthy. Stanza `sjv` je vytvořená a kontrola úspěšná. WAL archivace je úspěšná. Lokální příprava a denní Restic snapshoty jsou provozně doložené. `restic check` a `pgbackrest --stanza=sjv --repo=1 verify` jsou **PROVOZNĚ OVĚŘENO**. N2 restore test je **HOTOVO · PROVOZNĚ OVĚŘENO NA TESTOVACÍM VPS**: run_id `20261220T132156Z-368518`, backup_label `20261220-120257F`, fyzická obnova, `pg_amcheck` a logická obnova dumpu. N2 ani kontroly repository neověřují obnovu celého Restic snapshotu. Produkční záložní cíl ani postup přechodu **nejsou** hotové. Tato evidence zůstává historická a používá starší přípravu než 27. 12. 2026.

**Denní historie:** tabulky `meter_daily_values` (trvale, dešifrované včetně carry-forward) a `raw_telegram_daily` (cílová retence 36 měsíců) jsou součástí PostgreSQL a tedy **pravidelné zálohy pgBackRest + vzdálený Restic**. Samostatný export denní historie se nezavádí. Obnova historie = obnova DB / PITR dle této strategie. Denní snapshoty, kontroly integrity a N2 restore test 20. 12. 2026 jsou doložené. Obnova celého Restic snapshotu, PITR na zvolený čas a DR test zůstávají k ověření.

## Dvě záložní umístění

### A. Provozovaný VPS — lokální strom

- **Cesta:** `/docker-zaloha/backups/infrastructure-sjv` (`BACKUP_LOCAL_DIR` v `scripts/config.sh` a `.env.example`). `/docker-zaloha` je samostatný Incus storage volume, oddělený od `/docker-data`.
- **Účel:** pgBackRest repo, lokální přípravy (`preparations/`), layout pro dumpy a soubory stacku.
- **Ověřeno v kódu/docs:** cesta, layout, skripty `backup.sh` / `sjv-backup`, Compose mounty.
- **Provozně doloženo 27. 12. 2026 na testovacím VPS:** lokální příprava `20261227T203228Z-1087011-15826` a Restic snapshot `44f173ce63914881a13e495b45893d6a0d55d4331e989f78baf6d31165471f16`. Jde o tvorbu snapshotu, ne o obnovu.
- **Historicky doloženo 20. 12. 2026:** lokální příprava, pgBackRest full backup, PostgreSQL dump, denní Restic snapshoty, N2 restore test zálohy `20261220-120257F` a `pgbackrest --stanza=sjv --repo=1 verify` PASS, **PROVOZNĚ OVĚŘENO**.
- **Neověřeno provozně:** obnova celého Restic snapshotu, PITR na zvolený čas a produkční obnova.

### B. Samostatný PC server — vzdálená Restic kopie

- **Účel:** šifrovaná kopie mimo disk VPS (3-2-1 „mimo lokalitu“).
- **Doložený návrh:** `domaPcServer` + MikroTik DNAT (E5) + `rest-server --append-only` (E6); klient VPS `sjv-backup`.
- **Příklad URL v dokumentaci** (`rest:https://infrastructure-sjv@10.100.101.12:8000/…`) je **vzor**, ne potvrzená produkční adresa.
- **Provozně doloženo 27. 12. 2026:** snapshot `44f173ce63914881a13e495b45893d6a0d55d4331e989f78baf6d31165471f16` s tagem `sjv-daily-prep-20261227T203228Z-1087011-15826`. To není ověřená obnova ze vzdálené Restic kopie.
- **Historicky doloženo 20. 12. 2026:** starší částečný snapshot `6ed56e7ca14702e44cac0d1483ef29e4a27ef5c39e7d186824264882dc5ba951` a novější snapshot `b482eacc955644452a2b35200bc22b5257eec36e0432ad6a687400d95c90f015` s kompletní složkou backupu `20261220-120257F`. `restic check` PASS, 1116/1116 snapshotů, bez chyb. N2 restore test obnovil lokální pgBackRest zálohu `20261220-120257F`. To není ověřená obnova ze vzdálené Restic kopie ani obnova celého Restic snapshotu.
- **Neověřeno / k doplnění:** LAN IP PC, porty, že rest-server běží jako dlouhodobě ověřený cíl, ověřená obnova ze vzdálené kopie.
- **Mimo správu projektu (rozhodnutí 4):** případná další domácí kopie nad rámec rest-server cíle.

Stavy: infrastruktura připravena ≠ záloha nakonfigurována ≠ záloha úspěšně provedena ≠ obnova ověřena. Snapshot ≠ úspěch.

## Cíle

| Parametr | Cíl | Jak se ověřuje |
| --- | --- | --- |
| RPO | cíl běžného provozu do 15 minut | Alarm, když je vzdálený snapshot `wal` starší než 15 minut. Během dlouhé denní úlohy Resticu to není záruka |
| RTO | ≤ 4 hodiny | Měřený DR test: úplná obnova na novém VPS bez přístupu k původnímu |
| Ochrana proti mazání | Kompromitovaný VPS nesmaže existující vzdálenou restic kopii | Append-only `rest-server`, ověřené testem ve fázi 3 |
| Obnova bez VPS | Ano | Obnovovací sada a domácí server stačí k obnově do nového prostředí |

## Architektura 3-2-1

```text
                 VPS: Incus kontejner sjv
  ┌──────────────────────────────────────────────────────────────────┐
  │ sjv-postgresql ── archive-push (async) ──► pgBackRest repo1        │ kopie 1: živá DB
  │                         /docker-zaloha/backups/infrastructure-sjv/pgbackrest
  │ scripts/backup.sh ──► …/preparations/<preparation_id>              │ lokální příprava
  │   dumps/, files/, backup-manifest.json; current je atomický marker  │ (stejný disk!)
  └── sjv-backup: tag daily + sjv-daily-prep-<id>, tag wal (archive/) ┘
                              │ WireGuard wg1 → MikroTik doma (DNAT) → LAN
                              ▼
  domaPcServer: rest-server --append-only --private-repos (TLS, htpasswd)
       vzdálená restic kopie na jiném místě
       └── restic forget/prune spouští jen domácí server, mimo skripty VPS
```

- **Tři kopie v rozsahu projektu:** živá DB, lokální zálohy na disku VPS, vzdálená restic kopie předaná na `rest-server`.
- **Dvě média:** disk VPS a úložiště `rest-server` na domácím serveru. Lokální zálohy leží na samostatném Incus volume `/docker-zaloha`, odděleně od živých dat na `/docker-data`. Chrání před logickou chybou a urychlí běžnou obnovu, ale ne před ztrátou VPS.
- **Jedna kopie mimo lokalitu:** vzdálená restic kopie na domácím serveru.
- **Neměnnost vzdálené kopie:** append-only `rest-server`. VPS do něj zapisuje a čte, mazat ani přepisovat ho nemůže.
- **Mimo rozsah projektu:** domácí server může držet další záložní kopii. Instalace Infrastructure-sjv na VPS ji nespravuje, skripty a služby projektu ji neobsluhují a není součástí implementace ani provozní odpovědnosti. Způsob jejího vytváření, ukládání, šifrování, snapshotování, retence a obnovy tato dokumentace neurčuje a negarantuje.

## Komponenty

### pgBackRest (PITR)

- Stanza `sjv`, repozitář `repo1` v `/docker-zaloha/backups/infrastructure-sjv/pgbackrest`.
- `archive_mode = on`, `archive_command = 'pgbackrest --stanza=sjv archive-push %p'`, `archive-async = y`, `archive_timeout = 60s`.
- Plná záloha v neděli, rozdílová v ostatní dny (`backup.sh`).
- `repo1-retention-full = 2`, takže okno PITR je nejméně 7 a obvykle až 14 dní. Pro garantovaných 14 dní lze retenci zvýšit na 3. Rozhodne se podle velikosti DB.
- **Automatické expire je vypnuté** (`expire-auto = n`). `scripts/backup.sh` `pgbackrest expire` nevolá, takže WAL potřebné k obnově nemaže. Expire až po potvrzeném vzdáleném snapshotu zůstává samostatný krok ([Konzistence](#konzistence-vzdálené-kopie)).
- Lokální repozitář není šifrovaný pgBackRestem. Leží na stejném disku jako DB a mimo VPS ho šifruje restic. Obnova pak nepotřebuje další heslo.
- PostgreSQL běží s `--data-checksums` (převzato z reference).
- Verze je pgBackRest 2.60.1 nad PostgreSQL 19.0 (R33). `PG_CONTROL_VERSION` 1905 a `XLOG_PAGE_MAGIC` 0xD122 se shodují s vydáním 19.0. Poznámky k 2.60.1 jmenují 19rc2. Konstanta katalogu v nástroji je 202605131 a vydání 19.0 má 202610061. Běh čte číslo katalogu z `pg_control`. Izolovaný test 20. 11. 2026 dokončil `stanza-create`, `check`, plnou zálohu 30,3 MB (1 273 souborů), archivaci WAL a obnovu do samostatného clusteru s `archive_mode=off` a repozitářem jen pro čtení. `scripts/backup.sh` umí stejné kroky spustit v kontejneru a v offline testech je zastupují jen náhradní příkazy. Doložení 20. 12. 2026 na testovacím VPS: stanza `sjv` vytvořená, kontrola úspěšná, WAL archivace úspěšná, pgBackRest full backup `20261220-075833F` a `pgbackrest --stanza=sjv --repo=1 verify` PASS, **PROVOZNĚ OVĚŘENO**. N2 20. 12. 2026 ověřil testovací obnovu zálohy `20261220-120257F` do samostatného clusteru. `pgbackrest expire`, PITR na zvolený čas, `restore.sh`, obnova celého Restic snapshotu a vzdálená obnova ověřené nejsou. Postup je v [operations.md](operations.md#záloha-a-obnova-postgresql).

### Denní logický dump

`pg_dump -Fc` do `…/preparations/<preparation_id>/dumps/sjv-<UTC>.dump`:

- `scripts/backup.sh` kontroluje hlavičku `PGDMP` a soubor bez ní smaže. `sha256` zatím nezapisuje.
- Návrh drží lokálně 7 dumpů. Skript staré dumpy nemaže, aby nespouštěl retenci.

Slouží k obnově nezávislé na verzi PostgreSQL a pgBackRest a k ročním zálohám.

### Soubory stacku

Kopie do `…/preparations/<preparation_id>/files/`:

- runtime `.env`,
- `dynamic-security.json` Mosquitta,
- `acme.json` (kvůli rate limitům Let's Encrypt při obnově),
- KEK, `dashboard.htpasswd` Traefiku, bouncer klíč CrowdSec,
- `state/`.

`scripts/backup.sh` kopíruje runtime `.env` a, když už existují, `acme.json`, `dashboard.htpasswd` a bouncer klíč CrowdSec do pracovní přípravy. Po úspěšném dokončení atomicky zveřejní adresář a marker `preparations/current`. Manifest `backup-manifest.json` obsahuje pouze metadata a musí mít stav `ready`; neúplná nebo chybná příprava marker nezmění. `app-kek` kopíruje jen tehdy, když soubor už existuje, a jen když má 32 bajtů. Chybí-li a v `meters.aes_key_enc` už nějaký záznam je, příprava je neúplná. `restic-key-password` do `files/` nepatří a skript ho nekopíruje. `dynamic-security.json` zatím nekopíruje (Mosquitto ještě není v denním běhu); po zprovoznění brokeru musí být součástí přípravy / restic zálohy — soubor drží provozní MQTT hashe a nesmí chybět při obnově.

Adresář má práva `700` a šifruje se až v resticu. Git repozitář se nezálohuje, je na GitHubu.

### Restic (vzdálená kopie)

- Repozitář `rest:https://infrastructure-sjv@10.100.101.12:8000/infrastructure-sjv/`. Při `--private-repos` musí cesta začínat jménem uživatele `rest-server`. HTTP heslo a šifrovací heslo jsou dva různé údaje. Rozdíl je v [Hesla a přístupové údaje](#hesla-a-přístupové-údaje). Do logů se nepíšou.
- Certifikát `rest-server` je `/docker-data/infrastructure-sjv/secrets/restic-rest-server.crt`, v kontejneru jen pro čtení. Restic 0.19.1 má `--cacert` jako globální volbu, takže ho služba předává před `backup` i před `snapshots`. Ověření TLS se nevypíná.
- Bez neprázdného `RESTIC_REST_PASSWORD` plánovač zůstane nečinný a Restic nespustí. Chybějící heslo se do logu ani do stavového JSON nezapisuje.
- Restic 0.19.1 běží jako trvalá služba `sjv-backup` (`compose/30-backup.yml`) na síti `sjv-egress`, bez publikovaného portu. Oficiální image je jen jednorázová binárka, proto má služba vlastní image se stejným binárním souborem a plánovačem. Zálohované adresáře jsou připojené jen pro čtení. Na hostitele se Restic neinstaluje.
- Restic 0.19.1 při uživateli v URL ignoruje `RESTIC_REST_PASSWORD` (issue 22035). Když URL uživatelské jméno obsahuje, služba ho pro proces klienta oddělí a nastaví `RESTIC_REST_USERNAME`. Když ho URL neobsahuje, ponechá `RESTIC_REST_USERNAME` z prostředí. Prázdné zůstane jen tehdy, když není ani v URL, ani v prostředí. Hodnota v `.env` se nemění, heslo REST zůstává v `RESTIC_REST_PASSWORD` a heslo klíče jde dál jen přes `RESTIC_PASSWORD_FILE`. Heslo se do URL ani do logu nedává.
- Prvotní založení tohoto repozitáře je `sudo ./scripts/init-backup.sh`, po `deploy.sh` a před `post-deploy.sh`. V kontejneru běží jen `init-repository`: nejdřív přečte konfiguraci, existující repozitář znovu nezakládá a plánovač nespouští. `restic init` se spustí jen při kódu 10 a přesně třech řádcích diagnostiky chybějícího repozitáře. Chyba připojení, TLS, HTTP 401 nebo šifrovacího hesla `init` nespustí. `restic init` založí jeden klíč z obsahu `restic-key-password`. Jméno klíče nepředává a `restic key add` nevolá. Obnova po kompromitaci je krok 11 níže.

### Hesla a přístupové údaje

| Proměnná / soubor | Účel | Umístění | Kdo a kdy jej používá |
| --- | --- | --- | --- |
| `RESTIC_REPOSITORY` | Adresa repozitáře. Validátor vyžaduje `rest:https://infrastructure-sjv@HOST:PORT/infrastructure-sjv/` a heslo v URL odmítne. | Runtime `.env` v `/docker-data/stacks/infrastructure-sjv/.env`, politika `user`. | Compose ji předá do `sjv-backup`. `prepare_repository()` z ní před každým voláním Resticu uživatelské jméno vyjme. |
| `RESTIC_REST_USERNAME` | Uživatelské jméno HTTP Basic autentizace k REST serveru. | V `.env` není. Compose ji nepředává. Proces ji nastaví z uživatelského jména v URL. Když URL jméno nemá, ponechá hodnotu, která už v procesu je. | `cat config`, `init`, `backup` a kontrola posledního snapshotu. Do `.env` se nepřidává: validátor neznámou proměnnou odmítne. |
| `RESTIC_REST_PASSWORD` | Heslo téže HTTP Basic autentizace. Obsah repozitáře nešifruje. Nejméně 16 znaků, když je adresa vyplněná. | Runtime `.env`, politika `user`. | Compose ho předá do kontejneru. Restic 0.19.1 ho načte jen tehdy, když URL neobsahuje ani jméno, ani heslo. |
| `RESTIC_PASSWORD` | Proměnná, ze které Restic umí číst šifrovací heslo. Projekt ji nepoužívá a před Resticem ji maže. | V `.env` ani v Compose není. | `prepare_repository()` provede `unset`. Do `.env` se nepřidává. |
| `RESTIC_PASSWORD_FILE` | Cesta k souboru se šifrovacím heslem. | Compose nastaví `/run/secrets/restic-key-password`. | `prepare_repository()` ji exportuje před `cat config`, `init`, `backup` i kontrolou snapshotu. |
| `secrets/restic-key-password` | Obsah souboru je šifrovací heslo repozitáře. `restic init` z něj založí jeden klíč. | `/docker-data/infrastructure-sjv/secrets/restic-key-password`, běžný neprázdný soubor, mód 600 nebo 400. Skript ho negeneruje. | `init-backup.sh` kontroluje soubor a obsah nečte. Kontejner ho má jen pro čtení. |
| `secrets/restic-rest-server.crt` | Certifikát pro `--cacert`. Heslo to není. | `/docker-data/infrastructure-sjv/secrets/restic-rest-server.crt`. Mód smí být 644. | Před každým podpříkazem Resticu. Ověření TLS se nevypíná. |
| `.htpasswd` REST serveru | Databáze HTTP jména a hesla, proti které se přihlášení ověřuje. | Na domácím serveru, mimo tento repozitář. Návrh E6 uvádí `--htpasswd-file`. | Jen REST server. Klient soubor nečte. `dashboard.htpasswd` Traefiku a `create-dashboard-user.sh` jsou jiný soubor a jiný účel. |

### Přihlášení k REST serveru

1. Uživatelské jméno je součást `RESTIC_REPOSITORY`. Provozní tvar je `rest:https://infrastructure-sjv@10.100.101.12:8000/infrastructure-sjv/`.
2. `prepare_repository()` jméno z URL vyjme a nastaví `RESTIC_REST_USERNAME`. Adresa předaná Resticu je `rest:https://10.100.101.12:8000/infrastructure-sjv/`. Soubor `.env` se při tom nemění.
3. `RESTIC_REST_PASSWORD` se načte z runtime `.env` a Compose ho předá do kontejneru.
4. Restic 0.19.1 v `internal/backend/rest/config.go` vezme obě proměnné jen tehdy, když URL neobsahuje ani jméno, ani heslo. Když jméno v URL zůstane, heslo z prostředí ignoruje. Proto se jméno z URL odděluje dřív, než se zavolá `restic`.
5. Stejná dvojice se použije při `cat config`, `init`, `backup` i při kontrole posledního snapshotu. Všechny tyto operace jdou přes `prepare_repository()` a `run_restic()`. Obnovu žádný skript v repozitáři neprovádí.

### Šifrování záloh

`restic init` přečte obsah `RESTIC_PASSWORD_FILE` a založí jím jeden klíč repozitáře. Skript mu nepředává jméno. Označení `vps` v této dokumentaci je návrh, ne jméno zapsané příkazem.

Toto heslo není `RESTIC_REST_PASSWORD`. HTTP přihlášení otevře přístup k souborům na REST serveru. Bez šifrovacího hesla z nich Restic zálohu nepřečte. Šifrovací heslo bez HTTP účtu, nebo bez přímého čtení disku na domácím serveru, k těm souborům nedosáhne.

Kopie obsahu `restic-key-password` musí být mimo VPS a mimo zálohu `preparations/`. Záloha je tímto heslem zamčená, takže kopie uvnitř ní při ztrátě VPS nepomůže. Skripty soubor do přípravy nekopírují.

`app-kek` je jiné tajemství. Rozbaluje jen `meters.aes_key_enc`. Odečty jím šifrované nejsou a heslo Restic je nerozbalí. Soubor je `/docker-data/infrastructure-sjv/secrets/app-kek`. `scripts/backup.sh` ho do `preparations/<preparation_id>/files/` zkopíruje, jen když už existuje. Kopie v Restic snapshotu nenahrazuje kopii mimo VPS: bez ní se po ztrátě VPS i snapshotu ke klíčům měřidel nedá dostat. Skript produkční soubor nezakládá.

### Co obnova potřebuje

Běžná obnova se současnými přihlašovacími údaji potřebuje adresu s uživatelem `infrastructure-sjv`, `RESTIC_REST_PASSWORD`, certifikát a obsah `restic-key-password`. Dešifrování je heslo z tohoto souboru, protože `restic init` zakládá jeden klíč a `restic key add` v repozitáři není. Produkční `restore.sh` tuto Restic obnovu neprovádí. One-shot N2 `scripts/restore-test.sh` obnovuje z lokálního pgBackRest repozitáře a logického dumpu, ne z celého Restic snapshotu.

Obnova po kompromitaci heslo účtu `infrastructure-sjv` zneplatní. Náhradní HTTP účet v současné implementaci není. Zbývá návrh přímého čtení úložiště na disku domácího serveru a dešifrování stejným heslem z `restic-key-password`.

NEIMPLEMENTOVANÉ, jen návrh:

- účet `sjv-recovery` a jeho heslo,
- druhá instance `rest-server-sjv-recovery`,
- klíče se jmény `recovery` a `maintenance`,
- `restic key add`, `restic key remove` a produkční `restore.sh`. Měsíční obnova z Restic snapshotu zůstává návrh. One-shot N2 `scripts/restore-test.sh` je v repozitáři a tuto Restic obnovu nenahrazuje.

Mimo VPS a mimo plánovanou zálohu `preparations/` se uchovává kopie šifrovacího hesla, certifikát REST serveru a postup k domácímu serveru. Heslo `infrastructure-sjv` leží na VPS v runtime `.env`. Po jeho zneplatnění se pro obnovu nepoužije.

| Tag | Kdy | Obsah | Spouští |
| --- | --- | --- | --- |
| `daily` | plánovač každý den v 03:15, nebo ruční `sjv-backup run daily` | `pgbackrest/` a právě ověřená příprava z `preparations/current` | pouze program `sjv-backup` v kontejneru, s tagy `daily` a `sjv-daily-prep-<preparation_id>` |
| `wal` | běžně po 300 s, nebo ruční `sjv-backup run wal` | jen `pgbackrest/archive/` | `sjv-backup`. Po obsazeném zámku další pokus po 60 s. Dlouhá denní úloha interval protáhne |

Zámky jsou v `/docker-data/infrastructure-sjv/backup-locks/` a stejný adresář je v kontejneru `/locks`. Stav úlohy je `state/sjv-backup-daily.json` a `state/sjv-backup-wal.json`; denní pokus navíc zapisuje `sjv-backup-last-attempt.json`, `sjv-backup-last-restorable.json` a čítač po sobě jdoucích selhání. Denní úloha nejprve ověří marker, manifest a skutečné soubory, potom bere `restic-job.lock` exkluzivně a `backup.lock` i `repo.lock` sdíleně, všechno bez čekání. `wal` bere `restic-job.lock` exkluzivně a `repo.lock` sdíleně, `backup.lock` nebere. Obě úlohy používají stejné fyzické soubory zámků; WAL nemění `current`.

Čas posledního pokusu `wal` je `state/sjv-backup-wal.epoch`. Čas dalšího pokusu je `state/sjv-backup-wal.next`. Oba soubory se zapisují atomicky. Po `ok`, po `skipped-empty` a po `failed` je další pokus až za `SJV_BACKUP_WAL_SECONDS` (výchozí 300 s). Po `skipped-locked` a `skipped-repo-lock` je další pokus za `SJV_BACKUP_WAL_RETRY_SECONDS` (výchozí 60 s). Prázdný archiv se proto neopakuje po 60 s a obsazený zámek nečeká celých 300 s. `failed` je chyba Resticu, ne přeskočená úloha. Po restartu se pokračuje podle uloženého `sjv-backup-wal.next`. Když ten soubor chybí a zůstane jen čas posledního pokusu, počká se standardní interval, takže restart nespustí sérii pokusů.

Když `pgbackrest/archive/` nemá žádný skutečný soubor, `wal` Restic nespustí, zapíše `skipped-empty` a skončí kódem 0. To není chyba zálohy. Dočasné `*.pgbackrest.tmp` a symlinky se nepočítají. Běžný soubor ve vnořeném adresáři ano. Healthcheck čte soubor heartbeat. Plánovač ho obnovuje i během zálohy, takže běžící záloha sama o sobě kontejner neoznačí jako nezdravý. Při SIGTERM i při normálním konci se proces heartbeatu ukončí a nenechá po sobě `sleep`. Zastavený plánovač healthcheck pozná. Neúspěch zálohy se pozná ze stavu `failed`, ne ze healthchecku.

Když úloha selže, JSON má `failed` a plánovač běží dál. Další `wal` je až po standardních 300 s, ne po krátkém retry. `daily` nejdřív za 15 minut a po úspěchu už ten den znovu ne. Log kontejneru heslo neobsahuje. Obnova z posledního `daily` a `archive/` z posledního `wal` se nemění. `forget` a `prune` zůstávají jen na domácím serveru.

### Odpovědnosti a stavové soubory

Lokální přípravu vytváří jen `sudo ./scripts/backup.sh run`. Příkaz provede pgBackRest FULL nebo podle dne diff, kontrolu WAL archivace, logický SQL dump a kopii potřebných runtime a recovery souborů. Zapíše manifest `backup-manifest.json` a atomicky zveřejní `preparations/<id>` přes `preparations/current`. Restic snapshot sám nevytváří.

`sudo ./scripts/backup.sh status` zobrazuje stav lokální přípravy. Pole `restic: not_run` je proto očekávané a není selháním vzdáleného Restic backupu.

Denní Restic snapshot vytváří jen kontejner `sjv-backup`. Skutečný program v image je `/usr/local/bin/sjv-backup`. Zdrojový soubor v repozitáři je `backup/sjv-backup.sh`; v image cesta `/usr/local/bin/sjv-backup.sh` není.

- `sjv-backup supervise` je trvale běžící plánovač.
- `sjv-backup run daily` je jednorázové spuštění denního snapshotu.
- `sjv-backup run wal` je jednorázové spuštění WAL snapshotu.

Správné ruční spuštění denního snapshotu:

```bash
docker exec sjv-backup /usr/local/bin/sjv-backup run daily
```

Ruční běh používá prostředí kontejneru, jeho secrets, CA certifikát a interní zámky. Nepoužívá se ruční `docker exec restic` ani ruční předávání hesel.

Plánovač čte výhradně `preparations/current`, ověří manifest a soubory přípravy a zálohuje `/backup/pgbackrest` spolu s touto přípravou. Starší přípravu zpracuje jen tehdy, když na ni `current` stále ukazuje.

Denní plánovač má denní marker `sjv-backup-daily.date`. Pokud už v daný kalendářní den úspěšně vytvořil snapshot, pozdější vytvoření nové lokální přípravy samo o sobě nezaručuje nový denní snapshot. Při potřebě čerstvé zálohy po nové přípravě je nutné samostatně spustit `sjv-backup run daily`.

Při kontrole se porovnává `preparations/current`, `backup-manifest.json`, `/state/sjv-backup-daily.json` a `/state/sjv-backup-last-restorable.json`. Rozhodující je shoda `preparation_id` a snapshot tagu. Samotné datum denního markeru ani `backup.sh status` nestačí.

| Soubor | Kdo ho zapisuje | Co potvrzuje |
| --- | --- | --- |
| `state/backup.json` | `scripts/backup.sh` | poslední lokální příprava; pole `restic` zůstává `not_run` |
| `state/backup-last-success.json` | `scripts/backup.sh` | úspěšná lokální příprava, pgBackRest label a dump |
| `state/backup-last-preparation.json` | `scripts/backup.sh` | zveřejněné preparation ID |
| `state/backup-last-restic.json` | `scripts/backup.sh` | zkopírovaný předchozí `restic_finished_at`; scheduler ho neaktualizuje |
| `state/sjv-backup-daily.json` | `sjv-backup` | poslední denní pokus včetně `preparation_id`, tagu, snapshot ID a `status` |
| `state/sjv-backup-last-attempt.json` | `sjv-backup` | poslední denní pokus včetně počtu po sobě jdoucích selhání |
| `state/sjv-backup-last-restorable.json` | `sjv-backup` | lokální stavová evidence úspěšně vytvořeného a zkontrolovaného snapshotu; název markeru zůstává kvůli kompatibilitě. Není náhradou za skutečný test obnovy |
| `state/sjv-backup-daily.date` | plánovač `sjv-backup supervise` | kalendářní den posledního úspěšného naplánovaného denního snapshotu |
| `state/sjv-backup-wal.json` | `sjv-backup` | poslední WAL úloha |

`backup-last-restic.json` s prázdným `restic_finished_at` není důkaz selhání denního Resticu. Současná implementace tento soubor po úspěšném snapshotu nepřepisuje.

`sjv-backup-last-restorable.json` potvrzuje, že existuje právě jeden denní snapshot dané přípravy a že kontrola našla manifest, dump, `runtime.env`, zkopírované recovery soubory, pgBackRest metadata, konkrétní backup podle `pgbackrest_label` a celý WAL rozsah tohoto backupu. Název markeru zůstává kvůli kompatibilitě. Marker **není** ověřená obnovitelnost: nepotvrzuje `restic check`, `pgbackrest verify` ani skutečnou obnovu.

### Kontrola obsahu denního snapshotu

Denní běh rozlišuje tři úrovně:

1. **Kontrola snapshotu.** Po snapshotu `sjv-backup` ověří vazbu na `preparation_id` a `pgbackrest_label` z manifestu přípravy. Kontroluje konkrétní soubory, ne jen adresáře `backup/` a `archive/`:
   - manifest, dump, `runtime.env` a zkopírované recovery soubory přípravy;
   - `backup/sjv/backup.info` a `backup.info.copy`; obě kopie musí obsahovat stejný záznam požadovaného labelu;
   - `backup/sjv/<pgbackrest_label>/backup.manifest` a `backup.manifest.copy`; obě kopie musí mít stejné `backup-label`, `backup-type`, `backup-archive-start`, `backup-archive-stop`, `backup-lsn-start` a `backup-lsn-stop`. pgBackRest 2.60.1 tyto hodnoty zapisuje jako JSON řetězce;
   - `archive/sjv/archive.info` a `archive.info.copy`; obě kopie musí mít stejný obsah a stejné `db-id`, `db-version` a `db-system-id` jako `backup.info`;
   - celý WAL rozsah backupu od `backup-archive-start` do `backup-archive-stop` včetně obou krajních segmentů. Rozsah se sestaví stejně jako `pgLsnRangeToWalSegmentList` v pgBackRest 2.60.1: jedna timeline ze jména WAL, `backup-lsn-start`/`backup-lsn-stop` a velikost segmentu. Manifest velikost segmentu neukládá. Kontrola ji čte z long page headeru dekomprimovaného WAL (`xlp_seg_size`). `pg_control` tutéž hodnotu drží, snapshotová kontrola ho neparsuje. Další segment vzniká stejně jako `walSegmentNext`: číslo segmentu se zvýší a po `0xFFFFFFFF / velikost` přejde na další log. Timeline se v tomto rozsahu nemění. Když start a stop mají různou timeline, LSN chybí, LSN neodpovídá jménům WAL, nebo pořadí není platné, kontrola selže s konkrétním důvodem a nespadne zpět na pouhé dva krajní segmenty.
   U každého segmentu rozsahu kontrola provede:
   - **Název WAL souboru.** Cesty čte `jq` z JSON lines výstupu `restic ls --json`. Platný název je `<WAL>-<SHA1 40 hex>` s volitelnou příponou `.gz`, `.lz4`, `.zst`, `.xz` nebo `.bz2` a leží v adresáři z prvních 16 znaků názvu WAL.
   - **Archive ID.** Adresář WAL musí být archive ID z `archive.info`, tedy `<db-version>-<db-id>`. Syntakticky platné, ale jiné archive ID kontrolu neprojde.
   - **SHA1 obsahu.** Soubor se načte `restic dump`. U `.gz` a `.bz2` se obsah dekomprimuje, protože pgBackRest počítá SHA1 z nekomprimovaného WAL. Výsledek se porovná se suffixem názvu. Pro `.lz4`, `.zst` a `.xz` image nemá dekompresor, SHA1 se proto neověří a kontrola selže. Tato SHA1 není `restic check` ani `pgbackrest verify`.
   - Kontrola rozlišuje chybějící segment, nesprávné archive ID, chybný název a neshodu SHA1.
   Identitu backupu čte `restic dump` z metadat snapshotu a porovná ji s labelem a typem v manifestu přípravy i s lokálními kopiemi metadat. Lokální `archive.info` a `archive.info.copy` musí být shodné ještě před snapshotem. Při neúplném snapshotu nový `last-restorable` nevznikne. Předchozí platný marker se nesmaže ani nepřepíše.
2. **Kontrola integrity záloh.** `restic check` ověřuje integritu Restic repository. `pgbackrest verify` ověřuje pgBackRest repository. Obě kontroly jsou 20. 12. 2026 **PROVOZNĚ OVĚŘENO**: `restic check` PASS, 1116/1116 snapshotů, bez chyb; `pgbackrest --stanza=sjv --repo=1 verify` PASS. SHA1 WAL rozsahu backupu ve snapshotu je samostatná kontrola obsahu a tyto kontroly repository nenahrazuje. Kontroly repository nejsou skutečnou obnovou celého Restic snapshotu.
3. **Skutečná obnova.** N2 20. 12. 2026 je **HOTOVO · PROVOZNĚ OVĚŘENO NA TESTOVACÍM VPS**: restore do samostatného clusteru, `pg_amcheck` a obnova dumpu z lokálního pgBackRest. Obnova celého Restic snapshotu, PITR na zvolený čas, obnova ze vzdálené kopie a produkční restore runbook s `restore.sh` zůstávají otevřené.

Manifest přípravy už pole `pgbackrest_label` a `pgbackrest_type` obsahuje. Schéma zůstává `1`.

### Provozní evidence 27. 12. 2026

Provozní doložení na testovacím VPS. Tento dokumentační zápis zálohu, Docker ani VPS znovu nespouštěl. Evidence se neslučuje se snapshotem z 20. 12. 2026; ten používal starší přípravu.

Lokální příprava:

- Datum: 27. 12. 2026.
- Preparation ID: `20261227T203228Z-1087011-15826`.
- Manifest: `status=ready`.
- pgBackRest label: `20261227-213228F`.
- Typ: `full`.
- WAL archivace: `ok`.
- SQL dump: `sjv-20261227T203240Z.dump`.
- Runtime config: `ok`.
- `app_kek`: `not_required`.
- ACME, dashboard htpasswd a CrowdSec bouncer key byly zkopírovány.
- Dokončení přípravy: `2026-12-27T20:32:40Z`.

Restic:

- Spuštění: `2026-12-27T20:35:29Z`.
- Dokončení: `2026-12-27T20:35:54Z`.
- Preparation ID: `20261227T203228Z-1087011-15826`.
- Tag: `sjv-daily-prep-20261227T203228Z-1087011-15826`.
- Snapshot ID: `44f173ce63914881a13e495b45893d6a0d55d4331e989f78baf6d31165471f16`.
- Status: `ok`.
- Exit code: `0`.
- Zpracováno: 16 408 souborů, 625,036 MiB.
- Přírůstek v repository po deduplikaci: 25,213 MiB.
- `last-restorable` potvrzuje stejnou preparation ID, tag a snapshot ID.
- `consecutive_failures=0`.

Po ručním spuštění bylo ověřeno: kontejner `sjv-backup` zůstal `running`, health zůstal `healthy`, scheduler procesy nadále běžely a denní marker byl `2026-12-27`.

Tato událost je úspěšná tvorba snapshotu a evidence jeho identity. Není to úspěšný test obnovy a neuzavírá DR ani restore testy. Obnova celého Restic snapshotu zůstává otevřená.

### Provozní evidence 20. 12. 2026

Provozní ověření na testovacím VPS, zapsané podle doložení; tento dokumentační zápis VPS znovu nekontroloval:

- `sudo ./scripts/backup.sh run` dokončil pgBackRest full backup, PostgreSQL dump a recovery soubory.
- Vznikla příprava `20261220T065832Z-3913888-20855`.
- `backup-last-success.json` obsahuje label `20261220-075833F` a dump `sjv-20261220T065837Z.dump`.
- Denní snapshot: `6ed56e7ca14702e44cac0d1483ef29e4a27ef5c39e7d186824264882dc5ba951`.
- `sjv-backup-last-restorable.json` má `status: ok` a stejné preparation ID.
- `backup-last-restic.json` zůstalo `{"restic_finished_at":""}`. Statický audit 20. 12. 2026 ověřil, že to odpovídá současnému kódu.

Restic kontejner běžel jako UID 0 s `cap_drop: ALL`, takže bez doplňkové skupiny nečetl pgBackRest adresáře skupiny 999. Provozní oprava přidala do `compose/30-backup.yml` `group_add: "999"`. Po nasazení scheduler hlásí denní zálohu `status: ok`. Vlastníci a oprávnění pgBackRest se neměnili.

Tento odstavec zůstává evidencí stavu po denním snapshotu, před restore testem. Tehdejší `last-restorable` potvrzoval jen cesty přípravy. Pozdější N2 restore je v evidenci níže. Pozdější kontroly integrity a novější snapshot jsou v evidenci kontrol integrity níže.

### Provozní evidence N2 20. 12. 2026

Provozní ověření na testovacím VPS, zapsané podle doložení; tento dokumentační zápis VPS znovu nekontroloval a restore nespouštěl:

- VPS checkout `080db3b`.
- `scripts/restore-test.sh` skončil `PASS`.
- run_id `20261220T132156Z-368518`.
- backup_label `20261220-120257F`.
- WAL start `00000001000000000000001A`, WAL stop `00000001000000000000001B`.
- Fyzická obnova `physical_restore: ok`. PostgreSQL recovery dokončilo obnovu po `pg_wal_replay_resume()`.
- Kontrola integrity obnoveného clusteru `pg_amcheck: ok`. Rozšíření `amcheck` bylo nainstalováno jen v dočasné obnovené databázi.
- Logická obnova `dump_restore: ok` do samostatného kontejneru.
- `cleanup: ok`. Živý PostgreSQL a pgBackRest repository zůstaly nezměněné.
- `live_alembic: 0031_ingest_rejections_mqtt_delivery`, `live_tables: 92`.

**N2: HOTOVO · PROVOZNĚ OVĚŘENO NA TESTOVACÍM VPS.** N2 neověřuje automaticky obnovu celého Restic snapshotu. N2 není dokončením celé zálohovací strategie ani etapy A. Kontroly integrity a novější snapshot jsou v evidenci níže.

### Provozní evidence kontrol integrity a Restic snapshotů 20. 12. 2026

Provozní ověření na testovacím VPS, zapsané podle doložení; tento dokumentační zápis VPS znovu nekontroloval a kontroly repository nespouštěl:

- `restic check`: PASS, 1116/1116 snapshotů, bez chyb. Stav: **PROVOZNĚ OVĚŘENO**.
- `pgbackrest --stanza=sjv --repo=1 verify`: PASS. Stav: **PROVOZNĚ OVĚŘENO**.
- Starší snapshot `6ed56e7ca14702e44cac0d1483ef29e4a27ef5c39e7d186824264882dc5ba951` zůstává evidovaný. Byl částečný kvůli oprávněním.
- Novější snapshot `b482eacc955644452a2b35200bc22b5257eec36e0432ad6a687400d95c90f015` vznikl po opravě přístupu backup kontejneru ke skupině GID 999.
- Novější snapshot obsahuje kompletní složku pgBackRest backupu `20261220-120257F`, `backup.info`, `backup.info.copy`, `backup.history`, logický dump `sjv-20261220T110304Z.dump` a manifest.
- Přítomnost těchto souborů ve snapshotu není ověřená obnova celého Restic snapshotu.

Rozlišení: `restic check` je kontrola integrity Restic repository. `pgbackrest verify` je kontrola pgBackRest repository. Kontrola konkrétního WAL rozsahu v Restic snapshotu je samostatná. N2 je samostatný úspěšný test lokální pgBackRest obnovy a logického dumpu. Skutečná obnova celého Restic snapshotu do izolovaného prostředí zůstává otevřená, stejně jako PITR na zvolený čas, obnova ze vzdálené kopie na domácím PC a produkční restore runbook s `restore.sh`.

## Konzistence vzdálené kopie

### Problém

Restic čte soubory postupně. pgBackRest během zálohy zapisuje soubory zálohy a na konci aktualizuje `backup.info`. Při expire maže staré zálohy a WAL. Snapshot pořízený během těchto operací může obsahovat zálohu bez platného záznamu v `backup.info`, nebo `backup.info` odkazující na chybějící soubory. Nekonzistentní snapshot by se odhalil až při obnově.

### Řešení

1. **`daily` jen v klidovém stavu.** `scripts/backup.sh` drží exkluzivní `backup.lock` po dobu `pgbackrest backup`, `pg_dump`, kopií souborů a atomického zveřejnění přípravy. Zámek pak pustí. Jediným vlastníkem denního Restic snapshotu je `sjv-backup`; ten načte konkrétní adresář z `preparations/current`, ověří manifest a hned získá sdílený `backup.lock` a `repo.lock`. Obsazený zámek denní běh přeskočí a nečeká na něj, takže plánovač může pokračovat k `wal`. Pořadí tím zůstává:
   1. `pgbackrest check` a `pgbackrest backup` (check ověří archivaci WAL; záloha sama vyžaduje WAL potřebné pro svou konzistenci),
   2. `pg_dump`, kopie souborů, manifest a atomické zveřejnění přípravy,
   3. `sjv-backup restic backup --tag daily --tag sjv-daily-prep-<preparation_id>`,
   4. `pgbackrest expire` se v této etapě nespouští. WAL v repozitáři zůstávají.

   Při snapshotu `daily` neběží v repozitáři žádná záloha ani expire. Mění se jen `archive/`, kam přibývají nové WAL. PostgreSQL ani pgBackRest tato služba nespouští.
2. **WAL soubory se nemění.** archive-push zapisuje každý segment pod konečným názvem atomicky (dočasný soubor a přejmenování). Restic tedy vidí buď celý segment, nebo žádný. Dočasné soubory (`*.pgbackrest.tmp`) se vylučují. Atomičnost zápisu se ověří ve fázi 3 pro zafixovanou verzi.
3. **`wal` a `daily` se nepřekrývají a `wal` neběží souběžně s expire.** Obě úlohy berou exkluzivní `restic-job.lock`, takže dvě Restic úlohy neběží zároveň. `daily` bere sdílený `backup.lock` a `repo.lock` bez čekání. Když je některý obsazený, denní běh hned skončí stavem `skipped-backup-lock` nebo `skipped-repo-lock`, zámky uvolní a plánovač pokračuje. `wal` `backup.lock` nebere, takže během dlouhé lokální zálohy PostgreSQL pokračuje. `wal` bere sdílený `repo.lock` bez čekání. Když ho drží `pgbackrest expire`, `wal` hned skončí stavem `skipped-repo-lock`, uvolní `restic-job.lock` a další pokus naplánuje po retry intervalu. S expire ani s `daily` tedy `wal` neběží souběžně. Během dlouhé denní zálohy může být interval `wal` delší než 300 s i než práh 15 minut. Systém kvůli tomu nespouští souběžný Restic. Neúspěch Resticu se zapíše jako `failed` a další pokus je až po standardním intervalu. Po restartu kontejneru se pokračuje podle `sjv-backup-wal.next`.
4. **Obnova** = poslední `daily` + přes něj `archive/` z posledního `wal`. Segmenty WAL mají jednoznačné názvy a nemění se, takže sjednocení je bezpečné. `archive.info` se mění jen při `stanza-upgrade` a ten se dělá jen s novým `daily` ihned po něm.
5. **Kontinuita WAL:** `daily` obsahuje zálohu i všechny WAL do svého pořízení. `wal` obsahuje všechny WAL od nejstarší ponechané zálohy do svého pořízení. Expire maže jen WAL starší než nejstarší ponechaná plná záloha, kterou zároveň obsahuje novější `daily`. Pro PITR do času T se použije první `daily` s plnou nebo rozdílovou zálohou před T a WAL ze snapshotu pořízeného po T.

### Ověření

Návrh níže popisuje týdenní `backup-verify.sh` a měsíční obnovu z Resticu. One-shot N2 `scripts/restore-test.sh` je v repozitáři a 20. 12. 2026 na testovacím VPS ověřil fyzickou obnovu, `pg_amcheck` a logickou obnovu dumpu. To není měsíční obnova celého Restic snapshotu. Doložení 20. 12. 2026 pokrývá lokální přípravu, full backup, dump, denní snapshoty, N2, `restic check` a `pgbackrest verify`. Obnova ze vzdálené kopie a obnova celého Restic snapshotu zůstávají otevřené. Týdenní skript `backup-verify.sh` zůstává NEIMPLEMENTOVANÝ; provozní PASS kontrol 20. 12. 2026 tento skript nenahrazuje.

- `backup-verify.sh` (týdně), NEIMPLEMENTOVANÉ:
  - `restic check --read-data-subset=5%`,
  - porovná nejnovější segment WAL v lokálním `archive/` s nejnovějším v posledním snapshotu `wal`,
  - `pgbackrest verify` a `pgbackrest info` nad lokálním repo1.
- měsíční obnova z Resticu, NEIMPLEMENTOVANÁ, má ověřit celý postup obnovy z resticu včetně `pgbackrest verify` nad obnoveným repozitářem a PITR. One-shot N2 `scripts/restore-test.sh` tuto měsíční obnovu nenahrazuje. `pgbackrest verify` hlásí chybějící rozsahy WAL. Přesný formát výstupu pro automatickou kontrolu se ověří ve fázi 3.
- Otevřené: obnova celého Restic snapshotu do izolovaného prostředí, PITR na zvolený čas, obnova ze vzdálené kopie na domácím PC a produkční restore runbook s `restore.sh`. N2 testovací obnova do samostatného clusteru, obnova logického dumpu, `restic check` a `pgbackrest verify` jsou doložené 20. 12. 2026.

## Append-only a oddělení oprávnění

### Chování `rest-server --append-only`

| Operace restic | Potřebuje | V append-only | Pro tento projekt |
| --- | --- | --- | --- |
| `backup` | zápis nových souborů, vytvoření a smazání vlastního zámku | funguje (mazat lze jen zámky) | VPS |
| `check` | čtení, zámek | funguje | VPS, domácí server |
| `restore`, `snapshots`, `ls` | čtení, zámek | funguje | VPS, obnova |
| `unlock` | mazání zámků | funguje | podle potřeby |
| `forget`, `prune` | mazání snapshotů a packů | **selže** | jen domácí server lokálně |
| přepis existujícího souboru | zápis přes existující soubor | **selže** | nikdo |

Ve fázi 3 se to ověří testem z VPS proti skutečnému `rest-server`:

- `restic backup`, `check`, `restore` a `unlock` musí projít,
- `restic forget` a `restic prune` musí selhat,
- `curl -X DELETE` na existující snapshot a pack musí vrátit chybu,
- `curl -X POST` na existující soubor (přepis) musí vrátit chybu,
- přístup na cestu jiného uživatele (`--private-repos`) musí vrátit chybu.

Výsledky se zapíšou do `docs/operations.md`.

### Kdo smí co

| Operace | Kdo | Jak |
| --- | --- | --- |
| Zápis | VPS | HTTP uživatel `infrastructure-sjv` a jeden klíč založený souborem `restic-key-password`. Skript klíč nepojmenovává |
| Čtení | VPS a domácí server | Append-only čtení nebrání. VPS své zálohy přečíst může, data zná i tak. Dešifrování stále potřebuje šifrovací heslo |
| Obnova | běžný klient, po kompromitaci domácí server | NEIMPLEMENTOVANÉ jako skript. Běžná obnova používá účet `infrastructure-sjv` a heslo z `restic-key-password`. Po zneplatnění tohoto účtu náhradní HTTP účet není. Návrh po kompromitaci je přímé čtení disku domácího serveru se stejným šifrovacím heslem |
| Mazání a prune | jen domácí server | NEIMPLEMENTOVANÉ v tomto repozitáři. Návrh: lokální přístup k úložišti a klíč `maintenance`. VPS na domácí server SSH nemá |

**Obnovovací instance `rest-server`.** S volbou `--private-repos` vidí uživatel jen cestu se svým jménem. Druhý uživatel ve stejné instanci by se k repozitáři `infrastructure-sjv/` nedostal. Návrh, který skripty tohoto repozitáře nezakládají:

- druhá instance `rest-server-sjv-recovery` se stejným datovým adresářem, `--append-only`, **bez** `--private-repos`, s vlastním htpasswd obsahujícím jen uživatele `sjv-recovery`, na vlastním portu a s vlastním TLS,
- v běžném provozu vypnutá. Při obnově ji zapne správce domácího serveru a DNAT na MikroTiku pro její port se povolí jen pro adresu nového VPS,
- heslo `sjv-recovery` jen v obnovovací sadě.

Běžná obnova používá účet `infrastructure-sjv` a obsah `restic-key-password`. Po zneplatnění tohoto účtu náhradní HTTP účet v implementaci není. Návrh obnovy po kompromitaci je přímé čtení úložiště na domácím serveru se stejným šifrovacím heslem. Účet `sjv-recovery`, instance i klíče `recovery` a `maintenance` jsou NEIMPLEMENTOVANÉ. Přesné volby pro NixOS jsou v [external-changes.md](external-changes.md) a v tomto repozitáři se nespouštějí.

### Kompromitovaný VPS

- Může dál přidávat nové snapshoty, i nesmyslné, ale nesmaže ani nepřepíše existující data.
- Kontrola na domácím serveru hlásí neobvyklý nárůst objemu vzdálené restic kopie a chybějící snapshoty `wal` a `daily`.
- Po incidentu se na domácím serveru má odebrat klíč, kterým VPS šifroval, a zneplatnit heslo `infrastructure-sjv`. Příkaz `restic key remove` v tomto repozitáři není. Dnes je v repozitáři jeden klíč z `restic init` a skript ho neumí odebrat.
- Kdo má šifrovací heslo tohoto klíče, umí data dešifrovat. Po incidentu se proto založí nový repozitář a nové heslo. Starý zůstane jen pro čtení do vypršení retence. Klíče `recovery` a `maintenance` tímto krokem samy nevzniknou.

## Retence vzdálených záloh

`forget` a `prune` spouští **jen domácí server** (timer `sjv-restic-prune`, mimo tento repozitář), zvlášť pro každý tag:

```text
restic forget --tag daily --keep-daily 14 --keep-weekly 8 --keep-monthly 12 --keep-yearly 3
restic forget --tag wal   --keep-within 48h
restic prune
```

- Snapshot `daily` obsahuje celý repozitář pgBackRest včetně WAL do svého pořízení. Z denního, týdenního nebo měsíčního snapshotu lze obnovit stav kdykoli v okně PITR, které repozitář tehdy měl.
- Snapshoty `wal` slouží jen k RPO posledních 48 hodin. Starší body pokrývají snapshoty `daily`.
- Roční snapshoty drží 3 roky i data, která DB podle retence už smazala (dnes SQL maže `raw_telegrams` po 24 měsících; R39 cíl je poslední denní telegram v keepřu / 36 měsíců; `meter_daily_values` se retencí nemažou — viz [data-contract.md](data-contract.md)). Musí to být v záznamech o zpracování.

## Obnovovací sada (nezávislá na VPS)

Uložení:

- offline u Gregora (soubor KeePassXC mimo VPS a mimo Nextcloud na VPS),
- vytištěná v zalepené obálce u statutárního orgánu SJV.

**Nesmí být jen ve Vaultwardenu**, protože ten běží na stejném VPS.

Dnes se mimo VPS uchovává:

1. kopie obsahu `restic-key-password`, tedy šifrovací heslo jediného klíče založeného `restic init`,
2. certifikát `restic-rest-server.crt` domácího REST serveru,
3. přístup k domácímu serveru, nebo postup pro jeho správce, a cesta k úložišti na jeho disku,
4. odkaz na repozitář `Infrastructure-sjv` na GitHubu a commit poslední nasazené verze,
5. tištěný runbook obnovy (tento dokument a `operations.md`),
6. datum poslední kontroly sady. Skript té kontroly v repozitáři není.

`scripts/backup.sh` do `preparations/<preparation_id>/files/` dává runtime `.env`, existující `app-kek`, a když jsou na disku, také `acme.json`, `dashboard.htpasswd` a bouncer klíč CrowdSec. `dynamic-security.json` nekopíruje, protože Mosquitto v repozitáři není. `restic-key-password` v přípravě není. Produkční běh této kopie se na tomto stroji nespouštěl.

Heslo `infrastructure-sjv` je na VPS v runtime `.env`. Do obnovovací sady nepatří jako jediná cesta k datům: po kompromitaci se má zneplatnit a samo zálohu nedešifruje. Náhradní HTTP účet tím nevznikne.

Až budou založené, a dnes jsou NEIMPLEMENTOVANÉ: heslo klíče `recovery`, heslo účtu `sjv-recovery`, certifikát obnovovací instance a heslo klíče `maintenance` na domácím serveru.

## Skripty

V repozitáři je `backup/sjv-backup.sh`, `scripts/init-backup.sh`, `scripts/backup.sh` a one-shot N2 `scripts/restore-test.sh`. `backup-verify.sh`, `backup-status.sh` a produkční `restore.sh` jsou NEIMPLEMENTOVANÉ. Měsíční obnova z Restic snapshotu podle návrhu níže zůstává NEIMPLEMENTOVANÁ. `backup.sh` má `set -Eeuo pipefail`, vlastní `flock` a stav v `state/backup.json`.

| Skript | Zámky | Účel |
| --- | --- | --- |
| `sjv-backup` | `restic-job.lock` exkluzivně. `daily` bere `backup.lock` a `repo.lock` sdíleně bez čekání. `wal` bere `repo.lock` sdíleně bez čekání a při obsazeném zámku se přeskočí. `backup.lock` nebere | `restic backup` a ověření posledního snapshotu. Tagy `daily` a `wal`. `forget` a `prune` nevolá |
| `scripts/backup.sh` | `backup.lock` exkluzivně po dobu lokální zálohy a zveřejnění | `pgbackrest` stanza, `check` a backup (v neděli full, jinak diff; bez předchozího full vždy full), `pg_dump -Fc`, kopie do pracovní přípravy a atomické zveřejnění. Denní Restic nespouští |
| `backup-verify.sh` | `verify.lock` | viz [Ověření](#ověření), plus `sha256` dumpů a hash řetězec auditu v živé DB |
| `backup-status.sh` | žádný | stáří posledního WAL v repo1, posledního full a diff, posledních snapshotů `daily` a `wal`, posledního testu obnovy, platnost certifikátu MQTT. `--alert` vrací nenulový kód a vloží notifikaci |
| `restore.sh` | `backup.lock`, `repo.lock` exkluzivně | obnova produkce. Dvoufázová: bez `--replace-data` jen ověří. S `--confirm infrastructure-sjv` obnoví do nového datového adresáře a teprve po kontrole přepne |
| `scripts/restore-test.sh` | `restore-test.lock` | one-shot N2 test: obnova schválené zálohy a dumpu do dočasných clusterů, bez zásahu do živé DB a repository. Měsíční obnova z Resticu podle návrhu níže tím nahrazená není |

### `restore.sh` (produkce)

NEIMPLEMENTOVANÉ. Návrh:

1. Parametry: `--source local|remote`, `--target-time` (PITR) nebo `--latest`, a `--confirm infrastructure-sjv`.
2. Bez `--replace-data` ověří dostupnost záloh a okno PITR a skončí kódem 2. Princip je z reference.
3. `--source remote` obnoví poslední `daily` a přes něj `archive/` z posledního `wal` do pracovního adresáře, ne do repo1.
4. S `--replace-data`:
   - zastaví backend, collector a worker,
   - nechá běžet Mosquitto (zprávy čekají v persistentní frontě brokeru i v zařízeních),
   - obnoví přes `pgbackrest restore --type=time` (nebo `--type=default` pro `--latest`) do nového adresáře,
   - spustí DB, `alembic current` musí odpovídat kódu,
   - po kontrolách přepne adresář a starý ponechá do ručního smazání.
5. Po obnově do bodu T se v `config` zařízení nastaví `replay_since` na T. Zařízení znovu pošlou zprávy z doby po T, pokud je ještě drží ([firmware-design.md](firmware-design.md)). Opakování zachytí idempotence a deduplikace.

### `restore-test.sh` (izolovaný test)

One-shot N2 `scripts/restore-test.sh` je implementovaný a 20. 12. 2026 na testovacím VPS skončil `PASS`. Návrh níže popisuje měsíční obnovu z Restic snapshotu. Ta zůstává NEIMPLEMENTOVANÁ. N2 tuto měsíční obnovu ani obnovu celého Restic snapshotu nenahrazuje. Návrh:

1. Vytvoří dočasný kontejner `sjv-restore-test-<stamp>` se sítí `none` a vlastním dočasným adresářem. S produkčními sítěmi ani daty nic nesdílí. Restic běží v samostatném kroku na `sjv-egress` a zapisuje jen do dočasného adresáře.
2. Vzdálený zdroj (výchozí, měsíčně):
   - NEIMPLEMENTOVANÉ. Návrh: `restic restore` posledního `daily` a přes něj `archive/` z posledního `wal`, dešifrované heslem existujícího klíče. Pojmenovaný klíč `vps` skript nezakládá,
   - `pgbackrest verify` nad obnoveným repozitářem,
   - `pgbackrest restore` s PITR na čas o 10 minut starší než poslední WAL v obnoveném `archive/`.

   Lokální zdroj (volitelně týdně) jde přímo z repo1.
3. Ověření:
   - DB se spustí, `alembic current` odpovídá kódu,
   - počty řádků v klíčových tabulkách se blíží produkci,
   - nejnovější příjem není starší než `cíl − 15 min`,
   - hash řetězec auditu je v pořádku,
   - KEK z obnovených souborů dešifruje testovací klíč.
4. Měří čas každého kroku a výsledek zapíše do `state/restore-test-last.json`.
5. Dočasný kontejner a data vždy smaže, i při chybě (`trap`).
6. `backup-status.sh` hlásí alarm, když poslední úspěšný test je starší než 31 dní.

## Úplná obnova na novém VPS

Postup pro ztrátu nebo kompromitaci VPS. Předpoklad: dostupný domácí server, obnovovací sada a GitHub. Původní VPS se nepoužije. Tento runbook **nenahrazuje** produkční přechod podle R42 a etap A–D.

| Krok | Činnost | Kdo |
| --- | --- | --- |
| 0 | Rozhodnutí o obnově a zápis času začátku. Při kompromitaci: zneplatnit heslo `infrastructure-sjv` a odvolat údaje zařízení. Odebrání šifrovacího klíče je návrh na domácím serveru. `restic key remove` v tomto repozitáři není | Gregor, správce domácího serveru |
| 1 | Nový hostitel: VPS, Incus kontejner s `security.nesting`, Docker, `/docker-data` a `/docker-zaloha` jako připojené disky | Gregor |
| 2 | Síť: WireGuard k MikroTiku pro nového hostitele, HAProxy (nebo přímé porty 80, 443, 8883), DNS na novou adresu | Gregor, mimo tento projekt |
| 3 | NEIMPLEMENTOVANÉ. Návrh: na domácím serveru zapnout `rest-server-sjv-recovery` a povolit jeho port jen pro adresu nového hostitele | správce domácího serveru |
| 4 | Checkout `Infrastructure-sjv` na commit z obnovovací sady, `init.sh` | Gregor |
| 5 | NEIMPLEMENTOVANÉ jako skript. Návrh: `restic restore` posledního ověřeného `daily` (`preparations/<preparation_id>/`, `pgbackrest/`) a přes něj `archive/` z posledního `wal` do `/docker-zaloha/backups/infrastructure-sjv/`. Účet `sjv-recovery` a klíč `recovery` v repozitáři nevznikají. Dnes dešifruje jen heslo z `restic-key-password` | Gregor |
| 6 | Obnova souborů z `preparations/<preparation_id>/files/` je pořád ruční. Ověřený daily snapshot může obsahovat runtime `.env`, existující `app-kek`, `acme.json`, `dashboard.htpasswd` a bouncer klíč. `dynamic-security.json` v něm není. `update-env.sh` existuje a existující hesla nepřepíše. `restic-key-password` v přípravě není | Gregor |
| 7 | Při kompromitaci rotace: hesla DB rolí, hesla zařízení v dynsec, API tokeny, bouncer klíč CrowdSec. KEK se rotuje až po spuštění (krok 11) | Gregor |
| 8 | `pgbackrest verify`, `pgbackrest info` a kontrola kontinuity WAL | Gregor |
| 9 | NEIMPLEMENTOVANÉ. Návrh: `restore.sh --source local --latest --replace-data --confirm infrastructure-sjv` | Gregor |
| 10 | `deploy.sh` (build image, spuštění), `post-deploy.sh`, kontroly zdraví | Gregor |
| 11 | Po kompromitaci nový repozitář a nové šifrovací heslo. Není to `init-backup.sh` současného repozitáře. Klíče pojmenované `vps`, `recovery` a `maintenance` a nový uživatel REST serveru jsou NEIMPLEMENTOVANÉ. Rotace KEK a nová obnovovací sada | Gregor, správce domácího serveru |
| 12 | Zařízení: nové údaje (při kompromitaci), `replay_since` na čas posledního obnoveného WAL, kontrola příjmu | Gregor |
| 13 | NEIMPLEMENTOVANÉ. Návrh: vypnout `rest-server-sjv-recovery`, okamžitý `backup.sh`, `restore-test.sh`, zápis naměřených časů do `docs/operations.md` | Gregor, správce domácího serveru |

Bez kompromitace (například porucha hostitele) se kroky 7 a 11 zjednoduší: rotace není nutná a pokračuje se do stávajícího repozitáře se šifrovacím heslem z `restic-key-password`.

## RPO: výpočet

- Lokální RPO: `archive_timeout = 60 s` a asynchronní push, přibližně 1–2 minuty.
- Vzdálené RPO za běžného provozu: lokální RPO + interval snapshotu `wal` (300 s) + doba jeho běhu, přibližně 7–10 minut. Snapshot `wal` obsahuje jen nové WAL, takže je malý. Po obsazeném `repo.lock` nebo `restic-job.lock` se další pokus plánuje po retry intervalu (výchozí 60 s). Ani tehdy se nespouští druhý Restic.
- Patnáct minut není záruka za všech okolností. Denní Restic může trvat déle a po tu dobu drží `restic-job.lock`. `wal` se během něj nespustí, takže interval může překročit 300 s i práh alarmu. `backup-status.sh` hlásí alarm, když je vzdálený snapshot `wal` starší než 15 minut. To je signál, ne důkaz, že se interval podařilo dodržet.
- Při výpadku WireGuardu nebo domácí linky vzdálené RPO roste stejně. Nezávislou kontrolu stáří snapshotů má i domácí server (dead man's switch), aby alarm přišel i tehdy, když VPS nefunguje.
- Data zařízení: vlastní ESP drží potvrzené zprávy ještě po dobu `REPLAY_HOURS`. Po obnově je lze vyžádat znovu, takže skutečná ztráta telegramů může být menší než RPO databáze. Úpravy administrátora za posledních až 15 minut znovu získat nelze.

## RTO: odhad a ověření

Obnova po ztrátě VPS teče z domova. Rozhoduje upload domácí linky (U, zatím neznámý) a velikost potřebných dat (S): poslední snapshot `daily` (dumpy, soubory a repozitář pgBackRest) a WAL z posledního `wal`.

| Krok úplné obnovy | Odhad |
| --- | --- |
| 0–3: rozhodnutí, hostitel, síť, obnovovací instance | 30–90 min, závisí na dostupnosti VPS a DNS |
| 4–6: checkout, `init.sh`, obnova souborů | 15–30 min |
| 5: přenos dat | `S / U` |
| 8–9: verify, `pgbackrest restore` a přehrání WAL | 5–30 min podle objemu WAL |
| 10: build image, deploy | 15–30 min |
| 12–13: zařízení a kontroly | 15–30 min |

Odhady časů jsou předběžné. Ilustrační výpočet přenosu, ne údaj o skutečné lince: při U = 20 Mbit/s (2,5 MB/s) odpovídá 1,5 h přenosu S ≈ 13 GB. RTO 4 h je reálné, jen pokud potřebná data nepřesáhnou mez danou skutečným uploadem.

**RTO není splněné, dokud ho neověří měřený DR test:**

- úplná obnova podle runbooku do nového Incus kontejneru, jen z domácího serveru a obnovovací sady, bez přístupu k původnímu VPS,
- poprvé před ostrým provozem, potom dvakrát ročně,
- výsledek se zapíše do `docs/operations.md` s naměřenými časy.

Návrh měsíčního `restore-test.sh` má ověřovat obnovitelnost dat z Resticu a měřit dobu obnovy DB. Tato měsíční obnova zůstává NEIMPLEMENTOVANÁ a celé RTO neověřuje. One-shot N2 test 20. 12. 2026 ověřil lokální obnovu na testovacím VPS a RTO celé obnovy na novém VPS neměřil.

## Pravidelné úlohy a kontroly

| Úloha | Interval | Alarm, když |
| --- | --- | --- |
| WAL archivace | průběžně | poslední WAL starší než 5 min |
| `sjv-backup` tag `wal` | běžně 300 s; po obsazeném zámku 60 s | poslední snapshot `wal` starší než 15 min. Dlouhá denní úloha práh může překročit, souběžný Restic se nespouští |
| `backup.sh`, NEIMPLEMENTOVANÉ | denně | poslední full starší než 8 dní, diff starší než 26 h, nebo snapshot `daily` starší než 26 h |
| `backup-verify.sh`, NEIMPLEMENTOVANÉ | týdně | jakákoli chyba |
| měsíční obnova z Resticu, NEIMPLEMENTOVANÁ | měsíčně | neúspěch, nebo poslední úspěch starší než 31 dní. One-shot N2 20. 12. 2026 tuto měsíční úlohu nenahrazuje |
| DR test | 2× ročně | naměřené RTO nad 4 h |
| Kontrola na domácím serveru | 15 min | nejnovější snapshot `wal` starší než 20 min, `daily` starší než 26 h, neobvyklý nárůst |
