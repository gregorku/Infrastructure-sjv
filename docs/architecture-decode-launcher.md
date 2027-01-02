# Architektura bezpečného decode launcheru

Stav: **D1 · ARCHITEKTONICKÝ NÁVRH**. Tento dokument navrhuje cílovou architekturu produkčního dekódování Wireless M-Bus telegramů a oddělené offline ověření kandidátního image ještě před produkčním schválením. Návrh není implementace, není ověření a není nasazení. Žádná služba launcheru, žádný produkční worker, žádné schválené spuštění připnutého image se `stdin:jsonl` a žádné offline ověření kandidátního image v repozitáři nejsou.

Tento zápis testy, Docker, PostgreSQL, VPS ani produkční databázi nespouštěl. Existující dokumenty, Python, SQL, shell ani Compose se tímto návrhem nemění.

Související evidence: [architecture.md](architecture.md) · [decisions.md](decisions.md) · [project-state.md](project-state.md) · [wmbusmeters-sontex.md](wmbusmeters-sontex.md) · [data-ingestion.md](data-ingestion.md) · [security.md](security.md) · [database-design.md](database-design.md)

## 1. Účel a současný stav

Cesta příjmu dnes končí `raw_telegrams` → `decode_queue`. `raw_telegram_daily` není zdroj dekódovací fronty. Runtime decode worker je **NEIMPLEMENTOVÁNO**. Dekódovací provoz je **NENASAZENO**. Produkční `decode_raw_telegram()` před lookupem AES obálky a před dešifrováním skončí `decoder_unverified`, dokud knihovna nespustí a neověří schválený image z produkčního pinu.

Knihovna `app/backend/sjv_decode` umí připravit JSONL požadavek, zkontrolovat roli `sjv_worker`, načíst KEK jen přes `load_kek()`, rozbalit obálku a validovat výstup dekodéru. `SubprocessDecoder` identitu image neověřuje. `docker_wmbusmeters_run()` spouští image podle tagu jen pro smoke test a veřejný `NOKEY` telegram. Stdin ani šifrovaný telegram tento helper nepřijímá.

Vlastní image `infrastructure-sjv/wmbusmeters:3.1.1-sontex868` byl sestaven 31. 12. 2026 na aktuálním produkčním VPS. Přesná obsahová identita tohoto image ve schválené evidenci zapsaná není. `wmbusmeters/pins` drží piny zdrojů a digest základního Debian image. Tag ani `WMBUSMETERS_VERSION=3.1.1` obsahovou identitu výsledného image neurčují. Sestavení z 31. 12. 2026 ještě neobsahuje mapování zbývajících 23 obsahových bajtů z 1. 1. 2027. Úplné dekódování 101 obsahových bajtů na sestaveném image zůstává **NEOVĚŘENO**.

Plánovaný `sjv-worker` v [architecture.md](architecture.md) má běžet jako kontejner bez Docker socketu. `docker.sock` se v Compose nikam nemountuje. Knihovna uvnitř aplikačního kontejneru proto sama nemůže Docker Engine inspectovat. Pouhé spuštění příkazu s názvem image identitu běžícího dekodéru neověří.

Tento návrh proto odděluje dvě služby a dvě identity image:

- decode worker v aplikačním kontejneru, s databází, KEK a AES lookupem, bez Docker socketu;
- hostitelský decode launcher jako privilegovaná bezpečnostní hranice s uzavřenou sadou operací Docker Engine, bez PostgreSQL a bez KEK;
- **kandidátní image**: přesné Image ID sestaveného image, který ještě není produkčně schválený;
- **schválený image**: přesné Image ID uložené v produkčním pinu.

Tag nikdy není autoritou pro spuštění. Stejný tag může ukazovat na jiný image. Create i inspect jdou jen podle Image ID, které daný režim launcheru smí použít.

Kruhová závislost D2/D3/D5 tímto návrhem končí. D2 zapíše kandidátní Image ID. D3 spustí launcher ve dvou oddělených režimech. D5 ověří kandidáta offline. Teprve úspěšné D5 dovolí samostatné produkční schválení a zápis pinu. Produkční pin není vstupní podmínkou D5.

## 2. Cílová architektura

### 2.1 Produkční cesta

```text
decode_queue
    │  FOR UPDATE SKIP LOCKED, role sjv_worker
    ▼
sjv-worker  (aplikační kontejner, bez docker.sock)
    │  sjv_meter_aes_key_for_raw_telegram
    │  load_kek() + decrypt_meter_key()
    │  JSONL jen v paměti procesu
    │  produkční Unix socket, protokol sjv-decode/1
    ▼
hostitelský decode launcher, režim production
    │  peer credentials produkčního workeru
    │  inspect Image ID jen z produkčního pinu
    │  create → inspect → attach → start → stdin
    ▼
wmbusmeters  (network none, read-only, stdin:jsonl)
    │  JSON na stdout
    ▼
sjv-worker validuje driver, id, úplnost
    │
    ▼
zápis výsledku až po validaci  (D6; dnes granty chybí)
```

### 2.2 Offline ověření kandidáta

```text
testovací postup D5  (oddělené oprávnění, bez produkčního workeru)
    │  JSONL jen v paměti testovacího procesu
    │  testovací Unix socket, oddělený od produkčního socketu
    ▼
hostitelský decode launcher, režim offline-validation
    │  peer credentials jen testovacího účtu
    │  inspect kandidátního Image ID z testovací evidence D2
    │  kandidátní Image ID neurčuje volající ani worker
    │  create → inspect → attach → start → stdin
    ▼
wmbusmeters  (stejná izolace jako v produkci)
    │  JSON na stdout
    ▼
porovnání HCA, historie, identity měřidla a úplnosti
    │  výsledek se nezapisuje do produkčních odečtů
    ▼
úspěch D5 dovolí samostatné schválení; pin se sám nezapíše
```

Režimy `production` a `offline-validation` jsou nesměnitelné. Launcher se nespouští v jednom režimu a později nepřepne do druhého. Chybějící produkční pin nespustí kandidátní image. Úspěšné D5 samo pin nezapíše a kandidátní image neschválí.

### 2.3 Decode worker

Navrhovaná služba `sjv-worker`:

- běží pod databázovou rolí `sjv_worker`;
- nemá Docker socket a nespouští Docker CLI;
- bere úlohy z `decode_queue` přes `FOR UPDATE SKIP LOCKED`;
- řádek fronty nevkládá;
- obálku AES klíče získá jen přes `EXECUTE` na `sjv_meter_aes_key_for_raw_telegram(bigint, date)`;
- tabulku `meter_aes_keys` přímo nečte a `sjv_meter_aes_key_for_time` nevolá;
- KEK načte jen schválenou cestou `load_kek()` z `/docker-data/infrastructure-sjv/secrets/app-kek`;
- cestu ke KEK od volajícího nepřijímá;
- dekódovací požadavek předá launcheru jen přes produkční Unix socket;
- testovací socket neotevírá a o spuštění kandidátního image nežádá;
- Image ID v požadavku neposílá;
- výsledek validuje knihovnou `sjv_decode`;
- nevalidované hodnoty, výsledek s `warning` a neúplný výsledek neukládá jako úspěšné dekódování.

Současný plán v [architecture.md](architecture.md) uvádí `sjv-worker` jako kontejner se stejným image jako collector a jiným entrypointem, na sítích `sjv-internal` a `sjv-egress`. Collector image dnes kopíruje jen `sjv_ingest` a `sjv_collector`. Produkční backendový image v repozitáři není. Worker image, Compose fragment workeru, UID procesu workeru a mount KEK zatím neexistují. D1 tyto chybějící části popisuje jako závislosti D6, ne jako existující schopnosti.

Worker potřebuje `sjv-internal` kvůli PostgreSQL. Dekódovací kontejner síť nepotřebuje. `sjv-egress` pro samotné dekódování není nutný.

Existující kontrakt fronty zůstává: worker má `SELECT` a sloupcový `UPDATE` u `attempts`, `next_attempt_at`, `locked_by`, `locked_at` a `last_error` a `DELETE` po vyčerpání pokusů. Zápis `decode_status` a vznik odečtu současné migrace workerovi nedávají. Runtime writer `meter_readings` a Sontex HCA dnes chybí. Aplikační role včetně `sjv_worker` na HCA tabulkách `INSERT` nemají; zápis má jít přes schválenou DEFINER cestu, až vznikne.

D5 produkční worker nespouští a `decode_queue` nemění.

### 2.4 Hostitelský decode launcher

Navrhovaná služba běží na hostiteli Docker Engine, tedy v Incus kontejneru SJV, ne uvnitř aplikačního kontejneru.

Launcher je **privilegovaná bezpečnostní hranice**. Přístup k Docker Engine dovoluje vytvářet kontejnery, číst jejich konfiguraci a ovládat jejich životní cyklus. Kompromitace launcheru proto není jen chyba dekódování; je to kompromitace hostitelského Engine v rozsahu oprávnění, která launcher skutečně dostane.

Launcher:

- je samostatný hostitelský proces pod samostatným OS účtem, odděleným od workeru, collectoru, testovacího účtu D5 i běžných správcovských účtů;
- má jen uzavřenou sadu Docker operací potřebných k inspecti Image ID daného režimu a k životnímu cyklu jednorázového dekódovacího kontejneru;
- v režimu `production` poslouchá jen na produkčním Unix socketu a jen protokolem `sjv-decode/1`;
- v režimu `offline-validation` poslouchá jen na testovacím Unix socketu a jen protokolem `sjv-decode/1`;
- obecné Docker API přes IPC nezpřístupňuje: žádný socket nepřijímá Docker příkazy, image, tag, síť, mount, user, entrypoint, command, environment ani jiné Engine volby;
- k PostgreSQL se nepřipojuje;
- KEK, `app-kek` ani `secrets/` nečte;
- každý požadavek mimo `sjv-decode/1` odmítne;
- není obecný Docker proxy.

