# Datový kontrakt Infrastructure-sjv

**Hlavní reference** pro hardware, firmware, transport, backend a databázi.  
Nevytváří nový kontrakt: shrnuje schválená rozhodnutí ([decisions.md](decisions.md), zejména rozhodnutí 15, R37/O*, **R39**, **R41**) a skutečnou library implementaci v `app/backend/sjv_ingest/`.

Související: [data-ingestion.md](data-ingestion.md) · [database-design.md](database-design.md) · [firmware-design.md](firmware-design.md) · [receiver-implementation.md](receiver-implementation.md) · [project-state.md](project-state.md)

**Změna tohoto kontraktu** vyžaduje výslovné architektonické rozhodnutí a aktualizaci související dokumentace. Bez toho se kontrakt nemění odhadem.

**Aktuální stav kódu:** aktuální práce probíhá na produkčním VPS. Hostname `sjv-monitoring` sám o sobě prostředí neurčuje. Zdrojový kód má Alembic head `0041_meter_installation_display`. Řetěz `0001`–`0041` je lineární. Migrace 0041 je ve zdrojovém kódu · **IMPLEMENTOVÁNO · NEOVĚŘENO**. Dne 30. 12. 2026 úspěšně proběhl izolovaný integrační testovací běh až do 0039 · **IMPLEMENTOVÁNO · IZOLOVANĚ OVĚŘENO**. Izolované ověření není nasazení na živou databázi a nedokládá head 0041. Alembic head produkční databáze je **NEOVĚŘENO**. Dne 31. 12. 2026 na produkčním VPS collector zpracoval zprávy z `esp32-test`, dokončil TX1 a TX2 a publikoval Application ACK · **PROVOZNĚ OVĚŘENO**. SQL kontrola doložila 2 699 uložených telegramů z 90 různých měřidel a head 0041 tím nedoložila. Historický poslední doložený stav živé testovací DB `sjv` je `0034_provision_role` · ověřeno 28. 12. 2026; tento údaj se na produkční databázi nepřenáší. Migrace 0035–0041 na produkční databázi jako aplikované doložené nejsou. Migrace 0034 je historicky provozně aplikovaná pouze na testovací DB, nikoli automaticky na produkci. Historické izolované ověření `0032_building_entrances` zůstává datované 22. 12. 2026. Cesta příjmu končí `raw_telegrams` → `decode_queue`. Decode worker, zápis `meter_readings`, ukládání Sontex HCA a provozní denní uzávěrka jsou NEIMPLEMENTOVÁNO. Migrace 0034 celý sběrný řetězec nedokončuje. Schválený kontrakt se tímto zápisem nemění. Stav projektu: [project-state.md](project-state.md).

**R41 a MQTT:** R41 **nemění** MQTT topics ani envelope. Telemetrie přijímače zůstává na `…/telemetry`; identita položky v DB MUST odpovídat `(ingest_source_id, msg_key_namespace, msg_key, item_index)` (R41/M4). Diagnostika měřidel je oddělená (dekód známých měřidel, R7).

## 0. Nejvyšší zásada: ochrana dat

Data jsou nejcennějším aktivem systému SJV. Musí zůstat dlouhodobě použitelná **nezávisle** na konkrétním hardwaru, výrobci koncentrátoru, transportním protokolu, backendu, databázovém rozhraní nebo webovém rozhraní.

Budoucí změna příjmu, zpracování, ukládání nebo zobrazování MUST NOT znemožnit využití již uložených dat ani vést k jejich nechtěné ztrátě.

**PostgreSQL** je dlouhodobý zdroj pravdy (rozhodnutí 15, R39).

## 1. Dvě vrstvy kontraktu

| Vrstva | Účel | Zdroj pravdy |
| --- | --- | --- |
| **Společný interní kontrakt** | `Envelope` / `Item` / `Frame` / `SourceTime` — výrobce-agnostický | `sjv_ingest/contract.py` + DB model |
| **Wire formát zařízení** | Bajty/JSON na lince (ESP MQTT, budoucí ACRIOS, …) | Adaptér (např. `wire_esp.py`); ACRIOS až po PoC |

