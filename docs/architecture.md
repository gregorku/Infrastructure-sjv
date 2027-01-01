# Architektura

Infrastructure-sjv je samostatný Docker Compose stack pro informační systém SJV. Veřejné jméno je `SJV_DOMAIN` v runtime `.env`. **Aktuální práce** probíhá na produkčním VPS v Incus kontejneru, který může nést hostname `sjv-monitoring`. Hostname sám o sobě prostředí neurčuje; testovací a produkční server mohou mít stejný hostname. Historické rozhodnutí [R42](decisions.md) z 19. 12. 2026 popisovalo tehdejší testovací prostředí a zůstává datované. Nezávisí na Nextcloudu, Home Assistantu, Authentiku ani Vaultwardenu. Aplikace je jen informační, bez rozúčtování nákladů.

PostgreSQL je centrální a jediný dlouhodobý zdroj pravdy (rozhodnutí 15 a **R39** v [decisions.md](decisions.md)). Data jsou nejcennější aktivum: MUST zůstat dlouhodobě použitelná **nezávisle** na konkrétním zařízení, koncentrátoru, transportu, backendu, DB klientu nebo webovém UI. Změna příjmu, zpracování nebo zobrazení MUST NOT znemožnit využití již uložených dat ani vést ke ztrátě původních údajů. ESP, ACRIOS i každý další vstup končí ve stejném modelu. ACRIOS je integrační partner. Konkrétní model a protokol nejsou vybrané a schéma na nich nezávisí.

Související dokumenty:

- **datový kontrakt (začni zde při změně dat/HW/firmware/transportu/DB/UI):** [data-contract.md](data-contract.md)
- rozhodnutí: [decisions.md](decisions.md)
- datový model: [database-design.md](database-design.md)
- příjem dat a deduplikace: [data-ingestion.md](data-ingestion.md)
- bezpečnost: [security.md](security.md)
- zálohy: [backup-strategy.md](backup-strategy.md)
- změny mimo repozitář (jen návrh, neschváleno): [external-changes.md](external-changes.md)
- firmware: [firmware-design.md](firmware-design.md)
- postup implementace: [implementation-plan.md](implementation-plan.md)

## Testovací a produkční prostředí (R42)

Schválené architektonické rozhodnutí: [R42](decisions.md). R7, R31, R39, R41, MQTT kontrakt a PostgreSQL jako zdroj pravdy se nemění.

| Prostředí | Účel | Aktuální evidence k 31. 12. 2026 |
| --- | --- | --- |
| Produkční VPS | Aktuální práce na sběrné části. Hostname `sjv-monitoring` sám o sobě prostředí neurčuje | **aktuální** prostředí. Dne 31. 12. 2026 byl vlastní image `infrastructure-sjv/wmbusmeters:3.1.1-sontex868` sestaven. Samostatný `test-wmbusmeters.sh` zatím neprošel. Dne 31. 12. 2026 collector zpracoval zprávy z `esp32-test`, dokončil TX1 a TX2 a publikoval Application ACK. SQL kontrola doložila 2 699 uložených telegramů z 90 různých měřidel. Decode worker zůstává NEIMPLEMENTOVÁNO a dekódovací provoz NENASAZENO. Alembic head produkční databáze je **NEOVĚŘENO**. Zdrojový kód má Alembic head `0043_decode_d5_allowlist` · migrace 0042 a 0043 **IMPLEMENTOVÁNO · NEOVĚŘENO**. Dne 30. 12. 2026 úspěšně proběhl izolovaný integrační testovací běh až do 0039 · **IMPLEMENTOVÁNO · IZOLOVANĚ OVĚŘENO**. Izolované ověření není nasazení na živou databázi a není novým provozním ověřením živé DB. Poslední doložený provozní stav živé testovací DB `sjv` zůstává z 28. 12. 2026: `0034_provision_role` · ověřeno 28. 12. 2026 dotazem na `alembic_version`. Migrace 0035–0043 na produkční databázi jako aplikované doložené nejsou. Migrace 0034 je historicky provozně aplikovaná pouze na testovací DB, nikoli automaticky na produkci. Historické izolované ověření `0032_building_entrances` zůstává datované 22. 12. 2026. Historická provozní migrace živé testovací DB na `0033_meter_registry_api` zůstává datovaná 26. 12. 2026. Historické izolované schema a MQTT testy 19. 12. 2026 a E3 ACK publish 20. 12. 2026 zůstávají datované. K1: PostgreSQL running a healthy, živá migrace tehdy `0031`. N2, `restic check` a `pgbackrest verify` jsou doložené 20. 12. 2026. Dne 31. 12. 2026 na produkčním VPS collector zpracoval zprávy z `esp32-test`, dokončil databázové transakce TX1 a TX2 a publikoval Application ACK. Produkční databáze měla podle SQL kontroly 2 699 uložených telegramů z 90 různých měřidel. Tento produkční příjem a uložení telegramů je **PROVOZNĚ OVĚŘENO** k 31. 12. 2026. Aktuální stav běžícího collectoru zůstává samostatně ověřitelný stav. Kompletní dekódování telegramů, runtime decode worker a ukládání dekódovaných odečtů a Sontex HCA zůstávají **NEIMPLEMENTOVÁNO**. Alembic head produkční databáze zůstává **NEOVĚŘENO**. Sběrný řetězec **není** ověřený jako celek. Migrace 0034 ho nedokončuje. Cesta končí `decode_queue`. Obnova celého Restic snapshotu zůstává otevřená |
| Historické testovací prostředí | Dřívější ověřování sběrné části. Záznamy z 20.–30. 12. 2026 patří tomuto historickému stavu | historické; poslední doložený stav živé testovací DB zůstává `0034_provision_role` k 28. 12. 2026. Tento údaj se na produkční databázi nepřenáší |

