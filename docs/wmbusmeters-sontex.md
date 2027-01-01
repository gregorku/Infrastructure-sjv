# wmbusmeters 3.1.1 a driver sontex868

Aktuální evidence k 1. 1. 2027. Aktuální práce probíhá na produkčním VPS. Hostname `sjv-monitoring` sám o sobě prostředí neurčuje. Tento zápis testy, Docker, PostgreSQL ani nasazení nespouštěl. Přebírá doložené výsledky z 31. 12. 2026 na aktuálním produkčním VPS, porovnání telegramů měřidla `21771942` z 31. 12. 2026 a 1. 1. 2027 a dřívější laboratorní evidenci základního dekodéru z 26. 12. 2026. Historický stav k 26. 12. 2026 zůstává níže jako historický záznam. Driver se tímto zápisem nevydává za plně ověřený.

Související: [data-ingestion.md](data-ingestion.md) · [project-state.md](project-state.md) · [implementation-status.md](implementation-status.md) · [operations.md](operations.md) · [data-contract.md](data-contract.md)

## Stav

| Položka | Stav 1. 1. 2027 |
| --- | --- |
| Základní wmbusmeters 3.1.1 | laboratorně ověřený v uvedeném rozsahu 26. 12. 2026 |
| Zdrojový driver `sontex868` | v repozitáři `wmbusmeters/drivers/sontex868.xmq`. Převod Set day, měsíční profil a zbývajících 23 obsahových bajtů jsou ve zdroji. Image s touto úpravou zatím sestavený není |
| Vlastní Docker build context | v repozitáři `wmbusmeters/` |
| Instalační skripty image | `build-wmbusmeters.sh` a `test-wmbusmeters.sh` jsou IMPLEMENTOVÁNO ve zdrojích |
| Vlastní image `infrastructure-sjv/wmbusmeters:3.1.1-sontex868` | **SESTAVENO** 31. 12. 2026 na aktuálním produkčním VPS. Toto sestavení ještě neobsahuje mapování zbývajících 23 bajtů z 1. 1. 2027 |
| Runtime smoke test | `--help`, `--version` a dostupnost driveru `sontex868` **prošly** v `test-wmbusmeters.sh` 31. 12. 2026 |
| Samostatný `test-wmbusmeters.sh` | **PROŠEL** 31. 12. 2026. Veřejný upstream Sontex telegram byl úspěšně dekódován a driver test skončil **PASS**. Tento výsledek patří image sestavenému 31. 12. 2026. Úplné dekódování 101 obsahových bajtů po nových úpravách driveru z 1. 1. 2027 zůstává **NEOVĚŘENO** |
| Hexadecimální zápis mapy `SET_DAY` | po dřívějším neúspěšném pokusu s `BAD_RULE_SET_DAY(...)` je ve zdroji. Poslední test 31. 12. 2026 veřejný telegram s `set_date` = `01.07.` úspěšně dekódoval |
| Skutečné SJV telegramy `21771942` | HCA pole a roční reset jsou porovnané na telegramových vzorcích 31. 12. 2026 a 1. 1. 2027. Bajty těchto telegramů v repozitáři nejsou. Úplnost dekódování 101 obsahových bajtů na sestaveném image je **NEOVĚŘENO** |
| Částečné dekódování `78 of 101` | příčina je ve zdroji vysvětlená. Ověření, že upravený driver zpracuje všech 101 bajtů, čeká na pozdější sestavení a test |
| Runtime decode worker | **NEIMPLEMENTOVÁNO** a **NENASAZENO** |
| Dekódovací provoz | **NENASAZENO**. Samotná image není funkční integrační pipeline |
| Cesta příjmu | `raw_telegrams` → `decode_queue`. `raw_telegram_daily` není zdroj `decode_queue`. Dne 31. 12. 2026 byl produkční příjem a uložení telegramů **PROVOZNĚ OVĚŘENO**. Runtime ukládání dekódovaných HCA zůstává **NEIMPLEMENTOVÁNO** |

