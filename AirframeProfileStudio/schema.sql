-- ============================================================================
-- AIRFRAME PROFILE STUDIO (MSFS 2024 / SimBrief 1:1)
-- SQLite 3 Relational Schema - Airline SOPs, Cabin LOPA & Real Airframe Fleet
-- ============================================================================

PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS airlines (
    icao                    TEXT PRIMARY KEY,
    iata                    TEXT NOT NULL DEFAULT '',
    name                    TEXT NOT NULL,
    callsign                TEXT NOT NULL DEFAULT '',
    default_fuel_factor     TEXT NOT NULL DEFAULT 'P00',
    standard_pax_weight_kg  INTEGER NOT NULL DEFAULT 84,
    standard_bag_weight_kg  INTEGER NOT NULL DEFAULT 16,
    contingency_rule        TEXT NOT NULL DEFAULT '5% or 05 Minutes',
    reserve_rule            TEXT NOT NULL DEFAULT '30 Minutes'
);

CREATE TABLE IF NOT EXISTS aircraft_types (
    icao_type               TEXT PRIMARY KEY,
    manufacturer            TEXT NOT NULL,
    model_name              TEXT NOT NULL,
    category                TEXT NOT NULL DEFAULT 'Airliner',
    default_engines         TEXT NOT NULL,
    default_empty_weight_kg INTEGER NOT NULL,
    default_mzfw_kg         INTEGER NOT NULL,
    default_mtow_kg         INTEGER NOT NULL,
    default_mlw_kg          INTEGER NOT NULL,
    max_fuel_kg             INTEGER NOT NULL,
    max_cargo_kg            INTEGER NOT NULL DEFAULT 0,
    ceiling_ft              INTEGER NOT NULL DEFAULT 39800,
    equipment_code          TEXT NOT NULL DEFAULT 'SDE3FGHIRWY/LB1',
    pbn_capability          TEXT NOT NULL DEFAULT 'A1B1C1D1O1S1'
);

