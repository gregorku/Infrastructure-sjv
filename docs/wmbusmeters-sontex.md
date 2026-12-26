# wmbusmeters 3.1.1 a driver sontex868

Laboratorní evidence z 26. 12. 2026. Tento zápis testy, Docker, PostgreSQL ani nasazení nespouštěl. Výsledky převzal z doloženého laboratorního běhu. Laboratorní test není provozní ověření, není nasazení a není dokončený decode worker.

Související: [data-ingestion.md](data-ingestion.md) · [project-state.md](project-state.md) · [implementation-status.md](implementation-status.md) · [operations.md](operations.md) · [data-contract.md](data-contract.md)

## Stav

| Položka | Stav 26. 12. 2026 |
| --- | --- |
| Základní wmbusmeters 3.1.1 | laboratorně ověřený v uvedeném rozsahu |
| Driver `sontex868` | laboratorně dekódoval pět vzorků. Vlastní úpravy ovladače jsou rozpracované. Ovladač není definitivně dokončený |
| Vlastní upravený image | **není hotový** |
| Runtime decode worker | **NEIMPLEMENTOVÁNO** |
| Dekódovací provoz | **NENASAZENO** |
| Cesta příjmu | `raw_telegrams` → `decode_queue`. `raw_telegram_daily` není zdroj `decode_queue` |

Schválený datový kontrakt R39 se tímto zápisem nemění. Původní telegramy včetně CRC zůstávají archivním a ingest podkladem. Retence se nemění: schválené pravidlo je poslední platný telegram měřidla a dne, 36 měsíců, původní bajty včetně CRC.

## Verze a prostředí

- Verze: wmbusmeters **3.1.1**.
- Oficiální Docker image použitý jen jako laboratorní reference: `wmbusmeters/wmbusmeters:release-3.1.1`.
- Ověřený digest oficiálního image: `sha256:bc36af48c90c2823d66faa09637343bd0a39947efa0dfd6ab4b098424c3c633d`.
- Oficiální image má lokálně ověřenou architekturu `linux/amd64`.
- Zdrojový Debian tarball 3.1.1 byl sestavený i samostatně.
- Systémová verze Debianu **1.20.0** zůstala nedotčená.
- Vlastní úpravy se dělají ve zdrojovém kódu v testovacím Docker kontejneru, v pracovní kopii `/work`. `/source` je read-only. `/output` obsahuje sestavené výstupy.
- Výsledný vlastní upravený image zatím není hotový. Oficiální nezměněný image není cílový image upraveného ovladače.
- Digest vlastního image se neuvádí, protože vlastní image nebyl sestavený ani ověřený.
- `WMBUSMETERS_VERSION=3.1.1` v `.env.example` je pin verze. Není to image digest.

Budoucí decode worker má volat připnutý wmbusmeters jako podproces. Tento laboratorní záznam worker neimplementuje.

## CRC

- Ověřeno bylo **11** vzorků.
- **11/11** se úspěšně trimovalo formátem CRC A.
- **0/11** použilo formát CRC B.
- Sontex rámce: **217 bajtů → 191 bajtů**.
- Apator rámce: **127 bajtů → 111 bajtů**.
- Délkový bajt normalizovaného rámce odpovídá výsledné délce.
- Původní rámce s CRC musí zůstat zachované pro archivaci a ingest. Normalizace je oddělený interní krok. `raw_telegrams.canonical_frame` je kanonická podoba po CRC. Původní bajty zůstávají na `ingest_receipts.original_frame` a v denním keeperu.

## Sontex

Driver: `sontex868`.

V pěti testovaných telegramových vzorcích byly identifikovány tři měřiče:

- `21771943`
- `21771944`
- `21771961`

Všech pět vzorků se úspěšně dekódovalo.

Profil v těchto vzorcích:

- `base_date = 2025-07-01`
- `base_hca = 0`
- 17 měsíčních hodnot od `2025-08-01` do `2026-12-01`

