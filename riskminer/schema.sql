-- Risk Miner: model danych (opis zadania pkt 5 „Model danych” i „Identyfikowalność”).
-- Każdy rekord merytoryczny ma source_id. Każdy wniosek ma status przeglądu eksperta.

CREATE TABLE IF NOT EXISTS source (
  id INTEGER PRIMARY KEY,
  kind TEXT NOT NULL,              -- bzp | ted | xls | pdf | docx | expert
  ref TEXT NOT NULL,               -- numer ogłoszenia, nazwa pliku itp.
  url TEXT,
  fetched_at TEXT NOT NULL,
  UNIQUE(kind, ref)
);

CREATE TABLE IF NOT EXISTS sector (
  code TEXT PRIMARY KEY,           -- np. wodkan
  name TEXT NOT NULL,
  config_json TEXT NOT NULL        -- prefiksy CPV, cechy, słowa kluczowe (edytowalne bez kodu)
);

CREATE TABLE IF NOT EXISTS project (
  id INTEGER PRIMARY KEY,
  sector_code TEXT REFERENCES sector(code),
  cst_number TEXT,                 -- numer projektu CST2021, jeśli znany
  title TEXT NOT NULL,
  beneficiary TEXT,
  beneficiary_nip TEXT,
  location TEXT,
  total_value REAL,
  start_date TEXT,
  end_date TEXT,
  status TEXT,                     -- zakończony | w toku | nieznany
  source_id INTEGER REFERENCES source(id),
  UNIQUE(cst_number)
);

CREATE TABLE IF NOT EXISTS procedure (
  id INTEGER PRIMARY KEY,
  project_id INTEGER REFERENCES project(id),
  ocid TEXT,                       -- tenderId z BZP (ocds-148610-…)
  bzp_number TEXT,                 -- numer ogłoszenia o zamówieniu
  title TEXT,
  buyer_name TEXT,
  buyer_nip TEXT,
  buyer_city TEXT,
  cpv TEXT,
  source_id INTEGER REFERENCES source(id),
  UNIQUE(ocid)
);

CREATE TABLE IF NOT EXISTS notice (
  id INTEGER PRIMARY KEY,
  procedure_id INTEGER REFERENCES procedure(id),
  notice_type TEXT NOT NULL,       -- ContractNotice | TenderResultNotice | AgreementUpdateNotice | ContractPerformingNotice | TED
  number TEXT NOT NULL,            -- 2025/BZP 00126883/01
  published TEXT,
  url TEXT,
  raw_json TEXT,
  source_id INTEGER REFERENCES source(id),
  UNIQUE(number)
);

CREATE TABLE IF NOT EXISTS contract (
  id INTEGER PRIMARY KEY,
  procedure_id INTEGER REFERENCES procedure(id),
  contract_key TEXT NOT NULL UNIQUE,  -- wynik postępowania + data umowy + NIP wykonawcy
  part_label TEXT,
  description TEXT,
  contractor_name TEXT,
  contractor_nip TEXT,
  signed_date TEXT,
  duration_text TEXT,
  value REAL,
  eu_funded INTEGER,
  source_id INTEGER REFERENCES source(id)
);

CREATE TABLE IF NOT EXISTS contract_change (
  id INTEGER PRIMARY KEY,
  contract_id INTEGER REFERENCES contract(id),
  notice_id INTEGER REFERENCES notice(id),
  change_date TEXT,
  legal_basis TEXT,
  reason TEXT,
  description TEXT,
  value REAL,
  price_increase INTEGER,
  source_id INTEGER REFERENCES source(id),
  UNIQUE(notice_id)
);

-- Dane o kosztach i terminach: osobno wartość źródłowa i obliczenie (kind).
CREATE TABLE IF NOT EXISTS cost_time (
  id INTEGER PRIMARY KEY,
  contract_id INTEGER REFERENCES contract(id),
  metric TEXT NOT NULL,            -- value_signed | value_paid | cost_delta_pct | on_time | completion_date | changes_count
  value_num REAL,
  value_text TEXT,
  kind TEXT NOT NULL,              -- source | calc
  basis TEXT,                      -- punkt ogłoszenia albo wzór
  source_id INTEGER REFERENCES source(id),
  UNIQUE(contract_id, metric)
);

CREATE TABLE IF NOT EXISTS document (
  id INTEGER PRIMARY KEY,
  project_id INTEGER REFERENCES project(id),
  filename TEXT NOT NULL,
  mime TEXT,
  pages INTEGER,
  sha256 TEXT UNIQUE,
  source_id INTEGER REFERENCES source(id)
);

CREATE TABLE IF NOT EXISTS risk_category (
  code TEXT PRIMARY KEY,
  sector_code TEXT,
  name TEXT NOT NULL,
  description TEXT,
  keywords TEXT,                   -- słowa i wyrażenia oddzielone „|”
  mitigations TEXT,                -- zalecane działania i zapisy umowne
  status TEXT NOT NULL DEFAULT 'approved',  -- approved | proposed | rejected
  origin TEXT NOT NULL DEFAULT 'start'      -- start | expert | model
);