Každý výrobce/koncentrátor MAY mít vlastní wire a transport. Adaptér MUST převést na společný interní kontrakt. **ACRIOS MUST NOT** předstírat ESP32 formát, ESP topic ACL ani `proof_basis = esp_queue_v1` (R37).

---

## 2. Společný interní kontrakt

Definice: `app/backend/sjv_ingest/contract.py`.  
Poznámka: soubor `sjv_ingest/metadata.py` **neexistuje**; SQLAlchemy metadata je `sjv_db/metadata.py` (jiné téma).

### 2.1 `SourceTime`

Časová pole, která zdroj skutečně poslal. Chybějící zůstávají `None`.

| Pole | Typ | Povinnost ve společném kontraktu |
| --- | --- | --- |
| `rx_instance_id` | `str \| None` | volitelné |
| `rx_boot` | `int \| None` | volitelné |
| `rx_uptime_ms` | `int \| None` | volitelné |
| `device_rx_unix_ms` | `int \| None` | volitelné |
| `age_ms` | `int \| None` | volitelné |
| `tx_instance_id` | `str \| None` | volitelné |
| `tx_boot` | `int \| None` | volitelné |
| `tx_uptime_ms` | `int \| None` | volitelné |
| `tx_at` | `datetime \| None` | volitelné |

Trusted ESP cesta a wire parser zpřísňují podmnožinu těchto polí (viz §3).

### 2.2 `Frame`

Bajty a popisky rámce **bez** dekódování.

| Pole | Typ | Význam |
| --- | --- | --- |
| `original` | `bytes \| None` | původní binární rámec |
| `frame_format` | `str \| None` | označení z wire `fmt`; může být rádiový režim `T1` i linkový formát `A`/`B`. `T1` se pro CRC mapuje na interní A |
| `crc_included` | `bool \| None` | zda rámec obsahuje CRC (wire: `crc`) |
| `rssi` | `int \| None` | rádiové RSSI |

### 2.3 `Item`

Jedna položka v obálce. `index` je pořadí od zdroje od 0.

| Pole | Typ | Poznámka |
| --- | --- | --- |
| `index` | `int` | povinné |
| `original` | `bytes \| None` | bajty položky (u ESP telegrams = hex→bytes rámce) |
| `message_kind` | `str` | z `MESSAGE_KINDS`: `raw_wmbus`, `decoded`, `event`, `heartbeat`, `import_row` |
| `msg_key` | `str \| None` | text od zdroje; **sám neprokazuje** identitu |
| `msg_key_namespace` | `str \| None` | u trusted ESP přepisuje `trusted_esp` na `mqtt` (wire hodnotu zahazuje) |
| `identifier_proven` | `bool` | výchozí `False`; přítomnost `msg_key` ≠ důkaz |
| `proof_basis` | `str \| None` | u obecné `accept()` NULL; trusted ESP může nastavit `esp_queue_v1` |
| `source_time` | `SourceTime \| None` | |
| `frame` | `Frame \| None` | |
| `fragment` | `Fragment \| None` | `group_key`, `fragment_index`, `source_message_ref` |
| `external_message_id` | `str \| None` | |

`identifier_status(item)`: `missing` / `unproven` / `proven` — `proven` jen při `identifier_proven` a neprázdném `msg_key`.

### 2.4 `Envelope`

Jedna přijatá zpráva. `original` = nezměněné tělo obálky.

| Pole | Typ | Poznámka |
| --- | --- | --- |
| `ingest_source_id` | `int \| None` | DB zdroj |
| `transport` | `str \| None` | z `TRANSPORTS`: `mqtt`, `https`, `udp_dtls`, `platform_api`, `file_import` |
| `server_received_at` | `datetime \| None` | čas příjmu na serveru |
| `original` | `bytes \| None` | kompletní tělo (u ESP = přesné MQTT payload bytes) |
| `items` | `tuple[Item, …]` | |
| `endpoint_id` | `int \| None` | |
| `device_id` | `int \| None` | autentizované zařízení |
| `source_time` | `SourceTime \| None` | typicky envelope `tx` |

### 2.5 Identita zařízení a ingest source

Trusted ESP MQTT (`auth_resolve.py` + `trusted_esp.py`):

