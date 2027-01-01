# Rozhodnutí

**Aktuální stav k 31. 12. 2026:** aktuální práce probíhá na produkčním VPS. Hostname `sjv-monitoring` sám o sobě prostředí neurčuje; testovací a produkční server mohou mít stejný hostname. Historické znění R42 z 19. 12. 2026 a etap A–D z 20. 12. 2026 zůstává níže jako tehdejší rozhodnutí. Testovací data se do produkce nepřenášejí. Zdrojový Alembic head je `0043_decode_d5_allowlist`. Migrace 0042 a 0043 jsou ve zdrojovém kódu · **IMPLEMENTOVÁNO · NEOVĚŘENO**. Dne 31. 12. 2026 na produkčním VPS collector zpracoval zprávy z `esp32-test`, dokončil TX1 a TX2 a publikoval Application ACK. SQL kontrola doložila 2 699 uložených telegramů z 90 různých měřidel. Alembic head produkční databáze je **NEOVĚŘENO**.

Stav: dokumentace po technické revizi (kolo 3) z 9. 11. 2026, doplněná 10. 11. 2026 o univerzální datovou vrstvu a ACRIOS (rozhodnutí 15–19), druhé kolo kontroly příjmu (20–24), třetí kolo (25–30) a upřesnění formulace 20 a 26 ve čtvrtém kole. Dne 17. 12. 2026 přibylo schválené **R41** (monitoring M1–M18, N1–N5); R7, R31, R36, R37-O2, R39 a MQTT topics/envelope se nemění. Dne 16. 11. 2026 přibylo rozhodnutí R31 o výměnách a metrologické historii. Téhož dne se uzavřely jeho tři otevřené body: metrologické lhůty a upozornění, význam `failed` a shoda `location`. R1–R30 zůstávají schválené a beze změny. Dne 17. 11. 2026 přibylo rozhodnutí R32 o doručení s prokázaným `message_ref` po `timed_out`. R1–R31 se nemění. Dne 20. 11. 2026 přibylo rozhodnutí R33 o PostgreSQL 19 a o zahájení ostrého sběru 1. 1. 2027. Znění rozhodnutí 1–32 a revizí R1–R32 se nemění. Téhož dne přibylo rozhodnutí R34 o dokončení ingest schématu a 26. 11. 2026 R36 o obecné telemetrii a bateriovém monitoringu. Znění R1–R35 se nemění. Dne 28. 11. 2026 přibylo schválené kontraktní rozhodnutí R37 o důkazu identity položky fronty vlastního ESP32 (`esp_queue_v1`). Znění R1–R36 se nemění. Téhož dne bylo schváleno doplnění **R37-O1** (D1, D2, D4, D6, D7) o application ACK, `content_mismatch` a oddělení MQTT PUBACK. Znění R20, R29, R35 a R37 se nemění; O1 je uzavírá v rozsahu ACK/receipt projekce. Téhož dne bylo schváleno doplnění **R37-O4** (varianta B) o trusted ESP MQTT příjem, DB pojistku P4 a SECURITY DEFINER funkce. Znění R20, R29, R35, R37 a R37-O1 se nemění. Dne 29. 11. 2026 bylo u O4 uzavřeno **U3**: `device_external_ids.origin` doplňuje hodnotu `collector` (technický původ operace důvěryhodného collectoru; není admin role). Dne 29. 11. 2026 bylo schváleno doplnění **R37-O2** o pořadí `seq` vůči LittleFS, obnově poškozených záznamů, vyčerpání `seq` a zákazu dropu nepotvrzených položek. Znění R20, R29, R35, R37, R37-O1 a R37-O4 se nemění. Téhož dne bylo schváleno doplnění **R37-O3** o NVS boot epochu, provisioning, eFuse kotvu, dvoufázovou rotaci `esp_instance` na zařízení a L5 committed record (včetně mikro-upřesnění L5-A/B/C). Téhož dne O3 doplňuje **explicitní administrátorskou autorizaci** každé rotace identity A→B (zařízení ani VPS nesmí rotaci schválit samy). Znění R20, R29, R35, R37, R37-O1, R37-O2 a R37-O4 se nemění mimo nezbytné odkazy na toto doplnění. Schválení R37/O1/O2/O3/O4 neznamená produkční připravenost collectoru, firmwaru, SQL migrací ani evaluatoru a **nenahrazuje** fyzické brown-out testy na ESP32-S3. Schválení dokumentace neznamená souhlas s nasazením. Dne 19. 12. 2026 přibylo schválené **R42** (testovací VPS a řízený přenos sběru do produkce). R7, R31, R39, R41, MQTT envelope/topics/ACK a PostgreSQL jako dlouhodobý zdroj pravdy se nemění. R42 samo o sobě neznamená dokončený přenos ani produkční připravenost. Dne 20. 12. 2026 je potvrzený dlouhodobý provozní postup etap **A–D** (dokončení datové části na testovacím VPS, čistá instalace, samostatně schválené produkční nasazení, další vývoj na testu). Téhož dne je výslovně rozhodnuto, že testovací data se do produkce nepřenášejí. Tento zápis nemění R7, R31, R33, R39, R41 ani datové kontrakty. Žádná z etap A–D není tímto zápisem označená jako dokončená. Dne 27. 12. 2026 přibylo schválené **R43** o správě a registraci přijímačů. R7, R31, R37, R39, R41, R42, MQTT envelope/topics/ACK a `sjv_registry` jako registr měřidel se nemění. R43 samo o sobě neznamená existenci webové administrace ani dokončenou databázovou registraci přijímačů. Téhož dne přibylo schválené **R44** o trvalé identitě měřidel a přijímačů, aktivní a historické evidenci. Téhož dne se R44 zpřesnilo podle schválené denní historie R39 a podle jednoznačných kategorií životního cyklu měřidel. R7, R31, R39, R41, R43, retenční lhůty a MQTT kontrakt se nemění. R44 samo o sobě neznamená implementaci administrativních operací, změnu schématu ani změnu retence. Dne 28. 12. 2026 přibylo schválené **R45** o okamžitém odmítání nepovolených přijímačů a rádiových měřidel. R7 zůstává základem zákazu ukládání neznámých měřidel a jejich telegramů. R45 zpřesňuje pořadí příjmu: fyzické měřidlo se ověří před TX1. R37 §3 bod 4 se pro nepovolené fyzické měřidlo nahrazuje pravidlem R45. MQTT envelope, topic names, formát `msg_key` a seznam ACK literálů se nemění. R45 samo o sobě neznamená hotovou implementaci ověření před pracovní frontou collectoru. Téhož dne přibylo schválené upřesnění evidence přijímačů `disabled` a `revoked`. Dočasná deaktivace a trvalé vyřazení zůstávají oddělené administrativní stavy. Význam R43, R44 a R45 se tím nemění. Toto upřesnění samo o sobě nerozhoduje odstranění MQTT účtu. Téhož dne přibylo schválené rozhodnutí, že `retired` u měřidla a `revoked` u přijímače jsou terminální stavy. Běžná administrativní aktivace je nevrací. Výjimečná oprava chybného vyřazení zůstává samostatný auditovaný postup a tímto zápisem se neimplementuje. Běžné ukončení instalace měřidla ve stavu `active` dál umožňuje opětovnou instalaci podle R44. Téhož dne přibylo schválené doplnění pravidel `remove_meter` a `replace_meter` a zachování historických dat. Ukončení instalace, výměna ani trvalé vyřazení nesmí poškodit historická data. `remove_meter` a `replace_meter` `meters.status` na `retired` nemění.

## Potvrzená rozhodnutí

