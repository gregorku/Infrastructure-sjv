# Architektura bezpečného decode launcheru

Stav: **D1 · ARCHITEKTONICKÝ NÁVRH**. Tento dokument navrhuje cílovou architekturu produkčního dekódování Wireless M-Bus telegramů. Návrh není implementace, není ověření a není nasazení. Žádná služba launcheru, žádný produkční worker a žádné schválené spuštění připnutého image se `stdin:jsonl` v repozitáři nejsou.

Tento zápis testy, Docker, PostgreSQL, VPS ani produkční databázi nespouštěl. Existující dokumenty, Python, SQL, shell ani Compose se tímto návrhem nemění.

Související evidence: [architecture.md](architecture.md) · [decisions.md](decisions.md) · [project-state.md](project-state.md) · [wmbusmeters-sontex.md](wmbusmeters-sontex.md) · [data-ingestion.md](data-ingestion.md) · [security.md](security.md) · [database-design.md](database-design.md)

## 1. Účel a současný stav

Cesta příjmu dnes končí `raw_telegrams` → `decode_queue`. `raw_telegram_daily` není zdroj dekódovací fronty. Runtime decode worker je **NEIMPLEMENTOVÁNO**. Dekódovací provoz je **NENASAZENO**. Produkční `decode_raw_telegram()` před lookupem AES obálky a před dešifrováním skončí `decoder_unverified`, dokud knihovna nespustí a neověří připnutý image.

Knihovna `app/backend/sjv_decode` umí připravit JSONL požadavek, zkontrolovat roli `sjv_worker`, načíst KEK jen přes `load_kek()`, rozbalit obálku a validovat výstup dekodéru. `SubprocessDecoder` identitu image neověřuje. `docker_wmbusmeters_run()` spouští image podle tagu jen pro smoke test a veřejný `NOKEY` telegram. Stdin ani šifrovaný telegram tento helper nepřijímá.

Vlastní image `infrastructure-sjv/wmbusmeters:3.1.1-sontex868` byl sestaven 31. 12. 2026 na aktuálním produkčním VPS. Přesná obsahová identita tohoto image ve schválené evidenci zapsaná není. `wmbusmeters/pins` drží piny zdrojů a digest základního Debian image. Tag ani `WMBUSMETERS_VERSION=3.1.1` obsahovou identitu výsledného image neurčují. Sestavení z 31. 12. 2026 ještě neobsahuje mapování zbývajících 23 obsahových bajtů z 1. 1. 2027. Úplné dekódování 101 obsahových bajtů na sestaveném image zůstává **NEOVĚŘENO**.

Plánovaný `sjv-worker` v [architecture.md](architecture.md) má běžet jako kontejner bez Docker socketu. `docker.sock` se v Compose nikam nemountuje. Knihovna uvnitř aplikačního kontejneru proto sama nemůže Docker Engine inspectovat. Pouhé spuštění příkazu s názvem připnutého image identitu běžícího dekodéru neověří.

Tento návrh proto odděluje dvě služby:

- decode worker v aplikačním kontejneru, s databází, KEK a AES lookupem, bez Docker socketu;
- hostitelský decode launcher jako privilegovaná bezpečnostní hranice s omezeným přístupem k Docker Engine, bez PostgreSQL a bez KEK.

## 2. Cílová architektura