- Topic MUST match `^sjv/v1/dev/([^/]+)/telegrams$` a segment = autentizovaný `device_code`.
- Právě jedno aktivní `devices` s daným `code`.
- Právě jeden `ingest_sources` (`kind = device`) pro zařízení.
- Provozní konvence [R44](decisions.md): u fyzického přijímače `ingest_sources.code = devices.code`. `resolve_trusted_auth` `ingest_sources.code` nečte.
- Identita zavedeného měřidla a přijímače zůstává trvale. Vyřazení mění provozní stav, nemaže `meters.id` ani `devices.id`.
- Evidence měřidel rozlišuje vzájemně výlučné cílové kategorie budoucí administrace: připravené (`status = active` a dosud žádná instalace), aktivní (`status = active` a otevřená instalace `removed_at IS NULL`) a historické (`status = retired`, nebo `status = active`, již instalované a nyní bez otevřené instalace). Priorita: nejprve `retired` → historické; jinak `active` s otevřenou instalací → aktivní; jinak `active` bez instalace → připravené; jinak `active` s minulou instalací bez otevřené instalace → historické. Aktivní kategorie má přednost před historií předchozích instalací. `retired` má přednost před ostatními kategoriemi, i kdyby zůstala otevřená instalace. NULL nebo neplatný `status` se nezařadí do žádné z těchto kategorií. Nově registrované měřidlo bez instalace není historické. Pohledy budoucí administrace zatím nejsou implementované. U přijímače se `disabled` a `revoked` liší; ani jeden stav identitu nemaže.
- Historická data spotřeby pro web se řídí R39: poslední platná hodnota za kalendářní den v `meter_daily_values`, včetně carry-forward, trvale. R44 R39 nemění. Telegramy, payloady, receipts, boot záznamy, telemetrie a diagnostické události mají vlastní schválenou cyklickou retenci. R39 a ostatní schválené retence zůstávají beze změny.
- Právě jeden aktivní MQTT endpoint `code = esp-mqtt`.
- Transport přepsán na `mqtt`; wire `proof_basis` / namespace se **zahazují**.

### 2.6 `msg_key` a `proof_basis` (ESP fronta, R37)

Kanonický ESP `msg_key` (`esp_queue_msg_key.py`):

```text
<instance_id>-<boot_counter>-<seq>
```

- `instance_id`: přesně 16 lowercase hex `[0-9a-f]`
- `boot_counter`, `seq`: kanonický decimal uint32 (bez nadbytečných leading zeros; výjimka `0`)
- Modul **ne**normalizuje a **ne**přepisuje klíč

Trusted namespace: `mqtt`. Schválená báze: `esp_queue_v1` (jen MQTT ESP; ne ACRIOS; ne HTTPS failover).  
Obecná `accept()` vždy ukládá `proof_basis` NULL. Finální bázi nastavuje `trusted_esp_accept` po P1–P7.

---

## 3. ESP32 wire formát (implementovaný parser)

Zdroj: `wire_esp.py` → `parse_esp_telegrams_payload`.  
Trusted identita a `proof_basis` se z JSON **neberou**.

### 3.1 Kořen JSON

| Pole | Povinnost | Validace |
| --- | --- | --- |
| (root) | povinný | UTF-8 JSON object |
| `v` | povinné | integer `1` (bool odmítnut) |
| `tx` | povinné | object |
| `items` | povinné | JSON array (smí být prázdné) |

### 3.2 `tx` (obálka odeslání)

| Pole | Povinnost | Typ / rozsah |
| --- | --- | --- |
| `instance` | povinné | 16 lowercase hex |
| `boot` | povinné | uint32 |
| `uptime_ms` | povinné | uint64 |
| `at` | povinné | ISO-8601 timezone-aware **UTC** string |

### 3.3 `items[i]`