| # | Rozhodnutí | Dopad |
| --- | --- | --- |
| 1 | PostgreSQL 18.x + pgBackRest pro WAL a PITR (**historický záznam**; aktuální cíl = **PostgreSQL 19.0** dle R33, data na 18 nevznikla) | Původně vlastní image `postgres:18.x` + pgBackRest; dnes `postgres:19.0` + pgBackRest 2.60.1 |
| 2 | Restic pro šifrované vzdálené zálohy | Snapshoty `daily` (celý repozitář pgBackRest, dumpy, soubory stacku) a `wal` (jen archiv WAL), viz [backup-strategy.md](backup-strategy.md) |
| 3 | Push na append-only `rest-server` přes WireGuard | VPS zálohy zapisuje a čte, ale nemůže je mazat ani přepsat |
| 4 | Další záložní kopie na domácím serveru je mimo rozsah projektu | Infrastructure-sjv ji nespravuje a její mechanismus není součástí projektové dokumentace |
| 5 | MQTT TLS ukončené přímo v Mosquittu (**historický návrh; nahrazeno R40**) | Původně PEM z Traefik ACME do Mosquitta. **Aktuálně:** TLS na Traefiku `:8883`, Mosquitto jen plain `1883`. Veřejný host publish portů `1883`/`8883` není povolen. Diagnostický plain MQTT port `1883` je výjimka publikovaná pouze na `10.10.10.20` a zamýšlená pro přístup přes WireGuard. Veřejná cesta ESP přes Traefik TLS `:8883` zůstává beze změny. |
| 6 | Vlastní firmware ESP s frontou a aplikačním ACK | Zatím jen návrh v [firmware-design.md](firmware-design.md) |
| 7 | Člen vidí historii jen za období svého členství v bytě | Přístup je oddělený od spotřeby, viz [database-design.md](database-design.md#historie-bytu-přístup-oddělený-od-spotřeby) |
| 8 | Aktivní role `admin` a `member` | `board` a `technician` existují v datech jako nepřiřaditelné |
| 9 | Bez Dockge | Deploy nekontroluje kontejner Dockge |
| 10 | Image se staví lokálně při deployi | Bez CI a GHCR. Base image mají přesný tag a digest |
| 11 | Plánované úlohy přes systemd timers | Zálohy, testy obnovy, certifikáty, údržba partitions, viz [architecture.md](architecture.md#plánované-úlohy-systemd-timers) |
| 12 | Dokumentace malými písmeny | Stejná konvence jako `Infrastructure-Nextcloud-Lu` |
| 13 | Aplikace je jen informační | Bez rozúčtování nákladů a bez výpočtu cen |
| 14 | Člen vidí aktuální kumulativní stav měřidla a historii jen za své členství | Hodnota je celkový stav počítadla, ne osobní spotřeba. Administrátor má kompletní historii |
| 15 | PostgreSQL je centrální a jediný dlouhodobý zdroj pravdy | Všechna data z koncentrátoru, zařízení, transportu i importu se evidují v jednom modelu SJV. Model nezávisí na výrobci, modelu zařízení ani protokolu |
| 16 | ACRIOS je integrační partner, ne vlastník modelu | Adaptér převádí příjem na jeden interní kontrakt. Oddělený model výrobce ani evidence odečtů podle transportu nevzniká |
| 17 | `devices.id` je neměnné a měřidlo nepatří koncentrátoru | IMSI a IMEI jsou externí identifikátory s historií. Výměna SIM nezakládá nové zařízení ani novou historii |
| 18 | Deduplikace raw telegramů zůstává a rozšiřuje se na pět případů příjmu | Stejná naměřená hodnota sama o sobě zprávy neslučuje. Neúplná fragmentovaná zpráva se dekodéru nepředává |
| 19 | Schéma je nezávislé na ACRIOS PoC | PoC je podmínka adaptéru daného zařízení, ne podmínka tabulek. Stejná brána platí pro dalšího výrobce |
| 20 | Idempotence prokázané položky je `(ingest_source_id, msg_key_namespace, msg_key, item_index)` | Jedna zpráva se zpracuje celá. Klíč bez `item_index` by druhou položku prvního doručení označil jako opakování. Hash těla klíčem není |
| 21 | Shoda rámce mimo důvěryhodné okno není potvrzená duplicita | `server_only` uloží vlastní telegram a odečet nezaloží. Bitově shodný rámec po přetočení `access_number` za 60 dní se ke staršímu nepřipojí |
| 22 | Čas ani hodnota dekódované položky nejsou identita měření | Nové pozorování zůstane. Druhý aktivní kumulativní odečet ve stejném čase nevznikne. Původní odečet se nepřepíše |
| 23 | Trvalá provenience odečtu je souhrn, ne kopie příjmu | `reading_provenance` plus verze, `frame_hash`, `receipt_count` a `capture_device_ids`. Payload a jednotlivé příjmy mají retenci. Rozsah upřesňuje rozhodnutí 28 |
| 24 | `group_key` není globálně jedinečné | Po ukončení sady se fragment bez prokázaného rozsahu `message_ref` izoluje. K nové sadě se nepřipojí. Upřesnění je v rozhodnutí 26 a 27 |
| 25 | Hash obsahu není identita zprávy | Stejný obsah bez prokázaného identifikátoru zůstane dvě pozorování se stavem `uncertain` |
| 26 | Nejednoznačný fragment se izoluje a `message_ref` bez prokázaného rozsahu sadu nespojí | Opožděný fragment staré sady se nepřipojí k sadě se stejným `group_key`. Text od zdroje není identita, dokud PoC nezapíše rozsah |
| 27 | Retence příjmu je 24 měsíců od `server_received_at` | Příjem nemá cizí klíč na starší telegram. Odkaz je ve sloupcích |
| 28 | Provenience neobsahuje id smazaných řádků | Nese zdroj, který odečet založil, a jen potvrzené další zdroje |
| 29 | MQTT a HTTPS nesdílejí `msg_key`, dokud to kontrakt neprokáže | Výchozí `msg_key_scope = transport`. Stejný text na druhém transportu je `id_collision` |
| 30 | `meter_readings_vendor_time_guard` chrání jen projekci | Konfliktní pozorování se vloží dřív než odečet a index je nesmaže |
| 31 | Výměna je servisní událost mezi původní a novou instalací. Metrologická historie patří fyzickému měřidlu | Stavy a plomby zůstávají v `meter_installations`. Fotografie a protokoly se neukládají. Znění je v R31 |
| 32 | Doručení s prokázaným `message_ref` po `timed_out` se neskládá | Původní sada zůstane. Nové doručení se nepřipojí, nevznikne `isolated` ani nová `collecting` a payload zůstane. Znění je v R32 |

## Retence

| Data | Retence | Mechanismus |
| --- | --- | --- |
| Odečty (`meter_readings`), denní hodnoty (`meter_daily_values`), souhrnná provenience (`reading_provenance`), příjmové zdroje (`ingest_sources`) | trvale | tabulky bez partitioningu. Odečty a provenience nemají cizí klíč na data s retencí |
| Původní obálky (`ingest_payloads`), položky obálky (`ingest_payload_items`) a příjmy (`ingest_receipts`) | 36 měsíců stáří měsíce přijetí | měsíční partitions. Položky se odpojí dřív než jejich payload |
| Kandidáti deduplikace (`ingest_dedup_candidates`), odmítnuté obálky (`ingest_rejections`) a dekódovaná pozorování (`decoded_observations`) | 24 měsíců stáří měsíce přijetí | měsíční partitions. Příjem z prosince se nemaže s telegramem z ledna |
| Normalizovaná telemetrie (`device_telemetry`) | 36 měsíců stáří měsíce `received_at` | měsíční partitions podle UTC `received_at` (R36; identita dle R41/M4) |
| Alert instance (`alert_instances`) resolved | výchozí 12 měsíců od `resolved_at` (konfigurovatelné) | `DELETE` jen uzavřených; open/acked se auto-nemazají (R41/N2) |
| Diagnostická historie měřidel (`meter_diagnostic_history`) | výchozí 36 měsíců | nezávisle na raw; current stav aktivního měřidla se nemaže (R41/N3) |
| Surové telegramy (`raw_telegrams`) | **Historicky:** všechny telegramy 24 měsíců. **Platné R39:** poslední telegram dne, **36 měsíců**. **SQL dnes:** unikáty / 24 měsíců (nesoulad) | Viz R39 a [data-contract.md](data-contract.md) |
| Fragmentové sady (`ingest_fragment_sets`) a fragmenty (`ingest_fragments`) | 24 měsíců od `first_received_at` a od `received_at` | bez partitioningu. Nejdřív `DELETE` fragmentů, potom sady, na kterou už žádný fragment neukazuje. Pozdní fragment sadu podrží. Každé doručení fragmentu je vlastní řádek |
| Události zařízení (`device_events`) | 12 měsíců stáří měsíce `received_at` | měsíční partitions. `partition_month` je měsíc UTC hodnoty `received_at`. `occurred_at` měsíc neurčuje |
| Audit (`audit_logs`) | dlouhodobě | bez partitioningu, hash řetězec, jen INSERT |
| Výměny (`meter_replacement_events`) a metrologická historie (`meter_verifications`) | trvale | bez partitioningu, řádky se nemažou. Skončená platnost ověření řádek nemaže |
| Klíče idempotence a deduplikace, epochy bootů | 60 dní | `DELETE` v dávkách. Delší než maximální stáří zprávy (30 dní) |
| Neznámá měřidla (`unknown_meter_sightings`) | 90 dní od posledního zachycení | `DELETE` |
| Pokusy o přihlášení, notifikace | 90 dní (návrh k potvrzení) | `DELETE` |

Mazání respektuje vazby: nejdřív kandidáti, příjmy, odmítnutí a pozorování měsíce přijetí, potom fragmenty, potom sada, na kterou už žádný fragment neukazuje, potom payloady a telegramy. Příjem na telegram cizí klíč nemá. Sada starší než svůj poslední fragment se nemaže. Retence se odloží, pokud v měsíci čekají telegramy na dekódování, telegramu ve stavu `decoded` chybí odečet, nebo na mazaný payload ještě odkazuje řádek téhož měsíce. `needs_review` a `ambiguous` bez odečtu retenci neblokují. Pořadí je v [database-design.md](database-design.md#retence-a-vazby).

Zálohy prodlužují faktickou dobu uložení. Roční snapshot restic drží data až 3 roky po jejich smazání z databáze. Patří to do záznamů o zpracování osobních údajů.

## Revize v kole 3

Změny proti dokumentaci z kola 2. Všech devět dokumentů je s nimi sladěných.

| # | Oblast | Problém v kole 2 | Rozhodnutí |
| --- | --- | --- | --- |
| R1 | Čas zachycení (`age_ms`) | `age_ms` uložené při prvním zachycení by bylo nulové. Kotva `server_received_at − age_ms` byla chybná, když broker držel zprávu pro odpojený collector | Fronta ESP uchovává referenci zachycení (`rx_instance`, `rx_boot`, `rx_uptime_ms`, `rx_unix_ms`) beze změny. `age_ms` se přepočítá při každém odeslání ve stejném bootu. Server odhaduje epochu bootu jako minimum `server_received − tx_uptime` z heartbeatů (QoS 0) a HTTPS. `captured_at_est = epocha + rx_uptime`. Ukládá se `server_received_at`, `captured_at_est`, `time_source` a nejistota. Nová tabulka `device_boots`. Validace a replay v [data-ingestion.md](data-ingestion.md#časový-model) |
| R2 | `msg_key` | `<boot_counter>-<seq>` se po vymazání flash opakuje | `<instance_id>-<boot_counter>-<seq>`, `instance_id` náhodných 64 bitů |
| R3 | Preferovaný zdroj | `meters.preferred_stream` bez historie. Ostatní streamy doplňovaly mezery, což mohlo míchat dvě nezávislá počítadla | Tabulky `source_streams` a `meter_source_assignments` (bez překryvu). Bez doplňování mezer a bez automatického přepnutí. Přechod navazuje na poslední kumulativní stav, kontroluje `V2 ≥ V1`, průtok a toleranci. Při nesplnění je zablokovaný do potvrzení administrátorem. Vše se audituje |
| R4 | Konzistence vzdálené kopie | Restic každých 5 min kopíroval celý repozitář pgBackRest i během zálohy a expire | `daily` jen v klidovém stavu po `pgbackrest backup`, `expire-auto = n` a expire až po snapshotu. `wal` jen `archive/`, se sdíleným zámkem proti expire. Obnova = `daily` + `archive/` z `wal`. Retence podle tagů |
| R5 | Sítě Docker | Síť `internal: true` nemůže publikovat porty ani odchozí spojení | Návrh v checkoutu: pět sítí `sjv-proxy`, `sjv-internal`, `sjv-mqtt`, `sjv-egress`, `sjv-mqtt-admin`. `sjv-internal` a `sjv-mqtt-admin` jsou interní. `sjv-mqtt-admin` slouží jen správě ESP MQTT účtů. Provozní stav VPS tato úprava neověřuje. |
| R6 | E-maily | Nebylo určeno, kdo posílá | Fronta `notifications`, odesílá worker (síť `sjv-egress`) |
| R7 | Neznámá měřidla | Telegramy se ukládaly do dekódování | **Schválený cíl:** ESP = filtr výrobce (omezení uplinku); server = výrobce + výrobní číslo vs evidence SJV. **Neznámá / nepovolená měřidla se odmítnou a do DB SJV se neukládají.** Evidence neznámých rádiových měřidel ani pozdější reprocess **nejsou** součástí cíle. ACK literál `unknown_meter` jen ukončí ESP frontu. Kód (`meter_ingress_filter`, reject před TX1) s tímto cílem souhlasí. Dřívější náčrt „uchovat unknown pro přiřazení“ je **zrušen**. Viz [architecture.md](architecture.md#dvoustupňové-filtrování-w-mbus-schválený-návrh) |
| R8 | `meter_readings` | Cizí klíče na tabulky s retencí by blokovaly mazání. `installation_id` duplikoval instalace | Bez cizích klíčů na raw a decoded, bez `installation_id`. Doplněno `receipt_count` a `capture_device_ids`. Trigger povolí měnit jen tyto sloupce a `superseded_at` |
| R9 | `decode_queue` | Bez vazby na telegram | Cizí klíč `(raw_telegram_id, raw_partition_month)`. Retence kontroluje frontu |
| R10 | REST API | Rozptýlené po dokumentech | Jeden katalog v [architecture.md](architecture.md) |
| R11 | Neověřené hodnoty | CPU a RAM kontejneru, kapacita fronty firmware a rychlosti linky byly uvedené konkrétně | `<CPU>`, `<RAM>`, kapacita jen jako vzorec, rychlost linky jen jako ilustrační výpočet |
| R12 | Denní hodnoty | Nebylo určeno, ze kterých streamů a v jakém časovém pásmu | Jen z efektivní řady (přiřazené streamy), den v `Europe/Prague` |
| R13 | Obnovovací přístup | Uživatel `sjv-vps` neodpovídal cestě `infrastructure-sjv/` při `--private-repos`. Druhý uživatel ve stejné instanci by k repozitáři neměl přístup | Uživatel VPS se jmenuje `infrastructure-sjv`. Návrh obnovy je vypnutá instance `rest-server-sjv-recovery` bez `--private-repos` s uživatelem `sjv-recovery`. Skripty ji nezakládají |
| R14 | Heartbeat a broker | Heartbeat nenesl časovou referenci. Broker mohl hromadit QoS 0 | `queue_qos0_messages false`. Heartbeat nese `instance`, `boot`, `uptime_ms`, `at` |
| R15 | Aktuální stav pro člena | Nebylo určeno | Schváleno. Člen vidí aktuální kumulativní stav měřidla, označený jako celkový stav počítadla, ne jako osobní spotřebu. Historické odečty a vypočítanou spotřebu vidí jen za období svého členství. Administrátor má kompletní historii |
| R16 | Retence odečtů | „dlouhodobě“ | „trvale“, podle zadání |

## Doplnění 10. 11. 2026: univerzální datová vrstva a ACRIOS

Rozhodnutí 15–19. Podrobnosti jsou v [architecture.md](architecture.md), [data-ingestion.md](data-ingestion.md), [database-design.md](database-design.md), [security.md](security.md) a [implementation-plan.md](implementation-plan.md).

| # | Pravidlo |
| --- | --- |
| 15 | Cokoli přijde z ACRIOS MQTT, ACRIOS UDP/DTLS, ACRIOS HTTPS, ACRIOS Platform API, vlastního ESP32/LILYGO, jiného koncentrátoru nebo z importu CSV a dalších podporovaných souborů, uloží se do PostgreSQL. Databáze není model výrobce. |
| 16 | Adaptér umí jen převod na interní kontrakt. Když zdroj pošle jen dekódovanou hodnotu, uloží se původní JSON nebo CSV. Chybějící raw telegram se nevymýšlí. |
| 17 | Interní `device_id` se po založení nemění a znovu se nepřiděluje. Výměna SIM uzavře staré IMSI nebo ICCID a přidá nové ke stejnému zařízení. Nový řádek `devices` vzniká při výměně hardwaru, ne při výměně SIM. Měřidlo nemá vazbu „patří koncentrátoru“. |
| 18 | Pět případů se eviduje odděleně: opakované doručení stejné zprávy, stejný telegram od více koncentrátorů, nový telegram se stejnou hodnotou, fragmenty jedné zprávy, opětovné dekódování novou verzí dekodéru. Každý příjem má záznam. Jeden skutečný odečet má jeden aktivní řádek `meter_readings`. |
| 19 | Fáze ACRIOS PoC ověří konkrétní zařízení dřív, než vznikne jeho adaptér. Tabulky na výsledek PoC nečekají a neobsahují sloupce jednoho modelu. Další výrobce dostane vlastní PoC a stejný model. |

R15 se tím nemění. Aktuální stav pro člena je dál poslední kumulativní stav přiřazeného streamu, označený jako celkový stav počítadla. Intervalové hodnoty a události ho nenahrazují. Nevyřešený rámec (`ambiguous`, `needs_review`, `suspect_replay`) a nevyřešené pozorování (`unresolved`, `conflict`) odečet nezaloží, takže tuto hodnotu samy neposunou.

## Doplnění 10. 11. 2026: druhé kolo kontroly příjmu

Rozhodnutí 20–24. Chrání se tím příjem, který by se jinak ztratil nebo sloučil s jinou zprávou. Podrobnosti jsou v [database-design.md](database-design.md) a [data-ingestion.md](data-ingestion.md).

| # | Proč tak a co by sloučení pokazilo |
| --- | --- |
| 20 | `PRIMARY KEY (device_id, msg_key)` neumí import a platformu bez zařízení, protože NULL v primárním klíči není. `ingest_sources.id` je identita zdroje a `devices.id` zůstává fyzická atribuce. Stejný `msg_key` dvou zdrojů jsou dvě zprávy. Klíč položky je `(ingest_source_id, msg_key_namespace, msg_key, item_index)`. Bez `item_index` by druhá položka téhož prvního doručení vypadala jako opakování celé zprávy a její odečet by nevznikl. Věta, že se neprokázaný identifikátor nahradí hashem těla, se ruší rozhodnutím 25. |
| 21 | Připojení bitově shodného rámce k telegramu z posledních 60 dní je širší než `dedup_window`. Osmibitové `access_number` se za těch 60 dní přetočí, takže shoda může být nové vysílání. Nový rámec se uloží zvlášť, kandidát se jen zaznamená a odečet nevznikne. Tím nevznikne falešná jistota a původní pozorování nezmizí. Spotřeba a R15 zůstanou na posledním důvěryhodném kumulativním odečtu. |
| 22 | Unikátní index na čase by dvě položky se stejným hrubým časem smazal do jednoho měření. Pozorování se ukládá vždy. Index `meter_readings_vendor_time_guard` jen brání dvěma aktivním kumulativním bodům v jednom čase. Stejný čas se stejnou hodnotou je `unresolved`, jiná hodnota je `conflict`. Ani jedno není `duplicate` a původní odečet se nepřepíše. Postup, který pozorování opravdu zachová, je v rozhodnutí 30. |
| 23 | `receipt_count`, `capture_device_ids` a verze neřeknou, který nepřiřazený zdroj a která položka odečet založily. `reading_provenance` to nese trvale, jeden řádek na odečet. Bajty a jednotlivé časy doručení se po 24 měsících neuchovávají podruhé. Rozsah souhrnu a zákaz odkazů na smazané řádky jsou v rozhodnutí 28. |
| 24 | `UNIQUE (device_id, group_key, partition_month)` by po uzavření sady další zprávu zahodil. `group_key` není globálně jedinečné. Věta, že po uzavření vznikne nová sbírající sada, se ruší rozhodnutím 26: opožděný fragment by se k ní přilepil. Věta, že partition příjmu je měsíc cíle cizího klíče, se ruší rozhodnutím 27: prosincový příjem by se smazal s lednovým telegramem. |

## Doplnění 10. 11. 2026: třetí kolo kontroly příjmu

Rozhodnutí 25–30. Mění věty z 20 a 24, které pořád mohly sloučit nebo předčasně smazat původní data. R15, PostgreSQL jako jediný dlouhodobý zdroj pravdy a rozhodnutí 15–19 se nemění. Podrobnosti jsou v [database-design.md](database-design.md) a [data-ingestion.md](data-ingestion.md).

| # | Proč tak a co by sloučení pokazilo |
| --- | --- |
| 25 | `sha256` těla nerozliší novou zprávu se stejným obsahem od opakovaného odeslání. Klíč se založí jen pro prokázaný identifikátor. Jinak zůstanou dvě doručení a dvě pozorování se stavem `uncertain` a druhý odečet nevznikne. |
| 26 | Po `timed_out` sady s `group_key = G` by další fragment s `G` spadl do nové otevřené sady a smíchal dvě zprávy. Bez prokázaného rozsahu `message_ref` se izoluje: payload zůstane, sada se nesloží a dekodér ji nedostane. `group_key` se nepovažuje za globálně jedinečné. Přítomnost textu `message_ref` rozsah neprokazuje. Prokázané znamená, že se identifikátor po dobu skládání neopakuje mezi endpointy, transporty, restarty ani v čase. Do té doby text zůstane na fragmentu a sadu nespojí. |
| 27 | Příjem z prosince 2028 uložený do lednové partition 2027 by se smazal asi měsíc po doručení. `partition_month` příjmu je měsíc `server_received_at`. Odkaz na telegram jsou sloupce bez cizího klíče, protože životnosti se liší. Po smazání telegramu se z odkazu řádek nenačte a cizí klíč se tím neporuší. |
| 28 | Trvalá provenience říká, který zdroj odečet založil, a v `confirmed_source_ids` které další zdroje byly potvrzená duplicita. Nejistý, konfliktní a izolovaný příjem do souhrnu nepatří. Neukládají se `receipt_id`, `payload_id` ani id telegramu, protože po retenci by to byly odkazy na smazané řádky. |
| 29 | Firmware ESP garantuje stejný `msg_key` při opakovaném odeslání záznamu fronty. Negarantuje jeden prostor pro MQTT a HTTPS. Výchozí `msg_key_scope = transport`. Stejný text na druhém transportu je `id_collision`, obě doručení zůstanou a `delivery_count` se mezi nimi nesčítá. |
| 30 | Dva vendor payloady se stejným časem mohou být dvě měření. Oba se uloží jako pozorování dřív, než se zkouší odečet. Index smí odmítnout druhý aktivní kumulativní bod. Nesmí smazat druhé pozorování ani přepsat první odečet. Administrátor rozhodne auditem. Dva aktivní body ve stejném čase dál nevzniknou, takže R15 dál ukazuje jeden aktivní kumulativní stav. |

Další upřesnění bez samostatného čísla:

- Uživatel se nemaže, ale anonymizuje (vazby na členství a audit). Kmenová data mají soft delete.
- Jedna přijatá zpráva je jedna transakce. Uložený výsledek se vede po položkách. Logické selhání jedné položky ostatní nepřeskočí. Neočekávaná chyba celou transakci vrátí a ACK se nepošle.
- Každé doručení fragmentu je řádek `ingest_fragments` s vlastním payloadem. Agregovaný počet doručení evidenci jednotlivých řádků nenahrazuje.
- Dva procesy, které současně nezaloží sadu, drží `pg_advisory_xact_lock` na rozsahu jedinečnosti. Konflikt unikátního indexu zopakuje vyhledání. Fragment se nezahodí a nepřipojí se k jiné sadě.
- Ruční PUBACK v paho-mqtt 2.x (`manual_ack`), `SIGHUP` u Mosquitta, podpora PROXY protocolu v Mosquittu, volba `expire-auto` v pgBackRest, atomičnost zápisu WAL a názvy voleb `services.restic.server` v NixOS jsou označené jako „k ověření“.
- **Mosquitto (technický návrh po auditu, ne nové číslované R):** Compose fragment `compose/50-mosquitto.yml` + include v `compose.yml`; image `eclipse-mosquitto:2.1.2-alpine` (manifest digest z Docker Hub API, produkční pin znovu ověřit); SQLite `global_plugin` místo `persistence true`; dynsec bootstrap variantou B (předpřipravený JSON); ACL a identity dle [architecture.md](architecture.md) / [data-ingestion.md](data-ingestion.md). Původní „TLS v Mosquittu“ (rozhodnutí 5) je **nahrazeno R40** (TLS v Traefiku). R5 v checkoutu popisuje pět Docker sítí včetně interní `sjv-mqtt-admin`. Provozní ověření této sítě na VPS zatím není.
- Runbook úplné obnovy na novém VPS (kroky 0–13) je v [backup-strategy.md](backup-strategy.md#úplná-obnova-na-novém-vps).

## Doplnění 16. 11. 2026: výměny a metrologická historie

**R31 – Výměny a metrologická historie měřidel**

Výměna měřidla je samostatná servisní událost propojující původní a novou instalaci. Počáteční a konečné stavy a čísla plomb zůstávají v `meter_installations`. Metrologická ověření, kalibrace a kontroly se evidují samostatně u konkrétního fyzického měřidla. Fotografie a protokoly se v systému neukládají; uchovává je předseda SJV. Výměna a změny metrologické historie jsou auditované.

R31 nerozporuje dřívější rozhodnutí a jejich znění nemění:

- R8 dál zakazuje `installation_id` v `meter_readings`. Výměna ho nepřidává.
- R15 a rozhodnutí 7 a 14 dál určují, co člen vidí. Výměna ani metrologická historie viditelnost člena nemění.
- Rozhodnutí 8 nechává role `board` a `technician` nepřiřaditelné. `performed_by` je jméno technika nebo firmy, ne přidělení role.
- Rozhodnutí 13 nechává aplikaci informační. R31 nezavádí rozúčtování, cenu ani automatické určování a hlídání metrologických lhůt.
- R3 a výpočet spotřeby zůstávají. Spotřeba se dál počítá uvnitř jedné instalace a jednoho počítadla.

Podrobnosti, constraint trigger a transakce jsou v [database-design.md](database-design.md). Oprávnění jsou v [security.md](security.md). Zobrazení metrologického záznamu drží výsledek úkonu a časové pokrytí odděleně. Věta R31 se tím nemění.

Uzavření tří otevřených bodů R31, 16. 11. 2026. Věta R31 ani rozhodnutí R1–R30 se nemění.

- Metrologické lhůty sleduje SJV samostatně mimo systém. Systém `valid_until` nepočítá, lhůtu podle druhu ani konstrukce měřidla neodvozuje, upozornění na blížící se ani prošlý termín nevytváří a odpovědnost za sledování těchto termínů nepřebírá. Tabulka `meter_verifications` zůstává. Administrátor může `performed_at`, `valid_from` a `valid_until` zapsat ručně, když údaje zná. Systém uložené údaje zobrazuje a povinnost dalšího úkonu z nich nedělá. Obecné notifikace ostatních provozních událostí zůstávají.
- `result` zůstává provozním označením výsledku konkrétního úkonu: `passed`, `failed`, `not_assessed`. Není to právní klasifikace. Systém z `failed` neoznačí měřidlo jako právně nezpůsobilé, neukončí ani nezruší jiné metrologické záznamy, nezakáže používání měřidla, nepočítá náhradní spotřebu a nevyvozuje sankce ani jiné právní důsledky. Výsledek a časové pokrytí zůstávají oddělené. Platí pro `verification`, `calibration` i `inspection`. O právních a provozních důsledcích rozhoduje SJV podle konkrétního úkonu a jeho podkladů.
- Výměna dál vyžaduje stejný byt, rozdílné fyzické měřidlo, časovou návaznost instalací a vyplněné konečné a počáteční stavy. Shoda `location` se nevyžaduje. Umístění je samostatný údaj každé instalace, při výměně se nekopíruje a jeho změna je přípustná.
- Označení a pořadí měřicí pozice patří instalaci (`meter_installations.display_name`, `meter_installations.display_order`). Fyzické umístění zůstává v `location`. Výměna standardně přebírá označení měřicí pozice. Historická instalace uchovává své původní označení. Pokud původní instalace označení nemá, výměna vyžaduje explicitní doplnění `display_name` i `display_order` a historický řádek nemění. Běžná výměna nemění stav fyzického měřidla na `retired`. Samostatná tabulka odběrných míst se nezavádí a sloupce se nepřidávají do `meters`. Import 97 měřidel zatím blokuje 35 kolizí `display_order` v rámci bytů. Jde o nevyřešenou závislost mezi samostatným pořadím topení a vody a schváleným unikátním indexem `(apartment_id, display_order)` pro otevřené instalace. Index se kvůli tomu nemění a pořadí se automaticky nepřepisuje.

## Doplnění 17. 11. 2026: doručení po `timed_out`

**R32 – Doručení s prokázaným `message_ref` po `timed_out`**

Když nové doručení nese prokázaný `message_ref` a odpovídající sada je už `timed_out`, původní sada zůstane beze změny. Doručení se k ní nepřipojí. Nevznikne `isolated`, protože `message_ref` je prokázaný, a nevznikne nová `collecting` se stejným `message_ref`. Payload doručení zůstane. Doručení se neskládá ani nedekóduje a eviduje se jako nepřiřazené, které vyžaduje samostatné vyhodnocení. Platí, dokud samostatný PoC neprokáže bezpečné zacházení s takovým doručením a nebude přijato nové rozhodnutí.

R32 nemění znění R1–R31. Doručení bez prokázaného `message_ref` dál zakládá vlastní `isolated`.

## Doplnění 20. 11. 2026: PostgreSQL 19 a termín ostrého sběru

**R33 – PostgreSQL 19 jako cílová major verze**

Cílová major verze databáze Infrastructure-sjv je PostgreSQL 19. Konkrétní báze lokálního image je `docker.io/library/postgres:19.0` s index digestem `sha256:bb6e70add742cd868fb62cb3b2f67d1dd2bdd2b65a521e778420748753687c60`. Tag `latest` ani pohyblivý tag `19` se nepoužije. pgBackRest je připnutý na 2.60.1 a patří do téhož lokálního image. Restic zůstává 0.19.1. Schválená koncepce zálohování se nemění. Zálohování a obnova na PostgreSQL 19 se ověří dřív, než 1. 1. 2027 začne ostrý příjem a uchovávání skutečných dat z měřidel. Tento termín je zahájení příjmu, ne dokončení informačního systému ani veřejného portálu.

R33 nemění znění rozhodnutí 1–32 ani revizí R1–R32. Rozhodnutí 1 dál zaznamenává dřívější volbu PostgreSQL 18.x. Databáze verze 18 v projektu nevznikla, takže se nemigrují existující data. Schéma se kvůli změně verze nemění: PostgreSQL 19.0 nezavádí globální indexy a odložený constraint trigger zůstává.

pgBackRest 2.60.1 vyšel 16. 11. 2026 a v poznámkách uvádí podporu PostgreSQL 19rc2. Proti zdrojům PostgreSQL 19.0 z 19. 11. 2026 se shoduje `PG_CONTROL_VERSION` 1905, `XLOG_PAGE_MAGIC` 0xD122 a rozložení `ControlFileData`, včetně `slru_pages_per_segment` a `data_checksum_version_init`. Konstanta katalogu vložená do pgBackRest je 202605131, vydání 19.0 má 202610061. Běžící nástroj čte `catalog_version_no` z `pg_control`. Záloha a obnova touto dvojicí se ještě nespustily.

## Doplnění 20. 11. 2026: dokončení ingest schématu

**R34 – Role fragmentu, fronta dekódování, měsíc události a druh údaje koncového bodu**

Čtyři pravidla doplňují migraci `0001_ingest_schema`. Znění R1–R33 se nemění.

1. Trigger `BEFORE INSERT OR UPDATE OF delivery_role` na `ingest_fragments` pustí `repeat` a `conflict` jen tehdy, když je nadřazená sada v tom okamžiku `collecting`. `collecting` už nese neprázdné `message_ref` a vyplněné `deadline_at`. `UPDATE`, který `delivery_role` nemění, trigger znovu nezkoumá. Trigger zákazu přechodu `isolated` zůstává. Unikátní index `message_ref`, skládání a evidence po `timed_out` se nezavádějí.
2. Řádek `decode_queue` vkládá přijímající proces ve stejné transakci jako nový telegram, a jen když vložení do `telegram_dedup_keys` dá výsledek `pending`. `sjv_collector` a `sjv_api` mají na frontu jen `INSERT`. `sjv_worker` řádek nevkládá. Frontu čte, bere ji `FOR UPDATE SKIP LOCKED`, aktualizuje `attempts`, `next_attempt_at`, `locked_by`, `locked_at` a `last_error` a po vyčerpání pokusů ji smaže. Collector dekódování a odečty nedostává.
3. `device_events.partition_month` je první den měsíce UTC hodnoty `received_at`. `received_at` je povinné. `occurred_at` je volitelný čas události a měsíc partition neurčuje. Řádek, jehož měsíc tomuto času neodpovídá, uložit nelze. Retence 12 měsíců se dál počítá od stáří `partition_month`.
4. `endpoint_credentials` drží tuto kombinaci: `bearer` a `basic` mají `storage = hash` a jen `secret_hash`; `client_cert` má `storage = hash` a jen `cert_fingerprint`; `dtls_psk` má `storage = kek_enc` a jen `secret_enc`. Příchozí ověření zůstává hash nebo otisk. Opakovaně použitelný DTLS PSK je šifrovaný AES-256-GCM. Hodnota se neloguje a nekopíruje do konfigurace ani do payloadu. `secret_enc` se rozšifruje jen v paměti procesu, který PSK oprávněně potřebuje. UDP/DTLS listener není přiřazený `sjv_collector`, `sjv_api` ani `sjv_worker`. Migrace proto `SELECT` na `secret_enc` těmto rolím nedává. Obecné `SELECT` role `sjv_readonly` z výchozích oprávnění vlastníka zůstává a není to právo pro použití PSK. Dřívější věta, že odchozí token platformy leží v `secret_enc`, tímto mapováním neplatí. Kam se token platformy uloží, R34 neurčuje a nový sloupec nezakládá.

Schválená oprava oprávnění v téže migraci odebírá `sjv_readonly` tabulkové `SELECT` na `endpoint_credentials` a ponechává čtení `id`, `endpoint_id`, `kind`, `storage`, `created_at` a `revoked_at`. `secret_enc` mezi nimi není. Znění R34 se nemění. Ukládání odchozího tokenu platformy zůstává mimo tuto tabulku a mimo Etapu 1. Přístup budoucího UDP/DTLS listeneru k `secret_enc` zůstává otevřený.

## Doplnění 21. 11. 2026: položky ingestovací obálky

**R35 – Trvalé uložení položek ingestovací obálky**

Systém zavádí samostatnou tabulku `ingest_payload_items`, která uchovává jednotlivé položky původní ingestovací obálky nezávisle na jejich následném vyhodnocení. Znění R1–R34 se nemění.

1. Každá položka náleží právě jednomu záznamu `ingest_payloads`. Vazba používá `payload_id` a `payload_partition_month` a odpovídající složený cizí klíč. Identita položky v rámci doručení je `(payload_id, payload_partition_month, item_index)`.
2. Skutečné položky se číslují od nuly v pořadí, v jakém byly přijaty ve zdrojové obálce. `item_index` je `NOT NULL` a nezáporný. Hodnota `-1` se v `ingest_payload_items` nepoužívá. Hodnota `item_index = -1` zůstává vyhrazena výhradně pro `ingest_receipts` evidující prázdnou obálku bez položek.
3. `ingest_payloads.payload` uchovává původní bajty celé obálky. `ingest_payload_items.original` uchovává původní bajty každé jednotlivé položky. Bajty obálky a bajty položek jsou samostatná data a nesmějí se vzájemně nahrazovat ani slučovat. Neznámý formát nebo druh položky nesmí zabránit uchování jejích původních bajtů. Hash obsahu není identitou zprávy a nesmí sloužit ke slučování doručení.
4. Vložení payloadu a všech jeho položek probíhá v jedné databázové transakci. Transakce se potvrdí pouze tehdy, pokud byly úspěšně uloženy payload i všechny položky. Při chybě kteréhokoli `INSERT` se vrátí celá transakce. Pozdější vyhodnocení položek probíhá v samostatné transakci. Jeho rollback nesmí odstranit již potvrzený payload ani položky.
5. `ingest_payload_items` představuje trvalé uložení vstupních položek, nikoliv jejich výsledek zpracování. `ingest_receipts` nadále eviduje konečný výsledek vyhodnocení jednotlivých položek. Pro neposouzenou položku se nevytváří předčasný receipt ani nový mezistavový status. Prázdná obálka má nula řádků v `ingest_payload_items` a jeden konečný receipt `invalid` s `item_index = -1`.
6. Textový `msg_key` sám o sobě není důkazem identity. Tabulka může uchovávat `msg_key`, `msg_key_namespace` a případnou `proof_basis`. `proof_basis` smí být použita k založení `ingest_message_keys` pouze tehdy, pokud její význam a ověřovací podmínky schválí samostatné rozhodnutí nebo výslovně schválená specifikace. Samotná hodnota boolean `identifier_proven` není dostatečným důkazem. R35 sama neschvaluje žádnou novou důkazní bázi ani obecnou důvěryhodnost transportu.
7. `sjv_collector` má na `ingest_payload_items` oprávnění `SELECT` a `INSERT`. `sjv_collector` nemá `UPDATE` ani `DELETE`. `sjv_api` nedostává oprávnění k této tabulce. `sjv_readonly` má pouze oprávnění potřebná pro čtení. `sjv_maintenance` má pouze oprávnění potřebná pro správu a retenci partition.
8. `ingest_payload_items` je měsíčně partitionovaná podle měsíce příslušného payloadu. Měsíc položky musí odpovídat `payload_partition_month`. Retence položek odpovídá retenci příslušných payloadů. Při odpojování měsíčních partition se nejprve odpojí `ingest_payload_items` a až poté odpovídající partition `ingest_payloads`. Údržba nesmí odstranit payload, dokud na něj existují uchovávané položky.
9. Payload bez konečných příjmů představuje nedokončené vyhodnocení. Po restartu lze vyhodnocení obnovit z původního payloadu a trvale uložených položek. Obnova nesmí používat hash jako identitu ani vytvářet duplicity telegramů či odečtů. Příjem, jehož vyhodnocení již bylo potvrzeno, se nesmí znovu zpracovat jako nový příjem.

R35 neschvaluje nové statusy příjmu, změnu `ingest_message_keys.outcome`, zápis do `meter_readings`, deduplikační algoritmus, pravidla fragmentace ani transportní adaptéry. Tyto oblasti zůstávají předmětem samostatného vyhodnocení a schválení.

**Upřesnění R35 (28. 12. 2026):** obecně se zachovávají původní bajty přijatých povolených telegramů. U MQTT dávky, jejíž všechny položky jsou povolené, `ingest_payloads.payload` uchovává původní přijaté bajty. U MQTT dávky, která obsahuje odmítnuté nebo izolované položky, se ukládá bezpečná obálka pouze s položkami, které vstoupily do TX1. Původní rámce povolených položek včetně CRC se nemění. Zachování původního rámce telegramu není totéž jako zachování původního formátování celého JSON payloadu. Původní nefiltrované transportní tělo se po filtraci neuchovává. R7 a R45 mají přednost před požadavkem na uchování celé transportní obálky. `payload_sha256` je kontrola integrity skutečně uložených bajtů a není identitou zprávy.

## Doplnění 26. 11. 2026: obecná telemetrie a bateriový monitoring

**R36 – Obecná telemetrie zařízení a bateriový monitoring**

Znění R1–R35 se nemění. Jde o dokumentační návrh; schválení R36 samo o sobě neznamená implementaci ani nasazení.

1. Normalizovaná data se ukládají do obecné tabulky `device_telemetry`, nikoli do nové bateriové tabulky. Telemetrie se měří v intervalu 900 sekund a normalizovaná data se navrhují uchovávat 36 měsíců.
2. R36 konkretizuje obecné pravidlo R27 pro nové retenční vrstvy: původní `ingest_payloads`, `ingest_payload_items` a `ingest_receipts` se uchovávají 36 měsíců. `ingest_message_keys` zůstává 60 dní, `raw_telegrams` a `decoded_observations` 24 měsíců a `device_events` 12 měsíců.
3. Doručení používá samostatný MQTT topic `sjv/v1/dev/{device}/telemetry` s QoS 1 a HTTPS `POST /api/v1/ingest/telemetry`. Obě cesty používají stejný interní kontrakt a existující identitu `ingest_message_keys` `(ingest_source_id, msg_key_namespace, msg_key, item_index)`.
   Jeden prvek `samples` je jeden kompletní vzorek, jehož payload může obsahovat více skupin hodnot současně. R36 neschvaluje nový sloupec `kind` ani nový deduplikační mechanismus. **R41 (M4) uzavírá** dříve otevřený bod: `device_telemetry` MUST nést úplnou složenou identitu `(ingest_source_id, msg_key_namespace, msg_key, item_index)`; nullable soft odkaz `(receipt_id, receipt_partition_month)` je povolen. MQTT topics/envelope se nemění.
4. Aplikační ACK se publikuje až po databázovém COMMIT. Zařízení odstraní vzorek z lokální fronty až po uložení odpovídajícího výsledku ACK. Heartbeat zůstává samostatný, QoS 0, s intervalem 60 sekund.
5. Významné změny a bateriové **fakty** se zapisují do `device_events` (`battery_low`, `battery_critical`, `power_source_changed`, `charging_changed`, `battery_sensor_fault` a další dle katalogu R41/N4), nikoli pro každý vzorek. Lifecycle upozornění a prahy s hysterézí řídí R41 (`alert_instances` / `alert_rules` / `notifications`); konkrétní prahové hodnoty se v R36 ani R41 nevydávají.

## Doplnění 28. 11. 2026: důkaz identity položky fronty ESP32

**R37 – Důkaz identity položky fronty vlastního ESP32 (`esp_queue_v1`)**

R37 plní požadavek R35 bodu 6 na samostatné schválení významu `proof_basis` pro vlastní ESP na MQTT. Znění R20, R29 a R35 se nemění. R37 je kontrakt; neimplementuje collector, firmware ani úpravu `evaluate_item`. Schválení R37 neznamená produkční připravenost.

### 1. Identita položky ESP fronty

1. `msg_key` identifikuje jednu položku persistentní fronty ESP, nikoli fyzické měřidlo (`meter_key`).
2. Kanonický formát: `<instance_id>-<boot_counter>-<seq>`, kde `instance_id` je právě 16 znaků `0-9a-f` (lowercase, 64 bitů), `boot_counter` a `seq` jsou desítkové zápisy uint32 bez zbytečných úvodních nul (výjimka: samotné `0`).
3. `instance_id` je náhodná 64bitová hodnota v NVS (nová po erase NVS/flash). `boot_counter` je monotónní uint32 v NVS. `seq` je uint32 v RAM od nuly v každém bootu.
4. Při opakovaném odeslání MUST zůstat stejné `msg_key`, uložené `rx.*` a původní wM-Bus bajty; `tx.*` a `age_ms` se MAY měnit.
5. Ethernet a LTE jsou dvě cesty ke stejnému MQTT; `msg_key_namespace` zůstává `mqtt` (R29). HTTPS není failover a `esp_queue_v1` na něj R37 nepřesouvá.

### 2. R20 a `item_index`

1. Tvar R20 PK `(ingest_source_id, msg_key_namespace, msg_key, item_index)` zůstává (rozhodnutí 20).
2. Pro `proof_basis = esp_queue_v1` MUST být složka R20 `item_index` vždy **0**. Unikátnost položky fronty nese `msg_key`.
3. TX1 `ingest_payload_items.item_index` zůstává pořadím položek v přijaté obálce (0…n−1) dle R35.
4. Změna pořadí položek při retry MUST NOT měnit R20 identitu `esp_queue_v1`.
5. Opakovaný stejný `msg_key` v jedné obálce: TX1 se MUST uložit; collector MUST nastavit `proof_basis = NULL` u **všech** položek této obálky (žádné částečné `esp_queue_v1`).

### 3. `proof_basis` a podmínky P1–P7

1. `proof_basis` NIKDY není autoritativní hodnota z těla zprávy ESP. Nastavuje ji pouze důvěryhodný collector (nebo ekvivalentní důvěryhodná serverová cesta) po ověření.
2. Schválená hodnota báze pro toto rozhodnutí: `esp_queue_v1`.
3. `identifier_proven` samo o sobě NENÍ důkaz a MUST NOT otevírat vznik `ingest_message_keys`.
4. Neznámé fyzické měřidlo MUST NOT bránit uznání `esp_queue_v1` ani R20 deduplikaci položky fronty. `unknown_meter` zůstává pozdější telegramovou větví.
5. Collector smí nastavit `esp_queue_v1` jen když současně platí:
   - **P1** transport `mqtt` a `device_id` / `ingest_source_id` z autentizace;
   - **P2** topic ACL shodný s autentizovaným zařízením;
   - **P3** kanonický `msg_key` (§1);
   - **P4** uplinková kanonická `instance_id = V` je vázána na autentizované `devices.id = D` přes aktivní `device_external_ids(kind = esp_instance, value = V)` patřící právě `D`, nebo právě úspěšnou první registraci volné `V` u `D` bez dosavadní aktivní instance (viz §6). Existence jiné aktivní instance `A ≠ V` u `D` P4 nesplní. Konflikt s cizí aktivní hodnotou ⇒ bez báze;
   - **P5** `msg_key_namespace = mqtt`;
   - **P6** `rx.instance` a `rx.boot` přítomné a shodné s `instance_id` / `boot_counter` v `msg_key`;
   - **P7** každá položka má vlastní `msg_key`; duplicita v dávce ⇒ §2 bod 5.
6. `evaluate_item` MUST zakládat / upsertovat `ingest_message_keys` pro ESP MQTT jen při uložené `proof_basis = esp_queue_v1` (a platných klíčových polích), nikoli z pouhého neprázdného textu `msg_key`. Library implementace tuto bránu plní (`_allows_r20` v `sjv_ingest.evaluator`). MQTT collector je ve zdrojovém kódu `sjv_collector`. Izolované MQTT testy 19. 12. 2026 prošly; v provozu nenasazený. Application ACK publish zůstává mimo library. E3 je IMPLEMENTOVÁNO · IZOLOVANĚ OTESTOVÁNO 20. 12. 2026 a v provozu nenasazený.

### 4. Immutable hash `esp_queue_immutable_v1`

1. Pro porovnání retry při existujícím R20 klíči se spočte SHA-256 nad pevnou posloupností length-prefixed chunků (`u32be(len) || bytes`), prefix ASCII `esp_queue_immutable_v1`.
2. Pořadí a typy chunků: `msg_key` (UTF-8); `msg_key_namespace` (UTF-8 `mqtt`); `original` (raw); `frame_original` (raw nebo prázdný chunk při NULL); `frame_format` (UTF-8 nebo prázdný); `crc_included` (NULL → prázdný chunk; false → `0x00`; true → `0x01`); `rssi` (NULL → prázdný; jinak int32be); `rx_instance_id` (NULL → prázdný; jinak UTF-8 16 lowercase hex); `rx_boot` (NULL → prázdný; jinak **u32be**); `rx_uptime_ms` (NULL → prázdný; jinak **u64be**, záporné nepřípustné pro bázi); `device_rx_unix_ms` (NULL → prázdný; přítomná nula → **u64be(0)**).
3. MUST NOT zahrnout `tx_*`, `age_ms`, `proof_basis`, `identifier_proven`, `server_received_at` ani TX1 `item_index`.
4. Otisk se MUST přepočítat z první uložené položky odkazované prvním receiptem (`ingest_message_keys.receipt_*` → `ingest_receipts` → `ingest_payload_items`) a z aktuální položky. Nový DB sloupec není nutný.
5. Shodný hash ⇒ MAY `duplicate_delivery` (jen `ingest_receipts.status`). Rozdílný hash při stejném R20 klíči ⇒ MUST NOT `duplicate_delivery`; mapování na receipt a application ACK je v **R37-O1** (`content_mismatch`).
6. Obecný význam `ingest_receipts.content_hash` se nemění.

### 5. Boot counter, NVS a fronta

1. Firmware MUST používat obnovitelný stav NVS: `boot_phase` ∈ {`idle`, `prepared`, `committed`}, `boot_counter`, `boot_next`.
2. Start: rezervovat `boot_next`, zapsat `prepared`, read-back; teprve pak commitnout `boot_counter` a vrátit `idle`. Výpadek v `prepared` MUST NOT způsobit dvojí inkrementaci.
3. Přetečení `boot_counter` nebo neopravitelné poškození identity ⇒ nový `instance_id` (ne wrap na 0 ve stejné instance) nebo stav identity unsafe.
4. Identity unsafe: MUST NOT vytvářet nové položky fronty s novými `msg_key`, dokud není bezpečný commit boot / nová instance.
5. Staré záznamy LittleFS MUST zachovat původní `msg_key` i po nové `instance_id`. Nová instance se vztahuje jen na nové záchyty.
6. Pořadí inkrementace `seq` vůči durable LittleFS commit, obnova poškozených záznamů, vyčerpání `seq` a zákaz dropu nepotvrzených položek jsou v **R37-O2**. Obnova NVS boot epochy, provisioning, eFuse a zařízeníová strana rotace `esp_instance` jsou v **R37-O3**. Fyzické brown-out ověření na ESP32-S3 zůstává otevřené pod O3 (implementace / HW).

### 6. Registrace `esp_instance`

1. Vazba je v `device_external_ids` (`kind = esp_instance`), omezení `uq_device_external_ids_active_value` (UNIQUE aktivní `kind+value` → SQLSTATE **23505**) a `ex_device_external_ids_active_kind` (exclusion jedné aktivní `esp_instance` na `device_id` → SQLSTATE **23P01`).
2. Jednotné pořadí zámků: (1) `SELECT … FROM devices WHERE id = $D FOR UPDATE`; (2) aktivní `esp_instance` řádky tohoto `$D` FOR UPDATE; (3) aktivní řádek s `value = $V` FOR UPDATE; (4) zápis / audit.
3. `$V` aktivní u cizího device ⇒ MUST NOT měnit cizí `valid_to` ani převzít hodnotu; audit `external_id_conflict` v úspěšné TX; bez `esp_queue_v1`.
4. Při 23505 / 23P01: bezpečný rollback, opakované načtení od zámku `devices`, nové vyhodnocení stavu.
5. Collector smí přidělit `proof_basis = esp_queue_v1` pouze tehdy, když současně platí:
   1. MQTT autentizace určila konkrétní `devices.id = D`;
   2. uplink obsahuje kanonickou `instance_id = V`;
   3. existuje aktivní vazba `device_external_ids(kind = 'esp_instance', value = V)` patřící právě zařízení `D`; **nebo** jde o první registraci volné hodnoty `V` u zařízení `D` bez dosavadní aktivní instance a tato registrace byla úspěšně provedena podle tohoto §6 (body 1–4). První registrace není rotace;
   4. všechny ostatní podmínky P1–P7 (§3) jsou splněny.
6. **Neshoda A ≠ B:** Pokud zařízení `D` již má aktivní instanci `A` a aktuální uplink obsahuje jinou instanci `B`, pak samotná autentizace zařízení `D` ani existence aktivní vazby `A` neopravňuje collector k přidělení `esp_queue_v1` pro `B`. V takovém případě MUST `proof_basis` zůstat NULL; collector MUST NOT automaticky uzavřít vazbu `A`; MUST NOT automaticky zaregistrovat `B` jako náhradu `A`; změnu instance MUST odmítnout jako prokázanou identitu fronty. Rotace `A` → `B` MAY proběhnout pouze po samostatně definované a ověřené autorizaci. **Automatická rotace** pouze proto, že uplink poslal jinou `instance_id`, **není tímto rozhodnutím schválena.** Model autorizace (výhradně explicitní schválení administrátorem, vázané na D/A/B/`rotation_id`) schvaluje **R37-O3** §3a. Persistence, API, ověření schválení při požadavku ESP, wire literály a technická idempotence zůstávají otevřené pod **R37-O4**.

### 7. Mimo rozsah R37

R37 neschvaluje: ACRIOS důkazní bázi, HTTPS `esp_queue_v1`, zápis `raw_telegrams` / odečtů, změnu wire JSON ESP, ani tvrzení, že collector/`evaluate_item` už R37 provádějí. Mapování receipt/ACK při content-mismatch a duplicitním `msg_key` v dávce schvaluje samostatné doplnění **R37-O1** níže (včetně literálu `content_mismatch`). Migrace CHECK a implementace zůstávají až po O1 jako implementační krok; O1 samotné schema nemění.

## Doplnění 28. 11. 2026: R37-O1 – application ACK a kolize `msg_key`

**R37-O1 – Application ACK, `content_mismatch` a oddělení MQTT PUBACK (D1, D2, D4, D6, D7)**

Uzavírá otevřený bod O1 u R37. Znění R20, R29, R35 a R37 (mimo nahrazení odkazu „O1 otevřené“ v §4 bodu 5) se nemění. R37-O1 je kontrakt; neimplementuje collector, migraci CHECK ani úpravu `evaluate_item`.

Schválená rozhodnutí:

| ID | Pravidlo |
| --- | --- |
| **D1** | Literál `content_mismatch` je povolený `ingest_receipts.status` a literál application ACK. Při něm se `ingest_message_keys` **nemění**. ACK.`status` = `content_mismatch` má **přednost** před `keys.outcome`. |
| **D2** | Při shodném `esp_queue_immutable_v1` (S1) je ACK.`status` = `ingest_message_keys.outcome`. `duplicate_delivery` je **pouze** receipt status nového doručení, nikoli náhrada původního výsledku v ACK. |
| **D4** | Duplicitní `msg_key` v jednom envelope (S3): `proof_basis = NULL` u všech položek (R37). Application ACK má **jeden** výsledek na unikátní `msg_key` se `status = invalid`. Všechny TX1 výskyty zůstávají dohledatelné v DB. |
| **D6** | Při `proof_basis = esp_queue_v1` a commitnutém terminálním výsledku včetně `invalid` MUST vzniknout / zůstat R20 klíč s `outcome` = první terminální výsledek (idempotentní ACK při retry). |
| **D7** | MQTT PUBACK ≠ application ACK. Application ACK se odesílá až po terminálním COMMIT **všech** TX2 položek daného doručení. PUBACK nejdřív po COMMIT TX1; smí být odložen až po TX2. PUBACK nevyjadřuje úspěch položky fronty. |

### Pořadí sestavení application ACK (unikátní `msg_key`)

Až když jsou všechny položky doručení terminálně vyhodnocené a jejich TX2 změny commitnuté, pro každý unikátní `msg_key`:

1. Toto doručení má receipt `content_mismatch` → ACK.`status` = `content_mismatch` (D1). Konec.
2. Envelope obsahuje jakýkoli duplicitní `msg_key` → ACK.`status` = `invalid` pro každý unikátní `msg_key` dávky (D4). Konec.
3. Existuje R20 a `esp_queue_immutable_v1` sedí → ACK.`status` = `keys.outcome` (D2); receipt smí být `duplicate_delivery`. Konec.
4. Terminální receipt bez R20 → ACK.`status` = `receipt.status`. Konec.
5. Jakákoli položka doručení bez terminálního COMMIT (včetně dočasné chyby bez COMMIT) → **neodesílat** application ACK.

Dočasná chyba bez COMMIT nezakládá terminální R20 výsledek ani application ACK; umožňuje recovery stejné TX1 trojice nebo nové doručení.

Wire tvar ACK zůstává položkový:

```json
{ "v": 1, "results": [ { "msg_key": "<instance>-<boot>-<seq>", "status": "<ack-status>" } ] }
```

`status` je aplikační výsledek dle pořadí výše. Firmware maže položku fronty podle `msg_key` po uložení terminálního ACK (stávající pravidlo ve firmware-design).

### Kontrakt vs implementace

Library `evaluate_item` otevírá R20 jen při `proof_basis = esp_queue_v1` (+ `mqtt` a platná identita), porovnává `esp_queue_immutable_v1` a při shodě nastaví `duplicate_delivery`, při neshodě `content_mismatch` bez změny `ingest_message_keys`. CHECK enum pro `content_mismatch` je v migraci `0005_receipt_content_mismatch`. Application ACK rozhodování (`sjv_ingest.ack`) a read-only loader (`ack_loader`) dodržují priority D1–D4. Hop B `manual_ack` je ve zdrojovém kódu `sjv_collector` a izolované MQTT testy 19. 12. 2026 prošly. E3 Application ACK publish je IZOLOVANĚ OTESTOVÁNO 20. 12. 2026. Provozní MQTT collector není nasazený.

## Doplnění 19. 12. 2026: Application ACK pro interní `crc_error`

R37-O1 ponechávalo mapování interního `crc_error` na ACK otevřené. Schválené uzavření **nemění** MQTT envelope, topic, verzi `v` ani seznam ACK literálů:

- `ingest_receipts.status` zůstává `crc_error`;
- R20 `ingest_message_keys.outcome` zůstává `crc_error`;
- Application ACK na wire posílá existující literál `invalid`;
- `crc_error` není ACK literál;
- vadný telegram nevytváří raw telegram, decode queue ani keeper.

Mapování platí pro větev receipt bez R20 i pro R20 `keys.outcome`, včetně retry `duplicate_delivery`. Priorita `content_mismatch` zůstává. Firmware se tímto rozhodnutím nemění; `invalid` už je dokumentovaný terminální ACK literál. Implementace etapy E1 je v kódu; izolovaný test E1 19. 12. 2026 prošel na `sjv` a `sjv_repeat`. MQTT collector je ve zdrojovém kódu a izolované MQTT testy téhož dne prošly; v provozu nenasazený. E3 Application ACK publish je IZOLOVANĚ OTESTOVÁNO 20. 12. 2026 a v provozu nenasazený.

## Doplnění 28. 11. 2026: R37-O4 – trusted ESP MQTT příjem a DB pojistka P4

**R37-O4 (varianta B) – Trusted-only nastavení `esp_queue_v1`, první registrace a BEFORE INSERT pojistka P4**

Uzavírá otevřený bod O4 u R37. Znění R20, R29, R35, R37 a R37-O1 se nemění. R37-O4 je architektonický kontrakt; neimplementuje Python collectoru, SQL migraci, triggery ani DEFINER funkce v repozitáři. Schválení O4 neznamená produkční připravenost.

### Schválená architektura

1. Produkční ESP MQTT příjem MUST používat samostatnou cestu `trusted_esp_accept(authenticated_device_id, envelope)`. Obecná knihovní `accept()` MUST vždy ukládat `proof_basis = NULL` (vhodné pro non-ESP a testy; ESP MQTT s bází MUST jít trusted cestou).
2. Trusted cesta v **jedné TX1** ověří P1–P7 včetně P4 a uloží položky s **konečným** `proof_basis ∈ {esp_queue_v1, NULL}`. Durable pending stav mezi TX1 a pozdějším nastavením báze se **nezavádí**.
3. První registrace volné `esp_instance` hodnoty `V` u zařízení `D` bez dosavadní aktivní instance MUST probíhat výhradně přes `sjv_esp_instance_register_free(device_id, value)` (`SECURITY DEFINER`, OWNER `sjv_owner`, pevný `search_path`, plně kvalifikované názvy, `REVOKE ALL … FROM PUBLIC`, `EXECUTE` jen `sjv_collector`). Parametry jsou pouze `device_id` a `value`; volající MUST NOT předávat `kind`, `origin` ani `valid_to`. Funkce hardcoduje `kind = 'esp_instance'` a `origin = 'collector'` (**U3** níže), drží zámky R37 §6 a při 23505 / 23P01 MUST NOT uzavírat cizí ani stávající vazbu. `sjv_collector` **MUST NOT** dostat obecné `INSERT` ani `UPDATE` na `device_external_ids`. Automatická rotace A→B zůstává zakázaná (R37 §6 bod 6; O3 §3a). `origin = collector` **není** administrátorské schválení rotace.
4. `BEFORE INSERT` trigger na `ingest_payload_items` zůstává **`SECURITY INVOKER`**. Při `NEW.proof_basis = 'esp_queue_v1'` MUST ověřit existenci payloadu, `transport = 'mqtt'`, `msg_key_namespace = 'mqtt'`, kanonický `msg_key`, shodu `payload.device_id` s autentizovaným zařízením položky a extrahovanou `instance_id = V`, a povinně zavolat `sjv_esp_p4_assert(device_id, instance_id)`.
5. `sjv_esp_p4_assert(device_id, instance_id)` je úzká `SECURITY DEFINER` funkce: OWNER `sjv_owner`; pevný `search_path`; plně kvalifikované názvy; `REVOKE ALL … FROM PUBLIC`; `EXECUTE` pouze `sjv_collector`; žádné parametry `kind` / `origin` / `valid_to`; **žádný zápis** do tabulek. Uvnitř: row-locky v pořadí R37 §6 prefixu — (1) `public.devices` řádek `D` `FOR UPDATE`; (2) aktivní `public.device_external_ids` řádky `kind = 'esp_instance'` zařízení `D` `FOR UPDATE` — a ověření, že aktivní instance má přesně hodnotu `V`. Jinak RAISE a INSERT neprojde.
6. PostgreSQL vyžaduje pro `SELECT … FOR UPDATE` také oprávnění `UPDATE` (alespoň na jednom sloupci zamčené tabulky). `sjv_collector` má na `device_external_ids` jen `SELECT` a **MUST NOT** dostat široké ani sloupcové `UPDATE` na tuto tabulku kvůli zamykání. Zámky P4 proto zajišťuje DEFINER assert (a registrace DEFINER funkce), nikoli INVOKER `FOR UPDATE` collectoru.
7. Trusted cesta i přímý `INSERT` s `esp_queue_v1` MUST používat stejný prefix pořadí zámků. Přímý INSERT bez platné aktivní vazby D↔V MUST selhat na triggeru / assertu. Holý `SELECT` bez row-locků nestačí proti souběžné změně vazby mezi kontrolou a COMMIT.
8. Trigger ani databáze samy **neprokazují** MQTT autentizaci identity `D` ani **P2** topic ACL. Tyto kontroly MUST zajistit collector před nastavením `esp_queue_v1`. DB pojistka kryje P4 (a kanonické MQTT/msg_key podmínky triggeru), nikoli P2.
9. `evaluate_item` MUST zakládat R20 pro ESP MQTT jen při uložené `proof_basis = esp_queue_v1` (R37 §3 bod 6; R37-O1 D6). Položka s `proof_basis` NULL MUST NOT otevřít R20 jen z textu `msg_key`. Library toto pravidlo implementuje. MQTT collector je ve zdrojovém kódu a izolované MQTT testy 19. 12. 2026 prošly; produkční nasazení collectoru chybí.

### Kontrakt vs implementace

`sjv_ingest.accept` ukládá `proof_basis` prázdnou. O4-B SQL (`sjv_esp_instance_register_free`, `sjv_esp_p4_assert`, BEFORE INSERT trigger, `origin = collector`) a library `trusted_esp_accept` jsou v repozitáři (migrace `0006`, T2). T3-B doplňuje library `wire_esp` a `auth_resolve`. T3-C.1 přidává pure dvoufázový orchestrátor. T3-C.2a/2b: `fetch_ack_candidates` + read-only `sweep_ack_run` (katalog partition, `build_application_ack`; bez MQTT publish). Hop B `manual_ack` je ve zdrojovém kódu `sjv_collector` a izolované MQTT testy 19. 12. 2026 prošly. E3 Application ACK publish je IZOLOVANĚ OTESTOVÁNO 20. 12. 2026. Dne 31. 12. 2026 collector na produkčním VPS zpracoval zprávy z `esp32-test`, dokončil TX1 a TX2 a publikoval Application ACK · **PROVOZNĚ OVĚŘENO**. Aktuální stav běžícího collectoru zůstává samostatně ověřitelný stav. Firmware PoC zůstává otevřený. (Retenční nesoulad docs 36 vs SQL 0003 24 měsíců u ingest payload/receipt zůstává samostatný otevřený problém.)

### U3 – `device_external_ids.origin = collector` (schváleno 29. 11. 2026)

Uzavírá otevřený bod U3 u R37-O4. Hodnoty `device_external_ids.origin`:

| Hodnota | Význam |
| --- | --- |
| `admin` | administrátorská operace |
| `heartbeat` | heartbeat |
| `api` | běžná API operace |
| `import` | import |
| `collector` | operace důvěryhodného collectoru |

1. `collector` je **technický původ** operace, nikoli administrátorská role ani oprávnění.
2. Stávající hodnoty `admin`, `heartbeat`, `api` a `import` zachovávají svůj význam.
3. První registrace `esp_instance` přes `sjv_esp_instance_register_free` MUST zapsat `origin = 'collector'` (hardcoded ve funkci; volající `origin` nepředává).
4. `sjv_collector` **MUST NOT** dostat obecné `INSERT` ani `UPDATE` na `device_external_ids`; zápis nové identity jen přes úzce vymezenou DEFINER funkci dle O4-B.
5. `origin = collector` **MUST NOT** schvalovat ani nahrazovat rotaci A→B. Každá rotace A→B vyžaduje explicitní administrátorské schválení dle **R37-O3** §3a (vazba D/A/B/`rotation_id`).
6. První registrace volné identity a autorizovaná rotace A→B zůstávají oddělené procesy.
7. U3 kontrakt je v repozitáři naplněn migrací `0006` (`ck_device_external_ids_origin` včetně `collector`); DEFINER registrace hardcoduje `origin = 'collector'`.

### Otevřené pod O4

- **Rotace A→B (serverová implementace):** model „výhradně administrátor“ a vazba na D/A/B/`rotation_id` jsou **schválené** v **R37-O3** §3a (ESP ani VPS nesmí rotaci schválit samy). Stále otevřené pod O4:
  - databázová persistence administrátorského schválení;
  - API pro administrátorské schválení;
  - ověření platného schválení při požadavku ESP;
  - přesné wire literály a retry sémantika (`A_still_active`, `rotated`, `already_same_rotation`, definitivní odmítnutí — názvy zatím nezávazné);
  - technické provedení idempotence stejného schváleného `D`/`A`/`B`/`rotation_id`.
- Idempotentní `sjv_esp_instance_register_free` při již aktivní stejné vazbě D–V.
- Zařízeníová strana drainu a dvoufázové rotace zůstává v **R37-O3**. R37-O2 je schváleno samostatně.

## Doplnění 29. 11. 2026: R37-O2 – `seq`, LittleFS commit a ochrana fronty

**R37-O2 – Pořadí `seq` vůči LittleFS, obnova poškozených záznamů, vyčerpání `seq` a zákaz dropu nepotvrzených položek**

Uzavírá otevřený bod O2 u R37. Znění R20, R29, R35, R37, R37-O1 a R37-O4 se nemění. Formát `msg_key` a wire JSON ESP se nemění. R37-O2 je kontrakt firmwaru / persistentní fronty; neimplementuje firmware ani LittleFS port. Fyzické brown-out testy NVS/boot jsou pod [R37-O3](decisions.md) (HW otevřené).

### 1. Durable boundary a přidělení `seq`

1. Úspěšný LittleFS `lfs_file_sync` / `lfs_file_close` (nebo ekvivalentní VFS `fsync` po zápisu) je **durable boundary** položky. Samotný úspěšný `write`, naplnění cache ani aplikační CRC **nejsou** důkazem trvanlivosti.
2. Přidělení `seq` MUST proběhnout pod mutexem **před** zápisem a durable sync.
3. Při selhání sync MUST NOT vrátit přidělené číslo. Mezera v číselné řadě `seq` je povolená.
4. Položka smí vstoupit do uplinku jen po úspěšném durable sync a úplné validaci záznamu.
5. `msg_key` zůstává `<instance_id>-<boot_counter>-<seq>` (R37 §1). `seq` ve `msg_key` je desítkový zápis uint32 v rozsahu `0` … `UINT32_MAX`.

### 2. Vyčerpání `seq`

1. Hodnotu `UINT32_MAX` lze v dané epoše `(instance_id, boot_counter)` přidělit právě jednou.
2. Následující přidělení MUST NOT způsobit wrap na `0` ve stejné epoše.
3. Stav vyčerpání MUST být reprezentovatelný bez přetečení uint32 (interně širší čítač, například `uint64_t seq_next`, **nebo** `uint32` + explicitní `seq_exhausted`). Volba reprezentace zůstává implementační.
4. Po spotřebování `UINT32_MAX` (stav `seq_exhausted`) MUST firmware přejít na novou boot epochu dle R37 §5, nebo — nelze-li epochu bezpečně potvrdit — zastavit příjem nových položek (identity unsafe / stop RX) a zachovat existující frontu.
5. Staré položky ve frontě MUST zachovat původní `msg_key` i po nové epoše.

### 3. Tři stavy při obnově LittleFS

Firmware MUST rozlišovat:

| Třída | Význam | Typický znak |
| --- | --- | --- |
| **Prokazatelně necommitnutý** | Payload nebyl durable commitnut | Zejména soubor / segment o velikosti **0 B** po `open`+`CREAT` bez úspěšného sync |
| **Commitnutý, ale poškozený** | Na disku je neprázdný obsah, integrita nesedí | `size > 0` a neplatný magic / version / len / CRC32 nebo jiná délková nekonzistence. Neplatné CRC **samo o sobě neprokazuje** necommitnutý zápis — může jít o poškození již commitnutých dat |
| **Neurčitelný** | Nelze bezpečně zařadit do předchozích tříd | Např. nečitelná hlavička, I/O chyba, nebo append segment, u kterého nelze dokázat absenci dalších commitnutých dat za vadným místem |

### 4. Obnova souborů a segmentů

1. Prázdný soubor o velikosti **0 B** MAY být odstraněn jako prokazatelně necommitnutý. Neodesílá se a nevzniká pro něj `msg_key`.
2. Neprázdný poškozený nebo neurčitelný soubor MUST NOT být automaticky odstraněn. MUST zůstat v karanténě s diagnostikou (možnost pozdější obnovy / forenzního exportu). Implementace karantény zůstává otevřená.
3. U append segmentů MUST NOT automaticky truncate od první chyby. Bez **důkazu**, že za vadným místem nejsou další commitnutá data, MUST zůstat celý segment. Způsob důkazu konce platných dat zůstává otevřený.
4. Nevalidní záznamy MUST NOT být odesílány. Platné záznamy MAY být odesílány jen po úplné validaci.
5. Žádná **nepotvrzená** položka MUST NOT zmizet automatickým cleanupem (včetně „opravy“ truncate nebo mazání bad CRC). Potvrzené mazání se řídí aplikačním ACK dle **R37-O1** a schválenými replay pravidly (`REPLAY_HOURS` / `replay_since` ve firmware-design).

### 5. Plná LittleFS

1. Při zaplnění oddílu fronty MUST NOT zahazovat segment ani položku, která obsahuje alespoň jednu nepotvrzenou položku.
2. Nelze-li bezpečně uvolnit místo bez ztráty nepotvrzených dat, MUST zastavit příjem nových položek nebo použít bezpečný backpressure. Existující fronta zůstává.
3. Automatický serverový alarm z návrhového `queue_overflow` se nepředpokládá; kontrakt události zůstává otevřený.

### Otevřené pod O2 (implementace)

- Implementace karantény, diagnostiky a případného offline recovery nástroje.
- Důkaz, kdy lze bezpečně určit konec platných dat v append segmentu a případně provést opravu.
- Volba interní reprezentace `seq_next` (`uint64_t` nebo `uint32_t` + `seq_exhausted`).
- Konkrétní LittleFS / VFS port a ověření sync sémantiky na cílové desce.
- Fyzické power-cut testy fronty na cílovém ESP32-S3 (sdílené s O3 HW).

## Doplnění 29. 11. 2026: R37-O3 – NVS boot epocha, provisioning a rotace na zařízení

**R37-O3 – Obnova NVS identity, eFuse provisioning, dvoufázová rotace `esp_instance` a L5 committed record**

Uzavírá dokumentační bod O3 u R37 v rozsahu **kontraktu zařízení**. Znění R20, R29, R35, R37, R37-O1, R37-O2 a R37-O4 se nemění. Formát `msg_key` a wire JSON ESP se nemění. Kde R37 §5 bod 3 uvádí „nový `instance_id` … nebo identity unsafe“, O3 **závazně volí** větev UNSAFE / factory P0–P11 a **zakazuje** auto-mint při overflow, běžném bootu s chybějícím NVS nebo `provisioned_once=1`. R37-O3 **neimplementuje** firmware, ESP-IDF konfiguraci ani SQL; **není** potvrzením produkční připravenosti ani náhradou fyzických brown-out testů na ESP32-S3 / T-ETH-Elite.

### 1. Boot epocha (varianta A)

1. `boot_phase` ∈ {`idle`, `prepared`, `committed`}; klíče `boot_counter`, `boot_next` (skaláry).
2. Pořadí advance: `boot_next = N+1` → commit/read-back → `prepared` → commit/read-back → `boot_counter = boot_next` → commit/read-back → `committed` → commit/read-back → `idle`.
3. Při `idle` je `boot_next` nepovinný a stale hodnota se ignoruje. Při `prepared` je `boot_next` povinný. Při `committed` se `boot_next` ignoruje; autorita je `boot_counter`.
4. Výpadek v `prepared` s `counter=N`, `next=N+1` se dokončí bez nové rezervace. Stav `prepared` + `counter=next` se dokončí přes `committed` → `idle`.
5. Přetečení `boot_counter` (`UINT32_MAX`, nelze `next=N+1`) ⇒ **IDENTITY_UNSAFE** (stop nových položek). **MUST NOT** automaticky mintovat nové `instance_id` (R37-O4 zakazuje auto-rotaci `esp_instance`).
6. Nové položky / `seq` / append jen při `boot_phase=idle` a ¬UNSAFE (viz O2 mutex).

### 2. Provisioning a eFuse

1. Běžný boot **MUST NOT** vytvořit nové `instance_id` při chybějících NVS klíčích.
2. Rozlišení: **UNPROVISIONED** (HW kotva `provisioned_once` unset/0 + factory authorize) vs **IDENTITY_LOST** (`provisioned_once=1` + chybějící/rozbité NVS) vs **NORMAL**.
3. Pořadí P0–P11 (zkráceně): factory authorize → RNG `instance_id` → NVS identita + `provision_phase` → commit/read-back → `register_pending` → server `sjv_esp_instance_register_free` / first-reg → ověřené potvrzení → teprve **eFuse/OTP `provisioned_once=1`** → ověření markeru → `operational` → radio RX.
4. eFuse **MUST NOT** před úspěšným uložením lokální identity a **MUST NOT** před ověřeným serverovým potvrzením registrace.
5. Marker `0`/unset: smí factory path. Marker `1`: mint zakázán; chybějící NVS ⇒ LOST/UNSAFE. Marker nečitelný/chyba: **MUST NOT** `operational`.
6. Přerušený provisioning opakuje **stejné** `instance_id`; radio až po `operational`.

### 3. Rotace A→B na zařízení (varianta C)

1. Aktivace B až po **drain complete**: žádné unacked A, žádný in-flight/retry A, žádný dovolený replay A; stop nový RX během drainu. Fyzické smazání A **není nutné**, pokud platí sealed/never-TX + TX filtr (LittleFS S1–S5 dle O2/O3 auditu: segment mazat jen all-settled; mixed bez dropu unacked).
2. Dvoufázově: lokální drain → trvalý `rotation_pending` → **síť mimo mutexy** → po explicitní odpovědi VPS → lokální apply. Zařízení **MUST NOT** hádat, že server rotoval.
3. Záznamy NVS: **committed rotation record** (poslední dokončená rotace; dual-slot blob + generation + CRC) a **working rotation record** (`rotation_phase`, from/to/`rotation_id`, working ACK). Committed se **nemění** během M1–M5 ani L1–L4.
4. Založení rotace: M1 `rotation_prepare` → M2 working from/to/**nové** `rotation_id`, working `acked=0`, clear working `acked_rotation_id` → M3 read-back → M4 `rotation_pending` → M5 VPS. Working ACK **nenahrazuje** committed.
5. Neúplné M2: zneplatnit jen working; provoz z **committed** + `active_instance`; **ne** odhadovat ACK.
6. `rotation_id` jednou na rotaci; B→C vždy nové id. `server_rotation_acked=1` platí jen když working `acked_rotation_id == rotation_id`.
7. L1a: zapsat `acked_rotation_id := rotation_id` + commit/read-back; L1b: `server_rotation_acked := 1` + commit/read-back; pak `rotation_apply` → `active_instance := to` → L5.
8. **`A_still_active`:** dočasné neprovedeno; opakovat **stejné** `rotation_id`. Opakovaný drain: `pending` → `drain_X` → `pending` **bez** nového id; v `pending` TX OFF.
9. Požadavek zařízení na VPS **není** schválení. Lokální apply a změna aktivní identity na serveru smí pokračovat jen po **explicitní administrátorské autorizaci** dle §3a níže. Drain a stavy `rotation_prepare` / `rotation_pending` / `rotation_apply` / L1–L5 se tím nemění a **MUST NOT** být obejity.

### 3a. Explicitní administrátorská autorizace rotace A→B

**Každá** rotace identity ESP32 z A na B vyžaduje **výslovné schválení administrátorem**.

1. ESP32 **MUST NOT** samo autorizovat rotaci.
2. VPS **MUST NOT** automaticky autorizovat rotaci na základě samotného požadavku zařízení (MQTT uplink, drain complete ani `rotation_id` samy o sobě nestačí).
3. Schválení se vztahuje na konkrétní autentizované zařízení `D`, původní identitu `A` a cílovou identitu `B`.
4. Schválení **MUST** být jednoznačně svázáno s konkrétním `rotation_id`.
5. Opakování stejného schváleného požadavku (stejné `D`/`A`/`B`/`rotation_id`) **MUST** být idempotentní.
6. Bez platného administrátorského schválení server **MUST NOT** změnit aktivní `esp_instance` z A na B.
7. Odmítnutá nebo neschválená rotace **MUST NOT** se později samovolně aktivovat.
8. Administrátorské schválení **nenahrazuje** zařízeníový drain ani stavy `rotation_prepare`, `rotation_pending`, `rotation_apply` a L1–L5; obě strany zůstávají povinné.
9. Konkrétní API endpointy, tabulky, názvy stavů schválení a wire literály odpovědí (`A_still_active`, `rotated`, `already_same_rotation`, definitivní odmítnutí) se tímto **nezavádějí**; jejich provedení zůstává otevřené pod **R37-O4** (viz otevřené body O4). Model „jen admin“ je tímto uzavřený.

### 4. L5 – committed record (dual-slot) a mikro-upřesnění L5-A/B/C

Pořadí C1–C5: sestavit blob do neaktivního slotu (id, from, to, gen+1, CRC) → NVS set/commit/read-back + CRC → kontrola `committed_to == active_instance` → teprve `rotation_phase := idle` + commit/read-back → teprve clear/ignore working.

**L5-A:** Po C2+C3 MAY být nový committed prokazatelný; **RX, TX a běžné zpracování fronty zůstávají vypnuté**, dokud C4 nepotvrdí `idle` (commit + read-back).

**L5-B:** Po L3 před C2: `active_instance = rotation_to` a starý committed ještě potvrzuje předchozí rotaci je přípustné **jen** v `rotation_apply`. Po restartu: **ne** normální provoz; dokončit C1–C5; nelze-li prokázat platný committed pro aktuální `active_instance` → **UNSAFE**; **MUST NOT** odhadovat committed ani auto povolit RX/TX.

**L5-C:** Working `acked_rotation_id` je prázdné **pouze** při `ESP_ERR_NVS_NOT_FOUND`. Úspěch s len 0, jiný error nebo poškození **není** prázdná hodnota → fail-safe / neplatný stav.

### 5. Zámky a fail-safe

1. Pořadí: `identity_mu` → `queue_mu`. Síť (registrace, rotace VPS) **mimo** dlouhodobé držení mutexů.
2. TX/RX nové identity jen při jednoznačném `idle` + platném committed pro `active_instance` + ¬UNSAFE.
3. Nekonzistentní NVS / nečitelný eFuse / cizí working ACK → UNSAFE nebo stop TX A i B dle matice O3 auditu; **MUST NOT** auto `instance_id`.

### Otevřené pod O3 (implementace / HW)

- Fyzické brown-out / power-cut testy boot epochy, M1–M5, L1a/b, C1–C5 na ESP32-S3 (T-ETH-Elite).
- eFuse/OTP dostupnost a politika zápisu `provisioned_once` na cílové desce.
- Layout dual-slot committed blobu a wrap `generation`.
- O3 **není** implementované, otestované na HW ani „uzavřené“ ve smyslu produkční důvěry bez těchto bodů. Serverová persistence/API/literály administrátorského schválení rotace jsou pod **O4**, ne pod tímto seznamem.

## Doplnění 15. 12. 2026: MQTT TLS v Traefiku

**R40 – Veřejné MQTT TLS ukončuje Traefik; Mosquitto jen interní plain 1883**

Původní rozhodnutí 5 (TLS přímo v Mosquittu, export PEM z Traefik ACME, návrh `cert-sync.sh`) je **nahrazeno**, ne vymazáno z historie.

Schválený tok:

1. Klient → `MQTT_HOSTNAME:8883` (TLS).
2. Traefik entrypoint `mqtt`, TCP router `HostSNI(<MQTT_HOSTNAME>)`, TLS terminace (Let's Encrypt v `acme.json`).
3. Traefik předá plain MQTT na `sjv-mosquitto:1883` přes `sjv-internal`.
4. Mosquitto: `allow_anonymous false`, dynsec, ACL beze změny; žádný veřejný TLS listener, žádný veřejný host publish `1883`/`8883`, žádný mount `mosquitto/certs`. Diagnostický plain `1883` smí být publikovaný jen na `10.10.10.20` a dostupný přes WireGuard; to nemění veřejnou cestu ESP přes Traefik `:8883`.

Dopady: odpadá `cert-sync.sh`, PEM preflight Mosquitta a HTTP router `mqtt-cert.yml` / `noop@internal`. Wire contract, topic namespace a oddělení MQTT identity od W-MBus se nemění. Síť `sjv-mqtt` po přesunu publikace `:8883` na Traefik zůstává neinterní a v checkoutu slouží jen k publikaci diagnostického `10.10.10.20:1883`. Mosquitto kvůli tomu není na `sjv-proxy`. Aktuální návrh R5 v checkoutu má pět sítí; `sjv-mqtt-admin` je interní síť pro správu ESP účtů a na VPS zatím není provozně ověřená.

Znění R1–R39 a rozhodnutí 1–4, 6+ se nemění; rozhodnutí 5 je historický záznam s odkazem na R40.

## Doplnění 2. 12. 2026: provozní dokumentace a plánovač záloh

**R38 – `docs/project-state.md` je výchozí bod pro aktuální stav projektu**

Každé pokračování práce (nový chat, nový vývojář) začíná v [project-state.md](project-state.md). Ten odděluje stavy HOTOVO / OTESTOVÁNO / NASAZENO / PROVOZOVÁNO a odkazuje na [implementation-status.md](implementation-status.md), [next-steps.md](next-steps.md) a [troubleshooting.md](troubleshooting.md). Znění R1–R37 se nemění.

**Upřesnění k rozhodnutí 11 (systemd timers):** V etapě B2 denní a WAL Restic řídí in-container `sjv-backup supervise` (`backup/sjv-backup.sh`, spouští `deploy.sh`). Host systemd timery a skripty `backup-remote.sh` / `backup-verify.sh` z původního návrhu **nejsou** v `scripts/`. Rozhodnutí 11 zůstává platné jako dlouhodobý směr pro hostitelské úlohy (maintenance, …), ale **nenahrazuje** současný kontejnerový plánovač Restic. MQTT `cert-sync` timer odpadá po R40 (TLS v Traefiku). Stav: platné s provozním upřesněním B2.

**Připomenutí R33 / rozhodnutí 1:** Cílová major verze databáze je PostgreSQL **19** (R33). Řádek rozhodnutí 1 (18.x) je historický záznam; data na 18 nevznikla.

## Doplnění 2. 12. 2026: dlouhodobá ochrana dat, denní historie, telegramy, dvě záložní umístění

**R39 – ochrana a dlouhodobá použitelnost dat; denní historie pro web; původní wM-Bus telegramy; dvě záložní umístění**

Znění R1–R38, rozhodnutí 1–32 a R37/O* se **nemění** jako text historie. R39 je závazné doplnění. Kde R39 koliduje s dříve zapsanou retencí `raw_telegrams` (historicky všechny telegramy / 24 měsíců) nebo se schématem `meter_daily_values` bez provenience převzaté hodnoty, platí R39 jako cíl (poslední za den / **36 měsíců**); existující návrh/SQL zůstává, dokud samostatný implementační úkol nesladí schema a procedury. Rozdíly jsou výslovně **nesoulad**, ne tiché přepsání kódu. Trvalá reference kontraktu: [data-contract.md](data-contract.md).

### 1. Ochrana a dlouhodobá použitelnost dat (nejvyšší priorita)

1. Data jsou nejcennějším aktivem systému SJV.
2. Architektura MUST umožnit dlouhodobé uchování a opětovné využití dat **nezávisle** na konkrétním zařízení, koncentrátoru, transportním protokolu, backendu, databázovém rozhraní nebo webovém rozhraní.
3. Změna způsobu příjmu, zpracování nebo zobrazování MUST NOT znemožnit využití již uložených dat ani vést ke ztrátě původních údajů.
4. PostgreSQL zůstává dlouhodobým zdrojem pravdy (rozhodnutí 15). Adaptéry, collector, API a UI jsou vyměnitelné; trvalý model je v DB.

### 2. Denní historie pro web (dešifrovaná historická data)

Závazná pravidla pro uživatelské zobrazení spotřeby / historie měřidel:

1. Pro každé měřidlo uchovávat **jednu denní hodnotu**: poslední **platnou** hodnotu za příslušný kalendářní den (`Europe/Prague`, stejně jako u členství). Přijde-li během dne více platných hodnot, denní záznam = **poslední** z nich.
2. Dešifrované a zpracované denní hodnoty uchovávat **bez časového omezení** (trvale; `meter_daily_values`).
3. **Neukládat** hodinové hodnoty ani hodinový průběh spotřeby pro uživatelské zobrazení.
4. **Přenos poslední známé hodnoty (závazné):** pokud v daném kalendářním dni nepřijde žádný nový platný telegram / odečet, denní historický záznam **převezme** poslední známou platnou hodnotu z předchozího dne (carry-forward). Příklad: den 1 → 125,40; den 2 → 125,65; dny 3–4 bez nového měření → 125,65 (převzaté); den 5 → 126,10 (nové).
5. Převzatá hodnota MUST být odlišitelná od nově naměřené (`value_origin` / provenience). MUST zachovat **datum denního záznamu** i **datum posledního skutečného měření**. Převzatá hodnota MUST NOT být prezentována jako nové měření.
6. **Nikdy** nevkládat nulu ani „neznámou“ jako náhradu, pokud už existuje předchozí platná hodnota. Pokud měřidlo ještě **nikdy** neposkytlo platnou hodnotu, hodnota zůstává neznámá (řádek denní historie nevzniká falešně).
7. Neplatný telegram / neplatný odečet / vadný CRC MUST NOT přepsat poslední platnou hodnotu.
8. **Spotřeba za období** se počítá z **rozdílu stavů** měřidla (začátek/konec intervalu), **nikoli** součtem denních stavů. Statistiky MUST vycházet ze **souvislé** denní historické řady (včetně převzatých dnů).
9. Web MUST zobrazit poslední známou hodnotu i když měřidlo v daný den nekomunikuje; MUST umět rozlišit skutečně naměřenou hodnotu, převzatou hodnotu a datum posledního skutečného měření.
10. Denní historická data MUST být pravidelně zálohována (součást DB zálohy — [backup-strategy.md](backup-strategy.md)).

Dokumentace a implementace MUST rozlišovat tři pojmy:

| Pojem | Význam |
| --- | --- |
| Poslední platná hodnota | Poslední kumulativní hodnota měřidla s kvalitou platnou pro spotřebu |
| Nově přijatý odečet | Odečet vzniklý z skutečně doručených a přijatých dat daného dne (`value_origin = observed`) |
| Hodnota převzatá z předchozího dne | Denní řádek bez nového platného odečtu; hodnota zopakovaná (`value_origin = carried_forward`), s datem posledního skutečného měření |

**Schema (2026-12):** `meter_daily_values` má `value_origin` (`observed` \| `carried_forward`), `carried_from_day`, `measured_at`, `source_reading_id` (migrace `0008`). Close/consumer `0011` (M3; izolované PG IT 19. 12. 2026 PASS). Writer reading→enqueue a provozní ověření stále otevřené — [project-state.md](project-state.md).

### R39 doplnění — schválené Q11 / Q12 / Q13 (runtime uzávěrky)

Znění R39 bodů 1–4 výše a společného datového kontraktu se **nemění**. Níže jsou závazná runtime rozhodnutí pro implementaci M1b/M3 (plán [data-model-r39-implementation-plan.md](data-model-r39-implementation-plan.md)).

**Q12 (strategie B) — schváleno:** invalidace denní projekce přes persistentní frontu `meter_daily_recompute_requests` + DEFINER enqueue se slučováním `from_day = LEAST(...)`; same-TX close při každém reading **není** povinný. Fronta zůstává pojistkou.

**Q13 — schváleno (filtr):** `time_basis = source_time` **není** způsobilý pro denní uzávěrku, dokud nebude výslovně namapován. Eligible: `meter_clock` / `capture_estimate` / `manual`. Bez změny datového kontraktu.

**Q11 — schváleno 2026-12-03, varianta A (COMMIT per meter):**

1. Jedno měřidlo = jedna samostatná transakce.
2. Uzavření denních hodnot, případné odstranění neplatné projekce, aktualizace `row_version` a označení příslušného požadavku ve frontě jako `completed` MUST být atomické v jedné transakci.
3. Při chybě se vrátí celá transakce daného měřidla.
4. Chyba jednoho měřidla MUST NOT vrátit již potvrzené transakce jiných měřidel.
5. Neúspěšné požadavky MUST být bezpečně opakovatelné.
6. Zachována strategie Q12 (fronta a dosavadní slučování).

### 3. Původní wM-Bus telegramy — historie a platné rozhodnutí

| Fáze | Pravidlo | Platnost |
| --- | --- | --- |
| Původní návrh | uchovávat **všechny** přijaté telegramy **24 měsíců** | **historické** (R27/R36 text, SQL) |
| Pozdější rozhodnutí | uchovávat jen **poslední** telegram měřidla za kalendářní den; retence prodloužena na **36 měsíců** | **aktuálně platné (R39)** |

Závazné (R39):

1. **Poslední přijatý platný** telegram evidovaného měřidla za kalendářní den (`Europe/Prague`).
2. Retence této denní sady: **36 měsíců** (pouze původní telegramy / denní keeper — ne dešifrovaná denní historie).
3. Uchovat **původní přijatý telegram včetně CRC**, **bez dešifrování**; obsah beze změny. Účel mimo jiné jako **důkazní podklad** (např. reklamace).
4. Telegram **bez platného CRC** MUST NOT být vydáván za platný záznam denní raw evidence ani za podklad odečtu.
5. Oddělit raw telegram od dešifrované hodnoty (`raw_telegram_daily` / raw cesta ≠ `meter_daily_values` / `meter_readings`).
6. Zachovat metadata a provenience (zdroj, čas příjmu / kotva). Opětovné dekódování známého měřidla z uchovaného raw je žádoucí; **reprocess neznámých** rádiových ID **není** cíl (R7).

**Nesoulad s SQL / migracemi / retenčními procedurami (beze změny kódu):**

| Tvrzení | Stav |
| --- | --- |
| SQL + `retention_tests.py`: unikátní telegramy v `raw_telegrams`, **24 měsíců** kotvy | stále v kódu |
| Keeper `raw_telegram_daily` (M2, `0010`): PK `(meter_id, day)`, kopie rámce | schema ano. TX2 zapisuje keeper. Provozní decode worker a close scheduler chybí |
| R39: poslední za den, **36 měsíců** | závazný cíl. Keeper má v SQL 36měsíční `sjv_retain_raw_telegram_daily`. Scheduler chybí. Unikátní `raw_telegrams` mají v SQL 24měsíční mazání — otevřený implementační nesoulad |
| Původní bajty **včetně CRC** v keepřu | `0020` přidalo `original_frame`. TX2 ho plní. Provozní ověření collectoru tím není |

Hlavní reference: [data-contract.md](data-contract.md), [database-design.md](database-design.md).

### 4. Dvě záložní umístění

Projekt rozlišuje dvě oddělená umístění. Samotná existence adresáře nebo Restic snapshotu **není** důkaz úspěšné zálohy ani ověřené obnovy.

#### A. Provozovaný VPS (lokální záložní strom)

- Cesta (framework): `BACKUP_LOCAL_DIR` = `/docker-zaloha/backups/infrastructure-sjv` (`scripts/config.sh`, `.env.example`, validace `check-env.sh`). `/docker-zaloha` je samostatný Incus storage volume. Aplikační data zůstávají pod `/docker-data`.
- Obsah dle layoutu: `pgbackrest/`, `preparations/`, `dumps/`, `files/` (příprava publikuje pod `preparations/<id>`; denní Restic čte `pgbackrest` + přípravu, ne kořenové `dumps`/`files` mounty kontejneru).
- Stav: adresářová struktura a skripty **implementovány**. Doložení 20. 12. 2026: lokální příprava a denní snapshot na testovacím VPS. Pozdější doložení téhož dne: N2, `restic check` a `pgbackrest verify`. Historický mezistav: N2 OPEN. Obnova celého Restic snapshotu zůstává otevřená (viz [project-state.md](project-state.md)).

#### B. Samostatný PC server (vzdálená Restic kopie)

- Účel: vzdálená šifrovaná kopie mimo disk VPS (rozhodnutí 3: push na append-only `rest-server` přes WireGuard).
- Doloženo v dokumentaci / návrhu: cíl `domaPcServer`, DNAT na MikroTiku (E5), služba `rest-server` s `--append-only` / `--private-repos` (E6), klient `sjv-backup` na VPS (`RESTIC_REPOSITORY`, `RESTIC_REST_PASSWORD`, `restic-rest-server.crt`, `restic-key-password`).
- **Doloženo 20. 12. 2026:** denní snapshot `6ed56e7ca14702e44cac0d1483ef29e4a27ef5c39e7d186824264882dc5ba951` z testovací přípravy. To není ověřená obnova ze vzdálené kopie.
- **Doloženo 20. 12. 2026:** novější snapshot `b482eacc955644452a2b35200bc22b5257eec36e0432ad6a687400d95c90f015` obsahuje kompletní složku backupu `20261220-120257F`. `restic check` PASS, 1116/1116, je **PROVOZNĚ OVĚŘENO**. Přítomnost souborů ve snapshotu není obnova celého Restic snapshotu.
- **K doplnění / NEOVĚŘENO:** konkrétní LAN IP `domaPcServer`, porty `<P>` / `<P2>`, ověřená obnova ze vzdálené kopie, obnova celého Restic snapshotu.
- Rozhodnutí 4 (další záložní kopie na domácím serveru **mimo** správu Infrastructure-sjv) se nemění: jde o případnou další kopii nad rámec rest-server cíle, ne o popření umístění B.

Rozlišovat vždy: připravená infrastruktura · nakonfigurovaná záloha · úspěšně provedená záloha · ověřená obnova.

## Doplnění 17. 12. 2026: monitoring, diagnostika a upozornění

**R41 – Monitoring přijímačů a měřidel; oddělení faktů, alertů a notifikací (M1–M18, N1–N5)**

Schválený architektonický balík. Znění **R7, R31, R36, R37-O2 a R39** se nemění. MQTT topics a envelope se **nemění**. R41 je dokumentační rozhodnutí; samo o sobě neznamená migrace, collector, worker, SMTP ani firmware. Implementace postupuje etapami E0–E9 v [implementation-plan.md](implementation-plan.md).

R41 **uzavírá** otevřený bod R36 o identitě v `device_telemetry`: řádek telemetrie MUST nést úplnou stabilní identitu ingest kontraktu `(ingest_source_id, msg_key_namespace, msg_key, item_index)` konzistentně s `ingest_message_keys`. Deduplikace MUST používat stávající mechanismus keys (R20/R36), ne nový. Nullable soft odkaz `(receipt_id, receipt_partition_month)` je povolen bez tvrdého retenčního řetězení.

### M1–M18

| ID | Rozhodnutí |
| --- | --- |
| **M1** | `device_events` = zaznamenané provozní **fakta** (pozorované změny/stavy). Nejsou lifecycle ticketem. |
| **M2** | `alert_instances` = vyhodnocené problémy + životní cyklus (`open` / `acked` / `resolved`); fingerprint deduplikace. |
| **M3** | `notifications` = doručení upozornění. Každý řádek MUST mít `alert_instance_id`. |
| **M4** | Telemetrie: úplná identita dle ingest kontraktu (viz výše) + nullable soft odkaz na receipt. |
| **M5** | Diagnostika měřidel jen pro evidovaná SJV `meters`. R7: žádné ukládání neznámých měřidel ani jejich telegramů; `unknown_meter_sightings` z radio ingressu se neplní. |
| **M6** | Monitoring nevyžaduje neomezené raw; dlouhodobé „poslední telegramy“ respektují R39. |
| **M7** | ESP telemetrie/eventy (`device_telemetry`, `device_events`) ≠ diagnostika měřidla z dekódu. |
| **M8** | Žádná pevná vazba meter→jeden receiver. Pokrytí přes `meter_coverage_expectations` (detail N1). Online přijímač sám o sobě nedokazuje rádiové pokrytí. |
| **M9** | Taxonomie alert `kind` (rozšiřitelná): `meter_silent`, `receiver_offline`, `uplink_degraded`, `decode_failed`, `meter_battery_low`, `meter_error_flags`, `receiver_battery_low`, `receiver_battery_critical`, … Jedna instance = jedna primární třída příčiny. |
| **M10** | Prahy baterie a hysteréze konfigurovatelné (`alert_rules.params` dle typu zařízení / výrobce). Konkrétní hodnoty se v R41 nevydávají. |
| **M11** | Automatické alerty na růst ESP fronty se **nezavádějí**. R37-O2 beze změny. Heartbeat smí frontu reportovat. |
| **M12** | Role `technician` se nezavádí / nezpřístupňuje. Technická diagnostika a alerty jen **admin**; `member` bez přístupu. Decision 8 (`technician` nepřiřaditelná) zůstává. |
| **M13** | Recovery notifikace = konfigurovatelný flag na `alert_rules` (`notify_on_resolve`). |
| **M14** | Retence: `device_telemetry` 36 m (R36); `device_events` 12 m; `notifications` 90 d; detail alertů a diagnostiky dle N2/N3. Open/acked se automaticky nemažou kvůli stáří. |
| **M15** | Metrologické události (R31) oddělené od technických `alert_*` / technických notifikací. |
| **M16** | Vyhodnocení alertů ve workeru **po COMMIT** příslušných faktů (telemetrie / dekód / heartbeat), ne na ESP. |
| **M17** | Oddělené kotvy u měřidla: (1) poslední **přijatý** telegram, (2) poslední **validní s CRC**, (3) poslední **úspěšně dešifrovaný**. Neslučovat do jedné „last_seen“. |
| **M18** | Stav rozpoznání diagnostické položky: `decoded` \| `raw_uninterpreted` \| `unsupported` \| `invalid`. Neinterpretovaná data nejsou ověřený provozní stav. |

### N1–N5

| ID | Rozhodnutí |
| --- | --- |
| **N1** | Pokrytí: skupinové (budova/zóna) i individuální (`meter_id` + `device_id`). Individuální má přednost. Historie `valid_from` / `valid_to`. Vrstvy: očekávané pokrytí / historicky ověřené zachycení / aktuálně dostupný přijímač. Online ≠ rádiové pokrytí. |
| **N2** | Resolved `alert_instances`: výchozí retence **12 měsíců** od `resolved_at` (konfigurovatelné bez změny modelu). Open a acked bez resolve se automaticky nemažou. Administrátorské uzavření MUST být auditovatelné. |
| **N3** | `meter_diagnostic_history`: výchozí **36 měsíců**, nezávisle na retenci raw. Aktuální stav aktivního měřidla se nemaže. Uchovat provenienci a čas původního měření. |
| **N4** | `device_events.kind`: dokumentovaný katalog povolených hodnot; rozšíření bez zásadní změny schématu. Neznámé `kind` MUST NOT být tiše mapovány na platné alerty. `payload jsonb` pro vendor/HW specifické údaje. |
| **N5** | Etapy E1–E3 (přijímače) mohou pokračovat nezávisle na R39 M4. E4 diagnostika měřidel dodržuje R7/R39. Dlouhodobý přehled posledních telegramů respektuje R39 M4. MUST NOT vzniknout dočasná cesta vyžadující neomezené raw ukládání. |

Podrobnosti tabulek: [database-design.md](database-design.md). Tok ingestu a monitoring: [data-ingestion.md](data-ingestion.md). Admin API a worker: [architecture.md](architecture.md). Oprávnění: [security.md](security.md). Etapy: [implementation-plan.md](implementation-plan.md).

## Doplnění 19. 12. 2026: testovací VPS a řízený přenos sběru do produkce

**R42 – Testovací VPS `sjv-monitoring` a řízený přenos sběrné části do produkce**

Historické znění 19. 12. 2026. Tehdy platilo: VPS `sjv-monitoring` na hostiteli `netcupVPSServer` je **vývojové a testovací prostředí**. Není cílovým produkčním serverem. Aktuální práce k 31. 12. 2026 probíhá na produkčním VPS. Hostname `sjv-monitoring` sám o sobě prostředí neurčuje.

Sběrná část SJV se nejprve kompletně implementuje, otestuje a ověří na tomto testovacím VPS. Do produkčního VPS se přenese až po prokázání správné funkčnosti celého sběrného řetězce.

**Nahrazení 20. 12. 2026:** věta výše zůstává historickým zněním z 19. 12. 2026. Požadavek přenést testovací databázovou historii do produkce je **nahrazený** rozhodnutím [Testovací data se do produkce nepřenášejí](#doplnění-20-12-2026-testovací-data-se-do-produkce-nepřenášejí). Ověřená verze projektu a definovaná konfigurace se do produkce nasadí novou instalací. Testovací data zůstávají na testovacím prostředí.

Po přechodu do produkce bude testovací VPS sloužit především k dalšímu vývoji a testování webové nadstavby a dalších funkcí. Nesmí neřízeně pokračovat v souběžném produkčním sběru dat.

Znění **R7, R31, R39, R41**, stávajícího MQTT envelope, topic names a ACK kontraktu a rozhodnutí 15 / R39 (PostgreSQL jako dlouhodobý zdroj pravdy) se **nemění**. R42 je architektonické a provozní rozhodnutí o oddělení prostředí. Samo o sobě **neznamená** implementaci collectoru, ověřený sběrný řetězec, existenci produkčního VPS, dokončený přenos dat ani produkční připravenost.

### 1. Testovací prostředí — schválený princip a budoucí požadovaný stav

- Slouží k implementaci a ověřování celé sběrné infrastruktury.
- Zahrnuje MQTT příjem, autentizaci přijímačů, filtry výrobce a výrobního čísla, CRC validaci, deduplikaci, dekódování a ukládání odečtů.
- Musí být ověřeno ukládání původních telegramů, denní historie, retence a obnova po výpadcích.
- Musí být ověřena zálohovací a obnovovací procedura.
- Testovací data a konfigurace musí být jednoznačně oddělené od produkčních.

**Stav 22. 12. 2026:** rozhodnutí R42 se nemění. Aktuální head kódu je `0032_building_entrances` · IZOLOVANĚ OVĚŘENO. Historický stav 20. 12. 2026: K1 migrace testovací PostgreSQL na `0031_ingest_rejections_mqtt_delivery`, 91 uživatelských tabulek, PostgreSQL running a healthy. Živá migrace na `0032` je NEOVĚŘENO. Pozdější doložení 20. 12. 2026: N2, `restic check` a `pgbackrest verify`. Obnova celého Restic snapshotu zůstává otevřená. Sběrná část jako celek **není** dokončená. MQTT collector je ve zdrojovém kódu, v Compose includovaný a v provozu nenasazený. Decode worker, zápis odečtů, provozní E2E a registrace měřidel zůstávají otevřené podle [project-state.md](project-state.md). Izolovaný test se nezaměňuje za provozní ověření celého sběrového řetězce.

**Stav 20. 12. 2026 (historický):** izolované schema a MQTT collector testy na testovacím VPS prošly. E3 Application ACK publish je IZOLOVANĚ OTESTOVÁNO, nenasazené a provozně neověřené. K1 migrace testovací PostgreSQL na Alembic `0031_ingest_rejections_mqtt_delivery` je doložená jako dokončená. Databáze `sjv` má 91 uživatelských tabulek. PostgreSQL je running a healthy. Stanza `sjv` je vytvořená a kontrola prošla. Archivace WAL je úspěšná. Lokální příprava, full backup a denní snapshot jsou doložené. V okamžiku toho zápisu kontrola integrity a ověřená obnova doložené nebyly a N2 zůstával OPEN. Pozdější výsledky N2 a kontrol repository jsou v [project-state.md](project-state.md).

### 2. Produkční prostředí — budoucí požadovaný stav

- Bude aktivováno až po úspěšném ověření sběrné části na testovacím VPS.
- Převezme ověřenou aplikaci, databázovou historii a potřebnou provozní konfiguraci.
- Po přechodu bude jediným aktivním produkčním sběrným prostředím.
- Bude mít vlastní produkční secrets, přístupové účty, zálohování a monitoring.
- Produkční databáze nesmí být závislá na testovacím VPS.

**Nahrazení 20. 12. 2026:** znění oddílu 2 zůstává dohledatelným záznamem z 19. 12. 2026. Bod „Převezme ověřenou aplikaci, databázovou historii a potřebnou provozní konfiguraci“ je v části **převzetí testovací databázové historie** **nahrazený** rozhodnutím [Testovací data se do produkce nepřenášejí](#doplnění-20-12-2026-testovací-data-se-do-produkce-nepřenášejí). Produkční VPS převezme ověřenou aplikaci a odpovídající konfiguraci. Testovací databázovou historii nepřevezme. Ochrana historie platí pro data vzniklá v příslušném prostředí.

**Stav 19. 12. 2026:** produkční VPS v tomto rozhodnutí **není identifikované**. Produkční stack, secrets, zálohy ani monitoring produkce **nejsou** založené tímto zápisem.

### 3. Přenos do produkce — historické znění 19. 12. 2026, zatím neprovedené

**Historické znění.** Níže uvedený požadavek přenosu testovacích dat a obnovení testovací databáze na produkci je **nahrazený** rozhodnutím z 20. 12. 2026. Platný postup je v oddílu 3a.

Přenos bude proveden řízeným postupem. Před přenosem platí:

1. Sběr na testovacím prostředí se řízeně zastaví.
2. Vytvoří se konzistentní a ověřitelná záloha databáze.
3. Přenesou se data, schéma, potřebné provozní konfigurace a ověřená verze aplikace.
4. Produkční secrets a přístupové účty se vytvoří samostatně. Testovací hesla se nepřenášejí.
5. Po obnovení databáze se ověří integrita, počty záznamů, migrační verze, role, partition a návaznosti.
6. Produkční sběr se spustí až po ověření přenosu.
7. Musí být zajištěna návaznost sběru bez duplicitního provozu dvou nezávislých collectorů.
8. Je nutné ošetřit případné zprávy čekající v MQTT frontě a nedokončené TX1/TX2 operace.

Přenos databáze musí zachovat původní historii, provenance, identitu zařízení, vazby a migrační stav. R42 tento postup **schvaluje jako budoucí povinnost**. Runbook, skripty ani provedený přenos **nejsou** součástí tohoto zápisu a **nejsou** označené jako hotové.

**Nahrazení 20. 12. 2026:** znění oddílu 3 zůstává dohledatelným záznamem z 19. 12. 2026. Požadavek přenést testovací data, obnovit testovací databázi na produkci a zachovat testovací historii jako produkční je **nahrazený** rozhodnutím [Testovací data se do produkce nepřenášejí](#doplnění-20-12-2026-testovací-data-se-do-produkce-nepřenášejí). Zachování historie, provenance, identity zařízení, vazeb a migračního stavu platí pro data vzniklá v příslušném prostředí. Neznamená povinnost přenášet vývojová a testovací data do produkce.

### 3a. Platný postup produkčního přechodu — 20. 12. 2026, zatím neprovedený

Po dokončení etap A a B platí:

1. Testovací sběr se dokončí a zastaví.
2. Testovací data zůstávají na testovacím prostředí.
3. Provede se čistá produkční instalace.
4. Produkční databáze vznikne z projektových migrací, bez obnovy testovací databáze.
5. Vytvoří se samostatné produkční secrets a účty. Testovací hesla se nepřenášejí.
6. Ověří se produkční databáze, zálohování a služby.
7. Sběr se spustí až po samostatném schválení etapy C.
8. Musí být zajištěno, že neběží dva nezávislé produkční collectory.
9. Případné zprávy čekající v testovací MQTT frontě a nedokončené testovací TX1/TX2 se ošetří v testovacím prostředí. Nestávají se produkční historií.

Tento postup **není** tímto zápisem provedený.

### 4. Co R42 nemění

- R7 — filtr známých měřidel.
- R39 — raw telegramy, denní historii a ochranu dat.
- R31 — metrologii.
- R41 — monitoring.
- Stávající MQTT envelope, topic names a ACK kontrakt.
- PostgreSQL jako dlouhodobý zdroj pravdy.

## Doplnění 20. 12. 2026: dlouhodobé etapy A–D

Tento oddíl zapisuje potvrzený dlouhodobý provozní postup. Architektura R42, R7, R31, R39, R41, MQTT kontrakt ani PostgreSQL jako zdroj pravdy se nemění. Oddělení testovacího a produkčního prostředí zůstává. Zápis neoznačuje žádnou etapu za dokončenou.

Historické interní etapy z 15. 12. 2026 (audit, zálohy, PG IT, import, Mosquitto, collector, E2E) mají jiný význam a **nejsou** těmito etapami A–D.

### Etapa A — dokončení datové části na testovacím VPS

Na testovacím VPS se dokončí a ověří:

- PostgreSQL a databázové schéma.
- Datový kontrakt a příjem dat.
- MQTT komunikace a MQTT collector.
- Zpracování a ukládání původních telegramů.
- Deduplikace, integrita a evidence chyb.
- Sběr dat z měřidel prostřednictvím ESP32.
- Registrace měřidel, decode worker, odečty a denní historie.
- Důvěryhodný čas a zápis `device_boots`.
- Údržba a retence.
- Provozní E2E a provozní stabilita sběru dat.
- Zálohování databáze včetně ověření obnovitelnosti.
- Potřebná dokumentace provozu, instalace a obnovy.

Izolované testy se nezaměňují za provozní ověření celého sběrového řetězce.

Data vzniklá v etapě A na testovacím VPS jsou výhradně testovací data. Do produkce se nepřenášejí.

Zálohování je součást etapy A a musí být dokončené před produkčním přechodem. Samostatně se eviduje:

- lokální příprava zálohy,
- Restic záloha a její skutečný obsah,
- pgBackRest full backup a archivace WAL,
- retenční politika,
- kontrola integrity záloh,
- ověřená obnova databáze,
- postup obnovy po výpadku.

Úspěšné vytvoření stanza a archivace WAL **neznamená**, že existuje plná záloha nebo že je ověřená obnova.

### Etapa B — čistá instalace a závěrečné ověření

Po dokončení datové části a sběru dat:

1. Připravit přesný postup čisté instalace.
2. Odstranit testovací instalaci na testovacím VPS podle schváleného a zdokumentovaného postupu.
3. Provést novou instalaci pouze z projektových zdrojů a definované konfigurace.
4. Ověřit migrace, služby, příjem telegramů, ukládání dat, zálohování a obnovu.
5. Ověřit, že instalace nevyžaduje ruční zásahy mimo projektové postupy.
6. Zaznamenat výsledky a splnění podmínek pro produkční přechod.

Mazání testovací instalace se provede až po dokončení a schválení všech předchozích kroků. Potřebné důkazy a dokumentace testů zůstanou zachované.

### Etapa C — produkční nasazení

Po úspěšném závěrečném ověření:

- Připravit produkční VPS.
- Nasadit ověřenou verzi projektu a odpovídající konfiguraci novou instalací.
- Inicializovat prázdnou produkční databázi projektovými migracemi, bez obnovy testovací databáze.
- Provést produkční kontrolu služeb, databáze, zabezpečení a zálohování.
- Teprve po potvrzení připravenosti a samostatném schválení zahájit skutečný sběr a ukládání dat z měřidel.
- Jasně zdokumentovat rozdíly mezi testovací a produkční konfigurací.

Produkční nasazení má samostatný schvalovací krok. Úspěšný test na VPS **není** automatickým povolením produkčního spuštění. Testovací data se do produkce nepřenášejí.

### Etapa D — pokračování vývoje na testovacím VPS

Po úspěšném přechodu datové části na produkční VPS:

- Testovací VPS znovu slouží pro vývoj.
- Pokračuje se především webovou nadstavbou.
- Produkční sběr dat a databáze zůstanou oddělené od testovacího prostředí.
- Vývoj webové nadstavby nesmí ohrozit produkční sběr dat.

**Stav 22. 12. 2026:** etapy A–D zůstávají potvrzený postup. Etapa A probíhá a není dokončená. Schéma 0032 je IZOLOVANĚ OVĚŘENO. Registrace měřidel, decode worker, odečty, denní historie, důvěryhodný čas, údržba, provozní E2E a obnova celého Restic snapshotu zůstávají otevřené. Etapy B, C a D nezačaly. Web se v etapě A neimplementuje. Produkční VPS není identifikované. Úspěšný test na testovacím VPS produkční spuštění nepovoluje.

**Stav 20. 12. 2026 (historický):** etapy A–D jsou potvrzený postup. Etapa A probíhala a nebyla dokončená. Etapy B, C a D nezačaly.

## Doplnění 20. 12. 2026: testovací data se do produkce nepřenášejí

**Rozhodnutí 20. 12. 2026 — Testovací data se do produkce nepřenášejí**

Uživatel výslovně rozhodl: „Testovací data nebudeme přenášet, nejprve vše odladíme, potvrdíme správnost dat a její zálohy a pak provedeme nové instalace.“

Toto rozhodnutí upřesňuje a mění R42 z 19. 12. 2026 ve vztahu k potvrzeným etapám A–D z 20. 12. 2026. Uzavírá vztah R42 §2 a §3 k etapám A–D.

Data vzniklá v etapě A na testovacím VPS jsou výhradně testovací data.

- Testovací databáze a její obsah se nepřenášejí do produkce.
- Testovací telegramy, odečty, historie, testovací identifikátory a testovací záznamy se nestávají produkční historií.
- Nejprve se na testovacím VPS dokončí odladění sběru a zpracování.
- Ověří se správnost přijímaných telegramů, jejich zpracování a ukládání.
- Ověří se zálohování databáze, integrita záloh a skutečná obnovitelnost.
- Následně se provede čistá instalace a závěrečné ověření podle etapy B.
- Produkční VPS dostane vlastní novou instalaci a prázdnou produkční databázi, inicializovanou projektovými migracemi.
- Produkční sběr začne až po samostatném schválení etapy C.

Toto rozhodnutí neruší:

- PostgreSQL jako jediný dlouhodobý zdroj pravdy.
- R39 a pravidla zachování skutečné produkční historie.
- Integritu původních telegramů, provenance, identitu zařízení a vazby.
- Migrační pravidla a správu databázového schématu.
- Zálohování a obnovu produkční databáze.
- Samostatné produkční secrets, účty, monitoring a záložní cíle.
- Zákaz souběžného nekontrolovaného produkčního sběru.

Ochrana historie platí pro data vzniklá v příslušném prostředí. Neznamená povinnost přenášet vývojová a testovací data do produkce.

Historické znění R42 z 19. 12. 2026 zůstává dohledatelné. Požadavek přenosu testovací databázové historie do produkce je tímto rozhodnutím **nahrazený**.

Platný budoucí postup produkčního přechodu:

1. Testovací sběr se dokončí a zastaví.
2. Testovací data zůstávají na testovacím prostředí.
3. Provede se čistá produkční instalace.
4. Produkční databáze vznikne z projektových migrací, bez obnovy testovací databáze.
5. Vytvoří se samostatné produkční secrets a účty.
6. Ověří se produkční databáze, zálohování a služby.
7. Sběr se spustí až po schválení.

Toto rozhodnutí samo o sobě nemění R33 ani termín 1. 1. 2027. Neznamená posun termínu ani jeho splnění. Vztah termínu R33 k dokončení etap A a B zůstává samostatným otevřeným bodem.

**Stav 20. 12. 2026:** rozhodnutí je zapsané. Přenos testovacích dat se neprovádí a nebude se provádět. Etapy A–D tím nejsou dokončené. Čistá produkční instalace nezačala.

## Doplnění 27. 12. 2026: správa a registrace přijímačů

**R43 – Správa a registrace přijímačů**

Schválené 27. 12. 2026. Přijímače jsou samostatná aplikační zařízení v tabulce `devices`. Každý fyzický přijímač má odpovídající `ingest_sources` typu `device`. MQTT přijímače používají společný endpoint `esp-mqtt` v `ingest_endpoints`. Endpoint je společný a nezakládá se samostatně pro každý přijímač. MQTT identita a aplikační identita zařízení musí být vzájemně konzistentní: MQTT username, Client ID a `devices.code` označují totéž zařízení. Collector pouze ověřuje identitu a přijímá data. Není oprávněn vytvářet zařízení ani endpointy. `sjv_registry` zůstává registrem měřidel, nikoliv přijímačů.

Webové rozhraní zatím neexistuje. Do jeho vytvoření se databázový registr přijímačů naplňuje ručně, ve dvou samostatných operacích:

1. MQTT účet přes existující `scripts/mqtt-users.sh`. Skript spravuje Mosquitto Dynamic Security, vytvoří účet a oprávnění a do PostgreSQL nezapisuje. Samotný MQTT účet přijímač neregistruje.
2. PostgreSQL registrace: odpovídající `devices`, odpovídající `ingest_sources` typu `device` a existující aktivní společný endpoint `esp-mqtt` s `transport = mqtt`. Záznamy musí splnit současné constrainty, vazby a pravidla `sjv_ingest.auth_resolve`. Provisioning provádí oprávněná administrativní role, nikoliv `sjv_collector`.

`resolve_trusted_auth` čte právě jedno aktivní `devices`, právě jeden `ingest_sources` s `kind = device` a právě jeden aktivní MQTT endpoint `code = esp-mqtt`. Tabulku `device_credentials` resolver nepoužívá. Její naplnění proto není současnou podmínkou registrace přijímače. Heslo MQTT účtu drží Mosquitto Dynamic Security.

Budoucí webová administrace správce SJV má přijímače zakládat, aktivovat, deaktivovat a spravovat. Požadovaná funkčnost: seznam a detail přijímačů, založení přijímače, vytvoření MQTT identity, vytvoření všech potřebných databázových vazeb, zobrazení přihlašovacích údajů jen při vytvoření nebo rotaci, deaktivace a opětovná aktivace, rotace MQTT hesla, přehled poslední komunikace a audit administrativních operací. Databáze a Mosquitto nejsou jedna transakce. Provisioning musí řešit částečné selhání a bezpečné opakování a nesmí nechat nejednoznačně registrované zařízení. Hesla se nesmějí ukládat v plaintextu do databáze ani do logů. Webový backend musí používat samostatná oprávnění a nesmí rozšiřovat oprávnění collectoru. Tato funkce není implementovaná a patří do etapy D, až po etapě C. Nesmí se zaměnit za registraci měřidel.

R43 nemění R7, MQTT datový kontrakt ani identitu přijímače. Filtr výrobců na ESP zůstává lokální a samostatný.

**Stav 28. 12. 2026:** rozhodnutí zůstává zapsané beze změny významu. Webová administrace **NEIMPLEMENTOVÁNO**. Checkout obsahuje roli `sjv_provision` a migraci `0034_provision_role` pro zápis `devices` a `ingest_sources` a čtení `ingest_endpoints`. Migrace `0034_provision_role` je na testovací DB `sjv` aplikovaná. Výsledná revize byla ověřena dotazem na `alembic_version`. Role `sjv_provision` byla na testovacím VPS provozně ověřena. Ověřené atributy: `rolsuper=false`, `rolcreatedb=false`, `rolcreaterole=false`, `rolinherit=false`, `rolcanlogin=true`, `rolbypassrls=false`. Role nemá žádné členství v jiných rolích. Přímá oprávnění: `devices` INSERT a SELECT; `ingest_sources` INSERT a SELECT; `ingest_endpoints` SELECT. Heslo je nastaveno a přihlášení bylo samostatně úspěšně ověřeno. Heslo ani hash se nezapisují. Role nemá MQTT Dynamic Security, nezakládá `esp-mqtt` a není collector, API ani Alembic.

Implementace a provozní ověření se od rozhodnutí oddělují. Společný endpoint `esp-mqtt` byl na živé testovací DB založen. Jeho vytvoření zůstává samostatná administrativní operace. Migrace 0034 endpoint nezakládá a `sjv_provision` endpoint nezakládá. MQTT účet `esp32-test` je podle `mqtt-users.sh list` `enabled`. `esp32-test` byl zaregistrován v `devices` a `ingest_sources`. Ověřené identifikátory: `device_id = 1`, `ingest_source_id = 1`, `endpoint_id = 1`. Resolver a topic guard byly přímo ověřeny v kontejneru `sjv-collector`. Později téhož dne collector v logu zpracoval izolované zprávy z `esp32-test`. Tyto testovací zprávy nejsou produkční evidence. Dne 31. 12. 2026 collector na produkčním VPS zpracoval zprávy z `esp32-test`, dokončil TX1 a TX2 a publikoval Application ACK · **PROVOZNĚ OVĚŘENO**. SQL kontrola doložila 2 699 uložených telegramů z 90 různých měřidel. MQTT účet spravuje `scripts/mqtt-users.sh`. Zařízení a jeho `ingest_sources` registruje `sjv_provision`. Collector zařízení ani endpoint nevytváří.

Dřívější read-only kontrola téhož dne ještě našla chybějící endpoint a chybějící registraci. Pozdější založení a registrace tento mezistav nahradily. Přesný SQL příkaz založení endpointu a přesné SQL příkazy registrace `esp32-test` nejsou v tomto zápisu doložené. [operations.md](operations.md#ruční-registrace-přijímače) proto uvádí požadované podmínky endpointu, chybějící schválený runbook vytvoření endpointu a referenční transakční postup registrace zařízení. Referenční SQL se nevydává za doslovný záznam provedených příkazů. Migrace nedávají `sjv_api` `INSERT` na `devices`, `ingest_sources` ani `ingest_endpoints`. `sjv_collector` má `SELECT` na `devices` a `ingest_endpoints` a `SELECT`/`INSERT` na `ingest_sources`, ale tento grant není schválený postup registrace. `sjv_owner` je v dokumentaci vázaný na Alembic. `sjv_bootstrap` je superuser a není provozní identita provisioningu. Heslo `sjv_provision` se do SQL, Gitu ani dokumentace neukládá. Historicky 27. 12. 2026 živá DB roli v tehdejším zápisu ještě neměla. Ověření se týká testovacího VPS `sjv-monitoring`. Přijímač tím není kompletně provozně ověřen.

### Upřesnění požadavků etapy D

Tento oddíl R43 nemění a není nové architektonické rozhodnutí. Zapisuje bezpečnostní a architektonická omezení budoucí webové administrace přijímačů pro etapu D. Konkrétní síťové propojení ani nová služba se neurčují.

- Backend potřebuje bezpečně spolupracovat s PostgreSQL a Mosquitto Dynamic Security.
- Přístup k PostgreSQL a administrativnímu MQTT rozhraní musí být oddělený a minimálně oprávněný.
- PostgreSQL se nesmí připojovat do sítě `sjv-mqtt-admin`.
- Nesmí se kvůli administraci rozšiřovat oprávnění `sjv_collector`.
- Webový backend nesmí dostat neomezené administrátorské oprávnění k Dynamic Security.
- Provisioning musí řešit částečné selhání mezi PostgreSQL a Mosquitto.
- MQTT heslo se generuje bezpečným generátorem.
- Mosquitto Dynamic Security spravuje autentizační údaj v podobě odpovídajícího hashe.
- Heslo se nesmí ukládat v plaintextu do PostgreSQL, Git, `.env` ani logů.
- Administrátor ho dostane pouze při vytvoření účtu nebo rotaci.
- Způsob bezpečného jednorázového předání a případného opakovaného zobrazení musí být součástí návrhu webového backendu.
- Další tabulka pro ukládání MQTT hesel nebo hashů se bez důvodu nezavádí.
- Autentizační hash spravovaný brokerem se odlišuje od případné budoucí tabulky `device_credentials`. Současný resolver tuto tabulku nečte.

## Doplnění 27. 12. 2026: trvalá identita přístrojů

**R44 – Trvalá identita měřidel a přijímačů; aktivní a historická evidence**

Schválené 27. 12. 2026. Téhož dne zpřesněné podle schválené denní historie a retence a podle jednoznačných kategorií životního cyklu měřidel. Identita jednou zavedeného měřidla a přijímače zůstává trvale v hlavní evidenci.

Výměna měřidla, ukončení instalace, odebrání měřidla z povoleného příjmu, deaktivace nebo trvalé vyřazení přijímače, výměna přijímače ani odstranění přístroje z aktivního seznamu v budoucí administraci identitu nemaže. Totéž platí pro identifikátory, historické vazby, instalace a výměny.

Vyřazení přístroje znamená ukončení jeho aktivního provozního zařazení. Není to fyzické odstranění identity z databáze.

R44 rozlišuje čtyři vrstvy uchování:

1. trvalé uchování identity měřidel a přijímačů;
2. trvalé uchování historických dat spotřeby pro statistiky webového rozhraní;
3. poslední platná hodnota spotřeby za každý kalendářní den podle schváleného pravidla denní historie R39;
4. ostatní provozní a technická data s vlastní schválenou cyklickou retencí a zálohováním.

Odečty (`meter_readings`) a provenience (`reading_provenance`) se uchovávají trvale podle již schválených pravidel.

Historická data spotřeby pro statistiky webového rozhraní se uchovávají podle R39. Pro každé měřidlo se uchovává jedna denní hodnota: poslední platná hodnota za příslušný kalendářní den (`Europe/Prague`). Přijde-li během dne více platných hodnot, denní záznam je poslední z nich. Den bez nového platného odečtu přebírá poslední známou platnou hodnotu (carry-forward). Dešifrované denní hodnoty v `meter_daily_values` se uchovávají bez časového omezení. R44 toto pravidlo nemění a nový mechanismus denních hodnot nezavádí.

Ostatní provozní a technická data mají vlastní schválenou cyklickou retenci a zálohování. Sem patří telegramy, payloady, receipts, boot záznamy, telemetrie a diagnostické události. Jejich retence se řídí existujícími rozhodnutími, zejména R27, R36, R39 a R41, nikoli R44. R44 nezavádí požadavek na trvalé uchovávání všech telegramů, payloadů, receipts, boot záznamů, telemetrie nebo diagnostických událostí. R39 a ostatní schválená retenční rozhodnutí zůstávají beze změny.

Evidence měřidel rozlišuje vzájemně výlučné cílové kategorie budoucí administrace. Tyto pohledy zatím nejsou implementované. Jedno měřidlo patří v daném okamžiku nejvýše do jedné kategorie:

- **Připravené:** `status = active` a měřidlo dosud nemá žádnou instalaci. Nově registrované měřidlo není historické.
- **Aktivní:** `status = active` a existuje otevřená instalace (`removed_at IS NULL`). Tato kategorie má přednost před historií předchozích instalací. Měřidlo se starší ukončenou instalací a současně novou otevřenou instalací patří do aktivních.
- **Historické:** `status = retired`, nebo `status = active`, měřidlo již bylo instalováno a nyní nemá otevřenou instalaci.

Priorita zařazení: nejprve `retired` → historické; jinak `active` s otevřenou instalací → aktivní; jinak `active` bez jakékoliv instalace → připravené; jinak `active` s minulou instalací, ale bez otevřené instalace → historické. `retired` má přednost před ostatními kategoriemi, i kdyby zůstala otevřená instalace. NULL nebo neplatný `status` se nezařadí do žádné z těchto kategorií.

Připravené, aktivní a historické měřidlo zůstává v `meters`. Pohledy budoucí administrace tyto kategorie rozliší. Provozní UI zatím není. Allowlist příjmu dál povoluje jen `status = active` a otevřenou instalaci. Současné schéma a `install_meter` dovolují znovu nainstalovat totéž měřidlo se stavem `active` po ukončení předchozí instalace. Historie dřívějších instalací zůstává.

U přijímačů zůstává rozdíl mezi dočasným stavem `disabled` a trvalým `revoked`. Ani jeden stav není fyzické odstranění identity.

Aktivní a historická evidence mohou být v administraci samostatné seznamy nebo pohledy. Řádky se mezi tabulkami fyzicky nepřesouvají. Identita zůstává v hlavní evidenční tabulce se stabilním primárním klíčem. Nová archivní tabulka se nezavádí.

Pro fyzický přijímač platí provozní konvence `ingest_sources.code = devices.code`. Oba záznamy používají stejný stabilní identifikátor. Tato konvence není požadavek současného `resolve_trusted_auth`, který `ingest_sources.code` nečte.

Fyzické mazání identity již zavedeného měřidla nebo přijímače není běžná administrativní operace. `DELETE` není způsob přesunu do historie. Pokud existují historické vazby, identita zůstává. Ani přístroj bez historických dat se automaticky fyzicky nemaže; takové smazání vyžaduje samostatné architektonické rozhodnutí.

Budoucí administrativní operace se rozlišují: registrace, aktivace, dočasná deaktivace, trvalé vyřazení, výměna měřidla, odebrání měřidla z povoleného příjmu, zobrazení připravených, aktivních a historických přístrojů a případné opětovné aktivování, pokud ho schéma a bezpečnostní pravidla dovolí. Tyto operace v době zápisu R44 nejsou implementované jako provozní API ani UI.

R44 nemění R7, R31, R39, R41 ani R43. `sjv_registry` zůstává registrem měřidel. Collector identity jen ověřuje. `sjv_collector` není role pro vyřazení ani mazání identity.

**Stav 27. 12. 2026:** rozhodnutí je zapsané. Schéma už drží identity v `meters` a `devices`. Allowlist i resolver přístroj bez aktivní provozní podmínky do příjmu nepustí. Chybí provozní operace trvalého vyřazení, granty změny stavu, administrativní pohledy připravených, aktivních a historických měřidel a zákaz DELETE identity pro vlastníka. Webová administrace zůstává etapa D. Živá databáze se tímto zápisem znovu nečetla.

## Doplnění 28. 12. 2026: okamžité odmítání nepovolených přijímačů a měřidel

**R45 – Okamžité odmítání nepovolených přijímačů a rádiových měřidel**

Schválené 28. 12. 2026. Cíl: žádný nepovolený přijímač ani telegram od nepovoleného rádiového měřidla nesmí zatěžovat aplikační zpracování, pracovní fronty ani databázi novými ingest záznamy. Odmítnutí nových dat nemaže identitu měřidla v `meters` ani přijímače v `devices`. R1–R44 zůstávají historická rozhodnutí; jejich původní znění se tímto zápisem nepřepisuje. MQTT envelope, topic names, formát `msg_key` a seznam ACK literálů se nemění. R45 stanovuje požadovaný výsledek. Hotový technický mechanismus ověření před pracovní frontou collectoru tímto zápisem nevzniká.

### Přijímače

- Přijímač smí předávat data jen tehdy, když jeho identita existuje v `devices`, je aktivní a má jednoznačnou platnou vazbu na odpovídající `ingest_sources` a povolený endpoint.
- Autentizace MQTT, topic ACL a databázová identita musí odpovídat témuž přijímači ([R43](decisions.md)).
- Přijímač bez platné registrace, deaktivovaný (`disabled`) nebo trvale vyřazený (`revoked`) nesmí vstoupit do aplikačního příjmu.
- Jeho data se nesmějí ukládat ani zařazovat do pracovní fronty.
- Samotná existence MQTT účtu není důkazem povolené databázové identity.
- `disabled` je dočasná deaktivace. `revoked` je trvalé vyřazení. Ani jeden stav nemaže identitu v `devices` ([R44](decisions.md)). `disabled` není totéž co `revoked`.
- Neaktivní přijímač nesmí projít `resolve_trusted_auth` a nesmí předávat nová data do SJV. To platí pro `disabled` i `revoked`.
- Známý přijímač se stavem `disabled` nebo `revoked` se odmítne a vznikne trvalý auditní záznam `ingest_rejections` s reason `auth_failed`. Zcela neznámý přijímač, jehož `devices.code` v registru není, zůstává bez záznamu v `ingest_rejections`. Stav přijímače se nesmí zaměnit za stav endpointu ani za chybu databáze.
- Odmítnutá zpráva známého neaktivního přijímače nevytvoří `ingest_payloads`, `ingest_payload_items`, telegram ani Application ACK. Auditní záznam ukládá jen hash původní zprávy a bezpečná metadata. Původní MQTT payload, raw telegram, W-MBus ID, obsah rámce ani CRC se neukládají. Nová identita zprávy ani náhradní `msg_key` se nevytváří.
- Vyřazení přijímače (`revoked`) znamená přesun z aktivní evidence do historického pohledu administrace. Řádek `devices` se fyzicky nepřesouvá ani nemaže. Nová archivní tabulka se nezavádí.
- Historický, tedy trvale vyřazený (`revoked`) přijímač zůstává dostupný v historickém pohledu administrace. Jeho dosavadní telemetrie, události, identifikátory a vazby zůstávají podle příslušných retenčních pravidel R36, R41 a R44. Dočasně deaktivovaný (`disabled`) přijímač do tohoto historického pohledu nepatří.
- Dočasně deaktivovaný (`disabled`) přijímač zůstává v `devices`. Identita se nemaže. Zobrazuje se v samostatném administrativním seznamu dočasně deaktivovaných přijímačů. Deaktivace není přesun do historického pohledu. Detail: [doplnění 28. 12. 2026 o evidenci `disabled` a `revoked`](#doplnění-28-12-2026-evidence-přijímačů-disabled-a-revoked).
- Historická identita přijímače zůstává zachována podle R43/R44. Vyřazení identitu nemaže.

### Rádiová měřidla

- Povolené je pouze měřidlo evidované v `meters`, se stavem `active` a otevřenou instalací ([R44](decisions.md)).
- Kategorie R44 zůstávají: **připravené** (`status = active`, bez jakékoliv instalace); **aktivní** (`status = active` a otevřená instalace, `removed_at IS NULL`); **historické** (`status = retired`, nebo `status = active`, již instalované, ale nyní bez otevřené instalace).
- Neznámé, připravené, historické nebo jinak nepovolené měřidlo se okamžitě odmítne.
- Historické měřidlo není neznámé měřidlo. Jeho identita zůstává v `meters`, identifikátory, historické odečty, provenience, instalace a výměny zůstávají podle R39/R44. Nový telegram historického měřidla se odmítne a do nového příjmu nesmí vstoupit.
- Vyřazení měřidla znamená přesun z aktivní evidence do historického pohledu administrace. Do historického pohledu patří celá kategorie R44 **historické**, včetně `status = active`, již instalovaného a nyní bez otevřené instalace. Řádek `meters` se fyzicky nepřesouvá ani nemaže. Nová archivní tabulka se nezavádí.
- Odmítnutí nového telegramu není smazání zařízení ani měřidla. Měřidlo v historické evidenci nesmí být povolené pro nový příjem dat.
- Odmítnutý telegram se nesmí dostat do TX1 ani TX2.
- Nesmí vzniknout `ingest_payloads`, `ingest_payload_items`, `ingest_receipts`, `ingest_message_keys`, `raw_telegrams`, `raw_telegram_daily`, `decode_queue`, `unknown_meter_sightings` ani jiné trvalé záznamy o odmítnutém rádiovém telegramu.
- Odmítnutý telegram se nesmí zachovávat pro pozdější reprocess.

### Izolace odmítnutých dat

- Odmítnutá data nesmějí obsazovat pracovní frontu collectoru určenou pro povolené zprávy.
- Nesmějí blokovat povolená data.
- Nesmějí vyvolat `queue_full`, `ingress_stopped`, fail-closed kvůli běžnému odmítnutí ani restartovací smyčku.
- Odmítnutí musí být rychlé, deterministické a oddělené od zpracování povolených dat.
- Systémová chyba při ověření registru se musí odlišit od běžného odmítnutí. Nesmí se vydávat za neznámé měřidlo ani za nepovolený přijímač.

### Potvrzení

- MQTT QoS 1 doručení odmítnutých dat musí být korektně ukončeno PUBACK, aby broker nedoručoval tutéž zprávu opakovaně.
- U autentizovaného a povoleného ESP musí být pro rozpoznaný nepovolený telegram použit Application ACK `unknown_meter`, aby ESP mohlo odstranit položku ze své persistentní fronty.
- Application ACK není přijetí ani uložení telegramu. Literál `unknown_meter` ukončí ESP frontu. U historického, připraveného nebo jinak evidovaného, ale nepovoleného měřidla neznamená, že řádek v `meters` chybí.
- MQTT PUBACK a Application ACK zůstávají dvě rozdílná potvrzení ([R37-O1](decisions.md) D7).
- Pokud chybí identifikátor `msg_key`, Application ACK položky ESP fronty vzniknout nemůže. Dokumentace ACK bez identifikátoru nevymýšlí. Transportní MQTT PUBACK a potvrzení položky ESP fronty zůstávají oddělené.
- Položka bez platného `msg_key` se izoluje. Za neplatný `msg_key` se považuje chybějící hodnota, prázdný řetězec, řetězec jen z whitespace a hodnota, která nesplňuje kanonický formát R37. Izolovaná položka nevstoupí do TX1, neuloží se, nezaloží `ingest_rejections`, `ingest_receipts`, `ingest_message_keys`, `unknown_meter_sightings` ani raw telegram a nedostane Application ACK. Collector se kvůli ní nezastaví a MQTT se neodpojí. Izolace jedné položky nepřeruší zpracování ostatních položek stejné dávky.
- Platná položka ALLOW s kanonickým `msg_key` pokračuje TX1, TX2 a Application ACK. Platná položka REJECT s kanonickým `msg_key` dostane Application ACK `unknown_meter`. ACK obsahuje jen položky s platným `msg_key`.
- Pokud dávka po izolaci neobsahuje žádnou položku pro TX1 ani žádný Application ACK, MQTT PUBACK smí ukončit QoS 1 doručení až po dokončení izolace. PUBACK je jen transportní potvrzení brokeru. Není Application ACK a není potvrzením zpracování položky ESP. Bez `msg_key` se nevytváří náhradní identita z hashe.
- Chování ESP firmware při PUBACK bez Application ACK tímto zápisem není provozně ověřené.

### Vztah k R7, R20 a R37

- R7 zůstává základem zákazu ukládání neznámých měřidel a jejich telegramů.
- R45 zpřesňuje pořadí: fyzické měřidlo se ověří před TX1.
- R37 §3 bod 4 se pro nepovolené fyzické měřidlo nahrazuje pravidlem R45: neznámé měřidlo nezakládá ani nevyžaduje R20 deduplikaci.
- R20 se používá pro povolené položky s prokázanou identitou ESP fronty.
- P1–P7 z R37 zůstávají pro povolené ESP položky zachovány.
- R37-O1 pravidla Application ACK a MQTT PUBACK zůstávají zachována, pokud nejsou v přímém rozporu s R45.
- Nepovolená položka nesmí být uložena jen proto, aby bylo možné provést R20 deduplikaci.
- U smíšené dávky se nepovolené položky odmítnou a povolené položky se zpracují standardní cestou. Odmítnuté položky nesmějí blokovat ostatní.

### Požadované pořadí příjmu

1. Ověření identity a oprávnění přijímače.
2. Ověření topicu vůči autentizované identitě.
3. Rychlé rozpoznání a odmítnutí nepovolených dat.
4. U povoleného měřidla pokračování do TX1.
5. R37 proof a R20 deduplikace povolené položky.
6. TX2, CRC, raw evidence a případná dekódovací fronta.

### Rozlišení stavů příjmu

- **Běžné odmítnutí nepovoleného přijímače:** data nevstoupí do aplikačního příjmu, neuloží se a collector se kvůli tomu nezastaví. Identita přijímače v `devices` zůstává. Zcela neznámý přijímač nezaloží `ingest_rejections`. Známý `disabled` nebo `revoked` přijímač založí trvalý záznam `auth_failed`. MQTT PUBACK u známého neaktivního přijímače smí následovat až po uložení a ověření tohoto záznamu. Při chybě zápisu nebo ověření zůstává FAIL_CLOSED bez PUBACK. MQTT PUBACK není Application ACK.
- **Běžné odmítnutí nepovoleného měřidla:** telegram nevstoupí do TX1 ani TX2, neuloží se a collector se kvůli tomu nezastaví. U připraveného i historického měřidla identita v `meters` zůstává. Historické měřidlo se tím nestává neznámým.
- **Systémová chyba databázového registru:** lookup nebo ověření autoritativního registru selže. To není běžné odmítnutí a není to `unknown_meter`.
- **Chyba transportu nebo neplatná obálka:** payload nelze bezpečně číst jako platnou ESP telegrams obálku. To není verdikt allowlistu měřidla.

### Požadavek další implementační etapy

Původní znění R45 popisovalo mezeru, kdy collector vkládal MQTT payload do `runtime.jobs` už v `_on_message`. Schválená architektura ve zdrojovém checkoutu tuto mezeru uzavírá takto:

- `_on_message` zůstává krátký, bez DB a bez ACK, a vkládá zprávu jen do omezené `ingress_jobs`;
- ingress worker ověří přijímač, topic, limity, obálku, `msg_key` a allowlist měřidel;
- do `runtime.jobs` vstoupí jen dávka s alespoň jednou povolenou položkou;
- MQTT callback nesmí být blokován dlouhými databázovými operacemi;
- cache allowlistu se nezavádí;
- chyba nebo zastarání autoritativního registru zůstává fail-closed a nesmí se zaměnit za běžné odmítnutí;
- odmítnuté položky collector nezastaví.

Tato implementace zatím není izolovaně ověřená a na testovacím VPS není nasazená.

### Co R45 nemění

- R7 jako základ zákazu ukládání neznámých měřidel.
- R43 a R44: identita vyřazeného zařízení se nemaže. Měřidla zůstávají v `meters`, přijímače v `devices`. Historická evidence je kategorie nebo pohled administrace, nikoli nová databázová tabulka.
- MQTT envelope, topic names, formát `msg_key` a ACK literály. Literál `unknown_meter` ukončí položku ESP fronty a neznamená, že historické měřidlo chybí v `meters`.
- Schválené retenční lhůty. R45 nezavádí novou retenční kategorii. Historické odečty, provenience, instalace, výměny a dosavadní telemetrie přijímačů zůstávají podle R39/R44 a ostatních schválených retenčních pravidel, pro statistiky a administrativní dohled.
- Schéma databáze. R45 nezavádí novou tabulku, archivní tabulku, evidenci odmítnutých rádiových telegramů, trvalé receipts pro nepovolené telegramy ani nový deduplikační mechanismus.
- `unknown_meter_sightings` zůstává legacy tabulkou; radio ingress ji neplní.

**Stav 28. 12. 2026:** rozhodnutí je zapsané. Filtr měřidel před TX1 a odmítnutí bez trvalého zápisu radio unknown už odpovídají R7. Položka bez platného `msg_key` se v collector cestě izoluje bez TX1, bez Application ACK a bez zastavení collectoru; po izolaci smí PUBACK ukončit MQTT doručení. Izolovaná položka se neukládá. Ostatní platné položky stejné dávky mohou pokračovat. MQTT PUBACK zůstává jen potvrzením MQTT doručení. Není Application ACK ani potvrzením odstranění zprávy z persistentní fronty ESP. Systémová chyba databáze nebo allowlistu zůstává odlišným fail-closed případem. Ověření nepovolených dat před pracovní frontou collectoru je ve zdrojovém checkoutu **IMPLEMENTOVÁNO**, izolovaně **NEOVĚŘENO** a na testovacím VPS **NENASAZENO**. Chování ESP firmware při PUBACK bez Application ACK zůstává provozně neověřené. V logu collectoru na testovacím VPS byly téhož dne pozorovány izolované zprávy z `esp32-test` s `REJECTED_RAW_WMBUS_MISSING_MSG_KEY` a následným MQTT PUBACK. Tyto testovací zprávy nejsou důkazem úspěšného uložení platných produkčních telegramů.

## Doplnění 28. 12. 2026: evidence přijímačů `disabled` a `revoked`

Schválené 28. 12. 2026. Toto upřesnění rozlišuje dočasně deaktivované přijímače (`disabled`) a trvale vyřazené přijímače (`revoked`). Je v souladu s R43, R44 a R45. Původní znění R43, R44 a R45 se tímto zápisem nepřepisuje. Schéma, nová archivní tabulka ani pravidla `replace_meter` a `remove_meter` se nemění.

### Stav `disabled`

- `disabled` znamená dočasnou deaktivaci přijímače.
- Přijímač zůstává v hlavní evidenci `devices`.
- Identita, identifikátory, historické vazby a auditní historie se zachovávají.
- Přijímač se nezobrazuje mezi aktivními přijímači.
- Zobrazuje se v samostatném administrativním seznamu dočasně deaktivovaných přijímačů.
- Nesmí přijímat nová data prostřednictvím `resolve_trusted_auth`.
- Samotná deaktivace není trvalé vyřazení a není přesun do historického pohledu.

### Stav `revoked`

- `revoked` znamená trvalé vyřazení přijímače z provozu.
- Přijímač zůstává v hlavní evidenci `devices`.
- Identita, identifikátory, historické vazby a auditní historie se zachovávají.
- Zobrazuje se v historickém pohledu přijímačů.
- Nesmí přijímat nová data prostřednictvím `resolve_trusted_auth`.
- Přechod do `revoked` je samostatná administrativní operace.

### Společné zásady

- `disabled` a `revoked` jsou oddělené stavy.
- Deaktivace sama o sobě neznamená trvalé vyřazení.
- Historická evidence je administrativní pohled. Není to samostatná databázová tabulka.
- Ani deaktivace, ani trvalé vyřazení nesmí fyzicky mazat řádek z `devices`.
- Zachování identity neznamená zachování oprávnění k MQTT komunikaci. Otázka fyzického odstranění MQTT účtu zůstává otevřená.
- Neaktivní přijímač nesmí být autorizován k příjmu nových dat. To platí pro `disabled` i `revoked`.
- Případná opětovná aktivace dočasně deaktivovaného (`disabled`) přijímače musí respektovat bezpečnostní pravidla a je samostatnou administrativní operací. `revoked` je terminální stav. Běžná aktivace ho zpět do aktivního provozu nepřevádí. Detail: [doplnění 28. 12. 2026 o terminálních stavech](#doplnění-28-12-2026-terminální-stavy-retired-a-revoked).

**Stav 28. 12. 2026:** pravidlo je zapsané. Administrativní seznamy a provozní změna `devices.status` zůstávají neimplementované. Tento zápis kód, schéma, testy ani provoz nemění.

## Doplnění 28. 12. 2026: terminální stavy `retired` a `revoked`

Schválené 28. 12. 2026. Toto rozhodnutí stanovuje nevratnost trvalého vyřazení měřidel a přijímačů. Je v souladu s R43, R44 a R45. Původní znění R43, R44 a R45 se tímto zápisem nepřepisuje. Schéma, nová archivní tabulka ani pravidla `replace_meter` a `remove_meter` se nemění. Operace výjimečné opravy se tímto zápisem neimplementuje.

### Měřidla – `retired`

- `retired` znamená trvalé vyřazení měřidla.
- Jde o terminální stav.
- Běžná administrativní aktivace nesmí převést `retired` zpět na `active`.
- Případná oprava chybného vyřazení je možná pouze jako výjimečný, samostatný a auditovaný administrativní postup.
- Identita, sériová čísla, historické vazby, instalace, odečty a provenience zůstávají.
- Vyřazení nesmí fyzicky mazat záznam z `meters`.

### Přijímače – `revoked`

- `revoked` znamená trvalé vyřazení přijímače.
- Jde o terminální stav.
- Běžná administrativní aktivace nesmí převést `revoked` zpět do aktivního provozu.
- Případná oprava chybného vyřazení je možná pouze jako výjimečný, samostatný a auditovaný administrativní postup.
- Identita, identifikátory, historické vazby a auditní historie zůstávají.
- Vyřazení nesmí fyzicky mazat záznam z `devices`.
- Opětovná aktivace slíbená v R43 platí pro dočasnou deaktivaci (`disabled`). Běžná aktivace `revoked` nevrací.

### Vyřazení a běžné ukončení instalace

- Měřidlo se statusem `active`, které již nemá otevřenou instalaci, zůstává způsobilé k případné opětovné instalaci podle R44.
- Samotné `remove_meter` nebo `replace_meter` `meters.status` na `retired` nemění. Trvalé vyřazení je samostatná administrativní operace.
- Opětovná instalace měřidla ve stavu `active` není návratem z `retired`.
- Detail pravidel `remove_meter`, `replace_meter` a zachování historických dat: [doplnění 28. 12. 2026](#doplnění-28-12-2026-ukončení-instalací-výměna-měřidel-a-zachování-historických-dat).

### Historie a bezpečnost

- `retired` a `revoked` zůstávají v historickém pohledu administrace.
- Historická evidence není nová databázová tabulka.
- Ani jeden terminální stav nesmí být běžnou cestou změněn zpět.
- Výjimečná oprava musí být auditovaná a nesmí obejít bezpečnostní pravidla příjmu dat.
- Zachování identity neznamená zachování oprávnění přijímat nová data.
- Otázka fyzického odstranění MQTT účtu zůstává otevřená.

**Stav 28. 12. 2026:** rozhodnutí je zapsané. Provozní operace trvalého vyřazení ani výjimečné opravy nejsou implementované. Tento zápis kód, schéma, testy ani provoz nemění.

## Doplnění 28. 12. 2026: ukončení instalací, výměna měřidel a zachování historických dat

Schválené 28. 12. 2026. Toto doplnění sjednocuje pravidla `remove_meter` a `replace_meter` a stanovuje, že ukončení instalace, výměna ani trvalé vyřazení měřidla nesmí poškodit historická data ani možnost jejich zobrazení v administraci. Navazuje na R31, R39, R43, R44 a R45. Původní znění těchto rozhodnutí se tímto zápisem nepřepisuje. Schéma, nová archivní tabulka ani retenční pravidla se nemění. Administrativní operace se tímto zápisem neimplementují.

### `remove_meter`

- `remove_meter` ukončuje aktuální instalaci měřidla.
- Uzavře příslušnou instalační vazbu vyplněním `removed_at`.
- Samotná operace nemění `meters.status` z `active` na `retired`.
- Měřidlo zůstává v hlavní evidenci `meters`.
- Měřidlo ve stavu `active`, které nemá otevřenou instalaci, zůstává způsobilé k opětovné instalaci podle R44.
- Historická instalace a všechny její vazby zůstávají zachované.

### `replace_meter`

- `replace_meter` je řízená výměna měřidla.
- Ukončí dosavadní instalaci původního měřidla.
- Zachová původní měřidlo v evidenci.
- Zachová historickou instalační vazbu původního měřidla.
- Založí odpovídající instalační vazbu nového měřidla.
- Původní měřidlo se automaticky nepřevádí do stavu `retired`.
- Pokud je původní měřidlo nadále ve stavu `active`, může být podle R44 později znovu instalováno.
- Nové měřidlo musí splňovat podmínky pro instalaci podle R44.

### Zachování historických dat

Každá operace ukončení instalace, výměny nebo trvalého vyřazení musí zachovat vše potřebné pro správné zobrazení historických údajů.

Musí zůstat zachováno zejména:

- trvalá identita měřidla v `meters`;
- výrobce, typ, výrobní číslo a další evidenční údaje potřebné k identifikaci měřidla;
- historické instalační vazby včetně časových údajů instalace a odebrání;
- vazba měřidla na příslušné odběrné místo nebo jiný evidovaný objekt za dobu jeho instalace;
- historické odečty v `meter_readings`;
- provenience odečtů v `reading_provenance`;
- denní historické hodnoty v `meter_daily_values`;
- údaje potřebné k rozlišení jednotlivých měřidel při zobrazení historie před výměnou a po výměně;
- potřebné jednotky, názvy a popisné údaje pro správnou interpretaci historických hodnot.

Historické zobrazení musí být schopné určit, které měřidlo bylo v konkrétním období přiřazeno k danému odběrnému místu, a zobrazit jeho příslušné hodnoty i po výměně nebo vyřazení.

Historická data nesmějí být při výměně nebo vyřazení přepsána hodnotami nového měřidla ani sloučena způsobem, který by znemožnil rozlišit jejich původ.

V současném návrhu je evidovaný objekt instalace byt: `meter_installations.apartment_id`. Umístění v bytě je `meter_installations.location`. Správcovský název měřicí pozice je `meter_installations.display_name` a pořadí v bytě je `meter_installations.display_order`. Samostatná tabulka odběrného místa v návrhu není a sloupce se nepřidávají do `meters`. Výrobce rádiové identity je `meters.manufacturer_code`. Výrobní číslo z typového štítku je v `meter_external_ids` na streamu `nameplate`. Typ a jednotka jsou `meters.medium`, `meters.model`, `meters.wmbus_type` a `meters.unit`. Odečty zůstávají u `meter_id`. `installation_id` v `meter_readings` se podle R8 nepřidává. Přiřazení měřidla k bytu v čase se určuje z `meter_installations`. Historická instalace uchovává své původní označení. Zda historické zobrazení potřebuje samostatné odběrné místo, čitelný název výrobce nebo povinné výrobní číslo, zůstává otevřené. Nové tabulky se tímto zápisem nezavádějí.

### Retence

- `meter_readings`, `reading_provenance` a `meter_daily_values` se uchovávají podle schválených pravidel R39 a R44 bez časového omezení.
- `meter_daily_values` zachovává poslední platnou denní hodnotu a pravidla carry-forward.
- Provozní a technická data, včetně raw telegramů, mají vlastní retenční pravidla podle příslušných rozhodnutí.
- R44 nesmí být interpretováno jako požadavek na neomezené uchovávání všech provozních telegramů.
- Cyklická retence provozních dat nesmí odstranit údaje nezbytné pro historické statistiky a zobrazení spotřeby.

### Trvalé vyřazení měřidla

- `retired` je terminální stav.
- Trvalé vyřazení je samostatná administrativní operace, nikoli automatický důsledek `remove_meter` nebo `replace_meter`.
- Měřidlo zůstává v `meters`.
- Všechny historické vazby a údaje potřebné pro zobrazení historie zůstávají zachované.
- Měřidlo se zobrazí v historické evidenci.
- Běžná aktivace nesmí převést `retired` zpět na `active`.

### Zákaz poškození historických vazeb

Žádná z těchto operací nesmí:

- fyzicky odstranit historické měřidlo;
- odstranit nebo přepsat historickou instalaci;
- odstranit historické odečty nebo jejich provenienci;
- odstranit denní historické hodnoty;
- zrušit historickou vazbu na odběrné místo;
- změnit identitu původního měřidla tak, aby se jeho historie zobrazovala jako historie jiného měřidla;
- způsobit, že historické hodnoty po výměně měřidla zmizí z administrace.

Uzavření instalace vyplněním `removed_at` historickou instalaci nemaže. Oprava už uložené výměny zůstává auditovaný postup podle R31 a nesmí historická data původního měřidla přepsat hodnotami nového měřidla.

**Stav 28. 12. 2026:** pravidla jsou zapsaná. Knihovna `sjv_registry` operace `remove_meter` a `replace_meter` obsahuje. Webová administrace a provozní UI historie **NEIMPLEMENTOVÁNO**. Tento zápis kód, schéma, testy ani provoz nemění.

## Doplnění 28. 12. 2026: provozní evidence MQTT collectoru a diagnostických klientů

Tento zápis není nové rozhodnutí. Zaznamenává implementační a provozní skutečnosti z 28. 12. 2026 na testovacím VPS `sjv-monitoring`. Schválená pravidla R7, R35, R37-O1 a R45 se nemění. Odděluje schválené pravidlo, implementaci a provozní ověření.

### MQTT Client ID

- Každý současně připojený MQTT klient musí mít unikátní Client ID.
- Při připojení druhého klienta se stejným Client ID Mosquitto ukončí předchozí spojení (`session taken over`).
- Automatické opakované připojování obou klientů se stejným ID může způsobit cyklus vzájemného odpojování.
- Diagnostické instance MQTT Exploreru musí používat vlastní Client ID.
- Diagnostický klient nesmí používat produkční Client ID `sjv-collector`.
- Kolize Client ID Explorerů se nesmí zaměňovat za restart collectoru.

### Fronta collectoru

- Nasazená hodnota je `COLLECTOR_QUEUE_SIZE=64`.
- Výchozí počet workerů zůstává 2.
- Po nasazení byl collector ověřen jako `running`, `healthy`, `Restarts=0`.
- Během následného pozorování se neobjevilo `queue_full` ani `ingress_stopped`.
- Zvětšení fronty je provozní mitigace, nikoli definitivní řešení backpressure.
- Krátkodobé ověření není důkazem stability při libovolném zatížení.

### Provozní pozorování 28. 12. 2026

- Collector po nasazení `COLLECTOR_QUEUE_SIZE=64` zůstal v běhu bez restartu.
- Mosquitto zaznamenal opakované `session taken over` u Client ID `mqtt-explorer-sjv-01`.
- Collector přitom zůstal `running`, `healthy`, `Restarts=0`.
- Po ponechání pouze jednoho Exploreru uživatel potvrdil normální chování a načítání telegramů.
- V logu collectoru byly pozorovány izolované zprávy z `esp32-test` s `REJECTED_RAW_WMBUS_MISSING_MSG_KEY` a následným MQTT PUBACK.
- Tyto testovací zprávy nejsou důkazem úspěšného uložení platných produkčních telegramů.

Dne 31. 12. 2026 na produkčním VPS collector zpracoval zprávy z `esp32-test`, dokončil TX1 a TX2 a publikoval Application ACK · **PROVOZNĚ OVĚŘENO**. SQL kontrola doložila 2 699 uložených telegramů z 90 různých měřidel. Chování ESP firmware při PUBACK bez Application ACK a stabilita collectoru při vyšším zatížení zůstávají neověřené. Aktuální stav běžícího collectoru zůstává samostatně ověřitelný stav. Ověření nepovolených dat před pracovní frontou collectoru je ve zdrojovém checkoutu implementované a zůstává izolovaně i provozně neověřené.

## Doplnění 30. 12. 2026: verzovaná historie AES klíčů měřidel

Tento zápis není nové schválené R-číslo. Zaznamenává implementační stav varianty B ve zdrojovém kódu. Živá databáze se tímto zápisem nemění.

- Autorita AES klíčů je tabulka `meter_aes_keys`. Sloupec `meters.aes_key_enc` po migraci 0040 není druhý zdroj pravdy.
- Platnost doloženého klíče je polouzavřený interval `[valid_from, valid_to)`.
- Nedoložený počátek se nesmí nahradit datem instalace, importu ani migrace. Takový klíč se uloží, ale automatický lookup ho pro telegram nepoužije.
- Rotace je samostatná operace s explicitním začátkem platnosti. Opakovaný import klíč nemění.
- Decode worker zůstává neimplementovaný. Lookup rozhraní samo telegramy nedekóduje.
- KEK zůstává `/docker-data/infrastructure-sjv/secrets/app-kek`. Záloha KEK je nutná spolu se zálohou databáze. Tento zápis KEK nevytváří.

## Otevřené body

Hodnoty, které nejsou známé, se nedoplňují odhadem.

| Bod | Blokuje |
| --- | --- |
| **R37-O2** (implementace) Karanténa, důkaz konce segmentu, volba `seq_next`, LittleFS/VFS port | firmware fronty; kontrakt O2 je schválený |
| **R37-O3** (HW / implementace) Brown-out testy NVS, eFuse na desce, layout committed slotů | důvěra v §5 / O3 na HW; model admin autorizace A→B je schválený (§3a) |
| **R37-O4** Persistence / API / ověření admin schválení rotace A→B; wire literály a technická idempotence | produkční serverová strana rotace (model „jen admin“ je v O3 §3a) |
| **R37-O4** (implementace) Idempotentní `sjv_esp_instance_register_free` při již aktivní stejné vazbě D–V (U3 CHECK/`collector`, DEFINER registrace, P4 assert a BEFORE INSERT trigger jsou v migraci `0006`) | edge case první registrace / opakovaný uplink |
| Kapacita VPS (`<CPU>`, `<RAM>`, disk). Kontejner `sjv-monitoring` má adresu `10.10.10.20` | E1, měření zátěže |
| ~~Zda DNS účet dovolí druhé veřejné jméno~~ | E2: ano jako **`sjv-mqtt.serveftp.org`** (ne vnořené `mqtt.sjv…`); DynDNS 16. 12. 2026 |
| Upload domácí linky | odhad RTO před DR testem ve fázi 13 |
| WireGuard rozhraní MikroTiku, LAN IP `domaPcServer`, porty `<P>` a `<P2>` | E5 |
| SMTP účet | E7, notifikace |
| Retence pokusů o přihlášení a notifikací | fáze 4 |
| Maximální stáří zprávy (návrh 30 dní) | fáze 5 |
| Hardware ESP (čip, rádio, flash, konektivita, napájení) | firmware |
| Vzorky telegramů, typy měřidel tepla, AES klíče | fáze 6 |
| Dokumentace a vzorky konkrétního ACRIOS: model, revize hardwaru, firmware, skutečně dostupné transporty, topics nebo API, surové i dekódované payloady, fragmentace, jestli fragment nese identifikátor celé zprávy oddělený od `group_key`, rozsah jedinečnosti `group_key`, opakované doručení, rozsah jedinečnosti identifikátoru zprávy, jestli se `message_ref` opakuje mezi endpointy, transporty, restarty nebo v čase a po jaké době, jestli je vázané na zařízení, spojení nebo boot a jestli je jiné než `group_key`, jestli MQTT a HTTPS sdílejí jeden prostor identifikátorů, přesnost času, autentizace, přímé připojení bez ACRIOS Platform | fáze 11 (PoC). Neblokuje návrh tabulek ani fázi 4. Blokuje fázi 12 pro tento přístroj. Do výsledku se `msg_key`, hash těla, `group_key` ani `message_ref` nepovažují za identitu zprávy |
| Zda další model ACRIOS umí totéž co přístroj z PoC | nesmí se předpokládat. Každý model má vlastní záznam schopností a případně vlastní PoC |
| Zda Platform API vrací stabilní identifikátor koncentrátoru přes výměnu SIM, jaký čas payload nese a zda dekódovaná data obsahují ACC nebo čas měřidla | mapování adaptéru ve fázi 12, ne tvar tabulek |
| UDP/DTLS port a případný DNAT, pokud PoC přímý UDP potvrdí | samostatná změna mimo repozitář, až po PoC. Teď se port nepublikuje |
| Která role smí číst `endpoint_credentials.secret_enc` kvůli DTLS PSK | UDP/DTLS listener není přiřazený. `sjv_collector`, `sjv_api`, `sjv_worker` ani `sjv_readonly` `secret_enc` nečtou. Přístup listeneru zůstává otevřený |
| Kam se uloží odchozí token platformy | R34 přiřazuje `secret_enc` jen `dtls_psk`. Nový sloupec pro token platformy se nezakládá |
| ~~Přesná relační vazba `device_telemetry` na `ingest_receipts`~~ | **Uzavřeno R41/M4:** úplná identita `(ingest_source_id, msg_key_namespace, msg_key, item_index)` + nullable soft `(receipt_id, receipt_partition_month)` |
| Závazné hodnoty případného klasifikačního pole telemetrie | JSON R36 žádné pole `kind` nemá a jeden řádek obsahuje celý vzorek; další klasifikace skupin v `payload` vyžaduje samostatný kontrakt (R41 nemění) |
| M4: 36m retence `raw_telegram_daily` (+ výběr keepra) | vrstva A 24m beze změny |
| ~~Q11~~ — schválena varianta A (COMMIT per meter); viz R39 doplnění výše | — |
| M3 PG IT na head 0011 (Docker) | uzavření ověření close/consumer |
| Napojení reading writer → enqueue (mimo M3) | atomický zápis reading+fronta |
| Počet měřidel a intervaly vysílání | odhad objemu, fáze 4 |
| Další doručení s prokázaným `message_ref`, když odpovídající sada je `complete` nebo `conflict` | Samostatné rozhodnutí. R32 se na tyto stavy nevztahuje. Fragment se k sadě nepřipojí. Jak se doručení dál eviduje, schválená pravidla neurčují |
| Verze software a ověření bodů „k ověření“ | fáze 1–3 |
| ~~Definitivní pin `MOSQUITTO_IMAGE`~~ — v `.env.example` je `eclipse-mosquitto:2.1.2-alpine@sha256:75d6662…`; Compose `50-mosquitto.yml` je v `include:` (deploy broker nespouští) | provozně: dynsec JSON + ruční start brokeru (TLS je na Traefiku) |
| MQTT protokol 3.1.1 vs 5 a případné `session_expiry_interval` | collector / firmware session; broker `persistent_client_expiration 14d` je oddělené |
| `max_queued_messages` Mosquitto | kapacita brokeru |
| Aplikační / DB validace `devices.code` (jedna MQTT úroveň, bez `/` `+` `#`) | do té doby ruční provisioning ESP; MQTT účet sám databázovou registraci nedokončí |
| **R42** Identita produkčního VPS, Incus kontejner, veřejná IP, HAProxy/DNAT a DNS | historické R42 produkční VPS nepojmenovávalo. Aktuální práce probíhá na produkčním VPS. Hostname `sjv-monitoring` sám o sobě prostředí neurčuje |
| **R42** Produkční `SJV_DOMAIN` / `MQTT_HOSTNAME` | přepnutí přijímačů a webu; doložená runtime jména hostname prostředí neurčují |
| **R42** Oddělené záložní cíle test vs produkce | produkční DB nesmí záviset na testovacím VPS |
| **R42** Runbook řízeného zastavení testovacího sběru, drain MQTT fronty a dokončení/obnovy TX1/TX2 | zastavení testovacího sběru bez dvou produkčních collectorů; testovací data zůstávají na testu |
| **R42** Samostatné založení produkčních `app-kek` / AES klíčů měřidel | produkční secrets vznikají odděleně; testovací databáze se do produkce nepřenáší |
| **R42** Vztah R33 termínu 1. 1. 2027 k dokončení etap A a B | termín ani znění R33 se nemění; vztah vyžaduje samostatné rozhodnutí |
| **R42** Postup po přechodu: testovací VPS bez produkčních secrets a bez neřízeného sběru | zákaz souběžného produkčního sběru |
| **R43** Schválený provozní SQL postup ruční registrace přijímače, včetně připojení a kontroly částečného zápisu | pokračování sběru po MQTT účtu. Role `sjv_provision` je na testovací DB ověřená. Registrace `esp32-test` 28. 12. 2026 proběhla, přesné provedené SQL příkazy ale nejsou doložené. Referenční transakční postup je v [operations.md](operations.md#ruční-registrace-přijímače). Schválený opakovatelný runbook vytvoření `esp-mqtt` zůstává otevřený, protože administrativní identita, připojení a přesný SQL příkaz založení nejsou doložené. R44 doplňuje konvenci `ingest_sources.code = devices.code` |
| **R43** Fyzický příjem telegramu `esp32-test` collectorem a ověření výsledných záznamů v databázi | historická databázová registrace a přímé vyhodnocení resolverem 28. 12. 2026 na testovacím VPS jsou ověřené; testovací identifikátory se do produkční evidence nepřenášejí. Téhož dne collector v logu zpracoval izolované zprávy z `esp32-test` s `REJECTED_RAW_WMBUS_MISSING_MSG_KEY` a následným MQTT PUBACK. Tyto testovací zprávy nejsou produkční evidence. Dne 31. 12. 2026 na produkčním VPS collector zpracoval zprávy z `esp32-test`, dokončil TX1 a TX2 a publikoval Application ACK · **PROVOZNĚ OVĚŘENO**. SQL kontrola doložila 2 699 uložených telegramů z 90 různých měřidel. Aktuální stav běžícího collectoru zůstává samostatně ověřitelný stav. Ověření prvního úspěšného uložení produkčních telegramů už není budoucí úkol |
| ~~**R44** Zda výměna a odebrání měřidla nastaví `meters.status = retired`, nebo zda `retired` patří jen k trvalému vyřazení~~ | **Uzavřeno 28. 12. 2026:** `retired` patří jen k samostatnému trvalému vyřazení. `remove_meter` a `replace_meter` status nemění. Měřidlo ve stavu `active` bez otevřené instalace zůstává způsobilé k opětovné instalaci |
| Zda historické zobrazení vyžaduje samostatnou entitu odběrného místa vedle `meter_installations.apartment_id` a `location` | současný návrh váže instalaci na byt. Samostatná tabulka odběrného místa není. Nová tabulka se bez rozhodnutí nezavádí |
| Zda je pro historické zobrazení nutný čitelný název výrobce vedle `meters.manufacturer_code` | v `meters` je kód výrobce, model, médium a jednotka. Samostatný textový název výrobce schéma nemá |
| Zda historické zobrazení vyžaduje výrobní číslo z typového štítku i u měřidla, které ho v `meter_external_ids` nemá | stream `nameplate` je v návrhu, ale uložení výrobního čísla není povinné. Rádiová identita zůstává `manufacturer_code` a `wmbus_id` |
| Zda pozdější auditovaný `UPDATE` už uzavřené instalace smí změnit `apartment_id` nebo `location` | současný návrh `UPDATE` instalace povoluje a audituje. Změna by mohla přepsat historickou vazbu na byt nebo umístění. Toto doplnění zakazuje, aby ukončení, výměna nebo vyřazení historickou vazbu zrušily |
| ~~**R44** Zda je `retired` u měřidla a `revoked` u přijímače konečný stav, nebo je dovolená opětovná aktivace~~ | **Uzavřeno 28. 12. 2026:** `retired` a `revoked` jsou terminální stavy. Běžná aktivace je nevrací. Výjimečná oprava chybného vyřazení je samostatný auditovaný postup. Opětovná aktivace R43 platí pro `disabled`. Opětovná instalace měřidla ve stavu `active` není návratem z `retired` |
| Konkrétní postup výjimečné opravy chybného `retired` nebo `revoked` | rozhodnutí vyžaduje výjimečný, samostatný a auditovaný administrativní postup. Role, schválení a podoba auditu nejsou určené. Operace se neimplementuje |
| **R44** Zda smí být MQTT účet vyřazeného přijímače odstraněn `mqtt-users.sh remove` | databázová identita musí zůstat v každém případě |
| **R44** Zákaz DELETE identity i pro vlastníka schématu a granty změny `meters.status` / `devices.status` | současné aplikační role DELETE identity nemají; vlastník a superuser tabulky vlastní |
| **R45** Izolované a provozní ověření ingress brány před `runtime.jobs` | zdrojový checkout bránu implementuje; testy této etapy nebyly spuštěné. Historicky nasazený collector na testovacím VPS 28. 12. 2026 tuto bránu ještě neobsahoval. Dne 31. 12. 2026 collector na produkčním VPS zpracoval produkční telegramy. Tato evidence sama o sobě nedokládá nasazení ingress brány R45. Aktuální stav běžícího collectoru zůstává samostatně ověřitelný stav |
| ~~**R45** Odmítnutý `raw_wmbus` bez `msg_key`: Application ACK položky ESP fronty vzniknout nemůže. Zda MQTT PUBACK smí doručení ukončit, nebo zda zůstává fail-closed bez PUBACK~~ | **Uzavřeno 28. 12. 2026:** chybějící nebo nekanonický `msg_key` položku izoluje bez TX1 a bez Application ACK. Collector se nezastaví. Po izolaci dávky smí MQTT PUBACK ukončit doručení. PUBACK není Application ACK. Platné položky stejné dávky se zpracují. Náhradní identita z hashe se nevytváří. Chování ESP firmware zůstává provozně neověřené |
| **R45** Zda `AuthResolveError` (chybějící `ingest_sources`, duplicitní vazby, chybějící nebo duplicitní aktivní endpoint) je běžné odmítnutí nepovoleného přijímače, nebo systémová chyba registru | R45 tyto dvě třídy odděluje. Současný kód `AuthResolveError` zapisuje MQTT rejection a `UnknownDeviceError` nikoli. Jednoznačné zařazení vyžaduje další rozhodnutí |
| **R45** PUBACK u běžného odmítnutí nepovoleného přijímače versus požadavek, že systémová chyba registru nesmí PUBACK vydat za verdikt | zcela neznámý přijímač (`UnknownDeviceError`) posílá PUBACK bez Application ACK a bez `ingest_rejections`. Známý `disabled` nebo `revoked` přijímač posílá PUBACK až po durable `auth_failed`. Při `IngressFailClosedError` a při selhání zápisu nebo ověření rejection PUBACK nejde. Hranice mezi neplatnou registrací a nedostupným registrem musí zůstat rozlišitelná |