Historický stav 26. 12. 2026: vlastní image tehdy nebyl sestavený ani ověřený. Tento historický záznam nepopisuje aktuální stav po 31. 12. 2026.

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
- Digest vlastního image se v této evidenci neuvádí. Sestavení 31. 12. 2026 digest do dokumentace nezapsalo.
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

Sestavení bere jen runtime build context `/docker-data/stacks/infrastructure-sjv/wmbusmeters` na aktuálním produkčním VPS. Hostname `sjv-monitoring` sám o sobě prostředí neurčuje. `init.sh` tento adresář synchronizuje. `deploy.sh` image nestaví a službu wmbusmeters nespouští.

Build stage nainstaluje překladač, `libxml2`, `libxslt`, `libusb`, `librtlsdr` a `zlib1g-dev`. Runtime image instaluje `libz1`. Oprava závislosti Zlib a odstranění chyby SIGPIPE 141 v `wmbusmeters/build.sh` byly součástí úspěšného sestavení 31. 12. 2026. Sestaví připnutý `xmq`, nahradí upstream `sontex868.xmq` projektovým driverem a z `drivers/src/*.xmq` znovu vygeneruje `src/generated_database.cc` a `src/generated_library.cc`. Runtime image obsahuje binárku a knihovny `libxml2`, `libz1`, `libusb-1.0-0` a `librtlsdr0`. Překladač a `xmq` v runtime image nejsou. `jq` v runtime image wmbusmeters není.

`drivers/generate.sh` zapisuje rok copyrightu přes `date +%Y`. `scripts/generate_authors.sh` dělá totéž pro `authors.h` při `make`. Upstream tyto skripty v archivu nemění. Debian bookworm `date` bere aktuální hodiny a `SOURCE_DATE_EPOCH` samo nečte. Samotné nastavení této proměnné by proto rok generování nezajistilo. `build.sh` nastaví `SOURCE_DATE_EPOCH` z pinu `1793430473` a `TZ=UTC` a před generování dá do `PATH` wrapper `date`, který volání bez vlastního data převede na `date -u -d "@${SOURCE_DATE_EPOCH}"`. Po generování vyžaduje v `generated_database.cc` rok `2026`. Stejný wrapper platí při `make`, takže `authors.h` bere stejný rok. Úspěšné sestavení 31. 12. 2026 tuto kontrolu zahrnulo, protože `build.sh` bez ní sestavení nedokončí.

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
| `history_01_hca` … `history_17_hca` | 17 hodnot historického profilu, storage 49 až 65 |
| `history_01_date` … `history_17_date` | data těchto slotů profilu |

`current_consumption_hca`, `consumption_at_set_date_hca` a registry 48–65 zůstávají oddělené údaje. Storage 48 je základ profilu (`base_date`, `base_hca`). Registry 48–65 jsou historický profil, nikoliv měsíční spotřeba, denní odečet ani kumulativní nebo intervalový odečet. Profil nesmí plnit `meter_installations.initial_value` a nesmí se zapisovat do `meter_readings` jako kumulativní nebo intervalové odečty.

Nulové historické hodnoty zůstávají platné údaje. Driver je nenahrazuje chybějící hodnotou. Historický profil je oddělený od aktuálního ročního čítače i od hodnoty při Set day.

První historická instalace Sontex 868 má datum `2018-01-01` a `initial_value = NULL`. NULL znamená nedoložený stav při montáži a nesmí být nahrazen nulou. Profil 48–65 tento údaj instalace nenahrazuje.

Migrace 0036 je ve zdrojovém kódu a poskytuje HCA úložiště (`meter_hca_telegram_frames`, `meter_hca_telegram_snapshots`, `meter_hca_monthly_history`). Dne 30. 12. 2026 byla izolovaně ověřena v běhu až do 0039. Izolované ověření není produkční nasazení ani důkaz, že tyto objekty existují na živé DB. Sama nezavádí runtime writer pro ukládání dekódovaných Sontex telegramů. Runtime decode worker zůstává **NEIMPLEMENTOVÁNO**.

