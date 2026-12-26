# wmbusmeters 3.1.1 a driver sontex868

Evidence z 26. 12. 2026. Tento zápis testy, Docker, PostgreSQL ani nasazení nespouštěl. Laboratorní výsledky základního dekodéru převzal z dřívějšího doloženého běhu. Zdrojové soubory vlastního image jsou v repozitáři. Vlastní image **nebyl sestavený ani ověřený**.

Související: [data-ingestion.md](data-ingestion.md) · [project-state.md](project-state.md) · [implementation-status.md](implementation-status.md) · [operations.md](operations.md) · [data-contract.md](data-contract.md)

## Stav

| Položka | Stav 26. 12. 2026 |
| --- | --- |
| Základní wmbusmeters 3.1.1 | laboratorně ověřený v uvedeném rozsahu |
| Zdrojový driver `sontex868` | v repozitáři `wmbusmeters/drivers/sontex868.xmq`. Převod Set day a měsíční profil jsou ve zdroji. Driver v sestaveném image **NEOVĚŘENO** |
| Vlastní Docker build context | v repozitáři `wmbusmeters/`. Image **není sestavený** |
| Vlastní image `infrastructure-sjv/wmbusmeters:3.1.1-sontex868` | **NESESTAVENO · NEOVĚŘENO** |
| Runtime decode worker | **NEIMPLEMENTOVÁNO** |
| Dekódovací provoz | **NENASAZENO** |
| Cesta příjmu | `raw_telegrams` → `decode_queue`. `raw_telegram_daily` není zdroj `decode_queue` |

Schválený datový kontrakt R39 se tímto zápisem nemění. Původní telegramy včetně CRC zůstávají archivním a ingest podkladem. Retence se nemění.

Dřívější laboratorní dekódování pěti vzorků patří základnímu laboratornímu ovladači. Tento zápis ty vzorky znovu nedekódoval a jejich telegramové bajty do repozitáře nedoplňuje.

## Verze a původ zdrojového kódu

Tento oddíl popisuje zdroje. Image se při tomto zápisu nestavěl.

### wmbusmeters

- Výsledný program má hlásit verzi **3.1.1**. To je upstream verze, ne debianí revize balíčku.
- Debian zdrojový balíček je `3.1.1-1`. Soubor `wmbusmeters_3.1.1-1.dsc` uvádí orig archiv `wmbusmeters_3.1.1.orig.tar.xz`, velikost `805856` a SHA256 `dca98b31254fd5f47f9bb661c7a311f3327af6947ce7e5d3ee509dafdb5bddbc`.
- Sestavení stahuje jen tento orig tarball z `https://deb.debian.org/debian/pool/main/w/wmbusmeters/wmbusmeters_3.1.1.orig.tar.xz` a před rozbalením ověří SHA256. Debianí revize `-1` a debianí `debian.tar.xz` se nestahují a do binárky se nepřenášejí.
- `Git-Tag-Info` v dsc je debianí packaging tag. Není to upstream commit `3.1.1`.
- Upstream lightweight tag `3.1.1` ukazuje na commit `80ea82184569412d53060037ed8e9bd3af1b6b05`. Čas commitu je `2026-10-31T07:07:53Z`, tedy `SOURCE_DATE_EPOCH=1793430473`.
- Porovnání rozbalených stromů 26. 12. 2026: Debian orig archiv, GitHub archiv tagu `3.1.1` a GitHub archiv commitu `80ea82184569412d53060037ed8e9bd3af1b6b05` mají stejný seznam 603 souborů a stejný obsah. Commit proto identifikuje obsah připnutého orig archivu. Pin stahování zůstává URL a SHA256 orig archivu.
- Tarball nemá `.git`. Build proto předá `VERSION=3.1.1` a `COMMIT_HASH=80ea82184569412d53060037ed8e9bd3af1b6b05`. `wmbusmeters --help` má začínat `wmbusmeters version: 3.1.1`. `wmbusmeters --version` má vypsat `wmbusmeters: 3.1.1` a na dalším řádku tento commit.

