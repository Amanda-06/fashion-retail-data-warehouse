-- 07: tabel referensi (pemetaan) + data awal
CREATE TABLE IF NOT EXISTS ref.country_map (
    source_country text PRIMARY KEY,
    country_en     text NOT NULL
);
INSERT INTO ref.country_map VALUES
 ('中国','China'),('España','Spain'),('Deutschland','Germany'),
 ('United States','United States'),('United Kingdom','United Kingdom'),
 ('France','France'),('Portugal','Portugal')
ON CONFLICT DO NOTHING;

CREATE TABLE IF NOT EXISTS ref.city_map (
    source_country text NOT NULL,
    source_city    text NOT NULL,
    city_en        text NOT NULL,
    PRIMARY KEY (source_country, source_city)
);

CREATE TABLE IF NOT EXISTS ref.vendor_product_map (
    vendor_product_id text NOT NULL,
    category          text NOT NULL,
    sub_category      text NOT NULL,
    match_confidence  text NOT NULL CHECK (match_confidence IN ('high','approx')),
    PRIMARY KEY (vendor_product_id, category, sub_category)
);

INSERT INTO ref.vendor_product_map (vendor_product_id, category, sub_category, match_confidence) VALUES
 ('P001','Masculine','T-shirts and Polos','high'),
 ('P002','Masculine','Shirts','high'),
 ('P003','Masculine','T-shirts and Polos','high'),
 ('P004','Masculine','Sweaters and Sweatshirts','high'),
 ('P005','Masculine','Sweaters and Sweatshirts','high'),
 ('P006','Masculine','Pants and Jeans','high'),
 ('P007','Masculine','Pants and Jeans','approx'),
 ('P008','Masculine','Sportswear','approx'),
 ('P009','Masculine','Pants and Jeans','high'),
 ('P010','Masculine','Coats and Blazers','high'),
 ('P011','Masculine','Suits and Blazers','high'),
 ('P012','Masculine','Accessories','high'),
 ('P013','Masculine','Accessories','high'),
 ('P014','Masculine','Accessories','high'),
 ('P015','Feminine','T-shirts and Tops','high'),
 ('P016','Feminine','Shirts and Blouses','high'),
 ('P017','Feminine','T-shirts and Tops','approx'),
 ('P018','Feminine','Sweaters and Knitwear','approx'),
 ('P019','Feminine','Sweaters and Knitwear','approx'),
 ('P020','Feminine','Pants and Jeans','high'),
 ('P021','Feminine','Skirts and Shorts','high'),
 ('P022','Feminine','Sportswear','approx'),
 ('P023','Feminine','Pants and Jeans','high'),
 ('P024','Feminine','Coats and Blazers','high'),
 ('P025','Feminine','Coats and Blazers','high'),
 ('P026','Feminine','Sweaters and Knitwear','high'),
 ('P027','Feminine','Shirts and Blouses','high'),
 ('P028','Feminine','Sportswear','approx'),
 ('P029','Feminine','Skirts and Shorts','high'),
 ('P030','Feminine','Dresses and Jumpsuits','high'),
 ('P031','Feminine','Coats and Blazers','high'),
 ('P032','Feminine','Accessories','high'),
 ('P033','Feminine','Accessories','high'),
 ('P034','Feminine','Accessories','high'),
 ('P035','Feminine','Accessories','approx'),
 ('P036','Masculine','Accessories','high'),('P036','Feminine','Accessories','high'),
 ('P037','Masculine','Accessories','high'),('P037','Feminine','Accessories','high'),
 ('P038','Masculine','Accessories','high'),('P038','Feminine','Accessories','high'),
 ('P039','Masculine','Accessories','high'),('P039','Feminine','Accessories','high'),
 ('P040','Masculine','Accessories','high'),('P040','Feminine','Accessories','high')
ON CONFLICT DO NOTHING;