Výstup určený pro SJV je JSON. wmbusmeters 3.1.1 skládá JSON ze všech neskrytých polí a `default_fields` při tom nepoužívá. Historie, data historie, aktuální HCA, HCA při Set day a teploty proto v JSON jsou i bez výběru polí. `--format=fields` a lidsky čitelný výstup berou `default_fields`, pokud není `--selectfields`. Původní výchozí výběr historii vynechával. `default_fields` teď obsahuje `name`, `id`, aktuální HCA, `set_date`, HCA při Set day, `base_date`, `base_hca`, všech 17 historických HCA včetně nul, jejich data a `timestamp`. Teploty a dopočtená pole Set day zůstávají v JSON. Ve výchozím `fields` výběru teploty nejsou, stejně jako v upstream výchozím výběru.

Mapování storage 48 až 65 odpovídá specifikaci Sontex pro `Date stored at month - 18`, `Units stored at month - 18` a kompaktní profil `8D 88 01, EE 1E`. Dřívější laboratorní evidence uvádí u pěti vzorků `base_date = 2025-07-01`, `base_hca = 0` a 17 měsíčních hodnot od `2025-08-01` do `2026-12-01`. Tyto hodnoty tento zápis znovu neověřoval.

### Úplnost dekódování

wmbusmeters hlásí `telegram only partially decoded (X of Y bytes)` podle obsahových bajtů, tedy hodnot záznamů. Bajty DIF/VIF se do tohoto počtu nepočítají.

Dlouhý Walk-by rámec Sontex 868 má 101 obsahových bajtů. Veřejný upstream telegram i dřívější laboratorní vzorky tento počet mají. Porovnané telegramy `21771942` z 31. 12. 2026 a 1. 1. 2027 také hlásily `78 of 101`.

Dosud zpracovaných 78 bajtů:

| Záznam | Obsahové bajty |
| --- | ---: |
| datum a čas `046D` | 4 |
| aktuální HCA `036E` | 3 |
| Set day `426C` | 2 |
| HCA při Set day `436E` | 3 |
| maximum předchozího období `5259` | 2 |
| datum storage 48 `8288016C` | 2 |
| HCA storage 48 `8388016E` | 3 |
| kompaktní profil `8D8801EE1E`, včetně `33 FE` a 17 hodnot | 53 |
| teplota radiátoru `0259` | 2 |
| teplota místnosti `0265` | 2 |
| maximum aktuálního období `1259` | 2 |
| součet | 78 |

Zbývajících 23 bajtů nejsou chybějící HCA odečty. Podle specifikace Sontex M-Bus Frames 565-566-868 Rev. 20160121 a podle veřejného Walk-by telegramu jde o tyto záznamy:

| Záznam | DIF/VIF | Obsahové bajty | Význam |
| --- | --- | ---: | --- |
| units factor kC | `05 FF 2D` | 4 | koeficient, 32bit real |
| units factor kQ | `85 20 FF 2D` | 4 | koeficient tarifu 2, 32bit real |
| fraud duration | `83 10 FD 31` | 3 | doba fraud v minutách |
| date of the last fraud | `82 10 6C` | 2 | datum posledního fraud |
| fraud counter | `81 10 FD 61` | 1 | čítač fraud |
| commissioning date | `82 20 6C` | 2 | datum uvedení do provozu |
| internal version | `0B FD 0F` | 3 | interní verze, BCD |
| flags error | `02 FF 2C` | 2 | příznaky chyb |
| state of parameters | `02 FD 66` | 2 | stav parametrů |

Zdrojový driver tyto záznamy mapuje odděleně od HCA:

| Výstup | Význam |
| --- | --- |
| `units_factor_kc_counter` | kC. HCA čítače se jím nenásobí |
| `units_factor_kq_counter` | kQ. HCA čítače se jím nenásobí |
| `fraud_duration_counter` | doba fraud v minutách, bez převodu na hodiny |
| `last_fraud_date` | datum posledního fraud |
| `fraud_counter` | čítač fraud, nula je platná |
| `commissioning_date` | datum uvedení do provozu |
| `software_version` | interní verze jako text BCD |
| `error_flags_counter` | surová 16bitová hodnota příznaků |
| `parameter_state_counter` | surová 16bitová hodnota stavu parametrů |