| Pole | Povinnost | Typ / validace | Mapování |
| --- | --- | --- | --- |
| `msg_key` | volitelné | pokud přítomné → `str` | `Item.msg_key` |
| `rx` | volitelné | object (default `{}`) | |
| `rx.instance` | volitelné | `str` (ne hex16-gate ve wire; nekanonické → NULL `proof_basis` později) | `rx_instance_id` |
| `rx.boot` | volitelné | uint32 | `rx_boot` |
| `rx.uptime_ms` | volitelné | uint64 | `rx_uptime_ms` |
| `rx.unix_ms` | volitelné | uint64 | `device_rx_unix_ms` |
| `age_ms` | volitelné | uint64 | `age_ms` |
| `frame` | volitelné | even-length ASCII hex → `bytes` **beze změny** (CRC se neořezává) | `Frame.original` a `Item.original` |
| `rssi` | volitelné | `int` | `Frame.rssi` |
| `fmt` | volitelné | neprázdný `str` | `Frame.frame_format`; parser hodnotu nemění. `T1` je rádiový režim, ne linkový formát. CRC a kanonizace mapují `T1` na interní formát A. `A` je ověřený linkový formát. Krátký `B` do 128 bajtů používá jedno CRC. Dlouhý formát B není provozně podporován, dokud nebude nezávisle ověřen. Neznámá hodnota se na A nepřevádí. |
| `crc` | volitelné | `bool` | `Frame.crc_included` |

Každá položka dostane `message_kind = raw_wmbus`, `msg_key_namespace = None`, `identifier_proven = False`, `proof_basis = None` (až trusted vrstva).

Opakované odeslání: stejný `msg_key` + stejný immutable obsah (R37 / `esp_queue_immutable_v1`) → receipt `duplicate_delivery`; neshoda → `content_mismatch`. Application ACK literály viz §5.

---

## 4. Požadavky na hardware a firmware (odvozené)

Cílový hardware dle [receiver-implementation.md](receiver-implementation.md) / [firmware-design.md](firmware-design.md):

| Požadavek | Stav (k 15. 12. 2026) |
| --- | --- |
| Wireless M-Bus **868 MHz** | cíl; referenčně T3S3+SX1262 (report) |
| ESP32-S3 **T-ETH-Elite** | zprovozněn (report); SX1262 Shield objednán |
| Referenční přijímač **LilyGO T3S3** + SX1262 | používán; firmware mimo repo předává telegramy **se CRC** (report) |
| **Čtyři** CC1101 | historický návrh; aktuálně SX1262 cesta |
| Ethernet primární uplink | funkční (report T-ETH-Elite) |
| LTE (T-A7670E) záložní uplink ke **stejnému** MQTT/TLS | modul zprovozněn (report); failover kód v repo ne |
| ESP **neobsahuje** AES klíče měřidel a telegramy **nedekóduje/nedešifruje** | závazné rozhodnutí |
| Zachytit a předat **původní binární** wM-Bus telegram (kompletní délka/obsah) | wire `frame` hex→bytes v parseru; T3S3 publikace s CRC (report); server ingest runtime ne |
| Formát rámce + informace o CRC | wire `fmt` / `crc`; T3S3 zachovává CRC (report). `fmt=T1` je rádiový režim; server ho pro CRC čte jako interní linkový formát A. Ověřený formát A: první blok 10 dat + 2 CRC, další až 16 dat + 2 CRC, CRC bajty big-endian. Krátký formát B do 128 bajtů má jedno CRC. Dlouhý formát B není provozně podporován, dokud nebude nezávisle ověřen. Kanonizace zapisuje `normalizer_version = wmbus-canonical-v2` |
| Časové údaje příjmu (`rx`, `tx`, `age_ms`) | wire + trusted cesta; firmware fronta dle docs |
| RSSI a dostupná rádiová metadata | wire `rssi`; závisí na přijímači |
| Identita přijímacího zařízení | MQTT autentizace + `device_code` v topicu |
| Boot / pořadí zprávy | `tx.boot`, `msg_key` seq; firmware fronta plán |
| Stabilní identifikátor zprávy pro retry | kanonický `msg_key` (R37) |
| Stav doručení / potvrzení | Application ACK po TX2 COMMIT; firmware fronta plán |
| Fronta při výpadku spojení | LittleFS návrh ve firmware docs; v repo **neimplementováno** |

Ethernet/LTE MUST NOT měnit `msg_key_namespace` (`mqtt`) ani pořadí/retry kontrakt.

---

## 5. Transport a doručení (ESP MQTT)

### 5.1 Topics (schválený katalog v data-ingestion)

