# Root helper decode launcheru

Stav: **D3 · ZDROJOVÝ KÓD A INSTALAČNÍ LAYOUT V CHECKOUTU · NENASAZENO · NEOVĚŘENO**. Tento zápis popisuje implementovanou bezpečnostní hranici mezi neprivilegovaným hostitelským launcherem a Docker Engine. Instalační skript umí připravit účty, skupiny, adresáře a zámek. Jednotky se tím nespouštějí. Produkční pin se nezapisuje. Testy, Docker, VPS ani helper v tomto zápisu neběžely.

Návrh oprávnění zůstává v [architecture-decode-launcher.md](architecture-decode-launcher.md). D3/D4 protokol `sjv-decode/1` se tímto mechanismem nemění. Worker, pin, databáze a `sjv_decode` helper nevidí.

## Proč helper existuje

Launcher musí inspectovat Image ID a řídit jednorázový dekódovací kontejner. Členství ve skupině `docker` nebo přímý přístup k `/var/run/docker.sock` by z launcheru udělalo široké oprávnění Engine: privilegovaný kontejner, mount hostitelského filesystemu a zásah do cizích služeb.

Proto platí:

- launcher běží pod samostatným neprivilegovaným účtem;
- launcher **nemá** `docker.sock` a **není** ve skupině `docker`;
- jen root helper otevírá Engine Unix socket;
- helper není obecná Docker proxy a nepřijímá sudo ani Docker CLI od launcheru.

Současné pravidlo skriptů nechává Docker příkazy v `scripts/lib/deploy/docker.sh`. Helper je samostatná hostitelská služba. Interně volá Engine Unix socket vlastním klientem s uzavřeným allowlistem, ne `docker.sh` a ne `docker` CLI. CLI by mohlo zachytit stdin, debug výstup nebo tag. D1 tuto volbu nechával otevřenou; D3 ji takto uzavírá.

## Kanály

```text
sjv-worker / D5 klient
    │  Unix socket launcheru, sjv-decode/1, SO_PEERCRED
    ▼
decode launcher  (neprivilegovaný účet režimu)
    │  Unix socket helperu daného režimu, SO_PEERCRED
    ▼
root helper
    │  /var/run/docker.sock, jen allowlist
    ▼
Docker Engine
```

Produkční a offline režim mají oddělené helper sockety:

- `/docker-data/infrastructure-sjv/decode-helper/production.sock`
- `/docker-data/infrastructure-sjv/decode-helper/offline.sock`

Helper socket má vlastníka root a skupinu launcheru daného režimu, mód `660`. Adresář helperu je root, skupina `11030`, mód `750`. Worker ani testovací účet helper socket neotevírají.

Oprávnění k socketu samo o sobě autentizace není. Helper po `accept` čte `SO_PEERCRED` a přijme jen UID a primární GID launcheru daného režimu. Launcher po `connect` čte `SO_PEERCRED` helperu a přijme jen UID `0` a primární GID `0`. Skupina socketu a primární GID procesu helperu nejsou totéž: socket helperu má skupinu launcheru, proces helperu má primární GID `0`.

Vyhrazené identity:

| Role | Účet nebo skupina | UID/GID |
| --- | --- | --- |
| produkční launcher | `sjv-decode-launcher` | 11001:11001 |
| offline launcher | `sjv-decode-offline` | 11002:11002 |
| worker klient | `sjv-decode-worker` | 11011:11011 |
| offline klient D5 | `sjv-decode-d5` | 11012:11012 |
| root helper | root | 0:0 |
| skupina pinu | `sjv-decode-pin` | GID 11021 |
| skupina kandidáta | `sjv-decode-candidate` | GID 11022 |
| skupina helperu a zámku | `sjv-decode-helper` | GID 11030 |

Doplňková členství: produkční launcher `11021`, `11030`, `11011`; offline launcher `11022`, `11030`, `11012`; worker `11021`; D5 `11022`. Žádný z těchto účtů nepatří do skupiny `docker`.