Výrobně specifické VIF `FF2D` a `FF2C` a VIF `FD66` nemají ve wmbusmeters 3.1.1 měřítko. Proto mají `vif_scaling = None`.

Pole `CC` se pro aplikační HCA zpracování nepoužívá. V dlouhém Walk-by rámci není samostatný záznam kontrolního kódu z nabídky displeje. Tento zápis žádné pole `CC` do HCA výstupu nedoplňuje.

Bitový výklad `error_flags_counter` a `parameter_state_counter` driver nepřekládá. Specifikace bity popisuje, sestavený image ale surové hodnoty těchto polí zatím neověřil. Do doby ověření zůstávají surové.

Bajty telegramů `21771942` ID `3082` a `7447` v checkoutu nejsou. Rozbor 23 bajtů proto vychází ze specifikace, z veřejného Walk-by telegramu a ze shodného hlášení `78 of 101`. Není to nové bajtové přehrání těch dvou produkčních telegramů.

Ověření, že upravený zdroj zpracuje všech 101 obsahových bajtů, tento zápis nespouštěl. Dokud image s novým mapováním neprojde kontrolou, driver není plně ověřený.

### Set day

Pole `426C`, hodnota vzorku `E1 F1`:

- den 1, měsíc 1, kód roku 127,
- kód 127 znamená každý rok,
- výstup `set_date` má být `01.01.`,
- výstup nesmí být `2127-01-01`.

Driver čte surovou hodnotu `426C`, skryje `set_day_raw` a dopočte `set_day_counter`, `set_month_counter`, `set_year_code_counter` a `set_day_repeats_yearly_counter`. Text `set_date` vzniká lookupem. Tabulka `SET_DAY` obsahuje jen hodnoty s kódem roku 127 a překládá je na `DD.MM.` bez kalendářního roku. `E1 F1` je v této tabulce `01.01.`. Obecný `dvparser.cc` se nemění.

Lookup tabulka jiné kódy roku než 127 nepokrývá. Pro ně se nedoplňuje kalendářní datum ani domnělý rok. Při minutí lookupu wmbusmeters vypíše nepřeložený tvar `SET_DAY_` a hex hodnotu. Vzorky SJV mají kód roku 127.

Veřejný upstream telegram měřidla `27282728` má Set day `E1 F7`, tedy `01.07.` každý rok. Očekávaný JSON tohoto telegramu je ve zdroji driveru. Historicky dřívější běh `test-wmbusmeters.sh` 31. 12. 2026 skončil na `set_date` s výstupem `BAD_RULE_SET_DAY(...)` místo očekávaného `01.07.`. To není výsledek posledního testu. Poslední doložený běh téhož dne veřejný upstream telegram úspěšně dekódoval a driver test skončil PASS. Telegramové bajty pěti vzorků `21771943`, `21771944` a `21771961` v repozitáři nejsou a tento zápis je nevymýšlí. Převod `01.01.` na odvozeném telegramu a úplné dekódování 101 obsahových bajtů po úpravách z 1. 1. 2027 tento poslední test neověřoval.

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

## Ověřené chování na skutečných telegramových vzorcích

Měřidlo Sontex 868, W-MBus ID `21771942`, `meter_id = 75`. Porovnané telegramy: 31. 12. 2026 ID `3082` a 1. 1. 2027 ID `7447`. Tento zápis ty telegramy z databáze znovu nečetl a jejich bajty do repozitáře nedoplnil.

| Pole | 31. 12. 2026 | 1. 1. 2027 |
| --- | ---: | ---: |
| `current_consumption_hca` | 221 | 0 |
| `consumption_at_set_date_hca` | 176 | 221 |
| `base_hca` | 106 | 106 |
| `history_17_hca` | 188 | 221 |

Z tohoto porovnání plyne:

