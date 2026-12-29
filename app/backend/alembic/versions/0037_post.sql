-- 0037: first historical installation may leave initial_value undocumented.
-- NULL means the original mounted reading is not documented. Numeric zero
-- remains a valid documented counter state. The replacement integrity trigger
-- still rejects NULL final_value on the old installation and NULL
-- initial_value on the new installation.

ALTER TABLE public.meter_installations
    ALTER COLUMN initial_value DROP NOT NULL;

RESET ROLE;