| Topic | Směr | QoS (docs) |
| --- | --- | --- |
| `sjv/v1/dev/{device}/telegrams` | device→server | QoS 1 |
| `…/readings` | device→server | QoS 1 |
| `…/telemetry` | device→server | QoS 1 |
| `…/events` | device→server | QoS 1 |
| `…/heartbeat` | device→server | QoS 0 |
| `…/status` | device→server | retained LWT |
| `…/ack` | server→device | QoS 1 (po COMMIT) |
| `…/config` | server→device | retained |

Trusted parser + `auth_resolve` dnes pokrývají **telegrams**. Ostatní topics jsou ve schváleném katalogu. Collector je ve zdrojovém kódu a dnes odebírá jen `telegrams`; izolované MQTT testy 19. 12. 2026 a E3 ACK publish 20. 12. 2026 prošly. Historicky 28. 12. 2026 byl collector na testovacím VPS nasazený. Dne 31. 12. 2026 collector na produkčním VPS zpracoval zprávy z `esp32-test`, dokončil TX1 a TX2 a publikoval Application ACK · **PROVOZNĚ OVĚŘENO**. Aktuální stav běžícího collectoru zůstává samostatně ověřitelný stav. **R41 tento katalog nemění** (žádný nový topic, žádná změna envelope).

### 5.2 PUBACK vs aplikační ACK

| | MQTT PUBACK | Application ACK |
| --- | --- | --- |
| Význam | transportní potvrzení brokerem | potvrzení po terminálním uložení / vyhodnocení položek |
| Kdy | nejdříve po TX1 COMMIT; MAY počkat na TX2 | až po COMMIT **všech** TX2 položek dávky |
| Firmware | **nesmí** smazat frontu jen kvůli PUBACK | smí označit položku ack až po terminal application ACK |

Wire application ACK (`ack.py`):

```json
{ "v": 1, "results": [ { "msg_key": "<…>", "status": "<ack-status>" } ] }
```

Schválené `status`: `accepted`, `duplicate`, `probable_duplicate`, `needs_review`, `uncertain`, `id_collision`, `suspect_replay`, `unknown_meter`, `invalid`, `content_mismatch`, `too_old`, `unresolved`, `conflict`.  
**Ne** ACK literál: `duplicate_delivery` (jen receipt) a `crc_error` (jen interní receipt / R20 `keys.outcome`).
Interní `crc_error` se při sestavení Application ACK mapuje na existující wire literál `invalid`. MQTT envelope, topic, verze `v` ani seznam ACK literálů se nemění. Vadný telegram nevytváří raw telegram, decode queue ani keeper.

### 5.3 Deduplikace a retry

- Interní R20 identita: `(ingest_source_id, msg_key_namespace, msg_key, item_index)`; u `esp_queue_v1` je `item_index = 0`.
- Retry: stejný `msg_key` + stejný immutable obsah; nový `tx` / `age_ms` dle firmware návrhu.
- Dedup rádiového telegramu (více zdrojů) je samostatná vrstva `raw_telegrams` / okno — viz data-ingestion.

---

## 6. Více výrobců a koncentrátorů

- DB model a interní `Envelope`/`Item` **nejsou** ESP-specifické.
- ESP = jeden adaptér (`wire_esp` + trusted cesta).
- ACRIOS a další: vlastní wire/transport → vlastní adaptér → stejné tabulky.
- Neznámé ACRIOS (model, topics, auth, `message_ref`, čas, fragmentace, …) = **otevřené body PoC**; wire specifikace ACRIOS se zde nevytváří.

---

## 7. Uchovávání dat (R39) — platná pravidla

### 7.1 Denní historie pro web (dešifrovaná)

- Jedna hodnota / měřidlo / kalendářní den (`Europe/Prague`): **poslední platná** (více platných → poslední).
- Uchování **bez časového omezení**; pravidelná záloha s DB.
- Den bez nového platného odečtu → **převzatá** hodnota z předchozího dne (`carried_forward`); odlišitelná od `observed`; zachovat datum denního záznamu i datum posledního skutečného měření; **nesmí** se tvářit jako nové měření.
- Chybějící odečet **nikdy** nenahrazovat nulou; bez předchozí platné hodnoty zůstává neznámá.
- Neplatný telegram / CRC MUST NOT přepsat poslední platnou hodnotu.
- **Hodinová** historie se **neukládá**.
- **Spotřeba** = rozdíl stavů na hranicích období, ne součet denních stavů. Statistiky ze souvislé denní řady. Web ukáže poslední známou hodnotu i při nekomunikaci.
- Výměny R31: bez falešných skoků.