- aktuální roční HCA se k 1. 1. 2027 resetoval z `221` na `0`;
- hodnota `221` přešla do `consumption_at_set_date_hca`;
- měsíční historie se posunula a `history_17_hca` převzalo předchozí aktuální hodnotu `221`;
- nula po resetu je platný údaj, ne chybějící hodnota.

Oba telegramy při tehdejším dekódování hlásily `telegram only partially decoded (78 of 101 bytes)`. HCA pole dekodér přesto získal. Částečné dekódování se týká zbývajících 23 obsahových bajtů, ne chybějícího HCA.

Bajtové fixtures těchto telegramů nejsou v repozitáři. Opakovatelný hex test identity, historie a Set day `01.01.` na přesně těchto dvou rámcích proto zatím není.

## Laboratorní výsledky

Laboratorní evidence základního dekodéru z 26. 12. 2026 zůstává výše. Není to ověření vlastního image ani ověření mapování zbývajících 23 bajtů.

Veřejný upstream telegram `27282728` je laboratorní `NOKEY` vzorek. Jeho očekávaný JSON je ve zdroji driveru, včetně nově mapovaných 23 bajtů. Tento zápis ten JSON dekodérem znovu nespouštěl.

Odvozený test Set day `01.01.` vzniká z veřejného telegramu změnou bajtů `E1 F7` na `E1 F1`. Není to SJV vzorek. Očekávaný výstup je `01.01.` bez kalendářního roku.

## Neověřená pole

- surové `error_flags_counter` a `parameter_state_counter` na sestaveném image;
- bitový překlad těchto příznaků;
- `units_factor_kc_counter`, `units_factor_kq_counter`, fraud pole, `commissioning_date` a `software_version` na sestaveném image;
- převod `set_date = 01.01.` ve vlastním image po hexadecimální mapě `SET_DAY`;
- úplné zpracování 101 obsahových bajtů upraveným driverem;
- chování neúplného nebo neplatného telegramu v samostatném běhu.

## Roční čítač HCA

- Porovnání telegramů `21771942` z 31. 12. 2026 a 1. 1. 2027 potvrdilo reset `current_consumption_hca` z `221` na `0`.
- Význam `Set day = 01.01. každý rok` sám o sobě reset čítače nedokazoval. Reset dokládá až porovnání telegramů před tímto dnem a po něm.
- `current_consumption_hca` je roční čítač, ne nepřetržitý monotónní total.
- `consumption_at_set_date_hca` zůstává samostatná hodnota při Set day.
- Registry 48–65 se uchovávají samostatně jako historický profil. Profil není měsíční spotřeba a nesmí se použít jako `initial_value` ani jako kumulativní nebo intervalový odečet.
- Nulové historické hodnoty zůstávají platné údaje.
- `kC` a `kQ` HCA hodnoty nenásobí.

## AES

