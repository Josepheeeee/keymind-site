-- 《03》附录。只在新建的 SQLite 内存库运行，非现有资料库迁移脚本。
-- 省略展示字段、来源审核、发布授权和证据内容，只验证关键关系和价格依据。
PRAGMA foreign_keys = ON;

CREATE TABLE product_model (
  model_id TEXT PRIMARY KEY,
  category TEXT NOT NULL CHECK (category IN ('keyboard','keycap','switch')),
  UNIQUE (model_id, category)
) STRICT;

CREATE TABLE product_version (
  version_id TEXT PRIMARY KEY,
  model_id TEXT NOT NULL,
  category TEXT NOT NULL,
  variant_key TEXT NOT NULL,
  pack_size INTEGER CHECK (pack_size > 0),
  FOREIGN KEY (model_id, category) REFERENCES product_model(model_id, category),
  UNIQUE (model_id, variant_key),
  CHECK (category = 'switch' OR pack_size IS NULL)
) STRICT;

CREATE TABLE catalog_release (
  catalog_revision TEXT PRIMARY KEY,
  policy_revision TEXT NOT NULL
) STRICT;

CREATE TABLE catalog_item (
  catalog_revision TEXT REFERENCES catalog_release,
  version_id TEXT REFERENCES product_version,
  PRIMARY KEY (catalog_revision, version_id)
) STRICT;

-- 这个标识指向某版本在某一渠道的核查对象，包括查证后明确无标价的情形。
CREATE TABLE offer (
  offer_id TEXT PRIMARY KEY,
  version_id TEXT NOT NULL REFERENCES product_version,
  channel TEXT NOT NULL CHECK (channel IN ('site','flagship')),
  UNIQUE (version_id, channel, offer_id)
) STRICT;

CREATE TABLE offer_revision (
  offer_id TEXT REFERENCES offer,
  revision INTEGER CHECK (revision > 0),
  result TEXT NOT NULL CHECK (result IN ('listed','confirmed_absent','unverified','conflict')),
  price_fen INTEGER,
  is_public INTEGER CHECK (is_public IN (0,1)),
  in_stock INTEGER CHECK (in_stock IN (0,1)),
  checked_at INTEGER NOT NULL,
  valid_until INTEGER NOT NULL CHECK (valid_until > checked_at),
  source_url TEXT NOT NULL,
  PRIMARY KEY (offer_id, revision),
  CHECK ((result = 'listed' AND price_fen IS NOT NULL AND price_fen > 0)
      OR (result <> 'listed' AND price_fen IS NULL))
) STRICT;

-- 一个快照内，同一版本、同一渠道最多绑定一条审核结论。
CREATE TABLE catalog_offer (
  catalog_revision TEXT,
  version_id TEXT,
  channel TEXT,
  offer_id TEXT NOT NULL,
  revision INTEGER NOT NULL,
  PRIMARY KEY (catalog_revision, version_id, channel),
  FOREIGN KEY (catalog_revision, version_id) REFERENCES catalog_item,
  FOREIGN KEY (version_id, channel, offer_id) REFERENCES offer(version_id, channel, offer_id),
  FOREIGN KEY (offer_id, revision) REFERENCES offer_revision
) STRICT;

CREATE TABLE evidence (
  evidence_id TEXT PRIMARY KEY,
  version_id TEXT NOT NULL REFERENCES product_version,
  kind TEXT NOT NULL CHECK (kind IN ('photo','audio','sound_level','curve','spec')),
  UNIQUE (version_id, kind, evidence_id)
) STRICT;

CREATE TABLE catalog_evidence (
  catalog_revision TEXT,
  version_id TEXT,
  kind TEXT,
  evidence_id TEXT,
  PRIMARY KEY (catalog_revision, version_id, kind, evidence_id),
  FOREIGN KEY (catalog_revision, version_id) REFERENCES catalog_item,
  FOREIGN KEY (version_id, kind, evidence_id) REFERENCES evidence(version_id, kind, evidence_id)
) STRICT;

CREATE VIEW bound_check AS
SELECT c.catalog_revision, c.version_id, c.channel, c.offer_id, c.revision,
       r.result, r.price_fen, r.is_public, r.in_stock, r.checked_at, r.valid_until, r.source_url
FROM catalog_offer c JOIN offer_revision r USING (offer_id, revision);

-- 缺官网结论、官网核验失败和官网明确无价分别处理。后者才可以选择旗舰店。
-- 此视图只提供价格依据，调用方还要核对时点、购买数量和用户范围。
CREATE VIEW price_basis AS
SELECT s.catalog_revision, s.version_id, v.category, v.pack_size,
       p.channel, p.offer_id, p.revision, p.price_fen, p.source_url,
       s.offer_id AS site_offer_id, s.revision AS site_revision,
       max(s.checked_at, p.checked_at) AS valid_from,
       min(s.valid_until, p.valid_until) AS valid_until
FROM bound_check s
JOIN product_version v USING (version_id)
JOIN bound_check p ON p.catalog_revision = s.catalog_revision AND p.version_id = s.version_id
  AND p.channel = CASE s.result WHEN 'listed' THEN 'site'
                                WHEN 'confirmed_absent' THEN 'flagship' END
WHERE s.channel = 'site' AND p.result = 'listed' AND p.is_public = 1 AND p.in_stock = 1;