CREATE TABLE IF NOT EXISTS risk_event (
  id INTEGER PRIMARY KEY,
  contract_id INTEGER REFERENCES contract(id),
  change_id INTEGER REFERENCES contract_change(id),
  document_id INTEGER REFERENCES document(id),
  category_code TEXT REFERENCES risk_category(code),
  cause TEXT,
  effect_cost REAL,
  effect_days REAL,
  mitigation TEXT,
  evidence_quote TEXT NOT NULL,    -- fragment źródła, który uzasadnia zdarzenie
  evidence_ref TEXT NOT NULL,      -- numer ogłoszenia + punkt albo plik + strona
  method TEXT NOT NULL,            -- rule | model | expert
  confidence REAL,
  status TEXT NOT NULL DEFAULT 'proposed',  -- proposed | approved | corrected | rejected
  is_exemplary INTEGER DEFAULT 0,
  effect_basis TEXT,               -- jak wyliczono skutek (np. „o 30 dni”, nowy termin wobec planowanego)
  source_id INTEGER REFERENCES source(id)
);

-- Powiązania między rekordami z metodą i pewnością (test łączenia).
CREATE TABLE IF NOT EXISTS link (
  id INTEGER PRIMARY KEY,
  from_kind TEXT NOT NULL, from_id INTEGER NOT NULL,
  to_kind TEXT NOT NULL, to_id INTEGER NOT NULL,
  method TEXT NOT NULL,            -- id:bzp | id:ocid | id:nip | fuzzy
  confidence REAL NOT NULL,
  basis TEXT NOT NULL,             -- czytelne uzasadnienie
  status TEXT NOT NULL DEFAULT 'proposed',
  UNIQUE(from_kind, from_id, to_kind, to_id)
);

-- Historia decyzji eksperta (kto, co, z czego na co).
CREATE TABLE IF NOT EXISTS review_log (
  id INTEGER PRIMARY KEY,
  entity TEXT NOT NULL,
  entity_id TEXT NOT NULL,
  action TEXT NOT NULL,            -- approve | reject | correct | mark_exemplary | edit
  old_json TEXT,
  new_json TEXT,
  reviewer TEXT NOT NULL,
  note TEXT,
  at TEXT NOT NULL
);

-- Log operacji i zapytań do źródeł.
CREATE TABLE IF NOT EXISTS ops_log (
  id INTEGER PRIMARY KEY,
  at TEXT NOT NULL,
  source TEXT NOT NULL,
  op TEXT NOT NULL,
  detail_json TEXT
);

CREATE INDEX IF NOT EXISTS ix_contract_proc ON contract(procedure_id);
CREATE INDEX IF NOT EXISTS ix_change_contract ON contract_change(contract_id);
CREATE INDEX IF NOT EXISTS ix_event_contract ON risk_event(contract_id);
CREATE INDEX IF NOT EXISTS ix_event_status ON risk_event(status);

-- Analiza nowej inwestycji jako rekord (nie tylko odpowiedź w oknie).
CREATE TABLE IF NOT EXISTS analysis (
  id INTEGER PRIMARY KEY,
  created_at TEXT NOT NULL,
  input_text TEXT NOT NULL,
  features_json TEXT NOT NULL,     -- cechy wyciągnięte z opisu (kind: source = tekst użytkownika)
  result_json TEXT NOT NULL,       -- podobne, prognoza, flagi, rekomendacje (każda pozycja z kind i źródłem)
  status TEXT NOT NULL DEFAULT 'proposed'
);

-- Odwołania z treści ogłoszenia do innych ogłoszeń (np. pkt 3.2.1, 4.5, 5.7): podstawa wzbogacania.
CREATE TABLE IF NOT EXISTS notice_ref (
  id INTEGER PRIMARY KEY,
  notice_id INTEGER NOT NULL REFERENCES notice(id),
  ref_number TEXT NOT NULL,        -- znormalizowany: 2024/BZP 00270146
  point TEXT NOT NULL,             -- punkt ogłoszenia, z którego pochodzi odwołanie
  UNIQUE(notice_id, ref_number)
);

-- Dowód na historii: przebieg testu „flaga w dniu podpisania kontra fakt z sekcji V”.
CREATE TABLE IF NOT EXISTS backtest_run (
  id INTEGER PRIMARY KEY,
  created_at TEXT NOT NULL,
  mode TEXT NOT NULL,              -- loo | time
  metrics_json TEXT NOT NULL,
  cases_json TEXT NOT NULL
);

-- Monitorowanie umów w toku: nowe ogłoszenie o zmianie umowy, która nie ma jeszcze ogłoszenia o wykonaniu.
CREATE TABLE IF NOT EXISTS monitor_alert (
  id INTEGER PRIMARY KEY,
  created_at TEXT NOT NULL,
  contract_id INTEGER NOT NULL REFERENCES contract(id),
  change_id INTEGER NOT NULL REFERENCES contract_change(id),
  severity TEXT NOT NULL,          -- wysoka | średnia | informacja
  summary TEXT NOT NULL,
  evidence_ref TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'new',  -- new | seen
  UNIQUE(change_id)
);