Účty, skupiny, adresáře a společný zámek připraví `sudo ./scripts/install-decode-host.sh` v Debian Incus kontejneru SJV. Skript vyžaduje root, ověří `/docker-data/infrastructure-sjv` a checkout `/incus-dir/git/Infrastructure-sjv/app`, odmítne kolize UID/GID a existující účty nepřepisuje. Systemd jednotky neinstaluje, nespouští a `systemctl` nevolá. Pin `wmbusmeters-approved-image` ani kandidát `wmbusmeters-candidate-image` nevytváří.

## Uzavřené operace helperu

Helper přijímá jen:

| Operace helperu | Engine | Co helper ověří |
| --- | --- | --- |
| `inspect_image` | inspect image podle Image ID | Image ID z evidence daného režimu, ne tag |
| `create_decode_container` | pevný create | totéž Image ID, pevná izolace, labely, `run-id` |
| `inspect_container` | inspect kontejneru | registr běhu, labely, Image ID, vlastnictví |
| `run_decode` | attach → start → stdin → EOF → stdout | inspect izolace **před** JSONL |
| `kill_container` | kill vlastního kontejneru | registr, labely, `run-id`, režim |
| `remove_container` | rm vlastního kontejneru | totéž; běžící decode se neodstraní bez potvrzeného zastavení |
| `cleanup_mode` | seznam a úklid osiřelých kontejnerů režimu | jen labely daného režimu; aktivní registrovaný běh nemaže |

`run_decode` slučuje attach, start a předání stdin/stdout. Launcher tím nemůže attachovat nebo startovat kontejner, který helper ještě neinspectoval. D3 protokol vůči klientovi zůstává create → inspect → attach → start → stdin na straně launcheru; helper jen neumožní přeskočit vlastní kontrolu.

Helper **nepřijímá** pull, build, exec, commit, tag, síť, volume, mount, user, entrypoint, command, environment ani jinou Docker volbu od launcheru. Create má pevné tělo: Image ID režimu, user `10003:10003`, entrypoint `/usr/bin/wmbusmeters`, `stdin:jsonl`, `NetworkMode=none`, read-only kořen, `CapDrop=ALL`, `no-new-privileges`, bez bind mountu a bez publikovaného portu.

Engine klient helperu odmítne každou HTTP cestu mimo allowlist inspect image, mode-scoped list, create, inspect kontejneru, attach, start, wait, kill a force rm.

## Image ID a vlastnictví kontejneru

Helper Image ID od launcheru nebere jako autoritu. Sám načte evidenci režimu:

- `production` jen produkční pin `wmbusmeters-approved-image`;
- `offline-validation` jen kandidátní evidenci `wmbusmeters-candidate-image`.

Produkční helper kandidátní soubor odmítne. Offline helper produkční pin odmítne. Launcherem tvrzené Image ID musí být shodné s evidencí helperu. Inspect musí vrátit `.Id` rovné této identitě.

Po create helper zapíše běh: režim, `run-id`, container ID, Image ID, UID volajícího a čas. Další operace přijme jen když:

- požadavek přišel na socket téhož režimu a od téhož launcher UID;
- container ID a `run-id` sedí na registr;
- inspect vrátí přesné `Id`;
- labely jsou `sjv.decode-launcher=1`, `sjv.decode-mode=<režim>`, `sjv.decode-run=<run-id>`;
- `.Image` je Image ID běhu;
- evidence režimu se mezitím nezměnila.

Cizí kontejner bez těchto labelů, kontejner druhého režimu a kontejner jiného běhu helper nemění. Úklid při startu launcheru maže jen osiřelé kontejnery vlastního režimu.

## JSONL a AES klíč

JSONL s AES klíčem jde jen v paměti: klient → launcher → helper → stdin kontejneru. Helper JSONL neukládá na disk, do logu, argumentu ani environmentu. Log nese jen stabilní kód a režim. Před attach helper znovu ověří izolaci kontejneru. Odchylka je `container_config_rejected` a JSONL se na stdin nedostane.

## Společný zámek souběhu

Produkční i offline launcher používají jeden hostitelský zámek:

- adresář `/docker-data/infrastructure-sjv/decode-lock`
- soubor `/docker-data/infrastructure-sjv/decode-lock/concurrency.lock`

