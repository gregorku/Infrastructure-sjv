# Ruční odečet měřidla

Provozní postup pro ruční vložení kumulativního odečtu měřidla přímo do PostgreSQL. Tento dokumentační zápis testy, SQL, Docker ani databázi nespouštěl. Přebírá doložený produkční zásah z 31. 12. 2026.

Aktuální práce probíhá na produkčním VPS. Hostname `sjv-monitoring` sám o sobě prostředí neurčuje. Datový kontrakt: [data-contract.md](data-contract.md). Schéma: [database-design.md](database-design.md). Provozní rozcestník: [operations.md](operations.md).

## 1. Účel a kdy postup použít

Postup slouží k zápisu kumulativního ručního odečtu, když rádiový přenos měřidla selhal a hodnota musí zůstat dohledatelná v `meter_readings`, `reading_provenance` a `meter_daily_values`.

Použít ho lze jen tehdy, když:

- administrátor má ověřenou identitu měřidla, otevřenou instalaci a skutečný čas odečtu;
- hodnota je kumulativní stav měřidla, nikoli rádiový telegram a nikoli import souboru;
- zápis probíhá přímo SQL příkazem, protože administrační API `POST /admin/readings/manual` v době tohoto zásahu implementované nebylo.

Postup se nepoužívá k opravě chybného historického odečtu, k přepisu rádiových odečtů ani k nahrazení decode workeru. Oprava existujícího odečtu patří do projektového modelu korekcí: nový řádek se `source_kind = 'correction'`, `corrects_reading_id` a `superseded_at` na původním řádku. Detail: [database-design.md](database-design.md#opravy).

Uvedený SQL příkaz není univerzální pro všechna budoucí měřidla. Před každým dalším zápisem se musí změnit identifikace měřidla, čas, hodnota, důvod a `source_key` a znovu ověřit stav databáze.

## 2. Rozdíl mezi ručním odečtem, rádiovým odečtem a importem

| Druh | Jak vzniká | `source_kind` | Stream | Provenience |
| --- | --- | --- | --- | --- |
| Rádiový odečet | Collector uloží telegram; decode worker by z něj později založil odečet. Runtime decode worker zůstává **NEIMPLEMENTOVÁNO** | `radio` | `radio` | telegram, receipt a `reading_provenance` s rádiovým transportem |
| Ruční odečet | Administrátor zapíše kumulativní stav měřidla s důvodem a přesným časem skutečného odečtu | `manual` | `source_streams` s `kind = 'manual'` | `reading_provenance.transport = 'manual'` |
| Import | Souborový import po validaci řádku | `import` | `import` | `ingest_sources.kind = import` a `transport = file_import` |

Ruční odečet se nesmí vydávat za rádiový telegram. Nesmí mít `source_kind = 'radio'`, nesmí odkazovat na `raw_telegram_id` a nesmí předstírat MQTT příjem.

`source_streams.kind = 'manual'` a `ingest_sources.kind = 'platform'` jsou dvě odlišné vrstvy modelu. Stream určuje řadu odečtů. `ingest_sources` je identita příjmového zdroje pro provenienci. Historický zápis 31. 12. 2026 použil stream `manual` a současně `ingest_sources.kind = 'platform'`. To z ručního odečtu nedělá platformní import.

Rádiový příjem telegramů a ruční zápis odečtu se nesmějí zaměňovat. Dne 31. 12. 2026 collector na produkčním VPS zpracoval rádiové zprávy z `esp32-test`. Ruční odečet téhož dne byl samostatný kumulativní zápis do `meter_readings`, nikoli rádiově přijatý telegram.

## 3. Předpoklady a oprávnění

- Cílová databáze je produkční PostgreSQL na správném produkčním VPS. Před zápisem se ověří prostředí, název databáze a že nejde o historickou testovací DB.
- Runtime `.env` se načítá z `/docker-data/stacks/infrastructure-sjv`. Git checkout runtime `.env` neobsahuje.
- Databázová role je `sjv_bootstrap`. Přepínač `docker exec -u postgres` je uživatel operačního systému v kontejneru `sjv-postgresql`, nikoli databázová role `postgres`. Databázová role `postgres` se nepředpokládá.
- `sjv_bootstrap` je superuser image. Heslo se nevypisuje a do dokumentace nepatří.
- `sjv_provision` tento zápis neprovádí. Má `INSERT` jen na `devices` a `ingest_sources` a na `ingest_endpoints` jen `SELECT`.
- `sjv_collector` ruční odečet nezapisuje. Collector do `meter_readings` nezapisuje.
- `sjv_api` a webové API zůstávají **NEIMPLEMENTOVÁNO**. HTTP server v Compose provozu není.
- Funkce `public.sjv_meter_daily_close_meter(bigint, date, text)` aktualizuje denní hodnotu. Historický zápis ji volal v téže transakci jako vložení odečtu.

Administrační API `POST /admin/readings/manual` dokumentace architektury uvádí jako návrh ručního odečtu s důvodem. Při provedení odečtu 31. 12. 2026 implementace tohoto endpointu nalezena nebyla. Tento postup proto není implementované administrační API a endpoint se neuvádí jako aktivní.

## 4. Příprava a kontrola údajů měřidla

Před zápisem se ověří W-MBus ID, `meter_id`, instalace a čas odečtu. AES klíče se nečtou a nevypisují.

Kontrolní čtení, hodnoty nahradit údaji konkrétního měřidla:

```sql
SELECT
    m.id AS meter_id,
    m.wmbus_id,
    m.medium,
    m.unit,
    m.status,
    i.id AS installation_id,
    i.apartment_id,
    i.installed_at,
    i.removed_at
FROM public.meters AS m
LEFT JOIN public.meter_installations AS i
    ON i.meter_id = m.id
   AND i.removed_at IS NULL
WHERE m.id = 22
  AND m.wmbus_id = '04806798';
```

Očekávaný stav pro zápis kumulativního odečtu:

- právě jeden řádek `meters` se shodným `id` a `wmbus_id`;
- `meters.status = 'active'`;
- otevřená instalace s `removed_at IS NULL`;
- `apartment_id` odpovídá skutečnému umístění;
- `medium` a jednotka odpovídají měřené veličině. Pro objem vody se používá `unit = 'm3'` a `quantity = 'volume'`.

Čas odečtu je čas skutečného odečtu, ne čas zápisu do databáze. Historický zápis použil `2026-12-31 23:00:00+01` a `SET LOCAL TIME ZONE 'Europe/Prague'`. Denní hodnota se počítá podle kalendářního dne v `Europe/Prague`.

Musí být dohledatelný důvod ručního odečtu. Historický důvod: porucha rádiového přenosu měřidla.

`meter_source_assignments` vyžaduje `created_by` navázané na `users.id`. V době zásahu 31. 12. 2026 nebyl v produkční databázi žádný uživatel a tabulka neobsahovala žádná přiřazení. Ruční odečet byl přesto úspěšně uložen a denní hodnota přepočtena. Kvůli tomuto postupu se nevytváří falešný uživatel ani se nevymýšlí přiřazení zdroje. Cílový model dál vyžaduje právě jedno přiřazení streamu od první instalace; tato mezera zůstává otevřená.

## 5. Kontrola existence duplicitního odečtu

Před zápisem i před jakýmkoli opakováním se kontroluje unikátní `source_key`. Globální unikát je `UNIQUE (source_key)`.

```sql
SELECT
    r.id,
    r.meter_id,
    r.source_key,
    r.source_kind,
    r.primary_value,
    r.measured_at,
    p.transport,
    p.endpoint_code,
    p.ingest_source_id
FROM public.meter_readings AS r
LEFT JOIN public.reading_provenance AS p
    ON p.reading_id = r.id
WHERE r.source_key = 'manual:meter-22:2026-12-31T23:00:00+01:00';
```

Pokud řádek existuje, zápis se nespouští. Stejný `source_key` se znovu nevkládá.

Současně se kontroluje, zda už existuje endpoint a zdroj historického zápisu:

```sql
SELECT id, code, transport, status
FROM public.ingest_endpoints
WHERE code = 'manual-entry-sql';

SELECT id, code, kind, endpoint_id
FROM public.ingest_sources
WHERE code = 'manual-entry-sql';

SELECT id, code, kind
FROM public.source_streams
WHERE code = 'manual';
```

Historický příkaz předpokládá, že `ingest_endpoints.code = 'manual-entry-sql'` ještě neexistuje. Po úspěšném zápisu 31. 12. 2026 tento endpoint vznikl. Opakované spuštění téhož příkazu proto skončí výjimkou `Endpoint manual-entry-sql already exists; inspect before proceeding`. Před dalším ručním odečtem se stav endpointu a zdroje musí nejdřív přečíst. Tento dokument nový univerzální SQL příkaz pro další měřidla nevymýšlí.

Návrhový formát `source_key` v [database-design.md](database-design.md) uvádí `manual:<uuid>`. Historický zápis 31. 12. 2026 použil `manual:meter-22:2026-12-31T23:00:00+01:00`. Při dalším zápisu musí být `source_key` nový a unikátní.

## 6. Přesný příkaz pro zápis do databáze

Následující příkaz je referenční provozní postup. Byl použit na produkčním VPS v kontejneru `sjv-monitoring` a úspěšně dokončil transakci. Databáze potvrdila `COMMIT`.

Při opětovném použití musí administrátor změnit identifikaci měřidla, čas, hodnotu, důvod a `source_key`. Nesmí pouze znovu spustit historický příklad. Zápis odečtu, provenience a aktualizace denní hodnoty musí proběhnout v jedné transakci. Při jakékoliv chybě se transakce nesmí potvrdit. Příkaz používá `ON_ERROR_STOP=1`. `COMMIT` je až za kontrolními `SELECT`.

Při použití postupu pro jiný den je nutné změnit **všechny výskyty data odečtu** v SQL:

- `v_measured_at`;
- datum předané funkci `sjv_meter_daily_close_meter`;
- datum v kontrolním `SELECT` nad `meter_daily_values` uvnitř bloku `DO` i v následujícím kontrolním `SELECT` před `COMMIT`.

Denní datum musí odpovídat skutečnému dni odečtu v časové zóně `Europe/Prague`, nikoli dni spuštění SQL. Stejný den musí být ve všech uvedených výskytech.

Předběžné kontrolní dotazy na konkrétní měřidlo a `source_key` se musí změnit stejným způsobem. Historické hodnoty `meter_id = 22`, W-MBus ID `04806798` a `source_key = 'manual:meter-22:2026-12-31T23:00:00+01:00'` v částech 4 a 5 i v kontrolních `SELECT` tohoto příkazu platí jen pro doložený odečet z 31. 12. 2026.

Níže uvedený SQL příkaz zůstává přesně historickým doloženým příkladem. Tento dokument nový univerzální příkaz nevymýšlí a databázový model nemění.

Provozní pravidla zápisu:

- ruční odečet má `source_kind = 'manual'`;
- ruční odečet patří do `source_streams` se `kind = 'manual'`;
- kumulativní stav měřidla má `reading_kind = 'cumulative'`;
- `time_basis = 'manual'` a `time_source = 'manual'`;
- objem vody má `unit = 'm3'` a `quantity = 'volume'`;
- odečet se ukládá do `meter_readings`;
- provenience se ukládá do `reading_provenance`;
- denní hodnota se aktualizuje funkcí `sjv_meter_daily_close_meter`.

```bash
cd /docker-data/stacks/infrastructure-sjv

set -a
source .env
set +a

docker exec -i -u postgres sjv-postgresql \
  psql -X -v ON_ERROR_STOP=1 -U sjv_bootstrap -d "$PG_DB" <<'SQL'

BEGIN;

SET LOCAL TIME ZONE 'Europe/Prague';

DO $$
DECLARE
    v_meter_id bigint := 22;
    v_wmbus_id text := '04806798';
    v_measured_at timestamptz := TIMESTAMPTZ '2026-12-31 23:00:00+01';
    v_value numeric(18,6) := 46.615;

    v_source_stream_id bigint;
    v_endpoint_id bigint;
    v_ingest_source_id bigint;
    v_reading_id bigint;

    v_source_key text :=
        'manual:meter-22:2026-12-31T23:00:00+01:00';

    v_payload jsonb;
    v_content_hash bytea;
    v_daily_value numeric(18,6);
    v_daily_source_reading_id bigint;
BEGIN
    IF NOT EXISTS (
        SELECT 1
        FROM public.meters
        WHERE id = v_meter_id
          AND wmbus_id = v_wmbus_id
    ) THEN
        RAISE EXCEPTION
            'Meter mismatch: meter_id=%, wmbus_id=%',
            v_meter_id, v_wmbus_id;
    END IF;

    IF EXISTS (
        SELECT 1
        FROM public.meter_readings
        WHERE source_key = v_source_key
    ) THEN
        RAISE EXCEPTION
            'Reading already exists: %', v_source_key;
    END IF;

    SELECT id
    INTO v_source_stream_id
    FROM public.source_streams
    WHERE code = 'manual';

    IF v_source_stream_id IS NULL THEN
        INSERT INTO public.source_streams (
            code,
            kind,
            description
        )
        VALUES (
            'manual',
            'manual',
            'Manually entered meter readings'
        )
        RETURNING id INTO v_source_stream_id;
    END IF;

    IF EXISTS (
        SELECT 1
        FROM public.ingest_endpoints
        WHERE code = 'manual-entry-sql'
    ) THEN
        RAISE EXCEPTION
            'Endpoint manual-entry-sql already exists; inspect before proceeding';
    END IF;

    INSERT INTO public.ingest_endpoints (
        code,
        transport,
        status,
        description
    )
    VALUES (
        'manual-entry-sql',
        'platform_api',
        'planned',
        'One-time manual meter reading entered directly in SQL'
    )
    RETURNING id INTO v_endpoint_id;

    INSERT INTO public.ingest_sources (
        code,
        kind,
        endpoint_id
    )
    VALUES (
        'manual-entry-sql',
        'platform',
        v_endpoint_id
    )
    RETURNING id INTO v_ingest_source_id;

    v_payload := jsonb_build_object(
        'entry_method', 'manual',
        'reason', 'Ruční odečet z důvodu poruchy rádiového přenosu',
        'meter_wmbus_id', v_wmbus_id,
        'measured_at', v_measured_at,
        'primary_value', v_value,
        'unit', 'm3',
        'quantity', 'volume'
    );

    v_content_hash :=
        sha256(convert_to(v_payload::text, 'UTF8'));

    INSERT INTO public.meter_readings (
        meter_id,
        source_stream_id,
        source_key,
        source_kind,
        reading_kind,
        quality,
        measured_at,
        time_basis,
        time_source,
        primary_value,
        unit,
        quantity,
        values
    )
    VALUES (
        v_meter_id,
        v_source_stream_id,
        v_source_key,
        'manual',
        'cumulative',
        'valid',
        v_measured_at,
        'manual',
        'manual',
        v_value,
        'm3',
        'volume',
        v_payload
    )
    RETURNING id INTO v_reading_id;

    INSERT INTO public.reading_provenance (
        reading_id,
        ingest_source_id,
        message_id,
        msg_key_namespace,
        item_index,
        content_hash,
        transport,
        endpoint_code,
        first_server_received_at
    )
    VALUES (
        v_reading_id,
        v_ingest_source_id,
        v_source_key,
        'manual',
        0,
        v_content_hash,
        'manual',
        'manual-entry-sql',
        now()
    );

    PERFORM public.sjv_meter_daily_close_meter(
        v_meter_id,
        DATE '2026-12-31',
        'manual_reading'
    );

    SELECT value, source_reading_id
    INTO v_daily_value, v_daily_source_reading_id
    FROM public.meter_daily_values
    WHERE meter_id = v_meter_id
      AND day = DATE '2026-12-31';

    IF v_daily_value IS DISTINCT FROM v_value
       OR v_daily_source_reading_id IS DISTINCT FROM v_reading_id THEN
        RAISE EXCEPTION
            'Daily value verification failed: value=%, source_reading_id=%',
            v_daily_value, v_daily_source_reading_id;
    END IF;

    RAISE NOTICE
        'COMMIT CHECK OK: reading_id=%, daily_value=%, source_id=%',
        v_reading_id, v_daily_value, v_ingest_source_id;
END
$$;

SELECT
    r.id,
    r.meter_id,
    m.wmbus_id,
    r.primary_value,
    r.unit,
    r.quantity,
    r.measured_at,
    r.source_kind,
    r.quality,
    p.transport,
    p.endpoint_code
FROM public.meter_readings r
JOIN public.meters m ON m.id = r.meter_id
JOIN public.reading_provenance p ON p.reading_id = r.id
WHERE r.source_key =
    'manual:meter-22:2026-12-31T23:00:00+01:00';

SELECT
    meter_id,
    day,
    value,
    value_origin,
    source_reading_id,
    unit,
    quantity,
    computation_reason
FROM public.meter_daily_values
WHERE meter_id = 22
  AND day = DATE '2026-12-31';

COMMIT;

SQL
```

Historický endpoint `manual-entry-sql` vznikl s `transport = 'platform_api'` a `status = 'planned'`. Odpovídající `ingest_sources` má `kind = 'platform'`. Provenience samotného odečtu má `transport = 'manual'`. Stav `planned` není aktivní příjmový endpoint.

## 7. Kontrola výsledku po zápisu

Úspěšný výstup musí obsahovat:

- `COMMIT CHECK OK`;
- záznam v `meter_readings` se správným měřidlem, hodnotou, časem a `source_kind = manual`;
- záznam v `reading_provenance` s `transport = manual`;
- odpovídající řádek v `meter_daily_values`;
- `source_reading_id` odpovídající ID nového odečtu;
- potvrzení `COMMIT`.

Historický úspěšný výsledek denní hodnoty:

| Sloupec | Hodnota |
| --- | --- |
| `meter_id` | `22` |
| `day` | `2026-12-31` |
| `value` | `46.615000` |
| `value_origin` | `observed` |
| `source_reading_id` | `2` |
| `unit` | `m3` |
| `quantity` | `volume` |
| `computation_reason` | `manual_reading` |

Po zápisu se znovu přečtou tytéž tři kontroly: odečet podle `source_key`, provenience a denní hodnota. Samotný výpis `NOTICE` bez `COMMIT` úspěch nedokládá.

## 8. Chyby a řešení problémů

Při chybě se nesmí automaticky opakovat celý zápis. Nejprve se ověří, zda existuje odečet podle `source_key`, provenience a denní hodnota.

| Chyba | Význam | Postup |
| --- | --- | --- |
| `Meter mismatch` | `meter_id` a `wmbus_id` nepatří k témuž řádku `meters` | Zápis nespouštět. Identitu měřidla ověřit znovu |
| `Reading already exists` | `source_key` už v `meter_readings` je | Zápis nespouštět. Přečíst existující odečet, provenienci a denní hodnotu |
| `Endpoint manual-entry-sql already exists` | Historický endpoint už v databázi je | Příkaz znovu nespouštět. Stav `ingest_endpoints` a `ingest_sources` nejdřív přečíst |
| `Daily value verification failed` | Denní hodnota nebo `source_reading_id` neodpovídá novému odečtu | Transakce se nesmí potvrdit. Po rollbacku stav přečíst |
| Chybějící `COMMIT` nebo přerušený `psql` | Transakce se nemusela dokončit | Neopakovat naslepo. Ověřit `source_key`, provenienci a `meter_daily_values` |
| Neshoda instalace, bytu nebo času | Odečet by patřil k jinému umístění nebo dni | Zápis nespouštět, dokud údaje nesedí |

Částečný zápis se neopravuje `UPDATE` ani `DELETE` historického odečtu. `meter_readings` je chráněná triggerem: `UPDATE` smí měnit jen `receipt_count`, `capture_device_ids` a `superseded_at`. Hodnota, čas, měřidlo, druh, kvalita ani zdroj se nepřepisují.

## 9. Bezpečnostní a provozní upozornění

- Příkaz spouštět pouze na správném produkčním VPS, po ověření cílové databáze.
- `.env` načítat z runtime adresáře `/docker-data/stacks/infrastructure-sjv`.
- Používat DB roli `sjv_bootstrap`, nikoli předpokládanou DB roli `postgres`.
- Nikdy nevypisovat ani nevkládat AES klíče.
- Nikdy nepoužívat `UPDATE` nebo `DELETE` k přepsání historického odečtu.
- Původní rádiové odečty se zpětně neupravují ani nemažou.
- Každý ruční odečet musí mít dohledatelný důvod a přesný čas skutečného odečtu.
- Před zápisem ověřit identitu měřidla a jeho aktivní instalaci.
- Před opakováním příkazu vždy provést kontrolu duplicity.
- Hesla z `.env` se nevypisují.
- Tento postup nezakládá uživatele, nepřiřazuje `meter_source_assignments` a nespouští administrační API.
- Decode worker, ukládání rádiově dekódovaných odečtů a runtime zápis Sontex HCA zůstávají **NEIMPLEMENTOVÁNO**. Ruční odečet tyto části nenahrazuje.

## 10. Historický příklad skutečně provedeného odečtu z 31. 12. 2026

Dne 31. 12. 2026 byl na produkční databázi SJV ručně doplněn odečet vodoměru. Šlo o kumulativní ruční odečet, nikoli o rádiově přijatý telegram.

| Položka | Hodnota |
| --- | --- |
| W-MBus ID | `04806798` |
| `meter_id` | `22` |
| `apartment_id` | `8` |
| Medium | `hot_water` |
| Odečet | `46.615 m³` |
| Datum měření | `2026-12-31 23:00:00+01` |
| Důvod | Porucha rádiového přenosu měřidla |
| Reading ID | `2` |
| Ingest source ID | `5` |

Odečet byl úspěšně uložen do `meter_readings`, `reading_provenance` a `meter_daily_values`. Databáze potvrdila `COMMIT`.

Výsledná denní hodnota: `meter_id = 22`, `day = 2026-12-31`, `value = 46.615000`, `value_origin = observed`, `source_reading_id = 2`, `unit = m3`, `quantity = volume`, `computation_reason = manual_reading`.

Zápis byl proveden přímo SQL příkazem přes administrátorskou DB roli `sjv_bootstrap`. `POST /admin/readings/manual` tehdy implementovaný nebyl. `manual-entry-sql` byl vytvořen jako `ingest_endpoint` s `transport = platform_api` a `status = planned`. Odpovídající `ingest_source` má `kind = platform`. Provenience odečtu má `transport = manual`.

Tento historický příklad se nesmí znovu spustit beze změny. Další ruční odečet vyžaduje novou identifikaci měřidla, čas, hodnotu, důvod a `source_key` a předchozí kontrolu duplicity i existujícího endpointu `manual-entry-sql`.