### xmq

- Stahovaný archiv je `https://github.com/libxmq/xmq/archive/refs/tags/4.2.0.tar.gz`.
- SHA256 tohoto archivu: `a8fa90f53611a168ee3052c49f4c4b241481fd35c72fe04fd9d925b102ca91ee`. Build tento hash ověří. Adresář po rozbalení je `xmq-4.2.0`.
- Lightweight tag `4.2.0` ukazuje na commit `221d1c2bcd41cb3c29e771dc55af0a77d0b9d41f`. Zpráva commitu je `2026-05-24: Version 4.2.0`.
- Porovnání rozbalených stromů 26. 12. 2026: archiv tagu `4.2.0` a archiv commitu `221d1c2bcd41cb3c29e771dc55af0a77d0b9d41f` mají stejný seznam 847 souborů a stejný obsah.
- Tag se jmenuje `4.2.0`, ale `dist/VERSION` v tagu i v commitu je `4.1.0-modified`. Stejný řetězec je v `dist/xmq.c` a `xmq --version` vypíše `xmq: 4.1.0-modified`. Hlášená verze není `4.2.0`, protože označený strom soubor `dist/VERSION` na `4.2.0` nezměnil. Build kontroluje hlášenou verzi `4.1.0-modified`, ne název tagu.

### Základ image a piny

- Jediný zdroj digestu základního Debian image je `BASE_IMAGE` v `wmbusmeters/pins`: `docker.io/library/debian:bookworm-slim@sha256:8fc23199a66929a35c183c2592c022cd5a99f07fd512fc0e1b9cee4b7329fe2c`.
- `Dockerfile` digest neopakuje. Stejný `BASE_IMAGE` se předá jako `--build-arg` a použije se pro build i runtime.
- Oficiální Docker image použitý jen jako laboratorní reference: `wmbusmeters/wmbusmeters:release-3.1.1`.
- Digest oficiálního image: `sha256:bc36af48c90c2823d66faa09637343bd0a39947efa0dfd6ab4b098424c3c633d`.
- Oficiální image není výsledný image upraveného ovladače.
- Digest vlastního image se neuvádí, protože vlastní image nebyl sestavený.
- `WMBUSMETERS_VERSION=3.1.1` v `.env.example` je pin verze. Není to image digest.
- Piny jsou v `wmbusmeters/pins`.

Sestavení nezávisí na `/opt/wmbus-test` ani na ručně upraveném pracovním adresáři. Zdrojové archivy se při buildu stáhnou a ověří SHA256.

## Build context

```text
wmbusmeters/
├── Dockerfile
├── build.sh
├── pins
├── .dockerignore
└── drivers/
    └── sontex868.xmq
```

Laboratorní sestavení bere build context z lokálního checkoutu a přenáší ho do kontejneru `testovaci`. `deploy.sh` image nestaví a službu wmbusmeters nespouští.

Build stage nainstaluje překladač, `libxml2`, `libxslt`, `libusb` a `librtlsdr`, sestaví připnutý `xmq`, nahradí upstream `sontex868.xmq` projektovým driverem a z `drivers/src/*.xmq` znovu vygeneruje `src/generated_database.cc` a `src/generated_library.cc`. Runtime image obsahuje binárku a knihovny `libxml2`, `libusb-1.0-0` a `librtlsdr0`. Překladač a `xmq` v runtime image nejsou.

`drivers/generate.sh` zapisuje rok copyrightu přes `date +%Y`. `scripts/generate_authors.sh` dělá totéž pro `authors.h` při `make`. Upstream tyto skripty v archivu nemění. Debian bookworm `date` bere aktuální hodiny a `SOURCE_DATE_EPOCH` samo nečte. Samotné nastavení této proměnné by proto rok generování nezajistilo. `build.sh` nastaví `SOURCE_DATE_EPOCH` z pinu `1793430473` a `TZ=UTC` a před generování dá do `PATH` wrapper `date`, který volání bez vlastního data převede na `date -u -d "@${SOURCE_DATE_EPOCH}"`. Po generování vyžaduje v `generated_database.cc` rok `2026`. Stejný wrapper platí při `make`, takže `authors.h` bere stejný rok. Tato kontrola v sestaveném image zatím neběžela.