**Implementace:** schema `0008`–`0011`; izolované PG IT M3 19. 12. 2026 PASS; writer reading→enqueue chybí.

### 7.2 Původní wM-Bus telegramy

| Období | Pravidlo | Stav |
| --- | --- | --- |
| Původní návrh | všechny telegramy **24 měsíců** | **historické** |
| Platné (R39) | **poslední platný** telegram evidovaného měřidla / den; **36 měsíců**; původní bajty **včetně CRC**, bez dešifrování; důkazní podklad | **aktuálně platné** |
| SQL | unikáty `raw_telegrams` 24m; keeper `raw_telegram_daily` má 36měsíční `sjv_retain_raw_telegram_daily`; scheduler `maintenance.sh` chybí; decode worker chybí | **otevřený implementační nesoulad** |

### 7.3 Filtrace neznámých (R7)

Neznámá / nepovolená rádiová měřidla se **odmítnou a neukládají**. Evidence unknown radio ani reprocess **nejsou** schválený cíl. Implementovaný filtr bere `manufacturer_code` + `wmbus_id`, stav `active` a otevřenou instalaci. Výrobní číslo z typového štítku je samostatný identifikátor. Schválené znění R7 se tímto zápisem nemění.

Rádiová identita telegramu a měřidla:

- Přijaté A-field ID jsou 4 bajty `frame[4:8]` v pořadí rámce. Příklad: `70 68 78 04`.
- `wmbus_id char(8)` je kanonický textový identifikátor: osm lowercase hex znaků těch čtyř bajtů v opačném pořadí. Příklad: `04786870`.
- Převod: `canonical = frame[4:8][::-1]`, `wmbus_id = canonical.hex()`. Databázové `wmbus_id` není přímo `frame[4:8].hex()`.
- `meter_key bytea` má přesně 6 bajtů: normalizované M-field (2 B little-endian) + tytéž 4 bajty A-field ID v kanonickém pořadí.
- M-field se čte z `frame[2:4]`. Normalizace smaže bit 15 maskou `0x7FFF` a výsledek uloží znovu little-endian. Původní bajty telegramu se nemění.
- `wmbus_version` a `wmbus_type` jsou samostatná metadata a do `meter_key` nevstupují.
- Ingress filtr porovnává `manufacturer_code` + `wmbus_id`. Deduplikace telegramu používá binární `meter_key`.

---

## 8. Zálohování (dvě umístění)

| | A — VPS | B — PC server |
| --- | --- | --- |
| Umístění | `/docker-zaloha/backups/infrastructure-sjv` (`BACKUP_LOCAL_DIR`); `/docker-zaloha` je samostatný Incus storage volume | `domaPcServer` + append-only `rest-server` (E5/E6) |
| Doloženo | `config.sh`, `.env.example`, Compose mounty, skripty. Doložení 20. 12. 2026: lokální příprava, full backup `20261220-075833F`, dump, stanza `sjv`, WAL archivace, N2, `pgbackrest verify` | návrh DNAT/WireGuard/rest-server; klientské `RESTIC_*`; starší snapshot `6ed56e7ca14702e44cac0d1483ef29e4a27ef5c39e7d186824264882dc5ba951`; novější snapshot `b482eacc955644452a2b35200bc22b5257eec36e0432ad6a687400d95c90f015`; `restic check` PASS |
| Neověřeno | obnova celého Restic snapshotu; PITR na zvolený čas; produkční restore runbook | LAN IP/porty; obnova ze vzdálené kopie |
| Doloženo 20. 12. 2026 | lokální příprava, full backup, dump, denní snapshoty, N2, `restic check`, `pgbackrest verify` | N2 ani kontroly repository nejsou obnova celého Restic snapshotu |

Snapshot ≠ úspěšná záloha. Detail: [backup-strategy.md](backup-strategy.md), [operations.md](operations.md).

---

