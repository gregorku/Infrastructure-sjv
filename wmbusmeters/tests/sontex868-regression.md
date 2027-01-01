# Regresní kontroly driveru sontex868

Tento soubor připravuje regresní kontroly. Tento zápis testy nespouštěl. AES klíče zde nejsou.

Spouštěč upstream testů driveru je součástí pozdějšího `build-wmbusmeters.sh`. Samostatný `test-wmbusmeters.sh` zůstává kontrolou image. Ani jeden z těchto běhů teď neproběhl.

## Veřejný upstream telegram

Zdroj: test v `wmbusmeters/drivers/sontex868.xmq`. Telegram je `NOKEY`.

Očekávání:

- `id` = `27282728`
- `current_consumption_hca` = `119`
- `consumption_at_set_date_hca` = `102`
- `set_date` = `01.07.`
- `base_hca` = `0` a všech 17 historických HCA = `0`
- data historie `2019-06-01` až `2020-10-01`
- `units_factor_kc_counter` = `1`
- `units_factor_kq_counter` = `1`
- `fraud_duration_counter` = `0`
- `last_fraud_date` = `2000-01-01`
- `fraud_counter_counter` = `0`
- `commissioning_date` = `2020-10-31`
- `software_version` = `010301`
- `error_flags_counter` = `0`
- `parameter_state_counter` = `2220`

Nulové historické hodnoty a nulové servisní čítače zůstávají platné údaje.

## Odvozený Set day `01.01.`

Druhý test v driveru mění ve veřejném telegramu jen bajty Set day `E1 F7` na `E1 F1`. Není to SJV vzorek.

Očekávání:

- `set_date` = `01.01.`
- `set_day_counter` = `1`
- `set_month_counter` = `1`
- `set_year_code_counter` = `127`
- výstup nesmí obsahovat `2127-01-01`
- identita `27282728` zůstává
- historie a její data se nemění

## Skutečné telegramy SJV `21771942`

Porovnání 31. 12. 2026 a 1. 1. 2027, `meter_id = 75`:

| Pole | 31. 12. 2026 | 1. 1. 2027 |
| --- | ---: | ---: |
| `current_consumption_hca` | 221 | 0 |
| `consumption_at_set_date_hca` | 176 | 221 |
| `base_hca` | 106 | 106 |
| `history_17_hca` | 188 | 221 |

Ověřený význam:

- roční reset aktuálního HCA `221` → `0`
- převzetí `221` do `consumption_at_set_date_hca`
- posun měsíční historie, `history_17_hca` převzalo předchozí aktuální hodnotu `221`
- nula po resetu je platný údaj

Bajty telegramů ID `3082` a `7447` v repozitáři nejsou. Tento soubor je nevymýšlí a neobsahuje AES klíč. Opakovatelné hex fixtures těchto dvou telegramů proto zatím nejsou.

Oba telegramy při tehdejším dekódování hlásily `telegram only partially decoded (78 of 101 bytes)`. Příčina je popsaná v [docs/wmbusmeters-sontex.md](../../docs/wmbusmeters-sontex.md).

## Neúplný nebo neplatný telegram

Upstream `tests/testit.sh` očekává úspěšný JSON a úspěšný `--format=fields`. Neúplný nebo neplatný telegram do tohoto spouštěče nepatří, protože by sestavení image zastavil.

Očekávané chování při pozdější samostatné kontrole:

- zkrácený rámec se nesmí vydávat za úplný HCA odečet
- rámec s chybnou délkou nebo poškozenými záznamy se nesmí doplnit vymyšlenými HCA hodnotami
- chybějící pole nesmí být nahrazeno nulou
- nula v platném záznamu zůstává nula

Konkrétní chybový JSON tohoto zápisu neověřoval.