Název a tag image: `infrastructure-sjv/wmbusmeters:3.1.1-sontex868`.

## Driver sontex868

Zdroj je `wmbusmeters/drivers/sontex868.xmq`. `generated_database.cc` se ručně neupravuje. Vzniká při buildu z `.xmq`.

Driver ponechává detekci `SON,16,08` a teplotní pole, která už podporoval upstream driver 3.1.1: aktuální teplota radiátoru, aktuální teplota místnosti, maximum aktuálního období a maximum předchozího období.

Pole HCA:

| Výstup | Význam |
| --- | --- |
| `current_consumption_hca` | aktuální roční čítač, storage 0 |
| `consumption_at_set_date_hca` | HCA při posledním Set day, storage 1 |
| `base_date`, `base_hca` | základ kompaktního profilu, storage 48 |
| `history_01_hca` … `history_17_hca` | 17 měsíčních hodnot, storage 49 až 65 |
| `history_01_date` … `history_17_date` | data těchto měsíčních slotů |

Nulové historické hodnoty zůstávají platné. Driver je nenahrazuje chybějící hodnotou. Měsíční historie je oddělená od aktuálního ročního čítače.

Výstup určený pro SJV je JSON. wmbusmeters 3.1.1 skládá JSON ze všech neskrytých polí a `default_fields` při tom nepoužívá. Historie, data historie, aktuální HCA, HCA při Set day a teploty proto v JSON jsou i bez výběru polí. `--format=fields` a lidsky čitelný výstup berou `default_fields`, pokud není `--selectfields`. Původní výchozí výběr historii vynechával. `default_fields` teď obsahuje `name`, `id`, aktuální HCA, `set_date`, HCA při Set day, `base_date`, `base_hca`, všech 17 historických HCA včetně nul, jejich data a `timestamp`. Teploty a dopočtená pole Set day zůstávají v JSON. Ve výchozím `fields` výběru teploty nejsou, stejně jako v upstream výchozím výběru.

Mapování storage 48 až 65 odpovídá specifikaci Sontex pro `Date stored at month - 18`, `Units stored at month - 18` a kompaktní profil `8D 88 01, EE 1E`. Dřívější laboratorní evidence uvádí u pěti vzorků `base_date = 2025-07-01`, `base_hca = 0` a 17 měsíčních hodnot od `2025-08-01` do `2026-12-01`. Tyto hodnoty tento zápis znovu neověřoval.

### Set day

Pole `426C`, hodnota vzorku `E1 F1`:

- den 1, měsíc 1, kód roku 127,
- kód 127 znamená každý rok,
- výstup `set_date` má být `01.01.`,
- výstup nesmí být `2127-01-01`.

Driver čte surovou hodnotu `426C`, skryje `set_day_raw` a dopočte `set_day_counter`, `set_month_counter`, `set_year_code_counter` a `set_day_repeats_yearly_counter`. Text `set_date` vzniká lookupem. Tabulka `SET_DAY` obsahuje jen hodnoty s kódem roku 127 a překládá je na `DD.MM.` bez kalendářního roku. `E1 F1` je v této tabulce `01.01.`. Obecný `dvparser.cc` se nemění.

Lookup tabulka jiné kódy roku než 127 nepokrývá. Pro ně se nedoplňuje kalendářní datum ani domnělý rok. Při minutí lookupu wmbusmeters vypíše nepřeložený tvar `SET_DAY_` a hex hodnotu. Vzorky SJV mají kód roku 127.

Veřejný upstream telegram měřidla `27282728` má Set day `E1 F7`, tedy `01.07.` každý rok. Očekávaný JSON tohoto telegramu je ve zdroji driveru. Tento JSON v sestaveném image ověřený není. Telegramové bajty pěti vzorků `21771943`, `21771944` a `21771961` v repozitáři nejsou a tento zápis je nevymýšlí.