Proces launcheru **nemá** `docker.sock`, **není** ve skupině `docker` a **nespouští** Docker CLI. Členství ve skupině `docker` je na tomto hostiteli fakticky široké oprávnění Engine. Účet ve skupině `docker` může typicky vytvořit privilegovaný kontejner, namountovat hostitelský filesystem a obejít izolaci ostatních služeb. Samotné zařazení launcheru, helperu volaného z launcheru, workeru nebo testovacího účtu do skupiny `docker` proto omezením oprávnění není.

Nezbytné operace Docker Engine získá launcher jen přes samostatný hostitelský helper:

- helper běží pod samostatným root účtem, odděleným od účtu launcheru;
- jen tento helper otevírá `docker.sock` a jen pro uzavřený seznam operací;
- helper přijímá příkazy jen od OS účtu launcheru přes lokální, launcheru vyhrazený kanál, který worker, testovací účet ani jiný proces neotevřou;
- helper nepřijímá libovolné Engine API, tag, síť, mount, user, entrypoint, command ani environment od volajícího;
- helper inspectuje image jen podle Image ID, které launcher v daném režimu načetl z evidence;
- helper vytváří, inspectuje, attachuje, startuje, zabíjí a odstraňuje jen kontejnery s vlastním decode labelem;
- helper nevolá compose, pull, tag, build, exec do cizích kontejnerů, sítě ani volume;
- helper sám JSONL neukládá a obecné Docker API přes žádný socket launcheru nezpřístupní.

Tato vazba není obecná Docker proxy. Worker ani testovací klient helper nevidí. Launcher helperu nepředá volby kontejneru z IPC požadavku. Helper provede jen pevný create s izolací z oddílu 4 a s Image ID, které launcher v daném režimu smí použít.

Současné pravidlo repozitáře dovoluje Docker příkazy jen v `scripts/lib/deploy/docker.sh`. Launcher a jeho helper jsou nová hostitelská služba. Jejich Docker volání musí zůstat stejně uzavřená. Zda helper později interně volá nové funkce v `docker.sh`, nebo má vlastní Engine klienta se stejným allowlistem, je implementační detail D3. Oprávnění už D1 určuje: účet launcheru bez skupiny `docker`, helper s uzavřeným seznamem operací, žádná obecná Docker proxy.

`compose/70-wmbusmeters.yml` zůstává volitelná definice pod profilem `wmbusmeters`. Include službu nespouští a není decode worker. Dlouho běžící `sjv-wmbusmeters` tento návrh nepoužívá. Každý požadavek má jednorázový kontejner.

### 2.5 Hranice tajemství

| Údaj | Worker | Testovací postup D5 | Launcher | Dekódovací kontejner |
| --- | --- | --- | --- | --- |
| PostgreSQL | ano, role `sjv_worker` | jen read-only čtení telegramů 3082 a 7447, bez zápisu | ne | ne |
| KEK | ano, jen `load_kek()` z root-only `app-kek` | jen systemd credential `app-kek`; původní soubor zůstává root-only | ne | ne |
| AES klíč měřidla | ano, jen v paměti a v JSONL | ano, jen v paměti a v JSONL testovacího procesu | ano, jen po dobu předání na stdin | ano, jen ze stdin |
| Docker Engine | ne | ne | ne přímo; jen přes root helper s uzavřeným seznamem | ne |
| Produkční pin | čte jen pro čtení | nepoužívá | v režimu `production` čte a inspectuje Image ID z pinu | je schváleným image, jen v produkci |
| Kandidátní Image ID | nečte a nespouští | testovací postup ho pevně určí; volající ho v požadavku neposílá | v režimu `offline-validation` čte testovací evidenci D2 | je kandidátním image, jen v offline režimu |

AES klíč nesmí být v argumentech, environment variables, logách, metrikách, `.env`, Compose, tmpfs ani na disku. JSONL s klíčem jde jen na stdin dekodéru. Obsah požadavku se nesmí zachytit do tracebacků, crash dumpů, diagnostiky Docker API ani systémových logů. JSONL se na disk neukládá. Immutable kopie v `bytes` a `str` nelze spolehlivě vynulovat; vrstva netvrdí vymazání všech kopií. Přepisuje se `bytearray` klíče ve workeru i v testovacím procesu D5.

## 3. Obsahové ověření image

### 3.1 Co je důkaz identity

Deklarovaný cíl knihovny je image `infrastructure-sjv/wmbusmeters:3.1.1-sontex868` a verze `3.1.1`. Deklarace není ověření.

Důkazem identity je jedna obsahová identita image, se kterou Docker Engine skutečně vytvořil kontejner. V produkci je tou identitou Image ID z produkčního pinu. Při D5 je tou identitou kandidátní Image ID zapsané testovacím postupem D2.

U image používaného tímto projektem je **image ID** z `docker image inspect --format '{{.Id}}'` digest konfigurace image. **Config digest** je tentýž údaj: SHA-256 konfiguračního blobu, který váže user, entrypoint, environment a řetěz vrstev. Image ID a config digest proto nejsou dva nezávislé důkazy. Evidence zapíše tuto jednu obsahovou identitu tak, jak ji Engine po sestavení vrátí, ve tvaru `sha256:` a 64 hex znaků. Launcher ji ověří jednou proti Image ID svého režimu. Dvojí zápis téže hodnoty se za druhé ověření nepovažuje.

Od této obsahové identity se odlišují jiné digesty:

- **Manifest digest** (`RepoDigest`) identifikuje manifest v registry. Lokální vlastní image bez push žádný schválený RepoDigest v evidenci nemá. Manifest digest, pokud později vznikne, obsahovou identitu konfigurace nenahrazuje.
- **Obsahová identita vrstev** (`RootFS.Layers`, DiffID) popisuje filesystem vrstev. Sama o sobě neváže user, entrypoint ani příkaz image, proto pin, kandidátní evidenci ani kontrolu `.Image` nenahrazuje.

Po `create` a před attach, startem i předáním JSONL musí `docker inspect` skutečně vytvořeného kontejneru vrátit `.Image` rovné Image ID daného režimu. Tag, `pull_policy: never` ani úspěšný inspect podle tagu tento krok nenahrazují.

Nedostatečné kontroly, které launcher ani knihovna nesmějí považovat za ověření:

- shoda tagu `infrastructure-sjv/wmbusmeters:3.1.1-sontex868`;
- úspěšný `docker image inspect` podle tagu bez porovnání s Image ID daného režimu;
- výstup `wmbusmeters --version` nebo `--help`;
- návrat JSON z libovolného procesu;
- tvrzení volajícího nebo launcheru, že dekodér je ověřený;
- existence kandidátního Image ID bez úspěšného D5 a bez samostatného schválení.

`--version` smí zůstat laboratorní smoke kontrolou `test-wmbusmeters.sh`. Produkční předání klíče na něm nestojí. D5 na něm také nestojí.

### 3.2 Dvě identity image

| Identita | Co je | Kde vzniká | Kdo ji smí použít ke spuštění |
| --- | --- | --- | --- |
| Kandidátní image | přesné Image ID sestaveného, dosud neschváleného image | D2, odděleně od produkčního pinu | jen launcher v režimu `offline-validation`, Image ID určuje testovací postup |
| Schválený image | přesné Image ID uložené v produkčním pinu | samostatné schválení až po úspěšném D5 | jen launcher v režimu `production` a produkční knihovna workeru |

Kandidátní Image ID není produkční pin. Produkční pin není kandidátní evidence. Stejná hex hodnota se smí objevit v obou evidencích až po úspěšném D5 a po samostatném schválení. Do té doby produkční cesta kandidátní Image ID nepoužije.

Přesná obsahová identita současného image ve schválené evidenci zapsaná není. D1 žádné Image ID nevymýšlí a z VPS ho nečte. Dokud produkční pin neexistuje, launcher v režimu `production` požadavek odmítne kódem `image_identity_unapproved` ještě před vytvořením kontejneru a worker ponechá `decoder_unverified`.

Sestavení 31. 12. 2026 navíc není image s úpravami driveru z 1. 1. 2027. Kandidát i pozdější pin musí patřit image, který má pozdější worker skutečně používat.

### 3.3 Ochrana proti změně tagu

Launcher image podle tagu nespouští. Postup v obou režimech:

1. Načte Image ID, které daný režim smí použít: produkční pin, nebo kandidátní evidenci D2.
2. Inspectuje image přímo podle této identity. Chybějící image nebo jiná identita požadavek odmítne.
3. Kontejner vytvoří z téže obsahové identity, ne z tagu.
4. Po vytvoření, před attach, startem i stdin, znovu inspectuje kontejner a porovná `.Image` s Image ID daného režimu.
5. Tag může mezitím ukazovat na jiný image. Protože create jde podle obsahové identity, změna tagu vytvořený kontejner nezmění. Neshoda `.Image` požadavek odmítne a kontejner odstraní. JSONL se nepředá.

Kontrola tagu před startem a start podle tagu by nechaly okno mezi ověřením a spuštěním. Create podle Image ID toto okno zavírá.

