# Návrh firmware ESP32

Pouze návrh. Firmware se zatím neimplementuje. Umístění (`app/firmware/` nebo samostatný repozitář) se rozhodne při schválení implementace.

Protokol (topics, formát zpráv, ACK, config) je závazně popsaný v [data-ingestion.md](data-ingestion.md). **Trvalá reference datového kontraktu a požadavků na přijímač:** [data-contract.md](data-contract.md). Tento dokument popisuje jen chování vlastního ESP.

## Místo v datové architektuře

Firmware je jeden vstup, adaptér `esp_v1`, a posílá surové wM-Bus rámce do společného kontraktu. Není to datový model SJV. ACRIOS a další koncentrátory jím neprocházejí a tento dokument jejich protokol nepopisuje.

Dávka v MQTT je seznam celých rámců. Není to fragmentace jednoho rámce. Každá položka má vlastní `msg_key` a odchází v té podobě, v jaké ji rádio přijalo.

Topic `config` je konfigurace směrem k zařízení. Heslo pro odesílání telegramů na publikování do `config` neopravňuje. Stejné oddělení příjmu a konfigurace platí pro ostatní zdroje ([security.md](security.md#koncentrátory-a-příjem)).

## Neznámé vlastnosti hardwaru

Návrh obecně nepředpokládá jedinou desku. Konkrétní přijímač T-ETH-Elite používá
Ethernet jako primární připojení a T-A7670E jako LTE zálohu ke stejnému MQTT/TLS
ingest rozhraní. Wi-Fi není požadavek tohoto receiveru; u jiného hardwarového
provedení může zůstat variantou uplinku.

Před implementací je potřeba zjistit:

- přesnou revizi desky, rádiový čip (CC1101 nebo jiný) a podporované režimy wM-Bus (T1, C1, S1),
- velikost flash a PSRAM,
- ověřené parametry Ethernetu a LTE (T-A7670E); u jiné desky případně Wi-Fi,
- napájení: síťové, nebo baterie (mění strategii spojení),
- zda konkrétní varianta čipu podporuje flash encryption a secure boot v2,
- přesnost krystalu, tedy drift monotónního času. Měří se v PoC, protože vstupuje do nejistoty času zachycení,
- dřívější firmware LilyGO (zdroj, licence), pokud se z něj něco přebírá. Posílal hex do `wmbus/lilygo/telegram`.

## Volba platformy

Doporučuji **ESP-IDF** (C). Nabízí:

- spolehlivý MQTT klient (`esp-mqtt`) s TLS,
- OTA s rollbackem,
- NVS s šifrováním,
- LittleFS,
- 64bitový monotónní čas `esp_timer_get_time()`.

ESPHome nedává kontrolu nad persistentní frontou a aplikačním ACK. Arduino je možná alternativa, ale s horší kontrolou nad OTA a bezpečností. Ovladač rádia lze případně převzít z existujících open-source projektů pro wM-Bus, po kontrole licence.

## Úlohy (FreeRTOS)

```text
radio_rx ──► frame_check ──► manufacturer_filter ──► queue_append (flash)
                                                          │
uplink (Ethernet/LTE → MQTT TLS) ◄── queue_read ───────────┘
   │  publish dávky QoS 1                     ▲
   └─ ack_handler ── queue_mark_acked ────────┘
heartbeat, time_sync (SNTP), config_handler, ota, watchdog
```

U T-ETH-Elite je uplink Ethernet (primární) nebo LTE (záloha) do MQTT/TLS.
Wi-Fi zde není požadavek. HTTPS není transparentní failover MQTT.

1. **radio_rx:** příjem rámce a RSSI. Ihned se zaznamená reference zachycení: `instance_id`, `boot_counter`, `rx_uptime_ms` a `rx_unix_ms`, ale `rx_unix_ms` jen při synchronizovaném čase.
2. **frame_check:** předběžná kontrola délky a dostupnosti údajů z DLL hlavičky W-MBus (včetně M-field výrobce). Autoritativní validace a kanonizace CRC zůstává na VPS ([data-ingestion.md](data-ingestion.md)). Původní bajty se **nesmějí** měnit; posílá se původní podoba s `fmt` a `crc`. CRC W-MBus ≠ CRC32 záznamu fronty.
3. **manufacturer_filter (1. stupeň):** konfigurovatelný filtr podle **manufacturer ID v M-field** hlavičky (EN 13757 → typicky 3písmenný kód), **ne** podle prefixu výrobního čísla a **ne** podle seznamu konkrétních A-field ID.
   - Výhradní konfigurace je lokální ESPHome YAML na přijímači. Vzdálená konfigurace přes SJV MQTT `config` se pro tento filtr nepoužívá.
   - Seznam povolených výrobců je **rozšiřitelný** (Apator/Sontex nejsou pevný strop architektury).
   - Konkrétní kódy ověřit dekódováním skutečných rámců / EN 13757; do allowlistu se zapisují až ověřené hodnoty. Podle značky měřiče se kódy neodhadují.
   - **Výchozí režim prvního nasazení:** `pass_all` (propustit všechny CRC-validní rámce včetně rámců s neurčitelným výrobcem), dokud není konfigurace ověřena; poté lze zapnout `allowlist`.
   - `allowlist` propustí jen výrobce uvedené v lokálním YAML. Prázdný allowlist v režimu `allowlist` odmítne všechny rámce. V režimu `pass_all` prázdný allowlist výrobce neomezuje. Nečitelný M-field se v režimu `allowlist` odmítne.
   - Změna seznamu výrobců vyžaduje úpravu lokálního YAML, nové sestavení firmware a nahrání do ESP32 (například OTA). Bez aktualizace firmware se seznam nemění.
   - Filtrace probíhá přímo na ESP32 před publikováním telegramů na SJV MQTT, aby se omezil objem přenášených dat.
   - Diagnostika: počty přijatých / povolených / odmítnutých podle výrobce; evidence neznámých manufacturer kódů (agregáty v telemetrii/heartbeatu — přesný JSON po schválení config kontraktu).
   - Odmítnutý rámec se **nezařazuje** do MQTT fronty; povolený se nemění.
   - Filtr **neobsahuje** AES ani dešifrování. Konkrétní výrobní čísla SJV filtruje **jen server**; neznámá ID server **odmítne a neukládá** (R7) — [architecture.md](architecture.md#dvoustupňové-filtrování-w-mbus-schválený-návrh).
4. **queue_append:** zápis do persistentní fronty. Teprve potom se rámec považuje za přijatý k přenosu.
5. **uplink:** odesílání dávek do `batch_max` položek. Čekání na ACK s timeoutem `ack_timeout_s` z `config`. Při výpadku exponenciální backoff s náhodným rozptylem a horní mezí. Před první dávkou po připojení se pošle heartbeat, aby server znal epochu bootu.
6. **ack_handler:** podle `msg_key` označí položky jako potvrzené. Všechny literály application ACK v [data-ingestion.md](data-ingestion.md#ack) (včetně `content_mismatch` a `invalid` dle [R37-O1](decisions.md)) končí potvrzením. MQTT PUBACK to nenahrazuje.

**Nahrazeno:** dřívější náčrt device whitelistu konkrétních M+A (`config.meters`) jako autoritativní filtr měřidel na ESP. Per-meter evidence zůstává na VPS; ESP řeší jen výrobce.

### Laboratorní firmware LILYGO T3S3 + SX1262

Produkční ESP-IDF firmware v tomto repozitáři stále není. Laboratorní ESPHome firmware LILYGO T3S3 + SX1262 (mimo tento repozitář) už první stupeň filtrace podle M-field implementuje:

- výhradní konfigurace je lokální `lilygo-sjv-test.yaml`: `manufacturer_filter_mode` a `manufacturer_allowlist`;
- vzdálená konfigurace přes SJV MQTT se pro tento filtr nepoužívá;
- při změně výrobců se upraví lokální YAML, firmware se znovu sestaví a nahraje do ESP32, například přes OTA; teprve potom filtr používá nový seznam;
- filtr běží na ESP32 po úspěšném sestavení rámce a ověření DLL CRC, před publikováním na `sjv/v1/dev/esp32-test/telegrams`;
- `pass_all` propustí všechny CRC-validní rámce včetně rámců s neurčitelným výrobcem;
- `allowlist` propustí jen výrobce uvedené v lokálním YAML; prázdný allowlist v režimu `allowlist` odmítne všechny rámce a nečitelný M-field se odmítne;
- aktuální schválené nastavení druhého přijímače LILYGO T3S3 + SX1262 je `manufacturer_filter_mode: pass_all` a `manufacturer_allowlist: []`. V režimu `pass_all` prázdný allowlist výrobce neomezuje;
- kódy výrobců jsou tři písmena podle EN 13757 z M-field, ne podle značky měřidla ani sériového čísla. Vstup se normalizuje na velká písmena, neplatný kód je konfigurační chyba;
- seznam je rozšiřitelný a není omezen jen na Apator a Sontex;
- kódy se neodhadují z názvu značky; kód výrobce Sontex se bez ověření z přijatého telegramu nepředpokládá;
- změna režimu nebo allowlistu vyžaduje úpravu YAML, sestavení a nahrání firmware. Filtr není vzdáleně konfigurovaný přes MQTT;
- filtr výrobců je samostatná funkce a nesmí se zaměňovat s `forward_meters`;
- odmítnutý rámec se neposílá na VPS, nemění se bajty ani CRC povoleného rámce;
- ESP32 nemá AES klíče měřidel a telegramy nedekóduje;
- druhý stupeň filtrace konkrétních měřidel podle výrobce a A-field ID zůstává na serveru;
- diagnostický RAW tap (`publish_radio_raw` / `wmbus_bridge/raw`) je předparserový debug výstup, ne běžná SJV cesta telegramů. V hlavní konfiguraci zůstává vypnutý;
- datový kontrakt SJV, MQTT payload ani identita přijímače se touto konfigurací nemění. `pass_all` nenahrazuje databázovou registraci přijímače.

## Telemetrie

- Zařízení vytvoří telemetrický vzorek každých 900 sekund; výsledný interval se čte z `telemetry_interval_s` v retained konfiguraci.
- Každý vzorek má stabilní `msg_key` a při opakovaném odeslání se nemění klíč ani obsah. Vzorky čekají v lokální persistentní frontě a odesílají se přes MQTT QoS 1.
- Jeden vzorek je kompletní objekt s jedním `msg_key`; může obsahovat současně skupiny `power`, teploty, signálu a dalších stavových údajů podle kontraktu. Samostatné pole `kind` ani samostatný vzorek pro každou skupinu se nepoužívá.
- Vzorek se z fronty odstraní až po uložení odpovídajícího aplikačního ACK. Fronta a její identita přežijí přepnutí Ethernet/LTE i výpadek sítě.
- Heartbeat zůstává samostatný, QoS 0, s intervalem `heartbeat_s` (návrh 60 sekund); nenahrazuje telemetrii.
- Skupina `power` je nepovinná. Firmware neposílá neznámé hodnoty jako nulu.
- Tento návrh nezavádí AES klíče měřidel ani dešifrování do firmware.
- Prahy baterie, hysteréze a upozornění vyhodnocuje **centrálně VPS** ([R41](decisions.md)); firmware neimplementuje SJV alert engine. MQTT topics a envelope se R41 nemění. Diagnostika měřidel (dekód) není úkolem ESP.

## Identita zprávy

Kontrakt identity položky fronty a serverového důkazu `esp_queue_v1` je v [R37](decisions.md). Wire JSON se R37 nemění.

| Hodnota | Uložení | Chování |
| --- | --- | --- |
| `instance_id` | NVS | náhodných 64 bitů z hardwarového RNG **jen** na factory provisioning cestě P0–P11 ([R37-O3](decisions.md)). Běžný boot **MUST NOT** mintovat při chybějících NVS. Přetečení `boot_counter` / poškození / `provisioned_once=1` + chybějící NVS ⇒ **UNSAFE** / IDENTITY_LOST, ne auto nová instance. Autorizovaná rotace A→B je samostatná (O3 drain + L5 + **admin schválení** D/A/B/`rotation_id`), ne mint při overflow; ESP samo rotaci neschvaluje |
| `boot_counter` (uint32) | NVS | monotónní; rezervace přes `boot_phase` ∈ {`idle`, `prepared`, `committed`} a `boot_next` dle R37 §5 a [R37-O3](decisions.md) (pořadí next→prepared→counter→committed→idle). Fyzické brown-out testy na ESP32-S3 zůstávají otevřené pod O3 (HW) |
| `seq` (uint32 ve `msg_key`) | RAM (+ interní stav) | od 0 po nové boot epoše; identifikuje položku v rámci bootu. Přidělení pod mutexem **před** durable LittleFS sync ([R37-O2](decisions.md)); při chybě sync se číslo nevrací (mezera OK). Po `UINT32_MAX` nastává `seq_exhausted` → nová epocha §5 nebo stop příjmu; ve stejné epoše žádný wrap na 0 |

`msg_key = "<instance_id>-<boot_counter>-<seq>"` identifikuje položku fronty, ne fyzické měřidlo. Je jednoznačný napříč restarty bez zápisu do flash při každé zprávě (nová epocha přes `boot_counter`). Po nové `instance_id` nebo novém `boot_counter` staré záznamy fronty MUST zachovat původní `msg_key`. Při stavu identity unsafe se nesmějí vytvářet nové položky s neověřenou identitou. Provisioning (eFuse `provisioned_once`, P0–P11), zákaz auto-mintu `instance_id` při běžném bootu, přetečení `boot_counter` → UNSAFE a zařízeníová strana rotace `esp_instance` (drain C, `rotation_prepare`/`pending`/`apply`, L5 dual-slot včetně L5-A/B/C: rádio až po `idle`) jsou v [R37-O3](decisions.md). Požadavek zařízení na VPS není schválení; výslovné admin schválení A→B (O3 §3a) neobchází drain ani L1–L5. Persistence/API/literály schválení jsou otevřené pod O4. O3 není implementace ani HW ověření.

## Persistentní fronta

Kontrakt trvanlivosti, obnovy a plné fronty je v [R37-O2](decisions.md). Wire JSON se nemění.

- LittleFS, segmenty po 64 kB (návrhový formát do ověření kapacity), jen přidávání na konec. Každý záznam má hlavičku `magic`, `version`, `len`, `crc32` (integrita záznamu fronty, nikoli CRC Wireless M-Bus).
- **Durable boundary:** položka je uložená až po úspěšném LittleFS sync/close (nebo VFS `fsync`). Teprve pak smí uplink a teprve pak se rámec považuje za přijatý do fronty.
- **Záznam obsahuje:**
  - `msg_key` (tedy `instance_id`, `boot_counter`, `seq`),
  - referenci zachycení: `rx_instance`, `rx_boot`, `rx_uptime_ms` a `rx_unix_ms` (0, když čas nebyl synchronizovaný),
  - `rssi`, `fmt`, `crc_flag` a rámec.

  Interní `crc_flag` odpovídá wire poli `crc` v JSON raw kontraktu: příznak přítomnosti CRC bloků v rámci, nikoli výsledek serverové validace.
  Záznam se po zápisu nemění. Při každém, i opakovaném, odeslání se z něj posílají stejné údaje `rx` a stejný `msg_key`.
- Potvrzení se nezapisuje k jednotlivým záznamům. Ukládá se jako „potvrzeno do“ pro každý segment. Segment se smaže, až jsou potvrzené všechny jeho záznamy a uplynulo `REPLAY_HOURS`. Mazání nepotvrzených položek se řídí aplikačním ACK ([R37-O1](decisions.md)), ne automatic cleanupem.
- **Obnova po mountu** ([R37-O2](decisions.md)): rozlišit prokazatelně necommitnutý / commitnutý ale poškozený / neurčitelný. Soubor **0 B** MAY smazat (neodesílat, bez `msg_key`). Neprázdný poškozený nebo neurčitelný soubor MUST NOT automaticky smazat — karanténa s diagnostikou. Append segment MUST NOT automaticky truncate od první chyby bez důkazu, že za vadou nejsou další commitnutá data. Nevalidní záznamy se nikdy neodesílají.
- **Plná fronta:** MUST NOT zahazovat nejstarší segment ani položku s nepotvrzeným obsahem. Nelze-li uvolnit místo bez ztráty nepotvrzených dat, zastavit příjem nových položek nebo bezpečný backpressure. Diagnostika přetečení (návrhový příklad `queue_overflow`) není dokončený autoritativní event kontrakt. Firmware nesmí slibovat uložení této události do stejné plné fronty. Automatický serverový alarm z růstu / přetečení fronty se **nezavádí** ([R41/M11](decisions.md), R37-O2 beze změny).
- **Kapacita** se určí až podle skutečné flash a změřené velikosti záznamů: `kapacita ≈ velikost oddílu fronty / průměrná velikost záznamu`. Doba, kterou fronta pokryje, je `kapacita / počet přijatých telegramů za hodinu`. Obojí se zapíše po PoC.

## Čas

- SNTP po připojení. Do synchronizace je `rx_unix_ms = 0` a `tx.at` chybí.
- Monotónní čas `uptime_ms` se bere z `esp_timer_get_time()` a po restartu začíná od nuly. Proto se ukládá vždy spolu s `instance_id` a `boot_counter`.
- **Při každém odeslání** zařízení doplní obálku `tx` (`instance`, `boot`, `uptime_ms`, volitelně `at`). Pro položky z aktuálního bootu dopočítá `age_ms = tx.uptime_ms − rx_uptime_ms`. Položky z předchozího bootu `age_ms` nemají.
- Server čas zachycení počítá sám z reference zachycení a epochy bootu odhadnuté z heartbeatů ([data-ingestion.md](data-ingestion.md#časový-model)). Zařízení proto nesmí reference v záznamu přepisovat ani „opravovat“ podle pozdější synchronizace času.
- Položky z bootu, ve kterém zařízení nikdy nebylo online a nemělo NTP, server zpracuje jako `server_only`. Firmware to omezuje tím, že po startu nejdřív zkouší spojení a SNTP, a teprve potom spustí příjem z rádia. Příjem z rádia ale na spojení nečeká, když se ho nepodaří navázat.

## Replay po obnově serveru

- Potvrzené záznamy zůstávají ve flash ještě `REPLAY_HOURS`. Návrh je 24 h, skutečná hodnota se určí podle kapacity fronty.
- Server může přes `config` poslat `replay_since` s časem nebo `msg_key`. Zařízení znovu odešle potvrzené záznamy od daného bodu se stejnými `msg_key` a údaji `rx`. Opakování zachytí idempotence a deduplikace na serveru.
- Jedno `replay_since` (podle `rev` v config) se provede jen jednou.

## Heartbeat a stav

- Interval `heartbeat_s` z `config`, návrh 60 s, QoS 0.
- Obsah:
  - časová reference: `instance`, `boot`, `uptime_ms`, `at` a stav SNTP,
  - verze firmware,
  - fronta: hloubka, reference nejstaršího nepotvrzeného záznamu, diagnostika plné fronty / karantény (počet automaticky zahozených nepotvrzených položek MUST být 0 dle R37-O2),
  - indikátor rádiového / síťového signálu a volná paměť. Pole `rssi_wifi` v [data-ingestion.md](data-ingestion.md#heartbeat) zůstává názvem kontraktu; u T-ETH-Elite (Ethernet/LTE, bez Wi-Fi jako požadavku) není jasné, zda a jakou hodnotu má nést, a zůstává otevřenou otázkou,
  - počty rádiových rámců: přijaté, povolené filtrem výrobce, odmítnuté filtrem výrobce (ideálně podle manufacturer kódu); počet neznámých manufacturer ID (agregát).
- LWT `status = offline` (retained). Po připojení `online`.
- Topic `events` existuje v [data-ingestion.md](data-ingestion.md), ale společný event kontrakt (envelope, typy, identita, deduplikace, ACK) není dokončený. Názvy jako `boot`, `queue_overflow`, `time_sync_lost`, `radio_error` nebo `ota_result` jsou jen návrhy / příklady, ne schválený seznam.

## Bezpečnost zařízení

- Každé zařízení má vlastní jméno a heslo MQTT, uložené v šifrovaném NVS.
- **Flash encryption a secure boot v2** doporučuji, aby se údaje z ukradeného zařízení nedaly snadno přečíst. Použití závisí na podpoře konkrétního čipu.
- TLS s ověřením hostname. Kořenové CA ISRG Root X1 a X2 v aktualizovatelném balíčku, bez pinování konkrétního certifikátu.
- AES klíče měřidel zařízení nemá a nepotřebuje.
- OTA: jen podepsané image, rollback při neúspěšném startu. Kanál OTA (HTTPS z VPS) se navrhne při implementaci.
- Žádný vzdálený shell ani obecné příkazy. Ze serveru jdou jen `config` (intervaly, `replay_since`) a OTA. Filtr výrobců se přes vzdálený `config` nenastavuje; jeho seznam je lokální YAML a změna vyžaduje nové sestavení a nahrání firmware.
- Watchdog pro všechny úlohy.

## Testy firmware (při implementaci)

- Simulace výpadku sítě a napájení během zápisu (před/po sync; R37-O2) a NVS boot/rotace L1–L5 / C1–C5 (R37-O3 HW).
- Zaplnění fronty bez dropu nepotvrzených položek (stop příjmu / backpressure).
- Obnova: 0 B soubor; neprázdný bad CRC v karanténě; zákaz truncate segmentu bez důkazu.
- Ztráta ACK a duplicitní ACK.
- Opakované odeslání: stejné `msg_key` a `rx`, nové `tx` a `age_ms`.
- Restart před a po SNTP, záznamy z předchozího bootu se zachovaným `msg_key`.
- Vymazání NVS/flash: při `provisioned_once=1` ⇒ IDENTITY_LOST / UNSAFE (ne auto mint); nové `instance_id` jen factory P0–P11 při UNPROVISIONED ([R37-O3](decisions.md)).
- Vyčerpání `seq` (`UINT32_MAX` → `seq_exhausted` → nová epocha nebo stop) a přetečení `boot_counter` → UNSAFE bez auto mintu `instance_id` (O3).
- Měření driftu monotónního času proti NTP během několika dní.
- Testovací server se simulátorem ACK.