- AES klíče nejsou v Gitu, driveru, Dockerfile, build contextu, Compose, `.env`, build arguments, příkazové řádce, lozích, trvale ukládaných dekódovacích souborech ani firmwaru ESP32.
- Existující AES lookup a dešifrování: `lookup_meter_aes_key_enc()` volá `sjv_meter_aes_key_for_raw_telegram` jako `sjv_worker`. Obálku rozbalí `load_kek()` a `decrypt_meter_key()`. `sjv_worker` tabulku `meter_aes_keys` přímo nečte.
- Nová projektová vrstva `app/backend/sjv_decode` smí klíč předat jen přes `stdin:jsonl` knihovnou ověřeného připnutého image. Argumenty procesu bez klíče jsou `--silent --format=json stdin:jsonl`. JSONL `format` je `wmbus`, protože připnutý zdroj 3.1.1 tím myslí Wireless M-Bus; `mbus` je drátový M-Bus. Produkční `decode_raw_telegram` načte KEK jen přes `load_kek()` a reálný AES klíč `SubprocessDecoder` nepředá, protože ten image neověřuje. Produkční balíček nemá obecnou funkci pro předání libovolného klíče dekodéru. Izolovaná testovací cesta v `app/backend/tests/sjv_decode_isolated.py` není produkční API, neprovádí produkční AES lookup a používá jen allowlist testovacích klíčů odlišných od potvrzených produkčních klíčů. JSON výstup se validuje. Dekódovaný driver a `id` musí odpovídat `meters.driver` a `meters.wmbus_id`. Výsledek s `warning` je neúplný a není způsobilý k automatickému uložení. Nulový AES klíč zůstává platný produkční klíč a nejde jako `NOKEY`; testovací dekodér ho nedostane. Pole `stateless` zdroj wmbusmeters 3.1.1 nečte, proto se neposílá. `bytearray` klíče se přepisuje; immutable kopie v `bytes` a `str` spolehlivě vynulovat nelze. Deklarovaný image `infrastructure-sjv/wmbusmeters:3.1.1-sontex868` není totéž co ověřená identita spuštěného programu. `decoder_identity_verified` a `eligible_for_storage` se nenastaví podle identity dodané volajícím.
- `scripts/test-wmbusmeters.sh` a `docker_wmbusmeters_run()` dál dekódují jen veřejný `NOKEY` telegram na příkazové řádce. Šifrovaný SJV telegram tudy nejde.
- ESP32 klíče nemá a telegram nedešifruje.
- Apator a Sontex mají oddělené dekódovací a ukládací postupy.
- Budoucí decode worker a ukládání dekódovaných HCA zůstávají **NEIMPLEMENTOVÁNO**. Tato vrstva výsledky do databáze nezapisuje.
- Offline D5 validace telegramů `3082` a `7447` je ve zdrojovém kódu `sjv_decode.d5`. Ověřuje identitu `21771942`, driver `sontex868`, úplný výstup bez `warning` a očekávané HCA hodnoty odděleně pro každý telegram. HCA hodnoty `221`/`0`, `176`/`221`, `base_hca = 106` a `history_17_hca` `188`/`221` přebírá tabulku výše; tento zápis je znovu nedekódoval. D5 AES lookup jde jen přes allowlistovanou funkci, ne přes obecný worker lookup. Access number se čte z vráceného `canonical_frame`. Bajty telegramů do Gitu nedoplňuje. Runtime výsledek na kandidátním image zůstává **NEOVĚŘENO**.

## Compose

`compose/70-wmbusmeters.yml` pojmenovává image `infrastructure-sjv/wmbusmeters:3.1.1-sontex868`. Služba je jen pod profilem `wmbusmeters`, nemá `build`, nemá port a `deploy.sh` ji nespouští. Výchozí příkaz je `--help`. Include není decode worker. Image sestavený 31. 12. 2026 prošel samostatným testem veřejného upstream telegramu. Decode worker není implementovaný a úplné dekódování 101 obsahových bajtů po úpravách z 1. 1. 2027 není ověřené, proto se služba nemá spouštět.

## Sestavení na aktuálním produkčním VPS

Prostředí této etapy:

- Lokální checkout na notebooku slouží ke zdrojovým úpravám.
- Aktuální práce probíhá na produkčním VPS. Hostname `sjv-monitoring` sám o sobě prostředí neurčuje. Tam se instaluje, sestavuje image a dělají laboratorní testy.
- Historické záznamy o testovacím VPS zůstávají datované.

Sestavení nejde z Git checkoutu a nejde přes `docker cp`. Nejdřív `sudo ./scripts/init.sh` zkopíruje build context do `/docker-data/stacks/infrastructure-sjv/wmbusmeters`. Pak:

```bash
sudo ./scripts/build-wmbusmeters.sh
```

Skript ověří runtime context, načte `BASE_IMAGE` z jeho `pins` a sestavení předá pevné funkci `docker_build_wmbusmeters`. Ta interně provede:

```bash
docker build \
  --pull=false \
  --build-arg "BASE_IMAGE=${BASE_IMAGE}" \
  -t infrastructure-sjv/wmbusmeters:3.1.1-sontex868 \
  /docker-data/stacks/infrastructure-sjv/wmbusmeters
```