Volající v IPC Image ID neposílá. Worker ani testovací klient nemůže launcheru podstrčit jiné Image ID.

### 3.4 Uložení kandidátní a schválené identity

Navrhovaná evidence, dnes v layoutu neexistuje.

Kandidátní evidence D2:

- vyhrazený adresář, oddělený od produkčního pinu i od `/docker-data/infrastructure-sjv/state`, například `/docker-data/infrastructure-sjv/decode-candidate`
- soubor v tomto adresáři, například `/docker-data/infrastructure-sjv/decode-candidate/wmbusmeters-candidate-image`
- obyčejný soubor, ne symlink
- obsah jen necitlivé údaje: jedna obsahová identita image, tedy image ID / config digest, tag jen pro evidenci, datum zápisu kandidáta, identifikátor build contextu nebo commitu, výsledek povinných kontrol sestavení
- zápis jen rootem při zápisu kandidáta D2
- čte ji testovací postup D5 a launcher v režimu `offline-validation`
- produkční worker ji nečte a ke spuštění ji nepoužije
- zápis kandidáta image neschvaluje

Produkční pin:

- vyhrazený adresář pinu, oddělený od `/docker-data/infrastructure-sjv/state`
- soubor pinu v tomto adresáři, například `/docker-data/infrastructure-sjv/decode-pin/wmbusmeters-approved-image`
- obyčejný soubor, ne symlink
- obsah jen necitlivé údaje: jedna obsahová identita image, tedy image ID / config digest, tag jen pro evidenci, datum schválení, identifikátor build contextu nebo commitu, výsledek D5 a výsledek povinných kontrol. Manifest digest a digesty vrstev smí evidence zapsat jen jako doplněk, ne jako náhradu obsahové identity
- zápis jen při samostatném produkčním schválení po úspěšném D5, nebo při pozdějším opětovném schválení, a jen rootem
- launcher v režimu `production` i knihovna workeru soubor jen čtou
- Git tento runtime pin nenahrazuje; zdrojový zápis pinu patří do evidence v repozitáři až po schválení, runtime kopie patří na hostitele

Vlastník obou souborů zůstává root. Mód `600` u souboru `root:root` by neprivilegovanému čtenáři čtení nedovolil. Oddíl 7 přitom vyžaduje, aby produkční pin četla i knihovna ve workeru. Zápis proto zůstane jen rootovi a čtení dostanou čtenáři samostatnými read-only právy.

Navrhovaný model oprávnění produkčního pinu:

- zápis souboru i adresáře: jen root;
- čtení: vyhrazená skupina pinu, jejímž členem je účet launcheru i účet workeru;
- soubor: vlastník root, skupina pinu, mód `640`;
- adresář pinu: vlastník root, skupina pinu, mód `750`, aby skupina mohla adresář projít a soubor přečíst, ale nemohla v něm soubor založit, smazat ani přejmenovat;
- worker kontejner dostane read-only bind mount souboru nebo adresáře pinu;
- launcher ani worker pin nemění.

Navrhovaný model oprávnění kandidátní evidence:

- zápis souboru i adresáře: jen root;
- čtení: vyhrazená skupina kandidáta, jejímž členem je účet launcheru a testovací účet D5;
- soubor: vlastník root, skupina kandidáta, mód `640`;
- adresář kandidáta: vlastník root, skupina kandidáta, mód `750`;
- účet workeru do skupiny kandidáta nepatří a adresář kandidáta nemountuje;
- worker proto kandidátní Image ID nečte a nemůže ho použít jako náhradu pinu.

Existující `/docker-data/infrastructure-sjv/state` má mód `700`. Pin ani kandidátní evidence v tomto adresáři by neprivilegovaný účet nepřečetly ani při skupinovém čtení souboru, protože by adresář neprošly. Proto evidence nepatří do současného `state/`.

Konkrétní jména skupin, GID a mapování UID/GID musí D2, D3 a D6 ověřit. Worker běží v kontejneru, takže čtenář pinu je proces po mapování identity. Členství ve skupině a práva musí platit pro identitu, kterou souborový systém skutečně vidí.

### 3.5 Režimy launcheru

Launcher má právě dva režimy. Režim se určí při startu procesu a za běhu se nemění.

**`offline-validation`**

- povoluje jen explicitní testovací požadavky;
- spouští jen kandidátní Image ID zapsané D2 a pevně určené testovacím postupem;
- poslouchá jen na testovacím socketu;
- přijímá jen peer UID testovacího účtu D5;
- produkční pin nečte jako autoritu spuštění;
- worker k tomuto režimu nemá přístup.

**`production`**

- povoluje jen Image ID z produkčního pinu;
- poslouchá jen na produkčním socketu;
- přijímá jen peer UID workeru;
- kandidátní evidenci nečte jako autoritu spuštění;
- chybějící nebo neúplný pin požadavek odmítne.

Zákazy přechodu:

- launcher v režimu `production` kandidátní image nespustí, ani když pin chybí;
- launcher v režimu `offline-validation` produkční pin nespustí jako náhradu kandidáta;
- jeden socket neslouží oběma režimům;
- testovací požadavek na produkčním socketu je `client_unauthorized` nebo `launcher_mode_rejected`;
- produkční požadavek na testovacím socketu je totéž;
- úspěšné D5 launcher samo nepřepne do `production` a pin nezapíše.

### 3.6 Aktualizace a opětovné schválení

Nový image vzniká jen z runtime contextu `/docker-data/stacks/infrastructure-sjv/wmbusmeters` postupem `init.sh` a `build-wmbusmeters.sh`. `deploy.sh` image nestaví.

Postup nového image:

1. Sestavit image z ověřeného contextu.
2. D2: zapsat novou obsahovou identitu image jako kandidáta, odděleně od schváleného pinu. Provést kontroly sestavení: user `10003` / `wmbusmeters`, entrypoint `/usr/bin/wmbusmeters`, smoke `--help` / `--version` jen jako doplněk, dostupnost driveru `sontex868`, veřejný `NOKEY` telegram.
3. D3 a D4 mohou existovat dřív, než kandidát projde D5. Produkční režim bez pinu zůstane fail-closed. D4 na produkční cestě kandidáta nespouští.
4. D5: offline ověření skutečných SJV telegramů 3082 a 7447 měřidla 21771942 na kandidátním Image ID, bez produkčního zápisu.
5. Teprve po úspěšném D5 lze kandidátní Image ID samostatně schválit a zapsat jako produkční pin. Neúspěšný nebo neúplný test kandidáta zamítne.
6. Po zápisu pinu starý pin přestane platit. Launcher v režimu `production` i worker nový pin načtou. Rozpracovaný kontejner starého pinu se dokončí, nebo se při neshodě odmítne.
7. Rollback je návrat na dříve schválenou obsahovou identitu, pokud ten image na hostiteli ještě je. Návrat na samotný tag rollback není.

Automatické přijetí nového image jen proto, že tag zůstal stejný, nebo jen proto, že D5 uspělo, je zakázané. D5 kandidáta neschvaluje. Schválení je samostatný root zápis pinu.

## 4. Bezpečnost jednorázového kontejneru

Každý požadavek vytvoří nový kontejner. Dlouho běžící dekodér a opakované použití cache wmbusmeters jsou zakázané. Stejná izolace platí pro `production` i `offline-validation`.

Před předáním JSONL musí inspect kontejneru potvrdit všechny body:

| Kontrola | Požadovaná hodnota |
| --- | --- |
| Image | `.Image` rovno Image ID daného režimu: kandidátní Image ID v `offline-validation`, schválené Image ID z pinu v `production` |
| User | `10003`, `10003:10003` nebo `wmbusmeters`, shodně s image |
| Entrypoint | `["/usr/bin/wmbusmeters"]` |
| Command / argumenty | `--silent`, `--format=json`, `stdin:jsonl` |
| Síť | `NetworkMode=none` |
| Kořen | `ReadonlyRootfs=true` |
| Capabilities | `CapDrop` obsahuje `ALL`; žádný `CapAdd` |
| Privileges | `no-new-privileges:true`; `Privileged=false` |
| Mounty | žádný bind mount, žádný named volume, žádný tmpfs s klíčem |
| Porty | žádný publikovaný port, žádný `PortBindings` |
| Docker socket | žádný mount `docker.sock` |
| Environment | žádná proměnná navíc proti image; žádné `MQTT_*`, `PG_*`, `SJV_*`, klíč ani KEK |
| Databáze | žádná síť k `sjv-postgresql`, žádný connection string |
| Stdin | otevřený stdin (`OpenStdin=true`) |
| Jméno a label | jméno `sjv-decode-<run-id>`; label `sjv.decode-launcher=1` a `sjv.decode-run=<run-id>` |
| Restart | `RestartPolicy=no` |
| AutoRemove | kontejner se po kontrole odstraní launcherem; `--rm` je přípustné jen pokud inspect po `create` a před attach stále jde spolehlivě provést |

Odchylka od kteréhokoli bodu je `container_config_rejected`. JSONL se nepředá. Kontejner se odstraní. Inspect probíhá po `create` a před `attach`, `start` i odesláním JSONL.

Aktuální `docker_wmbusmeters_run()` už používá `--network none`, `--read-only`, `--cap-drop ALL` a `no-new-privileges:true`. User v helperu explicitně nenastavuje; image má `USER wmbusmeters` a UID `10003`. Compose fragment `70-wmbusmeters.yml` má `user: "10003:10003"`, `network_mode: none` a `read_only: true`. Produkční i offline launcher musí user nastavit a inspectem ověřit. Helper smoke cesty se kvůli šifrovaným telegramům nerozšiřuje.