## Laboratorní evidence základního dekodéru

Tato část zůstává dřívějším laboratorním výsledkem. Není ověřením vlastního image.

- Verze základního běhu: wmbusmeters **3.1.1**.
- CRC: **11/11** formát A, **0/11** formát B. Sontex **217 → 191** bajtů. Apator **127 → 111** bajtů.
- Pět vzorků měřičů `21771943`, `21771944` a `21771961` se dekódovalo.
- `21771943` LilyGO i SX1276: aktuální HCA `0`, historie samé nuly.
- `21771944` LilyGO: aktuální HCA `3`, HCA při set day `2`, leden 2026 = `2`, únor–prosinec 2026 = `3`, ostatní měsíce `0`.
- `21771961` LilyGO i SX1276: aktuální HCA `0`, historie samé nuly.
- Částečné dekódování `78 of 101` obsahových bajtů. Zbývajících 23 bajtů zahrnuje výrobní a tarifní metadata. Není doložené, že jde o chybějící HCA odečty.
- Diagnostika 26. 12. 2026: surová hodnota `426C` byla `61921`, text tehdejšího pole byl `E1F1`. Pomocné pole bylo znovu skryté. Laboratorní binárka `wmbusmeters-sontex-profile-setdate-raw` zůstala nedotčená, SHA256 `fbb95950f77660b6bb5656c04d6ba78fc40aee455e614f3ccc71ad45e6055b7c`.

## Roční čítač HCA

- Uživatel uvádí roční reset HCA k 1. lednu. Provozní potvrzení čeká na telegram po **1. 1. 2027**.
- Význam `Set day = 01.01. každý rok` sám o sobě reset čítače nedokazuje.
- `current_consumption_hca` je roční čítač, ne nepřetržitý monotónní total.
- Historické hodnoty se uchovávají samostatně.

## AES

- AES klíče nejsou v Gitu, driveru, Dockerfile, build contextu, Compose, `.env`, build arguments, příkazové řádce, lozích ani firmwaru ESP32.
- Budoucí předání klíče do wmbusmeters má jít přes `stdin:jsonl`, ne přes argument procesu.
- ESP32 klíče nemá a telegram nedešifruje.

## Compose

`compose/70-wmbusmeters.yml` pojmenovává image `infrastructure-sjv/wmbusmeters:3.1.1-sontex868`. Služba je jen pod profilem `wmbusmeters`, nemá `build`, nemá port a `deploy.sh` ji nespouští. Výchozí příkaz je `--help`. Include není decode worker. Protože image není sestavený, služba se nemá spouštět.

## Ruční sestavení v `testovaci`

Prostředí této vývojové etapy:

- Lokální checkout na notebooku slouží ke zdrojovým úpravám přes Cursor.
- `testovaci` je laboratorní kontejner pro sestavení vlastního Docker image a ověření driveru.
- VPS SJV je produkční prostředí. V této etapě se na něm nemění Docker, Compose, databáze ani služby.

Sestavení a laboratorní ověření image jsou oddělené od nasazení a od spuštění služby. Tento zápis image nesestavil. Příkazy jsou podklad pro pozdější ruční běh v `testovaci`. Produkční VPS SJV se jimi nemění.

Z lokálního checkoutu, který obsahuje adresář `wmbusmeters/`, přenes jen build context do laboratorního kontejneru `testovaci`. Cíl v kontejneru je `/tmp/sjv-wmbusmeters-build`.

```bash
# Spouštěj na notebooku, ze kterého je kontejner testovaci dostupný.
# Nahraď SOURCE skutečnou cestou k adresáři wmbusmeters v lokálním checkoutu.
SOURCE=/path/to/Infrastructure-sjv/wmbusmeters
docker cp "${SOURCE}/." testovaci:/tmp/sjv-wmbusmeters-build/
```