`BASE_IMAGE` musí být připnutý digest z `pins`. Build potřebuje síť kvůli stažení připnutých archivů a balíčků Debianu. AES klíč se při buildu nepředává. Po sestavení binárky `build.sh` vygeneruje `tests/generated_tests.xmq` jen z projektového driveru `sontex868` stejným příkazem jako upstream `drivers/Makefile` (`xmq select /driver/tests/test to-xmq`). Pak z kořene rozbaleného zdroje 3.1.1 spustí skutečné upstream skripty `tests/test_generated_tests.sh` a `tests/testit.sh`. K tomu nainstaluje sestavený `xmq` jako `./build/xmq`, protože to upstream runner vyžaduje. Tarballový `tests/generated_tests.xmq` zůstává nepoužitý: stále čeká stock `set_date` `2127-07-01`. Upstream `testit.sh` připraví simulační soubor `telegram=`, ověří automatické rozpoznání driveru, dekóduje telegram argumenty včetně `sontex868`, porovná JSON přes `jq` a porovná `--format=fields`. JSON čas `YYYY-MM-DDTHH:MM:SSZ` nahradí fixture `1111-11-11T11:11:11Z`. Živý `--format=fields` zapisuje čas `YYYY-MM-DD HH:MM:SS`; fixture i náhrada v `testit.sh` jsou `1111-11-11 11:11.11`. Neúspěch kteréhokoli testu driveru ukončí `testit.sh` i build nenulovým kódem. Dne 31. 12. 2026 `sudo ./scripts/build-wmbusmeters.sh` na aktuálním produkčním VPS sestavení dokončil včetně těchto upstream testů, po opravě závislosti Zlib a chyby SIGPIPE 141. Tento dokumentační zápis build nespouštěl.

## Ověření image na aktuálním produkčním VPS

Po úspěšném sestavení musí být v Debian prostředí, ve kterém se spouštějí skripty SJV, nainstalovaný hostitelský `jq`. Instalace nepatří na fyzický NixOS hostitel a `jq` není součástí runtime image wmbusmeters. `test-wmbusmeters.sh` balíček sám neinstaluje a při chybějícím `jq` skončí chybou:

```bash
sudo apt-get update
sudo apt-get install -y jq
sudo ./scripts/test-wmbusmeters.sh
```

Skript ověří existenci image, `--help`, `--version` s commitem `80ea82184569412d53060037ed8e9bd3af1b6b05`, dostupnost driveru `sontex868` a dekódování veřejného upstream telegramu. JSON výstup kontroluje hostitelský `jq`. Upstream 3.1.1 dokumentuje dekódování hex telegramu na příkazové řádce:

```text
wmbusmeters --format=json HEX MyHeatCoster sontex868 27282728 NOKEY
```

Jednorázový běh používá pevný image, `--rm`, `--network none`, `--read-only`, `--cap-drop ALL`, `no-new-privileges` a neprivilegovaného uživatele image. Nepřipojuje databázi, MQTT ani tajemství. Veřejný telegram zůstává bez AES klíče.

Očekávání pro veřejný telegram berou doložený kontrakt projektového driveru: `driver` = `sontex868`, `current_consumption_hca` = `119`, `set_date` = `01.07.`, `consumption_at_set_date_hca` = `102`, `set_year_code_counter` = `127`, 17 historických HCA hodnot `0` s daty `history_01_date` = `2019-06-01` až `history_17_date` = `2020-10-01`, a nepřítomnost `2127-07-01` i `2127-01-01`.

Pět skutečných SJV telegramů v repozitáři není. Jejich ověření zůstává NEOVĚŘENO a tento zápis je nevymýšlí. Klíč se později předá jen přes stdin, ne v příkazové řádce. Očekávané HCA hodnoty zůstávají ty z tabulky výše. Set day `E1 F1` má dát `01.01.`.

Výsledky se rozlišují:

1. sestavení image, včetně upstream testů driveru `sontex868` během buildu;
2. runtime smoke test image;
3. test ovladače na veřejném upstream telegramu;
4. ověření pěti skutečných SJV telegramů.