Dekódovací kontejner nesmí zapisovat AES klíč na disk. Image má read-only kořen. Launcher klíč do souboru, argumentu ani environmentu nedává. JSONL se na disk neukládá. Stdout dekodéru smí obsahovat dekódovaná pole měřidla. Stdout ani stderr se nesmí zapisovat do trvalého souboru s JSONL požadavkem. Log launcheru nese jen kód, `run-id` a velikosti, ne telegram, klíč ani JSONL. Diagnostika Docker API, `docker` CLI debug, engine log a core dump nesmějí zachytit stdin ani tělo požadavku.

Při jakékoli nejistotě inspectu, timeoutu Docker API nebo neúplné odpovědi Engine launcher požadavek odmítne ještě před předáním JSONL. To platí i v režimu `offline-validation`.

## 5. IPC protokol

### 5.1 Sockety a oprávnění

Cesty zakládá `scripts/install-decode-host.sh`. Layout `init.sh` je nezakládá.

Produkční socket:

- adresář `/docker-data/infrastructure-sjv/decode`
- socket `/docker-data/infrastructure-sjv/decode/launcher.sock`
- adresář: mód `750`, vlastník účet launcheru, skupina společná s workerem
- socket: mód `660`, stejný vlastník a skupina
- worker kontejner dostane bind mount jen tohoto adresáře, read-write kvůli socketu, bez `docker.sock`

Testovací socket:

- adresář `/docker-data/infrastructure-sjv/decode-offline`
- socket `/docker-data/infrastructure-sjv/decode-offline/launcher.sock`
- adresář: mód `750`, vlastník účet launcheru, skupina společná jen s testovacím účtem D5
- socket: mód `660`, stejný vlastník a skupina
- worker tento adresář nemountuje a k socketu se nepřipojí
- produkční launcher tento socket neotevírá

Společná pravidla:

- žádný world přístup;
- socket ani adresář nesmí být symlink;
- jeden socket neslouží oběma režimům.

Společný zámek souběhu:

- adresář `/docker-data/infrastructure-sjv/decode-lock`: vlastník root, skupina `11030`, mód `750`;
- soubor `/docker-data/infrastructure-sjv/decode-lock/concurrency.lock`: vlastník root (UID `0`), skupina `11030`, mód `0660`, běžný soubor;
- zámek připravuje root; launchery ho jen otevírají a nevytvářejí, nenahrazují ani neodstraňují;
- mód `750` dovolí skupině `11030` adresář projít a soubor otevřít, ale nedovolí soubor smazat ani přepsat.

Hostitelské identity, které instalace zakládá:

| Role | Účet nebo skupina | UID/GID |
| --- | --- | --- |
| produkční launcher | `sjv-decode-launcher` | 11001:11001 |
| offline launcher | `sjv-decode-offline` | 11002:11002 |
| worker klient | `sjv-decode-worker` | 11011:11011 |
| offline klient D5 | `sjv-decode-d5` | 11012:11012 |
| skupina pinu | `sjv-decode-pin` | GID 11021 |
| skupina kandidáta | `sjv-decode-candidate` | GID 11022 |
| skupina helperu a zámku | `sjv-decode-helper` | GID 11030 |

Doplňková členství: produkční launcher `11021`, `11030`, `11011`; offline launcher `11022`, `11030`, `11012`; worker `11021`; D5 `11022`. Mapování UID workeru z aplikačního kontejneru na hostitele ověří až D6 připojením a `SO_PEERCRED`. Do té doby platí: peer UID musí být právě schválené UID klienta daného socketu, jak ho vidí hostitel launcheru.

### 5.2 Autentizace klienta

`SO_PEERCRED` vrací `uid`, `gid` a `pid` protistrany. `gid` je **primární GID** procesu. Doplňkové skupiny v `SO_PEERCRED` nejsou. Oprávnění socketu s módem `660` jádro při `connect` vyhodnocuje podle credentials klienta včetně doplňkových skupin. Primární GID a členství v doplňkové skupině proto nejsou totéž:

- přístup k socketu může vzniknout doplňkovou skupinou, i když primární GID soketové skupině neodpovídá;
- kontrola `SO_PEERCRED.gid` vidí jen primární GID;
- D3 proto nesmí zaměnit kontrolu primárního GID za důkaz doplňkového členství, ani naopak.

Worker má podle plánu běžet v kontejneru. Launcher na hostiteli uvidí UID a GID po mapování z kontejneru. Bez user namespace bývá UID v kontejneru stejné jako na hostiteli Engine. Při `userns-remap` nebo jiném mapování se hodnoty liší. D1 konkrétní mapování nepředjímá. D3 a D6 musí ověřit skutečné peer UID a primární GID workeru i launcheru na běžícím systému. D5 totéž ověří pro testovací účet.

Po `accept` launcher čte `SO_PEERCRED`. Požadavek přijme jen když:

- socket odpovídá režimu procesu;
- `uid` je schválené hostitelské UID klienta toho socketu po ověřeném mapování: worker na produkčním socketu, testovací účet D5 na testovacím socketu;
- případná kontrola `gid` používá jen schválené primární GID a D3 ji výslovně zapne až po ověření;
- socket má očekávaná práva a není symlink.

Jiný klient dostane `client_unauthorized` a spojení se zavře. Obsah požadavku se v tom případě nečte, nebo se zahodí bez logování obsahu. Worker na testovacím socketu je neoprávněný klient. Testovací účet na produkčním socketu je neoprávněný klient.

Klient po `connect` čte `SO_PEERCRED` serveru. UID serveru musí být schválené hostitelské UID launcheru. Jiný proces na stejné cestě knihovna ani testovací postup za launcher nepovažuje.

Samotná možnost zápisu do socketu bez peer credentials nestačí. Samotné tvrzení procesu, že je launcher, nestačí.

### 5.3 Verze, framing a limity

- Protokol: `sjv-decode/1`. Jiná verze je `protocol_unsupported`.
- Transport: `AF_UNIX` `SOCK_STREAM`.
- Framing: 4 bajty délky big-endian, potom právě tolik bajtů UTF-8 JSON objektu. Za rámečkem nesmí následovat další bajty téhož požadavku.
- Jeden požadavek, jedna odpověď, jedno spojení.
- Maximální požadavek: 4096 bajtů JSON těla.
- Maximální odpověď: 65536 bajtů JSON těla.
- Maximální stdout dekodéru: 65536 bajtů. Překročení je `decoder_output_too_large`.
- Maximální stderr dekodéru: 8192 bajtů. Stderr se do odpovědi klienta nevrací; slouží jen k rozhodnutí o chybě a do logu nejde s obsahem telegramu.

Požadavek obsahuje jen:

- `protocol`: `sjv-decode/1`
- `request_id`: neprůhledný identifikátor bez tajemství
- `jsonl`: jeden řádek dekódovacího požadavku

Požadavek **neobsahuje** Image ID, tag, režim launcheru, síť, mount ani jiné Docker volby. Image ID určuje jen evidence daného režimu.

`jsonl` musí být jeden JSON objekt s právě poli `_`, `telegram`, `key`, `driver`, `format`. `_` je `decode`. `format` je `wmbus`. `driver` je `sontex868` nebo allowlist `apator08`, `apator162`, `apator172`, `apatorna1`. `telegram` a `key` jsou hex. Jiná pole, druhý řádek nebo neplatný JSON jsou `protocol_invalid`.

Odpověď obsahuje jen:

- `protocol`
- `request_id`
- `status`: `ok` nebo `error`
- `code`: stabilní kód bez klíče
- `verified_image_identity` jen při úspěšném ověření, tedy jedna obsahová identita image daného režimu
- `decoder_stdout` jen při `status=ok`, bez stderr
- `decoder_returncode`

Launcher JSON dekodéru jako úspěšné měření neinterpretuje. Validaci driveru, `id`, `warning` a úplnosti dělá v produkci až knihovna workeru. V D5 ji dělá testovací postup. Úspěšná odpověď launcheru v D5 image neschvaluje.

### 5.4 Timeout, souběh a přerušení

Navrhované limity D1, k potvrzení v D3:

- přijetí a přečtení požadavku: 5 s
- inspect image a kontejneru: 5 s
- běh dekodéru: 30 s, shodně s dnešním výchozím timeoutem `SubprocessDecoder`
- zápis odpovědi: 5 s
- souběh: nejvýše 1 aktivní dekódovací kontejner na hostiteli; další spojení dostane `concurrency_limited`

Produkční i offline režim sdílejí tento limit jednoho dekódovacího kontejneru, aby na hostiteli neběžely dva dekodéry se šifrovanými telegramy najednou. Režimy se tím neslučují: každý proces poslouchá jen na svém socketu.

Launcher požadavky neřadí do fronty na disk ani do trvalé paměťové fronty s JSONL. Worker má vlastní `decode_queue` v PostgreSQL. D5 frontu nepoužívá.

Při přerušení spojení launcher:

- přestane čekat na výsledek;
- pošle kontejneru kill, pokud ještě běží;
- kontejner odstraní;
- JSONL z paměti zahodí;
- úspěšnou odpověď už neposílá.

Worker po ztrátě spojení výsledek za úspěch nepovažuje. Frontový řádek zůstane k dalšímu pokusu podle pravidel D6. AES klíč se znovu načte až v novém pokusu po novém ověření. Testovací postup D5 po ztrátě spojení výsledek také neuzná.