Dlouhodobý postup etap A–D je v [decisions.md](decisions.md#doplnění-20-12-2026-dlouhodobé-etapy-ad). Testovací data se do produkce nepřenášejí ([rozhodnutí 20. 12. 2026](decisions.md#doplnění-20-12-2026-testovací-data-se-do-produkce-nepřenášejí)). Historický plán etap A–D zůstává v decisions.md. Aktuální práce probíhá na produkčním VPS. Dne 31. 12. 2026 byl produkční příjem a uložení telegramů **PROVOZNĚ OVĚŘENO**. Alembic head produkční databáze a kompletní dekódování telegramů zůstávají **NEOVĚŘENO** respektive **NEIMPLEMENTOVÁNO**. Úspěšný test na VPS není povolením produkčního spuštění. Po budoucím přechodu testovací VPS slouží k dalšímu vývoji webu a dalších funkcí a nesmí neřízeně pokračovat v produkčním sběru. Historický požadavek R42 §3 na řízený přenos dat zůstává v decisions.md dohledatelný a je nahrazený. Zastavení testovacího collectoru a ošetření MQTT fronty / TX1/TX2 **nejsou** implementované.

## Kontext VPS

Aktuální práce probíhá na produkčním VPS. Hostname `sjv-monitoring` sám o sobě prostředí neurčuje. Tento repozitář DNS, HAProxy ani Incus nemění.

| Fakt | Zdroj |
| --- | --- |
| HAProxy na hostiteli: port 80 v režimu HTTP podle `Host`, port 443 jako TCP passthrough podle SNI, do Incusu s `send-proxy-v2` | `modules/server/haproxy-netcupVPSServer.nix` |
| `default_backend` míří na Nextcloud Gregora. Bez routy pro `SJV_DOMAIN` provoz pro jméno SJV skončí tam | tamtéž |
| Incus síť `incusbr0` = `10.10.10.0/24`, brána `10.10.10.1`, kontejner `sjv-monitoring` = `10.10.10.20` | aktuální nasazení |
| `PROXY_PROTOCOL_TRUSTED_IPS=10.10.10.1/32` je očekávaná zdrojová adresa HAProxy. Před spolehnutím se na ni se potvrdí skutečným provozem | runtime `.env` |
| V DNAT pravidlech jsou použité adresy `10.10.10.10`, `.11`, `.12`, `.100` | `modules/server/firewall/dnat-netcupVPSServer.nix` |
| Forward chain povoluje provoz do i z `incusbr0`. Provoz z Incusu do WireGuardu se maskuje | `modules/server/firewall/firewall-vps-netcup.nix` |
| WireGuard: `10.100.101.0/24` (správa z domova), `10.110.110.0/24`, `10.120.120.0/24` | aktuální nasazení |
| Výchozí Docker bridge `172.17.0.0/16` | Docker v kontejneru |

## Toky

```text
Uživatel ──HTTPS──► HAProxy VPS :443 (SNI, PROXY v2) ──► sjv-traefik :443
                                                          ├─ /api/*  ─► sjv-backend
                                                          └─ /*      ─► sjv-web
ESP ──MQTT/TLS :8883──► nftables DNAT VPS ──► sjv-traefik :8883 (TLS) ──► sjv-mosquitto :1883 ──► sjv-collector ─┐
ESP ──HTTPS──► HAProxy ──► sjv-traefik ──► /api/v1/ingest/* ──► sjv-backend ─────────┤
ACRIOS MQTT / HTTPS / UDP/DTLS / Platform API  (až po PoC, teď bez portu a bez kontejneru) ─┤
import CSV ──► administrace ────────────────────────────────────────────────────────┤
                                                                                     ▼
                                                              interní kontrakt příjmu
                                                                                     ▼
                                                              sjv-postgresql  (jediný zdroj pravdy)
                                                                                     ▼
sjv-worker: dekódování, timeout fragmentů, agregace, offline detekce, vyhodnocení alertů po COMMIT faktů (R41), odesílání e-mailů z `notifications`
sjv-postgresql ── archive-push ──► repozitář pgBackRest (lokální disk)
sjv-backup (restic 0.19.1, trvale) ──► wg1 ──► MikroTik doma (DNAT) ──► rest-server --append-only (domaPcServer)

Diagnostický odběr MQTT Exploreru (mimo ingest, collector telegramy z této cesty nepřijímá):
MQTT Explorer ──WireGuard──► 10.100.101.1:1883 ──DNAT──► 10.10.10.20:1883 ──► sjv-mosquitto :1883
MQTT Explorer pouze odebírá telegramy z brokeru.
Každý současně připojený MQTT klient musí mít unikátní Client ID. Druhý klient se stejným ID ukončí předchozí spojení (`session taken over`). Automatické opakované připojování obou klientů se stejným ID může způsobit cyklus vzájemného odpojování. Diagnostické instance MQTT Exploreru musí používat vlastní ID a nesmějí používat produkční ID `sjv-collector`. Kolize Client ID Explorerů se nesmí zaměňovat za restart collectoru.
Diagnostický host publish 10.10.10.20:1883 a síť sjv-mqtt jsou připravená konfigurace v aktuálním checkoutu.
Dne 28. 12. 2026 Mosquitto na testovacím VPS zaznamenal opakované `session taken over` u Client ID `mqtt-explorer-sjv-01`. Po ponechání pouze jednoho Exploreru uživatel potvrdil načítání telegramů. Úplné provozní ověření WireGuard DNAT a firewallu tímto zápisem není uzavřené.
Veřejná MQTT/TLS cesta ESP přes Traefik :8883 zůstává beze změny.
```

Adaptér jen převede bajty na interní kontrakt z [data-ingestion.md](data-ingestion.md). Cesty ACRIOS na obrázku nejsou služby v Compose. UDP listener a klient Platform API se přidají až po PoC a po samostatném schválení portu. Do té doby nemají kontejner, port ani tajemství. Všechny cesty zapisují stejné tabulky.

## Dvoustupňové filtrování W-MBus (schválený návrh)

ESP a server mají **oddělené** odpovědnosti. Wire formát, MQTT topics, envelope ani AES na zařízení se nemění. ESP **neobsahuje** AES klíče měřidel a **nedekóduje** obsah telegramu. Ve zdrojovém kódu od migrace 0040 drží historii AES klíčů tabulka `meter_aes_keys`. První klíč vzniká s registrací, rotace je samostatná operace a lookup podle uloženého raw telegramu je připravený pro budoucí worker. `sjv_worker` tabulku `meter_aes_keys` přímo nečte a obálku získá jen přes `EXECUTE` na `sjv_meter_aes_key_for_raw_telegram`. Worker lookupu nepředává vlastní čas ani nejistotu. Replay stejného `request_id` ověřuje keyed MAC odvozený z KEK. Historická AES registrace bez ověřitelné identity po 0040 skončí `request_id_conflict`. Změna KEK bez dokončené rotace, která přepočítá MAC spolu s obálkami, je zakázaná; rotace KEK teď není implementovaná. Decode worker zůstává **NEIMPLEMENTOVÁNO**. Schválené pořadí příjmu na serveru je [R45](decisions.md). Ve zdrojovém checkoutu collector ověřuje přijímač a měřidlo v ingress workeru před vložením do `runtime.jobs`. Tato implementace zatím není izolovaně ověřená a na testovacím VPS není nasazená.

```text
W-MBus RX
  → frame_check (délka / dostupnost údajů z DLL hlavičky; původní bajty beze změny)
  → [1] filtr výrobce (ESP32 / přijímač)  ← konfigurovatelný; výchozí pass-all
  → queue (flash) → MQTT/TLS → VPS
  → [A] ověření identity a oprávnění přijímače
  → [B] ověření topicu vůči autentizované identitě
  → [C] rychlé rozpoznání a odmítnutí nepovolených dat
       └─ nepovolený přijímač nebo měřidlo → odmítnout nová data;
            telegram do pracovní fronty povolených zpráv, TX1, TX2 ani ingest tabulek se nedostane;
            identita historického měřidla v `meters` a přijímače v `devices` zůstává
            (Application ACK unknown_meter jen u povoleného ESP a jen s msg_key)
  → [2] filtr evidence SJV (server)      ← manufacturer_code + wmbus_id vs registr
       └─ známé + povolené → TX1 uložení obálky
            → R37 proof a R20 deduplikace povolené položky
            → TX2 CRC / raw / denní keeper / decode_queue
```

Požadované pořadí serverového příjmu ([R45](decisions.md)):

1. Ověření identity a oprávnění přijímače.
2. Ověření topicu vůči autentizované identitě.
3. Rychlé rozpoznání a odmítnutí nepovolených dat.
4. U povoleného měřidla pokračování do TX1.
5. R37 proof a R20 deduplikace povolené položky.
6. TX2, CRC, raw evidence a případná dekódovací fronta.

Odmítnutá data nesmějí vstoupit do pracovní fronty určené pro povolené zprávy. MQTT callback `_on_message` zůstává krátký, neprovádí DB operace ani ACK a vkládá zprávu jen do omezené fronty `ingress_jobs`. Samostatný ingress worker s vlastním DB spojením ověří topic, `resolve_trusted_auth`, limity endpointu, MQTT obálku, `msg_key` a allowlist měřidel. Do `runtime.jobs` předá jen dávku s alespoň jednou povolenou položkou. Odmítnuté, izolované a nepovolené dávky dokončí ingress vrstva podle stávajících pravidel ACK. TX workery zachovají TX1, závěrečný allowlist re-check, TX2 a Application ACK. Cache allowlistu se nezavádí. Chyba nebo zastarání registru zůstává fail-closed a nesmí se zaměnit za běžné odmítnutí. Běžné odmítnutí collector nezastaví. Výchozí kapacity ve zdroji: ingress fronta 32, ingress worker 1, hlavní fronta v Compose 64, TX workery 2.

| Stupeň | Kde | Kritérium | Účel |
| --- | --- | --- | --- |
| 1 | ESP32 / přijímač | Manufacturer ID v DLL hlavičce W-MBus (M-field → kód EN 13757) | Omezení množství přenášených dat; **ne** per-meter whitelist |
| 2 | VPS / collector | `manufacturer_code` + `wmbus_id`, stav `active` a otevřená instalace. Výrobní číslo z typového štítku je v `meter_external_ids` / `nameplate` a filtr ho nepoužívá | Autoritativní rozhodnutí; nové telegramy nepovolených měřidel do ingest tabulek nepatří. Identita evidovaného měřidla v `meters` zůstává |

Zásady:

- Filtr výrobce na přijímači je **konfigurovatelný** a rozšiřitelný (Apator/Sontex nejsou pevný strop).
- Výrobce z **M-field**, ne z prefixu výrobního čísla. Server v `meter_ingress_filter` čte M-field i A-field `wmbus_id`.
- Rádiová identita `meter_key` má přesně 6 bajtů: normalizované M-field (2 B little-endian po smazání bitu 15) + A-field ID (4 B v kanonickém pořadí, opačném vůči přijatému `frame[4:8]`). Textový `wmbus_id char(8)` je 8 lowercase hex znaků kanonického ID. Příklad: přijaté `70 68 78 04` odpovídá `wmbus_id` `04786870`. `wmbus_version` a `wmbus_type` do klíče nevstupují. Ingress filtr páruje `manufacturer_code` + kanonické `wmbus_id`.
- Výchozí režim ESP: `pass_all`, po ověření allowlist; diagnostické počty dle výrobce.
- Filtr na ESP **nesmí** měnit původní telegram, `msg_key`, CRC ani `fmt`/`crc`.
- **Neznámá měřidla se odmítnou a jejich telegramy se neukládají.** Evidence neznámých rádiových měřidel ani jejich pozdější reprocess **nejsou** schválený cíl (R7, zpřesněné pořadím [R45](decisions.md)). Dřívější dokumentační náčrt „uchovat unknown“ je zrušen. Historické měřidlo v `meters` tímto odmítnutím nevzniká ani nezaniká.
- Nepovolený přijímač ani telegram nepovoleného měřidla nesmí zatěžovat aplikační zpracování, pracovní frontu ani databázi novými ingest záznamy ([R45](decisions.md)). Běžné odmítnutí se nesmí vydávat za systémovou chybu registru. Odmítnutí nových dat nemaže identitu v `meters` ani v `devices`.
- Historické měřidlo zůstává v `meters` a v historickém pohledu administrace. Není to neznámé měřidlo. Nový telegram se odmítne; identita, historické odečty, provenience, instalace a výměny zůstávají ([R44](decisions.md), R39). `retired` je terminální stav. Běžná aktivace ho na `active` nevrací. Měřidlo se stavem `active` bez otevřené instalace zůstává způsobilé k opětovné instalaci podle R44; to není návrat z `retired`. `remove_meter` ukončí instalaci vyplněním `removed_at` a `meters.status` nemění. `replace_meter` ukončí instalaci původního měřidla, zachová jeho identitu i historickou instalaci a založí instalaci nového měřidla. Historická instalace si ponechá původní `display_name` a `display_order`. Nová instalace standardně převezme označení měřicí pozice. Pokud původní instalace nemá `display_name` nebo `display_order`, výměna vyžaduje explicitní doplnění obou hodnot. `location` zůstává fyzické umístění. Původní měřidlo automaticky do `retired` nepřevádí. Ukončení instalace, výměna ani trvalé vyřazení nesmí poškodit historická data ani možnost jejich zobrazení. Detail: [decisions.md](decisions.md#doplnění-28-12-2026-ukončení-instalací-výměna-měřidel-a-zachování-historických-dat).
- Deaktivovaný (`disabled`) nebo vyřazený (`revoked`) přijímač zůstává v `devices`. `disabled` je dočasná deaktivace. `revoked` je trvalé vyřazení a terminální stav. Stavy nejsou zaměnitelné. Deaktivace sama o sobě není trvalé vyřazení. `resolve_trusted_auth` oba stavy odmítne a nová data do SJV nepustí. Dočasně deaktivovaný přijímač se zobrazuje v samostatném administrativním seznamu dočasně deaktivovaných přijímačů, nikoli mezi aktivními přijímači a nikoli v historickém pohledu. Vyřazený přijímač se zobrazuje v historickém pohledu přijímačů. Přechod do `revoked` je samostatná administrativní operace. Běžná aktivace `revoked` zpět do aktivního provozu nepřevádí. Nová archivní tabulka se nezavádí. Deaktivace ani vyřazení řádku `devices` fyzicky nemaže ani nepřesouvá. Zachování identity neznamená zachování oprávnění k MQTT komunikaci ani k příjmu nových dat. Detail: [decisions.md](decisions.md#doplnění-28-12-2026-evidence-přijímačů-disabled-a-revoked), [terminální stavy](decisions.md#doplnění-28-12-2026-terminální-stavy-retired-a-revoked).
- Změna seznamu měřidel SJV nevyžaduje firmware, pokud přijímač výrobce už propouští.
- Detail: [firmware-design.md](firmware-design.md), [data-ingestion.md](data-ingestion.md). Denní historie a raw 36 měsíců: [decisions.md](decisions.md) R39.

**Kód:** `meter_ingress_filter` (reject před TX1, bez durable unknown) odpovídá schválenému R7. Položka s chybějícím, neplatným nebo nekanonickým `msg_key` se izoluje: nevstoupí do TX1, neuloží se a nedostane Application ACK. Ostatní platné položky stejné dávky mohou pokračovat. MQTT PUBACK je jen potvrzení MQTT doručení. Není Application ACK ani potvrzením odstranění zprávy z persistentní fronty ESP. Systémová chyba databáze nebo allowlistu zůstává odlišným fail-closed případem. Ukládají se jen povolené telegramy. Původní rámce povolených telegramů včetně CRC se zachovají. Izolované a nepovolené položky se nesmějí uložit ani skrytě v `ingest_payloads.payload`. U smíšené dávky se může vytvořit bezpečný payload jen z povolených položek. Zachování původního rámce telegramu není totéž jako zachování původního formátování celého JSON payloadu. Ověření před pracovní frontou collectoru R45 ve zdrojovém checkoutu provádí ingress worker před `runtime.jobs`. Tato změna zatím není izolovaně ověřená ani nasazená. TX2 `evaluate_item` vloží `ingest_receipts` a po CRC uloží původní rámec na ten receipt, kanonický rámec do `raw_telegrams`, poslední platný telegram dne do `raw_telegram_daily` a každý `pending` telegram do `decode_queue`. Stejný přenos zachycený dalším přijímačem uvnitř `dedup_window` dostane vlastní receipt s vlastními časy, připojí se ke stejnému `raw_telegrams`, zvýší `receipt_count` a doplní `capture_device_ids`. Druhá dekódovací úloha nevznikne. Stejný obsah mimo okno se s původním přenosem nesloučí. Denní keeper není zdroj fronty. Dekódovací worker a AES v této etapě nejsou. MQTT collector je ve zdrojovém kódu E2.4.2-B/C. Izolované MQTT testy 19. 12. 2026 a E3 ACK publish 20. 12. 2026 prošly. Dne 28. 12. 2026 byl collector na testovacím VPS nasazený s `COLLECTOR_QUEUE_SIZE=64` a výchozími 2 workery. Po nasazení byl `running`, `healthy`, `Restarts=0`. Zvětšení fronty je provozní mitigace, nikoli definitivní řešení backpressure. Dne 31. 12. 2026 collector na produkčním VPS zpracoval zprávy z `esp32-test`, dokončil TX1 a TX2 a publikoval Application ACK · **PROVOZNĚ OVĚŘENO**. SQL kontrola doložila 2 699 uložených telegramů z 90 různých měřidel. Aktuální stav běžícího collectoru zůstává samostatně ověřitelný stav. Kompletní dekódování telegramů zůstává neimplementované. Collector nezapisuje `device_boots`. CRC neplatný telegram zůstane `crc_error` bez raw řádku. Cesta končí `decode_queue`.

## Služby

| Kontejner | Image | Sítě | Host port | Healthcheck |
| --- | --- | --- | --- | --- |
| `sjv-traefik` | `traefik` `v3.7.17` (tag i digest) | `sjv-proxy` (pevná IP), `sjv-internal` | `80`, `443`, `8883` (MQTT TLS), `8443` (jen `10.10.10.20`) | `traefik healthcheck --ping` |
| `sjv-crowdsec` | `crowdsecurity/crowdsec` `v1.8.2` (tag i digest) | `sjv-internal`, `sjv-egress` | žádný | `cscli lapi status` na portu 8080 |
| `sjv-postgresql` | lokální build z `postgres:19.0` a pgBackRest 2.60.1 | `sjv-internal` | žádný | `pg_isready` |
| `sjv-mosquitto` | `${MOSQUITTO_IMAGE}` (`eclipse-mosquitto:2.1.2-alpine@sha256:75d6662…`); `compose/50-mosquitto.yml` je v `compose.yml` `include:` | checkout: `sjv-internal`, `sjv-mqtt-admin`, `sjv-mqtt` | checkout: `1883` jen na `10.10.10.20`. Dne 28. 12. 2026 Mosquitto na testovacím VPS zaznamenal diagnostické Client ID `mqtt-explorer-sjv-01`. Úplné ověření publikace portu, DNAT a firewallu zůstává neuzavřené | odběr `$SYS` na 1883 s účtem healthcheck; **bez** přímé závislosti na PostgreSQL; **`deploy.sh` službu nespouští** |
| `sjv-backend` | plánovaný; HTTP server v `app/backend` není | `sjv-proxy`, `sjv-internal` | žádný | `GET /readyz` plánovaný |
| `sjv-collector` | lokální build `app/collector/Dockerfile`; kód `app/backend/sjv_collector`; `compose.yml` includuje `compose/60-collector.yml`; include neznamená spuštění; `deploy.sh` službu nespouští; nasazená fronta `COLLECTOR_QUEUE_SIZE=64`; výchozí workery 2 | `sjv-internal` | žádný | soubor heartbeat procesu; E2.4.2-B, E2.4.2-C a E3 **IMPLEMENTOVÁNO · IZOLOVANĚ OVĚŘENO**. Historicky 28. 12. 2026 na testovacím VPS **NASAZENO**, `running`, `healthy`, `Restarts=0`. Dne 31. 12. 2026 collector na produkčním VPS zpracoval zprávy z `esp32-test`, dokončil TX1 a TX2 a publikoval Application ACK · **PROVOZNĚ OVĚŘENO**. SQL kontrola doložila 2 699 uložených telegramů z 90 různých měřidel. Aktuální stav běžícího collectoru zůstává samostatně ověřitelný stav |
| `sjv-worker` | plánovaný; stejný image jako collector, jiný entrypoint | `sjv-internal`, `sjv-egress` | žádný | soubor heartbeat procesu |
| `sjv-web` | plánovaný; `app/frontend` v repozitáři není. Web se teď neimplementuje | `sjv-proxy` | žádný | HTTP na interní port |
| `sjv-backup` | lokální build, Restic `0.19.1` | `sjv-egress` | žádný | soubor heartbeat plánovače |

`sjv-backup` je trvalá služba. Restic i plánovač běží ve stejném kontejneru. Jednorázový `docker run` se nepoužívá.

Konvence převzaté z `Infrastructure-Nextcloud-Lu`:

- `restart: unless-stopped`, `security_opt: no-new-privileges:true`, `init: true`,
- logy `json-file` s `LOG_MAX_SIZE` a `LOG_MAX_FILES`,
- interní služby bez publikovaného portu,
- sítě jako `external`, zakládané skriptem s kontrolou překryvu,
- generovaný `traefik.yml`, režimy `PROXY_PROTOCOL_MODE` a `TRAEFIK_TLS_MODE`,
- správa bouncer klíče CrowdSec.

Rozdíly proti referenci:

- Traefik nemá `docker.sock` a nepoužívá Docker provider. Všechny routery jsou v souborech.
- Bez Dockge, Redis, Nginx+PHP a Metabase.

### Aktuální stav (B2)

Etapa B1b zavedla Traefik, CrowdSec a Compose základ. **B2** k tomu přidává bezpečnou lokální přípravu záloh a trvalý plánovač `sjv-backup`. Níže je současný stav repozitáře, ne historický popis B1b.

V repozitáři jsou `compose.yml`, `compose/00-networks.yml`, `compose/10-traefik.yml`, `compose/15-traefik-admin-port.yml`, `compose/20-crowdsec.yml`, `compose/30-backup.yml`, `compose/40-postgresql.yml`, `compose/50-mosquitto.yml`, `compose/60-collector.yml` a `compose/70-wmbusmeters.yml` (vše v `include:`), `backup/`, `postgresql/`, `configs/traefik/dynamic/`, `configs/crowdsec/` a `configs/mosquitto/mosquitto.conf`. Include collectoru neznamená, že je collector spuštěný. V repozitáři je i build context `wmbusmeters/`. `compose/70-wmbusmeters.yml` pojmenovává vlastní image a službu nespouští. Dne 31. 12. 2026 byl image sestaven na aktuálním produkčním VPS. Samostatný test zatím neprošel a decode worker zůstává NEIMPLEMENTOVÁNO. Samotná image není funkční integrační pipeline. Backend, worker a web v Compose provozu nejsou. Collector je ve zdrojovém kódu `app/backend/sjv_collector`. `sjv-postgresql`, `sjv-mosquitto` a collector `test.sh` ani `deploy.sh` nespouštějí (`deploy.sh` volá jen `up -d traefik crowdsec sjv-backup`). Diagnostický checkout `sjv-mqtt` neznamená nasazení collectoru. Izolované schema a MQTT testy používají vlastní dočasné kontejnery. Dynsec JSON zakládá ruční `init-mosquitto-dynsec.sh`; start brokeru je samostatný krok (veřejné MQTT TLS ukončuje Traefik). `sjv-backup` spouští `deploy.sh` jako plánovač `supervise`. Současný vzdálený Restic repozitář zakládá `init-backup.sh` jednorázovým `compose run --build --rm --no-deps sjv-backup init-repository`; to není start trvalé služby ani její restart. Pořadí patiček je `deploy.sh` → `init-backup.sh` → `post-deploy.sh`. `init.sh` a `deploy.sh` kopírují `postgresql/`, `backup/` a `wmbusmeters/` do stack build contextů. Image wmbusmeters se při deploy nestaví. Datový adresář PostgreSQL se tím nemění. Izolovaný test spustil `stanza-create`, `pgbackrest check`, plnou zálohu a obnovu do samostatného clusteru. `scripts/backup.sh` vytváří jen lokální přípravu včetně dumpu. Produkční `restore.sh` v repozitáři není. `scripts/restore-test.sh` je N2 test. `scripts/restore-snapshot-test.sh` v checkoutu je; doložený PASS tohoto běhu v aktuální evidenci není.

- Sítě jsou `external`. Zakládá je `deploy.sh` a označí je `com.infrastructure-sjv.managed=true`. Cizí síť se stejným jménem skript nemění ani nemaže. `sjv-internal` a `sjv-mqtt-admin` vznikají s `--internal`.
- Pevná adresa Traefiku na `sjv-proxy` je první adresa za branou této sítě. Počítá ji `deploy.sh` při renderu, zapíše do `runtime/traefik-proxy-address` a předá Compose jako `TRAEFIK_PROXY_ADDRESS`. V `.env` tato hodnota **není**. Holý `docker compose` (i jen `up -d sjv-mosquitto`) bez exportu této proměnné selže, protože `compose/10-traefik.yml` má `${TRAEFIK_PROXY_ADDRESS:?}` a Compose interpoluje celý projekt. Obalené volání v `scripts/lib/deploy/docker.sh` soubor načte samo; ruční start Mosquitta musí hodnotu exportovat (viz [operations.md](operations.md)).
- Traefik má jen file provider. `docker.sock` se nikam nemountuje. Veřejné webové porty jsou 80 a 443. Samostatný administrační port 8443 se publikuje pouze na `10.10.10.20` a je dostupný jen přes WireGuard podle následujícího bodu.
- **Administrace Traefiku:** samostatný entrypoint `admin` na TCP portu `8443`. Port se publikuje pouze na `10.10.10.20:8443` v Incus kontejneru `sjv-monitoring`. Přístup vede přes WireGuard `wg1` na VPS `10.100.101.1:8443`, odkud VPS provoz přesměruje na kontejner. Firewall VPS povoluje tento provoz pouze z `10.100.101.0/24` přes `wg1`. Dashboard chrání Traefik `ipAllowList`, BasicAuth a CrowdSec. Heslo je uloženo jako bcrypt hash mimo Git.
- Routy `sjv-api` (`http://sjv-backend:8000`) a `sjv-web` (`http://sjv-web:8080`) jsou připravené. Kontejnery těchto služeb tato etapa nespouští.
- MQTT TCP router (`runtime/traefik/dynamic/mqtt.yml`): entrypoint `mqtt` (`:8883`), `HostSNI(<MQTT_HOSTNAME>)`, TLS terminace v Traefiku, backend `sjv-mosquitto:1883`. Není to HTTP router.
- CrowdSec je na `sjv-internal` a `sjv-egress`, bez portu na hostu. LAPI je `crowdsec:8080`. Healthcheck volá `cscli lapi status`, takže Traefik čeká na skutečně dostupnou LAPI, ne na verzi binárky. Bouncer middleware se připojí až po `post-deploy.sh`, protože klíč v tu chvíli teprve vzniká.
- Traefik má kořen souborového systému jen pro čtení, zahozené capabilities kromě `NET_BIND_SERVICE` a zapisuje jen do ACME, logů a `/plugins-storage`. CrowdSec má zahozené všechny capabilities. Nepřepíná se na jiného uživatele: oficiální entrypoint zapisuje `/etc/crowdsec` a databázi a image nemá neprivilegovaný účet, pod kterým by tyto zápisy prošly.
- `traefik.log` rotuje Traefik sám (`maxSize` 20 MB, `maxAge` 14 dní, `maxBackups` 14, komprese). `access.log` rotuje `scripts/rotate-traefik-logs.sh` přes copytruncate, aby CrowdSec zůstal na stejném inode. Návrh timeru je v `ops/systemd/` a do NixOS se neinstaluje.

### Sítě

| Síť | `internal` | Členové | Účel |
| --- | --- | --- | --- |
| `sjv-proxy` | ne | traefik, backend, web | HTTP/HTTPS a publikace MQTT TLS `:8883` na Traefiku. Odchozí provoz Traefiku kvůli ACME a stažení pluginu |
| `sjv-internal` | ano | postgresql, mosquitto, collector, worker, backend, crowdsec, traefik | databáze, plain MQTT 1883, CrowdSec LAPI; Traefik sem předává MQTT po ukončení TLS |
| `sjv-mqtt` | ne | mosquitto | checkout: samostatná neinterní síť pro publikaci diagnostického portu `10.10.10.20:1883`; Traefik, backend ani web na ní nejsou. Nasazení na VPS a provozní ověření publikace přes tuto síť zatím neproběhly |
| `sjv-egress` | ne | crowdsec, worker, sjv-backup | odchozí provoz: CrowdSec hub, SMTP, rest-server |
| `sjv-mqtt-admin` | ano | mosquitto, jednorázový správní kontejner `mqtt-users.sh` | Dynamic Security správa ESP účtů; PostgreSQL na této síti není |

Proč jsou sítě oddělené:

- Kontejner, který je jen na síti `internal: true`, nemůže publikovat port ani navázat odchozí spojení. Proto Traefik publikuje `80`/`443`/`8883` ze `sjv-proxy` a CrowdSec, worker a `sjv-backup` potřebují `sjv-egress`.
- Zamýšlená izolace v aktuálním checkoutu: Mosquitto je na `sjv-internal`, `sjv-mqtt-admin` a `sjv-mqtt`. Traefik a collector ho dosáhnou přes `sjv-internal` jako `sjv-mosquitto:1883`. Správa ESP účtů ho dosáhne jen přes `sjv-mqtt-admin`. `sjv-mqtt` není interní, takže Docker na tomto hostiteli může publikovat `10.10.10.20:1883`. Samotné interní sítě publikaci portu neumožnily. Mosquitto touto změnou nesdílí Docker síť `sjv-proxy` s Traefikem, backendem ani webem. Traefik předává MQTT provoz do Mosquitta přes `sjv-internal` po ukončení TLS. Backend je na `sjv-internal` kvůli aplikačnímu provozu; veřejná MQTT cesta ESP MQTT přístup backendu nevyžaduje. Web je jen na `sjv-proxy` a k Mosquittu síťovou cestu nemá. Neinterní `sjv-mqtt` umožňuje odchozí konektivitu, kterou interní sítě nemají. Bind `10.10.10.20:1883` omezuje adresu publikace, nikoli zdrojové adresy klientů. Skutečné omezení na WireGuard musí zajistit firewall a DNAT VPS. Diagnostický host publish `10.10.10.20:1883` a síť `sjv-mqtt` jsou připravená konfigurace v aktuálním checkoutu. Nasazení této konfigurace na VPS zatím nebylo provedeno. Publikace přes `sjv-mqtt` a WireGuard DNAT/firewall zatím nebyly provozně ověřeny. Veřejná MQTT/TLS cesta ESP přes Traefik `:8883` zůstává beze změny.
- PostgreSQL a collector jsou jen na `sjv-internal` a ven se nedostanou. Správní kontejner MQTT účtů na `sjv-internal` není.
- Identita jednou zavedeného měřidla a přijímače zůstává trvale ([R44](decisions.md)). Připravené, aktivní a historické měřidlo zůstává v `meters`. Vyřazení identitu nemaže. `retired` a `revoked` jsou terminální stavy; běžná aktivace je nevrací ([doplnění 28. 12. 2026](decisions.md#doplnění-28-12-2026-terminální-stavy-retired-a-revoked)). Měřidlo ve stavu `active` bez otevřené instalace zůstává způsobilé k opětovné instalaci. Ukončení instalace, výměna a trvalé vyřazení zachovávají historické instalace, vazbu na byt, odečty, provenienci a denní hodnoty ([doplnění 28. 12. 2026](decisions.md#doplnění-28-12-2026-ukončení-instalací-výměna-měřidel-a-zachování-historických-dat)). U přijímačů platí oddělené stavy `disabled` a `revoked`: dočasně deaktivovaný přijímač patří do samostatného administrativního seznamu, trvale vyřazený přijímač do historického pohledu ([doplnění 28. 12. 2026](decisions.md#doplnění-28-12-2026-evidence-přijímačů-disabled-a-revoked)). Denní historie spotřeby se řídí R39. Ostatní provozní a technická data mají vlastní schválenou cyklickou retenci. R39 a ostatní retenční rozhodnutí R44 nemění. Cyklická retence provozních dat nesmí odstranit údaje nezbytné pro historické statistiky a zobrazení spotřeby.
- Budoucí webová administrace přijímačů patří do etapy D a není implementovaná. Její bezpečnostní omezení R43 nemění a nejsou nové rozhodnutí: backend musí bezpečně spolupracovat s PostgreSQL a Mosquitto Dynamic Security; přístup k PostgreSQL a administrativnímu MQTT rozhraní musí zůstat oddělený a minimálně oprávněný; PostgreSQL se nesmí připojovat do sítě `sjv-mqtt-admin`; kvůli administraci se nesmí rozšiřovat oprávnění `sjv_collector`; webový backend nesmí dostat neomezené administrátorské oprávnění k Dynamic Security; provisioning musí řešit částečné selhání mezi PostgreSQL a Mosquitto. Konkrétní síťové propojení ani nová služba se tímto zápisem neurčují. Detail: [security.md](security.md#zařízení).

Projektové sítě v `.env` jsou `172.20.0.0/24`, `172.21.0.0/24`, `172.22.0.0/24`, `172.23.0.0/24` a `172.24.0.0/24`, každá s branou `.1`. Jsou uživatelské, takže `update-env.sh` existující hodnoty ponechá. `check-env.sh` odmítne překryv mezi nimi a s `10.10.10.0/24`, `10.100.101.0/24`, `10.110.110.0/24`, `10.120.120.0/24` a `172.17.0.0/16`.

## Hostnames a TLS

| Proměnná | Účel |
| --- | --- |
| `SJV_DOMAIN` | web, API, HTTPS ingest |
| `MQTT_HOSTNAME` | jméno brokeru. **Aktuální runtime jméno:** `sjv-mqtt.serveftp.org`. Hostname `sjv-monitoring` ani toto MQTT jméno samo o sobě prostředí neurčuje. Stejná hodnota jako `SJV_DOMAIN` by znamenala MQTT na jménu webu; zde je záměrně jiné jméno (vlastní LE certifikát, Traefik `HostSNI`) |

Obě proměnné jsou uživatelské. Šablona v Gitu má `example.com` a `mqtt.example.com`. `check-env.sh` tato dokumentační jména odmítne. `update-env.sh` existující hodnotu v runtime `.env` ponechá a ze šablony ji nepřepíše. Jediný konfigurační zdroj veřejného MQTT hostname je `MQTT_HOSTNAME` (žádná paralelní proměnná).

**Změna 16. 12. 2026 (K4):** historické `mqtt.sjv.serveftp.org` DynDNS nepodporovalo (vnořený hostname) a **již se nepřekládá**. Jméno `sjv-mqtt.serveftp.org` → veřejná IP `45.83.105.123` je doložené runtime jméno. Hostname `sjv-monitoring` sám o sobě prostředí neurčuje. R40 beze změny: TLS na Traefiku `:8883` → plain MQTT `sjv-mosquitto:1883` na `sjv-internal`. Veřejný TLS + Dynsec ověřeny účtem healthcheck z externího stroje `testovaci` (K4.4–K4.5). Izolované MQTT testy collectoru 19. 12. 2026 a E3 ACK publish 20. 12. 2026 prošly. Dne 31. 12. 2026 collector na produkčním VPS zpracoval zprávy z `esp32-test`, dokončil TX1 a TX2 a publikoval Application ACK · **PROVOZNĚ OVĚŘENO**. SQL kontrola doložila 2 699 uložených telegramů z 90 různých měřidel. Aktuální stav běžícího collectoru zůstává samostatně ověřitelný stav. Kompletní dekódování telegramů zůstává **NEIMPLEMENTOVÁNO**. Aktuální práce probíhá na produkčním VPS; Alembic head produkční databáze zůstává **NEOVĚŘENO**.

### Obnova certifikátů

**Aktuální architektura (schváleno 2026-12-15):** veřejné MQTT TLS ukončuje Traefik. Mosquitto nemá veřejný certifikát ani PEM mount.

1. Traefik získává certifikáty Let's Encrypt přes HTTP-01 na entrypointu `web`. Vyžaduje routu HAProxy na portu 80 (E3 v [external-changes.md](external-changes.md)).
2. `deploy.sh` vždy vykreslí `runtime/traefik/dynamic/mqtt.yml`: TCP router `HostSNI(<MQTT_HOSTNAME>)` na entrypointu `mqtt` (`:8883`), TLS (LE `certResolver` nebo local `options`), služba `sjv-mosquitto:1883`.
3. Certifikát pro `MQTT_HOSTNAME` spravuje Traefik v `acme.json` stejně jako HTTPS. Při obnově LE Traefik servíruje nový certifikát na `:8883` bez zásahu do Mosquitta.
4. Starší návrh (TLS v Mosquittu + `cert-sync.sh` + PEM v `${DATA_DIR}/mosquitto/certs` + HTTP `mqtt-cert.yml` / `noop@internal`) je **nahrazený** a v checkoutu se **neimplementuje**.

Firmware ověřuje hostname a důvěřuje kořenovým CA ISRG Root X1 a X2 v aktualizovatelném balíčku ([firmware-design.md](firmware-design.md)).

### Konfigurace Mosquitta

Veřejné MQTT TLS ukončuje Traefik (rozhodnutí 5 nahrazeno / R40). V aktuálním checkoutu Mosquitto poslouchá jen plain `1883` na `sjv-internal`, `sjv-mqtt-admin` a `sjv-mqtt` a nemá přímou závislost na PostgreSQL. Diagnostický host publish je v checkoutu jen `10.10.10.20:1883`. Jde o připravenou konfiguraci v aktuálním checkoutu. Dne 28. 12. 2026 Mosquitto na testovacím VPS zaznamenal Client ID `mqtt-explorer-sjv-01` a po ponechání pouze jednoho Exploreru uživatel potvrdil načítání telegramů. Úplné provozní ověření publikace přes `sjv-mqtt` a WireGuard DNAT/firewall tím není uzavřené. Veřejná MQTT/TLS cesta ESP přes Traefik `:8883` zůstává beze změny. Image je `${MOSQUITTO_IMAGE}` (`eclipse-mosquitto:2.1.2-alpine` s digestem v `.env.example`); pluginy v oficiálním Alpine image: `/usr/lib/mosquitto_dynamic_security.so`, `/usr/lib/mosquitto_persist_sqlite.so`. Compose: `compose/50-mosquitto.yml` + `configs/mosquitto/mosquitto.conf`; `deploy.sh` broker nespouští.

```text
per_listener_settings false
allow_anonymous false

persistence_location /mosquitto/data/
global_plugin /usr/lib/mosquitto_persist_sqlite.so
plugin_opt_flush_period 5
plugin_opt_sync normal
# persistence true se s persistence pluginem nepoužívá (Mosquitto 2.1.2 zakazuje souběh)

plugin /usr/lib/mosquitto_dynamic_security.so
plugin_opt_config_file /mosquitto/data/dynamic-security.json

persistent_client_expiration 14d
max_queued_messages <hodnota podle kapacity — otevřené>
queue_qos0_messages false

listener 1883
# Docker sítě sjv-internal, sjv-mqtt-admin a sjv-mqtt; host publish jen 10.10.10.20:1883; dynsec autentizace platí i zde
```

- **Persistence (návrh):** SQLite plugin zapisuje `mosquitto.sqlite3` (za běhu i WAL/SHM) do `${DATA_DIR}/mosquitto/data` spolu s `dynamic-security.json`. Záloha musí respektovat konzistenci SQLite — nekopírovat jen hlavní DB soubor za běhu brokeru.
- **Dynsec bootstrap (varianta B, M1.2b):** jednorázový ruční `scripts/init-mosquitto-dynsec.sh` sestaví finální `dynamic-security.json` (bez `democlient`, bez stock rolí, deny-all default ACL, role `esp-device` / `collector` / `healthcheck` / `dynsec-admin`). Klienti bootstrapu: **jen** admin, collector, healthcheck. Role `esp-device` (ACL s `%u`) je v JSON; **ESP klienty bootstrap nevytváří** (každý přijímač později vlastní účet = `devices.code`). Hashe `$7$` vznikají přes `mosquitto_passwd -H sha512-pbkdf2 -U` v připnutém `MOSQUITTO_IMAGE`; plaintext není v argv ani Docker `-e`. JSON není v Gitu (`.gitignore`). Existující validní soubor se nepřepisuje; nevalidní/prázdný/symlink je odmítnut. `deploy.sh` bootstrap ani Mosquitto nespouští. Offline validátor: `scripts/check-mosquitto-dynsec.sh` (volitelně `--expect-from-env`: usernames z runtime `.env`, bez hesel). **Runtime K3+K4 (16. 12. 2026):** JSON 640; Mosquitto healthy na interním `1883`; veřejný endpoint Traefik `:8883` s platným a důvěryhodným TLS certifikátem pro `sjv-mqtt.serveftp.org`; healthcheck CONNECT/SUB `$SYS` PASS; nepovolené SUB/PUB → MQTT 5 reason `0x87`. Historicky 16. 12. 2026 ESP, collector a E2E telegramy zůstávaly neověřené. Dne 31. 12. 2026 collector na produkčním VPS zpracoval zprávy z `esp32-test`, dokončil TX1 a TX2 a publikoval Application ACK · **PROVOZNĚ OVĚŘENO**. Aktuální stav běžícího collectoru zůstává samostatně ověřitelný stav. Kompletní dekódování telegramů zůstává **NEIMPLEMENTOVÁNO**.
- Traefik předává MQTT jako TCP po ukončení TLS; dynsec username/password a ACL se nemění. Broker v logu typicky vidí IP Traefiku, ne IP zařízení (bez PROXY protocolu na MQTT entrypointu).
- `queue_qos0_messages false` je záměr: heartbeat (QoS 0) se pro odpojený collector nehromadí ([data-ingestion.md](data-ingestion.md)).
- Účty a ACL: [data-ingestion.md](data-ingestion.md#acl) a [security.md](security.md#zařízení).

## Rozhraní (API)

REST, prefix `/api/v1`, popsané přes OpenAPI. TS klient pro frontend se generuje z OpenAPI. Všechny měnící požadavky vyžadují CSRF token ([security.md](security.md)).

### Autentizace

| Metoda | Cesta | Popis |
| --- | --- | --- |
| POST | `/auth/login` | e-mail a heslo. Při MFA vrátí stav `mfa_required` |
| POST | `/auth/mfa/verify` | TOTP nebo obnovovací kód |
| POST | `/auth/logout` | zruší sezení |
| GET | `/auth/me` | uživatel, role, oprávnění |
| POST | `/auth/password/change` | změna hesla, zruší ostatní sezení |
| POST | `/auth/password/reset-request`, `/auth/password/reset-confirm` | reset přes jednorázový token |
| POST | `/auth/invitations/accept` | přijetí pozvánky |
| POST | `/auth/mfa/setup`, `/auth/mfa/enable`, `/auth/mfa/disable` | správa TOTP (`disable` není dostupné pro admin) |

### Člen (`member`)

Data jsou vždy omezená na období členství ([security.md](security.md), [database-design.md](database-design.md)).

| Metoda | Cesta | Popis |
| --- | --- | --- |
| GET | `/me/apartments` | byty a vlastní období členství |
| GET | `/me/apartments/{id}/meters` | měřidla v bytě během členství |
| GET | `/me/apartments/{id}/consumption?granularity=month\|year&from&to&medium` | spotřeba omezená na členství |
| GET | `/me/apartments/{id}/current` | aktuální kumulativní stav měřidel, označený jako celkový stav počítadla, ne jako osobní spotřeba (schválené R15) |
| GET | `/me/meters/{id}/readings?from&to` | odečty efektivního zdroje uvnitř členství |
| GET | `/me/exports/consumption.csv`, `/me/exports/consumption.pdf` | export vlastních dat |

### Administrátor (`admin`)

Servisní výměny a metrologická ověření, kalibrace a kontroly v této tabulce má jen role `admin`. Role `member` k nim přístup nemá. Role `technician` zůstává nepřiřaditelná a tyto operace nezíská. Předpona `/admin/` sama toto oprávnění nepopisuje.

| Metoda | Cesta | Popis |
| --- | --- | --- |
| CRUD | `/admin/buildings`, `/admin/apartments`, `/admin/users` | kmenová data. Mazání je soft delete, uživatel se nemaže (viz `anonymize`) |
| GET | `/admin/apartments/{id}/history` | časová osa bytu: členství, instalace, servisní výměny, zdroje. Ukončení instalace, výměna ani vyřazení historickou instalaci ani její vazbu na byt nemažou. Historie musí umět ukázat, které měřidlo bylo v bytě v daném období |
| GET, POST, PATCH | `/admin/apartments/{id}/members` | přiřazení a ukončení členství (`valid_from`, `valid_to`) |
| POST | `/admin/users/{id}/invite`, `/admin/users/{id}/disable`, `/admin/users/{id}/mfa-reset`, `/admin/users/{id}/anonymize` | správa účtu |
| CRUD | `/admin/meters` | měřidla. Založení vyžaduje počáteční zdroj odečtů |
| GET, POST | `/admin/meters/{id}/installations` | první instalace a odebrání bez náhrady. Instalace ukládá `display_name` a `display_order` měřicí pozice; `location` zůstává fyzické umístění. Výměnu tento endpoint sám neuzavírá. Odebrání odpovídá `remove_meter`: uzavře otevřenou instalaci vyplněním `removed_at`, `meters.status` nemění a historickou instalaci včetně původního označení nemaže |
| POST | `/admin/meter-replacements` | jen `admin`. Jediná cesta založení výměny. Odpovídá `replace_meter`. Jedna transakce uzavře původní instalaci s `final_value`, založí novou s `initial_value`, vloží `meter_replacement_events` a audit. Nová instalace standardně převezme `display_name` a `display_order` původní měřicí pozice. Explicitní změna se validuje a audituje. Pokud původní instalace označení nemá, výměna vyžaduje explicitní doplnění obou hodnot. Historická instalace si ponechá původní označení. Původní měřidlo zůstává v `meters` a do `retired` se automaticky nepřevádí. Nula je platná hodnota, NULL není |
| PATCH | `/admin/meter-replacements/{id}` | jen `admin`. Auditovaný `UPDATE` existujícího `meter_replacement_events`. Povinný důvod opravy je důvod auditního záznamu. `UPDATE` události, úprava souvisejících instalací, pokud k ní dojde, a `INSERT` auditu s `before`, `after` a tímto důvodem jsou jedna transakce. Integrita se ověří znovu na dvojici instalací po změně. `created_by` a `created_at` se nemění. `DELETE` není. Měnit lze `performed_at`, `performed_by`, `reason`, `old_installation_id`, `new_installation_id` a `note`. Změna `performed_at` projde jen spolu se stejným časem v `removed_at` původní instalace a v `installed_at` nové instalace. Změna `reason` projde jen spolu se stejným textem v `reason` nové instalace; `reason` původní instalace se nemění. Když se tyto instalační sloupce v požadavku nemění a nová hodnota by shodu času nebo důvodu porušila, PATCH změnu odmítne a nekonzistentní řádky neponechá. Změna `old_installation_id` nebo `new_installation_id` se posuzuje na obou odkazech po změně. Instalace, na kterou událost po změně již neodkazuje, se automaticky nemaže. Její odečty, `final_value`, `removed_at` ani další evidované hodnoty se automaticky nemažou ani nepřepisují a k kontrole této události už nepatří. Úprava stavu odpojené nebo nově přiřazené instalace musí být v požadavku výslovná, auditovaná a ve stejné transakci jako oprava výměny. Výsledná dvojice musí splnit všechny podmínky integrity R31. Pokud je splnit nelze, celá transakce se odmítne. Každý změněný řádek má v téže transakci audit. Význam polí je v [database-design.md](database-design.md) |
| GET | `/admin/meters/{id}/replacements` | jen `admin`. Servisní výměny, ve kterých měřidlo vystupuje |
| GET, POST, PATCH | `/admin/meters/{id}/verifications` | jen `admin`. Ověření, kalibrace a kontroly tohoto fyzického měřidla. Odpověď drží `result` a časové pokrytí odděleně. `POST` vloží záznam. `PATCH` je auditovaný `UPDATE`. Důvod opravy je povinný a je důvod auditního záznamu. Audit obsahuje `before`, `after` a tento důvod. `UPDATE` a `INSERT` auditu jsou jedna transakce. `created_by` a `created_at` se při opravě nemění. `meter_id` po vložení zůstává neměnný. `DELETE` není. Změny `result`, `performed_at`, `provider`, `valid_from` a `valid_until` jsou auditované. Endpoint pro hlídání metrologických termínů není |
| GET, POST | `/admin/meters/{id}/source-assignments` | historie a změna preferovaného zdroje |
| PUT | `/admin/meters/{id}/key` | budoucí zápis klíče AES. První klíč patří k registraci. Rotace je samostatná operace s explicitním `valid_from`. Hodnota se nikdy nevrací. Webové API **NEIMPLEMENTOVÁNO** |
| CRUD | `/admin/devices` | zařízení. Údaje se zobrazí jen při založení. `id` se nemění. Výměna SIM není nové zařízení |
| GET, POST | `/admin/devices/{id}/external-ids` | historie IMSI, IMEI a dalších identifikátorů. Uzavření staré hodnoty a vložení nové |
| GET, POST | `/admin/devices/{id}/capabilities` | zjištěné nebo zadané schopnosti transportu a payloadu |
| GET, POST | `/admin/devices/{id}/placements` | historie umístění |
| GET | `/admin/devices/{id}/firmware` | historie firmware |
| POST | `/admin/devices/{id}/revoke`, `/admin/devices/{id}/rotate-credentials` | odvolání a rotace |
| GET, PUT | `/admin/devices/{id}/config` | filtr výrobců ESP (`pass_all` / allowlist), intervaly, `replay_since` |
| GET | `/admin/devices/{id}/events` | provozní fakta (`device_events`); jen `admin` (R41) |
| GET | `/admin/devices/{id}/telemetry` | telemetrie přijímače; jen `admin` (R41) |
| GET, POST, PATCH | `/admin/meters/{id}/coverage` | očekávané pokrytí (skupinové/individuální); jen `admin` (R41/N1) |
| GET | `/admin/meters/{id}/diagnostics` | diagnostický stav měřidla (M17/M18); jen `admin` |
| GET, POST, PATCH | `/admin/alerts` | `alert_instances` / pravidla; uzavření auditované; jen `admin` (R41) |
| GET | `/admin/notifications` | fronta doručení vázaná na `alert_instance_id`; jen `admin` |
| GET | `/admin/telegrams`, `/admin/telegrams/{id}` | telegramy a jejich příjmy |
| GET | `/admin/ingest/receipts`, `/admin/ingest/payloads/{id}` | příjmy a původní obálka |
| GET | `/admin/ingest/rejections` | odmítnuté obálky |
| GET | `/admin/ingest/fragments` | neúplné, kompletní a odmítnuté sady fragmentů |
| GET | `/admin/decoded-observations` | dekódované hodnoty dodavatelů |
| GET | `/admin/unknown-meters` | legacy endpoint / sightings; **radio unknown se do DB neukládají** (R7) — endpoint nesmí být důvodem k obnově evidence cizích rámců |
| GET | `/admin/readings` | odečty všech streamů s filtry |
| POST | `/admin/readings/manual` | ruční odečet s důvodem |
| POST | `/admin/readings/{id}/corrections` | oprava s povinným důvodem |
| GET | `/admin/anomalies` | věrohodnost, replay, konflikty, nepotvrzené přechody zdroje; postupně mapovat na `alert_instances` (R41), ne paralelně druhý lifecycle |
| GET | `/admin/audit-logs` | audit s filtry |
| GET | `/admin/system/backup-status` | stav záloh ze souborů `state/` (mount jen pro čtení) |
| GET | `/admin/exports/*` | exporty CSV a PDF |

Endpointy výměn a ověření přijímají jen pole popsaná v [database-design.md](database-design.md). Fotografii, servisní protokol, předávací protokol, odkaz ani metadata dokumentu nepřijímají. Dokumenty uchovává předseda SJV mimo systém.

### Ingest a systém

| Metoda | Cesta | Popis |
| --- | --- | --- |
| POST | `/ingest/telegrams` | raw dávka, token zařízení |
| POST | `/ingest/readings` | decoded dávka, token zařízení |
| POST | `/ingest/events` | události |
| POST | `/ingest/heartbeat` | stav |
| GET | `/healthz`, `/readyz` | liveness a readiness, bez dat |

Cesty výše jsou kontrakt vlastního ESP a ručního importu přes administraci. Formát ACRIOS, až bude známý, dostane vlastní cestu nebo topic a zapíše stejné tabulky. Samostatná evidence odečtů pro tu cestu nevznikne. Platform API není příchozí HTTP.

## Data na disku

`/docker-data` musí být mountpoint Incus disku. `/docker-zaloha` musí být mountpoint samostatného Incus storage volume. Skript ani jeden z těchto disků nevytváří na kořenovém souborovém systému kontejneru. Aplikační data, stav a secrets zůstávají pod `/docker-data/infrastructure-sjv`. Lokální zálohy patří pod `/docker-zaloha/backups/infrastructure-sjv`.

| Účel | Cesta |
| --- | --- |
| Git checkout | `/incus-dir/git/Infrastructure-sjv` (konvence reference, potvrdit) |
| Stack, runtime, `.env` | `/docker-data/stacks/infrastructure-sjv` |
| PostgreSQL | `/docker-data/infrastructure-sjv/postgresql` |
| Mosquitto data | `/docker-data/infrastructure-sjv/mosquitto/data` — SQLite persistence a `dynamic-security.json`. Veřejné MQTT PEM nepoužívá (TLS v Traefiku) |
| Traefik | `/docker-data/infrastructure-sjv/traefik/{acme,logs,users,crowdsec,plugins}` |
| CrowdSec | `/docker-data/infrastructure-sjv/crowdsec/data` |
| Hlavní klíč aplikace (KEK) | `/docker-data/infrastructure-sjv/secrets/app-kek`. 32 bajtů, mód 0600/0400. Záloha KEK je oddělená od databázové zálohy. Bez KEK obnovená databáze obálky AES klíčů nerozbalí. Tato implementace KEK nevytváří |
| Stav skriptů | `/docker-data/infrastructure-sjv/state/` |
| Lokální zálohy (umístění A) | `/docker-zaloha/backups/infrastructure-sjv/` (`pgbackrest`, `preparations`, layout `dumps`/`files`) — `BACKUP_LOCAL_DIR`; `/docker-zaloha` je samostatný Incus storage volume |
| Vzdálená Restic kopie (umístění B) | append-only `rest-server` na `domaPcServer` přes WireGuard + DNAT (E5/E6); konkrétní LAN IP/porty **k doplnění** |

Dvě záložní umístění a stavy ověření: [backup-strategy.md](backup-strategy.md#dvě-záložní-umístění), [operations.md](operations.md#dvě-záložní-umístění), R39.

## Image a verze

- Žádný tag `latest`. Externí image mají v `.env.example` přesný tag a digest a `check-env.sh` odmítne neúplný tag.
- Lokální image se staví při `deploy.sh`. Base image je zafixovaná přes tag a digest, závislosti přes `uv.lock` a `package-lock.json`. Tag lokálního image je `infrastructure-sjv/<služba>:<git-commit>`. Commit se zapíše do `state/deployed-commit`.
- PostgreSQL je `19.0`. Base image `docker.io/library/postgres:19.0` má v `.env.example` tag i index digest (`POSTGRES_IMAGE`). pgBackRest je `2.60.1` (`PGBACKREST_VERSION`). Restic je zafixovaný na `0.19.1`. Traefik, CrowdSec a bouncer plugin jsou zafixované v `.env.example`: Traefik `v3.7.17`, CrowdSec `v1.8.2`, plugin `v1.8.1`. Řada 3.6 už nemá bezpečnostní podporu. Tag `v3.7.18` k 9. 11. 2026 nebyl vydaný.
- **Mosquitto:** `MOSQUITTO_IMAGE` v `.env.example` je `docker.io/library/eclipse-mosquitto:2.1.2-alpine@sha256:75d6662dee52c947dc9dd9c29f1d8d7ffef78ddaf38001caa09755681e8bbc98`. Služba je v `compose/50-mosquitto.yml` (součást `compose.yml` `include:`); konfig `configs/mosquitto/mosquitto.conf`. `deploy.sh` broker nespouští.
- **wmbusmeters:** základní laboratorně ověřená verze je **3.1.1**. `WMBUSMETERS_VERSION=3.1.1` v `.env.example` je pin verze, ne digest vlastního image. Zdrojový build context je `wmbusmeters/`. Cílový image `infrastructure-sjv/wmbusmeters:3.1.1-sontex868` byl 31. 12. 2026 sestaven na aktuálním produkčním VPS. `build-wmbusmeters.sh` dokončil sestavení včetně upstream testů driveru, po opravě závislosti Zlib a chyby SIGPIPE 141. Samostatný `test-wmbusmeters.sh` zatím neprošel: smoke test `--help`, `--version` a dostupnost driveru `sontex868` prošly, veřejný telegram selhal na `set_date` s výstupem `BAD_RULE_SET_DAY(...)` místo očekávaného `01.07.`. Hexadecimální zápis mapy `SET_DAY` je NEOVĚŘENO. Skutečné SJV telegramy tento test neověřil. Laboratorní evidence je v [wmbusmeters-sontex.md](wmbusmeters-sontex.md). Runtime decode worker není implementovaný. Dekódování není nasazené. Samotná image není funkční integrační pipeline. Zdroj dekódování je `decode_queue`, nikoli `raw_telegram_daily`. AES klíče nesmějí být v build kontextu, argumentech příkazové řádky, logách ani trvale ukládaných dekódovacích souborech. Apator a Sontex mají oddělené dekódovací a ukládací postupy. Sontex HCA registry 48–65 jsou historický profil, ne denní, měsíční ani kumulativní spotřeba, a nesmějí se ukládat do `meter_installations.initial_value` ani `meter_readings`. Existence HCA tabulek z migrace 0036 neznamená runtime writer. `compose.yml` includuje `compose/70-wmbusmeters.yml`; `deploy.sh` wmbusmeters nespouští ani nestaví. `jq` je hostitelská závislost `test-wmbusmeters.sh`, ne runtime závislost kontejneru wmbusmeters.
- Verze Pythonu, Node a rest-server se ověří a zafixují ve fázi 1. pgBackRest 2.60.1 má shodný formát `pg_control` a WAL s PostgreSQL 19.0. Izolovaný test touto dvojicí dokončil plnou zálohu a obnovu aktuálního clusteru. Doložení 20. 12. 2026 na testovacím VPS: lokální příprava, full backup, denní snapshot, N2, `restic check` a `pgbackrest verify`. N2 je obnova z lokálního pgBackRest a logická obnova dumpu, ne obnova celého Restic snapshotu. PITR na zvolený čas, obnova celého Restic snapshotu a produkční `restore.sh` zůstávají otevřené. Postup je v [operations.md](operations.md#záloha-a-obnova-postgresql).

## Skripty

Pořadí ručních kroků:

`init.sh` → `build-wmbusmeters.sh` → instalace hostitelského `jq` v Debian prostředí skriptů SJV → `test-wmbusmeters.sh` → `update-env.sh` → úprava runtime `.env` → `check-env.sh` → `create-dashboard-user.sh` → `deploy.sh` → `init-backup.sh` → `post-deploy.sh`

`jq` se instaluje příkazy `sudo apt-get update` a `sudo apt-get install -y jq`. Instalace patří do Debian prostředí, ve kterém se spouštějí skripty SJV, ne automaticky na fyzický NixOS hostitel. Není to závislost runtime image wmbusmeters a `test-wmbusmeters.sh` balíček neinstaluje.

`create-admin.sh` přibude s backendem. `reload.sh` zopakuje `deploy.sh` a sítě nemaže. `deploy.sh --render-only` jen vykreslí runtime a Docker nezavolá.

`deploy.sh` v etapě B2 dělá v tomto pořadí:

1. ověří `.env` dřív, než něco zapíše,
2. připraví adresáře a zkopíruje soubory bez tajemství,
3. vykreslí konfiguraci Traefiku,
4. mimo testovací režim založí projektové sítě a spustí `traefik`, `crowdsec` a `sjv-backup`,
5. nainstaluje kolekce CrowdSec, pokud už nejsou,
6. patička odkáže na `./scripts/init-backup.sh` (založení vzdáleného repozitáře), pak `./scripts/post-deploy.sh` (bouncer).

Databáze, migrace a další služby se do tohoto pořadí doplní ve svých etapách. `--remove-orphans` se nepoužívá. Dockge se nekontroluje.

## Plánované úlohy (systemd timers)

**Poznámka (2026-12-02):** Denní a WAL Restic dnes řídí **in-container** `sjv-backup supervise`, ne host systemd timery níže. Následující tabulka je historický / budoucí návrh; skripty `backup-remote.sh`, `backup-verify.sh`, `restore.sh`, `maintenance.sh` v `scripts/` **nejsou**. Rotace Traefik `access.log`: návrh v `ops/systemd/`, ne v `configs/systemd/`.

Unit soubory (návrh) měly být v `configs/systemd/` a instalovat je `init.sh`. Každý skript drží `flock` a zapisuje stav do `state/<úloha>.json`.

| Timer | Interval | Skript | Zámek |
| --- | --- | --- | --- |
| `sjv-backup.timer` | denně (full v neděli, jinak diff) | historický návrh: host `backup.sh` + snapshot `daily` — **dnes** příprava = `scripts/backup.sh`, snapshot = `sjv-backup` | `backup.lock`, při expire `repo.lock` exkluzivně |
| `sjv-backup-remote.timer` | každých 5 min | `backup-remote.sh --wal` | `remote.lock`, `repo.lock` sdíleně |
| `sjv-backup-verify.timer` | týdně | `backup-verify.sh` | `verify.lock` |
| `sjv-restore-test.timer` | měsíčně | `restore-test.sh --source remote` | `restore-test.lock` |
| `sjv-backup-status.timer` | každých 5 min | `backup-status.sh --alert` | žádný |
| ~~`sjv-cert-sync.timer`~~ | — | **nahrazeno:** MQTT cert spravuje Traefik; `cert-sync.sh` se nevytváří | — |
| `sjv-maintenance.timer` | denně | `maintenance.sh` | `maintenance.lock` |

Spolupráci zámků mezi zálohou a vzdálenou kopií popisuje [backup-strategy.md](backup-strategy.md).

Kontinuální práce (dekódovací fronta, timeout úplnosti fragmentů, offline detekce, vyhodnocení technických alertů po COMMIT faktů dle [R41](decisions.md), odesílání e-mailů z fronty `notifications` s povinným `alert_instance_id`) běží ve `sjv-worker`. Timeout fragmentů se uplatní, až bude zapnutý koncový bod, který fragmenty skutečně posílá. Automatické alerty na růst ESP fronty se nezavádějí (R41/M11, R37-O2). Metrologické termíny (R31) technické alerty nezakládají.

### Monitoring (R41) — oddělení vrstev

| Vrstva | Účel |
| --- | --- |
| `device_events` | provozní fakta přijímače |
| `alert_instances` | vyhodnocené problémy + životní cyklus |
| `notifications` | doručení (e-mail); vždy k alertu |
| `device_telemetry` | telemetrie přijímače (ne diagnostika měřidla) |
| `meter_diagnostic_*` | diagnostika evidovaných měřidel z dekódu (R7) |
| `meter_coverage_expectations` | očekávané vs ověřené vs dostupné pokrytí |

Členské UI technickou diagnostiku a alerty **nevidí** (jen `admin`). Role `technician` se nezavádí.

## Struktura repozitáře

```text
Infrastructure-sjv/
├── README.md  .env.example  .gitignore  compose.yml
├── compose/   00-networks.yml 10-traefik.yml 15-traefik-admin-port.yml 20-crowdsec.yml
│              30-backup.yml 40-postgresql.yml 50-mosquitto.yml (v include:; deploy nespouští)
│              55-backend.yml (plán) 60-collector.yml (v include:; deploy nespouští) 65-worker.yml (plán)
│              70-web.yml (plán webu; není totéž co compose/70-wmbusmeters.yml)
│              70-wmbusmeters.yml (v include:; profil wmbusmeters; image se při deploy nestaví)
├── wmbusmeters/ Dockerfile build.sh pins drivers/sontex868.xmq
├── configs/   traefik/ crowdsec/ mosquitto/ postgres/ systemd/
├── app/       backend/ (včetně zdrojového `backend/sjv_collector`); collector/Dockerfile je připravený; frontend/ je plánovaný, zatím není
├── scripts/   config.sh init.sh update-env.sh check-env.sh deploy.sh init-backup.sh post-deploy.sh
│              reload.sh test.sh shellcheck.sh create-dashboard-user.sh mqtt-users.sh
│              (cert-sync.sh nahrazen TLS terminací MQTT v Traefiku)
│              backup.sh restore-test.sh restore-snapshot-test.sh
│              upgrade.sh, maintenance.sh, backup-verify.sh a restore.sh v repozitáři nejsou
│              lib/{logging.sh,common.sh,env/,deploy/,backup/,crowdsec/,tests/}
└── docs/      architecture.md database-design.md data-ingestion.md security.md
               backup-strategy.md external-changes.md firmware-design.md
               implementation-plan.md decisions.md
               operations.md checks.md
```

Umístění firmware (`app/firmware/` nebo samostatný repozitář) se rozhodne při schválení jeho implementace.