Bod 4 zůstává NEOVĚŘENO, dokud nebudou k dispozici skutečné vzorky. Dne 31. 12. 2026 bod 1 prošel. Bod 2 prošel (`--help`, `--version`, dostupnost driveru `sontex868`). Poslední doložený běh bodu 3 téhož dne veřejný upstream telegram úspěšně dekódoval a driver test skončil PASS. Historicky dřívější pokus téhož dne skončil na `set_date` s výstupem `BAD_RULE_SET_DAY(...)` místo očekávaného `01.07.`; ten pokus není aktuální výsledek posledního testu. Úplné dekódování 101 obsahových bajtů po úpravách driveru z 1. 1. 2027 tento úspěšný test neověřoval. Tento dokumentační zápis žádný z těchto běhů nespouštěl.

## Nasazení a spuštění služby

Sestavení image a jeho ověření službu nespouštějí. `compose/70-wmbusmeters.yml` službu jen definuje pod profilem `wmbusmeters`. `deploy.sh` image nestaví a wmbusmeters nespouští. Decode worker zůstává neimplementovaný a nenasazený. Image sestavený 31. 12. 2026 prošel samostatným testem veřejného upstream telegramu. Dekódovací provoz není nasazený a úplné dekódování 101 obsahových bajtů po úpravách z 1. 1. 2027 není ověřené, proto se služba nemá spouštět. Samotná image není funkční integrační pipeline.

## Regresní kontroly

Připravené kontroly jsou v `wmbusmeters/drivers/sontex868.xmq` a v `wmbusmeters/tests/sontex868-regression.md`. Tento zápis je nespouštěl.

Driver testy ověřují veřejný telegram, nulové historické hodnoty, data historie, identitu `27282728` a nově mapovaných 23 bajtů. Druhý test ověřuje `set_date = 01.01.` na odvozeném veřejném telegramu.

Očekávané hodnoty `21771942` jsou zapsané bez telegramových bajtů a bez AES klíče. Neúplný nebo neplatný telegram do upstream `testit.sh` nepatří, protože ten spouštěč očekává úspěšný JSON.

## Otevřené body

- Instalační skripty jsou ve zdrojích. Vlastní image sestavený 31. 12. 2026 ještě neobsahuje mapování zbývajících 23 bajtů.
- Poslední samostatný test 31. 12. 2026 veřejný upstream telegram úspěšně dekódoval a driver test skončil PASS, včetně `set_date` = `01.07.`. Historicky dřívější pokus téhož dne skončil na `BAD_RULE_SET_DAY(...)`; ten pokus není aktuální výsledek. Převod `01.01.` je ve zdroji připravený a v image po úpravách z 1. 1. 2027 zůstává neověřený.
- Před dalším během `test-wmbusmeters.sh` musí být v Debian prostředí skriptů SJV hostitelský `jq`: `sudo apt-get update` a `sudo apt-get install -y jq`. Skript `jq` sám neinstaluje.
- Lookup `SET_DAY` pokrývá jen kód roku 127. Jiné kódy roku nemají v driveru kalendářní datum.
- Telegramy pěti laboratorních vzorků SJV a bajty telegramů `3082` a `7447` nejsou v repozitáři.
- Úplnost dekódování 101 obsahových bajtů na sestaveném image zůstává NEOVĚŘENO, dokud neproběhne pozdější kontrola upraveného driveru.
- Bitový výklad příznaků chyb a stavu parametrů zůstává neověřený. Driver ukládá surové hodnoty.
- Chování neúplného nebo neplatného telegramu tento zápis nespouštěl.
- Decode worker není implementovaný.
- Migrace 0036 je ve zdrojovém kódu a izolovaně ověřená 30. 12. 2026. Poskytuje HCA úložiště, runtime writer dekódovaných Sontex telegramů však stále chybí. Izolované ověření není nasazení na živou databázi.
- `decoder_version` u odečtů zatím nevzniká, protože worker není.
- Driver se nevydává za plně ověřený.