## 9. Co je implementováno vs plánováno (stručně)

| Oblast | Stav |
| --- | --- |
| Interní `contract.py` typy | HOTOVO (knihovna) |
| ESP wire parser `wire_esp.py` | HOTOVO (knihovna) |
| Trusted accept / R37 báze | HOTOVO (knihovna + SQL O4-B); collector runtime ve zdrojovém kódu, izolované MQTT testy 19. 12. 2026 PASS. Historicky 28. 12. 2026 byl collector na testovacím VPS nasazený. Dne 31. 12. 2026 collector na produkčním VPS zpracoval zprávy z `esp32-test`, dokončil TX1 a TX2 a publikoval Application ACK · **PROVOZNĚ OVĚŘENO**. SQL kontrola doložila 2 699 uložených telegramů z 90 různých měřidel. Aktuální stav běžícího collectoru zůstává samostatně ověřitelný stav |
| Application ACK builder `ack.py` | HOTOVO (pure); MQTT publish E3 IMPLEMENTOVÁNO · IZOLOVANĚ OVĚŘENO 20. 12. 2026. Historicky 28. 12. 2026 collector na testovacím VPS běžel. Dne 31. 12. 2026 collector na produkčním VPS po TX2 publikoval Application ACK · **PROVOZNĚ OVĚŘENO**. Aktuální stav běžícího collectoru zůstává samostatně ověřitelný stav |
| Firmware v repo / produkční fronta | PLÁNOVÁNO (docs); T3S3 CRC publish mimo repo (report) |
| Denní historie R39 schema M1–M3 | HOTOVO v kódu (`0011`, `d6b219b`); izolované PG IT 19. 12. 2026 PASS; writer enqueue ne |
| Retence telegramů R39 (36m / poslední za den) | ČÁSTEČNĚ: schváleno 36m; keeper SQL 36m existuje; scheduler chybí; SQL unikáty `raw_telegrams` stále 24m |
| Zápis `raw_telegrams` z evaluatoru | TX2 zapisuje `raw_telegrams` / `decode_queue` / keeper; izolované schema testy 19. 12. 2026 PASS |
| MQTT collector runtime | IMPLEMENTOVÁNO v `app/backend/sjv_collector`; izolované MQTT testy včetně E3 PASS 19.–20. 12. 2026; `compose.yml` collector includuje; `deploy.sh` ho nespouští. Historicky 28. 12. 2026 byl collector na testovacím VPS nasazený. Dne 31. 12. 2026 collector na produkčním VPS zpracoval zprávy z `esp32-test`, dokončil TX1 a TX2 a publikoval Application ACK · **PROVOZNĚ OVĚŘENO**. SQL kontrola doložila 2 699 uložených telegramů z 90 různých měřidel. Aktuální stav běžícího collectoru zůstává samostatně ověřitelný stav |
| Decode worker a `meter_readings` runtime | NEIMPLEMENTOVÁNO; cesta končí `decode_queue` | |
| Alembic head zdrojového checkoutu | `0041_meter_installation_display` · **IMPLEMENTOVÁNO · NEOVĚŘENO**. Řetěz `0001`–`0041` je lineární. Izolovaný běh 30. 12. 2026 zůstal na `0039_install_initial_lock_all` · **IMPLEMENTOVÁNO · IZOLOVANĚ OVĚŘENO**. Izolované ověření není nasazení na živou databázi a nedokládá head 0041 | |
| Head produkční DB | **NEOVĚŘENO**. SQL kontrola 31. 12. 2026 doložila 2 699 uložených telegramů z 90 různých měřidel a Alembic head tím nedoložila. Zdrojový head 0041 ani izolovaný běh 30. 12. 2026 verzi produkční databáze nedokládají | |
| Head živé testovací DB | historický poslední doložený stav `0034_provision_role` · ověřeno 28. 12. 2026. Migrace 0034 je historicky provozně aplikovaná pouze na testovací DB, nikoli automaticky na produkci. Migrace 0035–0041 na produkční databázi jako aplikované doložené nejsou. Tento historický údaj se na produkční databázi nepřenáší. Migrace 0034 nedokončuje celý sběrný řetězec | |

Aktuální provozní stav projektu: [project-state.md](project-state.md).