### 5.5 Zákaz logování a ukládání požadavků

Launcher, worker ani testovací postup D5 nelogují `jsonl`, `telegram`, `key`, KEK ani hex klíče. Request se neukládá do souboru, fronty launcheru, journald payloadu ani metriky. JSONL se na disk neukládá. JSONL nejde do argumentu ani do environmentu. Obsah požadavku se nesmí objevit v tracebacku, crash dumpu, core dumpu, diagnostice Docker API, debug výstupu Docker CLI, engine logu ani v systémových lozích. `last_error` ve `decode_queue` smí nést jen stabilní kód. Výjimka a chybová hláška smí nést jen stabilní kód, ne tělo požadavku.

### 5.6 Chybové kódy

Chyby před předáním klíče:

| Kód | Význam |
| --- | --- |
| `client_unauthorized` | peer credentials nebo práva socketu nesedí |
| `launcher_mode_rejected` | požadavek přišel na socket nebo režim, který ho nesmí přijmout |
| `protocol_invalid` | framing, JSON nebo schéma požadavku |
| `protocol_unsupported` | jiná verze protokolu |
| `request_too_large` | překročený limit požadavku |
| `launcher_unavailable` | socket chybí nebo launcher daného režimu neběží |
| `docker_unavailable` | Docker Engine nebo root helper neodpovídá |
| `image_identity_unapproved` | produkční pin chybí |
| `candidate_identity_missing` | kandidátní Image ID pro offline režim chybí |
| `image_missing` | Image ID daného režimu na hostiteli není |
| `image_identity_mismatch` | inspect obsahové identity image nebo `.Image` kontejneru nesedí |
| `container_config_rejected` | kontejner nemá povinnou izolaci |
| `concurrency_limited` | už běží povolený počet dekódování |
| `decoder_unverified` | knihovna launcher nebo identitu neověřila |

Chyby během dekódování, po předání JSONL:

| Kód | Význam |
| --- | --- |
| `decoder_failed` | nenulový exit, pád kontejneru, chyba Engine po startu |
| `decoder_timeout` | dekodér nedoběhl v limitu |
| `decoder_output_too_large` | stdout přesáhl limit |
| `invalid_decoder_output` | stdout není použitelný JSON objekt |
| `decode_failed` | dekodér vrátil chybový objekt |
| `connection_lost` | spojení spadlo před platnou odpovědí |

Knihovní kódy po odpovědi launcheru zůstávají: `identity_mismatch`, `unknown_driver`, `invalid_decoder_output`, `decode_failed`. `warning` není chyba launcheru; knihovna nastaví `complete=false` a `eligible_for_storage=false`. V D5 stejný výsledek kandidáta zamítne.

## 6. Životní cyklus kontejneru

Pořadí je stejné v obou režimech. Liší se jen socket, klient a zdroj Image ID.

1. **Přijetí požadavku.** Launcher přijme spojení na socketu svého režimu. Při plném souběhu spojení odmítne.
2. **Ověření klienta.** `SO_PEERCRED` a práva socketu. Selhání končí před čtením JSONL, nebo po zahození bajtů bez jejich logování.
3. **Validace protokolu.** Framing, velikost, verze, schéma, allowlist driveru. Neplatný požadavek kontejner nevytvoří. Požadavek s Image ID nebo Docker volbou je `protocol_invalid`.
4. **Ověření image režimu.** V `production` načtení pinu a inspect image podle schváleného Image ID. V `offline-validation` načtení kandidátní evidence D2 a inspect image podle kandidátního Image ID. Tag se k create nepoužije.
5. **Create.** Root helper vytvoří jednorázový kontejner z obsahové identity, s pevnou izolací, otevřeným stdin a bez startovacích tajemství. Label a `run-id` vzniknou při create. Kontejner v tomto kroku ještě neběží.
6. **Inspect.** Launcher inspectuje skutečně vytvořený kontejner podle oddílu 4, včetně `.Image`. Teprve úplná shoda dovolí pokračovat. JSONL se před úspěšným inspectem neodesílá.
7. **Attach.** Launcher se připojí ke stdin, stdout a stderr vytvořeného kontejneru. Attach před startem zabrání ztrátě výstupu a závodu se stdin.
8. **Start.** Launcher kontejner nastartuje. Start před inspectem je zakázaný.
9. **Stdin.** Launcher zapíše právě jeden JSONL řádek. Argumenty kontejneru klíč neobsahují.
10. **Uzavření stdin.** Launcher stdin zavře, aby dekodér dostal EOF a mohl skončit.
11. **Čtení výstupu.** Stdout a stderr se čtou s limitem a timeoutem 30 s. Překročení limitu nebo času kontejner ukončí.
12. **Vrácení výsledku.** Klient dostane kód, ověřenou obsahovou identitu image a při úspěchu stdout. Klíč se v odpovědi nevrací.
13. **Odstranění kontejneru.** Launcher kontejner zastaví, pokud běží, a odstraní ho. Selhání odstranění se zapíše jako provozní chyba bez payloadu a další požadavek se nepustí, dokud osiřelý kontejner téhož launcheru nezmizí.
14. **Úklid po pádu.** Při startu launcheru a po návratu Docker Engine launcher najde kontejnery s labelem `sjv.decode-launcher=1` a odstraní je. Cizí kontejnery bez tohoto labelu nemění.

Souběh: jeden aktivní dekódovací kontejner, jeden zámek launcheru. Produkční i offline launcher sdílejí `/docker-data/infrastructure-sjv/decode-lock/concurrency.lock`. Adresář `decode-lock/` připravuje root jako `root:11030` mód `750`. Soubor zámku připravuje root jako vlastník UID `0`, skupina `11030`, mód `0660`. Launchery zámek jen otevírají; nevytvářejí ho, nenahrazují ani neodstraňují. Worker souběh fronty řeší `FOR UPDATE SKIP LOCKED` a zámkem řádku. Dva workery by vyžadovaly stejný socketový allowlist; D1 počítá s jedním worker procesem, dokud D6 nerozhodne jinak. D5 běží jen když produkční dekódování neběží, nebo až produkční launcher souběh uvolní.

Ochrana proti osiřelým kontejnerům: label, startovní úklid, úklid po timeoutu, úklid po ztrátě klienta, zákaz `--restart`. Kontejner bez labelu launcheru se decode cestou nespouští.

Po restartu hostitele socket zmizí se souborovým systémem runtime, nebo zůstane jako mrtvý socket. Start launcheru starý socket odstraní jen když peer už neposlouchá, vytvoří nový socket a uklidí označené kontejnery. Worker mezitím dostane `launcher_unavailable` a klíč dekodéru nepředá.

## 7. Napojení na existující `sjv_decode`

Produkční kontrakt knihovny zůstává:

- `decode_raw_telegram()` vyžaduje `current_user = sjv_worker`;
- neověřený dekodér skončí `decoder_unverified` před AES lookupem a před dešifrováním;
- KEK načte jen `load_kek()`;
- lookup jde přes `lookup_meter_aes_key_enc()` a `sjv_meter_aes_key_for_raw_telegram`;
- JSONL sestaví interní `_build_decode_request()`; veřejné API ho neexportuje;
- `format` je `wmbus`;
- výstup validuje `interpret_decoder_output()`;
- dekódovaný `driver` musí odpovídat `meters.driver` a `id` musí odpovídat `meters.wmbus_id`;
- `warning` znamená `complete=false` a `eligible_for_storage=false`;
- `decoder_identity_verified` a `eligible_for_storage` knihovna nenastaví podle identity dodané volajícím;
- izolovaná cesta v `app/backend/tests/sjv_decode_isolated.py` zůstává mimo produkční API, bez produkčního lookupu a jen s allowlistem testovacích klíčů.

Dnes `production_decoder_is_verified()` vždy vrací nepravdu a `library_decoder_identity()` vrací neověřenou identitu. Volající předává objekt `decoder`. To pro D4 nestačí.

Navrhované rozlišení důvěry:

- Produkční `decode_raw_telegram()` v D4 přestane přijímat libovolný objekt dekodéru. Knihovna si klienta launcheru vytvoří sama.
- Klient ověří pevnou cestu **produkčního** socketu, práva, že cesta není symlink, a `SO_PEERCRED` UID launcheru.
- Knihovna testovací socket neotevírá.
- Knihovna sama načte schválený pin read-only právy workeru. Pin nemění. Kandidátní evidenci nenačítá.
- Úspěch launcheru knihovna přijme jen když odpověď nese stejnou obsahovou identitu image jako pin, který knihovna načetla.
- `decoder_identity_verified=true` nastaví jen tato knihovní cesta po úspěšném IPC a shodě pinu.
- `SubprocessDecoder`, izolovaný testovací dekodér a objekt s vlastní metodou `identity()` zůstanou na produkční cestě `decoder_unverified`.
- Izolované testy dál nesmí dostat produkční AES klíč ani produkční DB spojení.
- D5 produkční `decode_raw_telegram()` nevolá, protože ta cesta vyžaduje `sjv_worker`, produkční pin a později zápis výsledku. D5 používá testovací klienta na testovacím socketu.

Launcher sám o sobě knihovně nestačí. Knihovna ověřuje protistranu produkčního socketu a pin. Launcher ověřuje Docker image a konfiguraci kontejneru. Obě strany musí uspět, jinak klíč na stdin dekodéru nejde.