```text
decode_queue
    │  FOR UPDATE SKIP LOCKED, role sjv_worker
    ▼
sjv-worker  (aplikační kontejner, bez docker.sock)
    │  sjv_meter_aes_key_for_raw_telegram
    │  load_kek() + decrypt_meter_key()
    │  JSONL jen v paměti procesu
    │  Unix socket, protokol sjv-decode/1
    ▼
hostitelský decode launcher  (privilegovaná hranice Docker Engine)
    │  peer credentials, pevný protokol sjv-decode/1
    │  inspect schválené obsahové identity image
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

### 2.1 Decode worker

Navrhovaná služba `sjv-worker`:

- běží pod databázovou rolí `sjv_worker`;
- nemá Docker socket a nespouští Docker CLI;
- bere úlohy z `decode_queue` přes `FOR UPDATE SKIP LOCKED`;
- řádek fronty nevkládá;
- obálku AES klíče získá jen přes `EXECUTE` na `sjv_meter_aes_key_for_raw_telegram(bigint, date)`;
- tabulku `meter_aes_keys` přímo nečte a `sjv_meter_aes_key_for_time` nevolá;
- KEK načte jen schválenou cestou `load_kek()` z `/docker-data/infrastructure-sjv/secrets/app-kek`;
- cestu ke KEK od volajícího nepřijímá;
- dekódovací požadavek předá launcheru jen přes vyhrazený Unix socket;
- výsledek validuje knihovnou `sjv_decode`;
- nevalidované hodnoty, výsledek s `warning` a neúplný výsledek neukládá jako úspěšné dekódování.

Současný plán v [architecture.md](architecture.md) uvádí `sjv-worker` jako kontejner se stejným image jako collector a jiným entrypointem, na sítích `sjv-internal` a `sjv-egress`. Collector image dnes kopíruje jen `sjv_ingest` a `sjv_collector`. Produkční backendový image v repozitáři není. Worker image, Compose fragment workeru, UID procesu workeru a mount KEK zatím neexistují. D1 tyto chybějící části popisuje jako závislosti D6, ne jako existující schopnosti.

Worker potřebuje `sjv-internal` kvůli PostgreSQL. Dekódovací kontejner síť nepotřebuje. `sjv-egress` pro samotné dekódování není nutný.

Existující kontrakt fronty zůstává: worker má `SELECT` a sloupcový `UPDATE` u `attempts`, `next_attempt_at`, `locked_by`, `locked_at` a `last_error` a `DELETE` po vyčerpání pokusů. Zápis `decode_status` a vznik odečtu současné migrace workerovi nedávají. Runtime writer `meter_readings` a Sontex HCA dnes chybí. Aplikační role včetně `sjv_worker` na HCA tabulkách `INSERT` nemají; zápis má jít přes schválenou DEFINER cestu, až vznikne.

### 2.2 Hostitelský decode launcher

Navrhovaná služba běží na hostiteli Docker Engine, tedy v Incus kontejneru SJV, ne uvnitř aplikačního kontejneru.

Launcher je **privilegovaná bezpečnostní hranice**. Přístup k Docker Engine dovoluje vytvářet kontejnery, číst jejich konfiguraci a ovládat jejich životní cyklus. Kompromitace launcheru proto není jen chyba dekódování; je to kompromitace hostitelského Engine v rozsahu oprávnění, která launcher skutečně dostane.

Launcher:

- je samostatný hostitelský proces pod samostatným OS účtem, odděleným od workeru, collectoru i běžných správcovských účtů;
- má jen uzavřenou sadu Docker operací potřebných k inspecti schváleného image a k životnímu cyklu jednorázového dekódovacího kontejneru;
- komunikuje s workerem jen přes jeden vyhrazený Unix socket a jen protokolem `sjv-decode/1`;
- obecné Docker API přes IPC nezpřístupňuje: socket nepřijímá Docker příkazy, image, tag, síť, mount, user, entrypoint, command, environment ani jiné Engine volby;
- k PostgreSQL se nepřipojuje;
- KEK, `app-kek` ani `secrets/` nečte;
- každý požadavek mimo `sjv-decode/1` odmítne;
- není obecný Docker proxy.

Členství ve skupině `docker` je na tomto hostiteli fakticky široké oprávnění Engine. Účet ve skupině `docker` může typicky vytvořit privilegovaný kontejner, namountovat hostitelský filesystem a obejít izolaci ostatních služeb. Samotné zařazení launcheru do skupiny `docker` proto omezením oprávnění není. D1 samostatný účet a omezení oprávnění vyžaduje. Konkrétní mechanismus — například úzký helper, socket activation s allowlistem, rootless Engine, nebo jiná později schválená cesta — rozhodne D3. Do té doby platí zákaz obecného Docker API na IPC a zákaz vydávat členství ve skupině `docker` za dostatečné omezení.

Současné pravidlo repozitáře dovoluje Docker příkazy jen v `scripts/lib/deploy/docker.sh`. Launcher je nová hostitelská služba. Její Docker volání musí zůstat stejně uzavřená: inspect schválené obsahové identity, create/inspect/attach/start/kill/rm jen kontejnerů s vlastním decode labelem. Compose, pull, tag, build, exec do cizích kontejnerů, sítě a volume launcher volat nesmí. Zda tato volání půjdou novými helpery v `docker.sh`, nebo samostatným allowlistem launcheru, rozhodne D3.

`compose/70-wmbusmeters.yml` zůstává volitelná definice pod profilem `wmbusmeters`. Include službu nespouští a není decode worker. Dlouho běžící `sjv-wmbusmeters` tento návrh nepoužívá. Každý požadavek má jednorázový kontejner.

### 2.3 Hranice tajemství

| Údaj | Worker | Launcher | Dekódovací kontejner |
| --- | --- | --- | --- |
| PostgreSQL | ano, role `sjv_worker` | ne | ne |
| KEK | ano, jen `load_kek()` | ne | ne |
| AES klíč měřidla | ano, jen v paměti a v JSONL | ano, jen po dobu předání na stdin | ano, jen ze stdin |
| Docker Engine | ne | ano, jen jako privilegovaná hranice s omezeným oprávněním | ne |
| Image pin | čte schválenou evidenci jen pro čtení | čte schválenou evidenci jen pro čtení a inspectuje Engine | je tím image |

AES klíč nesmí být v argumentech, environment variables, logách, metrikách, `.env`, Compose, tmpfs ani na disku. JSONL s klíčem jde jen na stdin dekodéru. Obsah požadavku se nesmí zachytit do tracebacků, crash dumpů, diagnostiky Docker API ani systémových logů. JSONL se na disk neukládá. Immutable kopie v `bytes` a `str` nelze spolehlivě vynulovat; vrstva netvrdí vymazání všech kopií. Přepisuje se `bytearray` klíče ve workeru.

## 3. Obsahové ověření image

### 3.1 Co je důkaz identity

Deklarovaný cíl knihovny je image `infrastructure-sjv/wmbusmeters:3.1.1-sontex868` a verze `3.1.1`. Deklarace není ověření.

Důkazem identity je jedna schválená obsahová identita image, se kterou Docker Engine skutečně vytvořil kontejner.

U image používaného tímto projektem je **image ID** z `docker image inspect --format '{{.Id}}'` digest konfigurace image. **Config digest** je tentýž údaj: SHA-256 konfiguračního blobu, který váže user, entrypoint, environment a řetěz vrstev. Image ID a config digest proto nejsou dva nezávislé důkazy. Schválená evidence zapíše tuto jednu obsahovou identitu tak, jak ji Engine po schváleném sestavení vrátí, ve tvaru `sha256:` a 64 hex znaků. Launcher ji ověří jednou proti pinu. Dvojí zápis téže hodnoty se za druhé ověření nepovažuje.

Od této obsahové identity se odlišují jiné digesty:

- **Manifest digest** (`RepoDigest`) identifikuje manifest v registry. Lokální vlastní image bez push žádný schválený RepoDigest v evidenci nemá. Manifest digest, pokud později vznikne, obsahovou identitu konfigurace nenahrazuje.
- **Obsahová identita vrstev** (`RootFS.Layers`, DiffID) popisuje filesystem vrstev. Sama o sobě neváže user, entrypoint ani příkaz image, proto pin ani kontrolu `.Image` nenahrazuje.

Po `create` a před attach, startem i předáním JSONL musí `docker inspect` skutečně vytvořeného kontejneru vrátit `.Image` rovné schválené obsahové identitě. Tag, `pull_policy: never` ani úspěšný inspect podle tagu tento krok nenahrazují.

Nedostatečné kontroly, které launcher ani knihovna nesmějí považovat za ověření:

- shoda tagu `infrastructure-sjv/wmbusmeters:3.1.1-sontex868`;
- úspěšný `docker image inspect` podle tagu bez porovnání se schválenou obsahovou identitou;
- výstup `wmbusmeters --version` nebo `--help`;
- návrat JSON z libovolného procesu;
- tvrzení volajícího nebo launcheru, že dekodér je ověřený.

`--version` smí zůstat laboratorní smoke kontrolou `test-wmbusmeters.sh`. Produkční předání klíče na něm nestojí.

### 3.2 Současná evidence identity

Přesná obsahová identita současného image ve schválené evidenci zapsaná není. D1 žádné image ID nevymýšlí a z VPS ho nečte. Dokud D2 pin nezapíše, launcher produkční požadavek odmítne kódem `image_identity_unapproved` ještě před vytvořením kontejneru a worker ponechá `decoder_unverified`.

Sestavení 31. 12. 2026 navíc není image s úpravami driveru z 1. 1. 2027. Pin musí patřit image, který má pozdější worker skutečně používat.

### 3.3 Ochrana proti změně tagu

Launcher image podle tagu nespouští. Postup:

1. Načte schválenou obsahovou identitu z evidence D2.
2. Inspectuje image přímo podle této identity. Chybějící image nebo jiná identita požadavek odmítne.
3. Kontejner vytvoří z téže obsahové identity, ne z tagu.
4. Po vytvoření, před attach, startem i stdin, znovu inspectuje kontejner a porovná `.Image` se schválenou identitou.
5. Tag může mezitím ukazovat na jiný image. Protože create jde podle obsahové identity, změna tagu vytvořený kontejner nezmění. Neshoda `.Image` požadavek odmítne a kontejner odstraní. JSONL se nepředá.

Kontrola tagu před startem a start podle tagu by nechaly okno mezi ověřením a spuštěním. Create podle schválené obsahové identity toto okno zavírá.

### 3.4 Uložení schválené identity

Navrhovaná evidence, dnes v layoutu neexistuje:

- vyhrazený adresář pinu, oddělený od `/docker-data/infrastructure-sjv/state`
- soubor pinu v tomto adresáři, například `/docker-data/infrastructure-sjv/decode-pin/wmbusmeters-approved-image`
- obyčejný soubor, ne symlink
- obsah jen necitlivé údaje: jedna obsahová identita image, tedy image ID / config digest, tag jen pro evidenci, datum schválení, identifikátor build contextu nebo commitu, výsledek povinných kontrol D2. Manifest digest a digesty vrstev smí evidence zapsat jen jako doplněk, ne jako náhradu obsahové identity
- zápis jen při schválení D2 nebo při pozdějším opětovném schválení, a jen rootem
- launcher i knihovna workeru soubor jen čtou
- Git tento runtime pin nenahrazuje; zdrojový zápis pinu patří do D2 jako samostatná evidence v repozitáři, runtime kopie patří na hostitele

Vlastník souboru zůstává root. Mód `600` u souboru `root:root` by neprivilegovanému launcheru ani workeru čtení nedovolil. Oddíl 7 přitom vyžaduje, aby pin četla i knihovna ve workeru. Zápis proto zůstane jen rootovi a čtení dostanou launcher i worker samostatnými read-only právy.

Navrhovaný model oprávnění:

- zápis souboru i adresáře: jen root;
- čtení: vyhrazená skupina pinu, jejímž členem je účet launcheru i účet workeru;
- soubor: vlastník root, skupina pinu, mód `640`;
- adresář pinu: vlastník root, skupina pinu, mód `750`, aby skupina mohla adresář projít a soubor přečíst, ale nemohla v něm soubor založit, smazat ani přejmenovat;
- worker kontejner dostane read-only bind mount souboru nebo adresáře pinu;
- launcher ani worker pin nemění.

Existující `/docker-data/infrastructure-sjv/state` má mód `700`. Pin v tomto adresáři by neprivilegovaný účet nepřečetl ani při skupinovém čtení souboru, protože by adresář neprošel. Proto pin nepatří do současného `state/`.

Konkrétní jméno skupiny, GID a mapování UID/GID musí D2, D3 a D6 ověřit. Worker běží v kontejneru, takže čtenář pinu je proces po mapování identity. Členství ve skupině a práva musí platit pro identitu, kterou souborový systém skutečně vidí.

### 3.5 Aktualizace a opětovné schválení

Nový image vzniká jen z runtime contextu `/docker-data/stacks/infrastructure-sjv/wmbusmeters` postupem `init.sh` a `build-wmbusmeters.sh`. `deploy.sh` image nestaví.

Opětovné schválení:

1. Sestavit image z ověřeného contextu.
2. Zapsat novou obsahovou identitu image jako kandidáta, odděleně od schváleného pinu.
3. Provést povinné kontroly image: user `10003` / `wmbusmeters`, entrypoint `/usr/bin/wmbusmeters`, smoke `--help` / `--version` jen jako doplněk, dostupnost driveru `sontex868`, veřejný `NOKEY` telegram.
4. Až D5: offline ověření skutečných SJV telegramů bez produkčního zápisu.
5. Teprve potom nahradit schválený pin. Starý pin přestane platit. Launcher i worker nový pin načtou. Rozpracovaný kontejner starého pinu se dokončí, nebo se při neshodě odmítne.
6. Rollback je návrat na dříve schválenou obsahovou identitu, pokud ten image na hostiteli ještě je. Návrat na samotný tag rollback není.

Automatické přijetí nového image jen proto, že tag zůstal stejný, je zakázané.

## 4. Bezpečnost jednorázového kontejneru

Každý požadavek vytvoří nový kontejner. Dlouho běžící dekodér a opakované použití cache wmbusmeters jsou zakázané.

Před předáním JSONL musí inspect kontejneru potvrdit všechny body:

| Kontrola | Požadovaná hodnota |
| --- | --- |
| Image | `.Image` rovno schválené obsahové identitě image |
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

Aktuální `docker_wmbusmeters_run()` už používá `--network none`, `--read-only`, `--cap-drop ALL` a `no-new-privileges:true`. User v helperu explicitně nenastavuje; image má `USER wmbusmeters` a UID `10003`. Compose fragment `70-wmbusmeters.yml` má `user: "10003:10003"`, `network_mode: none` a `read_only: true`. Produkční launcher musí user nastavit a inspectem ověřit. Helper smoke cesty se kvůli šifrovaným telegramům nerozšiřuje.

Dekódovací kontejner nesmí zapisovat AES klíč na disk. Image má read-only kořen. Launcher klíč do souboru, argumentu ani environmentu nedává. JSONL se na disk neukládá. Stdout dekodéru smí obsahovat dekódovaná pole měřidla. Stdout ani stderr se nesmí zapisovat do trvalého souboru s JSONL požadavkem. Log launcheru nese jen kód, `run-id` a velikosti, ne telegram, klíč ani JSONL. Diagnostika Docker API, `docker` CLI debug, engine log a core dump nesmějí zachytit stdin ani tělo požadavku.

Při jakékoli nejistotě inspectu, timeoutu Docker API nebo neúplné odpovědi Engine launcher požadavek odmítne ještě před předáním JSONL.

## 5. IPC protokol

### 5.1 Socket a oprávnění

Navrhované cesty, dnes v layoutu `init.sh` nejsou:

- adresář `/docker-data/infrastructure-sjv/decode`
- socket `/docker-data/infrastructure-sjv/decode/launcher.sock`

Práva:

- adresář: mód `750`, vlastník účet launcheru, skupina společná s workerem;
- socket: mód `660`, stejný vlastník a skupina;
- žádný world přístup;
- socket ani adresář nesmí být symlink;
- worker kontejner dostane bind mount jen tohoto adresáře, read-write kvůli socketu, bez `docker.sock`.

Přesné UID a GID workeru, mapování těchto hodnot z kontejneru na hostitele a název OS účtu launcheru D1 neurčuje, protože worker image ani účet launcheru v repozitáři nejsou. Konkrétní hodnoty a mapování musí ověřit D3 a D6 připojením z běžícího workeru a čtením `SO_PEERCRED`. Do té doby platí jen pravidlo: peer UID musí být právě schválené UID workeru, jak ho vidí hostitel launcheru.

### 5.2 Autentizace klienta

`SO_PEERCRED` vrací `uid`, `gid` a `pid` protistrany. `gid` je **primární GID** procesu. Doplňkové skupiny v `SO_PEERCRED` nejsou. Oprávnění socketu s módem `660` jádro při `connect` vyhodnocuje podle credentials klienta včetně doplňkových skupin. Primární GID a členství v doplňkové skupině proto nejsou totéž:

- přístup k socketu může vzniknout doplňkovou skupinou, i když primární GID soketové skupině neodpovídá;
- kontrola `SO_PEERCRED.gid` vidí jen primární GID;
- D3 proto nesmí zaměnit kontrolu primárního GID za důkaz doplňkového členství, ani naopak.

Worker má podle plánu běžet v kontejneru. Launcher na hostiteli uvidí UID a GID po mapování z kontejneru. Bez user namespace bývá UID v kontejneru stejné jako na hostiteli Engine. Při `userns-remap` nebo jiném mapování se hodnoty liší. D1 konkrétní mapování nepředjímá. D3 a D6 musí ověřit skutečné peer UID a primární GID workeru i launcheru na běžícím systému.

Po `accept` launcher čte `SO_PEERCRED`. Požadavek přijme jen když:

- `uid` je schválené hostitelské UID workeru po ověřeném mapování;
- případná kontrola `gid` používá jen schválené primární GID a D3 ji výslovně zapne až po ověření;
- socket má očekávaná práva a není symlink.

Jiný klient dostane `client_unauthorized` a spojení se zavře. Obsah požadavku se v tom případě nečte, nebo se zahodí bez logování obsahu.

Worker na klientské straně po `connect` čte `SO_PEERCRED` serveru. UID serveru musí být schválené hostitelské UID launcheru. Jiný proces na stejné cestě knihovna za launcher nepovažuje.

Samotná možnost zápisu do socketu bez peer credentials nestačí. Samotné tvrzení procesu, že je launcher, nestačí.

### 5.3 Verze, framing a limity

- Protokol: `sjv-decode/1`. Jiná verze je `protocol_unsupported`.
- Transport: `AF_UNIX` `SOCK_STREAM`.
- Framing: 4 bajty délky big-endian, potom právě tolik bajtů UTF-8 JSON objektu. Za rámečkem nesmí následovat další bajty téhož požadavku.
- Jeden požadavek, jedna odpověď, jedno spojení.
- Maximální požadavek: 4096 bajtů JSON těla.
- Maximální odpověď: 65536 bajtů JSON těla.
- Maximální stdout dekodéru: 65536 bajtů. Překročení je `decoder_output_too_large`.
- Maximální stderr dekodéru: 8192 bajtů. Stderr se do odpovědi workeru nevrací; slouží jen k rozhodnutí o chybě a do logu nejde s obsahem telegramu.

Požadavek obsahuje jen:

- `protocol`: `sjv-decode/1`
- `request_id`: neprůhledný identifikátor bez tajemství
- `jsonl`: jeden řádek dekódovacího požadavku

`jsonl` musí být jeden JSON objekt s právě poli `_`, `telegram`, `key`, `driver`, `format`. `_` je `decode`. `format` je `wmbus`. `driver` je `sontex868` nebo allowlist `apator08`, `apator162`, `apator172`, `apatorna1`. `telegram` a `key` jsou hex. Jiná pole, druhý řádek nebo neplatný JSON jsou `protocol_invalid`.

Odpověď obsahuje jen:

- `protocol`
- `request_id`
- `status`: `ok` nebo `error`
- `code`: stabilní kód bez klíče
- `verified_image_identity` jen při úspěšném ověření, tedy jedna obsahová identita image
- `decoder_stdout` jen při `status=ok`, bez stderr
- `decoder_returncode`

Launcher JSON dekodéru jako úspěšné měření neinterpretuje. Validaci driveru, `id`, `warning` a úplnosti dělá až knihovna workeru.

### 5.4 Timeout, souběh a přerušení

Navrhované limity D1, k potvrzení v D3:

- přijetí a přečtení požadavku: 5 s
- inspect image a kontejneru: 5 s
- běh dekodéru: 30 s, shodně s dnešním výchozím timeoutem `SubprocessDecoder`
- zápis odpovědi: 5 s
- souběh: nejvýše 1 aktivní dekódovací kontejner; další spojení dostane `concurrency_limited`

Launcher požadavky neřadí do fronty na disk ani do trvalé paměťové fronty s JSONL. Worker má vlastní `decode_queue` v PostgreSQL.

Při přerušení spojení launcher:

- přestane čekat na výsledek;
- pošle kontejneru kill, pokud ještě běží;
- kontejner odstraní;
- JSONL z paměti zahodí;
- úspěšnou odpověď už neposílá.

Worker po ztrátě spojení výsledek za úspěch nepovažuje. Frontový řádek zůstane k dalšímu pokusu podle pravidel D6. AES klíč se znovu načte až v novém pokusu po novém ověření.

### 5.5 Zákaz logování a ukládání požadavků

Launcher ani worker nelogují `jsonl`, `telegram`, `key`, KEK ani hex klíče. Request se neukládá do souboru, fronty launcheru, journald payloadu ani metriky. JSONL se na disk neukládá. Obsah požadavku se nesmí objevit v tracebacku, crash dumpu, core dumpu, diagnostice Docker API, debug výstupu Docker CLI, engine logu ani v systémových lozích. `last_error` ve `decode_queue` smí nést jen stabilní kód. Výjimka a chybová hláška smí nést jen stabilní kód, ne tělo požadavku.

### 5.6 Chybové kódy

Chyby před předáním klíče:

| Kód | Význam |
| --- | --- |
| `client_unauthorized` | peer credentials nebo práva socketu nesedí |
| `protocol_invalid` | framing, JSON nebo schéma požadavku |
| `protocol_unsupported` | jiná verze protokolu |
| `request_too_large` | překročený limit požadavku |
| `launcher_unavailable` | socket chybí nebo launcher neběží |
| `docker_unavailable` | Docker Engine neodpovídá |
| `image_identity_unapproved` | schválený pin chybí |
| `image_missing` | schválená obsahová identita image na hostiteli není |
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

Knihovní kódy po odpovědi launcheru zůstávají: `identity_mismatch`, `unknown_driver`, `invalid_decoder_output`, `decode_failed`. `warning` není chyba launcheru; knihovna nastaví `complete=false` a `eligible_for_storage=false`.

## 6. Životní cyklus kontejneru

1. **Přijetí požadavku.** Launcher přijme spojení na `launcher.sock`. Při plném souběhu spojení odmítne.
2. **Ověření klienta.** `SO_PEERCRED` a práva socketu. Selhání končí před čtením JSONL, nebo po zahození bajtů bez jejich logování.
3. **Validace protokolu.** Framing, velikost, verze, schéma, allowlist driveru. Neplatný požadavek kontejner nevytvoří.
4. **Ověření schváleného image.** Načtení pinu a inspect image podle schválené obsahové identity. Tag se k create nepoužije.
5. **Create.** Launcher vytvoří jednorázový kontejner z obsahové identity, s pevnou izolací, otevřeným stdin a bez startovacích tajemství. Label a `run-id` vzniknou při create. Kontejner v tomto kroku ještě neběží.
6. **Inspect.** Launcher inspectuje skutečně vytvořený kontejner podle oddílu 4, včetně `.Image`. Teprve úplná shoda dovolí pokračovat. JSONL se před úspěšným inspectem neodesílá.
7. **Attach.** Launcher se připojí ke stdin, stdout a stderr vytvořeného kontejneru. Attach před startem zabrání ztrátě výstupu a závodu se stdin.
8. **Start.** Launcher kontejner nastartuje. Start před inspectem je zakázaný.
9. **Stdin.** Launcher zapíše právě jeden JSONL řádek. Argumenty kontejneru klíč neobsahují.
10. **Uzavření stdin.** Launcher stdin zavře, aby dekodér dostal EOF a mohl skončit.
11. **Čtení výstupu.** Stdout a stderr se čtou s limitem a timeoutem 30 s. Překročení limitu nebo času kontejner ukončí.
12. **Vrácení výsledku.** Worker dostane kód, ověřenou obsahovou identitu image a při úspěchu stdout. Klíč se v odpovědi nevrací.
13. **Odstranění kontejneru.** Launcher kontejner zastaví, pokud běží, a odstraní ho. Selhání odstranění se zapíše jako provozní chyba bez payloadu a další požadavek se nepustí, dokud osiřelý kontejner téhož launcheru nezmizí.
14. **Úklid po pádu.** Při startu launcheru a po návratu Docker Engine launcher najde kontejnery s labelem `sjv.decode-launcher=1` a odstraní je. Cizí kontejnery bez tohoto labelu nemění.

Souběh: jeden aktivní dekódovací kontejner, jeden zámek launcheru. Worker souběh fronty řeší `FOR UPDATE SKIP LOCKED` a zámkem řádku. Dva workery by vyžadovaly stejný socketový allowlist; D1 počítá s jedním worker procesem, dokud D6 nerozhodne jinak.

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
- Klient ověří pevnou cestu socketu, práva, že cesta není symlink, a `SO_PEERCRED` UID launcheru.
- Knihovna sama načte schválený pin D2 read-only právy workeru. Pin nemění.
- Úspěch launcheru knihovna přijme jen když odpověď nese stejnou obsahovou identitu image jako pin, který knihovna načetla.
- `decoder_identity_verified=true` nastaví jen tato knihovní cesta po úspěšném IPC a shodě pinu.
- `SubprocessDecoder`, izolovaný testovací dekodér a objekt s vlastní metodou `identity()` zůstanou na produkční cestě `decoder_unverified`.
- Izolované testy dál nesmí dostat produkční AES klíč ani produkční DB spojení.

Launcher sám o sobě knihovně nestačí. Knihovna ověřuje protistranu socketu a pin. Launcher ověřuje Docker image a konfiguraci kontejneru. Obě strany musí uspět, jinak klíč na stdin dekodéru nejde.

Dokud D3 a D4 nejsou hotové, produkční cesta zůstává fail-closed.

## 8. Chybové a provozní scénáře

Dočasné chyby nechají telegram ve frontě k dalšímu pokusu. Trvalé chyby po vyčerpání pokusů vedou k `decode_status = failed` a smazání řádku fronty, až na to bude mít worker grant a runtime. Neúplný výsledek se jako úspěšné dekódování neoznačí.

| Scénář | Chování | Druh |
| --- | --- | --- |
| Docker Engine nedostupný | `docker_unavailable`, klíč se nepředá | dočasná |
| Image chybí | `image_missing` | trvalá do nového schváleného image |
| Image má jinou obsahovou identitu | `image_identity_mismatch` | trvalá do opětovného schválení |
| Schválený pin chybí | `image_identity_unapproved` | trvalá do D2 |
| Kontejner má nepovolenou konfiguraci | `container_config_rejected`, JSONL se nepředá | trvalá do opravy launcheru |
| Socket není dostupný | worker: `launcher_unavailable` / `decoder_unverified` | dočasná |
| Klient není oprávněný | `client_unauthorized` | trvalá pro daného klienta |
| Dekodér vrátí chybu | `decode_failed` nebo `decoder_failed` | podle příčiny; vadný telegram může být trvalý |
| Dekodér překročí timeout | `decoder_timeout`, kontejner se ukončí | dočasná, s limitem pokusů |
| Launcher spadne během dekódování | worker vidí `connection_lost`; start launcheru uklidí kontejner | dočasná |
| Hostitel se restartuje | socket a kontejnery se obnoví až po startu launcheru a úklidu | dočasná |
| Odpověď se ztratí | worker výsledek neuloží jako úspěch; D6 zopakuje dekódování bez duplicitního odečtu | dočasná |
| Požadavek se opakuje | nové jednorázové dekódování téhož raw telegramu; launcher stav nedrží; zápis musí být idempotentní | řízený retry workeru |
| Osiřelý kontejner | startovní a chybový úklid podle labelu | provozní, dočasná po úklidu |
| Výstup s `warning` | `complete=false`, `eligible_for_storage=false` | není úspěch |
| Neshoda driveru nebo `id` | `identity_mismatch` | trvalá pro daný výstup |
| Neplatný JSON dekodéru | `invalid_decoder_output` | podle opakování |

Ztráta odpovědi po úspěšném dekódování nesmí vést k zápisu, který worker neviděl. Opakování je nové dekódování, ne převzetí starého stdout z disku. Launcher výsledky neukládá. Úspěch workeru platí až po bezpečném databázovém commitu. Opakované dekódování téhož `raw_telegram_id` nesmí vytvořit duplicitní odečet. Pokud commit už proběhl a odpověď nebo potvrzení se ztratily, další pokus musí existující výsledek rozpoznat a druhý odečet nezaložit.

Automatické označení telegramu jako úspěšně dekódovaného při neúplném výsledku je zakázané.

## 9. Monitoring

Metriky a alerty nesmějí obsahovat AES klíč, KEK, JSONL, hex telegram ani stdout dekodéru.

Navrhované metriky:

- počet čekajících řádků `decode_queue`;
- stáří nejstarší položky fronty;
- počet přijatých dekódovacích požadavků;
- počet úspěšných dekódování s `complete=true`;
- počet neúplných výsledků;
- počet chyb podle stabilního kódu;
- počet timeoutů;
- počet odmítnutí launcheru před předáním klíče;
- počet aktivních dekódovacích kontejnerů;
- stav launcheru: běží / neběží / socket chybí;
- stav schválené identity: pin přítomen, image přítomno, inspect obsahové identity a `.Image` souhlasí.

Navrhované alerty:

- launcher neběží nebo socket chybí;
- schválený pin chybí nebo obsahová identita image nesedí;
- aktivní dekódovací kontejner déle než timeout;
- osiřelý kontejner s decode labelem;
- růst fronty nebo stáří nejstarší položky nad později schválený práh;
- opakované `image_identity_mismatch` nebo `container_config_rejected`;
- opakované `client_unauthorized`.

R41 už zná alert `kind` `decode_failed`. Prahy a napojení na `alert_instances` tento návrh nestanoví. Heartbeat workeru a launcheru patří do D6 a D8. Současný collector heartbeat soubor launcher nenahrazuje.

## 10. Etapy implementace

D1 nepředpokládá, že D2 až D8 jsou hotové. Každá další etapa začíná jen pokud jsou splněné její závislosti.

### D1 – architektonický návrh

Závislosti: existující ingest, `sjv_decode`, `sjv_keys`, image wmbusmeters, zákaz `docker.sock` v aplikačním kontejneru.

Akceptace: tento dokument existuje, odděluje worker a launcher, popisuje ověření image, izolaci, IPC, životní cyklus, napojení knihovny, chyby, monitoring a etapy. Žádná služba se nevydává za implementovanou.

### D2 – obsahový pin dekodéru

Závislosti: D1; sestavený image, který má být schválen; hostitelský Docker Engine.

Akceptace:

- zapsaná jedna obsahová identita image, tedy image ID / config digest jako tentýž údaj;
- manifest digest a digesty vrstev pin nenahrazují;
- pin patří image s driverem, který má jít do provozu;
- runtime soubor pinu zapisuje jen root;
- launcher i worker pin čtou read-only, například přes vyhrazenou skupinu a práva adresáře;
- pin neleží v adresáři, který neprivilegovaný čtenář nemůže projít;
- konkrétní skupina a mapování UID/GID jsou zohledněné;
- tag ani `--version` pin nenahrazují;
- launcher bez pinu odmítá požadavky.

### D3 – hostitelský launcher

Závislosti: D1, D2, samostatný OS účet launcheru, adresář socketu, omezený Docker přístup. Konkrétní mechanismus omezení Docker oprávnění rozhodne D3.

Akceptace:

- launcher je provozovaný jako privilegovaná bezpečnostní hranice pod samostatným účtem;
- členství ve skupině `docker` samo o sobě není přijaté omezení oprávnění;
- služba poslouchá jen na schváleném Unix socketu;
- IPC nezpřístupňuje obecné Docker API;
- peer credentials odmítnou cizí UID; konkrétní UID/GID a případné mapování z kontejneru jsou ověřené;
- launcher pin čte read-only a nemůže ho změnit;
- create jde jen podle schválené obsahové identity;
- pořadí je create, inspect, attach, start, stdin, uzavření stdin, čtení výstupu;
- JSONL se neodešle před úspěšným inspectem včetně `.Image`;
- logy, tracebacky, crash dumpy, diagnostika Docker API ani systémové logy neobsahují klíč ani požadavek;
- JSONL se neukládá na disk;
- launcher nemá PostgreSQL ani KEK;
- pád a restart uklidí označené kontejnery.

### D4 – klient v `sjv_decode`

Závislosti: D1, D2, D3.

Akceptace:

- produkční cesta bez ověřeného launcheru dál vrací `decoder_unverified` před lookupem;
- knihovna si klienta vytváří sama a nevěří volajícímu objektu;
- ověří peer UID launcheru a shodu obsahové identity pinu;
- pin načte sama read-only právy workeru;
- izolované testy zůstávají oddělené od produkčních klíčů;
- `eligible_for_storage` zůstane false, dokud identita není knihovnou ověřená a výsledek úplný.

### D5 – offline ověření skutečných telegramů

Závislosti: D2, D3, D4; skutečné telegramy mimo Git, bez zápisu produkčních odečtů.

Akceptace:

- dekódování jde přes launcher a `stdin:jsonl`;
- ověří se identita měřidla a úplnost;
- neúplný výsledek se neoznačí za úspěch;
- bajty produkčních telegramů se do Gitu nedoplňují, pokud to samostatné rozhodnutí nepovolí.

### D6 – produkční worker

Závislosti: D4, D5; worker image nebo schválený runtime; DB login `sjv_worker`; mount KEK; mount decode socketu; read-only mount pinu; ověřené mapování UID/GID worker kontejneru; chybějící granty pro zápis výsledků, pokud má worker ukládat.

Akceptace:

- worker běží pod `sjv_worker`;
- nemá Docker socket;
- bere `decode_queue` přes `SKIP LOCKED`;
- lookup a KEK jdou jen schválenou cestou;
- peer UID/GID workeru, jak je vidí launcher, jsou ověřené na běžícím systému;
- worker pin přečte a nemůže ho změnit;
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

Závislosti: D6, D7, monitoring z oddílu 9.

Akceptace:

- metriky a alerty bez tajemství;
- postup opětovného schválení image;
- restart hostitele a pád launcheru mají ověřený úklid;
- provozní evidence odděluje sestavení image, pin, launcher, worker a zápis výsledků.

## 11. Rozpory s existující architekturou

Tyto body nejsou v repozitáři vyřešené. D1 je zapisuje, existující dokumenty kvůli nim nemění.

- [architecture.md](architecture.md) a [project-state.md](project-state.md) k 31. 12. 2026 uvádějí neúspěšný `test-wmbusmeters.sh` na `set_date`. [wmbusmeters-sontex.md](wmbusmeters-sontex.md) a [data-ingestion.md](data-ingestion.md) uvádějí pozdější PASS téhož dne. Ani jeden výsledek není obsahový pin image.
- `sjv-worker` je v architektuře kontejner. Unix socket k hostitelskému launcheru vyžaduje nový bind mount, který Compose dnes nemá.
- Plánovaný worker má sítě `sjv-internal` a `sjv-egress`. Dekódování egress nepotřebuje.
- Plánovaný worker má stejný image jako collector. Collector image `sjv_decode` ani `sjv_keys` nekopíruje.
- `docker.sh` je dnes jediné místo Docker příkazů ve skriptech. Hostitelský launcher je nová privilegovaná bezpečnostní hranice s Docker přístupem. Členství ve skupině `docker` by tuto hranici neomezilo.
- Současné migrace workerovi nedávají zápis `decode_status`, `meter_readings` ani HCA. D6 ukládání bez doplnění grantů udělat nemůže.
- Layout `init.sh` adresář `decode/` ani soubor schváleného image pinu nezakládá.
- `/docker-data/infrastructure-sjv/state` má dnes mód `700`. Pin v tomto adresáři by neprivilegovaný worker ani launcher nepřečetli.
- `load_kek()` umí číst cestu; produkční decode volá `load_kek()` bez cesty od volajícího. Worker kontejner bude potřebovat schválený mount `app-kek`. Ten dnes má jen popis cesty, ne běžící worker.
- `docs/architecture.md` v tabulce prostředí stále nese starší větu o neúspěšném samostatném testu. D1 z toho provozní pin neodvozuje.

## 12. Otevřené otázky

Z repozitáře nelze rozhodnout:

- přesná obsahová identita image, který má být schválen;
- zda pozdější provozní image bude sestavení z 31. 12. 2026, nebo až image s mapováním 23 bajtů z 1. 1. 2027;
- UID a GID budoucího workeru, mapování těchto hodnot z kontejneru na hostitele a OS účet launcheru; ověří je D3 a D6;
- konkrétní skupina a GID pro read-only čtení pinu launcherem i workerem, včetně mapování identity worker kontejneru; ověří je D2, D3 a D6;
- konkrétní mechanismus omezení Docker oprávnění launcheru; členství ve skupině `docker` D1 za omezení nepovažuje a rozhodnutí ponechává D3;
- zda Docker volání launcheru půjdou novými helpery v `docker.sh`, nebo samostatným allowlistem;
- zda produkční databáze už má head potřebný pro `sjv_worker` a AES lookup; head produkční DB je **NEOVĚŘENO**;
- číselné prahy alertů fronty a stáří;
- zda D6 ukládá odečty hned, nebo nejdřív jen dekóduje a zapisuje stav fronty;
- skutečné produkční hodnoty `meters.driver`; importní fixture 97 měřidel sloupec `driver` nemá;
- zda jeden worker proces stačí, nebo bude později víc klientů téhož socketu.

Dokud tyto body nerozhodnou D2 až D6, produkční dekódování zůstává **NEIMPLEMENTOVÁNO** a fail-closed.
