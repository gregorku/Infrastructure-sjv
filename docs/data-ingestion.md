# Příjem dat

PostgreSQL je jediný dlouhodobý zdroj pravdy pro data SJV (rozhodnutí 15–30, R31, **R39** a **R45** v [decisions.md](decisions.md)). Data MUST zůstat dlouhodobě použitelná nezávisle na konkrétním zařízení, transportu, backendu nebo UI. Změna příjmu či zobrazení MUST NOT zničit již uložená data. **Trvalá reference polí, wire a transportu:** [data-contract.md](data-contract.md). Každý vstup skončí v modelu z [database-design.md](database-design.md). Adaptér výrobce data jen převede na interní kontrakt. Tabulka odečtů pro ACRIOS ani pro jiný transport nevzniká.

ACRIOS je podporovaný integrační partner. Konkrétní model, revize hardwaru a transport nejsou vybrané. Návrh nepředpokládá, že všechny modely ACRIOS umí stejné formáty nebo protokoly. Dokud to neověří PoC ([implementation-plan.md](implementation-plan.md)), platí pro ACRIOS jen pravidla společná všem zdrojům.

Sběrná zařízení navazují spojení směrem k VPS. Výjimka je dotaz na cizí API, který navazuje server. Návrh počítá s mobilním CGNAT a nepředpokládá veřejnou IP zařízení. WireGuard pro příjem odečtů potřeba není.

Tabulky jsou v [database-design.md](database-design.md), firmware vlastního ESP v [firmware-design.md](firmware-design.md), bezpečnost příjmu v [security.md](security.md).

**Aktuální práce** probíhá na produkčním VPS. Hostname `sjv-monitoring` sám o sobě prostředí neurčuje. **Aktuální Alembic head zdrojového checkoutu:** `0043_decode_d5_allowlist`. Řetěz `0001`–`0043` je lineární. Migrace 0042 a 0043 jsou ve zdrojovém kódu · **IMPLEMENTOVÁNO · NEOVĚŘENO**. Dne 30. 12. 2026 úspěšně proběhl izolovaný integrační testovací běh až do 0039 · **IMPLEMENTOVÁNO · IZOLOVANĚ OVĚŘENO**. Historický izolovaný běh 29. 12. 2026 patřil tehdejšímu headu 0036. Izolované ověření není nasazení na živou databázi a nedokládá head 0043. **Alembic head produkční databáze je NEOVĚŘENO.** SQL kontrola 31. 12. 2026 doložila 2 699 uložených telegramů z 90 různých měřidel a head tím nedoložila. **Historický poslední doložený stav živé testovací DB** `sjv` je `0034_provision_role` · ověřeno 28. 12. 2026; tento údaj se na produkční databázi nepřenáší. Migrace 0035–0043 na produkční databázi jako aplikované doložené nejsou. Migrace 0034 je historicky provozně aplikovaná pouze na testovací DB, nikoli automaticky na produkci. Historické izolované ověření `0032_building_entrances` zůstává datované 22. 12. 2026. Historická provozní migrace živé testovací DB na `0033_meter_registry_api` zůstává datovaná 26. 12. 2026. Historický head a izolované testy 19. 12. 2026 patřily `0031_ingest_rejections_mqtt_delivery`. Migrace 0034 nedokončuje celý sběrný řetězec. Migrace 0031 přidává unikátní MQTT `detail.delivery_sha256` na `ingest_rejections` a zůstává historicky ověřená na tehdejším headu. HTTPS API, decode worker a dekodér v provozu stále nejsou. Writer E2.3 je knihovní vrstva; izolované `mqtt_rejection_tests.py` 19. 12. 2026 prošly na headu 0031. MQTT collector E2.4.2-B/C je **IMPLEMENTOVÁNO**. Izolovaný `isolated-mqtt-collector-test.sh` 19. 12. 2026: P1–P10 PASS, R7 PASS, P10 souběh PASS. První běh skončil během migrace 0007; to zůstává historií. `compose.yml` collector includuje. Include neznamená spuštění. `deploy.sh` collector nespouští. Historický stav k 22. 12. 2026 byl **NENASAZENO · PROVOZNĚ NEOVĚŘENO**. Dne 28. 12. 2026 byl collector na historickém testovacím VPS po nasazení `COLLECTOR_QUEUE_SIZE=64` ověřen jako `running`, `healthy`, `Restarts=0`. Dne 31. 12. 2026 na produkčním VPS collector zpracoval zprávy z `esp32-test`, dokončil databázové transakce TX1 a TX2 a publikoval Application ACK · **PROVOZNĚ OVĚŘENO**. SQL kontrola doložila 2 699 uložených telegramů z 90 různých měřidel. Aktuální stav běžícího collectoru zůstává samostatně ověřitelný stav. Výchozí počet workerů zůstává 2. E3 Application ACK publish je IMPLEMENTOVÁNO · IZOLOVANĚ OVĚŘENO 20. 12. 2026 a 31. 12. 2026 provozně ověřené na produkčním VPS. Kompletní dekódování telegramů zůstává neimplementované. Implementovaná cesta končí `raw_telegrams` → `decode_queue`. Collector nezapisuje `device_boots`. Fragment bez prokázaného `message_ref` umí databáze uložit jako novou sadu `isolated` a trigger odmítne změnu jejího stavu. `repeat` a `conflict` pustí jen sada, která je v tom okamžiku `collecting`. Skládání, spojení podle `group_key` a záznam doručení po `timed_out` tato etapa nezavádí. Schéma pro ten záznam dál není určené. `device_events.partition_month` je měsíc `received_at` v UTC.

## Platný odečet, denní uzávěrka a převzatá hodnota (R39)

Tato pravidla doplňují existující ingest kontrakt; nemění wire formát ESP. Schema denní historie/fronty/keepra je v migracích 0008–0010; close worker = M3.

1. Do spotřeby a denní historie vstupuje jen **platný** kumulativní odečet. Neplatný / invalid telegram MUST NOT přepsat **poslední platnou hodnotu**.
2. Pro web: jedna hodnota na měřidlo a kalendářní den (`Europe/Prague`) = poslední platná hodnota toho dne; **bez** hodinové historie.
3. Den bez nového platného odečtu: zapsat **hodnotu převzatou** z poslední známé platné hodnoty. Nulu jako náhradu chybějícího odečtu **nezapisovat**.
4. V dokumentaci i datech rozlišovat:
   - **poslední platná hodnota** (stav měřidla platný pro spotřebu),
   - **nově přijatý odečet** (vznikl z doručených dat daného dne),
   - **hodnota převzatá z předchozího dne** (carry-forward; jiný původ/kvalita než nový odečet).
5. Spotřeba z denních hodnot MUST respektovat skutečné stavy měřidla (žádné falešné skoky; výměny dle R31).
6. Historické denní počítání spotřeby vody se zakládá až pro rok 2027. Zpětná denní historie za roky 2023–2026 se nevytváří. `initial_value = 0` u první historické instalace Apator (`2023-01-01`) zůstává údajem instalace a není příkazem k vytvoření zpětné denní historie.
7. První historická instalace Sontex 868 (`2018-01-01`) má `initial_value = NULL`. NULL znamená nedoložený stav při montáži a nesmí být nahrazen nulou. Profil Sontex 48–65 do denní historie nevstupuje.

**Stav (22. 12. 2026):** `meter_daily_values` + fronta + `sjv_close_meter_day` / consumer jsou v migracích 0008–0011 (M1–M3). Historické izolované schema testy včetně M3 19. 12. 2026 prošly na headu 0031. Writer reading→enqueue a provozní scheduler **nejsou**. Runtime zápis `meter_readings` chybí. Pravidla R39: [database-design.md](database-design.md), [decisions.md](decisions.md).

### Původní wM-Bus telegramy (R39 vs současný kontrakt)

- Původní bajty povolených telegramů včetně CRC zůstávají v `ingest_payload_items.original` / `frame_original`, v `ingest_receipts.original_frame` a v denním keeperu `raw_telegram_daily.original_frame`. U čisté povolené MQTT dávky zůstávají i v `ingest_payloads.payload`. U smíšené MQTT dávky `ingest_payloads.payload` uchovává bezpečnou obálku jen s povolenými položkami. `raw_telegrams.canonical_frame` je kanonická podoba po CRC, bez CRC bloků.
- `raw_telegrams` drží unikátní telegramy pro dekódování a deduplikaci v okně. Denní historie R39 je `raw_telegram_daily`: poslední platný telegram měřidla a pražského dne, retence 36 měsíců, bez carry-forward.
- `raw_telegram_daily` není zdroj `decode_queue`. Každý `pending` telegram má vlastní řádek fronty.
- SQL retence unikátů `raw_telegrams` zůstává 24 měsíců. To je provozní vrstva, ne denní 36měsíční keeper.

## Vstupní zdroje

| Zdroj | Transport | Co je známé | Kam patří odečet |
| --- | --- | --- | --- |
| ACRIOS MQTT | MQTT/TLS | model a topics až po PoC | `radio`, pokud payload obsahuje rámec; jinak `vendor:acrios` |
| ACRIOS UDP/DTLS | UDP | až PoC, včetně toho, jestli daný model DTLS má | podle skutečného payloadu, stejně jako u MQTT |
| ACRIOS HTTPS | HTTPS | až PoC | podle skutečného payloadu |
| ACRIOS Platform API | odchozí HTTPS serveru | až PoC. Přímé připojení bez platformy je samostatná otázka PoC | podle toho, co API vrací |
| vlastní ESP32/LILYGO | MQTT/TLS; HTTPS jen jako samostatná varianta | tento dokument | `radio` |
| jiný budoucí koncentrátor | podle svého adaptéru | stejná pravidla, vlastní kód `vendor:<kód>` jen pro data bez rámce | `radio` nebo `vendor:<kód>` |
| ruční import CSV nebo jiného podporovaného souboru | `file_import` | konkrétní rozložení souboru až s adaptérem | stream `import` |

Jeden kus hardwaru může mít víc transportů. Schopnosti se zapisují do `device_capabilities` podle zjištění. Z názvu výrobce se neodvozují.

Aktuální ESP32 receiver používá MQTT/TLS. Ethernet a LTE jsou dvě přístupové cesty ke stejnému MQTT ingest rozhraní a nemění `msg_key_namespace`. HTTPS není transparentní záložní transport při výpadku MQTT. Případný HTTPS ingest je samostatná transportní varianta s vlastním namespace a identitou zpráv podle pravidel výše a rozhodnutí R29.

## Čtyři vrstvy

### A. Původní přijatá data

`ingest_payloads` ukládá obálku v bajtech, které se skutečně uchovávají: u MQTT dávky se samými povolenými položkami původní přijaté bajty, u smíšené MQTT dávky bezpečnou obálku jen s položkami, které vstoupily do TX1, dále UDP datagram, tělo HTTPS, soubor CSV, tělo odpovědi API, jeden fragment. U každého záznamu je koncový bod, transport, čas příjmu, hash, velikost a `device_id`, pokud už je z autentizace známé. Metadata vedle bajtů jsou jen netajné údaje (topic, jméno souboru, identifikátor stránky API).

U povolených telegramů se rámec včetně CRC nepřekóduje a neořezává. Zachování původního rámce telegramu není totéž jako zachování původního formátování celého JSON payloadu. Kanonický rámec a dekódované hodnoty jsou další vrstva a obálku nenahrazují. Původní nefiltrované MQTT tělo smíšené dávky se po filtraci neuchovává. Izolované a nepovolené položky se nesmějí uložit ani skrytě v `ingest_payloads.payload`. U smíšené dávky se ukládá bezpečný payload jen z povolených položek. R7 a R45 mají přednost před požadavkem na uchování celé transportní obálky. `payload_sha256` a `size_bytes` se počítají ze skutečně uložených bajtů.

Když zdroj pošle jen dekódovanou hodnotu, uloží se její JSON, CSV nebo jiný skutečný payload. Řádek v `raw_telegrams` nevznikne.

Tělo nad `max_payload_bytes` se celé neukládá. V `ingest_rejections` zůstane důvod, transport, velikost a identifikátor volajícího. Do zpracování zpráva nevstoupí. Jinak by šlo zaplnit disk samotnými odmítnutími. `max_payload_bytes = NULL` a `max_batch_items = NULL` znamenají bez limitu. Kladná hodnota je aktivní limit. Velikost se měří z původních MQTT bytes, počet položek z `items` po bezpečném parsování. Překročení je `payload_too_large` před TX1. Nula ani záporná hodnota nejsou bez limitu; schéma pro ně nemá CHECK a knihovna je neinterpretuje.

### B. Evidence příjmu

Každý přijatý vstup má dohledatelný záznam.

- Položka, kterou adaptér oddělil (telegram, dekódovaná hodnota, řádek importu, heartbeat, událost), má řádek v `ingest_receipts`.
- Obálka, ze které položka nevznikla (autentizace, velikost, nečitelný formát, neúplné fragmenty), má řádek v `ingest_rejections`.
- Od migrace `0031` databáze drží částečný unikátní index pro MQTT řádky s `detail.delivery_sha256` (64 malých hex znaků SHA-256). Hash je SHA-256 přesného MQTT topicu, oddělovače a původních bajtů payloadu; payload se kvůli tomuto indexu do DB znovu neukládá. Historické MQTT řádky bez hashe index nepokrývá a 0031 je nemění. Stav indexu: **HOTOVO · OVĚŘENO IZOLOVANÝMI TESTY**.
- E2.3 writer `sjv_ingest.mqtt_rejection.write_mqtt_rejection` spočítá `delivery_sha256 = SHA-256(UTF-8(topic) \|\| 0x00 \|\| raw_payload_bytes)` jako 64 malých hex znaků, vezme `pg_advisory_xact_lock` v namespace `sjv.mqtt_rejection.v1|`, najde stejný hash v aktuálním a předchozím UTC měsíci a jinak vloží řádek `transport = mqtt`. Stejná ochrana platí i při NULL FK. `partition_month` je UTC měsíc `received_at`. `payload_id`, `payload_partition_month` a `fragment_set_id` zůstávají NULL. `device_id`, `ingest_source_id` a `endpoint_id` se vyplní jen když je vazba k odmítnuté dodávce jednoznačná; jinak zůstanou NULL a rejection se přesto zapíše. Identita se nebere z JSON payloadu. Topic cizího zařízení se nepoužije jako FK. `detail` nese jen `delivery_sha256`, `size_bytes`, `device_code` a `endpoint_code` a vždy obsahuje platný hash. Writer partition nezakládá. Chybějící partition, chyba lookupu, INSERTu i COMMITu operaci shodí. SQLSTATE `23505` je úspěch jen tehdy, když odpovídající rejection po chybě skutečně existuje. Pokud nelze spočítat hash, určit povolený důvod, nebo je limit 0 či záporný, zápis se neprovede a operace selže. Isolated testy těchto fail-closed cest, UTC hranice měsíce, unmatched `23505`, identity FK a TX2 `duplicate_delivery`/`too_old` jsou v `mqtt_rejection_tests.py` jako `sjv_collector`. 19. 12. 2026 prošly v úspěšném `isolated-schema-test.sh`. Historický isolated běh skončil chybou `pg_sequences.is_called`. E2.3.9 čte `last_value` a `is_called` přímo ze sekvence `ingest_rejections`.
- Opakované doručení prokázané položky `(ingest_source_id, msg_key_namespace, msg_key, item_index)` má další příjem `duplicate_delivery`. Nový odečet nevznikne. Ostatní položky téže zprávy se tím nepřeskakují. Stejný hash těla bez prokázaného identifikátoru tento stav není.

Příjem nese autentizované `device_id`, transport, `msg_key`, identifikátor zprávy zdroje, pokud ho poslal, `server_received_at`, odhad času zachycení a jeho nejistotu, stav a vazbu na payload. U rámce i vazbu na `raw_telegrams`. Pořadí fragmentů je na `ingest_fragments`, ne na odečtu.

`device_id` se z těla zprávy nebere. Tělo může nést externí identifikátor, který se mapuje přes `device_external_ids` jen když už k zařízení patří. Neznámý identifikátor zařízení nezaloží.

### C. Normalizovaná data

Dekódovaný odečet je řádek `meter_readings`. Nese měřidlo, veličinu, hodnotu, jednotku, čas měření, stream, způsob získání (`source_kind`, adaptér a jeho verze, u rádia i dekodér a normalizátor), kvalitu a vazbu na telegram nebo pozorování.

`reading_kind` je `cumulative`, `interval` nebo `event`. Do spotřeby a do aktuálního stavu podle R15 vstupuje jen kumulativní primární hodnota. Interval a událost se jako další stav téhož počítadla nepočítají.

### D. Historie a provozní evidence

Historie přežije výměnu SIM, firmware i koncentrátoru, protože visí na neměnném `devices.id` a na měřidle:

- externí identifikátory a firmware (`device_external_ids`, `device_firmware_history`),
- umístění zařízení (`device_placements`),
- instalace měřidla (`meter_installations`) a servisní výměna, která dvě instalace spojí (`meter_replacement_events`). Označení a pořadí měřicí pozice patří instalaci. Fyzické umístění zůstává v `location`. Výměna přebírá označení měřicí pozice a historická instalace uchovává své původní označení. Pokud původní instalace nemá `display_name` nebo `display_order`, výměna vyžaduje explicitní doplnění obou hodnot a historický řádek nemění. Ukončení instalace, výměna ani trvalé vyřazení historickou instalaci, odečty, provenienci ani denní hodnoty nemažou a nepřiřazují historii původního měřidla novému měřidlu. Běžná výměna nemění stav fyzického měřidla na `retired` ([decisions.md](decisions.md#doplnění-28-12-2026-ukončení-instalací-výměna-měřidel-a-zachování-historických-dat)),
- ověření, kalibrace a kontroly fyzického měřidla (`meter_verifications`). Na nové měřidlo se při výměně nekopírují,
- přiřazení streamu k měřidlu (`meter_source_assignments`),
- opravy odečtů (nový řádek a `audit_logs`),
- zpracování a odmítnutí po dobu retence (`ingest_receipts`, `ingest_rejections`).

Měřidlo nemá cizí klíč na koncentrátor. Kdo telegram zachytil, je na příjmech a v `capture_device_ids`.

## Interní kontrakt

Adaptér smí předat dál jen tuto položku. Zápis do `meter_readings`, `raw_telegrams` a deduplikačních klíčů dělá společný postup, stejný pro všechny zdroje.

| Pole | Pravidlo |
| --- | --- |
| endpoint | koncový bod, který data přijal |
| device_id | z autentizace, nebo z už uloženého externího identifikátoru u záznamu z platformy |
| message_kind | `raw_wmbus`, `decoded`, `telemetry`, `event`, `heartbeat`, `import_row` |
| msg_key | idempotence doručení, viz [Identita zprávy](#identita-zprávy) |
| external_message_id | identifikátor výrobce, jen když v datech je |
| capture | jen časové údaje, které zdroj skutečně poslal |
| frame | jen skutečný wM-Bus rámec |
| decoded | hodnoty včetně veličiny, jednotky a druhu `cumulative`, `interval` nebo `event` |
| fragment | identifikace celé zprávy, pořadí a počet nebo příznak konce, jen když to zdroj označil. Text identifikátoru sám sadu nespojí |
| payload_id | nezměněná obálka |
| adapter, adapter_version | verze, která položku oddělila |

Heartbeat, událost a telemetrie nevytvářejí odečet. Telemetrie končí v `device_telemetry`, ne v `meter_readings`. `import_row` vytvoří odečet se `source_kind = import` až po validaci řádku. Neplatný řádek je příjem `invalid` a původní text řádku zůstane v payloadu.

## Dva druhy dat

| Druh | Obsah | Typický zdroj | Stream | Cesta v systému |
| --- | --- | --- | --- | --- |
| `raw` | skutečný wM-Bus rámec | vlastní ESP, kterýkoli koncentrátor, který rámec předá | `radio` | `ingest_payloads` → `ingest_receipts` → `raw_telegrams` → dekódování → `meter_readings` |
| `decoded` | hodnoty, které už dekódoval zdroj | koncentrátor nebo API bez rámce, import souboru | `vendor:<kód>` nebo `import` | `ingest_payloads` → `decoded_observations` → `meter_readings` |
| `telemetry` | normalizované provozní hodnoty zařízení | vlastní zařízení | `device` | `ingest_payloads` → `ingest_payload_items` → `ingest_receipts` → `device_telemetry` |

Podpora koncentrátorů, které posílají jen dekódované hodnoty:

- druh zprávy `decoded` v transportech, které ho nesou (u vlastního ESP topic `readings` a `POST /api/v1/ingest/readings`; u ACRIOS až cesta, kterou ukáže PoC),
- tabulka `decoded_observations` a mapování identifikátorů (`meter_external_ids`),
- stejná idempotence doručení jako u rámců a korelace popsaná níže,
- adaptér pro každého partnera. Adaptér ACRIOS vznikne až po PoC. Jiný výrobce dostane vlastní adaptér a stejné tabulky.

Co z dekódovaných dat zjistit nejde, popisuje část [Omezení dekódovaných dat](#omezení-dekódovaných-dat).

## Identita zprávy

Čtyři věci se nesmí používat jedna místo druhé:

| Věc | Čím se pozná | Co z ní neplyne |
| --- | --- | --- |
| identifikátor zprávy | `msg_key`, jen když je prokázaný | hash těla identifikátor není |
| hash obsahu | `content_hash` = `sha256` kanonického těla | stejný hash není stejná zpráva ani důvod ke sloučení |
| identita položky | prokázaná zpráva plus `item_index`. Bez ní je to `id` pozorování nebo příjmu | čas ani hodnota |
| identita doručení | `ingest_receipts.id` v měsíci `server_received_at` | každé přijetí je nové doručení, i když je obsah stejný |

- `device_id` se vždy bere z autentizace (MQTT účet, API token, klientský certifikát nebo PSK), nikdy z těla zprávy. U Platform API je autentizovaný koncový bod a koncentrátor uvnitř odpovědi se přiřadí jen přes už uložené `device_external_ids`.
- Prokázaný `msg_key` se ukládá po položkách do `ingest_message_keys` s `PRIMARY KEY (ingest_source_id, msg_key_namespace, msg_key, item_index)`:
  - **vlastní ESP:** kanonický `<instance_id>-<boot_counter>-<seq>` identifikuje položku fronty, ne fyzické měřidlo. Schválená důkazní báze je `proof_basis = esp_queue_v1` ([R37](decisions.md)). Pro tuto bázi je R20 `item_index` vždy 0; TX1 `ingest_payload_items.item_index` zůstává pořadím v obálce (R35). Ethernet a LTE sdílejí namespace `mqtt` (R29).
    - `instance_id` je 16 lowercase hex znaků (64 bitů NVS). Vzniká **pouze** při autorizovaném factory provisioningu P0–P11 ([R37-O3](decisions.md)). Vymazání NVS/flash u již provisionovaného zařízení **MUST NOT** automaticky vytvořit novou identitu. Při `provisioned_once=1` a chybějící nebo poškozené NVS identitě nastává `IDENTITY_LOST` / `UNSAFE`. Rotace identity A→B je samostatný proces dle R37-O3 (drain / L1–L5) a vyžaduje **výslovné schválení administrátorem** vázané na `D`/`A`/`B`/`rotation_id` (O3 §3a); požadavek zařízení ani VPS auto-schválení nestačí. Persistence/API/literály schválení zůstávají otevřené pod [R37-O4](decisions.md).
    - `boot_counter` je monotónní uint32 v NVS se stavovým modelem rezervace dle R37 §5 a obnovou dle [R37-O3](decisions.md) (kontrakt; HW brown-out testy otevřené).
    - `seq` je uint32 ve `msg_key` (rozsah `0` … `UINT32_MAX`) přidělovaný v RAM od nuly v každé boot epoše. Durable commit a pořadí vůči LittleFS, mezery po chybě sync, `seq_exhausted` po `UINT32_MAX` a zákaz wrapu ve stejné epoše jsou v [R37-O2](decisions.md).
    - `proof_basis` nastavuje jen důvěryhodný collector po P1–P7 ([R37](decisions.md) §3 a §6; produkční cesta [R37-O4](decisions.md) / O4-B): uplinková `instance_id = V` musí být aktivní `esp_instance` právě autentizovaného `devices.id = D`, nebo úspěšná první registrace volné `V` u `D` bez aktivní instance přes `sjv_esp_instance_register_free` (hardcoded `origin = collector`, [U3](decisions.md); není admin schválení rotace). Má-li `D` aktivní `A` a uplink nese `B ≠ A`, `proof_basis` MUST zůstat NULL (bez auto-rotace; rotace jen po admin schválení O3 §3a). `identifier_proven` samo o sobě klíč nezakládá. Obecná knihovní `accept()` MUST vždy ukládat `proof_basis` NULL; produkční ESP MQTT MUST použít `trusted_esp_accept` a v jedné TX1 uložit konečnou bázi `esp_queue_v1` nebo NULL. DB pojistka P4 je BEFORE INSERT trigger + `sjv_esp_p4_assert` (O4-B v migraci `0006`). P2 topic ACL ověřuje collector, ne databáze. Library: `sjv_ingest.trusted_esp` (TX1), `sjv_ingest.wire_esp` (telegrams JSON), `sjv_ingest.auth_resolve` (topic + DB identity). MQTT collector / Mosquitto runtime zatím není.
  - **koncentrátor včetně ACRIOS:** jen identifikátor, u kterého PoC prokáže, že se během 60 dní neopakuje. Formát se dopředu nepředepisuje. Když ho data nemají, `msg_key` zůstane NULL a klíč se nevloží. R37 ACRIOS bázi neschvaluje.
- `sha256` kanonického těla se do `msg_key` neukládá. Stejný obsah může patřit dvěma zprávám a jeden payload může přijít znovu. Bez prokázaného identifikátoru se uloží obě doručení, obě pozorování a stav `uncertain`. Odečet z druhého automaticky nevznikne.
- **MQTT a HTTPS.** `msg_key_scope` je výchozí `transport`, takže `msg_key_namespace` je `mqtt` nebo `https`. Stejný text `msg_key` na obou transportech jsou dvě doručení. Když je navíc stejný `content_hash`, pozdější příjem dostane `id_collision`. Pozorování se nesmaže, `delivery_count` se mezi transporty nesčítá a stav se nehlásí jako `duplicate`. Rádiový rámec s důvěryhodnou kotvou dál smí projít oknem `telegram_dedup_keys`. To je shoda rámce, ne shoda textu `msg_key`.
- `msg_key_scope = device` se nastaví jen tehdy, když kontrakt zdroje jeden prostor napříč transporty prokáže. Firmware ESP to pro MQTT a HTTPS neprokazuje. Popisuje stejný `msg_key` při opakovaném odeslání záznamu fronty, ne společný prostor dvou transportů.
- **Složená zpráva z fragmentů** dostane `msg_key` až ze prokázaného `message_ref`. Hash složeného těla identifikátor není.

## Časový model

### Pole zprávy z ESP

Údaje o zachycení se uloží do fronty při příjmu z rádia a **při opakovaném odeslání se nemění**:

| Pole | Kde | Význam |
| --- | --- | --- |
| `rx.instance` | položka | `instance_id` v okamžiku zachycení |
| `rx.boot` | položka | `boot_counter` v okamžiku zachycení |
| `rx.uptime_ms` | položka | monotónní čas od startu v okamžiku zachycení |
| `rx.unix_ms` | položka, volitelné | čas zachycení podle hodin zařízení. Jen pokud byl čas v tu chvíli synchronizovaný přes NTP |
| `age_ms` | položka, volitelné | `tx.uptime_ms − rx.uptime_ms`. Počítá se znovu při každém odeslání, ale jen když `rx.boot` a `rx.instance` odpovídají aktuálnímu bootu. Jinak chybí |
| `tx.instance`, `tx.boot`, `tx.uptime_ms` | obálka | stav v okamžiku odeslání |
| `tx.at` | obálka | čas odeslání podle hodin zařízení (ISO-8601 UTC). U **trusted MQTT telegrams** (`wire_esp`) je povinný spolu s celým objektem `tx`; obecný časový model dříve uváděl volitelnost jen při synchronizovaném čase — trusted cesta to zužuje (O-TX-REQUIRED) |

`age_ms` tedy vždy odpovídá skutečnému stáří při daném odeslání. Pevné stáří uložené při zachycení by bylo nulové a k ničemu.

### Uložené časy

Každý příjem uchovává:

- `server_received_at`: skutečný čas přijetí na serveru,
- všechna pole zařízení beze změny (`device_rx_unix_ms`, `rx_*`, `age_ms`, `tx_at`, `tx_uptime_ms`),
- `captured_at_est`: odhad času zachycení,
- `time_source`: `boot_epoch`, `device_clock` nebo `server_only`,
- `time_uncertainty_ms`,
- `time_flags`: například `clock_disagreement`, `future_device_clock`, `epoch_from_envelope`.

### Odhad epochy bootu

Epocha bootu je čas startu zařízení v UTC pro trojici `(device, instance, boot)`. Ukládá se do `device_boots`.

- Každý vzorek je `server_received_at − tx.uptime_ms`. Protože zpráva nemůže dorazit dřív, než byla odeslána, je každý vzorek horní mez skutečné epochy. Odhad je **minimum** vzorků.
- **Zdroje vzorků:**
  - heartbeat přes MQTT (QoS 0). Broker má `queue_qos0_messages false`, takže heartbeat se pro odpojený collector nehromadí a vždy přichází v reálném čase,
  - každý HTTPS požadavek, protože u něj nefiguruje fronta brokeru.
- **Obálky QoS 1 přes MQTT se jako vzorek nepoužívají.** Broker je mohl držet ve frontě pro odpojený collector a vzorek by byl posunutý o dobu výpadku.
- **Nejistota** = nastavitelná základní hodnota (síťové zpoždění) + `drift × uptime`. Odchylku krystalu ESP změří PoC. Do té doby se použije konzervativní hodnota z konfigurace.

### Výpočet času zachycení

Postup podle priority:

1. **`boot_epoch`:** epocha pro `(rx.instance, rx.boot)` je známá, `captured_at_est = epoch_est + rx.uptime_ms`. Nezávisí na hodinách zařízení, na frontě ESP ani na frontě brokeru. Funguje i pro položky z předchozího bootu, pokud tehdy přišel aspoň jeden heartbeat.
2. **`device_clock`:** epocha známá není, ale existuje `rx.unix_ms` s NTP, opravené o `devices.clock_offset_ms`. Offset se měří z `tx.at` proti `server_received_at` jen u vzorků v reálném čase (heartbeat, HTTPS).
3. **`server_only`:** `captured_at_est = server_received_at` s neomezenou nejistotou. Zpracování podle [Kotva server_only](#kotva-server_only).

**Zadržení (návrh, NEIMPLEMENTOVÁNO):** Když přijde MQTT dávka pro aktuální boot, jehož epocha zatím není známá (typicky hned po připojení), collector by zprávu nepotvrdil a počkal na první heartbeat, nejdéle `COLLECTOR_EPOCH_WAIT` (návrh 150 s, víc než dvojnásobek intervalu heartbeatu). Aktuální collector `device_boots` nezapisuje a `COLLECTOR_EPOCH_WAIT` v kódu collectoru není. Bez řádku `device_boots` a bez NTP času je kotva `server_only`. Horní mez z obálky se uloží jen jako příznak `epoch_from_envelope` a pro kotvu se nepoužije.

**Koncentrátory** posílají vlastní čas, pokud ho jejich payload má. U nich se použije `device_clock` s offsetem měřeným z příjmu v reálném čase (HTTPS, a MQTT jen když zpráva nečekala ve frontě brokeru; UDP frontu brokeru nemá). Jinak `server_only`. Čas, který přidala až platforma, má `source_time_kind = platform_time` a jako čas zachycení na rádiu se nepoužije. Jaký čas ACRIOS skutečně posílá, určí PoC. Chybějící `rx_uptime` se pro něj nevytváří.

### Validace času

| Kontrola | Výsledek při porušení |
| --- | --- |
| `age_ms ≥ 0` a `rx.uptime_ms ≤ tx.uptime_ms` při stejném bootu | `invalid` |
| `age_ms = tx.uptime_ms − rx.uptime_ms`, pokud jsou obě pole k dispozici | `invalid` |
| `rx.boot ≤ tx.boot` při stejné instanci | `invalid` |
| `boot_counter` klesl při stejném `instance_id` | událost `boot_regression`, alarm. Zprávy se dál zpracují, idempotenci drží `msg_key` s `seq` |
| `tx.uptime_ms` klesl ve stejném bootu (podle heartbeatů) | událost `uptime_regression`, epocha se pro tento boot přestane používat |
| `rx.unix_ms` nebo `tx.at` víc než 5 min v budoucnosti proti serveru | hodiny zařízení se ignorují, příznak `future_device_clock`, událost `clock_skew` |
| `captured_at_est` víc než 5 min v budoucnosti | `invalid` (nemá nastat, značí chybu výpočtu) |
| `captured_at_est` starší než `INGEST_MAX_MESSAGE_AGE` (30 dní) | `too_old` |
| `rx.unix_ms` (NTP) a odhad z epochy se liší víc než tolerance | platí epocha, příznak `clock_disagreement`, událost |

`partition_month` příjmu, payloadu tohoto příjmu a `decoded_observations` je měsíc `server_received_at` nebo `received_at`. `partition_month` telegramu je měsíc kotvy. `partition_month` události zařízení je měsíc `received_at` v UTC a `occurred_at` ho neurčuje. Příjem z prosince 2028, který odkazuje na telegram z ledna 2027, leží v prosinci 2028. Lednová identita telegramu je ve sloupcích `raw_telegram_id` a `raw_partition_month` a není to cizí klíč. Retence payloadu, položek a příjmu je v dokumentaci 36 měsíců od měsíce přijetí; **SQL retence `raw_telegrams` / pozorování je dnes 24 měsíců**. **Platné R39** pro telegramy: poslední za den / **36 měsíců**. Keeper má v SQL 36měsíční `sjv_retain_raw_telegram_daily`. Scheduler chybí. Nesoulad 24m unikátů s R39 je otevřený implementační problém ([data-contract.md](data-contract.md)). Limity stáří a budoucnosti dál rozhodují, jestli z příjmu smí vzniknout odečet. Neříkají, do které partition se příjem uloží.

### Replay

| Situace | Ochrana |
| --- | --- |
| stejná položka znovu (ztracený ACK, `replay_since`) | nové transportní doručení přes `accept` (nový `payload_id`) se stejným prokázaným R20 klíčem. U ESP s `esp_queue_v1` je R20 `item_index` 0; shoda přes `esp_queue_immutable_v1` (R37 §4): stejný hash → receipt `duplicate_delivery`, application ACK = `keys.outcome` (R37-O1 D2); jiný hash → receipt i ACK `content_mismatch`, keys beze změny (D1). Obecný `content_hash` příjmu TX1/R20 nesloučí. Není to recovery stejné TX1 identity |
| stejný text `msg_key` na jiném transportu téhož zařízení | `id_collision`, obě doručení zůstanou. Při `msg_key_scope = transport` se nesloučí |
| stejný telegram jiným zdrojem nebo v nové zprávě, v okně a s důvěryhodnou kotvou | exclusion constraint → `duplicate`, jeden `raw_telegrams`. Příjem leží v měsíci svého `server_received_at` |
| stejný obsah, důvěryhodný čas, mimo `dedup_window`, do 60 dní | `suspect_replay`, vlastní příjem, bez odečtu, alarm. Ke staršímu telegramu se nepřipojí |
| `server_only` nebo nejistota větší než okno, shoda obsahu do 60 dní | `probable_duplicate`: nový telegram `ambiguous`, kandidáti v `ingest_dedup_candidates`, bez odečtu a bez připojení |
| `server_only` a žádná shoda do 60 dní | `needs_review`: rámec se uloží, odečet nevznikne |
| stejný obsah starší než 60 dní | `too_old`. U pozdější kopie monotónního měřidla, která se tváří jako čerstvá, ji zachytí kontrola monotónnosti kumulativní hodnoty a maximálního průtoku při dekódování. Pokles ročního čítače Sontex `current_consumption_hca` se za tuto kontrolu automaticky nepovažuje |
| podvržená zpráva ze sítě | TLS a autentizace každého zařízení nebo koncového bodu. Účet zařízení smí publikovat jen do svých topiců |
| rádiový replay (nahraný a znovu vyslaný telegram) | stejný rámec = stejný `frame_hash`. V okně s důvěryhodnou kotvou se sloučí. Mimo okno je to `suspect_replay`, ne potvrzená duplicita |

## MQTT

### Topics

```text
sjv/v1/dev/{device}/telegrams   zařízení → server   QoS 1      raw, dávka
sjv/v1/dev/{device}/readings    zařízení → server   QoS 1      decoded, dávka
sjv/v1/dev/{device}/telemetry   zařízení → server   QoS 1      normalizovaná telemetrie, dávka
sjv/v1/dev/{device}/events      zařízení → server   QoS 1      boot, chyby, přetečení fronty
sjv/v1/dev/{device}/heartbeat   zařízení → server   QoS 0      stav a časová reference
sjv/v1/dev/{device}/status      zařízení → server   retained   LWT "offline"
sjv/v1/dev/{device}/ack         server → zařízení   QoS 1      výsledek po COMMIT
sjv/v1/dev/{device}/config      server → zařízení   retained   konfigurace zařízení
```

`{device}` je kód zařízení (`ESP-SJV-001`). Je zároveň uživatelským jménem a client ID v Mosquitto Dynamic Security. Pro MQTT topic musí být **jedna úroveň** (bez `/`, `+`, `#`). Do doby aplikační validace `devices.code` to zajišťuje ruční provisioning. MQTT účet sám o sobě přijímač v PostgreSQL neregistruje ([R43](decisions.md)). Topics ACRIOS nejsou tyto topics. Jejich podoba není známá a do konfigurace se doplní až po PoC. Do té doby účet ACRIOS v brokeru není.

Collector odvozuje důvěryhodný `device_code` z topic segmentu **jen** proto, že dynsec ACL s `%u` omezí publish na `sjv/v1/dev/%u/…` (Paho nepředává username publishera). P2 v library (`assert_topic_matches_device`) zůstává povinné ([R37-O4](decisions.md)). Infrastruktura brokeru: [architecture.md](architecture.md#konfigurace-mosquitta-návrh-pro-implementaci).

### ACL

Výchozí politika dynsec: deny publish/subscribe, dokud role nepovolí jinak. Bootstrap (B, M1.2b): ruční `scripts/init-mosquitto-dynsec.sh` zapíše `dynamic-security.json` mimo Git; bez `democlient` a bez širokých výchozích ACL ([architecture.md](architecture.md#konfigurace-mosquitta-návrh-pro-implementaci)).

- **Zařízení (společná role `esp-device`, ACL s `%u`):**
  - publikovat smí jen do `telegrams`, `readings`, `telemetry`, `events`, `heartbeat` a `status` svého kódu (`sjv/v1/dev/%u/…`),
  - odebírat smí jen `ack` a `config` svého kódu,
  - `$CONTROL/#` a `$SYS/#` zařízení nevidí,
  - client ID musí odpovídat username (= `devices.code`) kvůli konzistentní identitě klienta. Samotná shoda těchto hodnot nebrání převzetí spojení při kompromitaci přihlašovacích údajů. Dvě současná spojení se stejným client ID se mohou vzájemně odpojovat; pro první implementaci počítáme s jedním aktivním spojením zařízení.
- **Collector:** schválený katalog topics zahrnuje `sjv/v1/dev/+/telegrams|readings|telemetry|events|heartbeat|status`. Aktuální implementace odebírá jen `sjv/v1/dev/+/telegrams` a publikuje `sjv/v1/dev/{device}/ack` (Application ACK). Ostatní uplink topics a `config` jsou **NEIMPLEMENTOVÁNO**. **Nepublikuje** telegramy. Připojuje se jen přes interní listener 1883. Implementace collectoru používá MQTT 3.1.1. Collector `device_boots` nezapisuje.
- **MQTT 3.1.1 PUBACK a doručení:** QoS 1 PUBACK potvrzuje příjem publikace brokerem. U MQTT 3.1.1 PUBACK Success nedokazuje, že zpráva byla doručena odběrateli. Při odmítnutí publikace ACL může Mosquitto zprávu zahodit a PUBACK přesto potvrdit. Ověření publikační ACL proto vyžaduje skutečné doručení autorizovanému pozorovateli. Provozní ověření účtu `esp32-test` 21. 12. 2026 toto chování potvrdilo: cizí `sjv/v1/dev/esp32-1/status` dostal PUBACK, ale pozorovatel payload nedoručil. Topics a datový kontrakt se tím nemění.
- **Healthcheck:** samostatný účet; jen `$SYS/broker/version` (subscribe/receive/unsubscribe) na 1883. Heslo se nesdílí s collectorem ani adminem. Offline kontrola ACL: `scripts/check-mosquitto-dynsec.sh`.
- **Diagnostika (`sjv-monitor`, role `monitor-readonly`):** jen odběr a příjem `sjv/v1/dev/esp32-test/telegrams` (`subscribeLiteral`, `publishClientReceive`). Bez `publishClientSend`, bez jiných topic filtrů a bez `$CONTROL/dynamic-security/#`. Client ID je `mqtt-explorer-sjv-01`. ESP32 zůstává na vlastním Client ID `esp32-test`. Topics a datový kontrakt se tím nemění.
- **Unikátní MQTT Client ID:** každý současně připojený MQTT klient musí mít unikátní Client ID. Při připojení druhého klienta se stejným ID Mosquitto ukončí předchozí spojení (`session taken over`). Automatické opakované připojování obou klientů se stejným ID může způsobit cyklus vzájemného odpojování. Diagnostické instance MQTT Exploreru musí používat vlastní ID. Diagnostický klient nesmí používat produkční ID `sjv-collector`. Kolize Client ID Explorerů se nesmí zaměňovat za restart collectoru.
- **Dynsec admin:** účet s právem jen na `$CONTROL/dynamic-security/#` (publish/receive/subscribe/unsubscribe tohoto stromu; **ne** `#`, `sjv/#`, `$SYS/#`). Později ho drží backend; heslo není v Gitu. Admin může změnou ACL nepřímo zpřístupnit data — provozní ochrana v [security.md](security.md#zařízení).

### Raw zpráva

```json
{
  "v": 1,
  "tx": { "instance": "9f3c51a07be2d410", "boot": 17, "uptime_ms": 98402100, "at": "2026-11-09T13:10:02.100Z" },
  "items": [
    {
      "msg_key": "9f3c51a07be2d410-17-104233",
      "rx": { "instance": "9f3c51a07be2d410", "boot": 17, "uptime_ms": 87000250, "unix_ms": 1762682400250 },
      "age_ms": 11401850,
      "rssi": -81,
      "fmt": "A",
      "crc": true,
      "frame": "2A442D2C..."
    }
  ]
}
```

- `crc: true` znamená, že rámec obsahuje CRC bloky a server je ověří a odstraní.
- Položka z předchozího bootu má `rx.boot` menší než `tx.boot` a nemá `age_ms`.

#### Trusted MQTT telegrams — library parser a hranice důvěry (T3-B)

Modul `sjv_ingest.wire_esp.parse_esp_telegrams_payload` převádí MQTT payload topicu `sjv/v1/dev/{device}/telegrams` na interní `Item` / `SourceTime` **bez** přístupu k DB a **bez** volání `trusted_esp_accept`.

- **Povinné:** `v = 1` (int, ne bool), objekt `tx` (`instance` 16 lowercase hex, `boot` uint32, `uptime_ms` uint64, `at` timezone-aware UTC), pole `items` (smí být prázdné).
- **`received_at`:** timezone-aware collector clock; výstup `ParsedEspWire.received_at` je vždy UTC. U dávky se samými povolenými položkami zůstanou nezměněné MQTT payload bytes v `TrustedEspAcceptInput.original`. U smíšené dávky orchestrátor do `original` vloží bezpečnou obálku jen s položkami TX1.
- **`frame`:** ASCII hex → `bytes` beze změny a bez ořezu CRC v parseru; uloží se do `Item.original` / `Frame.original`.
- **`msg_key`:** text beze změny (bez normalizace); R37 kanon kontroluje až trusted TX1.
- **`rx.instance`:** text beze změny; nekanonická hodnota **neořízne** envelope — položka zůstane s `proof_basis=None` a selže P3–P6. Bool/float/out-of-range u uint polí → `WireParseError` (shoda s `INVALID_TIME`).
- **Důvěra:** JSON **MUST NOT** být zdrojem `device_id`, `ingest_source_id`, `endpoint_id`, `msg_key_namespace` ani `proof_basis`. Parser vždy nastaví `proof_basis=None`, `identifier_proven=False`, `msg_key_namespace=None`; namespace `mqtt` a bázi doplní až `trusted_esp_accept` / `build_trusted_envelope`.
- **Identita před TX1:** `sjv_ingest.auth_resolve.assert_topic_matches_device` vyžaduje přesně `sjv/v1/dev/{device_code}/telegrams` shodný s autentizovaným MQTT `device_code`. `resolve_trusted_auth` načte právě jeden řádek `devices` podle `code` bez filtru stavu, poté právě jeden `ingest_sources` (`kind=device`) a právě jeden aktivní MQTT endpoint `code=esp-mqtt`. Chybějící `devices.code` je zcela neznámý přijímač (`UnknownDeviceError`). Známý přijímač `disabled` nebo `revoked` je `InactiveDeviceError`. Aktivní přijímač pokračuje stávajícím zpracováním. Neaktivní nebo chybějící endpoint zůstává dosavadní klasifikace endpointu, nikoli stav přijímače. Chybějící nebo nejednoznačné systémové vazby a chyba databáze zůstávají fail-closed, bez oprav DB. `ingest_sources` nemá sloupec `status`. Resolver nečte `device_credentials` ani `ingest_sources.code`. Provozní konvence [R44](decisions.md) je `ingest_sources.code = devices.code`. `disabled` nebo `revoked` přijímač resolver odmítne, protože příjem vyžaduje `devices.status = active`. Zcela neznámý `devices.code` a známý neaktivní přijímač se přitom rozlišují. `disabled` je dočasná deaktivace. `revoked` je trvalé vyřazení. Stavy nejsou zaměnitelné. Ani jeden stav identitu v `devices` nemaže a řádek se nepřesouvá do archivní tabulky ([R44](decisions.md)). Neaktivní přijímač nesmí předávat nová data do SJV. Dočasně deaktivovaný (`disabled`) přijímač zůstává v `devices` a zobrazuje se v samostatném administrativním seznamu dočasně deaktivovaných přijímačů. Deaktivace není přesun do historického pohledu. Vyřazený (`revoked`) přijímač zůstává v historickém pohledu administrace; dosavadní telemetrie, události a vazby zůstávají podle retenčních pravidel. `revoked` je terminální stav. Běžná aktivace ho zpět do aktivního provozu nepřevádí. Zachování identity neznamená zachování oprávnění k MQTT komunikaci ani k příjmu nových dat. Detail: [decisions.md](decisions.md#doplnění-28-12-2026-evidence-přijímačů-disabled-a-revoked), [terminální stavy](decisions.md#doplnění-28-12-2026-terminální-stavy-retired-a-revoked). Chybějící zařízení skončí `UnknownDeviceError` bez záznamu v `ingest_rejections`. Známé `disabled` nebo `revoked` zařízení skončí `InactiveDeviceError` a zapíše auditní `auth_failed`. Chybějící `ingest_sources`, duplicitní vazby a chybějící nebo duplicitní aktivní endpoint zůstanou `AuthResolveError`. Stav přijímače se nesmí zaměnit za stav endpointu. To není chyba CRC. Collector zařízení ani endpointy nezakládá ([R43](decisions.md)). Samotný MQTT účet není důkaz povolené databázové identity ([R45](decisions.md)). Autentizace MQTT, topic ACL a databázová identita musí označovat totéž zařízení. MQTT účet `esp32-test` je `enabled` · doloženo `mqtt-users.sh list` dne 28. 12. 2026. Publikování na topic `sjv/v1/dev/esp32-test/telegrams` bylo ověřeno dříve. Firmware `pass_all` chybějící databázovou registraci nenahradí. Collector zařízení ani endpoint nezakládá. Tato dokumentační revize nové připojení k databázi neprovedla.
- **Rozlišení stavů ([R45](decisions.md)):** běžné odmítnutí nepovoleného přijímače; běžné odmítnutí nepovoleného měřidla; systémová chyba databázového registru; chyba transportu nebo neplatná obálka. Běžné odmítnutí nesmí zastavit ingress ani collector. Systémová chyba registru se nesmí vydávat za `unknown_meter` ani za nepovolený přijímač. Zařazení `AuthResolveError` mezi běžné odmítnutí a systémovou chybu registru zůstává otevřený bod R45, protože současný kód při něm zapisuje MQTT rejection.

#### Pure ingest orchestrátor (T3-C.1)

Modul `sjv_ingest.orchestrator` skládá T3-B/T2 knihovny do samostatně volatelných fází (bez MQTT / Paho / Mosquitto). `classify_telegrams_delivery` provede topic, `resolve_trusted_auth`, limity, parse a partition bez TX1. Collector tuto klasifikaci používá v ingress workeru před `runtime.jobs`. `accept_telegrams_delivery` zůstává fází A včetně TX1 a před TX1 znovu použije stejnou klasifikaci a allowlist re-check.

1. **`accept_telegrams_delivery(conn, *, topic, device_code, raw, received_at)`** — topic → `resolve_trusted_auth` → `max_payload_bytes` nad raw bytes → `parse_esp_telegrams_payload` → prázdná dávka → `max_batch_items` nad počtem `items` → **meter ingress filter před TX1** → `trusted_esp_accept` jen pro ALLOW. Při `AuthResolveError`, `InactiveDeviceError`, `WireParseError`, `EmptyTelegramsBatchError` nebo `PayloadTooLargeError` se před znovuvyhozením chyby zapíše MQTT rejection (`unparseable`, `auth_failed`, `endpoint_disabled`, `payload_too_large`), i když je identita nejednoznačná. `UnknownDeviceError` rejection nezapisuje. Známý `disabled` nebo `revoked` přijímač zapisuje `auth_failed` s hashem původní zprávy a bezpečnými metadaty; původní payload, raw telegram, W-MBus ID, obsah rámce ani CRC se do `ingest_rejections` neukládají. REJECT (neznámé / nepovolené radio položky) se **neukládají** (R7, R45) a R20 ani R37 proof pro ně nevzniká. Odmítnutí nového telegramu nemaže identitu připraveného ani historického měřidla v `meters`. CRC, `too_old`, `duplicate_delivery` a ostatní TX2 stavy rejection nezapisují. U dávky se samými povolenými položkami `original` = nezměněné MQTT bytes. U smíšené dávky `original` = bezpečná obálka s poli `v`, `tx` a jen povolenými položkami; původní rámce těchto položek včetně CRC se nemění. Původní nefiltrované tělo zůstane jen v paměti. Prázdné `items` → `EmptyTelegramsBatchError` a `unparseable`. Chybějící ani nekanonický `msg_key` se jako rejection neklasifikuje a položka se izoluje bez TX1 a bez Application ACK. Fail-closed při chybě DB allowlistu, při chybě rejection writeru a při limitu 0 nebo záporném. U smíšené dávky se nepovolené položky odmítnou a povolené pokračují do TX1. Dávka jen s izolovanými položkami TX1 nespustí a `ingest_payloads` nevznikne.
2. **`evaluate_accepted_telegrams_delivery(conn, accepted)`** — TX2 + `build_application_ack` jen pro povolené uložené položky; pre-TX1 rejecty s kanonickým `msg_key` jako ACK `unknown_meter` (terminální pro ESP frontu; stejný wire JSON). Izolované položky bez platného `msg_key` se do ACK nezahrnou. MQTT se nevolá. Application ACK není přijetí ani uložení telegramu.

**Hop B:** `sjv_collector` provede `client.ack(mid, 1)` **mezi** fází A a B, až po TX1 COMMIT nebo po durable rejection COMMITu a před TX2. Durable rejection musí existovat v UTC měsíci `received_at` nebo v předchozím UTC měsíci; hash jen ve starší partition PUBACK nepovolí. SQL chyba při ověření je FAIL_CLOSED bez PUBACK. Po úspěšné TX2 collector publikuje existující Application ACK na `sjv/v1/dev/{device}/ack` (QoS 1, retain false). None ACK a neúplná TX2 ACK nepublikují. R7 all-reject TX1 ani TX2 nezakládá a odmítnuté radio položky neukládá. Collector sestaví Application ACK se stavem `unknown_meter`, publikuje ho na `sjv/v1/dev/{device}/ack` a MQTT PUBACK původní zprávy odešle až po potvrzení této publikace brokerem. Pokud Application ACK nelze publikovat nebo potvrdit, PUBACK se neodešle a collector se kvůli tomu nezastaví. Zcela neznámý přijímač (`UnknownDeviceError`) nedostane Application ACK, nezapíše rejection ani jiné DB záznamy a zpráva se zahodí MQTT PUBACK. Známý přijímač `disabled` nebo `revoked` uloží a ověří trvalý `auth_failed`, teprve potom odešle MQTT PUBACK, bez Application ACK a bez `ingest_payloads`. Při chybě zápisu nebo ověření rejection je FAIL_CLOSED bez PUBACK a ingress se zastaví podle stávajících pravidel. MQTT PUBACK a Application ACK zůstávají dvě rozdílná potvrzení. MQTT PUBACK je jen potvrzení MQTT doručení. Není Application ACK ani potvrzením odstranění zprávy z persistentní fronty ESP. MQTT PUBACK není přijetí telegramu. Bez platného `msg_key` Application ACK položky ESP fronty vzniknout nemůže; dokumentace ACK bez identifikátoru nevymýšlí. Izolovaná položka bez platného `msg_key` collector nezastaví. MQTT se označí za připravené až po SUBACK s QoS 1. Hop B chování je implementované a izolovanými MQTT testy 19. 12. 2026 ověřené. E3 publish je IZOLOVANĚ OVĚŘENO 20. 12. 2026. Dne 28. 12. 2026 byl collector na testovacím VPS nasazený a v logu byly pozorovány izolované zprávy z `esp32-test` s `REJECTED_RAW_WMBUS_MISSING_MSG_KEY` a následným MQTT PUBACK. Tyto testovací zprávy nejsou důkazem úspěšného uložení platných produkčních telegramů. Ve zdrojovém checkoutu `_on_message` vkládá payload jen do `ingress_jobs`. Ověření registru a allowlistu probíhá v ingress workeru před `runtime.jobs`. PUBACK a Application ACK procházejí serializovaným MQTT I/O a generací spojení. Tato změna zatím není izolovaně ověřená a na testovacím VPS není nasazená.

#### ACK sweep (T3-C.2a / T3-C.2b)

**T3-C.2a — discovery:** `fetch_ack_candidates(conn, partition_month, *, after_payload_id=None, batch_size=100)` je **read-only** výběr kandidátů `(payload_id, partition_month)`:

- `transport=mqtt`, endpoint `code=esp-mqtt` (status aktivní i disabled), `device_id` + device `ingest_source` se shodným `device_id` (status zařízení se nefiltruje);
- alespoň jedna položka; všechny `message_kind=raw_wmbus` a `msg_key_namespace=mqtt`;
- každá položka má alespoň jeden receipt (`NOT EXISTS` unfinished); `proof_basis` se nefiltruje;
- keyset `payload_id > after` + `LIMIT`; bez `content_kind` / `mqtt_topic` diskriminátorů.

**T3-C.2b — orchestrace:** `list_ack_sweep_months(conn)` zjistí existující měsíční partition `ingest_payloads_pYYYYMM` přes `pg_inherits`/`pg_class` (vzestupně; **bez** vlastního 24/36měsíčního cutoffu a **bez** TX1 hot-path okna). `sweep_ack_month` / `sweep_ack_run` pro každého kandidáta volají `build_application_ack`. Metriky: months, candidates, built, incomplete (`None`), candidate_errors (`DeliverySnapshotError` / `ApplicationAckError` — pokračovat). `psycopg.Error` přeruší běh. Žádný zápis do DB, žádný MQTT publish. Modul neotevírá transakci; konzistentní snapshot (např. REPEATABLE READ) je odpovědnost volajícího. Duplicitní receipts SQL nemaskuje — fail-closed na builderu.

**E3:** collector po TX2 publikuje sestavený Application ACK. Stav **IMPLEMENTOVÁNO · IZOLOVANĚ OVĚŘENO 20. 12. 2026**. Hop B adaptér je v `sjv_collector` implementovaný včetně oprav E2.4.2-C a izolovanými MQTT testy 19. 12. 2026 ověřený. Historicky 28. 12. 2026 collector na testovacím VPS běžel a v logu byly izolované zprávy z `esp32-test` s MQTT PUBACK. Dne 31. 12. 2026 collector na produkčním VPS zpracoval zprávy z `esp32-test`, dokončil TX1 a TX2 a publikoval Application ACK · **PROVOZNĚ OVĚŘENO**. Aktuální stav běžícího collectoru zůstává samostatně ověřitelný stav. Recovery ACK není součástí E3. ACK sweep sám MQTT nepublikuje.

### Telemetrie

Tato kapitola sjednocuje datový kontrakt R36, doplněný R41/M4 o identitu telemetrie. Jde o dokumentační návrh pro firmware, MQTT collector a HTTPS API. Collector kód E2.4.2-C je v repozitáři a izolovanými MQTT testy 19. 12. 2026 ověřený. Historicky 28. 12. 2026 byl collector na testovacím VPS nasazený. Dne 31. 12. 2026 collector na produkčním VPS zpracoval zprávy z `esp32-test`, dokončil TX1 a TX2 a publikoval Application ACK · **PROVOZNĚ OVĚŘENO**. SQL kontrola doložila 2 699 uložených telegramů z 90 různých měřidel. Aktuální stav běžícího collectoru zůstává samostatně ověřitelný stav. HTTPS endpoint v provozu není. **MQTT topics a envelope se R41 nemění.**

Telemetrie používá samostatný topic `sjv/v1/dev/{device}/telemetry` s QoS 1 a také HTTPS endpoint `POST /api/v1/ingest/telemetry`. Obě transportní cesty převádějí zprávu na stejný interní kontrakt `message_kind = telemetry`. Nevzniká paralelní ingest ani nový deduplikační mechanismus. Cesta je `ingest_payloads` (původní obálka) → `ingest_payload_items` (položka) → `ingest_receipts` (příjem a výsledek validace/deduplikace) → `device_telemetry` (normalizovaný vzorek přijímače). `meter_readings` ani diagnostika měřidel z telemetrie nevzniká (R41/M7).

Zařízení smí publikovat pouze do vlastního topicu `sjv/v1/dev/{device}/telemetry`. Collector tento topic odebírá a zpracuje stejnými pravidly společného ingestu. ACK zůstává na stávajícím topicu `sjv/v1/dev/{device}/ack`.

```json
{
  "v": 1,
  "tx": {
    "instance": "9f3c51a07be2d410",
    "boot": 17,
    "uptime_ms": 99300000,
    "at": "2026-11-09T13:15:00.000Z"
  },
  "samples": [
    {
      "msg_key": "9f3c51a07be2d410-17-t-001234",
      "uptime_ms": 99300000,
      "measured_at": "2026-11-09T13:15:00.000Z",
      "power": {
        "source": "battery",
        "battery_mv": 3820,
        "charging": false,
        "soc_percent": null
      }
    }
  ]
}
```

`v` je verze kontraktu. `tx.instance`, `tx.boot`, `tx.uptime_ms` a `tx.at` identifikují vysílač a čas odeslání. Každý prvek `samples` je jedna položka se stabilním `msg_key`, `uptime_ms` a UTC `measured_at`. Při opakování se odešle stejný klíč i stejný obsah. Dávka používá `item_index` v existující identitě `(ingest_source_id, msg_key_namespace, msg_key, item_index)` v `ingest_message_keys`. Hash obsahu není náhradou `msg_key`. **R41/M4:** stejná úplná identita se kopíruje do `device_telemetry`; deduplikace zůstává na keys.

Jeden prvek `samples` je jeden kompletní telemetrický vzorek. Může obsahovat více skupin hodnot současně, například `power`, teplotu nebo signál. JSON kontrakt nepoužívá samostatné pole `kind` ani samostatný vzorek pro každou skupinu. Skupiny přítomné ve vzorku se po úspěšném zpracování uloží jako objekt `device_telemetry.payload`; neznámé nebo nedostupné hodnoty se neposílají jako nula. `power` je nepovinná skupina; `soc_percent` se vynechá nebo je `null`, pokud jej zařízení neumí spolehlivě určit.

Výchozí `msg_key_scope` je `transport`, takže MQTT používá namespace `mqtt` a HTTPS namespace `https`. Firmware ESP společný prostor klíčů napříč transporty zatím neprokazuje, proto se stejný text `msg_key` mezi MQTT a HTTPS automaticky neslučuje. Když má stejný text `msg_key` napříč transporty také stejný `content_hash`, pozdější příjem dostane `id_collision`. `delivery_count` se mezi transporty nesčítá, výsledek se neoznačuje jako `duplicate_delivery` a žádné pozorování se kvůli této kolizi nemaže. Opakované doručení stejného transportu se vyhodnocuje přes existující `ingest_message_keys` a může skončit jako `duplicate_delivery`.

Příjem zachovává limit `INGEST_MAX_MESSAGE_AGE` a existující validační a deduplikační pravidla. `ingest_receipts` eviduje každou přijatou položku (`accepted`, `duplicate_delivery`, `content_mismatch`, …). Application ACK se sestavuje dle R37-O1 (ne nutně z `receipt.status`) a publikuje až po COMMIT všech TX2 položek doručení. Zařízení odstraní vzorek z persistentní fronty až po uložení odpovídajícího application ACK. Telemetrický vzorek sám o sobě nezakládá `device_events`; významné **fakta** se zapisují do `device_events` a lifecycle upozornění do `alert_instances` / `notifications` **centrálně po COMMIT** (R41/M1–M3, M16). Heartbeat zůstává samostatný, QoS 0, s intervalem `heartbeat_s` (návrh 60 s) a telemetrii nenahrazuje. Interval telemetrie je `telemetry_interval_s` (návrh 900 s) v retained konfiguraci. Automatické alerty na růst ESP fronty se nezavádějí (R41/M11, R37-O2).

### Heartbeat

```json
{
  "v": 1,
  "instance": "9f3c51a07be2d410", "boot": 17, "uptime_ms": 98400000,
  "at": "2026-11-09T13:10:00.000Z", "ntp": true,
  "fw": "0.3.1", "rssi_wifi": -67,
  "queue": { "depth": 12, "oldest_uptime_ms": 87000250, "oldest_boot": 17, "dropped": 0 },
  "filtered_unknown": 3
}
```

Heartbeat nese `instance`, `boot`, `uptime_ms` a `at` (čas odeslání podle hodin zařízení). Interval je v `config`, návrh 60 s. Pole `filtered_unknown` v příkladu je legacy název; cílová diagnostika ESP je počty přijatých / povolených / odmítnutých **podle manufacturer ID** ([firmware-design.md](firmware-design.md)). Přesný JSON tvar diagnostiky zůstává otevřený (nesmí rozbít stávající `v` / povinná pole heartbeatu bez contract změny).

### Config

Retained zprávu publikuje collector podle `PUT /api/v1/admin/devices/{id}/config`. Každá změna jde do auditu.

```json
{
  "v": 1, "rev": 7,
  "manufacturer_filter": { "mode": "pass_all", "codes": [] },
  "heartbeat_s": 60, "telemetry_interval_s": 900, "batch_max": 50, "ack_timeout_s": 30,
  "replay_since": null
}
```

- **První stupeň filtrace výrobců (ESP):** filtr podle M-field výrobce (EN 13757 kódy, tři písmena), **ne** seznam výrobních čísel. Výhradní konfigurace je lokální ESPHome YAML na přijímači, například `manufacturer_filter_mode: pass_all` a `manufacturer_allowlist: []`. Vzdálená konfigurace přes SJV MQTT `config` se pro tento filtr nepoužívá. Pole `manufacturer_filter` v příkladu retained `config` výše není implementovaný mechanismus a seznam výrobců jím nelze změnit.
- Režimy: `pass_all` propustí všechny CRC-validní rámce včetně rámců s neurčitelným výrobcem; `allowlist` propustí jen výrobce uvedené v lokálním YAML. Prázdný allowlist v režimu `pass_all` výrobce neomezuje. Prázdný allowlist v režimu `allowlist` odmítne všechny rámce. Nečitelný M-field se v režimu `allowlist` odmítne. Seznam je rozšiřitelný a není omezen jen na Apator a Sontex. Kódy se ověřují ze skutečných telegramů, neodhadují se podle značky měřiče.
- Změna seznamu výrobců: upravit lokální YAML, znovu sestavit firmware a nahrát jej do ESP32, například přes OTA. Bez aktualizace firmware se seznam nemění. Filtrace probíhá přímo na ESP32 před publikováním telegramů na SJV MQTT, aby se omezil objem přenášených dat.
- Laboratorní firmware LILYGO T3S3 + SX1262 nastavuje filtr lokálně v ESPHome YAML: `manufacturer_filter_mode` (`pass_all` / `allowlist`) a `manufacturer_allowlist` (třípísmenné kódy, normalizace na velká písmena, neplatný kód = chyba konfigurace). Aktuální schválené nastavení druhého přijímače je `manufacturer_filter_mode: pass_all` a `manufacturer_allowlist: []`. V tomto režimu prázdný allowlist výrobce neomezuje. Filtr běží na ESP32 po CRC a před publikováním na `sjv/v1/dev/{device}/telegrams`. Změna režimu nebo allowlistu vyžaduje změnu YAML, sestavení a nahrání firmware. Filtr není vzdáleně konfigurovaný přes MQTT a není totéž co `forward_meters`. Výrobce se určuje z M-field podle EN 13757, ne podle značky měřidla ani sériového čísla. Kód výrobce Sontex se bez ověření z telegramu nepředpokládá. Odmítnutý rámec se na VPS neposílá. ESP32 nemá AES klíče a telegramy nedekóduje. Druhý stupeň na serveru dál páruje `manufacturer_code` + A-field `wmbus_id`. Diagnostický RAW tap (`publish_radio_raw`) není běžnou SJV cestou telegramů a v hlavní konfiguraci zůstává vypnutý. Datový kontrakt SJV ani identita přijímače se tím nemění.
- Dřívější náčrt `meters` (M+A whitelist na zařízení) a `discovery_until` jako autoritativní per-meter filtr na ESP je **nahrazen** filtrem výrobce + serverovou evidencí ([architecture.md](architecture.md#dvoustupňové-filtrování-w-mbus-schválený-návrh)). Změna seznamu měřidel SJV firmware nemění, pokud výrobce už prochází prvním stupněm. Wire envelope telegramů se nemění.
- `replay_since` (čas nebo `msg_key`) vyžádá opakované odeslání potvrzených záznamů po obnově serveru ([firmware-design.md](firmware-design.md)).

### ACK

Application ACK (MQTT topic `ack` / HTTPS odpověď) je **odlišný** od MQTT PUBACK ([R37-O1](decisions.md) D7). Potvrzuje výsledek zpracování položky ESP fronty podle `msg_key`.

```json
{ "v": 1, "results": [ { "msg_key": "9f3c51a07be2d410-17-104233", "status": "accepted" } ] }
```

Pro ESP s unikátním `msg_key` na položku fronty je v `results` **jeden** záznam na unikátní `msg_key`. `status` je aplikační výsledek dle pořadí R37-O1, **ne** nutně `ingest_receipts.status` nového doručení.

| Stav v application ACK | Význam |
| --- | --- |
| `accepted` | první (nebo opakovaný S1) výsledek s `keys.outcome = accepted` / první accepted bez R20 dle pravidel |
| `duplicate` | potvrzená shoda rámce uvnitř `dedup_window` |
| `probable_duplicate` | rámec uložený jako `ambiguous` |
| `needs_review` | rámec uložený bez důvěryhodné kotvy |
| `uncertain` | stejný `content_hash` bez prokázaného identifikátoru |
| `id_collision` | stejný text `msg_key` v jiném namespace |
| `suspect_replay` | uloženo bez fronty dekódování |
| `unknown_meter` | měřidlo není evidované nebo jinak nepovolené; ACK ukončí položku ESP fronty a telegram se neukládá. U historického nebo připraveného měřidla literál neznamená, že řádek v `meters` chybí |
| `invalid` | chybný CRC/formát/čas; **nebo** S3 duplicitní `msg_key` v envelope (R37-O1 D4). Interní receipt/`keys.outcome` `crc_error` se na wire posílá jako tento literál |
| `content_mismatch` | stejný R20 klíč, jiný `esp_queue_immutable_v1` (R37-O1 D1); má přednost před `keys.outcome` |
| `too_old` | starší než `INGEST_MAX_MESSAGE_AGE` |
| `unresolved` | pozorování uložené, druhý aktivní odečet nezaložen |
| `conflict` | pozorování s jinou hodnotou |

`duplicate_delivery` **není** literál application ACK (R37-O1 D2). Je to pouze `ingest_receipts.status` opakovaného doručení se shodným immutable hashem; ACK.`status` = `ingest_message_keys.outcome`, s výjimkou interního `crc_error`, který se na wire mapuje na `invalid`.
`crc_error` **není** literál application ACK. Zůstává interním `ingest_receipts.status` a R20 `ingest_message_keys.outcome`.

**Pořadí sestavení ACK** (unikátní `msg_key`, po COMMIT všech TX2 doručení) — [R37-O1](decisions.md):

1. receipt `content_mismatch` → ACK `content_mismatch`;
2. duplicitní `msg_key` v envelope → ACK `invalid` pro každý unikátní `msg_key`;
3. R20 + shodný immutable → ACK = `keys.outcome`;
4. terminální receipt bez R20 → ACK = `receipt.status`;
5. neukončené TX2 → neodesílat ACK.

Po krocích 3 a 4 se interní stav `crc_error` (z `keys.outcome` i z `receipt.status`) před odesláním mapuje na wire `invalid`. Krok 1 (`content_mismatch`) má dál přednost. Ostatní schválené ACK literály se nemění. Neznámý stav zůstává fail-closed.

**Sestavení z databáze** (čistě read-only; bez MQTT publish):

- TX1 (`accept`) uloží obálku a položky pro jedno doručení `(payload_id, partition_month)`. TX2 (`evaluate_item`) teprve zapisuje terminální `ingest_receipts` a případné `ingest_message_keys`.
- `sjv_ingest.ack_loader.load_delivery_terminal_state(conn, payload_id, partition_month)` načte položky **tohoto** payloadu a jejich receipty do `DeliverySnapshot`. R20 `outcome` se připojí jen při povolené `proof_basis` dle evaluatoru; R20 `item_index` je vždy 0.
- `build_application_ack(...)` jen zavolá `decide_application_ack(snapshot)`. Samo nerozhoduje stavy a ACK neodesílá.
- ACK smí vzniknout jen když **každá** položka doručení má právě jeden terminální receipt. Chybí-li receipt u jedné položky, výsledek je `None` (žádný částečný ACK).
- Po recovery stejné TX1 identity (dokončení chybějících TX2) lze ACK znovu sestavit ze stejného `(payload_id, partition_month)` bez zápisu do DB.

Normalizace ukládá interní příjem se stavem `crc_error`. R20 `keys.outcome` při ESP `esp_queue_v1` ukládá totéž. Application ACK tento interní stav na wire posílá jako existující literál `invalid`. Vadný telegram nevytváří raw telegram, decode queue ani keeper. MQTT envelope, topic ani ACK literály se nemění.

Zařízení smaže položku fronty až po uložení terminálního application ACK pro její `msg_key` ([R37-O1](decisions.md); [R37-O2](decisions.md) zakazuje automatic cleanup nepotvrzených položek a drop nepotvrzeného segmentu při plné LittleFS). Při `esp_queue_v1` je R20 `item_index` 0; ACK se váže na `msg_key`, ne na TX1 index. U zdroje s více položkami pod jedním `msg_key` (mimo ESP frontu) odpověď může vypisovat `item_index`; u ESP S3 platí jeden ACK na unikátní `msg_key`. `probable_duplicate`, `needs_review`, `uncertain` a `id_collision` se do `duplicate` neskládají. Bez kompletního ACK zařízení po timeoutu pošle znovu stejný `msg_key` a stejné údaje `rx`.

### Doručení až po COMMIT

1. Collector má persistentní sezení (MQTT 3.1.1 `clean_session = false`, QoS 1, pevný `client_id`). Implementace je `sjv_collector` nad `paho-mqtt==2.2.0`. MQTT 5 `clean_start` zůstává otevřené rozhodnutí. Library TX1/wire/auth a orchestrátor T3-C.1 se znovu používají (`trusted_esp`, `wire_esp`, `auth_resolve`, `orchestrator`). Nasazená kapacita pracovní fronty na testovacím VPS zůstává `COLLECTOR_QUEUE_SIZE=64` z nasazení 28. 12. 2026. Zdrojový checkout přidává `COLLECTOR_INGRESS_QUEUE_SIZE=32` a `COLLECTOR_INGRESS_WORKERS=1`. Výchozí počet TX workerů zůstává 2. Nová ingress fronta zatím není nasazená. Zvětšení fronty je provozní mitigace, nikoli definitivní řešení backpressure. Krátkodobé ověření běhu collectoru není důkazem stability při libovolném zatížení.
2. **MQTT PUBACK** ≠ **application ACK** (R37-O1 D7, upřesnění hopů):
   - **Hop A (broker ↔ ESP):** standardní MQTT 3.1.1 QoS 1 — broker potvrdí ESP podle MQTT, nezávisle na zpracování collectorem. PUBACK Success zde také nedokazuje doručení jinému odběrateli a při ACL odmítnutí publikace může broker zprávu zahodit.
   - **Hop B (collector ↔ broker):** collector používá `manual_ack` a volá `client.ack(mid, 1)` až po TX1 COMMIT, nebo po durable COMMITu klasifikované pre-TX1 rejection. Rejection je durable jen při shodě hashe v UTC měsíci `received_at` nebo v předchozím měsíci. R7 all-reject PUBACK odešle až po potvrzené publikaci Application ACK `unknown_meter`. Nepovolený přijímač PUBACK dostane bez Application ACK a bez DB zápisu. Položka bez platného `msg_key` se izoluje bez TX1 a bez Application ACK; pokud dávka po izolaci nemá TX1 ani ACK, PUBACK odešle až po dokončení izolace. PUBACK není Application ACK. Platné položky stejné dávky se zpracují. Při DB chybě, chybě ověření rejection, `IngressFailClosedError`, `IngestRejected` a `EndpointLimitInvariantError` PUBACK neodchází a collector zůstává fail-closed. MQTT ACK po COMMITu nezruší TX1 ani rejection. Běžné odmítnutí měřidla ani nepovolený přijímač collector nezastaví. Systémová chyba registru zůstává fail-closed a nesmí se hlásit jako `unknown_meter`. Application ACK bez identifikátoru se nevymýšlí a z hashe se náhradní identita nevytváří. Chování ESP firmware při PUBACK bez Application ACK zůstává provozně neověřené.
   - Application ACK potvrzuje výsledek položky fronty a smí se odeslat **až po terminálním COMMIT všech TX2** položek daného doručení. Collector po TX2 ACK sestaví a v E3 ho publikuje. ESP maže položku LittleFS **výhradně** po terminálním Application ACK (při ztrátě ACK opakuje stejný `msg_key`). PUBACK ani Hop B **nejsou** potvrzením zpracování odečtu. E3 je IZOLOVANĚ OVĚŘENO 20. 12. 2026. Dne 31. 12. 2026 collector na produkčním VPS po TX2 publikoval Application ACK · **PROVOZNĚ OVĚŘENO**. Aktuální stav běžícího collectoru zůstává samostatně ověřitelný stav. Kompletní dekódování telegramů zůstává neimplementované.
3. Dva odlišné pády se nesmí slévat:
   - **Pád mezi TX1 a TX2** (payload a položky jsou potvrzené, receipt ještě ne): položka zůstává v DB. Stejnou TX1 trojici `(payload_id, payload_partition_month, item_index)` dokončí `evaluate_item` (první běh nebo short-circuit). Výběr položek bez receiptu dělá knihovna `sjv_ingest.recovery` a one-shot CLI `python -m sjv_ingest.recovery` (hot-path: aktuální a předchozí UTC měsíc). Collector při startu spouští stejné `recover_run` **před** worker handshake a MQTT subscribe; pokud recovery, inicializace workera nebo SUBACK selže, zprávy nepřijímá. Periodický worker, host timer ani historický backfill **zatím nejsou** zapojené. Startup recovery je implementované a pokryté izolovaným MQTT harnessem 19. 12. 2026. Provozní ověření chybí. Shoda bajtů nebo `msg_key` sama o sobě TX1 identitu nenahrazuje. Application ACK se neodesílá, dokud nejsou všechny položky doručení hotové.
   - **Pád po COMMIT TX2 před application ACK** (receipt už je): bez PUBACK broker znovu doručí, nebo ESP po timeoutu znovu publikuje. Nové přijetí jde znovu přes `accept` a může založit **nový** `payload_id`. To už není stejná TX1 položka a není to úloha `sjv_ingest.recovery`. `evaluate_item` na nové trojici podléhá R20 + R37-O1: shodný immutable → receipt `duplicate_delivery`, ACK = `keys.outcome`; jiný immutable → receipt a ACK `content_mismatch`, keys beze změny.
4. Později lze přidat více collectorů přes `$share/collectors/...`. Idempotence TX1 i R20 je v DB, ne v paměti collectoru.

## HTTPS ingest

| Metoda a cesta | Obsah |
| --- | --- |
| `POST /api/v1/ingest/telegrams` | dávka raw, stejný formát jako MQTT |
| `POST /api/v1/ingest/readings` | dávka decoded: kanonický formát, nebo formát dodavatele přes adaptér |
| `POST /api/v1/ingest/telemetry` | dávka telemetrie, stejný interní kontrakt jako MQTT |
| `POST /api/v1/ingest/events` | události |
| `POST /api/v1/ingest/heartbeat` | stav, stejný formát jako MQTT |

- **Autentizace vlastního ESP:** `Authorization: Bearer <token zařízení>`. Token se ukládá jako hash.
- **Autentizace koncentrátoru:** heslo, token, klientský certifikát nebo PSK podle toho, co model umí. Pro ACRIOS není metoda vybraná. mTLS je připravené, není povinné.
- **Odpověď:** `200` s výsledkem pro každou položku, ve stejných stavech jako ACK. `200` znamená, že data jsou v DB. Při `5xx` musí zdroj poslat znovu. Duplicitní doručení je bezpečné.
- **Limity:** velikost těla, počet položek v dávce a rate limit na token, vše v aplikaci.
- **CrowdSec:** ingest router v Traefiku má vlastní řetězec middleware. CrowdSec se na něj aplikuje opatrně, protože zařízení za CGNAT sdílejí veřejné IP s cizími klienty a blokace podle IP by mohla odříznout vlastní zařízení. Hlavní ochranou je autentizace a limit na token.

## Další transporty

Platí, i když konkrétní datagram, topic nebo JSON ACRIOS ještě nejsou známé.

- **UDP/DTLS.** Každý datagram je jeden `ingest_payloads` s `content_kind = udp_datagram`. Otevřený UDP se nezapíná. DTLS se použije, až PoC ukáže, že ho vybraný model má. Session DTLS nenahrazuje aplikační `msg_key`. Port se do Compose ani do firewallu nepřidává, dokud PoC přímý UDP potvrdí a změna mimo repozitář bude zvlášť schválená.
- **Platform API.** Server se dotazuje sám, z procesu na síti `sjv-egress`. Odpověď je payload `api_response`. Záznamy uvnitř se rozdělí adaptérem na položky kontraktu. Účet platformy má vlastní řádek `ingest_sources` s `kind = platform` a `device_id` NULL. Prokázaná idempotence je `(ingest_source_id, msg_key_namespace, msg_key, item_index)` tohoto řádku. Všechny položky jednoho payloadu se zpracují v jedné transakci. Bez prokázaného identifikátoru se položky neslučují podle hashe. Koncentrátor uvnitř odpovědi se na `devices` namapuje jen přes `device_external_ids` a klíč zprávy se na něj nepřesune. Neznámý identifikátor zařízení nezaloží a příjem má `device_attribution = unattributed`.
- **Import souboru.** Import má vlastní `ingest_sources` s `kind = import`. Celý soubor je jeden payload. Řádek, který projde validací, je položka `import_row`. Identifikátor řádku se jako `msg_key` použije jen tehdy, když formát prokáže, že se neopakuje. Hash řádku identifikátor není. Stejný obsah dvou řádků jsou dvě doručení se stavem `uncertain`. Odečet má `source_kind = import` a `source_key = import:<payload_id>:<řádek>`. Ruční odečet zadaný ve formuláři zůstává `manual` a souborem není.

## Deduplikace raw telegramů

### Cíle

- Každý příjem se eviduje zvlášť (`ingest_receipts`) v měsíci svého `server_received_at`, včetně opakovaného doručení prokázané položky `(ingest_source_id, msg_key_namespace, msg_key, item_index)`. Příjem se vloží dřív, než se rozhodne o duplicitě. Každý receipt si ponechá vlastní `device_id`, `server_received_at`, `captured_at_est`, `time_source`, `time_uncertainty_ms` a `time_flags`.
- Stejný rádiový telegram zachycený více zdroji, nebo opakovaně jedním v nové zprávě, má jeden `raw_telegrams` a nejvýš jeden aktivní odečet, když je shoda potvrzená uvnitř `dedup_window` a kotva je důvěryhodná. Druhý příjem se připojí ke stejnému telegramu, `receipt_count` se zvýší o jeden rádiový příjem a `capture_device_ids` doplní přijímač. Druhá úloha `decode_queue` nevznikne. `duplicate_delivery` je další receipt, ne další rádiový příjem: `receipt_count` ani `capture_device_ids` kvůli němu nerostou. Mimo překryv oken se rámec uloží znovu jako `suspect_replay` a s původním přenosem se nesloučí.
- Dva různé telegramy se stejnou hodnotou spotřeby se nesloučí. Stejná hodnota není deduplikační klíč.
- Deduplikace funguje pro opožděné doručení z fronty ESP, i když jiný přijímač poslal stejný telegram už dříve, a funguje při souběžném zpracování.
- Pravidla jsou společná pro ESP i pro každý koncentrátor, který předá skutečný rámec, včetně budoucího ACRIOS. Zařízení, které předá jen JSON, touto větou neprojde a rámec se pro něj nevytvoří.

### Normalizace rámce (verzovaná, `normalizer_version`)

Aktuální verze je `wmbus-canonical-v2`. `raw_telegrams.normalizer_version` ji ukládá při zápisu. HCA zápis kopíruje stejnou hodnotu z telegramu. Deduplikace porovnává `(meter_key, access_number, frame_hash)` a verzi do klíče nedává. Denní keeper `raw_telegram_daily` ukládá kanonický rámec a `frame_hash` z aktuální kanonizace; sloupec verze nemá. `wmbus-canonical-v1` zbavoval formát A CRC po blocích 16 datových bajtů. `wmbus-canonical-v2` u formátu A odstraňuje CRC prvního bloku po 10 datech a dalších bloků až po 16 datech a mapuje `T1` na A. Databázová migrace k této změně verze není potřeba: sloupec je volný text.

1. Hex se převede na bajty. Podle `fmt` a `crc` se ověří a odstraní CRC bloky. Při chybném CRC dostane příjem stav `crc_error` a telegram nevznikne. CRC-invalidní telegram nevytvoří `raw_telegrams` ani `decode_queue`. Application ACK posílá `invalid`.
2. Rámec se převede na kanonickou podobu bez CRC s přepočítaným L-polem. Původní přijaté bajty zůstanou beze změny.
3. Načte se M-field a A-field ID. Přijaté A-field ID jsou 4 bajty `frame[4:8]` v pořadí rámce. Kanonické `wmbus_id` je těch čtyř bajtů v opačném pořadí, zapsané jako 8 lowercase hex znaků. Příklad: `70 68 78 04` → `04786870`. Z kanonické identity vznikne `meter_key` o přesně 6 bajtech: normalizované M-field (2 B little-endian po smazání bitu 15 maskou `0x7FFF`) + kanonické A-field ID (4 B). Verze a typ z A-field zůstávají metadata a do `meter_key` nevstupují. Ingress, TX1 i TX2 používají totéž kanonické `wmbus_id`. Původní bajty telegramu se nemění. Načte se také CI pole. Z krátké nebo dlouhé hlavičky transportní vrstvy se vezme ACC a uloží se do sloupce `access_number`. Režim šifrování se uloží vedle něj.
4. `frame_hash = sha256(kanonický rámec)`. Šifrovaný telegram se porovnává podle šifrovaného obsahu. Retransmise stejného telegramu je bitově shodná.
5. Rámce s extended link layer nebo značkami opakovače se zpracují podle pravidel ověřených na skutečných telegramech. U neznámé struktury se použije hash celého rámce. To může zanechat duplicitní telegram, ale nikdy nesloučí dva různé.

Rádiový režim a linkový formát se nesmějí zaměnit. `T1` je rádiový režim Wireless M-Bus. Přijímač ho posílá v wire poli `fmt`. Pro CRC a kanonizaci se `T1` před kontrolou CRC mapuje na interní linkový formát A. Toto mapování je ověřené na skutečném LilyGO telegramu T1 z 31. 12. 2026. `A` a `B` zůstávají označení linkového formátu. Neznámá hodnota `fmt` se na A nepřevádí a skončí fail-closed. Do databázového výčtu `frame_format` denního keeperu `T1` nevstupuje; keeper ukládá interní A nebo B. Wire parser původní `fmt` nemění.

CRC-16 odpovídá EN 13757-4: polynom `0x3D65`, počáteční hodnota `0x0000`, závěrečný XOR `0xFFFF`, výpočet MSB-first s levým posunem. Dva CRC bajty v rámci jsou big-endian, tedy vyšší bajt první. Kontrolní vektor ASCII `123456789` dává `0xC2B7`. Stejný algoritmus platí pro formát A i B.

Ověřená pravidla formátu A: první blok má 10 datových bajtů (L, C, M, A) a 2 CRC bajty. Další bloky mají až 16 datových bajtů a 2 CRC bajty. Poslední datový blok může být kratší. Chybějící CRC nebo neúplný blok znamená neplatný rámec. L-pole formátu A počítá následující uživatelské bajty bez CRC. Tato pravidla dokládá EN 13757-4 příloha C.1 a skutečný 127bajtový LilyGO telegram z 31. 12. 2026 s osmi platnými CRC bloky 10+16+16+16+16+16+16+5. Kanonizace formátu A odstraní CRC z každého bloku a nastaví L na délku výsledného rámce minus 1.

Krátký formát B do 128 bajtů má ověřené CRC podle EN 13757-4 přílohy C.3: jedno CRC na konci rámce, pokrytí včetně L-pole, CRC bajty `7A C5` v publikovaném příkladu. Dlouhý formát B o délce 131–256 bajtů není provozně podporován, dokud nebude nezávisle ověřen. Takový rámec i délky 129 a 130 bajtů skončí fail-closed a nekanonizují se.

### Okno W

- Výchozí W = 10 minut (kotva ± 5 minut). Kotva je `captured_at_est`. W musí být větší než dvojnásobek nejistoty času, jinak se příjem zpracuje jako `server_only`.
- `access_number` je jeden bajt a přetočí se po 256 telegramech. Pro každé měřidlo musí platit `W ≤ (256 × interval vysílání) / 4`. Interval se odhaduje z historie měřidla. Když výchozí W pravidlo nesplní, použije se `meters.dedup_window`. Do klíče se uloží jako rozsah `telegram_dedup_keys.dedup_window`.
- Okno se uplatní jen pro shodný obsah (`meter_key`, `access_number`, `frame_hash`) a jen s důvěryhodnou kotvou.

### Neznámá / nepovolená měřidla (2. stupeň — server)

**Schválený cíl (R7, pořadí R45):** neznámá měřidla se **odmítnou a jejich telegramy se do databáze SJV neukládají**. Evidence neznámých rádiových měřidel ani jejich pozdější reprocess **nejsou** součástí cíle. Dřívější dokumentační náčrt „uchovat unknown pro přiřazení“ je **zrušen**. Fyzické měřidlo se ověří před TX1. Neznámé měřidlo nezakládá ani nevyžaduje R20. R20 a R37 proof platí jen pro povolené položky s prokázanou identitou ESP fronty. Historické měřidlo podle R44 zůstává v `meters`; jeho nový telegram se odmítne, identita i historické odečty zůstanou. Historické měřidlo není neznámé měřidlo.

Dvoustupňový tok: přijímač omezí výrobce (1. stupeň); **server** v implementaci kontroluje `manufacturer_code` + rádiové `wmbus_id` proti `meters`, stavu `active` a otevřené instalaci. Výrobní číslo z typového štítku je samostatný identifikátor v `meter_external_ids` na streamu `nameplate` a ingress filtr ho nepoužívá. ESP **nefiltruje** konkrétní rádiová ID měřidel. Wire envelope / MQTT topics / `msg_key` beze změny. Přehled: [architecture.md](architecture.md#dvoustupňové-filtrování-w-mbus-schválený-návrh). Historické rozhodnutí R7 mluví o výrobci + výrobním čísle; implementovaný filtr čte M-field a A-field. Schválený kontrakt se tímto zápisem nemění.

Laboratorní LILYGO firmware provádí 1. stupeň na ESP32 podle M-field. Konfigurace je výhradně lokální ESPHome YAML; vzdálená SJV MQTT konfigurace se nepoužívá. Aktuální nastavení druhého přijímače je `pass_all` s prázdným `manufacturer_allowlist`. Změna režimu nebo seznamu výrobců vyžaduje nové sestavení a nahrání firmware. Režim `pass_all` propustí CRC-validní rámce včetně těch s neurčitelným výrobcem; prázdný allowlist v tomto režimu výrobce neomezuje. Režim `allowlist` propustí jen uvedené třípísmenné kódy; prázdný seznam v režimu `allowlist` nepovolí nikoho a nečitelný M-field rámec odmítne. Filtr není `forward_meters`. `publish_radio_raw` zůstává diagnostika a v hlavní konfiguraci je vypnutý. Odmítnutý rámec se nepublikuje na SJV topic a na VPS nedorazí. Serverový 2. stupeň zůstává autoritativní filtr konkrétních měřidel. ESP32 AES klíče nemá a obsah telegramu nedešifruje. Aktualizace firmware ani `pass_all` nenahradí chybějící databázovou registraci přijímače.

```text
MQTT doručení (po ESP manufacturer_filter)
  → ověření přijímače a topicu
  → kontrola manufacturer_code + wmbus_id, active a otevřené instalace (před TX1)
       ├─ aktivní (active + otevřená instalace) a kanonický `msg_key` → TX1 / R37 / R20 / TX2
       ├─ chybějící nebo nekanonický `msg_key` → izolovat; bez TX1, bez uložení a bez Application ACK
       ├─ neznámé ID → odmítnout; telegram se neukládá; ACK unknown_meter jen s msg_key
       ├─ připravené (status = active, bez jakékoliv instalace) → odmítnout; není to historické měřidlo
       └─ historické (status = retired, nebo status = active, již instalované, ale nyní bez otevřené instalace) → odmítnout nový telegram; identita v `meters` i historické odečty zůstanou; není to neznámé měřidlo
```

| Stav | Význam | Chování |
| --- | --- | --- |
| Neznámé | není v `meters` | Odmítnout před ingest envelope; **telegram neukládat**; ACK `unknown_meter` (drain ESP fronty). Není to historické měřidlo |
| Připravené | `status = active` a dosud žádná instalace | Odmítnout příjem; řádek `meters` zůstává. Není to historické měřidlo ([R44](decisions.md)) |
| Historické | `status = retired`, nebo `status = active`, již instalované, ale nyní bez otevřené instalace | Odmítnout nový telegram; řádek `meters`, identifikátory, odečty, provenience, instalace a výměny zůstanou. Není to neznámé měřidlo ([R44](decisions.md)). `retired` je terminální stav. Měřidlo ve stavu `active` bez otevřené instalace zůstává způsobilé k opětovné instalaci; to není návrat z `retired` |
| Aktivní | `status = active` + otevřená instalace | Povolit TX1 a další zpracování. Starší ukončené instalace kategorii nemění |

Pravidla:

- Allowlist z DB: `meters` + `status=active` + evidované ID (+ cílově `manufacturer_code`) + otevřená `meter_installations`. Žádný druhý registr. Zůstatek identifikátoru v `meters` nebo `meter_external_ids` připravené ani historické měřidlo znovu nepustí. `retired` skončí `REJECT_RETIRED` i kdyby zůstala otevřená instalace. Chybějící otevřená instalace skončí `REJECT_NOT_CURRENT`; to platí pro připravené měřidlo bez instalace i pro historické měřidlo bez současné otevřené instalace. NULL nebo neplatný `status` allowlist jako aktivní nepustí a do kategorií evidence se nezařadí. Kategorie evidence jsou cílové pohledy budoucí administrace ([R44](decisions.md)); allowlist je od nich oddělený.
- ESP filtr výrobce a server filtr identity jsou oddělené. Změna seznamu měřidel SJV nemění firmware, pokud výrobce už prochází.
- `unknown_meter_sightings` **neslouží** radio unknown evidence; nové plnění z radio ingressu se nezavádí.
- Pro **povolená** měřidla: původní telegram včetně CRC (po CRC gate) → denní raw keeper 36 měsíců; dešifrované denní hodnoty trvale s carry-forward — [decisions.md](decisions.md) R39. Cyklická retence provozních telegramů nesmí odstranit `meter_readings`, `reading_provenance` ani `meter_daily_values`. R44 nevyžaduje neomezené uchování všech provozních telegramů.
- CRC: `evaluate_item` volá `wmbus_crc` před zápisem `raw_telegrams`. Vadný CRC → receipt `crc_error` a R20 `keys.outcome = crc_error`, žádný raw řádek, žádná fronta, žádný denní keeper. Application ACK posílá `invalid`.
- Běžné odmítnutí měřidla (neznámé, připravené nebo historické) je provozní verdikt allowlistu: položka se neuloží, nevstoupí do TX1 ani TX2 a při kanonickém `msg_key` může dostat Application ACK `unknown_meter`. Collector kvůli tomu nespadne. Literál `unknown_meter` ukončí ESP frontu. U historického měřidla neznamená, že řádek v `meters` chybí. Položka bez platného `msg_key` se izoluje bez TX1, neuloží se a nedostane Application ACK; collector se kvůli ní nezastaví. Ostatní platné položky stejné dávky mohou pokračovat. MQTT PUBACK je jen potvrzení MQTT doručení. Není Application ACK ani potvrzením odstranění zprávy z persistentní fronty ESP. Systémová chyba allowlistu je jiný stav: databázový lookup selže, vznikne `IngressFailClosedError`, PUBACK se neodešle a collector zůstane fail-closed. To není `unknown_meter` ani izolace vadného `msg_key`.
- Běžné odmítnutí nepovoleného přijímače data do aplikačního příjmu nepustí, nic neuloží a collector kvůli tomu nespadne. Identita v `devices` zůstává. Chyba transportu nebo neplatná obálka je samostatná třída a verdikt allowlistu měřidla to není.
- Vyřazení měřidla (`retired`) nebo přijímače (`revoked`) je přesun z aktivní evidence do historického pohledu administrace. Není to fyzické smazání ani přesun databázového řádku. Nová archivní tabulka se nezavádí. Oba stavy jsou terminální. Běžná aktivace je nevrací. Výjimečná oprava chybného vyřazení je samostatný auditovaný postup a nesmí obejít pravidla příjmu dat.
- Měřidlo ve stavu `active` bez otevřené instalace zůstává způsobilé k opětovné instalaci podle R44. `remove_meter` ukončí aktuální instalaci vyplněním `removed_at` a `meters.status` nemění. `replace_meter` ukončí instalaci původního měřidla, zachová ho v evidenci a založí instalaci nového měřidla. Původní měřidlo automaticky do `retired` nepřevádí. Opětovná instalace takového měřidla není návratem z `retired`. Historické odečty, provenience a denní hodnoty zůstávají u původního `meter_id`. Detail: [decisions.md](decisions.md#doplnění-28-12-2026-ukončení-instalací-výměna-měřidel-a-zachování-historických-dat).
- Dočasná deaktivace přijímače (`disabled`) přijímač z hlavní evidence `devices` neodstraní a do historického pohledu ho nepřesune. Přijímač se zobrazuje v samostatném administrativním seznamu dočasně deaktivovaných přijímačů a nová data přes `resolve_trusted_auth` nepřijímá.
- Při `IngressFailClosedError` collector zapíše bezpečnou diagnostiku: `reason_code`, `cause_present`, `cause_type`, `sqlstate` (jen u `psycopg` a jen pětiznakový SQLSTATE) a `allowlist_phase`. `reason_code` je konstanta výjimky a identifikuje konkrétní fail-closed místo. `allowlist_phase` zůstává jen `allowlist lookup failed` nebo `allowlist locked lookup failed` a slouží jako doplňkový údaj. Výchozí kód kompatibilní konstrukce bez `reason_code` je `UNCLASSIFIED`.
- Význam kódů: `ALLOWLIST_LOOKUP_FAILED` je selhání běžného allowlist lookupu; `ALLOWLIST_LOCKED_LOOKUP_FAILED` je selhání zamčeného allowlist lookupu; `REJECTED_RAW_WMBUS_MISSING_MSG_KEY` je izolace položky bez platného `msg_key` (`event=isolated_reject`), nikoli fail-closed; `ALLOWLIST_RACE_RETRIES_EXHAUSTED` je opakovaně neúspěšný souběh allowlistu po vyčerpání retry; `METER_ROW_DISAPPEARED_TX2` je chybějící řádek měřidla v TX2; `UNCLASSIFIED` je fail-closed bez přiřazeného produkčního kódu. Log izolace smí nést `reason_code`, topic, `mid`, počet položek dávky a počet izolovaných položek. Log neobsahuje SQL parametry, W-MBus ID, `msg_key`, výrobní čísla, payload, hesla, connection string ani celý traceback původní výjimky.
- Fail-closed při výpadku DB allowlistu. Souběh výměny: `FOR SHARE` v TX1 a znovu v TX2.
- Do `meters` jen import / ruční evidence. Importní manifest `sjv_meter_import` vyžaduje `display_name` a `display_order`. Tyto hodnoty patří instalaci a zapisují se do `meter_installations`. `location` zůstává fyzické umístění. AES klíče zůstávají v odděleném souboru a do manifestu nepatří. Preflight kontroluje kladné pořadí, neprázdný název a unikátní `display_order` otevřených instalací téhož bytu. Již nainstalovaný záznam, jehož identita, byt i označení odpovídají manifestu, se nepovažuje za kolizi se svým vlastním pořadím; opakovaný import stejného manifestu je idempotentní. Nový záznam, který by obsadil již používané pořadí jiného měřidla, a dvě položky manifestu se stejným pořadím v bytě se odmítnou. Konfliktní identita nebo neshodné označení existující instalace se za vlastní obsazení nepovažují. `--dry-run` nové hodnoty jen kontroluje a vypisuje. `--recover-install` je zapisuje při dokončení leftover instalace. Import 97 měřidel zatím blokuje 35 kolizí `display_order` v rámci bytů. Jde o nevyřešenou závislost mezi samostatným pořadím topení a vody a schváleným unikátním indexem `(apartment_id, display_order)` pro otevřené instalace. Index se kvůli tomu nemění a pořadí se automaticky nepřepisuje. Tři Sontex měřidla nezachycená v 24h záznamu zůstávají evidovaná měřidla; stav nezachycení není neexistence měřidla.

**Implementace:** `sjv_ingest.meter_ingress_filter` — REJECT před TX1 podle M-field výrobce a A-field `wmbus_id`, bez zápisu do TX1 / `raw_telegrams` / sightings. TX1 i TX2 allowlist znovu ověří. Ve zdrojovém checkoutu stejný filtr běží už v ingress workeru, takže nepovolené měřidlo nevstoupí do `runtime.jobs`. Tato změna zatím není izolovaně ověřená ani nasazená.

**R45 a TX1/TX2:** TX1 ukládá jen položky, které prošly ověřením přijímače, topicu, allowlistu měřidla a mají kanonický `msg_key`. Položka bez platného `msg_key` se izoluje a do TX1 nevstoupí. R37 proof povolené ESP položky současná trusted TX1 ověřuje uvnitř TX1. R20 v TX2 platí jen pro povolenou položku s prokázanou identitou ESP fronty. TX2, CRC, raw evidence a `decode_queue` platí jen pro povolené uložené položky. Odmítnutý rádiový telegram se nesmí dostat do TX1 ani TX2 a nesmí vzniknout `ingest_payloads`, `ingest_payload_items`, `ingest_receipts`, `ingest_message_keys`, `raw_telegrams`, `raw_telegram_daily`, `decode_queue` ani `unknown_meter_sightings`. Totéž platí pro izolovanou položku. Nepovolená položka se neukládá kvůli R20. U smíšené MQTT dávky se odmítnutý ani izolovaný telegram nesmí objevit ani uvnitř `ingest_payloads.payload`.

### Transakce jedné přijaté zprávy

Příjem má dvě samostatně potvrzené transakce.

U povolené položky první transakce vloží do `ingest_payloads` bajty, které se mají uchovat, a každý řádek `ingest_payload_items` a potvrdí je společně. U čisté povolené MQTT dávky jsou to původní přijaté bajty. U smíšené MQTT dávky je to bezpečná obálka jen s povolenými položkami. Identita rádiového měřidla se podle R45 rozhoduje před TX1. Deduplikace a dekódování až po TX1. Nepovolená ani izolovaná položka do této transakce nevstoupí. Bajty obálky a bajty položky zůstávají oddělené. Když formát nejde určit bez dalšího vyhodnocení, `content_kind` je `opaque`. Neznámý druh položky se uloží a transakci nezruší. V této transakci nevznikne příjem položky, klíč zprávy, telegram, deduplikační klíč, fronta ani fragment. Boolean `identifier_proven` se uloží jako vstupní údaj položky a při načtení se vrátí; důkaz identity to není. `proof_basis` z něj nevznikne. Pro vlastní ESP na MQTT schválilo R37 bázi `esp_queue_v1` a R37-O4/O4-B produkční cestu: obecná `accept()` vždy ukládá `proof_basis` NULL; produkční ESP MQTT používá `trusted_esp_accept` (implementováno v `sjv_ingest.trusted_esp`), která v téže TX1 ověří P1–P7 včetně P4 (aktivní vazba D↔V, nebo první registrace volné `V` přes `sjv_esp_instance_register_free`; neshoda `A`≠`B` ⇒ `proof_basis` NULL) a uloží položky s **konečným** `proof_basis ∈ {esp_queue_v1, NULL}`. Durable pending se nezavádí. BEFORE INSERT trigger (`SECURITY INVOKER`) při `esp_queue_v1` kontroluje mqtt transport/namespace, kanonický `msg_key` a volá `sjv_esp_p4_assert` (DEFINER; migrace `0006`). Trigger neprokazuje MQTT autentizaci ani P2 ACL — ty zajišťuje collector (`auth_resolve` + dynsec); wire JSON identitu nedodává.

Druhá transakce (`evaluate_item`) vyhodnotí **jednu** uloženou TX1 položku a atomicky uloží její konečný receipt a případný stav `ingest_message_keys`. TX1 identita položky je `(payload_id, payload_partition_month, item_index)`. R20 identita prokázané zprávy je `(ingest_source_id, msg_key_namespace, msg_key, item_index)`. Rollback TX2 už potvrzený payload ani položky nesmaže. Application ACK až po COMMIT **všech** TX2 položek doručení (R37-O1 D7). MQTT PUBACK je oddělený (po TX1, smí po TX2).

`load_envelope` skládá obálku z uloženého payloadu a položek a nic nezapisuje. U smíšené dávky čte bezpečnou obálku a povolené položky; původní nefiltrované MQTT tělo k obnově nepotřebuje. Obnova konkrétní nedokončené TX1 položky vždy končí voláním stejného `evaluate_item` nad **stejnou** TX1 trojicí. Finder položek bez receiptu je `sjv_ingest.recovery` (včetně one-shot CLI). Collector E2.4.2-C volá `recover_run` při startu před worker handshake a MQTT; periodický host timer a historický backfill **zatím nejsou**. Opakované MQTT doručení po ztraceném ACK nepoužívá tuto cestu: znovu volá `accept` a dostane nový `payload_id`.

```text
BEGIN  — transakce 1 (accept)
  INSERT ingest_payloads s bajty, které se mají uchovat: původní obálka čisté povolené dávky, nebo bezpečná obálka smíšené dávky.
  INSERT ingest_payload_items pro položky 0 .. n-1, každá se svými bajty.
  Prázdná obálka vloží nula položek a hned v TX1 jeden receipt
    status = invalid, item_index = -1, bez ingest_message_keys.
  Chyba kteréhokoli INSERT vrátí celou transakci.
COMMIT

BEGIN  — transakce 2 (evaluate_item jedné položky i)
  role musí být sjv_collector
  pg_advisory_xact_lock z kanonického klíče
    md5('sjv.evaluate_item.v1|' || payload_id || '|' || YYYY-MM-DD || '|' || i)
    → decode(hex)::bigint
    Zámek drží do COMMIT/ROLLBACK této TX2.
  SELECT receipt pro (payload_id, payload_partition_month, i)
  → existuje:
      sestav EvaluationResult z tohoto receipt
      (receipt_status = receipt.status;
       outcome a original_receipt_* z ingest_message_keys, pokud R20 klíč existuje;
       bez klíče: outcome = receipt.status, first_delivery = true)
      žádný další INSERT/UPDATE/UPSERT
      COMMIT
  → neexistuje:
      load_envelope + validace jen položky i
      INSERT ingest_receipts (provisional status accepted|invalid)
      R20 klíč (UPSERT ingest_message_keys) jen když je důkaz schválený:
        proof_basis = esp_queue_v1 (R37) a R20 item_index = 0
        (brána _allows_r20 v evaluate_item; obecná accept() vždy NULL basis;
         trusted_esp_accept nastaví bázi až po P1–P7):
          first_delivery (včetně terminálního invalid, R37-O1 D6):
            status accepted|invalid, keys.outcome = tento výsledek, delivery_count = 1
          existující klíč + shodný esp_queue_immutable_v1:
            receipt.status = duplicate_delivery; delivery_count += 1;
            outcome a receipt_* beze změny (ACK = outcome, D2);
            receipt převezme raw_telegram_id původního příjmu; nový telegram ani fronta nevznikne
          existující klíč + jiný immutable:
            receipt.status = content_mismatch; keys beze změny (ACK = content_mismatch, D1)
      bez důkazu (NULL/neplatná basis, včetně S3 duplicitního msg_key v dávce):
        first_delivery = true, bez ingest_message_keys;
        S3 → receipt invalid, ACK invalid na unikátní msg_key (D4)
      První doručení raw_wmbus s čitelnou DLL identitou v téže TX2:
        R7 allowlist → CRC → original_frame na receiptu → canonical_frame v raw_telegrams
        → při pending INSERT decode_queue → při důvěryhodném čase sjv_raw_telegram_daily_upsert.
        device_events / device_telemetry evaluate_item stále nezapisuje.
      MQTT collector / Hop B `manual_ack`: implementováno v `sjv_collector` včetně E2.4.2-C; izolované MQTT testy 19. 12. 2026 PASS. Dne 28. 12. 2026 byl collector na testovacím VPS nasazený. Application ACK publish E3: IMPLEMENTOVÁNO · IZOLOVANĚ OVĚŘENO 20. 12. 2026. Dne 31. 12. 2026 collector na produkčním VPS zpracoval zprávy z `esp32-test`, dokončil TX1 a TX2 a publikoval Application ACK · **PROVOZNĚ OVĚŘENO**.
      COMMIT
Application ACK až po COMMIT všech TX2 položek doručení (R37-O1):
  sestavení dle pořadí content_mismatch → S3 invalid → keys.outcome → receipt.status;
  historický stav tohoto doručení je receipt_status (duplicate_delivery jen tam).
```

Rozlišení opakování:

- **Opakované evaluate stejné TX1 položky** (stejný `payload_id` + měsíc + `item_index`): nejvýše jeden receipt; short-circuit vrátí stejný `EvaluationResult` a nezvýší `delivery_count`. Volající může být ruční zásah, test, nebo `sjv_ingest.recovery` / `python -m sjv_ingest.recovery`, které nedokončené položky dohledají a předají do `evaluate_item`.
- **Nové transportní doručení** (znovu `accept`, typicky po ztraceném application ACK): nový `payload_id`, i když bajty nebo `msg_key` sedí. Při `esp_queue_v1` a shodném immutable: receipt `duplicate_delivery`, `delivery_count++`, `outcome` beze změny, ACK = `outcome`. Při jiném immutable: receipt `content_mismatch`, keys beze změny, ACK = `content_mismatch`. To není TX1 recovery stejné uložené položky.

## Tok ingest → raw → decode_queue (implementovaný stav)

`raw_telegram_daily` není zdroj dekódovací fronty. Keeper drží jen poslední platný telegram měřidla a pražského dne. Každý jednotlivý `pending` telegram má vlastní řádek `raw_telegrams` a vlastní `decode_queue`.

```text
MQTT položka
  → callback collectoru do ingress_jobs (bez DB a bez ACK)
  → ingress worker: ověření přijímače a topicu (R45)
  → R7/R45 meter_ingress_filter (výrobce + wmbus_id, active + otevřená instalace)
       reject → žádný vstup do runtime.jobs, žádný TX1 zápis, ACK unknown_meter jen s msg_key
  → runtime.jobs jen pro dávku s alespoň jednou povolenou položkou
  → TX1 accept / trusted_esp_accept: ingest_payloads + ingest_payload_items
       (jen povolené položky; R37 proof; allowlist re-check)
  → TX2 evaluate_item (jedna transakce):
       R20 jen u povolené položky s prokázanou identitou ESP fronty
       strukturální validace
       raw_wmbus s čitelnou DLL identitou:
         TX2 R7 FOR SHARE
         CRC A/B včetně původních bajtů
         crc_error → receipt + R20 outcome, ACK invalid, bez raw / fronty / keepra
         original_frame zůstane na ingest_receipts (a v uložené obálce povolené položky)
         ingest_receipts se vloží před zápisem raw řádku
         canonical_frame + frame_hash → raw_telegrams
         telegram_dedup_keys při důvěryhodné kotvě
         pending → decode_queue
         boot_epoch|device_clock → raw_telegram_daily (poslední telegram dne)
         duplicitní rádiový příjem → stejný raw_telegram, vlastní časy receiptu
       ingest_message_keys
```

Identita zprávy zůstává `(ingest_source_id, msg_key_namespace, msg_key, item_index)` v `ingest_message_keys`. ESP fronta používá R20 `item_index = 0`. Opakované `evaluate_item` stejné TX1 trojice nic dalšího nezapisuje. Nové doručení stejného `msg_key` se shodným immutable je `duplicate_delivery` a nevytvoří druhý telegram ani druhou úlohu. I tento další receipt si spočítá vlastní čas zachycení z údajů právě doručené položky a nepřepisuje je časy prvního receiptu.

Dva přijímače téhož rámce se sloučí, jen když se jejich uložená okna překrývají. Při výchozím W = 10 minut to platí i při rozdílu kotvy 6 minut. Rozdíl 12 minut už překryv nemá: vznikne nový telegram `suspect_replay`, původní `receipt_count` a `capture_device_ids` zůstanou.

Čas zachycení: `device_boots` epocha + `rx.uptime_ms` → `boot_epoch`; jinak `device_rx_unix_ms` → `device_clock`; jinak `server_only`. Writer epochy z heartbeatu v této etapě není; bez řádku `device_boots` a bez NTP času je kotva `server_only`. `server_only` uloží CRC-validní rámec jako `needs_review` nebo `probable_duplicate`, do `decode_queue` ho nedá a denního keepra nezapíše, protože keeper přijímá jen `boot_epoch` a `device_clock`.

`ingest_message_keys.outcome` po migraci `0030` umí i `crc_error`. `build_application_ack` interní `crc_error` mapuje na wire `invalid`. Receipt i R20 outcome zůstávají `crc_error`. MQTT envelope, topic ani ACK literály se nemění.

Řádek `decode_queue` vkládá `sjv_collector` jen když výsledek telegramové deduplikace je `pending`. Role má na frontu jen `INSERT`. `sjv_worker` řádek nevkládá. Bere ho `FOR UPDATE SKIP LOCKED`, zapíše zámek a počet pokusů a po vyčerpání pokusů ho smaže. Dekódovací worker tato etapa neimplementuje.

Při chybě TX2 se celá transakce vrátí: receipt, raw řádek, dedup klíč, fronta i keeper z této položky nevzniknou. Payload z TX1 zůstane a recovery znovu zavolá `evaluate_item`.

Zařízení smí frontu smazat až po application ACK, ve kterém má uložený výsledek každá unikátní `msg_key` dávky. Receipt `duplicate_delivery` sám o sobě ACK literál není; ESP dostane `keys.outcome`. Stejný `content_hash` bez prokázaného identifikátoru `duplicate_delivery` nezaloží.

### Proč je to bezpečné při souběhu

- Exclusion constraint vynucuje deduplikaci přímo v databázi.
- Když dvě transakce vkládají překrývající se klíč současně, druhá na `ON CONFLICT DO NOTHING` počká, až první skončí:
  - první COMMIT: druhá vidí konflikt, v kroku 7b najde potvrzený řádek (READ COMMITTED bere pro každý příkaz nový snapshot) a připojí příjem,
  - první ROLLBACK: druhá vloží svůj klíč.
- Dva uložené klíče se stejným obsahem jsou od sebe vždy alespoň W. Nový příjem se tak může překrývat nejvýš se dvěma, a to jen když by dva různé telegramy se shodným obsahem a ACC přišly do 2W. Podmínka na W to vylučuje. Kdyby to přesto nastalo, vybere se nejbližší kotva a zapíše se událost `dedup_ambiguous`.
- Odečet vzniká při dekódování se `source_key = raw:<raw_telegram_id>` a `ON CONFLICT DO NOTHING`. Ani opakované dekódování nevytvoří druhý odečet. Telegram `ambiguous`, `needs_review` a `suspect_replay` ve frontě není, takže z něj odečet sám nevznikne.

### Příklad: pozdní doručení z ESP a souběžný koncentrátor

ESP-SJV-001 je v bootu 17. Jeho epocha je ze heartbeatů známá s nejistotou pod 1 s.

| Čas | Událost | Výsledek |
| --- | --- | --- |
| 10:00:00,2 | Měřidlo vyšle telegram F (ACC `0x5A`, 123,456 m³). ESP ho uloží s `rx.uptime_ms = 87 000 250` | |
| 10:00:05 | CONCENTRATOR-001 pošle F přes HTTPS, jeho offset hodin je změřený | kotva 10:00:00,3 → **R1**, příjem 1 |
| 10:00:08 | Měřidlo vyšle telegram G (ACC `0x5B`, stále 123,456 m³) | |
| 10:00:12 | CONCENTRATOR-001 pošle G | jiný ACC i hash → **R2**, příjem 2, druhý odečet se stejnou hodnotou |
| 10:00–13:10 | ESP je bez internetu, F a G drží ve flash frontě | |
| 13:10:02 | ESP se připojí, pošle heartbeat a dávku s F (`age_ms = 11 401 850`) | kotva = epocha + 87 000 250 ms ≈ 10:00:00,25 → konflikt s R1 → příjem 3 k **R1** |
| 13:10:02 | stejná dávka obsahuje G | konflikt s R2 → příjem 4 k **R2** |
| 13:10:03 | ACK se ztratí, ESP pošle F znovu se stejným `msg_key` a stejným `rx` | nové `accept` → nový `payload_id`; R20 `duplicate_delivery` (další příjem), žádný nový telegram ani odečet. Není to short-circuit stejné TX1 položky |

Výsledek: dva telegramy, pět příjmů, dva odečty se stejnou hodnotou. Pátý příjem je opakované doručení F a odečet nezakládá. Spotřeba je správná, protože se počítá z kumulativních hodnot.

Stejný výsledek vyjde, i když collector byl hodinu mimo provoz a broker dávku držel. Kotva vychází z `rx.uptime_ms` a epochy z heartbeatů, ne z času doručení. Stejné sloučení nastane, když druhý přijímač není ESP, ale koncentrátor včetně ACRIOS, pokud předá stejný rámec. Jeho `device_id` je jiné, `msg_key` je jiné a `telegram_dedup_keys` oba příjmy spojí s jedním telegramem.

### Kotva `server_only`

Nastává, když epocha bootu zachycení není známá a zařízení nemělo NTP, nebo když je nejistota času větší než polovina `dedup_window`. Koncentrátor s vlastními hodinami sem nepatří: použije `device_clock`. Příklad `server_only`: celý předchozí boot byl bez spojení a bez NTP.

`access_number` je jeden bajt. Za 60 dní se přetočí. Bitově shodný rámec se stejným `access_number` proto může být nové vysílání, ne kopie starého. Okno W tu shodu neumí potvrdit, protože kotva není důvěryhodná. Automatické připojení k nalezenému telegramu by smazalo rozdíl mezi kopií a novým vysíláním.

1. `telegram_dedup_keys` se nevkládá. Exclusion constraint by bez důvěryhodného `anchor_at` spojoval různá vysílání.
2. Hledá se `(meter_key, access_number, frame_hash)` v `telegram_dedup_keys` za posledních 60 dní.
3. **Aspoň jeden kandidát.** Vznikne nový `raw_telegrams` se `decode_status = ambiguous` a `partition_month` podle `server_received_at`. Příjem má stav `probable_duplicate` a `raw_telegram_id` tohoto nového řádku, ne kandidáta. Každý kandidát se zapíše do `ingest_dedup_candidates` bez cizího klíče na jeho telegram. `receipt_count` a `capture_device_ids` kandidáta se nemění. `decode_queue` se nevkládá. Odečet nevznikne.
4. **Žádný kandidát.** Vznikne nový `raw_telegrams` se `decode_status = needs_review`. Příjem má stav `needs_review`. Fronta ani odečet nevzniknou. Nezakotvený rámec se nestane spotřebou jen proto, že se podobný v okně nenašel.
5. ACK je `probable_duplicate` nebo `needs_review`. Zařízení smí zprávu z fronty smazat, protože rámec je uložený. Stav se nehlásí jako `duplicate`.

Administrátor později, se zápisem do auditu:

- potvrdí sloučení s jedním kandidátem. Nový telegram zůstane `ambiguous` a odečet z něj nevznikne. Až toto potvrzení smí zvýšit `receipt_count` potvrzeného telegramu,
- nebo uvolní nový telegram k dekódování (`pending` a řádek `decode_queue`). Odečet smí vzniknout teprve potom.

Do té doby se kumulativní řada, spotřeba ani hodnota pro R15 nepohnou. R15 dál ukazuje poslední důvěryhodný kumulativní stav přiřazeného streamu. Nevyřešený rámec ho nenahradí a nezdvojí.

Když později přijde stejný rámec s důvěryhodnou kotvou, projde běžným oknem. `ambiguous` řádek v `telegram_dedup_keys` není, takže ho exclusion constraint nespojí s novým příjmem a druhý odečet z něj nevznikne.

### Podezření na replay

Shodný obsah s důvěryhodnou kotvou, mimo `dedup_window`, ale do 60 dní, dostane `decode_status = suspect_replay`: bez odečtu, s událostí a upozorněním administrátorovi. Ke staršímu telegramu se nepřipojí. Není to `probable_duplicate`. Ten patří jen kotvě bez důvěryhodného času. Administrátor může telegram ručně uvolnit k dekódování (s auditem), třeba u měřidel, jejichž telegram neobsahuje měnící se čas ani čítač a po přetočení `access_number` se skutečně zopakoval. Do uvolnění odečet nevznikne.

## Pět případů, které se nesmí slít

| Případ | Jak se pozná | Co vznikne |
| --- | --- | --- |
| 1. Opakované doručení stejné položky | nové transportní doručení se stejným prokázaným `(ingest_source_id, msg_key_namespace, msg_key, item_index)` (nový `payload_id`) | další `ingest_receipts` se stavem `duplicate_delivery` jen této položky, žádný nový odečet. Opakované evaluate **stejného** TX1 `(payload_id, payload_partition_month, item_index)` nový receipt nevytváří. Ostatní položky prvního doručení se zpracují. Stejný hash bez identifikátoru tento případ není |
| 2. Stejný telegram, víc zdrojů | jiné `ingest_source_id` nebo jiný identifikátor, stejné `(meter_key, access_number, frame_hash)` uvnitř `dedup_window` a důvěryhodná kotva | jeden `raw_telegrams`, N příjmů v měsících svých přijetí, jeden odečet `raw:<raw_telegram_id>` |
| 3. Nový telegram se stejnou hodnotou | jiné `access_number` nebo jiný `frame_hash`; u dat bez rámce jiné tělo, nebo stejné tělo bez prokázaného identifikátoru | nový telegram nebo nové pozorování. Shoda hodnoty, času nebo hashe zprávy nespojí |
| 4. Fragmenty jedné zprávy | prokázané `message_ref`: fragmenty jedné zprávy se mohou skládat do odpovídající sady `collecting`. Neprokázané `message_ref`: každé doručení má vlastní sadu `isolated` a `repeat` se nepoužije | u prokázaného `message_ref` žádný odečet, dokud sada není `complete`. Sada `isolated` se neskládá a dekodér ji nedostane |
| 5. Nové dekódování starých dat | stejný `source_key`, jiná `decoder_version` nebo `adapter_version` | druhý aktivní odečet nevznikne. Shoda hodnoty jen audit. Jiná hodnota je oprava, která původní řádek označí `superseded_at` |

Případ 1 nastane jen u prokázaného identifikátoru. Dvě doručení téhož těla bez něj jsou dvě položky se stavem `uncertain`. Stejný text `msg_key` jiného `ingest_source_id` nebo jiného `msg_key_namespace` je jiná zpráva. Když jde o dva transporty téhož zařízení, pozdější příjem je `id_collision`.

U dekódovaných dat bez rámce čas měření identita není. Může mít hrubé rozlišení a víc položek ho může sdílet. Pravidla jsou v [Idempotence a deduplikace](#idempotence-a-deduplikace). Časy se nesbližují heuristikou. Jestli ACRIOS posílá stabilní čas a s jakou přesností, ukáže PoC.

Opětovné dekódování (případ 5):

- slepý opakovaný běh narazí na `UNIQUE (source_key)` a řádek nevloží,
- řízený běh nové verze porovná nový výstup s uloženou hodnotou,
- stejná hodnota: odečet se nemění, audit dostane `redecode_unchanged` se starou a novou verzí,
- jiná hodnota: vznikne řádek `correction` s novou verzí, původní dostane `superseded_at`, důvod je `decoder_upgrade`. Oba aktivní nezůstanou.

## Fragmentace

Fragment není položka dekodéru. Dekodér a deduplikace telegramu dostanou až složený payload sady ve stavu `complete`. Sada `isolated` se neskládá a dekodér ji nedostane.

Každé nové doručení bez prokázaného `message_ref` dostane vlastní sadu `isolated` s jedním řádkem `first` a vlastním `payload_id`. `delivery_role = repeat` se u `isolated` nepoužívá. Shoda `group_key`, `source_message_ref`, indexu, hashe, času ani identity transportního přenosu doručení k existující sadě nepřiřadí.

`repeat` je povolen jen u sady `collecting` s prokázaným `message_ref`. Stavy `collecting`, `complete`, `conflict` a `timed_out` patří jen této sadě.

Postup jednoho fragmentu:

```text
BEGIN
 1. ingest_source_id je dané účtem nebo koncovým bodem. Bez něj se sada nezaloží
    (odmítnutí fragment_unidentified). device_id je jen atribuce a smí chybět.
    Payload tohoto doručení se uloží vždy, dřív než se rozhoduje o sadě.
    Každé doručení má vlastní ingest_payloads a vlastní evidenci.
 2. group_key a fragment_index musí přijít od zdroje. Když chybí, payload zůstane,
    ingest_rejections.reason = fragment_unidentified, COMMIT. Sada nevznikne.
    group_key se nepovažuje za globálně jedinečné a adaptér k němu nepřidává předponu.
    group_key, hash payloadu, časová blízkost ani source_message_ref
    nejsou důkazem identity celé zprávy.
    source_message_ref se uloží na fragment, když ho zdroj poslal.
    Je to údaj od zdroje a ke spojování sad se nepoužije.
    message_ref sady se vyplní jen po PoC, který prokáže rozsah jeho jedinečnosti.
    Když ten rozsah platí jen v rámci transportu, je transport součást identity.
    Do výsledku PoC message_ref zůstane NULL.
 3. message_ref není prokázané:
       Zámek podle group_key se nebere. Jiná sada se podle group_key nehledá.
       Collecting sada nevznikne a SAVEPOINT pro ni není.
       Každé nové doručení dostane vlastní sadu status = isolated,
       message_ref NULL, právě jeden logický fragment,
       jeden řádek delivery_role = first a vlastní payload_id.
       delivery_role = repeat se nepoužije.
       Shoda group_key, source_message_ref, fragment_index, content_hash,
       času ani identity jednotlivého transportního přenosu
       doručení k existující sadě nepřiřadí.
       Shoda indexu a hashe sama repeat nevytvoří.
       Odlišný content_hash je další samostatná sada isolated.
       Původní sada se na conflict nezmění, změněný obsah nepřijme
       a oba payloady zůstanou.
       Jiný fragment se k sadě nepřipojí.
       Sada se neskládá a dekodér se nevolá. COMMIT.
 4. message_ref je prokázané:
       pg_advisory_xact_lock na (ingest_source_id, message_ref).
       Když rozsah zahrnuje transport, je v zámku i transport.
       Zámek drží do COMMIT, takže dva procesy nezaloží dvě otevřené sady.
       najdi collecting sadu se stejným rozsahem a message_ref před deadline_at.
       našla se: připoj fragment k ní.
       collecting se nenašla. Nejdřív sada timed_out se stejným prokázaným message_ref:
          tato větev je před větví complete a conflict.
          k sadě se nepřipojuj. Její stav ani obsah se nemění.
          Nová isolated nevznikne, protože message_ref je prokázaný.
          Nová collecting se stejným message_ref nevznikne.
          Payload tohoto doručení zůstane.
          Doručení se neskládá a dekodér se nevolá.
          Eviduje se jako nepřiřazené a vyžadující samostatné vyhodnocení.
          Platí, dokud samostatný PoC neprokáže bezpečné zacházení
          a nebude přijato nové rozhodnutí. COMMIT.
       timed_out se nenašla a existuje complete nebo conflict se stejným message_ref:
          k sadě se nepřipojuj. R32 se nepoužije.
          Jak se doručení eviduje, jestli vznikne nová sada a jestli se dekóduje,
          schválená pravidla neurčují. Je to otevřená otázka, ne nové rozhodnutí.
          Payload z kroku 1 zůstane.
       nenašla se žádná sada s tímto message_ref: SAVEPOINT set_insert,
          INSERT collecting s tímto message_ref a group_key.
       Jedinečný index collecting sady je pojistka zámku v prokázaném rozsahu.
       unique_violation: ROLLBACK TO SAVEPOINT set_insert, znovu SELECT vítězné sady.
          Vítěz je stejná identita a pořád collecting před deadline_at: připoj k němu.
          Vítěz je timed_out: větev timed_out výše, dřív než complete a conflict.
          Vítěz je complete nebo conflict: otevřená otázka výše. R32 se nepoužije.
             K sadě se nepřipojí. Payload z kroku 1 zůstane.
 5. Isolated zakládá jen krok 3, pro doručení bez prokázaného message_ref.
       Ukončenou sadu rozhoduje krok 4.
 6. Připojení k collecting sadě s prokázaným message_ref:
       index v sadě ještě nemá řádek first:
          INSERT ingest_fragments delivery_role = first, vlastní payload_id.
       stejný content_hash: další řádek delivery_role = repeat,
          vlastní payload_id a received_at. Řádek first se nemění.
       jiný hash: další řádek delivery_role = conflict, sada conflict,
          ingest_rejections fragment_conflict. Řádek first a jeho payload zůstanou.
          Dekodér se nevolá.
 7. Když fragmenty uvádějí různý expected_count, collecting sada je conflict
    a dál se neskládá.
 8. Když jsou přítomné všechny indexy 0 .. expected_count-1 jako řádky first
    (nebo zdroj označil konec a indexy tvoří souvislou řadu od nuly):
       slož bajty řádků first v pořadí indexů do ingest_payloads, origin = assembled,
       sada complete,
       složený payload vstupuje jednou do transakce přijaté zprávy.
       msg_key složené zprávy je prokázané message_ref.
       Hash složeného těla msg_key není.
COMMIT
```

Budoucí možnost, ne součást současného postupu: rozpoznání opakovaného doručení u `isolated` bude možné až po samostatném PoC, které prokáže stabilní identitu téhož logického fragmentu napříč opakovanými doručeními. Identifikátor jednoho transportního přenosu nestačí.

`repeat` a `conflict` databáze přijme jen tehdy, když je sada v okamžiku vložení nebo změny role `collecting`. `UPDATE` ostatních sloupců fragmentu, nebo zápis stejné role, stav sady znovu nezkoumá. Po vložení řádku `conflict` postup sady teprve přepne na `conflict`.

Neúplná sada s prokázaným `message_ref` zůstane `collecting`. Worker po `deadline_at` nastaví `timed_out`, zapíše `ingest_rejections` s důvodem `fragment_timeout` a dekodér nezavolá. `INGEST_FRAGMENT_TIMEOUT` platí jen pro tyto skládané sady s prokázanou identitou. Sada `isolated` tento limit nemá a do `collecting`, `complete`, `conflict` ani `timed_out` nepřejde. Chybějící fragment se nulami nedoplňuje. Nejvyšší přijatý index se nepovažuje za důkaz, že zpráva je celá: bez `expected_count` nebo příznaku konce od zdroje sada do `complete` nepřejde.

### Scénář opožděného fragmentu

1. Přijde fragment s `group_key = G` a bez prokázaného `message_ref`. Dostane sadu 10 se stavem `isolated` a právě jeden logický fragment. Sada není `collecting` a dekodér ji nedostane.
2. Další fragment se stejným `group_key` se podle klíče nehledá a ke sadě 10 se nepřipojí. Dostane vlastní sadu 11, také `isolated`. Collecting sada nevznikne.
3. Další doručení se stejným `group_key`, `source_message_ref`, indexem, stejným i odlišným hashem, blízkým časem nebo identitou jednoho transportního přenosu ke sadě 10 nepatří. Vznikne nová sada `isolated` s právě jedním logickým fragmentem, řádkem `first` a vlastním `payload_id`. `repeat` se nepoužije. Odlišný hash sadu 10 na `conflict` nezmění, změněný obsah nepřijme a oba payloady zůstanou.
4. Když PoC prokáže rozsah `message_ref` a zdroj ho posílá na každém fragmentu, fragmenty se stejným prokázaným `message_ref` se skládají do jedné sady `collecting` před `deadline_at`. Fragment s jiným prokázaným `message_ref` se k ní nepřipojí. Dokud rozsah prokázaný není, `source_message_ref` sadu nespojí. Když prokázaný rozsah platí jen v rámci transportu, je transport součást identity.

`group_key` se tím nestává globálně jedinečným. Bez prokázaného `message_ref` se fragmenty podle něj neskládají, ani dokud žádná sada neskončila. Payload izolovaného fragmentu zůstane.

Rozlišení:

| Pojem | Co to je |
| --- | --- |
| identita pokusu o zprávu | `ingest_fragment_sets.id` |
| identifikátor od zdroje | `group_key`. Rozsah jedinečnosti není známý a ke skládání se nepoužije |
| prokázaná identita celé zprávy | `message_ref` sady, jen po PoC, který prokáže rozsah. Když rozsah platí jen v transportu, je transport součást identity. Jinak NULL. `source_message_ref` je text od zdroje a sady nespojuje |
| identita jednoho doručení fragmentu | řádek `ingest_fragments`: vlastní `payload_id`, index, sada, `received_at`, `delivery_role` |
| pořadí | `fragment_index` uvnitř jedné sady |
| opakované doručení fragmentu | U `collecting` s prokázaným `message_ref` je to další řádek `repeat` se stejným indexem a `content_hash`, vlastním `payload_id` a `received_at`. U `isolated` se `repeat` nepoužívá. Každé nové doručení bez prokázaného `message_ref` je nová sada `isolated`, jeden řádek `first` a vlastní `payload_id`. Shoda `group_key`, `source_message_ref`, indexu, hashe, času ani identity transportního přenosu sadu nepřiřadí a `repeat` nevytvoří. Odlišný hash je další `isolated`. Původní sada se na `conflict` nezmění, změněný obsah nepřijme a oba payloady zůstanou |
| nejednoznačný fragment | stav `isolated`. Právě jeden logický fragment, jeden řádek `first` a vlastní `payload_id`. Do `collecting`, `complete`, `conflict` ani `timed_out` nepřejde, `repeat` se nepoužije, jiný fragment nepřijme, dekodér ho nedostane |
| stavy skládání | `collecting`, `complete`, `conflict` a `timed_out` jen u sady s prokázaným `message_ref` |

Ochrana proti záměně:

- `group_key` je jen údaj od zdroje. Jeho shoda ani rozdíl samy o sobě neurčují identitu zprávy ani příslušnost fragmentu k sadě,
- příslušnost fragmentu ke skládané sadě určuje jen prokázaný `message_ref` v jeho prokázaném rozsahu. Fragment jiného prokázaného `message_ref` je jiná sada,
- když je `message_ref` prokázán a odpovídá existující sadě `collecting`, samotný rozdíl `group_key` není důvod k odmítnutí fragmentu ani k založení jiné sady,
- když `message_ref` prokázán není, každé nové doručení vytvoří vlastní sadu `isolated` bez ohledu na shodu či rozdíl `group_key`,
- fragment jiného `ingest_source_id` se do sady nepřipojí, i když uvede stejné `group_key`,
- v `collecting` sadě s prokázaným `message_ref` je stejný index a `content_hash` řádek `repeat` a počet odečtů se nemění; jiný hash je `conflict` a sada se uzavře bez dekódování,
- doručení bez prokázaného `message_ref` se neskládá. Shoda `group_key`, `source_message_ref`, indexu, hashe, času ani identity transportního přenosu ho k existující sadě `isolated` nepřiřadí a `repeat` z ní neudělá,
- jiný `content_hash` u `isolated` není `repeat` ani `conflict`. Sada změněný obsah nepřijme, nové doručení je další `isolated` a oba payloady zůstanou,
- po `timed_out` sady s prokázaným `message_ref` platí větev kroku 4, vyhodnocená před `complete` a `conflict`: původní sada zůstane, doručení se nepřipojí, nevznikne `isolated` ani nová `collecting`, payload zůstane, neskládá se, dekodér ho nedostane a eviduje se jako nepřiřazené. U `complete` a `conflict` se fragment k sadě nepřipojí. R32 se na ně nevztahuje a další zacházení je otevřená otázka,

`INGEST_FRAGMENT_TIMEOUT` se číselně doplní, až PoC ukáže, jestli vybraný model vůbec fragmentuje, jestli posílá identifikátor celé zprávy, jaký má rozsah `group_key` a jak rychle zbytek posílá. Číslo se použije jen u skládané sady s prokázaným `message_ref`. Do výsledku PoC se `message_ref` ke skládání nepoužije a `group_key` ho nenahradí. ESP dávkuje celé rámce. Dávka není fragmentace a touto cestou nejde.

## Dekódované hodnoty (koncentrátory)

### Adaptér

- Pro každého partnera, včetně ACRIOS, převede formát na kanonický záznam `decoded`: `external_meter_ref`, `source_measured_at`, `source_time_kind`, `access_number` (pokud ho zdroj má), `reading_kind` a `values` s veličinou a jednotkou.
- Má verzi (`adapter_version`) a testy na vzorových zprávách, které dodal PoC nebo výrobce. Vzor, který PoC nepřinesl, se v testu nevymýšlí.
- Neznámé pole nebo jednotka znamená stav `invalid` s uloženým původním payloadem. Žádný odhad a žádný doplněný rámec.
- Neznámý `external_meter_ref` znamená stav `unknown_meter`. Pozorování / payload se může uchovat pro pozdější ruční mapování; **automaticky se nezakládá** `meters` ani `meter_external_ids`.
- Neznámý identifikátor koncentrátoru měřidlo ani zařízení nezaloží. Payload zůstane. Příjem má `device_attribution = unattributed`.

### Omezení dekódovaných dat

Bez rámce a bez `access_number` nelze:

- rozhodnout, že JSON a rádiový telegram jsou totéž vysílání,
- spočítat `frame_hash` ani doplnit RSSI, který zdroj neposlal,
- odlišit nový telegram se stejnou hodnotou od staršího podle času nebo podle shody hodnoty,
- použít okno W. To patří jen surovému rámci.

Korelace níže je proto jen záznam shody, ne sloučení odečtů.

### Idempotence a deduplikace

Šest věcí se nesmí slít do jednoho sloupce:

| Věc | Čím se pozná | Čím se nepozná |
| --- | --- | --- |
| zpráva | prokázané `(ingest_source_id, msg_key_namespace, msg_key)` | hash, `device_id`, čas, hodnota |
| položka | `(…, item_index)` v `ingest_message_keys` | ostatní položky téže zprávy |
| položka zprávy | prokázaná zpráva plus `item_index`, jinak `id` pozorování | `source_measured_at`, `content_hash` |
| doručení | `ingest_receipts.id` | shoda obsahu |
| měření, ze kterého vznikl odečet | `source_key = vobs:<decoded_observation_id>` | čas ani hodnota |
| čas měření | `source_measured_at` | není unikátní. Přesnost ACRIOS není známá |
| opakované doručení | prokázaná stejná zpráva a stejná položka | shoda času, hodnoty nebo hashe |
| nejistota stejného obsahu | stejný `content_hash`, stav `uncertain` | není `duplicate` a druhé pozorování nemaže |
| konflikt dvou hodnot | dvě různé položky, stejné měřidlo, stream a čas, jiná hodnota | nepřepíše původní odečet ani pozorování |

1. **Nová položka** vloží payload, příjem v měsíci `server_received_at` a nové `decoded_observations`. Pozorování se vloží dřív, než se zkouší odečet. `ON CONFLICT` na indexu odečtu pozorování nesmaže.
2. **Prokázané opakované doručení** je případ 1. Nové pozorování ani odečet nevznikne.
3. **Stejný `content_hash` bez prokázaného identifikátoru:** druhé pozorování zůstane se stavem `uncertain`. Není to `duplicate_delivery`. Druhý odečet nevznikne. První pozorování se nemění.
4. **Stejný text `msg_key` v jiném namespace:** stav `id_collision`. Pozorování se vloží. `delivery_count` se mezi transporty nesčítá. Když by druhý odečet byl další aktivní kumulativní bod ve stejném čase, platí index projekce a pozorování zůstane.
5. **Stejný čas a stejná hodnota** v nové položce: stav `unresolved`. Oba řádky zůstanou. Není to důkaz stejného měření.
6. **Stejný čas a jiná hodnota:** stav `conflict`. Původní odečet se nepřepíše. Druhé pozorování zůstane. Administrátor dostane upozornění.
7. **Stejná hodnota v jiném čase** a bez shody hashe, která by položku označila `uncertain`: dvě pozorování a dva odečty. Blízké časy se neslučují.
8. Index `meter_readings_vendor_time_guard` jen brání dvěma aktivním kumulativním bodům v jednom čase. Když insert odečtu narazí, vrátí se jen ten insert. Pozorování zůstane `unresolved`, `conflict` nebo `uncertain`.
9. Administrátor s auditem buď nechá jeden odečet a obě pozorování, nebo první odečet označí `superseded_at` a z druhého pozorování vznikne oprava. Dva aktivní kumulativní body ve stejném čase nevzniknou. R15 se tím nemění: člen dál vidí aktivní kumulativní stav.
10. `measurement_ref` se vyplní jen identifikátorem, který zdroj skutečně poslal. Unikátní constraint na něm není, dokud PoC neukáže jeho rozsah.
11. Pravidla platí uvnitř jednoho streamu. `vendor:acrios` a `vendor:<jiný kód>` se neslučují. Dva koncentrátory téhož partnera sdílejí stream `vendor:<kód>`. Jejich příjmy zůstávají oddělené podle `ingest_source_id`.

Dokud není pozorování `accepted`, odečet nevznikne. Spotřeba a hodnota pro R15 se tím nepohnou. Původní pozorování zůstane dohledatelné po dobu retence pozorování. Souhrn původu odečtu, který vznikl, je v `reading_provenance`.

### Korelace se surovými telegramy

Stejné rádiové vysílání může přijmout ESP (raw) i koncentrátor (decoded), a to i když oba nesou značku ACRIOS. Raw a decoded se **neslučují do jednoho odečtu**, protože bez ACC a rámce nejde bezpečně rozhodnout, že jde o stejný telegram. Koncentrátor, který předá rámec, je ve streamu `radio` a slučuje se podle `frame_hash`. Koncentrátor, který předá jen hodnoty, je ve `vendor:<kód>`.

- Každý stream má vlastní odečty.
- Shoda se zaznamená jen v tomto případě: dekódovaná data obsahují čas z hodin měřidla nebo ACC a stejné měřidlo má odečet z rádia se stejným časem nebo ACC a stejnou hodnotou. Odečty se propojí jako vzájemné potvrzení, žádný se nesmaže.
- Korelace slouží ke kontrole kvality a jako podklad pro přechod zdroje.

## Preferovaný zdroj

Každé měřidlo má v každém okamžiku právě jeden přiřazený stream (`meter_source_assignments`). Výpočet spotřeby a postup přechodu popisuje [database-design.md](database-design.md#zdroje-odečtů).

- Ingest ukládá odečty ze všech streamů. Přiřazení rozhoduje jen o tom, co se použije pro spotřebu, grafy a pohled člena.
- Mezery přiřazeného streamu se **nedoplňují** z jiného streamu. Přes mezeru se spotřeba spočítá z kumulativních hodnot přiřazeného streamu a interval se označí.
- Systém zdroj sám nepřepíná. Když přiřazený stream mlčí déle než `SOURCE_SILENCE_ALERT` (návrh 24 h) a jiný stream měřidlo dodává, vznikne anomálie s návrhem přechodu.
- Přechod se navazuje na poslední kumulativní stav starého streamu a první stav nového. Nesplněné kontroly přechod zablokují do potvrzení administrátorem. Vše jde do auditu.

## Dekódování

Stav k 1. 1. 2027: základní wmbusmeters **3.1.1** je laboratorně ověřený v rozsahu z 26. 12. 2026. Zdrojový driver `sontex868` a build context vlastního image jsou v repozitáři. Vlastní image `infrastructure-sjv/wmbusmeters:3.1.1-sontex868` byl **SESTAVEN** 31. 12. 2026 na aktuálním produkčním VPS po opravě závislosti Zlib a chyby SIGPIPE 141, včetně upstream testů v buildu. Toto sestavení ještě neobsahuje mapování zbývajících 23 obsahových bajtů z 1. 1. 2027. Runtime smoke test `--help`, `--version` a dostupnost driveru `sontex868` v `test-wmbusmeters.sh` **prošly** 31. 12. 2026. Poslední samostatný `test-wmbusmeters.sh` téhož dne veřejný upstream Sontex telegram úspěšně dekódoval a driver test skončil **PASS**, včetně `set_date` = `01.07.`. Historicky dřívější pokus téhož dne skončil na `set_date` s výstupem `BAD_RULE_SET_DAY(...)`; ten pokus není aktuální výsledek. Skutečné SJV telegramy měřidla `21771942` mají porovnaná HCA pole a roční reset, ale jejich bajty v repozitáři nejsou a úplné dekódování 101 obsahových bajtů na sestaveném image zůstává **NEOVĚŘENO**. Laboratorní build, smoke test a veřejný upstream telegram nejsou ověřením produkční dekódovací pipeline. Runtime decode worker **NEIMPLEMENTOVÁNO**. Žádný dekódovací provoz není nasazený. Samotná image není funkční integrační pipeline. Cesta příjmu končí `raw_telegrams` → `decode_queue`. `raw_telegram_daily` není zdroj `decode_queue`. Apator a Sontex mají oddělené dekódovací a ukládací postupy. Sontex HCA registry 48–65 jsou historický profil, ne denní, měsíční ani kumulativní spotřeba, a nesmějí se ukládat do `meter_installations.initial_value` ani `meter_readings`. Historický stav 26. 12. 2026 image ještě nesestavil. Laboratorní výsledky, CRC, Sontex profil, Set day a sestavení image: [wmbusmeters-sontex.md](wmbusmeters-sontex.md).

- Budoucí worker má brát `decode_queue` přes `FOR UPDATE SKIP LOCKED`. Hex telegram, driver a AES klíč nesmějí jít dekodéru jako argumenty procesu. Šifrovaný telegram a klíč patří jen do `stdin:jsonl` knihovnou ověřeného připnutého image. Toto spuštění zatím není. Řádek fronty vložil přijímající proces. Budoucí worker ho po vyčerpání pokusů smaže. Runtime worker zůstává **NEIMPLEMENTOVÁNO**.
- Existující AES lookup a dešifrování klíčů: budoucí decode worker vybere šifrovanou obálku podle uloženého raw telegramu. `time_uncertainty_ms` není sloupec `raw_telegrams`; patří zakládajícímu receiptu `ingest_receipts` se stavem `accepted`. `sjv_worker` dnes `ingest_receipts` nečte. Ingest k jednomu raw telegramu legitimně uloží právě jeden receipt `accepted`; `duplicate` a `duplicate_delivery` jsou pozdější doručení. `sjv_raw_telegram_capture_time` vrátí `captured_at`, `time_source` a `time_uncertainty_ms` jen při právě jednom accepted receiptu a shodě času s telegramem. Worker lookupu předá jen identifikaci raw telegramu a `partition_month`. `sjv_worker` tabulku `meter_aes_keys` přímo nečte; obálku dostane jen přes `EXECUTE` na `sjv_meter_aes_key_for_raw_telegram`. Tato funkce uvnitř zavolá `sjv_raw_telegram_capture_time` a workeru nedovolí dodat vlastní čas ani nejistotu. Přímý časový lookup `sjv_meter_aes_key_for_time` worker volat nesmí. Čas pozdějšího dekódování se nepoužije. `server_only`, chybějící čas, chybějící jistota času, chybějící nebo záporná `time_uncertainty_ms`, interval nejistoty přes hranici platnosti nebo nedoložený počátek platnosti automatický výběr klíče odmítnou. Lookup vrací obálku oprávněnému `sjv_worker`. Od migrace 0043 role `sjv_decode_d5` obecnou funkci `sjv_meter_aes_key_for_raw_telegram` volat nesmí. D5 načte telegram jen přes `sjv_decode_d5_load_telegram` a AES obálku jen přes `sjv_decode_d5_aes_key_for_raw_telegram` pro allowlistované telegramy `3082` a `7447`. Obálku rozbalí `sjv_keys.load_kek` a `sjv_keys.decrypt_meter_key`. ESP32 klíč neobsahuje a telegram nedešifruje. Lookup rozhraní worker samo nespouští.
- Nová projektová vrstva předávání klíče dekodéru je knihovna `app/backend/sjv_decode`. Role připojení musí být `sjv_worker`. Produkční `decode_raw_telegram` nepřijímá KEK ani cestu ke KEK od volajícího. Produkční KEK načte jen knihovna přes `load_kek()`. JSONL pole `format` je `wmbus`. Připnutý `command_handler.cc` commitu `80ea82184569412d53060037ed8e9bd3af1b6b05` bere `wmbus` jako Wireless M-Bus a `mbus` jako drátový M-Bus. Deklarovaný cíl je image `infrastructure-sjv/wmbusmeters:3.1.1-sontex868` a verze `3.1.1`. `SubprocessDecoder` tuto identitu neověřuje. Návrat JSON z libovolného příkazu z něj nedělá produkční dekodér. Dokud knihovna nespustí a neověří připnutý image, produkční cesta před lookupem AES obálky a před dešifrováním skončí `decoder_unverified` a reálný AES klíč neověřenému programu nepředá. `decoder_identity_verified` a `eligible_for_storage` knihovna nastaví jen podle vlastního ověření, ne podle identity dodané volajícím. Veřejné API balíčku `sjv_decode` neexportuje konstrukci JSONL s AES klíčem. Volající přes toto API nezíská JSONL s libovolně předaným AES klíčem. Produkční balíček neposkytuje obecnou funkci, která by přijala libovolný AES klíč a předala ho libovolnému dekodéru. Skutečný AES klíč smí produkční cesta předat jen budoucímu knihovnou ověřenému dekodéru. Izolovaná testovací cesta je v `app/backend/tests/sjv_decode_isolated.py`, není produkční API, neprovádí `sjv_meter_aes_key_for_raw_telegram`, nepřijímá produkční DB spojení a pracuje jen s testovacími daty a allowlistem testovacích AES klíčů. Testovací klíče se nesmějí shodovat s potvrzenými produkčními klíči. Nulový 16bajtový AES klíč je v projektu potvrzený produkční klíč, proto ho testovací cesta dekodéru nepředá. AES klíč patří jen do JSONL na stdin, ne do argumentů procesu, prostředí, `.env`, Compose, build contextu ani uloženého souboru. Po použití se přepisuje jen `bytearray`. Immutable `bytes` a `str`, včetně JSONL řádku, nelze spolehlivě vynulovat; vrstva netvrdí, že jsou vymazané všechny kopie klíče. Nulový AES klíč zůstává platný produkční klíč a serializuje se jako hex nuly, ne jako `NOKEY`. JSON výstup se validuje. Dekódovaný `driver` musí odpovídat `meters.driver` a dekódované `id` musí odpovídat `meters.wmbus_id`; chybějící nebo jiná identita výsledek odmítne. Výsledek s `warning` nebo částečným dekódováním je `complete = false` a `eligible_for_storage = false`. Chybové kódy neobsahují klíč ani jeho hex podobu. Sontex je jen driver `sontex868`. Apator jsou vodoměrné drivery `apator08`, `apator162`, `apator172` a `apatorna1` z wmbusmeters 3.1.1. Jiný driver skončí `unknown_driver`. Importní fixture 97 měřidel sloupec `driver` nemá a produkční hodnoty `meters.driver` tento zápis nečetl. Zdroj wmbusmeters 3.1.1 pole `stateless` nečte, proto ho požadavek neposílá. Každý požadavek má běžet v jednorázovém procesu s jedním JSONL řádkem, aby se hodnoty z dřívějšího telegramu téhož měřidla nepřenášely cache dekodéru. `docker_wmbusmeters_run()` zůstává jen pro smoke test a veřejný `NOKEY` telegram; stdin ani šifrovaný telegram nepřijímá. Tato vrstva Docker nespouští a `docker.sock` nemountuje.
- Offline D5 validace skutečných telegramů `3082` a `7447` je ve zdrojovém kódu `sjv_decode.d5`. Používá roli `sjv_decode_d5`, offline launcher a read-only transakci. Identitu a allowlist ověří databázové D5 funkce. Access number čte z vráceného `canonical_frame` stejným pravidlem jako ingest. Produkční `decode_raw_telegram` nevolá a výsledky nezapisuje. Runtime D5 na kandidátním image zůstává **NEOVĚŘENO**.
- Budoucí decode worker a ukládání výsledků zůstávají **NEIMPLEMENTOVÁNO**. Worker má brát `decode_queue`, volat tuto vrstvu a teprve potom zapisovat `meter_readings` nebo Sontex HCA. Runtime worker, produkční backend image a schválené spuštění připnutého image s `stdin:jsonl` zatím nejsou. Plánovaný `sjv-worker` nemá Docker socket; to je současná schválená architektura. AES klíče nesmějí být v build kontextu wmbusmeters, argumentech příkazové řádky, logách ani trvale ukládaných dekódovacích souborech, tmpfs, `.env`, Compose ani firmwaru.
- Čas odečtu (`measured_at`):
  - čas z hodin měřidla, pokud ho telegram obsahuje a je věrohodný (`time_basis = meter_clock`),
  - jinak `anchor_at` telegramu (`capture_estimate`).
- **Kontroly věrohodnosti** proti efektivní řadě téhož streamu se rozlišují podle druhu měřidla:
  - u monotónních měřidel, například vodoměrů, kumulativní hodnota neklesá,
  - Sontex `current_consumption_hca` je roční čítač a po novoročním resetu začíná znovu. Pokles tohoto ročního HCA čítače se automaticky nepovažuje za chybu ani za zápornou spotřebu,
  - `consumption_at_set_date_hca` je samostatná hodnota HCA při posledním Set day a není totéž co `current_consumption_hca`,
  - registry 48–65 jsou historický profil Sontex. Profil není měsíční spotřeba, není denní odečet a není kumulativní ani intervalový odečet,
  - profil 48–65 nesmí plnit `meter_installations.initial_value` a nesmí se zapisovat do `meter_readings`,
  - historické HCA hodnoty včetně profilu 48–65 patří do HCA úložiště migrace 0036, ne do kumulativní řady vodoměru,
  - nulové historické HCA hodnoty jsou platná měření,
  - přírůstek nepřekročí `max_flow_per_hour`.

  Laboratorní evidence Sontex HCA je v [wmbusmeters-sontex.md](wmbusmeters-sontex.md). Migrace 0036 je ve zdrojovém kódu a izolovaně ověřená 30. 12. 2026. Poskytuje HCA úložiště, sama však nezavádí runtime writer pro ukládání dekódovaných Sontex telegramů. Izolované ověření není produkční nasazení ani důkaz, že tyto objekty existují na živé DB. Runtime Sontex decoder/writer zůstává **NEIMPLEMENTOVÁNO**. Provozní potvrzení resetu čeká na telegram 1. 1. 2027. Toto rozlišení nemění schválený datový kontrakt R39.

  Porušení u monotónního měřidla nebo překročení `max_flow_per_hour` znamená `quality = suspect`, příznak a anomálii. Odečet se uloží, ale do spotřeby se nezapočte, dokud administrátor nevyplní `accepted_at`. Hodnota se tím nemění. Pokles ročního HCA čítače po resetu tuto automatickou klasifikaci nespouští.
- `decoder_version` a u dat z adaptéru i `adapter_version` se ukládají k odečtu v okamžiku, kdy hodnota vznikla. Opětovné dekódování je případ 5 v [Pět případů, které se nesmí slít](#pět-případů-které-se-nesmí-slít): druhý aktivní odečet nevznikne.
- Výsledky: `decoded`, `no_key`, `failed`.

## Monitoring zařízení a měřidel

Schválený model: [R41](decisions.md) (M1–M18, N1–N5). R7, R31, R36, R37-O2 a R39 beze změny.

### Přijímače (ESP telemetrie / heartbeat / events)

- `devices.last_seen_at` se aktualizuje při každé zprávě a heartbeatu.
- Worker každou minutu vyhodnotí nepřítomnost heartbeatu déle než trojnásobek intervalu: zapíše **faktum** do `device_events` a po COMMIT otevře/aktualizuje `alert_instances` (`receiver_offline`); notifikace jen přes `notifications` s `alert_instance_id` (R41/M1–M3).
- Heartbeat obsahuje (reportování, ne auto-alert na frontu):
  - hloubku fronty a nejstarší neodeslanou zprávu,
  - počet zahozených zpráv (dle R37-O2 MUST být 0 u nepotvrzených),
  - verzi firmware,
  - sílu signálu / síť,
  - stav NTP,
  - diagnostiku filtru výrobců.
- Automatické alerty na růst ESP fronty se **nezavádějí** (R41/M11).
- Taxonomie výpadků (nezaměňovat příčiny): `receiver_offline`, `uplink_degraded`, … (R41/M9).
- U koncentrátoru bez ESP heartbeatu se poslední kontakt bere z posledního příjmu; verze firmware z payloadu → `device_firmware_history`. Stavová zpráva ACRIOS určí PoC.

### Pokrytí a ticho měřidla

- Žádná pevná vazba meter→jeden přijímač. `meter_coverage_expectations`: skupinové (budova/zóna) i individuální; individuální má přednost; `valid_from`/`valid_to`; vrstvy očekávané / historicky ověřené / aktuálně dostupné (R41/N1).
- Online přijímač **nedokazuje** rádiové pokrytí.
- `meter_silent` vyžaduje absenci příjmu v okně **a** dostupnost očekávaného pokrytí; jinak klasifikovat výpadek přijímače/uplinku, ne ticho měřidla.
- Multi-capture zůstává v `capture_device_ids`.

### Diagnostika měřidel (dekód, ne ESP telemetrie)

- Jen evidovaná SJV měřidla (R7). Neznámá se neukládají. Historické měřidlo zůstává v `meters`; jeho nové telegramy do příjmu nevstupují.
- Oddělené kotvy M17: poslední přijatý; poslední validní s CRC; poslední úspěšně dešifrovaný.
- Stav rozpoznání položky M18: `decoded` / `raw_uninterpreted` / `unsupported` / `invalid`.
- Monitoring MUST NOT vyžadovat neomezené raw; dlouhodobý přehled respektuje R39 M4 (R41/N5). E1–E3 přijímačů na R39 M4 nečekají.
- Metrologické termíny (R31) nezakládají technické alerty.

### Administrace

- Technická diagnostika, alerty a notifikace jen **admin** (R41/M12). Role `technician` se nezavádí.
- U měřidla: přiřazený stream, coverage expectations, zařízení z `capture_device_ids`, diagnostický stav.
- U zařízení: fronta (informativní), boot, epocha, posun hodin, telemetrie, events, otevřené alerty.

## Testy

- **Simulátor zařízení** (MQTT i HTTPS) přehrává zaznamenané skutečné telegramy včetně zpoždění, výpadků, ztracených ACK, restartů a výpadku collectoru při zaplněné frontě brokeru.
- **Deduplikace:**
  - paralelní transakce, dvě i více zařízení se stejným telegramem: jeden telegram, N příjmů, jeden odečet,
  - stejný `msg_key` dvou různých `ingest_source_id` jsou dvě zprávy,
  - stejný text `msg_key` na MQTT a HTTPS při `msg_key_scope = transport` jsou dvě doručení a stav `id_collision`,
  - stejný `content_hash` bez prokázaného identifikátoru je `uncertain`, dvě pozorování a žádné tiché sloučení,
  - přetočení `access_number`, stejné hodnoty v různých telegramech,
  - pozdní doručení: příjem leží v měsíci svého `server_received_at`, i když telegram má starší `partition_month`, a na telegram není cizí klíč,
  - kotva `server_only` se shodou do 60 dní nepřipojí příjem ke staršímu telegramu a odečet nezaloží,
  - `server_only` bez shody odečet nezaloží,
  - `suspect_replay` se od `probable_duplicate` liší a taky odečet nezaloží,
  - property-based testy (Hypothesis).
- **Čas:**
  - opakované odeslání téže položky v různých časech dává stejný `captured_at_est`,
  - položka z předchozího bootu,
  - broker držel dávku hodinu,
  - hodiny zařízení v budoucnosti,
  - regrese `boot_counter`,
  - virgin (`provisioned_once=0`) + factory authorize: nové `instance_id` jen P0–P11; provisionované (`provisioned_once=1`) + vymazané/poškozené NVS: `IDENTITY_LOST` / `UNSAFE` bez auto-mintu ([R37-O3](decisions.md)).
- **Idempotence:** opakované `evaluate_item` stejné TX1 trojice vrátí stejný receipt short-circuitem (bez dalšího zápisu). `sjv_ingest.recovery` vybere `ingest_payload_items` bez receiptu a volá totéž `evaluate_item`; one-shot CLI je `python -m sjv_ingest.recovery`. Periodický worker / timer a historický backfill nejsou. Ztracený ACK po COMMIT TX2 vede k novému transportnímu doručení přes `accept` (nový `payload_id`); při shodném prokázaném `msg_key` a `item_index` je další příjem `duplicate_delivery` a `delivery_count` + 1 — oddělená cesta od TX1 recovery. Dvě položky jednoho `msg_key` se při prvním doručení obě zpracují. Souběžné evaluate stejné TX1 položky nechají jeden receipt. Stejné tělo bez identifikátoru má druhé pozorování.
- **Fragmenty:** každé nové doručení fragmentu bez prokázaného `message_ref` dostane vlastní sadu `isolated`, nikdy `collecting`, jeden řádek `first`, vlastní `payload_id` a dekodér ho nedostane. Není to `repeat`. Stejný `group_key`, `source_message_ref`, index, hash, čas ani identita jednoho transportního přenosu ho k existující sadě nepřiřadí. Test, který by z toho udělal `repeat`, selže. Shoda indexu a hashe sama `repeat` nevytvoří. Odlišný hash u `isolated` `conflict` nevytvoří: vznikne další `isolated`, původní sada změněný obsah nepřijme a oba payloady zůstanou. `repeat` a `conflict` vzniknou jen v `collecting` sadě s prokázaným `message_ref`: stejný index a `content_hash` je další řádek `repeat` s vlastním payloadem a časem, jiný hash je `conflict` jen v této sadě. Neúplná prokázaná sada a timeout jen u ní. Fragment cizího `ingest_source_id` se nepřipojí. Samotný rozdíl `group_key` při shodném prokázaném `message_ref` existující sady `collecting` fragment neodmítne a jinou sadu nezaloží. Bez prokázaného `message_ref` vlastní `isolated` vznikne i při rozdílném `group_key`. Po `timed_out` se další fragment k této sadě nepřipojí, původní sada se nezmění, nové doručení s prokázaným `message_ref` nevytvoří `isolated` ani novou `collecting`, jeho payload zůstane, dekodér ho nedostane a eviduje se jako nepřiřazené. Dva souběžné vklady prokázaného `message_ref` nezaloží dvě otevřené `collecting` sady a fragment nezahodí. `message_ref` bez zapsaného rozsahu sadu nespojí. `source_message_ref` samo sadu nespojí. Retence smaže fragment dřív než sadu, na kterou ještě ukazuje.
- **Dekódovaná data:** opakované poslání prokázaného identifikátoru, stejný hash bez identifikátoru jako `uncertain` se dvěma pozorováními, stejný čas a stejná hodnota jako `unresolved`, stejný čas a jiná hodnota jako `conflict`. V obou konfliktech zůstanou obě pozorování a druhý odečet nevznikne. Stejná hodnota v jiném čase jsou dva odečty. Korelace s rádiem bez sloučení, JSON bez vyrobeného rámce.
- **Pět případů:** opakované doručení prokázaného identifikátoru, dva koncentrátory se stejným rámcem, nový telegram se stejnou hodnotou a jiným `access_number`, fragmenty s prokázaným `message_ref` jako jedna sada `collecting` a každé doručení bez něj jako nová sada `isolated`, ne jako `repeat`, opětovné dekódování se stejnou i jinou hodnotou. Deduplikace podle samotné hodnoty, samotného času nebo samotného hashe musí v testu selhat, pokud by sloučila různá měření.
- **Identita zařízení:** výměna IMSI ponechá `device_id` a historii. Stejné IMSI u jiného zařízení je konflikt a zařízení se nezaloží z těla zprávy.
- **Preferovaný zdroj:**
  - přechod s úspěšnou kontrolou,
  - zablokovaný přechod (pokles hodnoty, nereálný průtok),
  - přechod do minulosti s přepočtem,
  - souběžné odečty dvou streamů nikdy nezdvojí spotřebu.