Dokud D3 a D4 nejsou hotové, nebo dokud po D5 neexistuje produkční pin, produkční cesta zůstává fail-closed.

## 8. Offline ověření D5

D5 ověřuje kandidátní image na skutečných telegramech SJV ještě před produkčním schválením.

Rozsah:

- měřidlo Sontex 868, W-MBus ID `21771942`, `meter_id = 75`;
- telegram z 31. 12. 2026, ID `3082`;
- telegram z 1. 1. 2027, ID `7447`;
- bajty těchto telegramů v Gitu nejsou a D5 je do Gitu nedoplní, pokud to samostatné rozhodnutí nepovolí.

Podmínky běhu:

- launcher běží v režimu `offline-validation`;
- Image ID je kandidátní Image ID zapsané D2 a pevně určené testovacím postupem;
- požadavek jde jen přes testovací socket a testovací účet;
- dekódování jde přes `stdin:jsonl` a stejnou izolaci kontejneru jako v oddílu 4;
- produkční záznamy, `raw_telegrams`, `decode_queue`, `meter_readings` a HCA tabulky zůstanou beze změny;
- výsledek se nezapisuje do produkčních tabulek odečtů;
- D5 nevolá produkční worker a nemění `decode_status`.

Porovnání:

- identita měřidla: driver `sontex868` a `id` `21771942`;
- HCA: u `3082` `current_consumption_hca = 221`, u `7447` `current_consumption_hca = 0`;
- historie: u `3082` `history_17_hca = 188`, u `7447` `history_17_hca = 221`, `consumption_at_set_date_hca` `176` a `221`, `base_hca = 106`;
- úplnost: výsledek bez `warning` a bez hlášení částečného dekódování; dřívější `78 of 101` úspěch D5 není.

Neúplný, neplatný nebo neshodný výsledek znamená zamítnutí kandidáta. Úspěšné D5 samo kandidátní Image ID neschválí a produkční pin nezapíše.

Neočekávaná výjimka v `sjv_decode.d5` se vypíše jen jako `d5_failed phase=<identifikátor>`. Identifikátor je pevný a označuje fázi, ne obsah výjimky, traceback, telegram, JSONL, AES klíč, obálku, KEK, databázovou URL, heslo ani stdout dekodéru. Existující `DecodeError` kódy zůstávají beze změny a fázi nevypisují. Úspěšný běh dál tiskne jen dva veřejné diagnostické objekty bez telegramových bajtů a klíčů.

Pevné identifikátory fází:

- `database_url_load`
- `database_connect`
- `database_read_only`
- `database_role_check`
- `offline_launcher_preflight`
- `telegram_3082_load`, `telegram_3082_aes_lookup`, `telegram_3082_kek_load`, `telegram_3082_key_decrypt`, `telegram_3082_decode`, `telegram_3082_result_validation`
- `telegram_7447_load`, `telegram_7447_aes_lookup`, `telegram_7447_kek_load`, `telegram_7447_key_decrypt`, `telegram_7447_decode`, `telegram_7447_result_validation`
- `result_serialization`