Adresář připravuje root: vlastník `root`, skupina `11030`, mód `750`. Soubor zámku také připravuje root: vlastník `root` (UID `0`), skupina `11030`, mód `0660`, běžný soubor. Launchery zámek nevytvářejí, nenahrazují ani neodstraňují. Adresář `750` jim dovolí soubor otevřít přes skupinu `11030`, ale nedovolí ho v adresáři smazat ani přepsat. Oba launchery k souboru přistupují doplňkovou skupinou `11030`, ne primárním GID. Zámek neleží v `decode/` ani v `decode-offline/`, protože ty adresáře patří jen jednomu režimu.

Launcher zámek otevírá jen na této pevné cestě a jen pokud soubor už existuje. Požadavek klienta cestu zámku neurčuje. Před otevřením i po něm kontroluje vlastníka, skupinu, režim, typ a inode skutečně otevřeného descriptoru. Chybějící soubor, symlink, FIFO, jiný typ, špatný vlastník, skupina nebo mód požadavek odmítnou. Skutečné vzájemné vyloučení zůstává OS `flock` nad ověřeným file descriptorem. Držený zámek vrací `concurrency_limited`. Režimy se tím neslučují: každý launcher dál poslouchá jen na svém socketu a čte jen evidenci svého režimu.

## Systemd jednotky

Jednotky jsou v checkoutu, ne v runtime stacku. `DEPLOY_ITEMS` `app/decode_launcher/` nekopíruje. `ExecStart` proto používá checkout:

- `/incus-dir/git/Infrastructure-sjv/app`
- `PYTHONPATH` je tatáž cesta
- `/usr/bin/python3 -m decode_launcher helper`
- `/usr/bin/python3 -m decode_launcher launcher --mode production`
- `/usr/bin/python3 -m decode_launcher launcher --mode offline-validation`

Soubory:

- `ops/systemd/sjv-decode-helper.service` — root, jediný proces s přístupem k Docker Engine socketu
- `ops/systemd/sjv-decode-launcher.service` — `sjv-decode-launcher`
- `ops/systemd/sjv-decode-launcher-offline.service` — `sjv-decode-offline`, bez sekce `[Install]`

Launchery mají `InaccessiblePaths` na `/run/docker.sock` a `/var/run/docker.sock`. Adresář `decode-helper/` je u launcherů v `ReadWritePaths`, aby `ProtectSystem=strict` nezablokoval `connect` na Unix socket helperu. DAC práva adresáře `750` launcheru stejně nedovolí v něm soubor založit. Helper `ProtectSystem=strict` nechává API filesystém `/run` dostupný, takže Engine Unix socket zůstane otevřitelný. `RestrictAddressFamilies=AF_UNIX` Unix sockety launcheru i helperu dovolí.

Instalace a spuštění jednotek je samostatný operátorský krok po kontrole implementace. Pořadí:

1. `sudo ./scripts/install-decode-host.sh`
2. zkopírovat jednotky do `/etc/systemd/system/`
3. `systemctl daemon-reload`
4. spustit `sjv-decode-helper.service`
5. spustit `sjv-decode-launcher.service`

Offline jednotku v běžném provozu nepovolovat ani nespouštět. D5 ji spustí jen na dobu ověření kandidáta.

D5 klient není druhý launcher a helper socket neotevírá. `app/backend/sjv_decode/offline_client.py` a `d5.py` používají existující protokol `sjv-decode/1`: nejdřív `preflight` bez JSONL, potom decode s JSONL v IPC. Cesta socketu je jen `/docker-data/infrastructure-sjv/decode-offline/launcher.sock`. Produkční `decode_raw_telegram()` D5 nevolá, protože ta cesta vyžaduje `sjv_worker` a produkční pin. Izolovaná testovací cesta v `app/backend/tests/sjv_decode_isolated.py` D5 nenahrazuje. Tento zápis D5 nespouštěl.

Po změně kódu launcheru nebo helperu stačí restartovat už nainstalované jednotky. Checkout se znovu nekopíruje do stacku. Po změně souboru jednotky ho znovu zkopírovat, `systemctl daemon-reload` a službu restartovat.

## Fail-closed

Chybějící helper, špatná identita helperu, neoprávněný volající, cizí Image ID, cizí kontejner nebo Engine mimo allowlist požadavek odmítne. Produkční pin instalace nevytváří. Produkční cesta bez pinu zůstane `image_identity_unapproved`. Helper a launchery tento zápis nespouštěl a produkční dekódování neověřuje.