| Vzorek | Aktuální HCA | Historie |
| --- | --- | --- |
| `21771943` LilyGO | `current HCA 0` | samé nuly |
| `21771943` SX1276 | `current HCA 0` | samé nuly |
| `21771944` LilyGO | `current HCA 3`, set-date HCA `2` | leden 2026 = `2`; únor–prosinec 2026 = `3`; ostatní měsíce `0` |
| `21771961` LilyGO | `current HCA 0` | samé nuly |
| `21771961` SX1276 | `current HCA 0` | samé nuly |

Uživatel potvrdil, že měřidlo `21771944` mělo malou spotřebu a hodnota `3` je správná.

U dvou měřidel `21771943` a `21771961` se shodují HCA a historické hodnoty mezi přijímači LilyGO a SX1276. Teploty a časy se mírně liší, protože telegramy byly zachycené v různých časech.

Tento test ověřuje jen uvedené vzorky, driver a profil. Není ověřením všech modelů Sontex ani všech možných profilů.

## Částečné dekódování

wmbusmeters hlásí `telegram only partially decoded (78 of 101 bytes)`.

Poměr **78/101** se vztahuje na obsahové bajty označené parserem. Není to délka celého telegramu.

Diagnostic analysis ukázala rozpoznání `CompactProfileWithRegister` od byte `059`, délku 53 bajtů a dekódované profilové hodnoty.

Zbývajících **23** obsahových bajtů zahrnuje výrobní / manufacturer-specific a tarifní metadata. Zatím není doložené, že jde o chybějící HCA odečty.

Varování o částečném dekódování samo o sobě není důkaz chybného odečtu.

## Datum a roční čítač HCA

### Set day, pole `426C`

Význam pole `426C` je dokumentačně ověřený. Převod na zobrazovaný výstup `01.01.` v driveru `sontex868` ještě není dokončený.

- Výrobce Sontex ve specifikaci *M-Bus Frames 565-566-868*, verze V1.1.0, revize 21. 1. 2016, označuje pole `42,6C` jako `Set day`.
- Pole má datový typ G a délku 16 bitů.
- Normativní rozložení typu G je podle EN 13757-3:2018, příloha A, tabulka A.6:
  - bity 0–4: den,
  - bity 8–11: měsíc,
  - bity 5–7 a 12–15: rok.
- Hodnota roku 127 znamená `every year`, tedy každý rok, bez konkrétního roku.

Výpočet skutečného vzorku:

- DIF/VIF: `42 6C`
- původní bajty hodnoty: `E1 F1`
- little-endian hodnota: `0xF1E1`
- desetinná hodnota: `61921`
- dekódovaný den: `1`
- dekódovaný měsíc: `1`
- dekódovaný rok: `127` = každý rok

Správný význam pole je `01.01.` – každý rok, bez konkrétního roku.

Hodnota `2127-01-01` byla chybnou interpretací roku 127 jako konkrétního roku. Nesmí se ukládat ani prezentovat jako skutečný rok měření.

Měřidlo fyzicky zobrazuje `01.01` bez roku. Rok období se určí jen z kontextu profilu a ověřených historických záznamů.

Zdroje:

1. Sontex, *M-Bus Frames 565-566-868*, V1.1.0, revize 20160121, strana 17 – definice `Set day`, `42,6C`, typ G, 16 bitů.
   https://www.neovac.ch/products/product-40435.pdf#page=17
2. EN 13757-3:2018, příloha A, tabulka A.6 – definice typu G a zvláštní význam roku 127 (`every year`).

### Diagnostické ověření 26. 12. 2026

Dne 26. 12. 2026 byla provedena samostatná laboratorní diagnostika:

- Skryté pomocné pole `set_date_raw` používá `Dimensionless`, `vif_scaling=None`, `dif_signedness=Unsigned` a matcher `difvifkey=426C`.
- Diagnosticky zpřístupněná hodnota byla `61921`.
- Současně zůstala zachována textová hodnota `set_date=E1F1`.
- Hodnoty aktuálního HCA a všech 17 historických hodnot zůstaly beze změny.
- Po diagnostice bylo `attributes=HIDE` obnoveno.
- Obnovení pracovního `generated_database.cc` bylo ověřeno pomocí `cmp`.
- Původní laboratorní binárka `wmbusmeters-sontex-profile-setdate-raw` zůstala nedotčená. SHA256: `fbb95950f77660b6bb5656c04d6ba78fc40aee455e614f3ccc71ad45e6055b7c`.

Tento dokumentační zápis diagnostiku znovu nespouštěl. Význam hodnoty `426C` je dokumentačně ověřený. Implementace převodu na zobrazovaný výstup `01.01.` v driveru ještě není dokončená.

### Roční čítač HCA

- Uživatel uvádí roční reset HCA k 1. lednu a přepsání posledního měření. Definitivní provozní potvrzení očekávaného resetu je plánované po telegramu **1. 1. 2027**.
- Význam `Set day = 01.01. každý rok` sám o sobě není důkazem chování ročního čítače HCA.
- `current_consumption_hca` je roční čítač. Není to nepřetržitý monotónní total.
- Historická měření se musí uchovávat samostatně. Nelze spoléhat na to, že je měřidlo uchová po dalším resetu.

Databáze má ukládat hodnoty tak, jak je měřidlo skutečně vysílá. Roční cyklus HCA zůstává budoucí aplikační logika.

## Bezpečnost AES

- AES klíče se nikdy neukládají do Git, dokumentace, Compose, `.env`, argumentů příkazové řádky, logů ani firmwaru.
- Klíče se zadávají jen interaktivně (`getpass`) a do procesu se předávají v paměti přes stdin.
- Telegramy ani klíče se nevypisují do běžných logů.
- ESP32 zůstává bez AES klíčů a bez dešifrování.
- Decode worker, až vznikne, dešifruje klíč z `meters.aes_key_enc` přes `sjv_keys.decrypt_meter_key` jen ve vlastní paměti.

## Požadované budoucí úpravy driveru sontex868

1. Zachovat spolehlivé dekódování aktuálního HCA.
2. Správně rozpoznat a zpřístupnit všech 17 měsíčních profilových hodnot.
3. Ověřit mapování `base_date` a jednotlivých profilových slotů podle specifikace Sontex.
4. Implementovat převod typu G pro pole `426C`. Výstup musí být `01.01.` bez vymyšleného roku. Přidat regresní test se vstupem `E1 F1`. Zachovat surovou diagnostickou hodnotu a skrytí pomocného pole. Ověřit, že změna neovlivní aktuální HCA ani historický profil.
5. Prověřit zbývajících 23 obsahových bajtů a zdokumentovat, která pole jsou relevantní, nepodporovaná nebo pouze metadata.
6. Zachovat nulové hodnoty jako platná měření.
7. Zachovat správné oddělení aktuálního ročního HCA čítače a historických hodnot.
8. Doplnit regresní vzorky a testy pro uvedených pět Sontex telegramů, až bude probíhat samostatná implementační etapa.
9. Každou změnu ovladače verzovat tak, aby šlo uložit `decoder_version` u vzniklých odečtů.

Výsledky v tomto dokumentu jsou laboratorní testy. Ovladač `sontex868` ještě není definitivně dokončený.

## Compose příprava

`compose.yml` includuje `compose/70-wmbusmeters.yml`. Include nespouští službu a není decode worker.

Fragment nepřidává běžící službu, protože vlastní upravený image ještě neexistuje a v repozitáři není Dockerfile ani build context tohoto image. Oficiální image `wmbusmeters/wmbusmeters:release-3.1.1` se za budoucí upravený image nevydává. `deploy.sh` žádnou wmbusmeters službu nespouští.

Až vlastní image vznikne, služba má zůstat volitelná, bez publikovaného portu, mimo start seznam `deploy.sh` a bez závislosti na MQTT nebo PostgreSQL, pokud ji samostatný dekódovací nástroj nepotřebuje. Runtime decode worker tímto fragmentem nevzniká.