Zdrojový D5 klient je v `app/backend/sjv_decode/offline_client.py` a `d5.py`. Používá existující offline launcher a protokol `sjv-decode/1`, ne nový launcher a ne Docker Engine. Role musí být `sjv_decode_d5`. Spojení se nejdřív nastaví jako read-only, teprve potom běží `SELECT current_user`. Preflight předchází AES lookupu. Identitu telegramu a allowlist ověří `sjv_decode_d5_load_telegram()`. AES obálku bere jen z `sjv_decode_d5_aes_key_for_raw_telegram()`. D5 nemá `SELECT` na `raw_telegrams`, `meters`, `meter_aes_keys`, `decode_queue`, `meter_readings`, `reading_provenance` ani HCA tabulky a nemá `EXECUTE` na obecnou funkci `sjv_meter_aes_key_for_raw_telegram`. Produkční worker tuto obecnou funkci dál používá. Allowlist je tabulka `sjv_decode_d5_telegram_allowlist` se dvěma řádky `3082` a `7447`; zápis má jen `sjv_owner`. Funkce jsou `SECURITY DEFINER`, vlastník `sjv_owner`, `search_path=public, pg_temp`, a vyžadují read-only transakci. Kontrolují meter `75`, W-MBus ID `21771942`, driver `sontex868`, rok partition a access number z `canonical_frame` i ze sloupce. KEK načte jen `load_d5_kek()` ze systemd credential `${CREDENTIALS_DIRECTORY}/app-kek`. Chybějící `CREDENTIALS_DIRECTORY`, prázdná hodnota nebo chybějící credential skončí fail-closed. `APP_KEK_PATH` se jako záloha nepoužije. Původní soubor `/docker-data/infrastructure-sjv/secrets/app-kek` zůstává root-only a účet `sjv-decode-d5` ho přes skupiny ani ACL nedostane. Produkční dekodér dál používá `load_kek()`. Výsledek se nezapisuje. Načtení D5 credential je ve zdrojovém kódu · **IMPLEMENTOVÁNO · NEOVĚŘENO**. Hostitelský D5 runtime: **IMPLEMENTOVÁNO** ve zdrojovém kódu — venv `/opt/sjv-decode-d5/venv` ze skupiny `d5` v `app/backend/pyproject.toml`, URL soubor `/var/lib/sjv-decode-d5/database.url`, root-only jednotka `ops/systemd/sjv-decode-d5-url.service` a jednotka `ops/systemd/sjv-decode-d5.service` s `LoadCredential=`. **OVĚŘENO:** `app/backend/uv.lock` pomocí `uv` 0.14.0 a `uv lock --check`. **NAINSTALOVÁNO:** venv `/opt/sjv-decode-d5/venv` na VPS. URL přípravná jednotka a D5 systemd jednotka zatím nainstalované nejsou. **NEPROVEDENO:** skutečné dekódování telegramů `3082` a `7447`. Compose `sjv-postgresql` nemá pevnou IP. Před každým D5 během zjistí root-only přípravný krok aktuální IPv4 kontejneru `sjv-postgresql` na `sjv-internal` přes Docker Engine, ověří běh a právě tuto síť a zapíše URL atomicky. Port je `5432`. Host se nebere z `.env` ani z historické IP. D5 samo Docker Engine nepoužívá a socket Dockeru nedostane. Zdrojová příprava není instalace jednotky ani ověřené dekódování. Access number se v klientovi dál čte z vráceného `canonical_frame` stejným pravidlem jako ingest: CI je bajt 10, u dlouhé TPL hlavičky `0x72`/`0x5B`/`0x7C` je ACC bajt 15, jinak bajt 11. D5 cílové hodnoty jsou `13` pro telegram `3082` a `22` pro telegram `7447`. HCA porovnání `221`/`0`, `176`/`221`, `base_hca = 106` a `history_17_hca` `188`/`221` přebírá tabulku v [wmbusmeters-sontex.md](wmbusmeters-sontex.md#ověřené-chování-na-skutečných-telegramových-vzorcích) a oddíl 8 tohoto dokumentu. Bajty telegramů v Gitu nejsou. Tento zápis je znovu nedekódoval. Migrace 0043 a izolované ACL testy jsou ve zdrojovém kódu · **IMPLEMENTOVÁNO · NEOVĚŘENO**.

## 9. Chybové a provozní scénáře

Dočasné chyby nechají telegram ve frontě k dalšímu pokusu. Trvalé chyby po vyčerpání pokusů vedou k `decode_status = failed` a smazání řádku fronty, až na to bude mít worker grant a runtime. Neúplný výsledek se jako úspěšné dekódování neoznačí. D5 frontu ani `decode_status` nemění.

| Scénář | Chování | Druh |
| --- | --- | --- |
| Docker Engine nebo root helper nedostupný | `docker_unavailable`, klíč se nepředá | dočasná |
| Image chybí | `image_missing` | trvalá do nového image daného režimu |
| Image má jinou obsahovou identitu | `image_identity_mismatch` | trvalá do opravy evidence nebo opětovného schválení |
| Schválený pin chybí | `image_identity_unapproved` v režimu `production` | trvalá do schválení po D5 |
| Kandidátní Image ID chybí | `candidate_identity_missing` v režimu `offline-validation` | trvalá do D2 |
| Kontejner má nepovolenou konfiguraci | `container_config_rejected`, JSONL se nepředá | trvalá do opravy launcheru |
| Socket není dostupný | klient: `launcher_unavailable` / produkční knihovna: `decoder_unverified` | dočasná |
| Klient není oprávněný | `client_unauthorized` | trvalá pro daného klienta |
| Požadavek na špatném socketu nebo v špatném režimu | `launcher_mode_rejected` | trvalá pro daný požadavek |
| Dekodér vrátí chybu | `decode_failed` nebo `decoder_failed` | podle příčiny; vadný telegram může být trvalý |
| Dekodér překročí timeout | `decoder_timeout`, kontejner se ukončí | dočasná, s limitem pokusů |
| Launcher spadne během dekódování | klient vidí `connection_lost`; start launcheru uklidí kontejner | dočasná |
| Hostitel se restartuje | socket a kontejnery se obnoví až po startu launcheru a úklidu | dočasná |
| Odpověď se ztratí | worker výsledek neuloží jako úspěch; D6 zopakuje dekódování bez duplicitního odečtu | dočasná |
| Požadavek se opakuje | nové jednorázové dekódování téhož raw telegramu; launcher stav nedrží; zápis musí být idempotentní | řízený retry workeru |
| Osiřelý kontejner | startovní a chybový úklid podle labelu | provozní, dočasná po úklidu |
| Výstup s `warning` | `complete=false`, `eligible_for_storage=false`; v D5 zamítnutí kandidáta | není úspěch |
| Neshoda driveru nebo `id` | `identity_mismatch` | trvalá pro daný výstup |
| Neplatný JSON dekodéru | `invalid_decoder_output` | podle opakování |
| D5 neúspěšné nebo neúplné | kandidát se zamítne, pin se nezapíše | trvalá do nového kandidáta |

Ztráta odpovědi po úspěšném dekódování nesmí vést k zápisu, který worker neviděl. Opakování je nové dekódování, ne převzetí starého stdout z disku. Launcher výsledky neukládá. Úspěch workeru platí až po bezpečném databázovém commitu. Opakované dekódování téhož `raw_telegram_id` nesmí vytvořit duplicitní odečet. Pokud commit už proběhl a odpověď nebo potvrzení se ztratily, další pokus musí existující výsledek rozpoznat a druhý odečet nezaložit.

Automatické označení telegramu jako úspěšně dekódovaného při neúplném výsledku je zakázané. Automatické schválení kandidáta po D5 je zakázané.

## 10. Monitoring

Metriky a alerty nesmějí obsahovat AES klíč, KEK, JSONL, hex telegram ani stdout dekodéru.

Navrhované metriky:

- počet čekajících řádků `decode_queue`;
- stáří nejstarší položky fronty;
- počet přijatých dekódovacích požadavků podle režimu;
- počet úspěšných dekódování s `complete=true`;
- počet neúplných výsledků;
- počet chyb podle stabilního kódu;
- počet timeoutů;
- počet odmítnutí launcheru před předáním klíče;
- počet aktivních dekódovacích kontejnerů;
- stav launcheru: běží / neběží / socket chybí, odděleně pro `production` a `offline-validation`;
- stav schválené identity: pin přítomen, image přítomno, inspect obsahové identity a `.Image` souhlasí;
- stav kandidátní identity: evidence D2 přítomna, image přítomno.

Navrhované alerty:

- produkční launcher neběží nebo produkční socket chybí;
- schválený pin chybí nebo obsahová identita image nesedí;
- aktivní dekódovací kontejner déle než timeout;
- osiřelý kontejner s decode labelem;
- růst fronty nebo stáří nejstarší položky nad později schválený práh;
- opakované `image_identity_mismatch` nebo `container_config_rejected`;
- opakované `client_unauthorized` nebo `launcher_mode_rejected`.

R41 už zná alert `kind` `decode_failed`. Prahy a napojení na `alert_instances` tento návrh nestanoví. Heartbeat workeru a launcheru patří do D6 a D8. Současný collector heartbeat soubor launcher nenahrazuje. D5 alert produkční fronty nespouští.

## 11. Etapy implementace

D1 nepředpokládá, že D2 až D8 jsou hotové. Každá další etapa začíná jen pokud jsou splněné její závislosti. D5 nezávisí na produkčním pinu. Produkční pin závisí na úspěšném D5 a na samostatném schválení.

### D1 – architektonický návrh

Závislosti: existující ingest, `sjv_decode`, `sjv_keys`, image wmbusmeters, zákaz `docker.sock` v aplikačním kontejneru.

Akceptace: tento dokument existuje, odděluje worker a launcher, rozlišuje kandidátní a schválené Image ID, odděluje režimy `offline-validation` a `production`, popisuje ověření image, izolaci, IPC, životní cyklus, napojení knihovny, offline D5, podmínku produkčního schválení, uzavřený přístup k Docker Engine, chyby, monitoring a etapy. Žádná služba se nevydává za implementovanou.

### D2 – kandidátní Image ID

Závislosti: D1; sestavený image, který má být ověřen; hostitelský Docker Engine.

Akceptace:

- zapsaná jedna kandidátní obsahová identita image, tedy image ID / config digest jako tentýž údaj;
- kandidátní evidence je oddělená od produkčního pinu;
- manifest digest a digesty vrstev kandidátní identitu nenahrazují;
- kandidát patří image s driverem, který má jít do ověření;
- runtime soubor kandidáta zapisuje jen root;
- testovací postup D5 a launcher v režimu `offline-validation` kandidáta čtou read-only;
- produkční worker kandidáta ke spuštění nepoužije;
- tag ani `--version` kandidátní Image ID nenahrazují;
- D2 produkční pin nezapisuje a image neschvaluje;
- kontroly sestavení z oddílu 3.6 jsou zapsané jako evidence kandidáta, ne jako produkční schválení.

### D3 – hostitelský launcher

Závislosti: D1, D2, samostatný OS účet launcheru, samostatný root účet helperu, produkční i testovací adresář socketu, uzavřený Docker helper podle oddílu 2.4. D3 nevyžaduje produkční pin.

Akceptace:

- launcher je provozovaný jako privilegovaná bezpečnostní hranice pod samostatným účtem;
- účet launcheru není ve skupině `docker` a nemá `docker.sock`;
- členství ve skupině `docker` samo o sobě není přijaté omezení oprávnění;
- Docker operace provádí jen root helper s uzavřeným seznamem; obecná Docker proxy nevznikne;
- existují dva režimy, `offline-validation` a `production`, a za běhu se nemění;
- každý režim poslouchá jen na svém Unix socketu;
- IPC nezpřístupňuje obecné Docker API;
- peer credentials odmítnou cizí UID; konkrétní UID/GID a případné mapování z kontejneru jsou ověřené;
- `offline-validation` spouští jen kandidátní Image ID z evidence D2;
- `production` spouští jen Image ID z produkčního pinu a bez pinu požadavky odmítá;
- create jde jen podle Image ID daného režimu, nikdy podle tagu;
- pořadí je create, inspect, attach, start, stdin, uzavření stdin, čtení výstupu;
- JSONL se neodešle před úspěšným inspectem včetně `.Image`;
- logy, tracebacky, crash dumpy, diagnostika Docker API ani systémové logy neobsahují klíč ani požadavek;
- JSONL se neukládá na disk, do argumentu ani do environmentu;
- launcher nemá PostgreSQL ani KEK;
- pád a restart uklidí označené kontejnery.

### D4 – klient v `sjv_decode`

Závislosti: D1, D3. D4 nevyžaduje úspěšné D5 ani existující produkční pin. Bez pinu zůstane produkční cesta `decoder_unverified`.

Akceptace:

- produkční cesta bez ověřeného launcheru a bez pinu dál vrací `decoder_unverified` před lookupem;
- knihovna si klienta vytváří sama a nevěří volajícímu objektu;
- klient otevírá jen produkční socket;
- ověří peer UID launcheru a shodu obsahové identity pinu;
- pin načte sama read-only právy workeru;
- kandidátní Image ID nenačítá a kandidátní image nespouští;
- izolované testy zůstávají oddělené od produkčních klíčů;
- `eligible_for_storage` zůstane false, dokud identita není knihovnou ověřená a výsledek úplný.

### D5 – offline ověření skutečných telegramů

Závislosti: D2, D3. D5 nevyžaduje D4, produkční worker ani produkční pin. Skutečné telegramy zůstanou mimo Git.

Akceptace:

- testují se telegramy 3082 a 7447 měřidla 21771942;
- dekódování jde přes launcher v režimu `offline-validation` a `stdin:jsonl`;
- Image ID je kandidátní Image ID z D2, pevně určené testovacím postupem;
- worker kandidátní image nespouští;
- ověří se HCA, historie, identita měřidla a úplnost dekódování;
- neúplný výsledek kandidáta zamítne;
- produkční záznamy i `decode_queue` zůstanou beze změny;
- výsledek se nezapíše do produkčních tabulek odečtů;
- bajty produkčních telegramů se do Gitu nedoplňují, pokud to samostatné rozhodnutí nepovolí;
- kandidátní image se automaticky nestane schváleným.

Hostitelský D5 runtime: **IMPLEMENTOVÁNO** ve zdrojovém kódu. Venv je `/opt/sjv-decode-d5/venv`, URL soubor `/var/lib/sjv-decode-d5/database.url`, přípravná jednotka `ops/systemd/sjv-decode-d5-url.service` a jednotka `ops/systemd/sjv-decode-d5.service`. Před každým spuštěním D5 root-only oneshot nejdřív ověří cílový adresář, odmítne symlink URL a odstraní předchozí regulérní URL. Potom kontroluje prostředí, mounty a Docker, zjistí aktuální IPv4 `sjv-postgresql` na `sjv-internal` a URL zapíše až po úspěšném ověření. D5 jednotka na přípravě závisí přes `Requires=` a `After=`. Obě jednotky mají `RemainAfterExit=no`. Neúspěšná příprava nenechá starý URL soubor použitelný a D5 nespustí. Docker socket patří jen přípravnému kroku. Přihlašovací údaje zůstávají `PG_DECODE_D5_USER`, `PG_DECODE_D5_PASSWORD` a `PG_DB`. Port je `5432`. Po rekonstrukci kontejneru se IP může změnit. **OVĚŘENO:** `app/backend/uv.lock` pomocí `uv` 0.14.0 a `uv lock --check`. **NAINSTALOVÁNO:** venv `/opt/sjv-decode-d5/venv` na VPS. URL přípravná jednotka a D5 systemd jednotka zatím nainstalované nejsou. **NEPROVEDENO:** skutečné dekódování telegramů `3082` a `7447`. Instalace a aktualizace obou jednotek ze zdrojů Git: `sudo ./scripts/install-decode-d5-systemd.sh`. Skript nainstaluje obě jednotky jako `root:root` s módem `0644` a provede jen `systemctl daemon-reload`. Jednotky nemají `[Install]`. `IPAMConfig` v `docker inspect` je struktura, ne seznam; chybějící konfigurace je u nepřišpendlené Compose IP přijatelná, přítomná IPv4 musí sedět s přidělenou adresou a chyba templatu skončí fail-closed. Helper nečte `NetworkSettings.SecondaryIPAddresses`, protože aktuální Docker toto pole neposkytuje. Selhání vnořeného inspect helperu se musí propsat až do writeru: writer zkontroluje návratový kód, nevypíše úspěch a nenechá starý ani nový URL soubor. Tento zápis je na hostiteli neinstaloval a nespouštěl. Runtime kopie `.env.example` se na VPS lišila od Git šablony a `update-env.sh` proto odmítl pokračovat. Šablonu srovná `init.sh`; samotný `update-env.sh` tento rozdíl nevyřeší. Skupina `d5` je v `app/backend/pyproject.toml`. Projekt vyžaduje `uv` 0.14.0 z `.uv-version`. Instalace závislostí používá `--frozen`. Hostitelské D5 `uv` z `.uv-version` je oddělené od `uv` při sestavení Docker image. Dockerfiles `app/backend/Dockerfile.test`, `app/backend/Dockerfile.import` a `app/collector/Dockerfile` při buildu berou `uv` z pinu v Dockerfile, dnes 0.9.7 s digestem. Runtime stage `uv` neobsahuje. Tento zápis Docker pin neměnil a netvrdí, že Docker buildy používají 0.14.0, dokud nebude ověřena konkrétní image a digest. Runtime D5 používá připravený venv a `uv` při běžném běhu nevyžaduje.

### Produkční schválení pinu

Závislosti: úspěšné D5; kandidátní Image ID z D2; root zápis pinu.

Akceptace:

- pin se zapíše až po úspěšném D5 a samostatném schválení;
- pin obsahuje totéž Image ID, které D5 ověřilo;
- neúspěšný nebo neúplný D5 pin nezapíše;
- runtime soubor pinu zapisuje jen root;
- launcher v režimu `production` i worker pin čtou read-only, například přes vyhrazenou skupinu a práva adresáře;
- pin neleží v adresáři, který neprivilegovaný čtenář nemůže projít;
- konkrétní skupina a mapování UID/GID jsou zohledněné;
- tag ani `--version` pin nenahrazují;
- launcher v režimu `production` bez pinu odmítá požadavky.

### D6 – produkční worker

Závislosti: D4, úspěšné D5, zapsaný produkční pin; worker image nebo schválený runtime; DB login `sjv_worker`; mount KEK; mount produkčního decode socketu; read-only mount pinu; ověřené mapování UID/GID worker kontejneru; chybějící granty pro zápis výsledků, pokud má worker ukládat.

Akceptace:

- worker běží pod `sjv_worker`;
- nemá Docker socket;
- bere `decode_queue` přes `SKIP LOCKED`;
- lookup a KEK jdou jen schválenou cestou;
- peer UID/GID workeru, jak je vidí launcher, jsou ověřené na běžícím systému;
- worker pin přečte a nemůže ho změnit;
- worker testovací socket neotevírá a kandidátní image nespouští;
- nevalidovaný a neúplný výsledek se neukládá jako úspěch;
- ztráta odpovědi launcheru vede k bezpečnému opakování;
- opakované dekódování téhož `raw_telegram_id` nevytvoří duplicitní odečet;
- úspěch je potvrzen až po bezpečném databázovém commitu;
- `deploy.sh` worker sám nespouští, dokud samostatný deploy postup nevznikne.

### D7 – postupné zpracování backlogu

Závislosti: D6; známý stav fronty na cílové databázi.

Akceptace:

- backlog se bere po dávkách s limitem souběhu launcheru;
- chyby se zapisují jen stabilním kódem;
- retence respektuje zbývající řádky `decode_queue`;
- neúplné výsledky zůstávají nezpůsobilé k automatickému uložení.

### D8 – dlouhodobý provoz

Závislosti: D6, D7, monitoring z oddílu 10.

Akceptace:

- metriky a alerty bez tajemství;
- postup opětovného schválení image: nový kandidát, D5, samostatný pin;
- restart hostitele a pád launcheru mají ověřený úklid;
- provozní evidence odděluje sestavení image, kandidáta, D5, pin, launcher, worker a zápis výsledků.

## 12. Rozpory s existující architekturou

Tyto body nejsou v repozitáři vyřešené. D1 je zapisuje, existující dokumenty kvůli nim nemění.

- [architecture.md](architecture.md) a [project-state.md](project-state.md) k 31. 12. 2026 uvádějí neúspěšný `test-wmbusmeters.sh` na `set_date`. [wmbusmeters-sontex.md](wmbusmeters-sontex.md) a [data-ingestion.md](data-ingestion.md) uvádějí pozdější PASS téhož dne. Ani jeden výsledek není obsahový pin image ani kandidátní Image ID.
- `sjv-worker` je v architektuře kontejner. Unix socket k hostitelskému launcheru vyžaduje nový bind mount, který Compose dnes nemá.
- Plánovaný worker má sítě `sjv-internal` a `sjv-egress`. Dekódování egress nepotřebuje.
- Plánovaný worker má stejný image jako collector. Collector image `sjv_decode` ani `sjv_keys` nekopíruje.
- `docker.sh` je dnes jediné místo Docker příkazů ve skriptech. Hostitelský launcher a jeho root helper jsou nová privilegovaná bezpečnostní hranice. Členství ve skupině `docker` by tuto hranici neomezilo.
- Současné migrace workerovi nedávají zápis `decode_status`, `meter_readings` ani HCA. D6 ukládání bez doplnění grantů udělat nemůže.
- Layout `init.sh` adresáře `decode/`, `decode-offline/`, `decode-helper/`, `decode-lock/`, `decode-candidate/` a `decode-pin/` ani soubory kandidáta, schváleného image pinu a společného zámku nezakládá. Ty připraví samostatný `scripts/install-decode-host.sh`.
- `/docker-data/infrastructure-sjv/state` má dnes mód `700`. Pin ani kandidátní evidence v tomto adresáři by neprivilegovaný čtenář nepřečetl.
- `load_kek()` umí číst cestu; produkční decode volá `load_kek()` bez cesty od volajícího. Worker kontejner bude potřebovat schválený mount `app-kek`. Ten dnes má jen popis cesty, ne běžící worker.
- `docs/architecture.md` v tabulce prostředí stále nese starší větu o neúspěšném samostatném testu. D1 z toho provozní pin neodvozuje.
- D5 potřebuje AES klíč telegramů 3082 a 7447. Ve zdrojovém kódu je oddělená offline cesta: D5 bere obálku jen z `sjv_decode_d5_aes_key_for_raw_telegram` a obecný worker lookup `sjv_meter_aes_key_for_raw_telegram` volat nesmí. Runtime D5 na kandidátním image zůstává **NEOVĚŘENO**. D5 nesmí klíč vložit do Gitu, argumentu, environmentu ani souboru.

## 13. Otevřené otázky

Z repozitáře nelze rozhodnout:

- přesná obsahová identita image, který má být kandidátem a později případně schválen;
- zda pozdější provozní image bude sestavení z 31. 12. 2026, nebo až image s mapováním 23 bajtů z 1. 1. 2027;
- UID a GID budoucího workeru, testovacího účtu D5, mapování těchto hodnot z kontejneru na hostitele a OS účty launcheru a root helperu; ověří je D3, D5 a D6;
- konkrétní skupiny a GID pro read-only čtení kandidáta a pinu, včetně mapování identity worker kontejneru; ověří je D2, D3 a D6;
- D5 ve zdrojovém kódu načte KEK jen ze systemd credential `${CREDENTIALS_DIRECTORY}/app-kek`; původní `app-kek` zůstává root-only. **IMPLEMENTOVÁNO:** hostitelská jednotka, přípravná jednotka, venv a URL soubor ve zdrojovém kódu. **OVĚŘENO:** `uv.lock` pomocí `uv` 0.14.0 a `uv lock --check`. **NAINSTALOVÁNO:** venv `/opt/sjv-decode-d5/venv` na VPS. Jednotky zatím nainstalované nejsou. **NEPROVEDENO:** skutečné dekódování telegramů `3082` a `7447`. Compose IP PostgreSQL není pevná; aktuální IPv4 zjišťuje root-only přípravný krok. Klient sám KEK práva, skupiny, ACL ani publikaci PostgreSQL portu nemění;
- zda root helper interně volá nové funkce v `docker.sh`, nebo má vlastní Engine klienta se stejným allowlistem;
- zda produkční databáze už má head potřebný pro `sjv_worker` a AES lookup; head produkční DB je **NEOVĚŘENO**;
- číselné prahy alertů fronty a stáří;
- zda D6 ukládá odečty hned, nebo nejdřív jen dekóduje a zapisuje stav fronty;
- skutečné produkční hodnoty `meters.driver`; importní fixture 97 měřidel sloupec `driver` nemá;
- zda jeden worker proces stačí, nebo bude později víc klientů téhož produkčního socketu.

Dokud tyto body nerozhodnou D2 až D6, produkční dekódování zůstává **NEIMPLEMENTOVÁNO** a fail-closed. Offline ověření kandidáta zůstává **NEPROVEDENO**.
