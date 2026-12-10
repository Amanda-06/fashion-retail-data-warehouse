-- Fungsi bantu "coba ubah tipe": hasilnya NULL jika tidak valid (bukan error), supaya baris buruk bisa
-- ditangkap quality gate. Format tanggal eksplisit, tidak menebak.
CREATE OR REPLACE FUNCTION ops.try_numeric(x text, max_abs numeric DEFAULT 1e12) RETURNS numeric
LANGUAGE sql IMMUTABLE AS $$
  SELECT CASE WHEN btrim(x) ~ '^-?[0-9]+(\.[0-9]+)?$' AND abs(btrim(x)::numeric) < max_abs
              THEN btrim(x)::numeric END
$$;

CREATE OR REPLACE FUNCTION ops.try_int(x text, lo bigint DEFAULT -2147483648, hi bigint DEFAULT 2147483647)
RETURNS bigint LANGUAGE sql IMMUTABLE AS $$
  SELECT CASE WHEN btrim(x) ~ '^-?[0-9]{1,18}(\.0+)?$'
              AND btrim(x)::numeric BETWEEN lo AND hi
              THEN btrim(x)::numeric::bigint END
$$;

-- tanggal dd/mm/yyyy atau yyyy-mm-dd
CREATE OR REPLACE FUNCTION ops.try_date(x text) RETURNS date
LANGUAGE plpgsql IMMUTABLE AS $$
DECLARE v date;
BEGIN
  x := btrim(x);
  IF x ~ '^[0-9]{2}/[0-9]{2}/[0-9]{4}$' THEN
    v := to_date(x, 'DD/MM/YYYY');
    IF to_char(v, 'DD/MM/YYYY') <> x THEN RETURN NULL; END IF;   -- tolak 31/02 dst
  ELSIF x ~ '^[0-9]{4}-[0-9]{2}-[0-9]{2}$' THEN
    v := to_date(x, 'YYYY-MM-DD');
    IF to_char(v, 'YYYY-MM-DD') <> x THEN RETURN NULL; END IF;
  ELSE
    RETURN NULL;
  END IF;
  RETURN v;
EXCEPTION WHEN others THEN RETURN NULL;
END $$;

-- waktu transaksi: dd/mm/yyyy hh:mi[:ss] atau yyyy-mm-dd hh:mi[:ss]
CREATE OR REPLACE FUNCTION ops.try_ts(x text) RETURNS timestamp
LANGUAGE plpgsql IMMUTABLE AS $$
DECLARE d date; t text; h int; m int; s int := 0;
BEGIN
  x := btrim(x);
  IF x ~ '^[0-9]{2}/[0-9]{2}/[0-9]{4} [0-9]{1,2}:[0-9]{2}(:[0-9]{2})?$' THEN
    d := ops.try_date(substr(x, 1, 10));
  ELSIF x ~ '^[0-9]{4}-[0-9]{2}-[0-9]{2}[ T][0-9]{1,2}:[0-9]{2}(:[0-9]{2})?$' THEN
    d := ops.try_date(substr(x, 1, 10));
  ELSE
    RETURN NULL;
  END IF;
  IF d IS NULL THEN RETURN NULL; END IF;
  t := substr(x, 12);
  h := split_part(t, ':', 1)::int; m := split_part(t, ':', 2)::int;
  IF split_part(t, ':', 3) <> '' THEN s := split_part(t, ':', 3)::int; END IF;
  IF h > 23 OR m > 59 OR s > 59 THEN RETURN NULL; END IF;
  RETURN d::timestamp + make_interval(hours => h, mins => m, secs => s);
EXCEPTION WHEN others THEN RETURN NULL;
END $$;