Když `testovaci` není Docker kontejner, stejný adresář přenes do `/tmp/sjv-wmbusmeters-build` nástrojem, který pro tento laboratorní stroj už používáte. Obsah musí být `Dockerfile`, `build.sh`, `pins`, `.dockerignore` a `drivers/sontex868.xmq`.

Uvnitř `testovaci`:

```bash
cd /tmp/sjv-wmbusmeters-build
BASE_IMAGE="$(sed -n 's/^BASE_IMAGE=//p' pins)"
test -n "${BASE_IMAGE}"
docker build --pull=false --build-arg "BASE_IMAGE=${BASE_IMAGE}" \
  -t infrastructure-sjv/wmbusmeters:3.1.1-sontex868 .
```

Build potřebuje síť kvůli stažení připnutých archivů a balíčků Debianu. AES klíč se při buildu nepředává. `deploy.sh` image nestaví.

## Laboratorní ověření image v `testovaci`

Ověření image a dekódování skutečných Sontex telegramů patří výhradně do `testovaci`. Tyto příkazy se mají spustit až po úspěšném sestavení. Nejsou nasazením ani spuštěním služby. Tento zápis je nespouštěl. Produkční VPS SJV, jeho Docker, Compose, databáze a služby se při tomto ověření nemění.

```bash
docker image inspect infrastructure-sjv/wmbusmeters:3.1.1-sontex868 --format '{{.Id}}'
docker run --rm --network none infrastructure-sjv/wmbusmeters:3.1.1-sontex868 --help | head -n 1
```

Očekávaný první řádek nápovědy: `wmbusmeters version: 3.1.1`.
`wmbusmeters --version` má vypsat `wmbusmeters: 3.1.1` a commit `80ea82184569412d53060037ed8e9bd3af1b6b05`.

Veřejný upstream telegram bez AES klíče:

```bash
docker run --rm --network none infrastructure-sjv/wmbusmeters:3.1.1-sontex868 \
  --format=json stdin:hex MyHeatCoster sontex868 27282728 NOKEY <<'EOF'
AF46EE4D2827282716087A80000000_046D040A9F2A036E770000426CE1F7436E660000525900008288016C61258388016E0000008D8801EE1E3533FE00000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000005FF2D0000803F8520FF2D0000803F0259AD0A0265D8041259AD0A8310FD3100000082106C01018110FD610082206C9F2A0BFD0F01030102FF2C000002FD66AC08
EOF
```

Očekávání pro tento veřejný telegram: `set_date` = `01.07.`, `set_year_code_counter` = `127`, žádné `2127-07-01`, `current_consumption_hca` = `119`, `consumption_at_set_date_hca` = `102`, 17 historických HCA hodnot `0`.

Pět laboratorních vzorků SJV ověřte v `testovaci` až z jejich skutečných telegramů. Klíč předávejte jen přes stdin, ne v příkazové řádce. Očekávané HCA hodnoty zůstávají ty z tabulky výše. Set day `E1 F1` má dát `01.01.`.

## Nasazení a spuštění služby

Sestavení image a jeho laboratorní ověření v `testovaci` službu nespouštějí. `compose/70-wmbusmeters.yml` službu jen definuje pod profilem `wmbusmeters`. `deploy.sh` image nestaví a wmbusmeters nespouští. Decode worker zůstává neimplementovaný. Produkční VPS SJV, jeho Docker, Compose, databáze a služby se v této etapě nemění. Dokud image není sestavený a ověřený, služba se nemá spouštět.

## Nedokončené části

- Vlastní image není sestavený ani ověřený.
- Převod Set day a měsíční profil ve vlastním image nejsou ověřené.
- Lookup `SET_DAY` pokrývá jen kód roku 127. Jiné kódy roku nemají v driveru kalendářní datum.
- Telegramy pěti vzorků SJV nejsou v repozitáři.
- Zbývajících 23 obsahových bajtů není uzavřených.
- Roční reset HCA není potvrzený telegramem po 1. 1. 2027.
- Decode worker není implementovaný.
- `decoder_version` u odečtů zatím nevzniká, protože worker není.