CREATE TABLE IF NOT EXISTS cabin_configs (
    config_id               TEXT PRIMARY KEY,
    airline_icao            TEXT NOT NULL,
    icao_type               TEXT NOT NULL,
    layout_code             TEXT NOT NULL,
    first_seats             INTEGER NOT NULL DEFAULT 0,
    business_seats          INTEGER NOT NULL DEFAULT 0,
    premium_seats           INTEGER NOT NULL DEFAULT 0,
    economy_seats           INTEGER NOT NULL DEFAULT 0,
    max_pax                 INTEGER NOT NULL,
    adjusted_oew_kg         INTEGER,
    cabin_description       TEXT NOT NULL DEFAULT '',
    FOREIGN KEY (airline_icao) REFERENCES airlines(icao) ON UPDATE CASCADE ON DELETE CASCADE,
    FOREIGN KEY (icao_type)    REFERENCES aircraft_types(icao_type) ON UPDATE CASCADE ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS airframes (
    registration            TEXT PRIMARY KEY,
    airline_icao            TEXT NOT NULL,
    icao_type               TEXT NOT NULL,
    config_id               TEXT,
    fin_number              TEXT NOT NULL DEFAULT '',
    selcal_code             TEXT NOT NULL DEFAULT '',
    hex_code                TEXT NOT NULL DEFAULT '',
    msn                     TEXT NOT NULL DEFAULT '',
    engine_type             TEXT NOT NULL DEFAULT '',
    wingtip_device          TEXT NOT NULL DEFAULT 'SL',
    custom_oew_kg           INTEGER,
    custom_mzfw_kg          INTEGER,
    custom_mtow_kg          INTEGER,
    custom_mlw_kg           INTEGER,
    fuel_factor_override    TEXT,
    airframe_name_comment   TEXT NOT NULL DEFAULT '',
    is_curated              INTEGER NOT NULL DEFAULT 1,
    is_installed            INTEGER NOT NULL DEFAULT 0,
    msfs_title              TEXT NOT NULL DEFAULT '',
    msfs_package            TEXT NOT NULL DEFAULT '',
    msfs_cfg_path           TEXT NOT NULL DEFAULT '',
    last_scanned_at         TEXT,
    FOREIGN KEY (airline_icao) REFERENCES airlines(icao) ON UPDATE CASCADE,
    FOREIGN KEY (icao_type)    REFERENCES aircraft_types(icao_type) ON UPDATE CASCADE,
    FOREIGN KEY (config_id)    REFERENCES cabin_configs(config_id) ON UPDATE CASCADE ON DELETE SET NULL
);

CREATE INDEX IF NOT EXISTS idx_airframes_airline ON airframes(airline_icao);
CREATE INDEX IF NOT EXISTS idx_airframes_type    ON airframes(icao_type);
CREATE INDEX IF NOT EXISTS idx_airframes_install ON airframes(is_installed);

-- ============================================================================
-- SEED DATA: AIRLINES, AIRCRAFT TYPES, CABIN LOPA & REAL-WORLD AIRFRAMES
-- ============================================================================

INSERT OR IGNORE INTO airlines (icao, iata, name, callsign, default_fuel_factor, standard_pax_weight_kg, standard_bag_weight_kg, contingency_rule, reserve_rule) VALUES
('AFR', 'AF', 'Air France',                   'AIRFRANS',     'P02', 84, 16, '3% or 20 Minutes', '30 Minutes'),
('CCM', 'XK', 'Air Corsica',                  'CORSICA',      'P01', 84, 15, '5% or 05 Minutes', '30 Minutes'),
('TRA', 'HV', 'Transavia Netherlands',        'TRANSAVIA',    'P01', 83, 15, '5% or 05 Minutes', '30 Minutes'),
('TVF', 'TO', 'Transavia France',             'FRANCE SOLEIL','P01', 83, 15, '5% or 05 Minutes', '30 Minutes'),
('SWR', 'LX', 'SWISS International Air Lines','SWISS',        'P01', 84, 16, '5% or 05 Minutes', '30 Minutes'),
('BEL', 'SN', 'Brussels Airlines',            'BEE-LINE',     'P02', 84, 16, '5% or 05 Minutes', '30 Minutes'),
('AAL', 'AA', 'American Airlines',            'AMERICAN',     'P02', 86, 18, '15 Minutes',       '45 Minutes'),
('UAE', 'EK', 'Emirates',                     'EMIRATES',     'P01', 85, 20, '5% or 05 Minutes', '30 Minutes'),
('SAS', 'SK', 'Scandinavian Airlines',        'SCANDINAVIAN', 'P01', 84, 16, '5% or 05 Minutes', '30 Minutes'),
('BAW', 'BA', 'British Airways',              'SPEEDBIRD',    'P02', 84, 16, '5% or 05 Minutes', '30 Minutes'),
('DLH', 'LH', 'Lufthansa',                    'LUFTHANSA',    'P01', 84, 16, '5% or 05 Minutes', '30 Minutes'),
('KLM', 'KL', 'KLM Royal Dutch Airlines',     'KLM',          'P01', 84, 16, '5% or 05 Minutes', '30 Minutes'),
('EZY', 'U2', 'easyJet',                      'EASY',         'P00', 83, 13, '5% or 05 Minutes', '30 Minutes'),
('RYR', 'FR', 'Ryanair',                      'RYANAIR',      'P00', 83, 12, '5% or 05 Minutes', '30 Minutes'),
('TFL', 'OR', 'TUI fly Netherlands',          'ORANGE',       'P02', 83, 16, '5% or 05 Minutes', '30 Minutes'),
('GXA', 'G6', 'Global Crossing Airlines',     'GEMINI',       'P03', 86, 18, '15 Minutes',       '45 Minutes'),
('UAL', 'UA', 'United Airlines',              'UNITED',       'P02', 86, 18, '15 Minutes',       '45 Minutes'),
('PVT', 'XX', 'Corporate / Business Jet',     'EXECJET',      'P00', 85, 15, '5% or 05 Minutes', '30 Minutes');

INSERT OR IGNORE INTO aircraft_types (icao_type, manufacturer, model_name, category, default_engines, default_empty_weight_kg, default_mzfw_kg, default_mtow_kg, default_mlw_kg, max_fuel_kg, max_cargo_kg, ceiling_ft) VALUES
('BCS3', 'Airbus',     'A220-300 (BD-500-1A11)', 'Airliner',     'PW1524G-3',        37080, 55790, 69850, 58740, 17726, 6500,  41000),
('A319', 'Airbus',     'A319-111 / A319-132',    'Airliner',     'CFM56-5B5/P',      40800, 58500, 70000, 62500, 18728, 6800,  39800),
('A320', 'Airbus',     'A320-214 / A320-232',    'Airliner',     'CFM56-5B4/P',      42600, 62500, 77000, 66000, 19040, 9435,  39800),
('A20N', 'Airbus',     'A320-251N / A320-271N',  'Airliner',     'CFM LEAP-1A26',    44300, 64300, 79000, 67400, 21005, 9435,  39800),
('A321', 'Airbus',     'A321-211 / A321-231',    'Airliner',     'CFM56-5B3/P',      48500, 73800, 93500, 77800, 23700, 13490, 39800),
('A21N', 'Airbus',     'A321-252NX / A321-271NX','Airliner',     'CFM LEAP-1A30',    50100, 75600, 97000, 79200, 26020, 13490, 39800),
('A359', 'Airbus',     'A350-941',               'Airliner',     'RR Trent XWB-84', 142400,195700,280000,207000,110500, 36000, 43100),
('A35K', 'Airbus',     'A350-1041',              'Airliner',     'RR Trent XWB-97', 155000,223000,316000,236000,124650, 44000, 41450),
('B738', 'Boeing',     '737-800',                'Airliner',     'CFM56-7B26',       41413, 62731, 79015, 66360, 20894, 10200, 41000),
('B77W', 'Boeing',     '777-300ER',              'Airliner',     'GE90-115B',       167829,237682,351534,251290,145538, 45000, 43100),
('B78X', 'Boeing',     '787-10 Dreamliner',      'Airliner',     'GEnx-1B76',       135500,192776,254011,201848,101456, 38000, 41100),
('CRJ7', 'Bombardier', 'CRJ-700ER',              'Airliner',     'CF34-8C5B1',       20069, 28259, 34019, 30390, 8888,  3500,  41000),
('CRJ9', 'Bombardier', 'CRJ-900LR',              'Airliner',     'CF34-8C5',         21845, 32432, 38329, 34065, 8888,  4200,  41000),
('C700', 'Cessna',     'Citation Longitude',     'Business Jet', 'HTF7700L',         10795, 13381, 17917, 15195, 6595,  700,   45000);

INSERT OR IGNORE INTO cabin_configs (config_id, airline_icao, icao_type, layout_code, first_seats, business_seats, premium_seats, economy_seats, max_pax, adjusted_oew_kg, cabin_description) VALUES
('AFR_BCS3_C12Y136',     'AFR', 'BCS3', 'C12Y136',     0, 12,  0, 136, 148, 37150, 'Smart & Beyond Medium-Haul Cabin (148 Collins Seats)'),
('SWR_BCS3_C20Y125',     'SWR', 'BCS3', 'C20Y125',     0, 20,  0, 125, 145, 37120, 'SWISS ZIM FliteLite Cabin (145 Seats)'),
('AFR_A320_C12Y162',     'AFR', 'A320', 'C12Y162',     0, 12,  0, 162, 174, 42580, 'Europe Smart & Beyond Leather Cabin (174 Seats)'),
('AFR_A320_Y178',        'AFR', 'A320', 'Y178',        0,  0,  0, 178, 178, 42150, 'Domestic La Navette High-Density Cabin (178 Seats)'),
('CCM_A320_Y180',        'CCM', 'A320', 'Y180',        0,  0,  0, 180, 180, 42100, 'Air Corsica Single-Class Cabin (180 Recaro SL3510 Seats)'),
('BEL_A320_C12Y168',     'BEL', 'A320', 'C12Y168',     0, 12,  0, 168, 180, 42400, 'Brussels Airlines Euro-Business Cabin (180 Seats)'),
('GXA_A320_Y180',        'GXA', 'A320', 'Y180',        0,  0,  0, 180, 180, 42350, 'ACMI Charter TUI fly / GlobalX Cabin (180 Seats)'),
('AAL_A321_F20Y170',     'AAL', 'A321', 'F20Y170',    20,  0,  0, 170, 190, 48720, 'American Airlines Oasis Cabin (20F + 47 MCE + 123Y)'),
('SWR_A321_C32Y168',     'SWR', 'A321', 'C32Y168',     0, 32,  0, 168, 200, 48550, 'SWISS Europe Convertible Cabin (200 Standard Seats)'),
('TRA_A21N_Y232',        'TRA', 'A21N', 'Y232',        0,  0,  0, 232, 232, 50250, 'Transavia Airspace High-Density Cabin (232 Seats)'),
('AFR_A359_C34W24Y266',  'AFR', 'A359', 'C34W24Y266',  0, 34, 24, 266, 324,142600, 'Long-Haul Optima Cabin (34J + 24W + 266Y)'),
('AFR_A359_C48W32Y212',  'AFR', 'A359', 'C48W32Y212',  0, 48, 32, 212, 292,143800, 'New Business Suites Cabin (48J + 32W + 212Y)'),
('SAS_A359_C40W32Y228',  'SAS', 'A359', 'C40W32Y228',  0, 40, 32, 228, 300,142500, 'SAS Long-Haul Cabin (40J + 32W + 228Y)'),
('UAE_A359_C32W21Y259',  'UAE', 'A359', 'C32W21Y259',  0, 32, 21, 259, 312,143200, 'Emirates Next-Gen Cabin (32J + 21W + 259Y)'),
('BAW_A20N_C24Y144',     'BAW', 'A20N', 'C24Y144',     0, 24,  0, 144, 168, 44350, 'British Airways Club Europe Cabin (168 Seats)'),
('DLH_A20N_C20Y150',     'DLH', 'A20N', 'C20Y150',     0, 20,  0, 150, 170, 44320, 'Lufthansa Geven Essenza Cabin (170 Seats)'),
('KLM_B78X_C38W28Y278',  'KLM', 'B78X', 'C38W28Y278',  0, 38, 28, 278, 344,135800, 'World Business Class + Premium Comfort (344 Seats)'),
('UAL_B78X_C44W21Y253',  'UAL', 'B78X', 'C44W21Y253',  0, 44, 21, 253, 318,136100, 'United Polaris + Premium Plus Cabin (318 Seats)'),
('PVT_C700_F8',          'PVT', 'C700', 'F8',          8,  0,  0,   0,   8, 10820, 'Executive Double Club VIP Layout (8 Passengers)');

INSERT OR IGNORE INTO airframes (
    registration, airline_icao, icao_type, config_id,
    fin_number, selcal_code, hex_code, msn, engine_type, wingtip_device,
    custom_oew_kg, custom_mzfw_kg, custom_mtow_kg, custom_mlw_kg,
    fuel_factor_override, airframe_name_comment
) VALUES
-- === AIR FRANCE A220-300 (Synaptic / iniBuilds) ===
('F-HZUA', 'AFR', 'BCS3', 'AFR_BCS3_C12Y136', 'ZUA', 'BP-FR', '39D300', '55134', 'PW1524G-3', 'SL', 37150, 55790, 69850, 58740, 'P00', 'Le Bourget'),
('F-HZUB', 'AFR', 'BCS3', 'AFR_BCS3_C12Y136', 'ZUB', 'CD-LR', '39D301', '55139', 'PW1524G-3', 'SL', 37150, 55790, 69850, 58740, 'P00', 'Lesparre-Medoc'),
('F-HZUF', 'AFR', 'BCS3', 'AFR_BCS3_C12Y136', 'ZUF', 'CH-JS', '39D305', '55153', 'PW1524G-3', 'SL', 37150, 55790, 69850, 58740, 'P00', 'Giverny'),
('F-HZUT', 'AFR', 'BCS3', 'AFR_BCS3_C12Y136', 'ZUT', 'EF-KM', '39D313', '55209', 'PW1524G-3', 'SL', 37140, 55790, 69850, 58740, 'P00', 'Saint-Jean-de-Luz'),
('F-HPNM', 'AFR', 'BCS3', 'AFR_BCS3_C12Y136', 'PNM', 'GK-QS', '39BEB6', '55298', 'PW1524G-3', 'SL', 37120, 55790, 69850, 58740, 'P00', 'Chateau-Thierry'),
('F-HPNO', 'AFR', 'BCS3', 'AFR_BCS3_C12Y136', 'PNO', 'GL-RT', '39BEB8', '55306', 'PW1524G-3', 'SL', 37120, 55790, 69850, 58740, 'P00', 'Arles'),
('F-HOZC', 'AFR', 'BCS3', 'AFR_BCS3_C12Y136', 'OZC', 'HJ-MP', '39BC72', '55351', 'PW1524G-3', 'SL', 37100, 55790, 69850, 58740, 'M01', 'Enghien-les-Bains'),
('F-HOZH', 'AFR', 'BCS3', 'AFR_BCS3_C12Y136', 'OZH', 'HK-NQ', '39BC77', '55372', 'PW1524G-3', 'SL', 37100, 55790, 69850, 58740, 'M01', 'Menthon-Saint-Bernard'),

-- === SWISS A220-300 (Synaptic / iniBuilds) ===
('HB-JCO', 'SWR', 'BCS3', 'SWR_BCS3_C20Y125', 'JCO', 'FH-LP', '4B1902', '55033', 'PW1524G-3', 'SL', 37120, 55790, 69850, 58740, 'P01', 'Bellinzona'),

-- === AIR FRANCE A320-214 (Fenix A320 CFM WF & SL) ===
('F-GKXS', 'AFR', 'A320', 'AFR_A320_C12Y162', '218', 'BJ-GQ', '392AF2', '3825',  'CFM56-5B4/P', 'WF', 44029, 61000, 73500, 64500, 'P00', 'WTF'),
('F-GKXZ', 'AFR', 'A320', 'AFR_A320_C12Y162', '225', 'DS-HL', '392AF9', '3930',  'CFM56-5B4/P', 'WF', 42420, 62500, 77000, 66000, 'P03', 'WTF'),
('F-HBND', 'AFR', 'A320', 'AFR_A320_Y178',    '233', 'FQ-JM', '3985A3', '4604',  'CFM56-5B4/P', 'WF', 42150, 61000, 73500, 64500, 'P02', 'La Navette Domestic'),
('F-HEPC', 'AFR', 'A320', 'AFR_A320_C12Y162', '302', 'CP-RS', '3991E2', '5340',  'CFM56-5B4/P', 'WF', 42510, 62500, 77000, 66000, 'P02', 'Europe Smart & Beyond'),
('F-HEPI', 'AFR', 'A320', 'AFR_A320_C12Y162', '308', 'KM-AG', '3991E8', '6201',  'CFM56-5B4/P', 'SL', 42600, 62500, 78000, 66000, 'P01', 'Sharklets'),

-- === AIR CORSICA A320-214 (Fenix A320 CFM) ===
('F-HBEV', 'CCM', 'A320', 'CCM_A320_Y180',    'BEV', 'HA-LI', '39848B', '7259',  'CFM56-5B4/3', 'SL', 42100, 62500, 77000, 66000, 'P02', 'Air Corsica Paoli'),
('F-HBSA', 'CCM', 'A320', 'CCM_A320_Y180',    'BSA', 'GP-FM', '398640', '4170',  'CFM56-5B4/P', 'WF', 42080, 62500, 77000, 66000, 'P03', 'Air Corsica Ajaccio'),

-- === BRUSSELS AIRLINES & TUI FLY / GLOBALX A320 ===
('OO-SNL', 'BEL', 'A320', 'BEL_A320_C12Y168', 'SNL', 'KS-BP', '44CEAC', '4273',  'CFM56-5B4/P', 'WF', 42400, 62500, 77000, 66000, 'P02', 'Brussels Airlines'),
('N279GX', 'TFL', 'A320', 'GXA_A320_Y180',    '279', 'DJ-HM', 'A2C87F', '2695',  'CFM56-5B4/P', 'WF', 42350, 62500, 77000, 66000, 'P03', 'TUI fly Netherlands (GlobalX Lease)'),

-- === AMERICAN AIRLINES & SWISS A321 ===
('N509AY', 'AAL', 'A321', 'AAL_A321_F20Y170', '509', 'BH-KS', 'A65C2E', '3714',  'IAE V2533-A5', 'WF', 48720, 73800, 93500, 77800, 'P03', 'IAE WTF'),
('N578UW', 'AAL', 'A321', 'AAL_A321_F20Y170', '578', 'EK-FQ', 'A76E21', '5978',  'IAE V2533-A5', 'SL', 48780, 73800, 93500, 77800, 'P02', 'IAE Sharklets'),
('N580UW', 'AAL', 'A321', 'AAL_A321_F20Y170', '580', 'EL-GR', 'A7758F', '6022',  'IAE V2533-A5', 'SL', 48780, 73800, 93500, 77800, 'P02', 'IAE Sharklets'),
('HB-IOO', 'SWR', 'A321', 'SWR_A321_C32Y168', 'IOO', 'CH-LP', '4B161E', '5359',  'CFM56-5B3/3',  'SL', 48550, 73800, 93500, 77800, 'P02', 'SWISS Neuchatel'),

-- === TRANSAVIA A321-252NX NEO (FSLabs A321neo LEAP) ===
('PH-YHA', 'TRA', 'A21N', 'TRA_A21N_Y232',    'YHA', 'LP-CR', '4866E0', '11583', 'CFM LEAP-1A30', 'SL', 50250, 75600, 97000, 79200, 'M01', 'A321-252NX Transavia'),
('PH-YHB', 'TRA', 'A21N', 'TRA_A21N_Y232',    'YHB', 'LQ-DS', '4866E1', '11702', 'CFM LEAP-1A30', 'SL', 50250, 75600, 97000, 79200, 'M01', 'A321-252NX Transavia'),

-- === AIR FRANCE, SAS & EMIRATES A350-941 (iniBuilds A350) ===
('F-HTYA', 'AFR', 'A359', 'AFR_A359_C34W24Y266', 'TYA', 'AF-KL', '39CF00', '344', 'RR Trent XWB-84', 'SL', 142600, 195700, 280000, 207000, 'P01', 'Toulouse'),
('F-HTYR', 'AFR', 'A359', 'AFR_A359_C34W24Y266', 'TYR', 'BM-PQ', '39CF11', '568', 'RR Trent XWB-84', 'SL', 142500, 195700, 280000, 207000, 'P00', 'Biscarrosse'),
('F-HUVG', 'AFR', 'A359', 'AFR_A359_C48W32Y212', 'UVG', 'DE-RS', '39D2A6', '659', 'RR Trent XWB-84', 'SL', 143800, 195700, 280000, 207000, 'M01', 'Valence (48J Suites)'),
('SE-RSA', 'SAS', 'A359', 'SAS_A359_C40W32Y228', 'RSA', 'DK-LM', '4AB461', '358', 'RR Trent XWB-84', 'SL', 142500, 195700, 275000, 207000, 'P01', 'Ingegerd Viking'),
('A6-EXA', 'UAE', 'A359', 'UAE_A359_C32W21Y259', 'EXA', 'PQ-RS', '896660', '684', 'RR Trent XWB-84', 'SL', 143200, 195700, 280000, 207000, 'P00', 'Emirates Next-Gen Cabin'),
('A6-EXB', 'UAE', 'A359', 'UAE_A359_C32W21Y259', 'EXB', 'PR-ST', '896661', '691', 'RR Trent XWB-84', 'SL', 143200, 195700, 280000, 207000, 'P00', 'Emirates Next-Gen Cabin'),
('A6-EXC', 'UAE', 'A359', 'UAE_A359_C32W21Y259', 'EXC', 'PS-TU', '896662', '702', 'RR Trent XWB-84', 'SL', 143200, 195700, 280000, 207000, 'P00', 'Emirates Next-Gen Cabin'),
('A6-EXD', 'UAE', 'A359', 'UAE_A359_C32W21Y259', 'EXD', 'PT-UV', '896663', '710', 'RR Trent XWB-84', 'SL', 143200, 195700, 280000, 207000, 'P00', 'Emirates Next-Gen Cabin'),

-- === BOEING 787-10 & OTHER REFERENCES ===
('PH-BKA', 'KLM', 'B78X', 'KLM_B78X_C38W28Y278', 'BKA', 'KL-AB', '485A80', '42485','GEnx-1B76',      'SL', 135800, 192776, 254011, 201848, 'P01', 'Oranjebloesem'),
('N12003', 'UAL', 'B78X', 'UAL_B78X_C44W21Y253', '1003','UA-CD', 'A0526B', '40936','GEnx-1B76',      'SL', 136100, 192776, 254011, 201848, 'P01', 'United Polaris'),
('G-TTNA', 'BAW', 'A20N', 'BAW_A20N_C24Y144',    'TNA', 'BA-EF', '4074B6', '8102', 'CFM LEAP-1A26',  'SL', 44350,  64300,  79000,  67400,  'P01', 'British Airways Heathrow'),
('D-AINA', 'DLH', 'A20N', 'DLH_A20N_C20Y150',    'INA', 'LH-GH', '3C65C1', '6801', 'PW1127G-JM',     'SL', 44320,  64300,  79000,  67400,  'P01', 'Bad Kissingen');
